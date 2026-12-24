"""Built-in SD reader only. No raw writes or privilege escalation."""

import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from . import ui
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
    return plistlib.loads(subprocess.check_output(args))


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


def write(image, target, script, approval, report=None):
    if not isinstance(approval, Card) or approval != target:
        raise ValueError("Cancelled. No write attempted.")
    engine()
    verify(image)
    if card() != target:
        raise ValueError("Card changed. Review the target again.")
    if callable(script):
        script = script()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "firstrun.sh"
        path.write_text(script, encoding="utf8")
        path.chmod(0o600)
        if card() != target:
            raise ValueError("Card changed. Review the target again.")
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
        with (
            nullcontext(report) if report else ui.progress() as display,
            subprocess.Popen(
                args,
                env=writer_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            ) as proc,
        ):
            for line in proc.stdout:
                # Imager 2.1.0 clears the progress line even when stderr is piped.
                line = re.sub(r"\x1b\[[0-9;]*[Km]", "", line)
                if "privileged helper is not available" in line.lower():
                    failure = "Imager could not use device authorization. No retry. Do not boot this card."
                elif (
                    "authorization cancelled" in line.lower()
                    or "not given permission to write" in line.lower()
                ):
                    failure = "Drive approval was declined. No retry will be attempted."
                elif "authorization failed" in line.lower():
                    failure = "macOS could not authorize access to this SD card. No automatic retry."
                elif "failed to unmount disk" in line.lower():
                    failure = "Close apps using the SD card before trying again."
                if line.strip() == "Write successful.":
                    done = True
                match = re.search(r"(Writing|Verifying):.*?\]\s*(\d{1,3})\s*%", line)
                if match:
                    display(match[1], int(match[2]))
        if proc.returncode or not done:
            if proc.returncode == 0:
                raise ValueError(
                    "Imager exited normally but the completion message was missing. Check the boot files before retrying."
                )
            raise ValueError(
                failure
                or f"Imager exited with status {proc.returncode}. Do not boot this card. No automatic retry."
            )
    for _ in range(8):
        if target.name not in disks()["AllDisks"]:
            if report is None:
                print("\nImager finished and the card is ejected.")
            return
        time.sleep(1)
    raise ValueError(
        "Write succeeded. Eject in Finder before removal, then use find. No rewrite needed."
    )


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
