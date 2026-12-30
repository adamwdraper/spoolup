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
from .readings import prepare_upload
from .setup import BOOL, HOST, ID, NUMBER, TEXT, obj

MIME = "text/html;profile=mcp-app"
RESOURCES = [
    {"uri": "ui://spoolup/" + name, "name": "SpoolUp " + name, "mimeType": MIME}
    for name in ("preview", "monitor", "setup")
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
            if item["uri"] == "ui://spoolup/preview":
                scripts.append(read("preview.js"))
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


def tools(add, upload):
    color = dict(TEXT, pattern="^#[a-fA-F0-9]{6}$")
    point = {"type": "array", "items": NUMBER, "minItems": 3, "maxItems": 3}
    line = {"type": "array", "items": point, "minItems": 2, "maxItems": 5000}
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
    upload.update(
        color=color, model=TEXT, estimates={"type": "array", "items": estimate, "maxItems": 10},
        warning=TEXT, highlight=line,
        preview_only=dict(BOOL, default=False, description="Defer upload until Prepare for printing is pressed."),
    )
    add(
        "preview_model",
        "Display an interactive STL for design review. No slicing or upload.",
        obj({"host": HOST, "file": TEXT, "color": color}, ["file"]),
        True, "preview", revision=TEXT, geometry_available=BOOL,
    )
    add(
        "inspect_slice",
        "Read local G-code estimates and toolpath evidence quietly. No card, printer access or upload.",
        obj({"host": HOST, "file": TEXT}, ["file"]),
        True, revision=TEXT, estimates={"type": "array"}, layer_count={"type": "integer"},
        sampled=BOOL, partial_paths=BOOL, path_types={"type": "array", "items": TEXT},
    )
    add(
        "confirm_preparation",
        "Preview button only. Upload the previously inspected revision once without starting it.",
        obj({"host": HOST, "operation_id": ID, "ticket": ID}, ["host", "operation_id", "ticket"]),
        False,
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


def model_preview(args):
    path = Path(args["file"]).expanduser()
    revision, mesh = geometry(path)
    return {
        "kind": "geometry", "revision": revision, "geometry_available": True,
        "view_uri": "ui://spoolup/preview#" + revision,
        "_meta": {"mesh": mesh, "title": path.stem, "color": args.get("color")},
    }


def inspect_slice(args, *, display=False):
    from .toolpaths import inspect

    path = Path(args["file"]).expanduser()
    with tempfile.TemporaryFile() as f:
        prepare_upload(path, f)
        h = hashlib.sha256()
        while chunk := f.read(131072):
            h.update(chunk)
        f.seek(0)
        layers, facts, total, partial = inspect(f)
    estimates = args.get("estimates", [])
    if facts:
        estimates = [
            {"label": "Slice", **facts, **(estimates[0] if estimates else {})},
            *estimates[1:],
        ]
    result = {
        "kind": "slice", "revision": h.hexdigest(), "layer_count": total,
        "sampled": len(layers) < total, "partial_paths": partial, "estimates": estimates,
        "path_types": sorted({kind for row in layers for kind in row["types"]}),
    }
    if not display:
        return result
    meta = {"layers": layers, "color": args.get("color"), "title": path.stem}
    if "model" in args:
        result["geometry_revision"], meta["mesh"] = geometry(args["model"])
    result.update(
        _meta=meta, geometry_available="mesh" in meta, warning=args.get("warning"),
        highlight=args.get("highlight"), view_uri="ui://spoolup/preview#" + result["revision"],
    )
    return result
