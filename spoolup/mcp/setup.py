"""Offline CLI discovery and in-process dispatch. No terminal or MCP stdin parsing."""

import contextlib
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

from .. import __main__ as cli
from .. import interface, portable, printer, transport

COMMANDS = {
    "get_status": "status",
    "find_printer_host": "find",
    "check_setup": "check",
    "verify_image": "verify",
    "install_image": "install",
    "provision": "provision",
    "inspect_octoprint": "inspect",
    "onboard_octoprint": "onboard",
    "detect_printers": "printer detect",
    "configure_printer": "printer configure",
    "connect_printer": "printer connect",
    "verify_printer": "printer verify",
    "open_dashboard": "open",
    "show_credentials": "credentials",
}
WRITES = {"provision", "install_image", "onboard_octoprint", "configure_printer", "connect_printer"}
LIVE = WRITES | {"verify_image", "detect_printers", "verify_printer"}
PROGRESS = {
    "setup_tool": {"enum": sorted(LIVE)},
    "setup_steps": {"type": "array", "items": {"type": "string"}},
    "download_bytes": {"type": "integer", "minimum": 0},
    "download_total": {"type": ["integer", "null"]},
}
TEXT = {"type": "string", "minLength": 1, "maxLength": 1024}
HOST = dict(TEXT, pattern=r"^[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
ID = dict(TEXT, pattern=r"^[A-Za-z0-9_-]{8,96}$")
BOOL = {"type": "boolean"}
NUMBER = {"type": "number"}
PROFILE = dict(
    model=TEXT,
    origin={"enum": ["lowerleft", "center"]},
    heated_bed=BOOL,
    **dict.fromkeys(("width", "depth", "height", "nozzle"), NUMBER),
)


def obj(fields, required=()):
    return {
        "type": "object",
        "properties": fields,
        "required": list(required),
        "additionalProperties": False,
    }


def tools(add):
    parser, _ = cli.command_parser()
    leaves = dict(interface.walk(parser))
    for name, command in COMMANDS.items():
        info = interface.describe(command, leaves[command])
        fields = {}
        for flag, spec in info["input"]["properties"].items():
            key = flag.lstrip("-").replace("-", "_")
            if key in ("json", "jsonl"):
                continue
            if key == "profile":
                spec = obj(PROFILE, PROFILE)
            if key == "hostname":
                key, spec = "host", HOST
            if key == "host" and command in ("find", "status"):
                spec = dict(TEXT, description="Hostname or private IP")
            if key in ("wait", "card_wait"):
                spec["maximum"] = 3600
            fields[key] = spec
        required = []
        if name in WRITES:
            fields["request_id"] = ID
            if name != "configure_printer":
                required.append("request_id")
        if "host" in fields and command not in ("find", "status"):
            required.append("host")
        fields["background"] = dict(
            BOOL,
            description="Return an operation_id immediately. Poll operation_status during long waits.",
        )
        desc = " · ".join(
            filter(
                None,
                [info["description"], info["requires"], info["effects"], info["local_interaction"]],
            )
        )
        if name in LIVE:
            fields["background"]["default"] = True
            desc += (
                " Returns a live setup operation by default. Follow operation_status until "
                "complete or failed, including during local approvals. Never repeat the request."
            )
        schema = obj(fields, required)
        if name == "configure_printer":
            schema["oneOf"] = [{"required": [k]} for k in ("profile", "preset")]
            schema["anyOf"] = [
                {"required": ["request_id"]},
                {"required": ["dry_run"], "properties": {"dry_run": {"const": True}}},
            ]
        add(
            name,
            desc,
            schema,
            info["read_only"],
            view="setup" if name in LIVE else None,
            **(PROGRESS if name in LIVE else {}),
            event={"type": "object", "properties": interface.schema()["properties"]},
        )
    add(
        "local_terminal",
        "Open the visible Mac wizard or an interactive managed SSH terminal. No command input.",
        obj({"mode": {"enum": ["wizard", "ssh"]}, "host": HOST}, ["mode"]),
        False,
        handoff=TEXT,
    )
    for name, description in [
        ("close_dashboard", "Close this Mac dashboard forward"),
        ("logout", "Close this host session and event stream"),
    ]:
        add(name, description, obj({"host": HOST}, ["host"]), False, closed=BOOL)
    add(
        "operation_status",
        "Read an operation without repeating it. Upload completion includes verified path, SHA-256 revision and start_request_id.",
        obj({"operation_id": ID}, ["operation_id"]),
        True,
        path=TEXT,
        revision=TEXT,
        sent=NUMBER,
        total=NUMBER,
        received=BOOL,
        verified=BOOL,
        start_request_id=ID,
        bytes_per_second={"type": ["number", "null"]},
        eta_seconds={"type": ["number", "null"]},
        event={"type": "object"},
        **PROGRESS,
    )


def run(runtime, name, args, emit):
    host = args.get("host", "octopi")
    if name == "logout":
        runtime.logout(host)
        return {"closed": True}
    if name == "close_dashboard":
        runtime.close_browser(host)
        return {"closed": True}
    if name == "local_terminal":
        if sys.platform != "darwin":
            raise transport.Intervention("use_installation_mac")
        command = [sys.executable, "-m", "spoolup"]
        if args["mode"] == "ssh":
            if "host" not in args:
                raise transport.Intervention("host_required")
            command += ["ssh", portable.hostname(host)]
        else:
            command += ["--wizard"]
        script = 'on run argv\n tell application "Terminal"\n activate\n do script (item 1 of argv)\n end tell\nend run'
        subprocess.run(
            ["/usr/bin/osascript", "-e", script, shlex.join(command)],
            capture_output=True,
            check=True,
        )
        return {"handoff": "terminal"}
    if name == "open_dashboard" and args.get("tunnel"):
        if sys.platform != "darwin" or os.geteuid() == 0:
            raise transport.Intervention("use_installation_mac")
        runtime.close_browser(host)
        with contextlib.ExitStack() as stack:
            address, _ = stack.enter_context(transport.tunnel(host, browser=True))
            subprocess.run(
                ["/usr/bin/open", "http://" + address + "/"], check=True, capture_output=True
            )
            runtime.browsers[host] = (stack.pop_all(), time.monotonic() + runtime.ttl)
        return {"handoff": "browser", "close_tool": "close_dashboard"}
    parser, onboarding = cli.command_parser()
    command = COMMANDS[name]
    # Only parse fixed tokens. User strings cannot become options, commands or stdin.
    argv = command.split() + ["--jsonl"]
    if name == "configure_printer":
        argv += ["--profile", "-"] if "profile" in args else ["--preset", args["preset"]]
    ns = parser.parse_args(argv)
    for key, value in args.items():
        if key in ("request_id", "background"):
            continue
        if key == "host" and command not in ("find", "status"):
            key = "hostname"
        if key == "image":
            value = Path(value)
        setattr(ns, key, value)
    if args.get("authenticated") and args.get("check_ssh"):
        raise transport.Intervention("invalid_arguments")
    last = {}

    def record(event):
        last.clear()
        last.update(event)
        if event["status"] in ("progress", "waiting"):
            emit({"event": event})

    def download(received, total):
        emit({"download_bytes": received, "download_total": total})

    progress = portable.DOWNLOAD_PROGRESS.set(download if name in LIVE else None)
    sink = interface.SINK.set(record)
    login = printer.SESSION.set(runtime.session)
    try:
        try:
            cli.execute(ns, parser, onboarding)
        except SystemExit:
            pass
    finally:
        printer.SESSION.reset(login)
        interface.SINK.reset(sink)
        portable.DOWNLOAD_PROGRESS.reset(progress)
    if not last:
        raise transport.Intervention("unknown_result")
    if last["status"] == "complete" and name in ("open_dashboard", "show_credentials"):
        return {"handoff": "browser" if name == "open_dashboard" else "local_dialog"}
    return {
        "event": last,
        "outcome": last.get("outcome", "uncertain"),
        "warnings": last["warnings"],
        "error": last["error"],
    }
