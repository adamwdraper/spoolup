"""Read-only Pi diagnostics. Only counters and measurements leave the Pi."""

import json
import re
import subprocess

# The script runs on OctoPi with system Python. Never forward journal text,
# USB identifiers, filesystem paths or command errors to the agent.
PROBE = r"""python3 - <<'PYHEALTH'
import json, re, shutil, subprocess
from pathlib import Path


def run(*cmd):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
        return result.stdout.strip() if not result.returncode else ''
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ''


data = {}
flags = run('vcgencmd', 'get_throttled')
if re.fullmatch('throttled=0x[0-9a-fA-F]+', flags):
    data['flags'] = int(flags.split('=')[1], 16)
try:
    data['cpu'] = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
except (OSError, ValueError):
    pass
try:
    data['free'] = shutil.disk_usage(Path.home() / '.octoprint').free
except OSError:
    pass
data['service'] = run('systemctl', 'show', 'octoprint.service', '-p', 'ActiveState', '--value')
try:
    usb = next(p for p in Path('/sys/class/tty/@TTY@/device').resolve().parents
               if (p / 'idVendor').exists())
    events = run('journalctl', '-k', '-b', '--no-pager', '-o', 'cat', '-n', '5000')
    if events and not events.startswith('-- No entries'):
        prefix = 'usb ' + usb.name + ': '
        data['resets'] = events.count(prefix + 'reset ')
        data['disconnects'] = events.count(prefix + 'USB disconnect')
except (OSError, StopIteration):
    pass
print(json.dumps(data))
PYHEALTH"""

FLAGS = ("undervoltage", "frequency_capped", "throttled", "soft_temperature_limit")
SERVICE_STATES = {"active", "inactive", "activating", "deactivating", "failed", "reloading"}


def summarize(data):
    current, history, unknown = [], [], []
    flags = data.get("flags")
    if type(flags) is int and 0 <= flags <= 0xffffffff:
        for bit, name in enumerate(FLAGS):
            if flags & (1 << bit):
                current.append(name)
            if flags & (1 << (bit + 16)):
                history.append(name)
    else:
        unknown.append("power_and_throttling")

    temp = data.get("cpu")
    if type(temp) not in (float, int) or not -40 <= temp <= 150:
        temp = None
        unknown.append("cpu_temperature")
    elif temp >= 80:
        current.append("high_cpu_temperature")

    free = data.get("free")
    if type(free) is not int or free < 0:
        free = None
        unknown.append("disk_space")
    elif free < 1024**3:
        current.append("low_disk_space")

    service = data.get("service")
    if not isinstance(service, str) or service not in SERVICE_STATES:
        service = None
        unknown.append("octoprint_service")
    elif service != "active":
        current.append("octoprint_service_not_active")

    resets, disconnects = data.get("resets"), data.get("disconnects")
    if not all(type(n) is int and n >= 0 for n in (resets, disconnects)):
        resets = disconnects = None
        unknown.append("usb_history")
    elif resets or disconnects:
        history.append("usb_port_events")

    return dict(current_issues=current, historical_events=history, unavailable=unknown,
                cpu_temperature_c=temp, disk_free_bytes=free, octoprint_service=service,
                usb_port_resets=resets, usb_port_disconnects=disconnects)


def check(remote, host, device):
    tty = device["port"].removeprefix("/dev/") if device else "no-selected-device"
    if device and not re.fullmatch(r"tty(?:ACM|USB)[0-9]+", tty):
        raise ValueError("Invalid device")
    try:
        data = json.loads(remote(host, PROBE.replace("@TTY@", tty)))
    except (OSError, ValueError, subprocess.SubprocessError):
        data = {}
    return summarize(data if isinstance(data, dict) else {})

def compare(before, after):
    """A port event during the live check is different from an old unplug."""
    counters = ("usb_port_resets", "usb_port_disconnects")
    if any(before[k] is None or after[k] is None or before[k] > after[k] for k in counters):
        after["usb_events_during_check"] = None
        if "usb_history" not in after["unavailable"]:
            after["unavailable"].append("usb_event_comparison")
    else:
        count = sum(after[k] - before[k] for k in counters)
        after["usb_events_during_check"] = count
        if count:
            after["current_issues"].append("usb_unstable")
