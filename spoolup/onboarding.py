"""Resumable first-run setup. No direct disk access or printer commands."""

import contextlib
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import agent, portable
from .transport import Intervention, Session, tunnel


def helper():
    source = Path(__file__).with_name("Account.m")
    version = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    root = Path.home() / "Library/Caches/local.spoolup.account" / version
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    binary = root / "Account"
    if not binary.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            target = Path(tmp) / "Account"
            subprocess.run(["/usr/bin/clang", "-fobjc-arc", "-framework", "AppKit",
                            "-framework", "Security", "-framework", "LocalAuthentication",
                            str(source), "-o", str(target)], check=True, capture_output=True)
            os.replace(target, binary)
    return binary


def dialog(host, operation):
    # Keep the secret off stdout even if the native helper is launched directly.
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as source:
        with os.fdopen(writer, "wb"):
            result = subprocess.run([str(helper()), operation, host],
                                    env=dict(os.environ, SPOOLUP_FD=str(writer)), pass_fds=(writer,),
                                    stdin=subprocess.DEVNULL, capture_output=True)
        password = source.read(1024).decode("utf-8")
    if result.returncode == 2:
        raise KeyboardInterrupt
    if result.returncode == 3:
        raise Intervention("existing_account", "No matching saved login. Use the existing "
                           "OctoPrint login in your browser. No account was replaced.")
    if result.returncode:
        raise Intervention("check_keychain", "Check Mac authentication and Keychain access.")
    return password


def first_run(api):
    page = api.request("/")
    if not re.search(r'var VERSION\s*=\s*"2\.0\.3";', page):
        raise Intervention("unsupported_version", "Expected OctoPrint 2.0.3. Use browser setup.")
    return re.search(r'var CONFIG_FIRST_RUN\s*=\s*(true|false);', page)[1] == "true"


def wizard(api):
    state = api.request("/api/setup/wizard")
    core = state["corewizard"]
    if core["version"] != 4 or "tracking" not in state:
        raise Intervention("review_wizard", "Unexpected wizard version. Review in OctoPrint.")
    for name, item in state.items():
        if not item["required"] or item["ignored"]:
            continue
        if name in ("tracking", "corewizard", "backup", "classicwebcam"):
            continue
        if name == "softwareupdate" and "update" in item["details"]:
            continue  # Leave optional upgrades to the owner.
        raise Intervention("review_wizard", "An additional setup step needs browser review.")
    return core["details"], state["tracking"]["required"]


def needs_account(details):
    needed = details["acl"]["required"]
    if type(needed) is not bool:
        raise ValueError
    return needed


def configure(api, host, create):
    agent.emit("waiting", action="approve_account_setup",
               guidance="Review setup on your Mac. Keep passwords out of chat.")
    password = dialog(host, "create" if create else "resume")
    if not password or (create and not first_run(api)) or needs_account(wizard(api)[0]) != create:
        raise Intervention("inspect_again", "Setup changed. Inspect again before continuing.")
    if create:
        agent.emit("progress", stage="creating_administrator")
        api.request("/plugin/corewizard/acl", {"user": "admin", "pass1": password, "pass2": password})
    else:
        api.request("/login/")  # Fetch a fresh CSRF cookie for resumption.
    try:
        login = api.request("/api/login", {"user": "admin", "pass": password})
        if login["name"] != "admin" or "admins" not in login["groups"]:
            raise Intervention("review_login", "Verify the saved administrator login locally.")
        details, tracking = wizard(api)
        if needs_account(details) or not first_run(api):
            raise Intervention("inspect_again", "Account state changed. Inspect again.")
        agent.emit("progress", stage="configuring_octoprint")
        settings = api.request("/api/settings")
        desired = {}
        for key in ("onlineCheck", "pluginBlocklist"):
            pending = details[key.lower()]["required"]
            desired[key] = {"enabled": True if pending else settings["server"][key]["enabled"]}
        enabled = False if tracking else settings["plugins"]["tracking"]["enabled"]
        expected = {"server": desired, "plugins": {"tracking": {"enabled": enabled}}}
        if any(type(v["enabled"]) is not bool for v in desired.values()) or type(enabled) is not bool:
            raise ValueError
        api.request("/api/settings", expected)
        verify_settings(api, expected)
        details, tracking = wizard(api)
        if tracking or any(details[k]["required"] for k in ("acl", "onlinecheck", "pluginblocklist")):
            raise Intervention("review_settings", "OctoPrint still requires a setup choice.")
        if not first_run(api):
            raise Intervention("inspect_again", "Setup changed. Inspect again.")
        agent.emit("progress", stage="finishing_wizard")
        api.request("/api/setup/wizard", {"handled": ["corewizard", "tracking"]})
        verify_settings(api, expected)
        if first_run(api) or wizard(api)[1] or api.request("/api/currentuser")["name"] != "admin":
            raise Intervention("verify_setup", "Review the installation in OctoPrint.")
    finally:
        with contextlib.suppress(Exception):
            api.request("/api/logout", {})


def verify_settings(api, expected):
    actual = api.request("/api/settings")
    for section, values in expected.items():
        for key, value in values.items():
            if actual[section][key]["enabled"] is not value["enabled"]:
                raise Intervention("review_settings", "A saved preference could not be verified.")


def run(args):
    try:
        host = portable.hostname(args.hostname)
        if sys.platform != "darwin" or os.geteuid() == 0:
            return agent.required("use_installation_mac")
        if args.action == "credentials":
            dialog(host, "show")
            agent.emit("complete", login_shown_locally=True)
            return 0
        url = f"http://{host}.local/"
        if args.action == "open":
            if not args.tunnel:
                subprocess.run(["/usr/bin/open", url], check=True, capture_output=True)
                agent.emit("complete", url=url, identity_verified=False, encrypted=False,
                           guidance="Use this HTTP address only on a trusted network. "
                                    "For encrypted access use spoolup open --tunnel.")
                return 0
            with tunnel(host, browser=True) as (address, ssh):
                subprocess.run(["/usr/bin/open", "http://" + address + "/"], check=True,
                               capture_output=True)
                agent.emit("waiting", action="using_tunnel",
                           guidance="Keep this process running while browsing. Interrupt to close the tunnel.")
                try:
                    if ssh.wait():
                        raise Intervention("connection_closed", "The secure browser connection ended.")
                except KeyboardInterrupt:
                    pass
            agent.emit("complete", tunnel_closed=True)
            return 0
        inspect = args.action == "inspect"
        if not inspect:
            agent.emit("progress", stage="verifying_device",
                       guidance="Checking that this is the Pi prepared by this Mac.")
        with tunnel(host, askpass=None if inspect else helper()) as endpoint:
            api = Session(endpoint)
            report = dict(identity_verified=True)
            try:
                fresh = first_run(api)
            except Intervention as error:
                if error.args[0] != "login_required":
                    raise
                # An interrupted first run also redirects to login after ACL creation.
                # Only the still-open wizard allows anonymous inspection at this point.
                try:
                    details, tracking = wizard(api)
                except Intervention as denied:
                    if denied.args[0] != "login_required":
                        raise
                    agent.emit("complete", **report, login_required=True,
                               next_action="open", guidance="Login required. Existing setup left unchanged.")
                    return 0
                if needs_account(details):
                    raise Intervention("review_login", "Unexpected login screen. Review in OctoPrint.")
                report.update(first_run=True, login_required=True)
            else:
                report.update(version="2.0.3", first_run=fresh)
                if not fresh:
                    agent.emit("complete", **report, next_action="open",
                               guidance="First run already ended. Existing setup left unchanged.")
                    return 0
                details, tracking = wizard(api)
            create = needs_account(details)
            if inspect:
                agent.emit("complete", **report, administrator_needed=create,
                           tracking_choice_needed=tracking, next_action="onboard",
                           guidance="Run spoolup onboard on the installation Mac. No printer needed.")
                return 0
            configure(api, host, create)
            agent.emit("complete", identity_verified=True, first_run=False,
                       octoprint_configured=True, credentials="macos_keychain",
                       printer_setup="pending", next_action="printer_detect", username="admin", url=url,
                       guidance="Tell the user their OctoPrint username is admin. For printer setup run spoolup printer detect. Open the .local address "
                                "on a trusted network. The password is saved in Mac Keychain.")
            return 0
    except Intervention as exc:
        return agent.required(exc.args[0], guidance=exc.args[1])
    except KeyboardInterrupt:
        agent.emit("cancelled")
        return 2
    except Exception:
        # Transport, decoding and helper exceptions may include secret data.
        return agent.required("inspect_again", guidance="Unable to verify setup. Check OctoPrint "
                              "and Mac developer tools, then inspect. Never reflash or reset credentials.")
