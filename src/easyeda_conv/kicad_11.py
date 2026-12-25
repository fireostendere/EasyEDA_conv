"""A board of KiCad 11 written as KiCad 10 has it.

Since June 2026 KiCad keeps the insides of a footprint in the footprint's own frame. EasyEDA's importer and the reader
here know the older form: texts turned with the board, areas in the board's place, `at` for `transform`."""

from __future__ import annotations

import math
import re

from .sexpr import _children, _one, parse

SINCE = 20260616  # the first version with footprints in their own frame
KICAD_10 = 20260206  # the last one before KiCad 11
STEPS = 72  # corners an ellipse becomes


class Unsupported(ValueError):
    """The board holds something KiCad 10 has no word for."""


def version(text: str) -> int:
    found = re.search(r"\(version (\d+)\)", text[:400])
    return int(found[1]) if found else 0


def _ellipse(figure: str) -> str:
    """An ellipse as the polygon or curve KiCad 10 can hold."""
    node = parse(figure)
    (x, y), a, b = _one(node, "center"), _one(node, "major_radius")[0], _one(node, "minor_radius")[0]
    turn = math.radians((_one(node, "rotation_angle") or [0.0])[0])
    first, last = (math.radians((_one(node, k) or [d])[0]) for k, d in (("start_angle", 0.0), ("end_angle", 360.0)))
    points = []
    for i in range(STEPS + 1):
        t = first + (last - first) * i / STEPS
        u, v = a * math.cos(t), b * math.sin(t)
        points.append((x + u * math.cos(turn) - v * math.sin(turn), y + u * math.sin(turn) + v * math.cos(turn)))
    kind, kept = str(node[0]).partition("_")[0], [figure[c:d] for name, c, d in _children(figure) if name in ("stroke", "layer", "layers", "net", "fill")]
    if str(node[0]).endswith("_arc"):
        return "\n".join(f"({kind}_line (start {p[0]:.6f} {p[1]:.6f}) (end {q[0]:.6f} {q[1]:.6f}) {' '.join(k for k in kept if not k.startswith('(fill'))})"
                         for p, q in zip(points, points[1:]))
    return f"({kind}_poly (pts {' '.join(f'(xy {p[0]:.6f} {p[1]:.6f})' for p in points[:-1])}) {' '.join(kept)})"


def _edited(text: str, edits: list[tuple[int, int, str]]) -> str:
    out, cursor = [], 0
    for a, b, piece in edits:
        out += [text[cursor:a], piece]
        cursor = b
    return "".join(out) + text[cursor:]


def _footprint(text: str) -> str:
    where = next((text[a:b] for name, a, b in _children(text) if name == "transform"), None)
    if where is None:
        return text
    node = parse(where)
    (x, y), turn, scale = _one(node, "translate"), (_one(node, "rotate") or [0.0])[0], _one(node, "scale") or [1.0, 1.0]
    if scale != [1.0, 1.0]:
        raise Unsupported(f"a footprint at {x:g}, {y:g} is scaled by {scale[0]:g} x {scale[1]:g}: KiCad 10 has no such footprints")
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))

    def turned(m: re.Match[str]) -> str:
        return f"(at {m[1]} {m[2]} {(float(m[3] or 0) + turn) % 360:g})"

    def moved(m: re.Match[str]) -> str:
        a, b = float(m[2]), float(m[3])
        return f"({m[1]} {x + a * cos + b * sin:.6f} {y - a * sin + b * cos:.6f})"

    edits = []
    for name, a, b in _children(text):
        piece = text[a:b]
        if name == "transform":
            new = f"(at {x:.6f} {y:.6f} {turn:g})"
        elif name in ("property", "fp_text"):
            new = re.sub(r"\(at (\S+) ([^\s)]+)(?: ([^\s)]+))?\)", turned, piece, count=1)
        elif name == "zone":
            new = re.sub(r"\((xy|start|mid|end) (\S+) ([^\s)]+)\)", moved, piece)
        elif name.startswith("fp_ellipse"):
            new = _ellipse(piece)
        elif name == "model" and "(type extruded)" in piece:
            new = ""  # a body without a file: EasyEDA's importer drops the whole part over it
        elif name == "pad":
            new = re.sub(r'(\(pad\s+(?:"(?:[^"\\]|\\.)*"|\S+)\s+)non_component\b', lambda m: m[1] + ("thru_hole" if "(drill" in piece else "smd"), piece, count=1)
        else:
            continue
        if new != piece:
            edits.append((a, b, new))
    return _edited(text, edits)


def as_ten(text: str) -> str:
    """The board's text in the form of KiCad 10; any older one as it is."""
    if version(text) < SINCE:
        return text
    edits = []
    for name, a, b in _children(text):
        if name == "footprint" or name.startswith("gr_ellipse"):
            piece = _footprint(text[a:b]) if name == "footprint" else _ellipse(text[a:b])
            edits.append((a, b, piece))
    return re.sub(r"\(version \d+\)", f"(version {KICAD_10})", _edited(text, edits), count=1)
