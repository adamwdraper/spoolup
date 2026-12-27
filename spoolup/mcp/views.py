"""Self contained MCP Apps resources. Never put files or camera bytes in model text."""

import base64
import hashlib
import math
import os
import re
import stat
import struct
import tempfile
from pathlib import Path

from ..transport import Intervention
from .jobs import profile
from .readings import prepare_upload
from .setup import HOST, NUMBER, TEXT, obj

MIME = "text/html;profile=mcp-app"
RESOURCES = [
    {"uri": "ui://spoolup/" + name, "name": "SpoolUp " + name, "mimeType": MIME}
    for name in ("preview", "transfer", "monitor", "setup")
]


def resource(uri):
    for item in RESOURCES:
        if item["uri"] == uri or (
            item["uri"].endswith("/preview")
            and re.fullmatch(r"ui://spoolup/preview#[0-9a-f]{64}", uri)
        ):

            def read(name):
                return Path(__file__).with_name(name).read_text()

            scripts = [read("bridge.js"), read("app.js")]
            if item["uri"] == "ui://spoolup/setup":
                scripts.append(read("setup.js"))
            html = (
                read("app.html")
                .replace("APP_STYLES", read("ui.css"))
                .replace("VIEW_NAME", item["uri"].split("/")[-1])
                .replace("APP_CODE", "\n".join(scripts))
            )
            return {
                "uri": uri,
                "mimeType": MIME,
                "text": html,
                "_meta": {"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}}},
            }
    raise Intervention("resource_not_found")


def tools(add):
    point = {"type": "array", "items": NUMBER, "minItems": 3, "maxItems": 3}
    line = {"type": "array", "items": point, "minItems": 2, "maxItems": 5000}
    layer = obj(
        {
            "number": {"type": "integer", "minimum": 1},
            "paths": {"type": "array", "items": line, "maxItems": 1000},
        },
        ["number", "paths"],
    )
    estimate = obj(
        {
            "label": TEXT,
            "seconds": NUMBER,
            "grams": NUMBER,
            "layer_mm": NUMBER,
            "infill_percent": NUMBER,
            "supports": {"type": "boolean"},
            "material": TEXT,
        },
        ["label"],
    )
    add(
        "preview_print",
        "Preview local STL geometry or a .gcode revision with optional slicer output. XYZ polylines in profile mm. First estimate describes this revision. No slicing or safety inference.",
        obj(
            {
                "host": HOST,
                "file": TEXT,
                "model": TEXT,
                "layers": {"type": "array", "items": layer, "maxItems": 2000},
                "estimates": {"type": "array", "items": estimate, "maxItems": 10},
                "warning": TEXT,
                "highlight": line,
            },
            ["host", "file"],
        ),
        True,
        "preview",
        revision=TEXT,
        geometry_revision=TEXT,
        estimates={"type": "array"},
        layer_count={"type": "integer"},
    )


def geometry(path):
    p = Path(path).expanduser()
    if p.suffix.lower() != ".stl" or not stat.S_ISREG(p.lstat().st_mode):
        raise Intervention("invalid_model")
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        raw = f.read(32_000_001)
    if len(raw) > 32_000_000 or len(raw) < 15:
        raise Intervention("invalid_model")
    if len(raw) >= 84 and len(raw) == 84 + 50 * struct.unpack_from("<I", raw, 80)[0]:
        triangles = struct.iter_unpack("<12x9f2x", memoryview(raw)[84:])
    elif raw.lstrip().startswith(b"solid"):
        vertices = re.findall(
            rb"(?im)^\s*vertex\s+([-+\d.e]+)\s+([-+\d.e]+)\s+([-+\d.e]+)\s*$", raw
        )
        if len(vertices) % 3:
            raise Intervention("invalid_model")
        triangles = (
            [float(v) for pt in vertices[i : i + 3] for v in pt] for i in range(0, len(vertices), 3)
        )
    else:
        raise Intervention("invalid_model")
    packed = bytearray()
    for tri in triangles:
        if len(packed) >= 3600000:
            raise Intervention("model_too_large")
        if not all(math.isfinite(v) and abs(v) < 1e6 for v in tri):
            raise Intervention("invalid_model")
        packed.extend(struct.pack("<9f", *tri))
    if not packed:
        raise Intervention("invalid_model")
    return hashlib.sha256(raw).hexdigest(), base64.b64encode(packed).decode()


def preview(runtime, args):
    path = Path(args["file"]).expanduser()
    layers = args.get("layers", [])
    if sum(len(line) for layer in layers for line in layer["paths"]) > 100000:
        raise Intervention("preview_too_large")
    result = {
        "estimates": args.get("estimates", []),
        "layer_count": len(layers),
        "warning": args.get("warning"),
        "highlight": args.get("highlight"),
        "_meta": {"layers": layers},
    }
    if path.suffix.lower() == ".stl":
        result["kind"] = "geometry"
        result["revision"], result["_meta"]["mesh"] = geometry(path)
    else:
        result["kind"] = "slice"
        with tempfile.TemporaryFile() as f:
            prepare_upload(path, f)
            h = hashlib.sha256()
            while chunk := f.read(131072):
                h.update(chunk)
            result["revision"] = h.hexdigest()
        if "model" in args:
            result["geometry_revision"], result["_meta"]["mesh"] = geometry(args["model"])
    result["geometry_available"] = "mesh" in result["_meta"]
    try:
        with runtime.session(args["host"]) as api:
            result.update(profile(api))
    except (Intervention, OSError):
        result.update(warnings=[{"code": "bed_unavailable"}])
    result["view_uri"] = "ui://spoolup/preview#" + result["revision"]
    return result
