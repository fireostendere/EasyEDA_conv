"""Which nets of a board its copper does not join whole."""

from __future__ import annotations

from collections import defaultdict

from .board_reader import Board
from .geom import Grid, distance, point_in_polygon

CONTACT = 0.001  # mm: copper nearer than this is joined


def open_nets(board: Board) -> set[str]:
    """Nets whose pads lie in several pieces of copper, or with a track or via that joins none of their pads."""
    parent = list(range(len(board.pads) + len(board.segments)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for layer in sorted({*board.layers, *(s.layer for s in board.segments)}):
        copper = [(i, p.net, p.shape) for i, p in enumerate(board.pads) if p.on(layer) and (p.drilled or not p.via)]
        copper += [(len(board.pads) + i, s.net, s.shape) for i, s in enumerate(board.segments) if s.layer == layer]
        grid = Grid(2.0)
        for node, net, shape in copper:
            for j in grid.near(shape.box, CONTACT) if net else ():
                other, its, there = copper[j]
                if its == net and find(node) != find(other) and distance(shape, there) <= CONTACT:
                    parent[find(node)] = find(other)
            grid.add(shape.box)
        for pour in board.pours:
            if not (pour.poured and pour.net and pour.layer == layer):
                continue
            islands: dict[int, int] = {}  # without the poured copper in the file the pour is one island: its outline
            for node, net, shape in copper:
                if net != pour.net:
                    continue
                on = pour.fill.islands_of(shape, CONTACT) if pour.fill else \
                    [0] if len(pour.outline) > 2 and point_in_polygon(shape.centre(), pour.outline) else []
                for island in on:
                    parent[find(node)] = find(islands.setdefault(island, node))
    pieces: dict[str, set[int]] = defaultdict(set)
    for i, p in enumerate(board.pads):
        if p.net and p.part:
            pieces[p.net].add(find(i))
    loose = {item.net for i, item in enumerate([*board.pads, *board.segments]) if item.net in pieces
             and (getattr(item, "drilled", True) or not getattr(item, "via", False)) and find(i) not in pieces[item.net]}
    return {net for net, found in pieces.items() if len(found) > 1} | {net for net in loose if net}
