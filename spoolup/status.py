"""A live snapshot. No pairing, workflow storage or printer actions."""

import os
import sys

from . import access, agent, health, macos, onboarding, portable, printer, report
from .transport import Intervention, Session, tunnel


def authenticated(host, device, octoprint, usb):
    with printer.login(host) as api:
        octoprint.update(first_run=False, version="2.0.3", authenticated=True)
        report.observe(octoprint="verified", connection="unknown")
        current = api.request("/api/connection")["current"]
        state = current["state"]
        usb["connection"] = report.public_state(state)
        if state in report.CONNECTION_ERRORS:
            report.observe(connection="failed")
        if state not in ("Offline", "Operational"):
            return
        report.observe(connection="untested" if state == "Offline" else "verified")
        if not device:
            return
        try:
            profile = printer.checked_profile(api, device)
        except Intervention as exc:
            if exc.args[0] not in printer.PROFILE_ERRORS:
                raise
            usb["profile_verified"] = False
            usb["profile_issue"] = exc.args[0]
            return
        usb.update(profile_verified=True, model=profile["model"])
        if state == "Offline":
            return
        matches = (current["connector"] == "serial" and current["profile"] == profile["id"]
                   and current["parameters"].get("port") == device["port"])
        usb["connection_matches"] = matches
        if not matches:
            report.observe(connection="failed")


def managed(host, authenticate, facts):
    try:
        profile = access.checked_profile(host)
    except FileNotFoundError:
        # An incomplete profile can still contain keys or pending pairing data.
        try:
            access.directory(host).lstat()
        except FileNotFoundError:
            facts["installation"]["managed_profile"] = False
            return
        raise Intervention("check_managed_access", "Review the incomplete SSH profile. Do not reinstall.")
    facts["installation"]["managed_profile"] = True
    pi = facts["pi"]
    pi["pairing_pending"] = os.path.lexists(profile.parent / "pairing")
    pi["host_key_pinned"] = (profile.parent / "known_hosts").is_file()
    if pi["pairing_pending"] or (not authenticate and not pi["host_key_pinned"]):
        return

    report.observe(pi_identity="unknown")
    devices = printer.devices(host)
    report.observe(pi_identity="verified")
    facts["pi"]["identity_verified"] = True
    usb = facts["printer"]
    usb["candidates"] = [printer.candidate(d) for d in devices]
    device = devices[0] if len(devices) == 1 else None
    facts["health"] = health.check(printer.remote, host, device)
    if "octoprint_service_not_active" in facts["health"]["current_issues"]:
        return
    octoprint = facts["octoprint"]
    report.observe(octoprint="unknown")
    if authenticate:
        return authenticated(host, device, octoprint, usb)
    with tunnel(host) as endpoint:
        octoprint.update(onboarding.inspect_api(Session(endpoint)))
    report.observe(octoprint="verified")


def card_status():
    try:
        macos.card()
    except macos.NoSDCard:
        return "absent"
    except ValueError:
        return "unsuitable"
    except Exception:
        return "unknown"
    return "detected"


def run(args, lookup):
    address = portable.address(args.host)
    local = address.endswith(".local")
    if args.authenticated and not local:
        return agent.required("use_managed_hostname")
    report.observe(dashboard="unknown")
    page, reason = lookup(address, args.wait)
    report.observe(dashboard="verified" if page else "failed")
    facts = dict(hostname=address, page=page, identity_verified=False,
                 installation=dict(managed_profile=None, sd_card=None),
                 pi=dict(identity_verified=False, pairing_pending=None, host_key_pinned=None), health=None,
                 octoprint=dict(first_run=None, version=None, login_required=None, authenticated=False),
                 printer=dict(candidates=None, connection=None, profile_verified=None,
                              connection_matches=None, communication_verified=False))
    if page:
        facts["url"] = f"http://{address}/"
    if local and sys.platform == "darwin" and os.geteuid() != 0:
        try:
            managed(address.removesuffix(".local"), args.authenticated, facts)
        except Intervention as exc:
            return agent.required(exc.args[0], guidance=exc.args[1], **facts)
        except Exception:
            return agent.required("check_managed_access", **facts)

    # Only probe media on first contact. A completed snapshot grants no authorization.
    installation = facts["installation"]
    if (not page and not args.authenticated and installation["managed_profile"] is False
            and reason != portable.UNRECOGNIZED_PAGE):
        installation["sd_card"] = card_status()
    elif "octoprint_service_not_active" in (facts["health"] or {}).get("current_issues", []):
        return agent.required("check_octoprint_service", **facts)
    elif args.authenticated and not facts["octoprint"]["authenticated"]:
        return agent.required("pair_pi" if facts["pi"]["pairing_pending"] else "use_installation_mac", **facts)
    elif not page:
        return agent.required("retry_discovery", guidance="An unreachable dashboard does not justify a reflash.", **facts)
    agent.emit("complete", **facts)
    return 0
