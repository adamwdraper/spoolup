"""Optional local-only Wi-Fi import. No secrets in argv, logs or regular files."""

import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Network:
    name: str = ""
    psk: str = field(default="", repr=False)


def helper():
    source = Path(__file__).with_name("WiFi.m")
    version = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    root = Path.home() / "Library/Caches/local.octopi.setup" / version
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    app = root / "OctoPi Wi-Fi.app"
    if not app.exists():
        with tempfile.TemporaryDirectory(dir=root) as temp:
            bundle = Path(temp) / app.name
            contents = bundle / "Contents"
            binary = contents / "MacOS" / "OctoPiWiFi"
            binary.parent.mkdir(parents=True)
            reason = "Read the current Wi-Fi network name to set up your Pi. No coordinates are requested."
            (contents / "Info.plist").write_bytes(
                plistlib.dumps(
                    dict(
                        CFBundleName="OctoPi Wi-Fi",
                        CFBundleIdentifier="local.octopi.setup.wifi",
                        CFBundleExecutable=binary.name,
                        CFBundlePackageType="APPL",
                        CFBundleVersion="1",
                        LSUIElement=True,
                        NSLocationUsageDescription=reason,
                        NSLocationWhenInUseUsageDescription=reason,
                    )
                )
            )
            subprocess.run(
                [
                    "/usr/bin/clang",
                    "-fobjc-arc",
                    "-framework",
                    "AppKit",
                    "-framework",
                    "CoreWLAN",
                    "-framework",
                    "CoreLocation",
                    str(source),
                    "-o",
                    str(binary),
                ],
                capture_output=True,
                check=True,
                timeout=75,
            )
            subprocess.run(
                ["/usr/bin/codesign", "-s", "-", "--force", str(bundle)],
                capture_output=True,
                check=True,
                timeout=15,
            )
            bundle.rename(app)
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--strict", str(app)],
        capture_output=True,
        check=True,
        timeout=10,
    )
    return app


def request(*, transport_test=False):
    if sys.platform != "darwin":
        return Network()
    try:
        app = helper()
        with tempfile.TemporaryDirectory() as folder:
            pipe = Path(folder) / "response"
            os.mkfifo(pipe, 0o600)
            fd = os.open(pipe, os.O_RDWR | os.O_NONBLOCK)
            try:
                args = ["/usr/bin/open", "-W", "-n", "--stdout", str(pipe), str(app)]
                if transport_test:
                    args += ["--args", "--test-transport"]
                subprocess.run(args, timeout=120, check=True, capture_output=True)
                reply = json.loads(os.read(fd, 2048))
            finally:
                os.close(fd)
        name = reply["ssid"]
        if (
            not name
            or name.strip() != name
            or not name.isprintable()
            or name.lower() in ("<redacted>", "<hidden>")
            or len(name.encode()) > 32
            or name.startswith("-")
            or "\\" in name
        ):
            return Network()
        key = reply.get("psk", "")
        return Network(name, key if re.fullmatch("[0-9a-f]{64}", key) else "")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ):
        return Network()
