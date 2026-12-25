"""Gerber and Excellon files as areas in mm, and how two of them differ.

One circle has the same corners in every file, so what is left between two pictures is in the files, not in the way they
are drawn here."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass

import shapely
from shapely.geometry.base import BaseGeometry

Point = tuple[float, float]
Ring = list[Point]
SAG = 0.0005  # mm a chord may lie off its arc
SPECK = 1e-4  # mm²: less is no copper a factory makes, such as the 0.01 mm dot KiCad's own pads may hang on
STEPS = 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2  # mm: how near two pictures are is one of these


def _angles(radius: float, start: float, end: float) -> list[float]:
    """From `start` on to `end` (radians), by way of the corners a circle of this size has in every file."""
    step = math.pi / 4 / max(1, math.ceil(math.pi / 4 / (2 * math.acos(max(0.0, 1 - SAG / max(radius, 1e-9))))))
    way = 1 if end >= start else -1
    low, high = sorted((start / step, end / step))
    between = [i * step for i in range(math.ceil(low + 1e-6), math.floor(high - 1e-6) + 1)]
    return [start, *between[::way], end]


def _arc(centre: Point, radius: float, start: float, end: float) -> Ring:
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in _angles(radius, start, end)]


def _disc(centre: Point, radius: float) -> Ring:
    return _arc(centre, radius, 0.0, 2 * math.pi)[:-1]


def _box(w: float, h: float, at: Point = (0.0, 0.0)) -> Ring:
    return [(at[0] + x * w / 2, at[1] + y * h / 2) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def _stroke(a: Point, b: Point, radius: float) -> Ring:
    """A line with round ends."""
    if math.dist(a, b) < 1e-9:
        return _disc(a, radius)
    way = math.atan2(b[1] - a[1], b[0] - a[0])
    return _arc(b, radius, way - math.pi / 2, way + math.pi / 2) + _arc(a, radius, way + math.pi / 2, way + 3 * math.pi / 2)


def _bar(a: Point, b: Point, width: float) -> Ring:
    """A line with flat ends."""
    long = math.dist(a, b) or 1.0
    x, y = (b[1] - a[1]) / long * width / 2, (a[0] - b[0]) / long * width / 2
    return [(a[0] + x, a[1] + y), (b[0] + x, b[1] + y), (b[0] - x, b[1] - y), (a[0] - x, a[1] - y)]


def _turned(ring: Ring, degrees: float) -> Ring:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x * c - y * s, x * s + y * c) for x, y in ring] if degrees % 360 else ring


def _hull(points: Ring) -> Ring:
    points = sorted(set(points))
    turn = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])  # noqa: E731
    halves = []
    for row in (points, points[::-1]):
        half: Ring = []
        for p in row:
            while len(half) > 1 and turn(half[-2], half[-1], p) <= 0:
                half.pop()
            half.append(p)
        halves.append(half[:-1])
    return halves[0] + halves[1]


def _value(words: str, given: dict[str, float]) -> float:
    """A number of an aperture macro: $1, 0-$2, $1x0.5."""
    said = re.sub(r"\$(\d+)", lambda m: f"({given.get(m[1], 0.0)!r})", words).replace("x", "*").replace("X", "*")
    if not re.fullmatch(r"[-+*/()\d.e ]+", said) or "**" in said or "//" in said:
        raise ValueError(f"an aperture's size {words!r}")
    return float(eval(said, {"__builtins__": {}}))  # noqa: S307 - digits, signs and brackets alone


def _macro(form: list[str], sizes: list[float], unit: float) -> list[Ring]:
    given, rings = {str(i): v for i, v in enumerate(sizes, 1)}, []
    for part in form:
        if part.startswith("$"):
            name, _, words = part.partition("=")
            given[name[1:]] = _value(words, given)
            continue
        if part[:1] in ("0", ""):  # a remark
            continue
        kind, *numbers = [_value(w, given) for w in part.split(",")]
        if kind == 7 or not numbers[0]:
            raise ValueError("an aperture that takes away copper")
        n = numbers[1:]
        last = {1: 3, 4: 1 + 2 * (int(n[0]) + 1), 5: 4, 21: 4, 22: 4}.get(kind, 5)  # behind the lengths stands an angle
        n = [v * unit if (kind in (4, 5)) <= i < last else v for i, v in enumerate(n)]  # and before those of 4 and 5 a count
        if kind == 1:
            rings.append(_turned(_disc((n[1], n[2]), n[0] / 2), n[3] if len(n) > 3 else 0.0))
        elif kind == 4:
            rings.append(_turned(list(zip(n[1:last:2], n[2:last:2])), n[last] if len(n) > last else 0.0))
        elif kind == 5:
            rings.append(_turned([(n[1] + n[3] / 2 * math.cos(2 * math.pi * i / n[0]), n[2] + n[3] / 2 * math.sin(2 * math.pi * i / n[0]))
                                  for i in range(int(n[0]))], n[4]))
        elif kind in (2, 20):
            rings.append(_turned(_bar((n[1], n[2]), (n[3], n[4]), n[0]), n[5]))
        elif kind in (21, 22):
            rings.append(_turned(_box(n[0], n[1], (n[2], n[3]) if kind == 21 else (n[2] + n[0] / 2, n[3] + n[1] / 2)), n[4]))
        else:
            raise ValueError(f"an aperture made of the figure {kind:g}")
    return rings


def _flash(form: str, sizes: list[float], macros: dict[str, list[str]], unit: float) -> list[Ring]:
    if form in macros:
        return _macro(macros[form], sizes, unit)
    if len(sizes) > {"C": 1, "R": 2, "O": 2, "P": 3}.get(form, 0):
        raise ValueError(f"an aperture {form} with a hole")
    sizes = [v * unit if form != "P" or not i else v for i, v in enumerate(sizes)]
    if form == "C":
        return [_disc((0.0, 0.0), sizes[0] / 2)]
    if form == "R":
        return [_box(*sizes)]
    if form == "O":
        w, h = sizes
        far = (max(w - h, 0.0) / 2, max(h - w, 0.0) / 2)
        return [_stroke((-far[0], -far[1]), far, min(w, h) / 2)]
    if form == "P":
        return [_turned([(sizes[0] / 2 * math.cos(2 * math.pi * i / sizes[1]), sizes[0] / 2 * math.sin(2 * math.pi * i / sizes[1]))
                         for i in range(int(sizes[1]))], sizes[2] if len(sizes) > 2 else 0.0)]
    raise ValueError(f"an aperture {form} that the file does not say the form of")


def rings_of(text: str, pen: float | None = None) -> Iterator[tuple[bool, Ring]]:
    """What a Gerber file draws, one after another: whether it adds or takes away, and an outline in mm. With `pen` every
    line is that wide, whatever its aperture."""
    macros: dict[str, list[str]] = {}
    tools: dict[str, tuple[str, list[float]]] = {}
    known: dict[str, list[Ring]] = {}
    unit = scale = 1.0
    at, tool, mode, act, quadrants, dark = (0.0, 0.0), "", "1", "2", True, True
    region: Ring | None = None

    def path(a: Point, b: Point, aside: Point) -> Ring:
        if mode == "1":
            return [a, b]
        c = a[0] + aside[0], a[1] + aside[1]
        start, end = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (a, b))
        if mode == "3" and end <= start + 1e-9:
            end += 2 * math.pi
        elif mode == "2" and end >= start - 1e-9:
            end -= 2 * math.pi
        return [a, *_arc(c, math.dist(a, c), start, end)[1:-1], b]

    for word in re.findall(r"%[^%]*%|[^*%]+\*", text):
        word = re.sub(r"\s*\n\s*", "", word).strip()
        if word.startswith("%AM"):
            name, *form = word[3:-1].strip("*").split("*")
            macros[name] = form
            continue
        if word.startswith("%"):
            for order in word.strip("%").strip("*").split("*"):
                if said := re.match(r"FS[LT]?A?X\d(\d)Y\d\d", order):
                    scale = 10 ** int(said[1])
                elif order.startswith("MO"):
                    unit = 25.4 if order == "MOIN" else 1.0
                elif said := re.match(r"ADD(\d+)([A-Za-z_$][\w$.-]*),?(.*)", order):
                    tools[said[1]] = said[2], [float(v) for v in said[3].split("X") if v]
                elif order in ("LPD", "LPC"):
                    dark = order == "LPD"
                elif re.match(r"SR|L[MRS]|AB|IPNEG", order) and order not in ("SR", "SRX1Y1I0J0", "SRX1Y1I0.0J0.0", "LMN", "LR0", "LS1"):
                    raise ValueError(f"the order {order} in a Gerber file")
            continue
        word = word[:-1]
        if word.startswith("G04") or word.startswith("G4 "):
            continue
        for order in re.findall(r"G0*(\d+)", word):
            if order in "123":
                mode = order
            elif order in ("36", "37"):
                if region:
                    yield dark, region
                region = [] if order == "36" else None
            elif order in ("74", "75"):
                quadrants = order == "75"
            elif order in ("70", "71"):
                unit = 25.4 if order == "70" else 1.0
        if chosen := re.search(r"D0*([1-9]\d+)$", word):
            tool = chosen[1]
            continue
        spot = {k: int(v) / scale * unit for k, v in re.findall(r"([XYIJ])([-+]?\d+)", word)}
        done = re.search(r"D0?([123])$", word)
        if not spot and not done:
            continue
        act = done[1] if done else act
        there = spot.get("X", at[0]), spot.get("Y", at[1])
        if act == "1" and mode != "1" and not quadrants:
            raise ValueError("arcs of one quadrant in a Gerber file")
        aside = spot.get("I", 0.0), spot.get("J", 0.0)
        if region is not None:
            if act == "2":
                if region:
                    yield dark, region
                region = [there]
            else:
                region += path(at, there, aside)[1:] if region else path(at, there, aside)
        elif act == "3" or act == "1":
            if tool not in tools:
                raise ValueError(f"the aperture D{tool}, which the file does not say the form of")
            form, given = tools[tool]
            sizes = [v * unit for v in given]
            if act == "1":
                run = path(at, there, aside)
                for a, b in zip(run, run[1:]):
                    if form == "C" or pen:
                        yield dark, _stroke(a, b, (pen or sizes[0]) / 2)
                    elif form == "R":
                        yield dark, _hull([(p[0] + x, p[1] + y) for p in (a, b) for x, y in _box(*sizes[:2])])
                    else:
                        raise ValueError(f"a line drawn with an aperture {form}")
            else:
                if tool not in known:
                    known[tool] = _flash(form, given, macros, unit)
                for ring in known[tool]:
                    yield dark, [(x + there[0], y + there[1]) for x, y in ring]
        at = there


def _union(rings: list[Ring]) -> BaseGeometry:
    shapes = shapely.polygons([shapely.linearrings(r) for r in rings if len(r) > 2])
    bad = ~shapely.is_valid(shapes)
    shapes[bad] = shapely.make_valid(shapes[bad], method="structure", keep_collapsed=False)  # by winding: a cut leads into a hole and back
    return shapely.union_all(shapes)


def picture(text: str, pen: float | None = None) -> BaseGeometry:
    """The area a Gerber file covers."""
    found, rings, sign = shapely.MultiPolygon(), [], True
    for dark, ring in [*rings_of(text, pen), (None, [])]:
        if dark != sign and rings:
            found = found.union(_union(rings)) if sign else found.difference(_union(rings))
            rings = []
        sign = sign if dark is None else dark
        rings.append(ring)
    return found


def drilled(text: str) -> BaseGeometry:
    """The holes and slots of an Excellon file with a decimal point in its numbers."""
    unit = 1.0 if re.search(r"^METRIC", text, re.M) else 25.4
    size = {m[1].lstrip("0"): float(m[2]) * unit for m in re.finditer(r"^T(\d+)C([\d.]+)", text, re.M)}
    rings, tool = [], ""
    for line in text.splitlines():
        if chosen := re.fullmatch(r"T(\d+)\s*", line):
            tool = chosen[1].lstrip("0")
        elif spots := re.match(r"X(-?[\d.]+)Y(-?[\d.]+)(?:G85X(-?[\d.]+)Y(-?[\d.]+))?\s*$", line):
            a, b = ((float(spots[i] or spots[i - 2]) * unit, float(spots[i + 1] or spots[i - 1]) * unit) for i in (1, 3))
            rings.append(_stroke(a, b, size[tool] / 2))
        elif re.match(r"X|Y|G0[0-3]X|M15", line):
            raise ValueError(f"the line {line.strip()!r} in a drill file")
    return _union(rings) if rings else shapely.MultiPolygon()


def surface(text: str) -> BaseGeometry:
    """What the closed lines of an outline's file enclose, cut-outs left out: every second area from the outside in."""
    pen, found = 0.01, shapely.MultiPolygon()  # a line of the pen's width closed on itself is a band with a hole
    bands = [shapely.Polygon(b.exterior) if b.interiors else b for b in shapely.get_parts(picture(text, pen)) if b.geom_type == "Polygon"]
    for area in sorted(bands, key=lambda b: -b.area):
        found = found.symmetric_difference(area)
    return found


@dataclass(frozen=True)
class Difference:
    area: float  # of the first picture, mm²
    more: BaseGeometry  # what the second has beyond it, by more than the tolerance
    less: BaseGeometry  # and what it lacks
    within: float | None  # mm: no point of either lies farther from the other; None where some do by more than the last of STEPS

    @property
    def same(self) -> bool:
        return self.more.is_empty and self.less.is_empty


def _apart(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    """What of `a` is not in `b`, without specks."""
    return shapely.MultiPolygon([p for p in shapely.get_parts(shapely.get_parts(shapely.difference(a, b))) if p.geom_type == "Polygon" and p.area > SPECK])


def compare(here: BaseGeometry, there: BaseGeometry, tolerance: float) -> Difference:
    more, less = _apart(there, here), _apart(here, there)
    if more.is_empty and less.is_empty:
        return Difference(here.area, more, less, STEPS[0])
    near = shapely.box(*zip(*[(x0 - 2 * STEPS[-1], y0 - 2 * STEPS[-1], x1 + 2 * STEPS[-1], y1 + 2 * STEPS[-1])
                              for x0, y0, x1, y1 in shapely.bounds([*more.geoms, *less.geoms])]))
    near = shapely.union_all(near)  # nothing farther off matters
    here_near, there_near = shapely.intersection(here, near), shapely.intersection(there, near)

    def beyond(reach: float) -> tuple[BaseGeometry, BaseGeometry]:
        return _apart(more, shapely.buffer(here_near, reach, quad_segs=4)), _apart(less, shapely.buffer(there_near, reach, quad_segs=4))

    within = next((s for s in STEPS if all(d.is_empty for d in beyond(s))), None)
    return Difference(here.area, *beyond(tolerance), within)
