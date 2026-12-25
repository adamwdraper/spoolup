"""Built-in SD reader only. No raw writes or privilege escalation."""

import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from . import pairing, ui
from .portable import IMAGE_HASH, verify

APP = "/Applications/Raspberry Pi Imager.app"
ENGINE = APP + "/Contents/MacOS/rpi-imager"


def engine():
    if sys.platform != "darwin":
        raise ValueError(
            "Card writing requires macOS. Use verify or find on this host."
        )
    policy = 'anchor apple generic and identifier "com.raspberrypi.rpi-imager" and certificate leaf[subject.OU] = "8RDZTRXE62"'
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", "-R=" + policy, APP],
        check=True,
    )
    version = subprocess.check_output(
        [ENGINE, "--cli", "--version"], stderr=subprocess.STDOUT
    )
    if b"Raspberry Pi Imager v2.1.0" not in version.splitlines():
        raise ValueError("Install official Raspberry Pi Imager 2.1.0 in Applications.")


def plist(*args):
    return plistlib.loads(subprocess.check_output(args, stderr=subprocess.DEVNULL))


def disks():
    return plist("/usr/sbin/diskutil", "list", "-plist", "physical")


@dataclass(frozen=True)
class Card:
    name: str
    label: str
    size: int
    token: int

    def __str__(self):
        return f"{ascii(self.label)}  {self.size / 1e9:.1f} GB  /dev/{self.name}"


class NoSDCard(ValueError):
    """No Secure Digital media detected."""


def card():
    tokens = {
        d.get("BSD Name"): d.get("IORegistryEntryID")
        for d in plist("/usr/sbin/ioreg", "-a", "-r", "-c", "IOMedia", "-d", "1")
    }
    options = []
    detected = False
    for disk in disks()["AllDisksAndPartitions"]:
        name = disk["DeviceIdentifier"]
        if not re.fullmatch(r"disk[0-9]+", name) or not tokens.get(name):
            continue
        info = plist("/usr/sbin/diskutil", "info", "-plist", name)
        if info.get("BusProtocol") == "Secure Digital":
            detected = True
        if (
            info.get("DeviceIdentifier") == name
            and info.get("OSInternalMedia") is False
            and info.get("BusProtocol") == "Secure Digital"
            and info.get("VirtualOrPhysical") == "Physical"
            and all(
                info.get(k) is True
                for k in ("WholeDisk", "RemovableMedia", "WritableMedia")
            )
            and info.get("TotalSize", 0) >= 8_000_000_000
        ):
            labels = [
                p["VolumeName"]
                for p in disk.get("Partitions", [])
                if p.get("VolumeName")
            ]
            options.append(
                Card(
                    name,
                    ", ".join(labels) or "SD card",
                    info["TotalSize"],
                    tokens[name],
                )
            )
    if len(options) != 1:
        error = ValueError if detected else NoSDCard
        raise error(
            "Insert exactly one writable SD card (8 GB or larger) in the built-in reader."
        )
    return options[0]


def writer_environment():
    # Imager 2.1.0's built-in device-specific Authorization Services path.
    # Scope the choice to this child. Never elevate the wizard or retry automatically.
    return dict(os.environ, RPI_IMAGER_USE_LEGACY_AUTHOPEN="1")


# Only these fixed diagnostics may cross the JSON boundary.
WRITE_MESSAGES = {
    "recheck_imager": "Imager validation failed before writing.",
    "recheck_image": "Image verification failed before writing.",
    "recheck_card": "Card changed or became unavailable. Review the target again.",
    "prepare_first_boot": "Could not prepare SSH and login settings. Imager did not start.",
    "pairing_save_failed": "Imager reported success but pairing could not be saved. Stop before booting. Do not retry automatically.",
    "launch_imager": "Could not launch Imager. No write attempted.",
    "authorization_unavailable": "Imager could not use device authorization. No retry. Do not boot this card.",
    "authorization_declined": "Drive approval was declined. No retry will be attempted.",
    "authorization_failed": "macOS could not authorize access to this SD card. No automatic retry.",
    "unmount_failed": "Close apps using the SD card before trying again.",
    "verification_failed": "Imager could not verify the card. Do not boot it.",
    "imager_failed": "Imager failed. Do not boot this card. No automatic retry.",
    "completion_missing": "Imager exited normally but the completion message was missing. Do not boot this card.",
    "ejection_unconfirmed": "Imager reported success. Confirm safe ejection in Finder before removal. Do not rewrite.",
}


class WriteFailure(ValueError):
    def __init__(self, code, exit_status=None):
        self.code = code
        self.exit_status = exit_status
        super().__init__(WRITE_MESSAGES[code])


@contextmanager
def writing_step(code):
    try:
        yield
    except Exception as exc:
        raise WriteFailure(code) from exc


def recheck_card(target):
    with writing_step("recheck_card"):
        if card() != target:
            raise ValueError("Card changed")


def write(image, target, script, approval, report=None):
    if not isinstance(approval, Card) or approval != target:
        raise ValueError("Cancelled. No write attempted.")
    with writing_step("recheck_imager"):
        engine()
    with writing_step("recheck_image"):
        verify(image)
    recheck_card(target)
    if callable(script):
        with writing_step("prepare_first_boot"):
            script = script()
    boot = script if isinstance(script, pairing.FirstBoot) else None
    with tempfile.TemporaryDirectory() as tmp, (
        pairing.stage(boot) if boot else nullcontext()
    ) as publish:
        path = Path(tmp) / "firstrun.sh"
        path.write_text(boot.script if boot else script, encoding="utf8")
        path.chmod(0o600)
        recheck_card(target)
        if report is None:
            print(
                "Starting Imager. Check for macOS approval. Keep the card inserted.",
                flush=True,
            )
        args = [
            ENGINE,
            "--cli",
            "--sha256",
            IMAGE_HASH,
            "--first-run-script",
            str(path),
            str(image),
            "/dev/" + target.name,
        ]
        done = False
        failure = None
        with writing_step("launch_imager"):
            process = subprocess.Popen(
                args,
                env=writer_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            )
        with process as proc, (nullcontext(report) if report else ui.progress()) as display:
            for line in proc.stdout:
                # Imager 2.1.0 clears the progress line even when stderr is piped.
                line = re.sub(r"\x1b\[[0-9;]*[Km]", "", line)
                if "privileged helper is not available" in line.lower():
                    failure = "authorization_unavailable"
                elif (
                    "authorization cancelled" in line.lower()
                    or "not given permission to write" in line.lower()
                ):
                    failure = "authorization_declined"
                elif "authorization failed" in line.lower():
                    failure = "authorization_failed"
                elif "failed to unmount disk" in line.lower():
                    failure = "unmount_failed"
                elif "verification failed" in line.lower():
                    failure = "verification_failed"
                if line.strip() == "Write successful.":
                    done = True
                match = re.search(r"(Writing|Verifying):.*?\]\s*(\d{1,3})\s*%", line)
                if match:
                    display(match[1], int(match[2]))
        if proc.returncode or failure or not done:
            code = failure or ("imager_failed" if proc.returncode else "completion_missing")
            raise WriteFailure(code, proc.returncode)
        # A verified card still needs its pairing secret if ejection is delayed.
        if publish:
            with writing_step("pairing_save_failed"):
                publish()
    with writing_step("ejection_unconfirmed"):
        for _ in range(8):
            if target.name not in disks()["AllDisks"]:
                if report is None:
                    print("\nImager finished and the card is ejected.")
                return
            time.sleep(1)
        raise TimeoutError


def discovery_ready():
    """Local configuration only. The Pi may still be powered off."""

    def read(flag):
        return subprocess.check_output(
            ["/usr/sbin/scutil", flag], timeout=4, stderr=subprocess.DEVNULL, text=True
        )

    resolvers = re.split(r"resolver #\d+", read("--dns"))
    mdns = any(
        re.search(r"domain\s*:\s*local\s*$", r, re.M)
        and re.search(r"options\s*:\s*mdns\b", r)
        for r in resolvers
    )
    active = re.search(r"Network interfaces:[ \t]+[a-z]+\d+", read("--nwi"))
    return bool(mdns and active)


def confirm_erase(card, host, network):
    """Only the local user can approve. Keep the disk description out of JSON."""
    dialog = """
    on run argv
        set response to display dialog (item 1 of argv) with title "SpoolUp" buttons {"Cancel", "Erase & Install"} default button "Cancel" cancel button "Cancel" with icon caution
        return button returned of response
    end run
    """
    message = (f"Install OctoPi for {host}.local using {network}?\n\n"
               f"All partitions on this SD card will be erased.\n{card}")
    result = subprocess.run(
        ["/usr/bin/osascript", "-e", dialog, message],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
    )
    if result.returncode and "(-128)" in result.stderr:
        return False
    result.check_returncode()
    return result.stdout.strip() == "Erase & Install"
