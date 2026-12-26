"""Drawings a factory makes beside the copper: on the silkscreen, in the mask and in the stencil."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import shapely

from .geom import Point, box_of, polygon_area

LAYERS = {3: "F.SilkS", 4: "B.SilkS", 5: "F.Mask", 6: "B.Mask", 7: "F.Paste", 8: "B.Paste"}  # EasyEDA's number, KiCad's name
MIL = 0.0254
SAG = 0.0005  # mm a chord may lie off its arc
CLOSED = 0.0937  # mm, no width anyone draws: a gap of just that width would be closed on one side only
HAIR = 0.01  # mm: a pen no wider around an area is what converters leave there
Run = tuple[Point, Point, float]  # from, to and the turn in degrees, counter-clockwise; 0 on a straight one
Bows = dict[tuple[Point, Point], tuple[float, int, Point]]


def middle(a: Point, b: Point, turn: float) -> Point:
    """The point half way along the arc from a to b that turns by so many degrees, counter-clockwise positive."""
    rise = math.tan(math.radians(turn) / 4) / 2
    return (a[0] + b[0]) / 2 + (b[1] - a[1]) * rise, (a[1] + b[1]) / 2 - (b[0] - a[0]) * rise


def circle(centre: Point, rim: Point) -> tuple[Run, ...]:
    far = 2 * centre[0] - rim[0], 2 * centre[1] - rim[1]
    return (rim, far, 180.0), (far, rim, 180.0)


def rounded(w: float, h: float, r: float) -> tuple[Run, ...]:
    """A rectangle about 0, 0 with round corners."""
    r = min(r, w / 2, h / 2)
    x, y = w / 2, h / 2
    sides = [((r - x, -y), (x - r, -y)), ((x, r - y), (x, y - r)), ((x - r, y), (r - x, y)), ((-x, y - r), (-x, r - y))]
    found = [run for i, (a, b) in enumerate(sides) for run in ((a, b, 0.0), (b, sides[(i + 1) % 4][0], 90.0 if r > 1e-9 else 0.0))]
    return tuple(run for run in found if math.dist(run[0], run[1]) > 1e-9)


def straight(points: Iterable[Point], closed: bool) -> tuple[Run, ...]:
    points = list(points)
    return tuple((a, b, 0.0) for a, b in zip(points, points[1:] + points[:1] * closed) if math.dist(a, b) > 1e-9)


def swept(run: Run, r: float) -> list[Point]:
    """The outline of what a round pen covers along a run."""
    a, b, turn = run
    return line_of(capsule(a, b, r))[:-1] if not turn else list(shapely.LineString(line_of([run])).buffer(r).exterior.coords)[:-1]


def capsule(a: Point, b: Point, r: float) -> tuple[Run, ...]:
    """What a round pen covers from a to b."""
    long = math.dist(a, b)
    if long < 1e-9:
        return circle(a, (a[0] + r, a[1]))
    x, y = (a[1] - b[1]) / long * r, (b[0] - a[0]) / long * r
    corners = [(a[0] - x, a[1] - y), (b[0] - x, b[1] - y), (b[0] + x, b[1] + y), (a[0] + x, a[1] + y)]
    return tuple((p, q, 180.0 * (i % 2)) for i, (p, q) in enumerate(zip(corners, corners[1:] + corners[:1])))


def line_of(runs: Sequence[Run], sag: float = SAG) -> list[Point]:
    """The points along runs that follow each other, from the first to the last."""
    return [*Figure("", tuple(runs)).ring(sag), runs[-1][1]] if runs else []


def _spot(p: Point) -> Point:
    return round(p[0], 4), round(p[1], 4)


def bows(runs: Iterable[Run]) -> Bows:
    """The arcs among the runs by the ends of their first chord, either way: how far each turns, its number of chords, its end."""
    found = {}
    for a, b, turn in runs:
        if turn:
            line = [_spot(p) for p in line_of([(a, b, turn)])]
            found[line[0], line[1]] = turn, len(line) - 1, line[-1]
            found[line[-1], line[-2]] = -turn, len(line) - 1, line[0]
    return found


def along(ring: Sequence[Point], known: Bows, closed: bool = True) -> tuple[Run, ...]:
    """A ring of chords, or a line that is not `closed`, as runs, with the known arcs whole again."""
    n, spots = len(ring), [_spot(p) for p in ring]

    def arc(i: int) -> tuple[float, int]:
        turn, chords, end = known.get((spots[i % n], spots[(i + 1) % n]), (0.0, 1, None))
        return (turn, chords) if end == spots[(i + chords) % n] else (0.0, 1)

    first = i = next((i for i in range(n) if arc(i)[0]), 0) if closed else 0  # a ring may begin in the middle of an arc
    found = []
    while i < first + n - (not closed):
        turn, chords = arc(i)
        found.append((ring[i % n], ring[(i + chords) % n], turn))
        i += chords
    return tuple(found)


def path_of(runs: tuple[Run, ...]) -> list[Any]:
    """EasyEDA's path along the runs."""
    mil = lambda v: round(v / MIL, 5) + 0.0  # noqa: E731
    if whole := Figure("", runs).whole_circle:
        return ["CIRCLE", *map(mil, whole)]
    path: list[Any] = [mil(v) for v in runs[0][0]]
    for _, b, turn in runs:
        path += [*(["ARC", round(turn, 5)] if turn else ["L"]), *map(mil, b)]
    return path


@dataclass(frozen=True)
class Figure:
    layer: str  # as KiCad calls it
    runs: tuple[Run, ...]
    width: float = 0.0  # of the pen, mm
    filled: bool = False
    of: tuple[str, Point] | None = None  # the part whose footprint has it and where that stands; None: on the board itself

    def ring(self, sag: float = SAG) -> list[Point]:
        found: list[Point] = []
        for a, b, turn in self.runs:
            found.append(a)
            if turn:
                r = math.dist(a, b) / 2 / abs(math.sin(math.radians(turn) / 2) or 1e-9)
                steps = math.ceil(abs(math.radians(turn)) / (2 * math.acos(max(0.0, 1 - sag / max(r, sag)))))
                (mx, my), whole = middle(a, b, turn), abs(turn) >= 180
                # the centre lies on the line through the middle of the arc and that of its chord, beyond it or, on a half turn, in it
                cx, cy = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) if whole and abs(turn) < 180.001 else (
                    mx + ((a[0] + b[0]) / 2 - mx) * r / math.dist((mx, my), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)),
                    my + ((a[1] + b[1]) / 2 - my) * r / math.dist((mx, my), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
                start = math.atan2(a[1] - cy, a[0] - cx)
                found += [(cx + r * math.cos(start + math.radians(turn) * i / steps), cy + r * math.sin(start + math.radians(turn) * i / steps))
                          for i in range(1, steps)]
        return found

    @property
    def whole_circle(self) -> tuple[float, float, float] | None:
        """x, y and radius."""
        if len(self.runs) == 2 and all(abs(turn) == 180 for *_, turn in self.runs) and self.runs[0][0] == self.runs[1][1]:
            a, b, _ = self.runs[0]
            return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, math.dist(a, b) / 2
        return None

    def placed(self, place: Callable[[Point], Point], mirrored: bool = False) -> tuple[Run, ...]:
        return tuple((place(a), place(b), -turn if mirrored else turn) for a, b, turn in self.runs)

    def records(self, layer: int) -> list[tuple[str, dict[str, Any]]]:
        """EasyEDA's records of it: kind and fields."""
        path = path_of(self.runs)
        found: list[tuple[str, dict[str, Any]]] = []
        if self.filled:
            found.append(("FILL", {"layerId": layer, "netName": "", "width": 0.2, "fillStyle": "SOLID", "path": [path], "isBridgingCopper": False}))
        if self.width > HAIR or not self.filled:
            found.append(("POLY", {"layerId": layer, "polyType": "NORMAL", "netName": "", "width": round(self.width / MIL, 5), "path": path}))
        return found


def _around(ring: list[Point]) -> float:
    """The way round an area, which tells a round corner on a large one. The cut that leads into a hole does not count: in a
    part that is turned it lies elsewhere. Gaps narrower than two of CLOSED are closed for that, which leaves a trace at
    each end of a cut: beyond 20 mm, where there may be many, a difference counts by its share."""
    area = shapely.Polygon(ring) if len(ring) > 2 else shapely.LineString(ring)
    if math.isclose(area.length, area.convex_hull.length, abs_tol=1e-6):
        return area.length
    length = area.buffer(CLOSED).buffer(-CLOSED).length
    return length if length <= 20 else 20 * (1 + math.log(length / 20))


def facts(figures: Iterable[Figure]) -> list[tuple[Any, tuple[float, ...]]]:
    """What is drawn, as (what, numbers) that do not depend on the order or the direction of drawing."""
    found: list[tuple[Any, tuple[float, ...]]] = []
    for f in figures:
        if f.filled:
            ring = f.ring()
            found.append(((f.layer, "area"), (*box_of(ring), math.sqrt(polygon_area(ring)), _around(ring))))
        if f.filled and f.width <= HAIR:
            continue
        if whole := f.whole_circle:
            found.append(((f.layer, "circle"), (*whole, f.width)))
            continue
        for a, b, turn in f.runs:
            dx, dy = b[0] - a[0], b[1] - a[1]
            found.append(((f.layer, "line"), (*box_of((a, b)), *middle(a, b, turn), math.copysign(min(abs(dx), abs(dy)), dx * dy), f.width)))
    return found
