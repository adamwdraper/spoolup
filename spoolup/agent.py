"""JSON Lines interface. Never serialize raw exceptions, card labels or Wi-Fi data."""

import os
import re
import socket
import subprocess
import sys
import time

from . import access, macos, portable, report, wifi
from .interface import event as emit


def required(action, **fields):
    emit("action_required", action=action, **fields)
    return 2


def discover(host, wait, lookup, *, installed=False, check_ssh=False, provision=False):
    address = portable.address(host)
    if check_ssh and not address.endswith(".local"):
        return required("use_managed_hostname")
    if installed:
        emit("progress", stage="discovery", hostname=address)
    report.observe(dashboard="unknown")
    result, _ = lookup(address, wait)
    report.observe(dashboard="verified" if result else "failed")
    if not result:
        if installed:
            return required("retry_discovery", hostname=address, card_ejected=True,
                            guidance="Card ejected. Retry discovery only. Do not write the card again.")
        return required("retry_discovery", hostname=address)
    if provision:
        from .provision import finish

        return finish(host)
    if check_ssh:
        report.observe(pi_identity="unknown")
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
             hostname=address, next_action="onboard", page=result)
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


def write_progress():
    """Forward the first sample in each ten-percent interval, per stage."""
    previous, bucket = None, -1

    def update(name, percent):
        nonlocal previous, bucket
        if not 0 <= percent <= 100:
            return
        if name != previous or percent // 10 > bucket:
            previous, bucket = name, percent // 10
            emit("progress", stage=name.lower(), percent=percent)

    return update


def run(args, first_boot, lookup):
    stage = "arguments"
    try:
        if args.action == "status" and not args.check_ssh:
            from . import status

            stage = "discovery"
            return status.run(args, lookup)
        if args.action in ("find", "status"):
            return discover(args.host, args.wait, lookup, check_ssh=args.check_ssh)
        if args.action == "verify":
            stage = "image"
            from .interface import SINK
            portable.prepare(args.image, notify=lambda msg: SINK.get() and emit(
                "progress", stage="download" if msg.startswith("Downloading") else "image"))
            emit("complete", image_verified=True)
            return 0
        if sys.platform != "darwin":
            emit("error", stage="platform", code="macos_required")
            return 1
        if args.action in ("install", "provision") and os.geteuid() == 0:
            emit("error", stage="platform", code="run_as_user")
            return 1

        if args.action == "provision":
            from .provision import existing

            host = portable.hostname(args.hostname)
            if existing(host):
                return required("existing_installation", guidance="A managed profile exists. Run status to resume. Do not reflash.")
        stage = "card"
        card = wait_card(0 if args.action == "check" else args.card_wait)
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
        report.changed("uncertain")
        macos.write(image, card, script, card, report=write_progress())
        report.changed("partial", card_ejected=True)
        stage = "discovery"
        emit("waiting", action="move_card_and_power_on", card_ejected=True,
             network=args.network)
        return discover(host, args.wait, lookup, installed=True, provision=args.action == "provision")
    except macos.WriteFailure as exc:
        if exc.code in ("recheck_imager", "recheck_image", "recheck_card", "prepare_first_boot",
                        "launch_imager", "authorization_declined", "authorization_unavailable",
                        "authorization_failed", "unmount_failed"):
            report.changed("not_started")
        elif exc.code == "verification_failed":
            report.changed("failed")
        elif exc.code == "pairing_save_failed":
            report.changed("partial")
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
