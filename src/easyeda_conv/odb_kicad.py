"""The design of an ODB++ job as a KiCad board, so that it goes into EasyEDA the way every other board does.

Copper comes as it is made: tracks, vias and pads with their nets, and every area, poured ones too, with its holes. The
opening of a pad in the mask or the stencil is the pad's own margin where it is as much wider all around, and else a figure
of the part. What is left of these layers and the silkscreen is drawn on the board. A job has no rules."""

from __future__ import annotations

import json
import math
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

import shapely
from shapely.geometry.base import BaseGeometry

from .connectivity import near
from .easyeda_kicad_sheets import num, quoted
from .figures import line_of, middle
from .geom import Point, seamed
from .odb import ROUND, SIDES, SPOT, Feature, Hole, Job, Part, Pin, Symbol

MADE = 0.05  # mm: no factory keeps a smaller gap, such a one is an error
STANDARD = {"min_clearance": 0.152, "min_copper_edge_clearance": 0.3, "min_hole_to_hole": 0.3, "min_hole_clearance": 0.176}  # mm: EasyEDA's own rules
RULES = {"min_clearance": "copper of two nets", "min_copper_edge_clearance": "copper and the board's edge", "min_hole_to_hole": "two holes",
         "min_hole_clearance": "a hole and copper of another net"}
OWN = uuid.UUID("5b9d2f0e-3f0b-4c55-9d5e-0d6b5c1f7a10")


def _xy(p: Point) -> str:
    return f"{num(p[0])} {num(-p[1])}"


def _turned(p: Point, degrees: float) -> Point:
    """A step on the board, y down, seen from something KiCad has turned by so many degrees."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return p[0] * c - p[1] * s, p[0] * s + p[1] * c


def _polygons(area: BaseGeometry) -> list[shapely.Polygon]:
    return [p for p in shapely.get_parts(area) if p.geom_type == "Polygon" and p.area > 1e-6]


def _pts(area: shapely.Polygon, about: Point = (0.0, 0.0), turn: float = 0.0) -> str:
    """The ring of an area, seen from something at a place that KiCad has turned."""
    ring = [_turned((x - about[0], about[1] - y), turn) for x, y in seamed(area.exterior.coords[:-1], [h.coords[:-1] for h in area.interiors])]
    return "(pts " + " ".join(f"(xy {num(x)} {num(y)})" for x, y in ring) + ")"


class _Writer:
    def __init__(self, job: Job) -> None:
        self.job = job
        self.names = ["F.Cu", *(f"In{i}.Cu" for i in range(1, len(job.copper) - 1)), "B.Cu"]
        self.named = {name: called for name, called in job.called.items() if called.endswith(".Cu")}
        self.holes = {key: replace(hole, span=(self.named[hole.span[0]], self.named[hole.span[1]])) for key, hole in job.holes.items()}
        self.changed: Counter[str] = Counter(job.odd)
        self.body: list[str] = []
        self.count = 0
        self.taken: set[tuple[str, int]] = set()  # what of the layers is on the board already
        self.features = {(layer.name, i): f for layer in job.layers for i, f in enumerate(layer.features) if not f.covers.is_empty}
        self.sides = [(layer, job.called[layer.name]) for layer in job.layers if layer.kind in SIDES and layer.name in job.called]
        self.windows: dict[str, tuple[list[tuple[str, int]], shapely.STRtree]] = {}  # what opens the mask or the stencil, by its middle
        for side in {side for _, side in self.sides if not side.endswith("SilkS")}:
            keys = [(layer.name, i) for layer, name in self.sides if name == side for i, f in enumerate(layer.features) if (layer.name, i) in self.features]
            self.windows[side] = keys, shapely.STRtree([shapely.Point(self.features[k].at) if self.features[k].kind == "pad" else
                                                        self.features[k].covers.representative_point() for k in keys])
        self.lands: dict[tuple[int, int], list[tuple[str, int]]] = defaultdict(list)
        for key, f in self.features.items():
            if key[0] in self.named and f.kind == "pad":
                self.lands[round(f.at[0] * 50), round(f.at[1] * 50)].append(key)
        self.outer = [(job.copper[i].name, job.copper[i].features) for i in (0, -1)]
        self.owners = job.owners
        self.pieces: dict[object, list[tuple[str, int]]] = defaultdict(list)
        for key, (_, piece) in self.owners.items():
            if key in self.features:
                self.pieces[piece].append(key)

    def uid(self) -> str:
        self.count += 1
        return f'(uuid "{uuid.uuid5(OWN, str(self.count))}")'

    # ---- pads

    def opening(self, side: str, land: Feature) -> tuple[tuple[str, int], float, bool] | None:
        """What of the mask or the stencil on one side opens a land alone, as much wider all around, by how much, and whether its
        corners are those that KiCad gives it then."""
        if land.symbol is None or side not in self.windows:
            return None
        keys, tree = self.windows[side]
        for i in tree.query(shapely.Point(land.at), "dwithin", SPOT):
            if (key := keys[i]) not in self.taken and (f := self.features[key]).kind == "pad" and f.dark and (more := _wider(land, f)):
                return key, *more
        return None

    def figures(self, land: BaseGeometry, end: str, at_part: Point, turn: float) -> Iterable[str]:
        """The other openings of the mask and the stencil above a land, as figures of its part."""
        for side in (f"{end}.Mask", f"{end}.Paste"):
            keys, tree = self.windows.get(side) or ([], None)
            for i in sorted(tree.query(land, "intersects")) if tree else ():
                if (key := keys[i]) not in self.taken:
                    self.taken.add(key)
                    for area in _polygons(self.features[key].covers):
                        yield (f'(fp_poly {_pts(area, at_part, turn)} (stroke (width 0) (type solid)) (fill yes) (layer "{side}") {self.uid()})')

    def shape(self, f: Feature, about: Point, angle: float) -> tuple[str, str, str]:
        """A land as KiCad says it for a pad turned by `angle`: the word, the size, and what more there is to say."""
        assert f.symbol is not None
        (w, h), kind, off = f.symbol.size, f.symbol.kind, (f.angle - angle) % 180
        if kind == "circle":
            return "circle", f"(size {num(w)} {num(w)})", ""
        if kind and min(off, abs(off - 90), 180 - off) < 0.01:
            w, h = (h, w) if abs(off - 90) < 0.01 else (w, h)
            return kind, f"(size {num(w)} {num(h)})", f" (roundrect_rratio {num(f.symbol.corner / min(w, h))})" if kind == "roundrect" else ""
        area = max(_polygons(f.covers), key=lambda p: p.area)
        inside = min(area.exterior.distance(shapely.Point(about)), *(i.distance(shapely.Point(about)) for i in area.interiors), math.inf) \
            if area.contains(shapely.Point(about)) else 0.0
        anchor = num(max(1.9 * inside, 0.01))
        return "custom", f"(size {anchor} {anchor})", f" (options (clearance outline) (anchor circle)) (primitives (gr_poly {_pts(area, about, angle)} (width 0) (fill yes)))"

    def pad(self, name: str, net: str, lands: dict[str, Feature], hole: Hole | None, at_part: Point, turn: float) -> list[str]:
        """One pad: its lands by KiCad's names of the layers, and the hole through them; and the openings that it cannot say itself."""
        first = next(iter(sorted(lands, key=self.names.index)), None)
        usual = lands[first] if first else None
        front = usual if not hole or first == "F.Cu" else None  # what the pad says of itself is its land there
        at, angle, bore, extra = hole.at if hole else usual.at if usual else at_part, usual.angle if usual else hole.turn if hole else 0.0, "", ""
        if hole:
            along = (hole.turn - angle) % 180
            if hole.size[0] - hole.size[1] > 1e-6 and min(along, abs(along - 90), 180 - along) > 0.01:
                angle, along = hole.turn, 0.0  # the slot leads, a land across it is drawn
            w, h = hole.size[::-1] if abs(along - 90) <= 0.01 else hole.size
            shift = self.shift(front, at, angle)
            bore = f" (drill {num(w) if abs(w - h) < 1e-6 else f'oval {num(w)} {num(h)}'}{shift})"
        elif usual and usual.symbol and not usual.symbol.kind and not usual.covers.contains(shapely.Point(at)):
            at = max(_polygons(usual.covers), key=lambda p: p.area).representative_point().coords[0]
        kind, size, more = self.shape(front, at, angle) if front else ("circle", f"(size {num(hole.size[1] if hole else 0.01)} {num(hole.size[1] if hole else 0.01)})", "")
        if front and hole and kind == "custom":
            bore = bore.replace(self.shift(front, at, angle), "")
        layers, words = ["*.Cu"] if hole else [first or "F.Cu"], ""
        for what, word in (("Mask", "solder_mask_margin"), ("Paste", "solder_paste_margin")):
            found = {end[0]: got for end in ("F.Cu", "B.Cu") if end in lands and (got := self.opening(f"{end[0]}.{what}", lands[end]))}
            if len({round(more_, 3) for _, more_, _ in found.values()}) > 1:  # KiCad has one margin for both sides
                found = {"F": found["F"]}
            for end, (key, margin, exact) in found.items():
                self.taken.add(key)
                if not exact:
                    self.changed[f"openings of the mask and the stencil whose corners are now rounded by their margin, by less than {ROUND:g} mm"] += 1
                layers.append(f"{end}.{what}")
                words = words.replace(f" ({word} {num(margin)})", "") + f" ({word} {num(margin)})"
        if hole and usual:
            others = [n for n in self.names if n != "F.Cu"]
            if not front or any(n not in lands or lands[n] is not usual and lands[n].covers.symmetric_difference(usual.covers).area > 1e-4 for n in others):
                stack = []  # one land that is another is enough to say them all: KiCad gives none to a layer that is not here
                for layer in others:
                    a, b, c = self.shape(lands[layer], at, angle) if layer in lands else ("circle", "(size 0 0)", "")
                    stack.append(f'(layer "{layer}" (shape {a}) {b}{self.shift(lands.get(layer), at, angle) if a != "custom" else ""}{c})')
                extra = f" (padstack (mode custom) {' '.join(stack)})"
        x, y = _turned((at[0] - at_part[0], at_part[1] - at[1]), turn)
        sort = ("thru_hole" if hole.plated else "np_thru_hole") if hole else "smd"
        pad = (f"(pad {quoted(name)} {sort} {kind} (at {num(x)} {num(y)} {num(angle)}) {size}{bore} (layers {' '.join(map(quoted, layers))}){more if kind == 'roundrect' else ''}"
               f"{f' (net {quoted(net)})' if net and sort != 'np_thru_hole' else ''}{words}{more if kind == 'custom' else ''}{extra} {self.uid()})")
        return [pad, *(line for end in ("F.Cu", "B.Cu") if end in lands or hole for line in self.figures(
            shapely.union_all([a.covers if isinstance(a, Feature) else a.area for a in (lands.get(end), hole) if a]), end[0], at_part, turn))]

    @staticmethod
    def shift(land: Feature | None, at: Point, angle: float) -> str:
        """How far a land lies off its hole."""
        if land is None or math.dist(land.at, at) <= SPOT:
            return ""
        x, y = _turned((land.at[0] - at[0], at[1] - land.at[1]), angle)
        return f" (offset {num(x)} {num(y)})"

    def part(self, part: Part, side: str, number: int) -> None:
        """A part with its pads. The lands of a pin lie where the net data says, whatever its package looks like."""
        turn, pads, holes = part.angle, [], False
        for nth, pin in enumerate(part.pins):
            mine = [key for key in self.pieces.get(("pin", side, number, nth), ()) if key not in self.taken]
            if not any(key in self.holes or key[0] in self.named for key in mine):
                mine += self.under(pin, part)
            bored = [self.holes[key] for key in mine if key in self.holes]
            for key in mine:
                if key[0] in self.named and self.features[key].kind == "line" and self.features[key].runs[0][2] == 0:
                    self.features[key] = _as_pad(self.features[key])  # so Fusion draws a land that is an oval
            lands = [(self.named[key[0]], key) for key in mine if key[0] in self.named and self.features[key].kind == "pad" and self.features[key].dark]
            for hole in bored:
                on = {}
                for name, key in lands:
                    if key not in self.taken and name not in on and self.features[key].covers.distance(shapely.Point(hole.at)) < SPOT:
                        on[name] = self.features[key]
                        self.taken.add(key)
                pads += self.pad(pin.name, pin.net, on, hole, part.at, turn)
                holes = True
            for name, key in lands:
                if key not in self.taken and name in ("F.Cu", "B.Cu"):
                    self.taken.add(key)
                    pads += self.pad(pin.name, pin.net, {name: self.features[key]}, None, part.at, turn)
                    bored = bored or [None]  # type: ignore[list-item]
            self.taken.update(key for key in mine if key in self.holes)
            if not bored:  # its copper is an area that is drawn
                areas = [key for key in mine if self.named.get(key[0]) in ("F.Cu", "B.Cu") and self.features[key].kind == "area" and self.features[key].covers.area > 1e-4]
                if areas:
                    key = max(areas, key=lambda k: self.features[k].covers.area)
                    self.taken.add(key)
                    pads += self.pad(pin.name, pin.net, {self.named[key[0]]: _as_pad(self.features[key])}, None, part.at, turn)
                elif not mine and sum(p.name == pin.name for p in part.pins) == 1:  # of several with one name the first has the copper of all
                    self.changed["pins without copper, left out"] += 1
        fields = {"Value": part.value, **{k: v for k, v in part.said.items() if k.lower() not in ("reference", "value", "footprint", "datasheet", "description")}}
        self.footprint(part.package or "part", "B" if part.under else "F", part.at, turn, {"Reference": part.ref, **fields}, "through_hole" if holes else "smd", pads)

    def under(self, pin: Pin, part: Part) -> list[tuple[str, int]]:
        """What is at the place of a pin of which the net data does not say what it is: a hole, or the smallest area of copper that
        lies there, is of the pin's net and no larger than the part."""
        if holes := [key for key, hole in self.holes.items() if key not in self.owners and key not in self.taken and math.dist(hole.at, pin.at) <= SPOT]:
            return [*holes, *self.around(pin.at)]
        spot, (layer, features) = shapely.Point(pin.at), self.outer[part.under]
        found = [(f.covers.area, i) for i, f in enumerate(features) if f.kind == "area" and (layer, i) not in self.taken and not f.covers.is_empty
                 and self.owners.get((layer, i), ("", ()))[0] == pin.net and f.covers.intersects(spot)
                 and max(math.dist(part.at, (x, y)) for x in f.covers.bounds[::2] for y in f.covers.bounds[1::2]) < part.reach + 1.0]
        return [(layer, min(found)[1])] if found else []

    def footprint(self, name: str, side: str, at: Point, turn: float, fields: dict[str, str], kind: str, pads: list[str]) -> None:
        hidden = f'(at 0 0 {num(turn)}) (layer "{side}.Fab") (hide yes) {self.uid()} (effects (font (size 1 1) (thickness 0.15)){" (justify mirror)" if side == "B" else ""})'
        self.body.append("\n  ".join([f'(footprint {quoted("odb:" + name)} (layer "{side}.Cu") {self.uid()} (at {_xy(at)} {num(turn)})',
                                      *(f"(property {quoted(k)} {quoted(v)} {hidden})" for k, v in fields.items()), f"(attr {kind})", *pads]) + ")")

    # ---- everything else

    def via(self, net: str, hole: Hole, lands: dict[str, Feature]) -> str:
        """A round hole that joins layers, with a round land on some of them."""
        inside = [n for n in self.names if self.names.index(hole.span[0]) <= self.names.index(n) <= self.names.index(hole.span[1])]
        sizes = {n: lands[n].symbol.size[0] for n in inside if n in lands}  # type: ignore[union-attr]
        size = sizes.get(inside[0], hole.size[0])  # without a land there one that the drill takes away
        own = [f'(layer "{n}" (size {num(sizes.get(n, 0.0))}))' for n in inside[1:]] if any(abs(sizes.get(n, 0.0) - size) > 1e-6 for n in inside) else []
        ends = {inside[0], inside[-1]}
        kind = "" if ends == {"F.Cu", "B.Cu"} else " blind" if ends & {"F.Cu", "B.Cu"} else " buried"
        shut = {}
        for side in "FB":
            got = self.opening(f"{side}.Mask", lands[f"{side}.Cu"]) if f"{side}.Cu" in lands else None
            shut[side] = got is None or abs(got[1] - self.mask) > SPOT
            if got and not shut[side]:
                self.taken.add(got[0])
        return (f"(via{kind} (at {_xy(hole.at)}) (size {num(size)}) (drill {num(hole.size[0])}) (layers {quoted(inside[0])} {quoted(inside[-1])}) "
                f"(tenting (front {'yes' if shut['F'] else 'no'}) (back {'yes' if shut['B'] else 'no'})) (free yes) "
                f"{f'(padstack (mode custom) {chr(32).join(own)}) ' if own else ''}{f'(net {quoted(net)}) ' if net else ''}{self.uid()})")

    def drawn(self, f: Feature, layer: str, net: str = "") -> Iterable[str]:
        """A feature as something drawn on the board; on copper with its net."""
        own = f" (net {quoted(net)})" if net else ""
        if f.kind == "line":
            for p, q, bow in f.runs:
                way = f"(start {_xy(p)}) {f'(mid {_xy(middle(p, q, bow))}) ' if bow else ''}(end {_xy(q)})"
                if layer.endswith(".Cu"):
                    yield f'({"arc" if bow else "segment"} {way} (width {num(f.pen)}) (layer "{layer}"){own or " (net " + chr(34) * 2 + ")"} {self.uid()})'
                else:
                    yield f'(gr_{"arc" if bow else "line"} {way} (stroke (width {num(f.pen)}) (type solid)) (layer "{layer}") {self.uid()})'
        elif f.kind == "pad" and f.symbol and f.symbol.kind == "circle":
            yield (f"(gr_circle (center {_xy(f.at)}) (end {_xy((f.at[0] + f.symbol.size[0] / 2, f.at[1]))}) (stroke (width 0) (type solid)) (fill yes) "
                   f'(layer "{layer}"){own} {self.uid()})')
        else:
            for area in _polygons(f.covers):
                yield f'(gr_poly {_pts(area)} (stroke (width 0) (type solid)) (fill yes) (layer "{layer}"){own} {self.uid()})'

    def letters(self, f: Feature, layer: str) -> str:
        assert f.symbol is not None
        w, h = f.symbol.size
        return (f'(gr_text {quoted(f.text)} (at {_xy(f.at)} {num(f.angle)}) (layer "{layer}") {self.uid()} (effects (font (size {num(h)} {num(w)}) (thickness {num(f.pen)})) '
                f"(justify left bottom{' mirror' if f.mirrored else ''})))")

    def edges(self) -> Iterable[str]:
        line = f'(stroke (width 0.05) (type solid)) (layer "Edge.Cuts")'  # noqa: F541
        for _, ring in self.job.outline:
            if len(ring) == 2 and all(abs(abs(turn) - 180) < 0.01 for *_, turn in ring):
                yield f"(gr_circle (center {_xy(middle(*ring[0][:2], 0.0))}) (end {_xy(ring[0][0])}) {line} (fill no) {self.uid()})"
                continue
            for a, b, turn in ring:
                yield f"(gr_{'arc' if turn else 'line'} (start {_xy(a)}) {f'(mid {_xy(middle(a, b, turn))}) ' if turn else ''}(end {_xy(b)}) {line} {self.uid()})"

    def margin(self, what: str) -> float:
        """By how much most pads are open wider than their land."""
        found: Counter[float] = Counter()
        for (name, _), f in self.features.items():
            if self.named.get(name) in ("F.Cu", "B.Cu") and f.kind == "pad" and (got := self.opening(f"{self.named[name][0]}.{what}", f)):
                found[round(got[1], 4)] += 1
        return found.most_common(1)[0][0] if found else 0.0

    def text(self) -> str:
        job = self.job
        if any(not f.dark for layer in job.layers for f in layer.features):
            raise ValueError("something is drawn in the negative, which this does not read yet")
        if not job.outline:
            self.changed["the job has no outline of the board, so none is drawn"] = 1
        self.mask, self.paste = self.margin("Mask"), self.margin("Paste")
        for side, parts in (("T", [p for p in job.parts if not p.under]), ("B", [p for p in job.parts if p.under])):
            for i, part in enumerate(parts):
                self.part(part, side, i)
        for key in self.holes:
            if key not in self.taken:
                self.lone(key)
        for (name, i), f in self.features.items():
            if name in self.named and (name, i) not in self.taken:
                self.body += self.drawn(f, self.named[name], self.owners.get((name, i), ("", ()))[0])
        for layer, side in self.sides:
            for i, f in enumerate(layer.features):
                if (layer.name, i) in self.features and (layer.name, i) not in self.taken:
                    self.body += self.drawn(f, side)
        for layer in job.layers:
            if layer.name in job.called:
                self.body += [self.letters(f, self.named.get(layer.name, job.called[layer.name])) for f in layer.features if f.kind == "text"]
        self.body += self.edges()
        names = [(0 if n == "F.Cu" else 2 if n == "B.Cu" else 2 + 2 * i, n) for i, n in enumerate(self.names)]
        given = {self.named[layer.name]: layer.name for layer in job.copper}
        users = [(9, "F.Adhes"), (11, "B.Adhes"), (13, "F.Paste"), (15, "B.Paste"), (5, "F.SilkS"), (7, "B.SilkS"), (1, "F.Mask"), (3, "B.Mask"), (17, "Dwgs.User"),
                 (19, "Cmts.User"), (21, "Eco1.User"), (23, "Eco2.User"), (25, "Edge.Cuts"), (27, "Margin"), (31, "F.CrtYd"), (29, "B.CrtYd"), (35, "F.Fab"), (33, "B.Fab")]
        layers = [f'({i} "{n}" signal{f" {quoted(given[n])}" if n in given else ""})' for i, n in names] + [f'({i} "{n}" user)' for i, n in users]
        return "\n ".join([
            f'(kicad_pcb (version 20260206) (generator "easyconv") (generator_version "10.0") (general (thickness {num(job.thickness or 1.6)}) (legacy_teardrops no))',
            '(paper "A3")', f"(layers {' '.join(layers)})", f"(setup (pad_to_mask_clearance {num(self.mask)}) (pad_to_paste_clearance {num(self.paste)}) "
            "(allow_soldermask_bridges_in_footprints yes) (tenting (front yes) (back yes)))", *self.body]) + ")\n"

    def lone(self, key: tuple[str, int]) -> None:
        """A hole that is of no part: a via with the lands around it, a pad of its own, or a hole of the board."""
        hole, (net, piece) = self.holes[key], self.owners.get(key, ("", ()))
        self.taken.add(key)
        lands: dict[str, tuple[str, int]] = {}
        for other in (*self.pieces.get(piece, ()), *self.around(hole.at)):
            if other[0] in self.named and other not in self.taken and self.features[other].kind == "pad" and math.dist(self.features[other].at, hole.at) <= SPOT:
                lands.setdefault(self.named[other[0]], other)
        round_ = hole.size[0] - hole.size[1] < 1e-6 and all((s := self.features[o].symbol) and s.kind == "circle" for o in lands.values())
        if hole.plated or lands or not self.job.outline:  # drawn on a board without an edge it would be the edge
            self.taken.update(lands.values())
            on = {name: self.features[o] for name, o in lands.items()}
            if hole.plated and lands and round_:
                self.body.append(self.via(net, hole, on))
            else:
                self.footprint("pad", "F", hole.at, 0.0, {"Reference": "", "Value": ""}, "through_hole exclude_from_pos_files exclude_from_bom", self.pad("1", net, on, hole, hole.at, 0.0))
            return
        self.body += [f'(gr_poly {_pts(p)} (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") {self.uid()})' for p in _polygons(hole.area)] \
            if hole.size[0] - hole.size[1] > 1e-6 else \
            [f'(gr_circle (center {_xy(hole.at)}) (end {_xy((hole.at[0] + hole.size[0] / 2, hole.at[1]))}) (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") {self.uid()})']

    def around(self, at: Point) -> list[tuple[str, int]]:
        """The lands about a place."""
        x, y = round(at[0] * 50), round(at[1] * 50)
        return [k for i in (-1, 0, 1) for j in (-1, 0, 1) for k in self.lands.get((x + i, y + j), ()) if math.dist(self.features[k].at, at) <= SPOT]


def _as_pad(f: Feature) -> Feature:
    """An area or a line that is a pin's only copper, as a pad of its own shape."""
    if f.kind == "line":
        (a, b, _), *_ = f.runs
        long = math.dist(a, b) + f.pen
        return Feature("pad", True, f.said, at=((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), turn=-math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), symbol=Symbol(
            "oval" if a != b else "circle", (long, f.pen), f.pen / 2, shapely.LineString([(f.pen / 2 - long / 2, 0), (long / 2 - f.pen / 2, 0)]).buffer(f.pen / 2)))
    area = max(_polygons(f.covers), key=lambda p: p.area)
    at = area.representative_point().coords[0]
    x0, y0, x1, y1 = area.bounds
    return Feature("pad", True, f.said, at=at, symbol=Symbol("", (x1 - x0, y1 - y0), 0.0, shapely.transform(area, lambda c: c - at)))


def _wider(land: Feature, opening: Feature) -> tuple[float, bool] | None:
    """By how much an opening is wider than a land, if it is so all around, and whether its corners are as much rounder."""
    a, b = land.symbol, opening.symbol
    assert a is not None and b is not None
    (w, h), (x, y) = a.size, b.size
    if a.kind != "circle" or b.kind != "circle":
        off = (land.angle - opening.angle) % 180
        if abs(off - 90) < 0.01:
            x, y = y, x
        elif min(off, 180 - off) > 0.01 and not a.kind == b.kind == "":
            return None
    dx, dy = (x - w) / 2, (y - h) / 2
    if abs(dx - dy) > SPOT:
        return None
    off = abs(max(a.corner + dx, 0.0) - b.corner) * (math.sqrt(2) - 1) if a.kind and b.kind else \
        shapely.hausdorff_distance(land.covers.buffer(dx) if dx else land.covers, opening.covers)
    return (round(dx, 5), off <= SPOT) if off <= ROUND else None


def least(job: Job) -> dict[str, float]:
    """The least gaps on the board, by KiCad's names for its rules, where they are less than EasyEDA asks for by itself."""
    found: dict[str, float] = {}

    def gap(rule: str, usual: float, one: list[BaseGeometry], two: list[BaseGeometry], nets: tuple[list[str | None], list[str | None]] | None = None) -> None:
        if not one or not two:
            return
        close = [(one[i], two[j]) for i, j in near(one, two, usual) if not nets or nets[0][i] != nets[1][j]]
        if apart := [d for d in shapely.distance(*zip(*close)) if d >= MADE] if close else []:
            found[rule] = min(found.get(rule, math.inf), math.floor(min(apart) * 1000 + 1e-6) / 1000)

    edge = [shapely.LineString(line_of(ring)) for _, ring in job.outline if ring]
    holes = [(hole.area, job.owners.get(key, (None,))[0], hole.span) for key, hole in job.holes.items()]
    order = [layer.name for layer in job.copper]
    for level, layer in enumerate(job.copper):
        copper = [(f.covers, job.owners.get((layer.name, i), (None,))[0]) for i, f in enumerate(layer.features) if f.dark and not f.covers.is_empty]
        areas, nets = [c for c, _ in copper], [n for _, n in copper]
        gap("min_clearance", STANDARD["min_clearance"], areas, areas, (nets, nets))
        gap("min_copper_edge_clearance", STANDARD["min_copper_edge_clearance"], areas, edge)
        here = [(area, net) for area, net, span in holes if order.index(span[0]) <= level <= order.index(span[1])]
        gap("min_hole_clearance", STANDARD["min_hole_clearance"], areas, [h for h, _ in here], (nets, [n for _, n in here]))
    bored = [area for area, *_ in holes]
    gap("min_hole_to_hole", STANDARD["min_hole_to_hole"], bored, bored)
    return found


def write(job: Job, board: Path) -> dict[str, int]:
    """Write the board and its project, and say what is otherwise there than in the job."""
    writer, gaps = _Writer(job), least(job)
    board.write_text(writer.text(), encoding="utf-8")
    for rule, what in RULES.items():
        if rule in gaps:
            writer.changed[f"a job has no rules: the least gap on the board between {what}, {gaps[rule]:g} mm, is the rule now"] = 1
    board.with_suffix(".kicad_pro").write_text(json.dumps({
        "board": {"design_settings": {"rules": {rule: gaps.get(rule) for rule in RULES}}}, "meta": {"filename": board.with_suffix(".kicad_pro").name, "version": 3},
        "net_settings": {"classes": [{"name": "Default", "clearance": gaps.get("min_clearance")}], "meta": {"version": 4}}, "schematic": {}, "sheets": [], "text_variables": {}}), encoding="utf-8")
    return dict(writer.changed)
