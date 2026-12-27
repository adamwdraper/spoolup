"""Bounded observations and validation adapted from the everyday CLI prototype."""

import codecs
import os
import re
import stat
import time

from .. import printer
from ..transport import Intervention, ResponseError

SOURCES = (
    "linear",
    "analysis",
    "estimate",
    "average",
    "mixed-analysis",
    "mixed-average",
    "printer",
)
STATES = {
    "Operational": "idle",
    "Printing": "printing",
    "Paused": "paused",
    "Offline": "offline",
    "Error": "error",
    "Offline after error": "error",
    "Starting": "starting",
    "Finishing": "finishing",
    "Pausing": "pausing",
    "Resuming": "resuming",
    "Cancelling": "cancelling",
}


def remote_path(path):
    if (
        not isinstance(path, str)
        or len(path) > 1024
        or not path.isprintable()
        or "\\" in path
        or ":" in path
        or any(p in ("", ".", "..") for p in path.split("/"))
    ):
        raise ValueError
    return path


def number(value, low=0, high=10**15):
    if value is not None and not printer.numeric(value, low, high):
        raise ValueError
    return value


def job(data):
    if not isinstance(data["state"], str) or not isinstance(data["progress"], dict):
        raise ValueError  # noqa: TRY004 - invalid remote JSON value
    state = STATES.get(data["state"], "unknown")
    if data.get("error") or data["state"].startswith("Error:"):
        state = "error"
    file = data["job"]["file"]
    path = file.get("path") or file.get("name")
    active = None if state in ("unknown", "error") else state not in ("offline", "idle")
    # OctoPrint may retain the previous print's progress after it stops.
    progress = data["progress"] if active else {}
    left = number(progress.get("printTimeLeft"))
    source = progress.get("printTimeLeftOrigin")
    return {
        "state": state,
        "selected_file": remote_path(path) if path else None,
        "active": active,
        "completion_percent": number(progress.get("completion"), 0, 100),
        "elapsed_seconds": number(progress.get("printTime")),
        "remaining_seconds": left,
        "estimate_source": source if left is not None and source in SOURCES else None,
    }


def temperatures(api):
    try:
        data = api.request("/api/printer?history=true&limit=1")["temperature"]
    except ResponseError as exc:
        if exc.status != 409:
            raise
        return {"temperatures_c": {}, "temperature_status": "not_operational"}
    history = data.get("history")
    if history is not None and not isinstance(history, list):
        raise ValueError
    if history:
        stamp = number(history[-1]["time"])
        if stamp is None or abs(time.time() - stamp) > 60:
            return {"temperatures_c": {}, "temperature_status": "stale"}
    values = {}
    for sensor, reading in data.items():
        if re.fullmatch(r"tool[0-9]{1,3}|bed|chamber", sensor):
            values[sensor] = {
                k: number(reading.get(k), -273.15, 2000) for k in ("actual", "target")
            }
    if not values:
        if history == []:
            return {"temperatures_c": {}, "temperature_status": "unavailable"}
        raise ValueError
    return {
        "temperatures_c": values,
        "temperature_status": "observed" if history else "age_unknown",
    }


def prepare_upload(path, target):
    try:
        if not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_ .-]{0,180}\.gcode", path.name, re.ASCII | re.IGNORECASE
        ):
            raise ValueError
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError
        decoder = codecs.getincrementaldecoder("utf-8-sig")()
        command = False
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                raise ValueError
            # Freeze validated bytes even if the slicer edits the original during approval.
            tail = ""
            for chunk in iter(lambda: source.read(65536), b""):
                text = decoder.decode(chunk)
                if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text):
                    raise ValueError
                text = tail + text
                command = command or bool(re.search(r"(?im)^[ \t]*(?:N\d+\s*)?[GMT]\d+", text))
                tail = text[-64:]
                target.write(chunk)
            decoder.decode(b"", final=True)
            if not command or target.tell() != info.st_size:
                raise ValueError
            target.seek(0)
            return info.st_size
    except (OSError, ValueError):
        raise Intervention(
            "invalid_gcode", "Choose a readable regular UTF-8 .gcode file with a safe basename."
        )
