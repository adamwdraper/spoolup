"""OctoPrint 2.0.3 printer onboarding. Never open a tty or issue G-code."""

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextvars import ContextVar

from . import access, agent, health, onboarding, pairing, portable, report
from .transport import Intervention, Session, tunnel


def add_commands(commands):
    group = commands.add_parser("printer", help="Identify, configure, connect or verify a USB printer")
    subs = group.add_subparsers(dest="operation", required=True)
    for op, help_text in (
        ("detect", "Read USB serial candidates without opening them"),
        ("configure", "Create and check a named OctoPrint printer profile"),
        ("connect", "Request local approval to connect via OctoPrint"),
        ("verify", "Check Pi health, USB stability, profile, idle state and temperatures"),
    ):
        cmd = subs.add_parser(op, help=help_text)
        cmd.add_argument("--hostname", default="octopi")
        if op != "detect":
            cmd.add_argument("--port", help="Select a detected /dev/ttyACM or /dev/ttyUSB device")
        if op == "configure":
            choice = cmd.add_mutually_exclusive_group(required=True)
            choice.add_argument("--preset", choices=sorted(PRESETS))
            choice.add_argument("--profile", help="Reviewed JSON profile file or - for piped JSON on stdin")
            cmd.add_argument("--dry-run", action="store_true", help="Preview without changing OctoPrint")
        if op == "verify":
            cmd.add_argument("--health-only", action="store_true",
                             help="Snapshot Pi diagnostics without an OctoPrint login or serial checks")
        if op == "connect":
            cmd.add_argument("--baudrate", type=int, help="Supported serial rate (default auto for custom profiles)")


# Fixed command. Limit returned fields to public descriptors and enumeration
# details needed to notice a device swap. Never return USB serial numbers.
PROBE = """python3 - <<'PYUSB'
from pathlib import Path
import json, re
for tty in sorted(Path('/sys/class/tty').iterdir()):
    if not re.fullmatch(r'tty(?:ACM|USB)[0-9]+', tty.name):
        continue
    for usb in (tty/'device').resolve(strict=True).parents:
        if (usb/'idVendor').exists():
            def read(name):
                p = usb/name
                return p.read_text().strip()[:80] if p.exists() else ''
            print(json.dumps([tty.name, read('idVendor'), read('idProduct'),
                              read('manufacturer'), read('product'), read('busnum'), read('devnum')]))
            break
PYUSB"""


def remote(host, command):
    profile = access.checked_profile(host)
    result = subprocess.run(
        ["/usr/bin/ssh", "-F", str(profile), *pairing.options(host),
         "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
         "-o", "UpdateHostKeys=no", "-o", "IdentityAgent=none", "-o", "ConnectTimeout=8",
         host, command], stdin=subprocess.DEVNULL, capture_output=True, timeout=20, text=True,
    )
    if result.returncode:
        raise Intervention("check_ssh", "Check the Pi and SSH identity. Stop on changed keys.")
    return result.stdout


def devices(host):
    found = []

    def clean(value):
        return re.sub(r"[^A-Za-z0-9 ._()+-]", "", value)[:80].strip()

    for line in remote(host, PROBE).splitlines():
        tty, vendor, product, maker, label, bus, number = json.loads(line)
        if not (re.fullmatch(r"tty(?:ACM|USB)[0-9]+", tty)
                and re.fullmatch("[a-f0-9]{8}", vendor + product)
                and bus.isdecimal() and number.isdecimal()):
            raise ValueError
        found.append(dict(port="/dev/" + tty, usb_id=vendor + ":" + product,
                          manufacturer=clean(maker), product=clean(label), instance=(bus, number)))
    return found


def candidate(device):
    """Public hints only. A USB controller cannot confirm the installed upgrades."""
    result = {k: device[k] for k in ("port", "usb_id", "manufacturer", "product") if k in device}
    prusa = device["usb_id"] == PRUSA_USB
    result["identification"] = {
        "family": "Original Prusa i3 MK2" if prusa else None,
        "possible_models": ["MK2", "MK2S", "MK2.5", "MK2.5S"] if prusa else [],
        "exact_model_verified": False,
    }
    return result


def select(host, port):
    found = devices(host)
    report.observe(pi_identity="verified")
    matches = [d for d in found if port is None or d["port"] == port]
    if len(matches) != 1:
        raise Intervention("select_printer", "Run printer detect and select exactly one device with --port.")
    return matches[0]


SESSION = ContextVar("approved_session", default=None)


def login(host):
    if SESSION.get() is not None:
        return SESSION.get()(host)
    return new_login(host)


@contextlib.contextmanager
def new_login(host):
    report.observe(octoprint="unknown")
    with contextlib.ExitStack() as forward:
        api = Session(forward.enter_context(tunnel(host)))
        api.forward = forward
        api.request("/login/")
        report.observe(octoprint="verified")
        agent.emit("waiting", action="unlock_octoprint", guidance="Authenticate on the Mac to use the saved login.")
        password = onboarding.dialog(host, "printer")
        try:
            user = api.request("/api/login", {"user": "admin", "pass": password})
            if user.get("name") != "admin" or "admins" not in user.get("groups", []):
                raise Intervention("check_login", "Check the OctoPrint administrator on the Mac.")
            if onboarding.first_run(api):
                raise Intervention("onboard", "Finish OctoPrint setup first.")
            api.user_session = user.get("session")
            del password, user
            yield api
        finally:
            if not getattr(api, "disconnected", False):
                with contextlib.suppress(Exception):
                    api.request("/api/logout", {})


def run(args):
    try:
        host = portable.hostname(args.hostname)
        if sys.platform != "darwin" or os.geteuid() == 0:
            return agent.required("use_installation_mac")
        report.observe(pi_identity="unknown")
        if args.operation == "detect":
            candidates = devices(host)
            report.observe(pi_identity="verified")
            if not candidates:
                return agent.required("check_usb", guidance="Check printer power and the USB data cable.")
            public = [candidate(d) for d in candidates]
            agent.emit("complete", candidates=public, communication_verified=False,
                       next_action="confirm_model" if len(public) == 1 else "select_printer")
            return 0
        device = select(host, args.port)
        report.observe(pi_identity="verified")
        return handle(args, device)
    except Intervention as exc:
        return agent.required(exc.args[0], guidance=exc.args[1])
    except KeyboardInterrupt:
        agent.emit("cancelled", guidance="If a connection was requested, verify before any further attempt.")
        return 2
    except Exception:
        return agent.required("inspect_printer", guidance="Could not confirm printer state. Do not retry a connection automatically.")


PRUSA = dict(model="Original Prusa i3 MK2.5S", width=250, depth=210, height=200,
             nozzle=0.4, heated_bed=True, origin="lowerleft")
PRESETS = {"prusa-mk25": dict(PRUSA, model="Original Prusa i3 MK2.5"), "prusa-mk25s": PRUSA}
PRUSA_USB = "2c99:0001"


def numeric(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def profile_for(spec, usb_id):
    if not (isinstance(spec, dict) and spec.keys() == PRUSA.keys()
            and isinstance(spec["model"], str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,69}", spec["model"])
            and spec["origin"] in ("lowerleft", "center")
            and type(spec["heated_bed"]) is bool and numeric(spec["nozzle"], 0.1, 2)
            and all(numeric(spec[key], 1, 2000) for key in ("width", "depth", "height"))):
        raise Intervention("check_profile", "Use a supported single-nozzle rectangular profile with dimensions in mm.")
    volume = {key: float(spec[key]) for key in ("width", "depth", "height")}
    volume.update(origin=spec["origin"], formFactor="rectangular", custom_box=False)
    profile = dict(name=spec["model"], model=spec["model"], volume=volume,
                   heatedBed=spec["heated_bed"], heatedChamber=False,
                   extruder=dict(count=1, nozzleDiameter=float(spec["nozzle"]),
                                 offsets=[[0, 0]], sharedNozzle=False))
    # Reconstructable ID binds the reviewed geometry to this controller type.
    encoded = json.dumps([usb_id, profile], sort_keys=True).encode()
    profile["id"] = "spoolup-" + hashlib.sha256(encoded).hexdigest()[:20]
    return profile


def read_spec(args, device):
    if args.preset:
        if device["usb_id"] != PRUSA_USB:
            raise Intervention("confirm_model", "The USB controller does not match this preset.")
        return PRESETS[args.preset]

    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError
        return fields

    try:
        if isinstance(args.profile, dict):
            raw = json.dumps(args.profile)
        elif args.profile == "-":
            if sys.stdin is None or sys.stdin.isatty():
                raise ValueError
            raw = sys.stdin.read(4097)
        else:
            with open(args.profile, encoding="utf-8") as source:
                raw = source.read(4097)
        if len(raw) > 4096:
            raise ValueError
        return json.loads(raw, object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError):
        raise Intervention("check_profile", "Provide one reviewed JSON profile (up to 4096 characters) "
                           "by file or pipe it to --profile -.") from None


def checked_profile(api, device):
    report.observe(printer_profile="unknown")
    try:
        profile = validate_default(api, device)
    except Intervention as exc:
        if exc.args[0] in PROFILE_ERRORS:
            report.observe(printer_profile="failed")
        raise
    report.observe(printer_profile="verified")
    return profile


PROFILE_ERRORS = {"configure", "profile_mismatch", "check_profile"}


def validate_default(api, device):
    profiles = api.request("/api/printerprofiles")["profiles"]
    defaults = [p for p in profiles.values() if p.get("default") is True]
    if len(defaults) != 1 or not defaults[0]["id"].startswith("spoolup-"):
        raise Intervention("configure", "Confirm the model and use printer configure before connecting.")
    p = defaults[0]
    v = p["volume"]
    spec = dict(model=p["model"], width=v["width"], depth=v["depth"], height=v["height"],
                origin=v["origin"], nozzle=p["extruder"]["nozzleDiameter"], heated_bed=p["heatedBed"])
    expected = profile_for(spec, device["usb_id"])
    for key, value in expected.items():
        actual = p[key]
        if isinstance(value, dict):
            actual = {k: actual.get(k) for k in value}
        if actual != value:
            raise Intervention("profile_mismatch", "The saved profile or USB controller changed. Review before proceeding.")
    return expected


def recheck(host, device):
    if select(host, device["port"]) != device:
        raise Intervention("device_changed", "The USB device changed. Detect and review again.")


def read_connection(api):
    report.observe(connection="unknown")
    connection = api.request("/api/connection")
    report.connection(connection["current"]["state"])
    return connection


def offline(api, device):
    connection = read_connection(api)
    if connection["current"]["state"] != "Offline":
        raise Intervention("check_connection", "OctoPrint is not offline. Verify the existing connection. Do not reconnect.")
    serial = next((c["parameters"] for c in connection["options"]["connectors"]
                   if c["connector"] == "serial"), {})
    if device["port"] not in serial.get("port", []):
        raise Intervention("check_port", "OctoPrint does not offer the selected USB port.")
    return serial


def configure(api, host, device, profile):
    profiles = api.request("/api/printerprofiles")["profiles"]
    created = profile["id"] not in profiles
    if created:
        if ([p["id"] for p in profiles.values() if p.get("default") is True] != ["_default"]
                or any(p.get("name") == profile["name"] for p in profiles.values())):
            raise Intervention("review_default", "An existing custom default profile needs manual review.")
        recheck(host, device)
        offline(api, device)
        agent.emit("progress", stage="saving_printer_profile")
        with report.mutation():
            api.request("/api/printerprofiles", {"basedOn": "_default", "profile": dict(profile, default=True)})
    if checked_profile(api, device) != profile:
        report.observe(printer_profile="failed")
        raise Intervention("profile_mismatch", "Check the default printer profile. Existing profiles were preserved.")
    agent.emit("complete", profile_verified=True, created=created, model=profile["model"],
               profile_id=profile["id"], next_action="connect" if created else "verify")


def handle(args, device):
    if args.operation == "configure":
        profile = profile_for(read_spec(args, device), device["usb_id"])
        if args.dry_run:
            agent.emit("complete", preview=profile, port=device["port"], changed=False)
            return 0
        with login(args.hostname) as api:
            configure(api, args.hostname, device, profile)
        return 0

    if args.operation == "connect":
        with login(args.hostname) as api:
            return connect(api, args, device, checked_profile(api, device))

    # Check the service before requiring a working OctoPrint API.
    before = health.check(remote, args.hostname, device)
    if args.health_only:
        if before["current_issues"]:
            return agent.required("review_pi_health", health=before, communication_verified=False,
                                  guidance="Resolve active Pi issues before printing.")
        agent.emit("complete", health=before, communication_verified=False,
                   guidance="Pi snapshot only. Run printer verify for live communication checks.")
        return 0
    if "octoprint_service_not_active" in before["current_issues"]:
        return agent.required("check_octoprint_service", health=before,
                              guidance="OctoPrint is not active. Check the service before verifying.")
    try:
        with login(args.hostname) as api:
            return verify(api, args.hostname, device, checked_profile(api, device), before)
    except Intervention as exc:
        return agent.required(exc.args[0], guidance=exc.args[1], health=before)


def approve_connection(host, device, profile, rate):
    review = f"""Connect {profile['model']} to OctoPrint on {host}.local?

{device['port']}  •  {rate or 'Automatic'} baud

Make sure the printer is powered on, idle and safe to restart. Opening USB can reset the controller and interrupt a print. SpoolUp will only request connection and read status."""
    script = """
    on run argv
        display dialog (item 1 of argv) with title "Connect printer" buttons {"Cancel", "Connect"} default button "Cancel" cancel button "Cancel" with icon caution
        return button returned of result
    end run
    """
    result = subprocess.run(["/usr/bin/osascript", "-e", script, review],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if result.returncode or result.stdout.strip() != "Connect":
        raise KeyboardInterrupt


def safe_settings(api):
    settings = api.request("/api/settings")
    scripts = settings["scripts"]["gcode"]
    hello = settings["plugins"]["serial_connector"]["helloCommand"]
    if scripts.get("afterPrinterConnected") or hello != "M110 N0":
        raise Intervention("review_connection_scripts", "Check custom connection commands in OctoPrint first.")


def connect(api, args, device, profile):
    current = read_connection(api)["current"]
    if current["state"] == "Operational":
        return verify(api, args.hostname, device, profile)
    serial = offline(api, device)
    safe_settings(api)
    rate = args.baudrate
    if rate is None:
        rate = 115200 if profile["model"] == PRUSA["model"] else 0
    if rate < 0 or (rate and rate not in serial["baudrate"]):
        raise Intervention("check_baudrate", "Choose a supported serial speed or use automatic detection.")
    agent.emit("waiting", action="approve_printer_connection",
               guidance="Confirm on the Mac only if the printer is idle and safe to restart.")
    approve_connection(args.hostname, device, profile, rate)
    recheck(args.hostname, device)
    if checked_profile(api, device) != profile:
        report.observe(printer_profile="failed")
        raise Intervention("profile_mismatch", "The default profile changed. Review it before connecting.")
    safe_settings(api)
    if offline(api, device) != serial:
        raise Intervention("check_port", "Connection options changed. Detect again.")
    agent.emit("progress", stage="connecting_printer")
    report.connection("Unknown")
    report.changed("uncertain")
    try:
        api.request("/api/connection", dict(command="connect", connector="serial",
                    parameters=dict(port=device["port"], baudrate=rate),
                    printerProfile=profile["id"], save=False))
    except Exception:
        raise Intervention("verify", "Connection outcome unknown. Run printer verify without reconnecting.") from None
    wait_for_connection(api)
    report.changed("partial")
    return verify(api, args.hostname, device, profile)


def wait_for_connection(api):
    """Observe the single approved request. Never resend it, even on timeout."""
    deadline = time.monotonic() + 60
    last = None
    while time.monotonic() < deadline:
        try:
            state = read_connection(api)["current"]["state"]
        except Exception:
            raise Intervention("verify", "Connection status unavailable. Verify without reconnecting.") from None
        if state == "Operational":
            return
        if state in report.CONNECTION_ERRORS:
            report.changed("failed")
            raise Intervention("check_printer", "OctoPrint reported a connection error. Do not reconnect automatically.")
        if state not in ("Offline", "Unknown", *report.CONNECTING):
            raise Intervention("verify", "Unexpected or busy printer state. Verify without reconnecting.")
        # Offline immediately after the POST can be a stale snapshot.
        report.observe(connection="unknown")
        if state != last:
            agent.emit("progress", stage="connecting_printer", connection_state=state)
            last = state
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(2, remaining))
    raise Intervention("verify", "Connection confirmation timed out. Verify without reconnecting.")


def active(api, device, profile):
    state = read_connection(api)["current"]
    if state["state"] == "Offline":
        raise Intervention("connect", "OctoPrint is offline. Use printer connect when idle and safe.")
    if state["state"] != "Operational":
        raise Intervention("check_printer", "Printer is busy, connecting or reporting an error. Leave the connection unchanged.")
    if (state["connector"] != "serial" or state["parameters"].get("port") != device["port"]
            or state["profile"] != profile["id"]):
        report.observe(connection="failed")
        raise Intervention("connection_mismatch", "OctoPrint is using a different port or profile. Do not disconnect automatically.")
    report.observe(connection="verified")
    return state["parameters"].get("baudrate")


def idle(data):
    flags = data["state"]["flags"]
    busy = ("printing", "paused", "pausing", "resuming", "finishing", "cancelling", "closedOrError", "error")
    if (flags.get("operational") is not True or flags.get("ready") is not True
            or any(flags.get(key) is not False for key in busy) or data["state"].get("error")):
        raise Intervention("check_printer", "OctoPrint does not report an idle, error-free printer.")


def check_targets(sample, sensors):
    if any(not numeric(sample.get(k, {}).get("target"), 0, 0) for k in sensors):
        raise Intervention("check_heaters", "An active or unknown temperature target needs review.")


def readings(api, heated):
    # Require two distinct samples during this check, not cached data from a prior session.
    previous = None
    for _ in range(16):
        data = api.request("/api/printer?history=true&limit=1")
        idle(data)
        history = data["temperature"].get("history")
        if history:
            sample = history[-1]
            stamp = sample["time"]
            sensors = ("tool0", "bed") if heated else ("tool0",)
            if (numeric(stamp, 1, 10**11)
                    and all(numeric(sample.get(k, {}).get("actual"), 1, 500) for k in sensors)):
                check_targets(sample, sensors)
                if previous is not None and stamp > previous:
                    return {k: sample[k]["actual"] for k in sensors}
                previous = stamp
        time.sleep(1)
    raise Intervention("check_temperatures", "No fresh nozzle or required bed readings. Check OctoPrint temperatures.")


def firmware(api):
    # Only surface a recognized firmware family/version. Never return a system dump.
    try:
        info = api.request("/api/system/info")["systeminfo"].get("printer.firmware", "")
        match = re.search(r"\b(Prusa(?:-Firmware)?|Marlin|Klipper|Repetier|RepRapFirmware)\b(?:[ _-]+v?([0-9]+(?:\.[0-9]+){1,3}))?", info, re.I)
        if match:
            return dict(family=match[1], version=match[2])
    except (Intervention, KeyError, TypeError):
        pass
    return None


def verify(api, host, device, profile, before=None):
    rate = active(api, device, profile)
    if before is None:
        before = health.check(remote, host, device)
    report.observe(communication="unknown")
    agent.emit("progress", stage="checking_temperatures")
    temperatures = readings(api, profile["heatedBed"])
    info = firmware(api)
    snapshot = health.check(remote, host, device)
    health.compare(before, snapshot)
    recheck(host, device)
    if checked_profile(api, device) != profile or active(api, device, profile) != rate:
        report.observe(connection="failed")
        raise Intervention("connection_changed", "Profile or connection changed during verification.")
    latest = api.request("/api/printer")
    idle(latest)
    check_targets(latest["temperature"], temperatures)
    result = dict(health=snapshot, communication_verified=True, operational=True, idle=True,
               nozzle_diameter_mm=profile["extruder"]["nozzleDiameter"],
               build_volume_mm={k: profile["volume"][k] for k in ("width", "depth", "height")},
               heated_bed=profile["heatedBed"],
               profile_verified=True, model=profile["model"], port=device["port"],
               baudrate=rate if type(rate) is int else None, temperatures_c=temperatures,
               firmware=info, url=f"http://{host}.local/", printing_tested=False)
    if snapshot["current_issues"]:
        return agent.required("review_pi_health", **result,
                              guidance="Communication verified. Resolve current Pi issues before printing.")
    if snapshot["unavailable"]:
        result["guidance"] = "Communication verified. Some Pi diagnostics are unavailable."
    elif snapshot["historical_events"]:
        result["guidance"] = "Communication verified. Past events were recorded, with no active issues detected."
    agent.emit("complete", **result)
    return 0
