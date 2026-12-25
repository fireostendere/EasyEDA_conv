"""Which copper of a net hangs together, and which nets a board does not join whole."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Sequence

import shapely
from shapely.geometry.base import BaseGeometry

from .board_reader import Board, Pad, Segment
from .geom import Point, Shape, point_in_polygon

CONTACT = 0.001  # mm: copper nearer than this is joined
Copper = tuple[Collection[int], BaseGeometry]  # on which layers, and its area


def land_of(shape: Shape) -> BaseGeometry:
    return shapely.buffer(shape.bone, shape.radius) if shape.radius else shape.bone


def copper_of(rings: Sequence[Sequence[Point]]) -> BaseGeometry:
    """An outline and its holes. Where the outline runs back along itself there is no copper."""
    found = shapely.make_valid(shapely.Polygon(rings[0], rings[1:]))
    return shapely.union_all([part for part in found.geoms if part.area]) if found.geom_type == "GeometryCollection" else found


def near(one: Sequence[BaseGeometry], two: Sequence[BaseGeometry], reach: float) -> Iterator[tuple[int, int]]:
    """The pairs of areas no farther apart than `reach`; of one list and itself a pad and a pour are a pair one way only."""
    # shapely prepares the areas that ask, so a pour asks for the pads on it and not each pad for the pour
    large = [[i for i, n in enumerate(shapely.get_num_coordinates(areas)) if n >= 200] for areas in (one, two)]
    small = [[i for i, n in enumerate(shapely.get_num_coordinates(areas)) if n < 200] for areas in (one, two)]
    for asking, asked, turned in ((range(len(one)), small[1], False), (large[0], large[1], False), (large[1], small[0] if one is not two else [], True)):
        ask, tell = (two, one) if turned else (one, two)
        if asking and asked:
            for a, b in zip(*shapely.STRtree([tell[i] for i in asked]).query([ask[i] for i in asking], "dwithin", reach)):
                yield (asked[b], asking[a]) if turned else (asking[a], asked[b])


def pieces(copper: Sequence[Copper], bonds: Iterable[tuple[int, int]] = ()) -> list[int]:
    """For each area of copper of one net a number that it shares with all it hangs together with; `bonds` are joined anyway."""
    parent = list(range(len(copper)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in bonds:
        parent[find(a)] = find(b)
    for layer in {n for layers, _ in copper for n in layers}:
        on = [i for i, (layers, _) in enumerate(copper) if layer in layers]
        areas = [copper[i][1] for i in on]
        for a, b in near(areas, areas, CONTACT):
            parent[find(on[a])] = find(on[b])
    return [find(i) for i in range(len(copper))]


def conductors(items: Iterable[Pad | Segment], every: Collection[int]) -> list[Copper]:
    """The copper of pads and tracks, one area for each in their order: of a pad whose lands differ from layer to layer, or
    are missing on some, this is the wall of its hole, and the lands follow at the end."""
    first, lands = [], []
    for item in items:
        if isinstance(item, Segment):
            first.append(([item.layer], land_of(item.shape)))
            continue
        layers = every if item.layers is None else item.layers
        if not item.lands:
            first.append((layers, land_of(item.shape)))
            continue
        first.append((layers, shapely.buffer(shapely.Point(item.at), item.hole / 2)))
        lands += [([n], land_of(land)) for n in layers if (land := item.land_on(n))]
    return first + lands


def open_nets(board: Board) -> set[str]:
    """Nets whose pads lie in several pieces of copper, or with a track, a via or a copper shape that joins none of their pads."""
    items: dict[str, list[Pad | Segment]] = defaultdict(list)
    for item in (*(p for p in board.pads if p.drilled or not p.via), *board.segments):
        items[item.net or ""].append(item)
    fills: dict[str, list[Copper]] = defaultdict(list)
    for net, layer, ring in board.stats.get("fills", ()):
        if len(ring) > 2:
            fills[net].append(([layer], copper_of([ring])))
    bonds: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for pour in board.pours if "fills" not in board.stats else ():
        islands: dict[int, int] = {}  # without the poured copper in the file the pour is one island: its outline
        for i, item in enumerate(items[pour.net] if pour.poured and pour.net else ()):
            if item.layer == pour.layer if isinstance(item, Segment) else item.on(pour.layer):
                on = pour.fill.islands_of(item.shape, CONTACT) if pour.fill else \
                    [0] if len(pour.outline) > 2 and point_in_polygon(item.shape.centre(), pour.outline) else []
                bonds[pour.net] += [(i, islands.setdefault(island, i)) for island in on]
    every, found = {*board.layers, *(s.layer for s in board.segments)}, set()
    for net, own in items.items():
        parts = {i for i, item in enumerate(own) if isinstance(item, Pad) and item.part}
        if not net:
            continue
        which = pieces([*conductors(own, every), *fills[net]], bonds[net])
        if len({which[i] for i in parts}) > 1 or {which[i] for i in range(len(own))} - {which[i] for i in parts}:
            found.add(net)
    return found
