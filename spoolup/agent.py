"""JSON Lines interface. Never serialize raw exceptions, card labels or Wi-Fi data."""

import json
import os
import re
import socket
import subprocess
import sys
import time

from . import access, macos, portable, wifi


def emit(status, **fields):
    print(json.dumps({"status": status, **fields}), flush=True)


def required(action, **fields):
    emit("action_required", action=action, **fields)
    return 2


def discover(host, wait, lookup, *, installed=False, check_ssh=False):
    address = portable.address(host)
    if check_ssh and not address.endswith(".local"):
        return required("use_managed_hostname")
    if installed:
        emit("progress", stage="discovery", hostname=address)
    result, _ = lookup(address, wait)
    if not result:
        if installed:
            return required("retry_discovery", hostname=address, card_ejected=True)
        return required("retry_discovery", hostname=address)
    if check_ssh:
        try:
            connected = access.check_ssh(address.removesuffix(".local"))
        except (OSError, ValueError, subprocess.SubprocessError):
            connected = False
        if not connected:
            return required("check_ssh_trust_or_connection", hostname=address)
        emit("complete", url=f"http://{address}/", identity_verified=False,
             ssh_verified=True, next_action="confirm_device", page=result)
        return 0
    if installed:
        emit("complete", url=f"http://{address}/", identity_verified=False,
             next_action="onboard", guidance="Continue with spoolup onboard --hostname "
             + host.removesuffix(".local") + ". No printer needed.", page=result)
        return 0
    emit("complete", url=f"http://{address}/", identity_verified=False,
         next_action="confirm_device", page=result)
    return 0


def wait_card(seconds):
    deadline = time.monotonic() + seconds
    prompted = False
    while True:
        try:
            return macos.card()
        except macos.NoSDCard:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if not prompted:
                emit("waiting", action="insert_sd_card")
                prompted = True
            time.sleep(min(1, remaining))


def run(args, first_boot, lookup):
    stage = "arguments"
    try:
        if args.action in ("find", "status"):
            return discover(args.host, args.wait, lookup, check_ssh=args.check_ssh)
        if args.action == "verify":
            stage = "image"
            portable.prepare(args.image, notify=lambda _: None)
            emit("complete", image_verified=True)
            return 0
        if sys.platform != "darwin":
            emit("error", stage="platform", code="macos_required")
            return 1
        if args.action == "install" and os.geteuid() == 0:
            emit("error", stage="platform", code="run_as_user")
            return 1

        stage = "card"
        card = wait_card(args.card_wait if args.action == "install" else 0)
        if card is None:
            return required("insert_sd_card")
        disk = {"device": "/dev/" + card.name, "size_bytes": card.size}
        stage = "imager"
        macos.engine()
        if args.action == "check":
            if args.image:
                stage = "image"
                portable.prepare(args.image, notify=lambda _: None)
            emit("complete", **disk, imager_verified=True, image_verified=bool(args.image))
            return 0

        stage = "hostname"
        host = portable.hostname(args.hostname)
        try:
            socket.getaddrinfo(host + ".local", 80)
        except socket.gaierror as exc:
            if exc.errno not in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", -5)):
                raise
        else:
            return required("choose_hostname")

        stage = "image"
        emit("progress", stage=stage)
        image = portable.prepare(args.image, notify=lambda msg: emit(
            "progress", stage="download" if msg.startswith("Downloading") else "image"
        ))
        stage = "card"
        if macos.card() != card:
            return required("review_changed_card")

        stage = "network"
        settings = None
        network = "Ethernet"
        if args.network == "wifi":
            country = (args.country or portable.region_hint()).upper()
            if not re.fullmatch("[A-Z]{2}", country):
                return required("specify_country")
            emit("waiting", action="authorize_wifi")
            current = wifi.request()
            if not current.name or not current.psk:
                return required("wifi_import_unavailable")
            settings = (current.name, current, country)
            network = f"Wi-Fi ({country})"
        script = first_boot(host, settings)
        stage = "card"
        if macos.card() != card:
            return required("review_changed_card")
        stage = "approval"
        emit("waiting", action="approve_erase", **disk, hostname=host + ".local",
             network=args.network, image_verified=True)
        if not macos.confirm_erase(card, host, network):
            emit("cancelled", stage=stage)
            return 2

        stage = "write"
        emit("waiting", action="authorize_disk")
        macos.write(image, card, script, card, report=lambda name, pct: emit(
            "progress", stage=name.lower(), percent=pct
        ))
        stage = "discovery"
        emit("waiting", action="move_card_and_power_on", card_ejected=True,
             network=args.network)
        return discover(host, args.wait, lookup, installed=True)
    except macos.WriteFailure as exc:
        fields = {}
        if type(exc.exit_status) is int:
            fields["imager_exit_status"] = exc.exit_status
        emit("error", stage=stage, code=exc.code, guidance=macos.WRITE_MESSAGES[exc.code], **fields)
        return 1
    except KeyboardInterrupt:
        emit("interrupted", stage=stage)
        return 130
    except Exception:
        # Driver and filesystem errors can include sensitive paths and device data.
        emit("error", stage=stage, code={
            "write": "write_or_ejection_unconfirmed",
            "discovery": "discovery_failed",
        }.get(stage, stage + "_failed"))
        return 1
