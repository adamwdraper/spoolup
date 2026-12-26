"""No disk devices or platform-specific commands here."""

import hashlib
import http.client
import ipaddress
import locale
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from contextvars import ContextVar
from pathlib import Path

# Scoped to the current setup invocation. Other clients keep their usual copy path.
DOWNLOAD_PROGRESS = ContextVar("download_progress", default=None)


def copy_download(response, out):
    progress = DOWNLOAD_PROGRESS.get()
    if progress is None:
        return shutil.copyfileobj(response, out)
    total = response.headers.get("Content-Length", "")
    total = int(total) if total.isdecimal() and int(total) > 0 else None
    received = 0
    while chunk := response.read(1024 * 1024):
        out.write(chunk)
        received += len(chunk)
        progress(received, total)


BUILD = "1.1.0-2.0.3-20261208112840"
NAME = f"octopi-{BUILD}.img"
URL = f"https://github.com/OctoPrint/OctoPi-UpToDate/releases/download/{BUILD}/{NAME[:-4]}.zip"
ZIP_HASH = "440e94a55a71902591305400b8bcfb39a27adbd6b0e3b470e969c0c861e84191"
IMAGE_HASH = "a8146b8f8afe537ff15e8c285bed30e708a7ebd53edbd9fc4eb747aec61101c1"


def verify(path, expected=IMAGE_HASH):
    if not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(
            f"SHA-256 mismatch for {path}. Check the pinned image version."
        )
    return path


def prepare(path=None, notify=print):
    if path:
        return verify(path.expanduser().resolve())
    folder = Path.home() / ".cache" / "octopi-setup"
    if os.sys.platform == "darwin":
        folder = Path.home() / "Library/Caches/local.octopi.setup"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / NAME
    if target.exists():
        notify("Preparing OctoPi…")
        return verify(target)
    notify("Downloading OctoPi…")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / "octopi.zip"
        with (
            urllib.request.urlopen(URL, timeout=90) as response,
            archive.open("wb") as out,
        ):
            copy_download(response, out)
        notify("Preparing OctoPi…")
        with zipfile.ZipFile(verify(archive, ZIP_HASH)) as z:
            raw = Path(tmp) / NAME
            with z.open(NAME) as f, raw.open("xb") as out:
                shutil.copyfileobj(f, out)
        verify(raw).replace(target)
    return target


def hostname(name):
    if not re.fullmatch(r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", name):
        raise ValueError("Choose a lowercase hostname without the .local suffix.")
    return name


def address(name):
    name = name.strip().lower()
    try:
        ip = ipaddress.IPv4Address(name)
    except ValueError:
        return hostname(name.removesuffix(".local")) + ".local"
    if not any(
        ip in ipaddress.ip_network(net)
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise ValueError("Enter a private IPv4 address or .local hostname.")
    return str(ip)


UNRECOGNIZED_PAGE = "No recognized OctoPrint page"


def identify(page):
    page = page.lower()
    if b"data-octoprint-version=" in page and b"octoprint-container" in page:
        return "OctoPrint dashboard"
    if b"<title>octoprint login</title>" in page and b"login-form" in page:
        return "OctoPrint login (possibly already configured)"
    return None


def inspect(name):
    conn = http.client.HTTPConnection(address(name), timeout=4)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if response.status == 302 and response.getheader("Location", "").startswith("/login/?"):
            # Configured OctoPrint redirects anonymous clients. Probe only a
            # fixed path on the original host, never a server-supplied URL.
            conn.close()
            conn.request("GET", "/login/")
            response = conn.getresponse()
        if response.status == 200:
            return identify(response.read(4 * 1024 * 1024))
    finally:
        conn.close()


def region_hint():
    # A locale is a suggestion, not a measurement of the Pi's location.
    try:
        if os.sys.platform == "darwin":
            value = subprocess.check_output(
                ["/usr/bin/defaults", "read", "-g", "AppleLocale"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2,
            ).strip()
        else:
            value = locale.getlocale()[0] or ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    base = re.split(r"[@.]", value)[0]
    match = re.search(r"[_-]([a-zA-Z]{2})$", base)
    return match.group(1).upper() if match else ""
