import argparse
import base64
import getpass
import hashlib
import http.client
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import warnings
import webbrowser
import zipfile
from pathlib import Path

from . import access, portable, ui
from . import wifi as macwifi


def ask(label, default=""):
    return input(label + (f" [{default}]" if default else "") + ": ").strip() or default


def secret(label, confirm=True):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        first = getpass.getpass(label + ": ")
        if confirm and first != getpass.getpass("Repeat " + label + ": "):
            raise ValueError("Passwords do not match.")
        return first


def password_hash(password):
    if not 12 <= len(password.encode()) <= 128 or any(c in password for c in "\0\r\n"):
        raise ValueError("Use a Pi password of 12–128 bytes.")
    from passlib.hash import sha512_crypt

    result = sha512_crypt.using(rounds=5000).hash(password)
    if not re.fullmatch(r"\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}", result):
        raise ValueError("Could not hash the Pi account password.")
    return result


def first_boot(host, wifi=None):
    """Prepare a deferred installer, without persisting any keys until approval."""
    portable.hostname(host)
    network = []
    if wifi:
        ssid, phrase, country = wifi
        if not (
            1 <= len(ssid.encode()) <= 32
            and ssid.isprintable()
            and ssid == ssid.strip()
            and not ssid.startswith("-")
            and "\\" not in ssid
            and re.fullmatch("[A-Z]{2}", country)
        ):
            raise ValueError(
                "Check Wi-Fi name, WPA2 passphrase and two-letter country code."
            )
        if isinstance(phrase, macwifi.Network):
            if phrase.name != ssid or not re.fullmatch("[0-9a-f]{64}", phrase.psk):
                raise ValueError("Network changed. Select Wi-Fi again.")
            psk = phrase.psk
        else:
            if not re.fullmatch("[ -~]{8,63}", phrase):
                raise ValueError("Use an 8–63 character WPA2 passphrase.")
            psk = hashlib.pbkdf2_hmac(
                "sha1", phrase.encode(), ssid.encode(), 4096, 32
            ).hex()
        encoded = base64.b64encode(ssid.encode()).decode()
        network += [
            f"ssid=$(printf '%s' '{encoded}' | base64 -d)",
            f"\"$custom\" set_wlan \"$ssid\" '{psk}' '{country}'",
            "rfkill unblock wifi || true",
        ]

    def render():
        from .pairing import FirstBoot, script as pairing_script

        pairing = secrets.token_hex(32)
        key = access.provision(host)
        if not re.fullmatch(
            r"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}", key
        ):
            raise ValueError("Invalid generated SSH public key.")
        hashed = password_hash(secrets.token_urlsafe(48))
        lines = [
            "#!/bin/bash",
            "set -eu",
            "boot=/boot/firmware",
            'test -f "$boot/cmdline.txt" || boot=/boot',
            "custom=/usr/lib/raspberrypi-sys-mods/imager_custom",
            'rm -f "$boot/ssh" "$boot/ssh.txt" "$boot/userconf.txt" "$boot/userconf"',
            f"/usr/lib/userconf-pi/userconf '{access.ACCOUNT}' '{hashed}'",
            f'"$custom" set_hostname {host}',
            *network,
            "install -d -m 755 /etc/ssh/sshd_config.d",
            pairing_script(pairing),
            "printf '%s\\n' 'PasswordAuthentication no' 'KbdInteractiveAuthentication no' 'AuthenticationMethods publickey' > /etc/ssh/sshd_config.d/00-octopi-setup.conf",
            f"\"$custom\" enable_ssh -k '{key}'",
            "sed -i 's/ systemd.run=.*$//' \"$boot/cmdline.txt\"",
            'rm -f "$boot/firstrun.sh"',
            "sync",
            "exit 0",
            "",
        ]
        return FirstBoot(host, pairing, "\n".join(lines))

    return render


def lookup(host, wait):
    deadline = time.monotonic() + wait
    while True:
        try:
            result = portable.inspect(host)
            if result:
                return result, None
            why = portable.UNRECOGNIZED_PAGE
        except socket.gaierror:
            why = "Hostname unavailable"
        except (OSError, http.client.HTTPException):
            why = "Web server unavailable"
        if time.monotonic() >= deadline:
            return None, why
        time.sleep(min(3, max(0, deadline - time.monotonic())))


def find(host, wait, interactive=False):
    host = portable.address(host)
    print(f"Looking for OctoPrint at {host}…", flush=True)
    with ui.status("Checking the OctoPrint web interface…"):
        result, why = lookup(host, wait)
    if not result:
        print(why + ". Check power and your network. Retry with spoolup find followed by the Pi’s private IP.")
        return 1
    url = f"http://{host}/"
    print(result, url, "\nConfirm this is your Pi before entering credentials.")
    if interactive and ask("Open browser? y/N").lower() == "y":
        webbrowser.open(url)
    return 0


def preflight():
    from . import macos

    try:
        target = macos.card()
    except macos.NoSDCard as exc:
        return [("○", str(exc))], None
    except ValueError as exc:
        return [("!", str(exc))], None
    except (OSError, subprocess.SubprocessError):
        return [("!", "Check SD reader access.")], None
    return [("✓", f"SD card  {target}")], target


def startup():
    if sys.platform != "darwin":
        print("Card installation requires macOS.", file=sys.stderr)
        return 1
    while True:
        with ui.status("Checking the SD card…"):
            rows, target = preflight()
            ready = target is not None
        ui.welcome(rows, ready)
        prompt = "Press Enter to continue: " if ready else "Press Enter to recheck: "
        while input(prompt).strip():
            print("Press Enter or Ctrl+C to quit.")
        if ready:
            return install(None, target)


def install(image, target=None):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Installation requires an interactive terminal.")
    from . import macos

    if target is None:
        target = macos.card()
        print("Detected", target)
    with ui.status("Preparing and verifying OctoPi…"):
        selected = portable.prepare(image)
    ui.panel(
        "2 of 4  /  Configure your Pi",
        [
            ("Account", "Created automatically. No login details to remember."),
            ("Network", "Choose Wi-Fi or leave its name blank for Ethernet."),
            ("SSH", "Key-only access. The private key stays on this computer."),
        ],
    )
    host = portable.hostname(ask("Pi hostname", "octopi"))
    try:
        socket.getaddrinfo(host + ".local", 80)
    except socket.gaierror:
        pass
    else:
        raise ValueError(
            "Hostname already resolves. Choose a different name."
        )
    network = macwifi.Network()
    if ask("Use this Mac’s current Wi-Fi with permission? y/N").lower() == "y":
        network = macwifi.request()
    ssid = network.name or input("Wi-Fi name (Enter for Ethernet): ")
    if network.name:
        print("Current network:", ascii(ssid))
    wifi = None
    if ssid:
        credential = network if network.psk else secret("Wi-Fi password", confirm=False)
        wifi = (ssid, credential, ask("Wi-Fi country", portable.region_hint()).upper())
        del credential
    del network
    script = first_boot(host, wifi)
    del wifi
    macos.engine()
    ui.review(host, target)
    approval = (
        target if ask("Erase this card and install? y/N").lower() == "y" else None
    )
    macos.write(selected, target, script, approval)
    ui.panel(
        "4 of 4  /  First boot",
        [
            ("1", "Insert the ejected card into the powered-off Pi."),
            ("2", "Connect Ethernet if selected and turn on the Pi."),
            ("3", f"Allow several minutes for {host}.local to come online."),
        ],
    )
    if ask("Press Enter to wait for OctoPrint, or type skip"):
        return 0
    return find(host, 300, True)


class AgentParser(argparse.ArgumentParser):
    """Avoid echoing invalid arguments (which may contain secrets)."""

    def error(self, message):
        from .agent import emit

        emit("error", stage="arguments", code="invalid_arguments")
        self.exit(1)


PASSLIB_VERSION = "1.7.4"


def prepare_dependencies(bootstrap, interactive):
    """Test the actual hashing backend with synthetic input before setup."""
    from .agent import emit

    try:
        import passlib
        if passlib.__version__ != PASSLIB_VERSION:
            raise ImportError
        password_hash("spoolup-preflight")
        if interactive:
            from .wizard import Wizard
        return True
    except Exception:
        pass

    if bootstrap:
        if interactive:
            print("Preparing SpoolUp dependencies…", flush=True)
        else:
            emit("progress", stage="dependencies")
        try:
            bootstrap(interactive)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    message = ("Could not prepare local dependencies. Check Python, network and checkout access. "
               "No card write or approval was attempted.")
    if interactive:
        print(message, file=sys.stderr)
    else:
        emit("error", stage="dependencies", code="dependencies_unavailable", guidance=message)
    return False


def main(argv=None, *, bootstrap=None):
    from . import interface, printer

    argv = list(sys.argv[1:] if argv is None else argv)
    legacy_json = argv[:1] == ["--json"]
    # Bare invocation and installation options share the install parser.
    install_flags = {"--agent", "--json", "--jsonl", "--network", "--hostname", "--country",
                     "--image", "--card-wait", "--wait"}
    if not argv or (argv[0].partition("=")[0] in install_flags and not {"--help", "--schema"}.intersection(argv)):
        argv = ["install", *argv]
    # Unknown first arguments belong to the default agent interface. Ordinary
    # argparse errors can echo a sensitive argument to stderr.
    other_modes = {"--wizard", "--fullscreen", "--inline", "--plain",
                   "check", "verify", "ssh", "find"}
    machine = argv[0] not in other_modes or bool(set(argv) & {"--agent", "--json", "--jsonl", "--schema"})
    parser_type = AgentParser if machine else argparse.ArgumentParser
    parser = parser_type(
        prog="spoolup", allow_abbrev=False,
        description="Run without arguments for Wi-Fi-first OctoPi setup with JSON Lines "
                    "and local Mac approvals. Use --wizard for guided setup.",
        epilog="Use spoolup help --json for command discovery or spoolup schema for JSON Schema.",
    )
    parser.add_argument(
        "--plain", action="store_true", help="Disable styled terminal output"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--wizard", "--fullscreen", action="store_true",
                      help="Open the full-screen macOS wizard")
    mode.add_argument(
        "--inline", action="store_true", help="Use scrolling setup prompts"
    )
    commands = parser.add_subparsers(dest="action")
    for name, desc in (
        ("install", "Wi-Fi-first agent installation (default on macOS)"),
        ("provision", "Fresh card through approved OctoPrint setup, USB detection and Pi health"),
        ("check", "Read-only Mac preflight and optional local image verification"),
        ("verify", "Verify a local image or fetch and verify the pinned image"),
    ):
        cmd = commands.add_parser(name, help=desc)
        cmd.add_argument("--image", type=Path, help="Uncompressed OctoPi .img")
        if name in ("install", "provision"):
            cmd.add_argument("--agent", action="store_true", help=argparse.SUPPRESS)
            cmd.add_argument("--network", choices=("wifi", "ethernet"), help="Agent network (default wifi)")
            cmd.add_argument("--hostname", help="Agent hostname (default octopi)")
            cmd.add_argument("--country", help="Two-letter Wi-Fi country for agent setup")
            cmd.add_argument("--card-wait", type=int, help="Seconds to wait for a card (default 300)")
            cmd.add_argument("--wait", type=int, help="Seconds to wait for first boot (default 300)")

    printer.add_commands(commands)
    onboarding = {
        "inspect": "Inspect first-run state over trusted SSH without changing setup",
        "onboard": "Set up OctoPrint on an existing managed Pi without a printer",
        "credentials": "Reveal the saved administrator login locally on this Mac",
        "open": "Open OctoPrint at the Pi’s .local address",
    }
    for name, description in onboarding.items():
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("--hostname", default="octopi", help="Managed hostname without .local")
        if name == "open":
            cmd.add_argument("--tunnel", action="store_true",
                             help="Use an encrypted SSH forward until interrupted")
    ssh = commands.add_parser(
        "ssh", help="Use this computer’s managed key for an installed Pi"
    )
    ssh.add_argument("host", nargs="?")
    ssh.add_argument("command", nargs=argparse.REMAINDER)
    for name, desc in (
        ("find", "Look for an OctoPrint dashboard without writing a card"),
        ("status", "Check setup options, dashboard, managed Pi, USB and OctoPrint state"),
    ):
        discover = commands.add_parser(name, help=desc)
        discover.add_argument("host", nargs="?", default="octopi")
        discover.add_argument("--wait", type=int, default=0, help="Seconds to retry")
        options = discover.add_mutually_exclusive_group()
        options.add_argument("--check-ssh", action="store_true",
                             help="Limit discovery to HTTP and a strict managed SSH no-op")
        if name == "status":
            options.add_argument("--authenticated", action="store_true",
                                 help="Use Mac approval to inspect profile and connection")
    interface.formats(parser)
    if interface.discovery(parser, argv):
        return 0
    args = parser.parse_args(argv)
    operation = args.action or "interactive"
    if args.action == "printer":
        operation += "." + args.operation
    style = "jsonl"
    if getattr(args, "json", False) and not legacy_json:
        style = "json"
    with interface.output(operation, style, approval_possible=getattr(args, "authenticated", False)):
        if getattr(args, "jsonl", False) or args.action == "status":
            args.json = True
        if getattr(args, "check_ssh", False) and not args.json:
            parser.error("--check-ssh requires machine output")
        return dispatch(args, parser, onboarding, bootstrap)


def dispatch(args, parser, onboarding, bootstrap):
    from . import printer

    if args.wizard and args.action is not None:
        parser.error("Use --wizard without a subcommand")
    if args.action == "printer":
        return printer.run(args)
    if args.action in onboarding:
        from . import onboarding as setup_flow

        return setup_flow.run(args)
    if args.action in ("install", "provision"):
        if args.action == "provision" and (args.inline or args.plain):
            parser.error("Use provision in agent mode")
        if args.inline or args.plain:
            if args.agent or args.json or any(value is not None for value in (
                args.network, args.hostname, args.country, args.card_wait, args.wait
            )):
                parser.error("Agent options cannot be combined with inline setup")
        else:
            args.json = True
            if args.network == "ethernet" and args.country is not None:
                parser.error("--country only applies to Wi-Fi")
            args.network = args.network or "wifi"
            args.hostname = "octopi" if args.hostname is None else args.hostname
            args.card_wait = 300 if args.card_wait is None else args.card_wait
            args.wait = 300 if args.wait is None else args.wait
    machine = getattr(args, "json", False)
    if machine and (getattr(args, "wait", 0) < 0 or getattr(args, "card_wait", 0) < 0):
        parser.error("Wait times must be nonnegative")
    if (args.action in (None, "install", "provision") and sys.platform == "darwin" and os.geteuid() != 0
            and (args.action or (sys.stdin.isatty() and sys.stdout.isatty()))):
        try:
            if not prepare_dependencies(bootstrap, interactive=not machine):
                return 1
        except KeyboardInterrupt:
            if machine:
                from .agent import emit

                emit("interrupted", stage="dependencies")
            return 130
    if machine:
        from . import agent

        return agent.run(args, first_boot, lookup)
    ui.configure(args.plain)
    try:
        if args.action == "ssh":
            return access.connect(args.host, args.command)
        if args.action in ("find", "status"):
            return find(args.host, args.wait)
        if args.action == "check":
            from . import macos

            target = macos.card()
            macos.engine()
            print("Imager signature and version verified. Detected", target)
            if args.image:
                print("Verified", portable.prepare(args.image))
            return 0
        if args.action == "verify":
            with ui.status("Checking the OctoPi image…"):
                verified = portable.prepare(args.image)
            ui.panel(
                "Verified",
                [("Image", str(verified)), ("SHA-256", "Matches the pinned release")],
            )
            return 0
        if args.action is None:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                parser.print_help()
                return 0
            if args.wizard and ui.console and sys.platform == "darwin":
                try:
                    from .wizard import Wizard
                except ModuleNotFoundError as exc:
                    if exc.name != "textual":
                        raise
                else:
                    Wizard(preflight, first_boot).run()
                    return 0
            return startup()
        return install(args.image)
    except (EOFError, KeyboardInterrupt):
        print(
            "\nInterrupted. If writing started, verify the card before use.",
            file=sys.stderr,
        )
        return 130
    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
        getpass.GetPassWarning,
    ) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
