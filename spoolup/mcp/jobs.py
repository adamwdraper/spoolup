"""Bounded observations, explicit file selection and non-toggle control."""

import base64
import io
import time

from PIL import Image

from ..transport import Intervention, ResponseError
from . import files, readings
from .events import stream
from .runtime import failure, now
from .setup import BOOL, HOST, ID, TEXT, obj

REV = dict(TEXT, pattern="^[0-9a-f]{64}$")
OBJ = {"type": "object"}
ARRAY = {"type": "array"}
TOOLS = {
    "get_printer": (
        "Active profile, connection, current and prior faults, storage and snapshot provider.",
        {},
        [],
        {"profile": OBJ},
    ),
    "show_print": (
        "Open the interactive Print monitor with live temperatures and controls. Optional job_id pins a run.",
        {"job_id": ID},
        [],
        {"job": OBJ},
    ),
    "get_job": (
        "Quiet job and temperature sample. Use job_id for control and tracking.",
        {},
        [],
        {"job": OBJ, "temperatures_c": OBJ},
    ),
    "list_files": (
        "List local storage. Supply path for a full SHA-256 revision before starting.",
        {"folder": TEXT, "path": TEXT},
        [],
        {"files": ARRAY, "truncated": BOOL},
    ),
    "prepare_print": (
        "Show one print preview with settings, verified upload and maker Start. Pass text G-code and optional companion STL model. No prior preview required. Set preview_only=true to review before uploading.",
        {
            "file": TEXT,
            "destination": dict(TEXT, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}(?:[.]gcode)?$"),
            "revision": REV,
            "request_id": ID,
        },
        ["file", "request_id"],
        {"verified": BOOL, "received": BOOL, "revision": REV},
    ),
    "start_print": (
        "Preview button only. Start a verified upload once. Can heat and move axes.",
        {"path": TEXT, "revision": REV, "request_id": ID},
        ["path", "revision", "request_id", "access_id"],
        {"accepted": {"type": ["boolean", "null"]}, "observed": BOOL},
    ),
    "control_print": (
        "Pause, resume or cancel only a matching observed run once.",
        {"job_id": ID, "action": {"enum": ["pause", "resume", "cancel"]}, "request_id": ID},
        ["job_id", "action", "request_id"],
        {"accepted": {"type": ["boolean", "null"]}, "observed": BOOL},
    ),
    "monitor_print": (
        "Observe a specific job every 5s. Only terminal evidence establishes outcome. Delivery depends on host scheduling.",
        {"job_id": ID, "samples": {"type": "integer", "minimum": 1, "maximum": 60}},
        ["job_id"],
        {"job": OBJ, "samples": ARRAY},
    ),
    "get_camera": (
        "One private timestamped JPEG from the configured snapshot camera. Use component_only for view refresh.",
        {"camera": TEXT, "component_only": BOOL},
        [],
        {"captured_at": TEXT},
    ),
}


def tools(add):
    for name, (desc, fields, required, out) in TOOLS.items():
        if name in ("show_print", "get_job", "monitor_print", "control_print", "start_print"):
            nullable = {"type": ["number", "null"]}
            job_fields = {
                "state": TEXT,
                "job_id": {"type": ["string", "null"]},
                "revision": {"type": ["string", "null"]},
                "selected_file": {"type": ["string", "null"]},
                "active": {"type": ["boolean", "null"]},
                "completion_percent": nullable,
                "elapsed_seconds": nullable,
                "remaining_seconds": nullable,
                "estimate_source": {"type": ["string", "null"]},
            }
            out.update(
                job=obj(job_fields, job_fields),
                sample_time=TEXT,
                events_connected=BOOL,
                identity_matches=BOOL,
                terminal={
                    "type": ["object", "null"],
                    "properties": {
                        "job_id": ID,
                        "path": TEXT,
                        "terminal": {"enum": ["completed", "failed", "cancelled"]},
                        "evidence": TEXT,
                    },
                },
                temperatures_c={
                    "type": "object",
                    "additionalProperties": obj({"actual": nullable, "target": nullable}),
                },
                temperature_status=TEXT,
            )
        if name == "list_files":
            out["files"] = {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "path": TEXT,
                        "revision": REV,
                        "size_bytes": {"type": ["number", "null"]},
                        "modified_unix": {"type": ["number", "null"]},
                    },
                },
            }
        out["access_id"] = ID
        add(
            name,
            desc + " Managed Pi, local Mac login on first use.",
            obj(dict(host=HOST, access_id=ID, **fields), ["host", *required]),
            name not in ("prepare_print", "start_print", "control_print"),
            {
                "prepare_print": "preview",
                "show_print": "monitor",
            }.get(name),
            **out,
        )


def fault(message):
    if not message:
        return None
    text = str(message).upper()
    for key in ("MINTEMP", "MAXTEMP", "THERMAL RUNAWAY", "HEATING FAILED"):
        if key in text:
            return key + (" BED" if "BED" in text else "")
    return "printer_error"


def optional(api, path, issues=None):
    try:
        return api.request(path)
    except ResponseError as exc:
        if exc.status == 401:
            raise
        if issues is not None:
            issues.append(
                {
                    "code": "permission_denied" if exc.status == 403 else "unavailable",
                    "capability": path.rsplit("/", 1)[-1],
                }
            )
        return {}


def profile(api, issues=None, *, require_active=False):
    current = api.request("/api/connection")["current"]
    profiles = optional(api, "/api/printerprofiles", issues).get("profiles", {})
    active = current.get("profile")
    p = profiles.get(active, {})
    if require_active and (not isinstance(active, str) or not active.strip()
                           or not isinstance(p, dict) or p.get("id") != active):
        raise Intervention("profile_unavailable")
    volume = p.get("volume", {})
    extruder = p.get("extruder", {})
    return {
        "connection": readings.STATES.get(current.get("state"), "unknown"),
        "profile": {
            "id": p.get("id"),
            "model": p.get("model"),
            "volume": {
                k: volume.get(k) for k in ("width", "depth", "height", "origin", "formFactor")
            },
            "tools": extruder.get("count"),
            "nozzle_mm": extruder.get("nozzleDiameter"),
            "heated_bed": p.get("heatedBed"),
            "heated_chamber": p.get("heatedChamber"),
        },
    }


def printer_info(api):
    issues = []
    result = profile(api, issues)
    result["warnings"] = issues
    usage = optional(api, "/api/files/local", issues).get("usage") or {}
    camera = optional(api, "/api/settings", issues).get("webcam", {}).get("snapshotWebcam")
    result.update(
        storage_free=usage.get("free"),
        snapshot_camera=camera,
        live_video=False,
        last_fault=fault(optional(api, "/api/printer/error", issues).get("error")),
        current_fault=fault(optional(api, "/api/job", issues).get("error")),
    )
    return result


def camera(api, args):
    if args.get("camera") and args["camera"] != api.request("/api/settings")["webcam"].get(
        "snapshotWebcam"
    ):
        raise Intervention("camera_unavailable")
    try:
        raw = api.snapshot()
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as img:
            if img.width * img.height > 20000000:
                raise ValueError
            img.thumbnail((1280, 960))
            out = io.BytesIO()
            img.convert("RGB").save(out, "JPEG", quality=82)
    except ResponseError as exc:
        if exc.status in (401, 403):
            raise
        raise Intervention("camera_unavailable")
    except (ValueError, OSError, Image.DecompressionBombError):
        raise Intervention("invalid_snapshot")
    encoded = base64.b64encode(out.getvalue()).decode()
    return dict(
        captured_at=now(),
        **({"_meta": {"snapshot": encoded}} if args.get("component_only") else {"_image": encoded}),
    )


def sample(api, expected=None):
    events = stream(api)
    with events.lock:
        previous = events.active
    raw = api.request("/api/job")
    job = readings.job(raw)
    file = raw["job"]["file"]
    with events.lock:
        active = events.active
        match = (
            active
            and active is previous
            and events.connected
            and job["active"]
            and file.get("origin") == "local"
            and not file.get("upload")
            and file.get("path") == active["path"]
            and file.get("size") == active["size"]
        )
        job["job_id"] = active["job_id"] if match else None
        job["revision"] = active.get("revision") if match else None
        terminal = events.finished.get(expected)
        connected = events.connected
    try:
        temps = readings.temperatures(api)
    except ResponseError as exc:
        if exc.status == 401:
            raise
        temps = {"temperatures_c": {}, "temperature_status": "unavailable"}
    return dict(
        job=job,
        events_connected=connected,
        current_fault=fault(raw.get("error")),
        tracked_job=expected,
        terminal=terminal,
        identity_matches=bool(job["job_id"] and (not expected or expected == job["job_id"])),
        sample_time=now(),
        **temps,
    )


def action(api, args, cancel):
    events = stream(api)
    if not events.connected:
        raise Intervention("events_unavailable")
    action = args.get("action", "start")
    expected = args.get("job_id")
    if action == "start":
        path = args["path"]
        record = files.listing(api, args)["files"][0]
        if record["revision"] != args["revision"]:
            raise Intervention("changed_file")
        url, payload = files.endpoint(path), {"command": "select", "print": True}
    else:
        url = "/api/job"
        payload = (
            {"command": "cancel"} if action == "cancel" else {"command": "pause", "action": action}
        )
    before = sample(api, expected)
    state = before["job"]["state"]
    with events.lock:
        if not events.connected:
            raise Intervention("events_unavailable")
        if action == "start":
            if state != "idle" or events.active:
                raise Intervention("not_idle")
        elif (
            not before["identity_matches"]
            or not events.active
            or events.active["job_id"] != expected
        ):
            raise Intervention("stale_job")
        elif (
            state
            not in {"pause": ["printing"], "resume": ["paused"], "cancel": ["printing", "paused"]}[
                action
            ]
        ):
            raise Intervention("invalid_transition")
    if cancel.is_set():
        raise Intervention("cancelled")
    try:
        api.request(url, payload)
    except ResponseError as exc:
        if exc.status in (400, 401, 403, 404, 409, 415):
            return dict(
                accepted=False,
                observed=False,
                **failure(
                    {401: "access_expired", 403: "permission_denied"}.get(exc.status, "rejected")
                ),
            )
        raise Intervention("uncertain")
    except Exception:  # noqa: BLE001 - never replay or expose transport details after dispatch
        return dict(accepted=None, observed=False, **failure("uncertain", True))
    try:
        for i in range(9):
            if i:
                time.sleep(0.25)
            after = sample(api, expected)
            job = after["job"]
            if action == "start":
                observed = (
                    job["job_id"]
                    and job["selected_file"] == path
                    and job["state"] in ("printing", "paused")
                )
                if observed:
                    observed = api.revision(path) == args["revision"]
                    if observed:
                        with events.lock:
                            observed = bool(
                                events.connected
                                and events.active
                                and events.active["job_id"] == job["job_id"]
                            )
                            if observed:
                                events.active.update(revision=args["revision"])
                                after.update(revision=args["revision"], tracked_job=job["job_id"])
                    break
            elif action == "cancel":
                observed = after["terminal"] and after["terminal"]["terminal"] == "cancelled"
            else:
                observed = after["identity_matches"] and job["state"] == (
                    "paused" if action == "pause" else "printing"
                )
            if observed or after["terminal"]:
                break
        return dict(
            after,
            accepted=True,
            observed=bool(observed),
            outcome="completed" if observed else "uncertain",
        )
    except Exception:  # noqa: BLE001 - never replay or expose transport details after dispatch
        return dict(accepted=True, observed=False, **failure("observation_lost", True))


def run(runtime, name, args, update, cancel):
    access = args.get("access_id")
    host = args["host"]
    if not access and host not in runtime.sessions:
        update({"phase": "authorizing"})
    observations = []
    for index in range(args.get("samples", 1)):
        if index and (cancel.wait(5) or runtime.stop.is_set()):
            break
        with runtime.session(host, access) as api:
            access = api.access_id
            if name == "get_printer":
                result = printer_info(api)
            elif name == "list_files":
                result = files.listing(api, args)
            elif name == "prepare_print":
                details = profile(api, require_active=True)
                update(dict(details, phase="preparing"))
                result = files.upload(api, args, update)
                result.update(details)
            elif name == "get_camera":
                result = camera(api, args)
            elif name in ("start_print", "control_print"):
                if name == "start_print":
                    if profile(api, require_active=True)["profile"] != args["_profile"]:
                        raise Intervention("profile_changed")
                result = action(api, args, cancel)
            else:
                result = sample(api, args.get("job_id"))
        if (result.get("error") or {}).get("code") == "access_expired":
            runtime.logout(host)
        result["access_id"] = access
        if name == "monitor_print":
            observations.append(dict(result))
            update({"phase": "observing", "job": result["job"], "terminal": result["terminal"]})
            if result["terminal"] or not result["identity_matches"]:
                if not result["terminal"]:
                    result.update(outcome="uncertain")
                break
    if observations:
        result.update(samples=observations, delivery="host_required")
    return result
