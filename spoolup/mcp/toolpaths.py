"""Bounded preview of linear, millimetre PrusaSlicer moves. Never execute G-code."""

import math
import re

# Retain complete representative layers, always including the first. Bound
# work per layer too, including pathological files with no layer changes.
MAX_POINTS = 60000
MAX_LAYERS = 2000
AXIS = re.compile(r"([XYZE])([-+]?(?:\d+\.?\d*|\.\d+))")
TIME = re.compile(r"(\d+)\s*([dhms])")


def setting(comment, facts):
    key, sep, value = comment.partition("=")
    if not sep:
        return
    key, value = key.strip(), value.strip()
    if key == "estimated printing time (normal mode)":
        units = dict(d=86400, h=3600, m=60, s=1)
        seconds = sum(int(n) * units[u] for n, u in TIME.findall(value[:80]) if len(n) < 9)
        if seconds:
            facts["seconds"] = seconds
    elif key == "filament_type":
        facts["material"] = value[:60]
    elif key == "support_material":
        facts.setdefault("supports", value == "1")
    elif key in ("filament used [g]", "total filament used [g]", "layer_height", "fill_density"):
        if re.fullmatch(r"\d{1,8}(?:\.\d+)?%?", value):
            field = {"layer_height": "layer_mm", "fill_density": "infill_percent"}.get(key, "grams")
            facts[field] = float(value.rstrip("%"))


def inspect(source):
    layers, facts = [], {}
    pos = dict.fromkeys("XYZE", 0.0)
    offsets = dict.fromkeys("XYZE", 0.0)
    xyz_relative = e_relative = marked = partial = False
    category = "other"
    layer = None
    number = count = stride = layer_size = 0

    def retain(row, size, final=False):
        # Thin earlier samples by powers of two. Keep the actual last layer
        # even when its index is off the sampling grid.
        nonlocal layers, stride, count
        if not final and (row["number"] - 1) % (1 << stride):
            return
        while count + size > MAX_POINTS or len(layers) >= MAX_LAYERS:
            layers = layers[::2]
            stride += 1
            count = sum(len(p) for saved in layers for p in saved["paths"])
            if not final and (row["number"] - 1) % (1 << stride):
                return
        layers.append(row)
        count += size

    new_layer = False
    last_z = None
    while raw := source.readline(8193):
        if len(raw) > 8192:
            partial = True
            while raw and not raw.endswith(b"\n"):
                raw = source.readline(8193)
            continue
        code, _, comment = raw.decode("utf8").lstrip("\ufeff").partition(";")
        comment = comment.strip()
        if comment == "LAYER_CHANGE":
            if not marked:
                # PrusaSlicer priming strokes before the first marker are
                # part of startup, not an extra model layer.
                layer = None
                layers.clear()
                number = count = stride = 0
            marked = new_layer = True
        elif comment.startswith("TYPE:"):
            kind = comment[5:].lower()
            if "support" in kind:
                category = "support"
                facts["supports"] = True
            elif "infill" in kind or "fill" in kind:
                category = "infill"
            elif "perimeter" in kind:
                category = "perimeter"
            else:
                category = "other"
        elif "=" in comment:
            setting(comment, facts)
        code = code.strip().upper()
        if not code:
            continue
        cmd = code.split(maxsplit=1)[0]
        if cmd in ("G90", "G91"):
            xyz_relative = e_relative = cmd == "G91"
        elif cmd in ("M82", "M83"):
            e_relative = cmd == "M83"
        elif cmd == "G20":
            partial = True
            break
        elif cmd in ("G0", "G1", "G92", "G2", "G3"):
            axes = {k: float(v) for k, v in AXIS.findall(code)}
            if not all(math.isfinite(v) and abs(v) < 1e9 for v in axes.values()):
                partial = True
                continue
            if cmd == "G92":
                # XYZ stay in bed coordinates. E only tracks extrusion deltas.
                for k, value in axes.items():
                    if k == "E":
                        pos[k] = value
                    else:
                        offsets[k] = pos[k] - value
                continue
            prev = pos.copy()
            for k, value in axes.items():
                relative = e_relative if k == "E" else xyz_relative
                pos[k] = round((pos[k] if relative else offsets[k]) + value, 6)
            if cmd in ("G2", "G3"):
                partial = True
                continue
            if pos["X"] == prev["X"] and pos["Y"] == prev["Y"]:
                continue
            extrude = pos["E"] > prev["E"]
            if extrude and (layer is None or new_layer or (not marked and pos["Z"] != last_z)):
                if layer:
                    retain(layer, layer_size)
                layer_size = 0
                new_layer = False
                last_z = pos["Z"]
                number += 1
                layer = dict(number=number, paths=[], types=[], z=last_z)
            if not layer or new_layer:
                continue
            if layer_size + 2 > MAX_POINTS // 2:
                partial = True
                continue
            kind = category if extrude else "travel"
            a, b = ([p[k] for k in "XYZ"] for p in (prev, pos))
            paths, types = layer["paths"], layer["types"]
            if paths and types[-1] == kind and paths[-1][-1] == a:
                paths[-1].append(b)
                layer_size += 1
            else:
                paths.append([a, b])
                types.append(kind)
                layer_size += 2
        elif cmd.startswith("G") and cmd not in ("G21", "G28", "G29", "G80", "G4"):
            partial = True
    if layer:
        retain(layer, layer_size, final=True)
    return layers, facts, number, partial
