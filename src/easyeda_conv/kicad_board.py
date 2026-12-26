"""Read a .kicad_pcb as a Board, without KiCad. Y points up here and down in KiCad's file."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import shapely

from .board_reader import Board, Pad, Pour, Segment, rounded_rectangle
from .easyeda_pro import _arc, _rings
from .figures import HAIR, LAYERS, Bows, Figure, Run, bows, circle, line_of, rounded, straight
from .geom import Point, Shape, box_of, keyholed, point_segment_distance, polygon_area, seamed, solid, stroke, transform
from .kicad_11 import as_ten
from .sexpr import _all, _one, parse

MIL = 0.0254
PEN = 0.1  # mm: what KiCad plots a line without a width with


def _one_list(node: list[Any], name: str) -> list[Any]:
    return next(_all(node, name), [])


def _at(values: list[Any]) -> Point:
    return float(values[0]), -float(values[1])


def _through(a: Point, m: Point, b: Point) -> float:
    """Radians the arc from a through m to b turns by, counter-clockwise positive; 0 on a line."""
    twice = (m[0] - a[0]) * (b[1] - a[1]) - (m[1] - a[1]) * (b[0] - a[0])
    if abs(twice) < 1e-12:
        return 0.0
    seen = ((a[0] - m[0]) * (b[0] - m[0]) + (a[1] - m[1]) * (b[1] - m[1])) / (math.dist(a, m) * math.dist(b, m))
    return math.copysign(2 * (math.pi - math.acos(max(-1.0, min(1.0, seen)))), twice)


def _bow(node: list[Any]) -> tuple[Run, ...]:
    """An arc through three points, a whole circle where it ends as it began."""
    a, m, b = (_at(_one(node, k)) for k in ("start", "mid", "end"))
    if math.dist(a, b) < 1e-6 < math.dist(a, m):
        return circle(((a[0] + m[0]) / 2, (a[1] + m[1]) / 2), a)
    return ((a, b, math.degrees(_through(a, m, b))),)


def _points(node: list[Any]) -> list[Point]:
    """The points of a (pts ...), its arcs as chords."""
    found: list[Point] = []
    for item in _one(node, "pts"):
        if item[0] == "xy":
            found.append(_at(item[1:]))
        elif item[0] == "arc":
            found += line_of(_bow(item))
    return found


def _runs(node: list[Any]) -> tuple[tuple[Run, ...], bool]:
    """A gr_/fp_ figure in its own frame as straight and circular runs, and whether it closes."""
    kind = str(node[0]).partition("_")[2]
    if kind == "line":
        return ((_at(_one(node, "start")), _at(_one(node, "end")), 0.0),), False
    if kind == "circle":
        return circle(_at(_one(node, "center")), _at(_one(node, "end"))), True
    if kind == "arc":
        return _bow(node), False
    if kind == "rect":
        (x0, y0), (x1, y1) = _at(_one(node, "start")), _at(_one(node, "end"))
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        return tuple(((a[0] + x, a[1] + y), (b[0] + x, b[1] + y), turn) for a, b, turn in
                     rounded(abs(x1 - x0), abs(y1 - y0), float((_one(node, "radius") or [0])[0]))), True
    if kind == "poly" and any(item[0] == "arc" for item in _one(node, "pts")):
        found: list[Run] = []
        for item in _one(node, "pts"):
            piece = _bow(item) if item[0] == "arc" else ((_at(item[1:]), _at(item[1:]), 0.0),)
            found += [(found[-1][1] if found else piece[0][0], piece[0][0], 0.0), *piece]
        return tuple(run for run in (*found, (found[-1][1], found[0][0], 0.0)) if math.dist(run[0], run[1]) > 1e-9), True
    if kind == "poly":
        return straight(_points(node), True), True
    if kind == "curve":
        (a, b, c, d) = _points(node)
        return straight([tuple((1 - t) ** 3 * a[k] + 3 * (1 - t) ** 2 * t * b[k] + 3 * (1 - t) * t * t * c[k] + t ** 3 * d[k]
                               for k in (0, 1)) for t in (i / 24 for i in range(25))], False), False  # type: ignore[misc]
    return (), False


def drawn(node: list[Any]) -> tuple[list[Point], bool]:
    """Points of a gr_/fp_ figure in its own frame, and whether they close."""
    runs, closed = _runs(node)
    return line_of(runs)[:-1] if closed else line_of(runs), closed


def traced(net: str, layer: int, width: float, run: Run, trace: int) -> list[Segment]:
    """A track along a run, a round one in chords."""
    a, b, turn = run
    if not turn:
        return [Segment(net, layer, width, a, b, trace)]
    sweep = math.radians(turn)
    chords, length = _arc(a, b, sweep), math.dist(a, b) / (2 * math.sin(abs(sweep) / 2)) * abs(sweep)
    return [Segment(net, layer, width, p, q, trace, True, length / (len(chords) - 1)) for p, q in zip(chords, chords[1:])]


def _land(pad: list[Any], what: str, holed: set[str]) -> tuple[list[Point], float]:
    """A pad's copper about its own centre, unturned: points and the radius they are swept with. One with holes is named
    in `holed`."""
    shape = pad[3]
    w, h = (float(v) for v in _one(pad, "size"))
    if shape == "circle":
        return [(0.0, 0.0)], w / 2  # KiCad reads the first size alone
    if shape == "oval":
        r, dx, dy = min(w, h) / 2, max(w - h, 0) / 2, max(h - w, 0) / 2
        return [(-dx, -dy), (dx, dy)] if dx or dy else [(0.0, 0.0)], r
    if shape == "rect":
        return rounded_rectangle(w, h, 0.0), 0.0
    if shape == "roundrect":
        r = min(w, h) * float((_one(pad, "roundrect_rratio") or [0.25])[0])
        cut = min(w, h) * float((_one(pad, "chamfer_ratio") or [0])[0])
        if not cut or not _one(pad, "chamfer"):
            return rounded_rectangle(w, h, r), 0.0
        corners = [("top_right", 1, 1), ("top_left", -1, 1), ("bottom_left", -1, -1), ("bottom_right", 1, -1)]
        found: list[Point] = []
        for name, sx, sy in corners:
            straight_one = name in _one(pad, "chamfer")
            c = cut if straight_one else r
            ends = [(sx * w / 2, sy * (h / 2 - c)), (sx * (w / 2 - c), sy * h / 2)][::sx * sy]
            found += ends if straight_one or not r else _arc(*ends, math.pi / 2)
        return found, 0.0
    if shape == "trapezoid":
        dy, dx = (float(v) / 2 for v in _one(pad, "rect_delta") or (0, 0))
        return [(-w / 2 - dx, -h / 2 + dy), (w / 2 + dx, -h / 2 - dy), (w / 2 - dx, h / 2 + dy), (-w / 2 + dx, h / 2 - dy)], 0.0
    if shape == "custom":
        anchor = (_one(_one_list(pad, "options"), "anchor") or ["rect"])[0]
        rings = [rounded_rectangle(w, h, 0.0) if anchor == "rect" else
                 [(w / 2 * math.cos(math.pi * i / 24), w / 2 * math.sin(math.pi * i / 24)) for i in range(48)]]
        for figure in _one(pad, "primitives"):
            points, closed = drawn(figure)
            pen = float((_one(figure, "width") or [0])[0]) / 2
            pen = pen if pen > 0.005 else 0.0  # what converters of libraries leave: a pen of 0.01 mm
            solid = closed and (str((_one(figure, "fill") or ["yes" if figure[0] == "gr_poly" or not pen else "no"])[0]) in ("yes", "solid"))
            rings += [points] if solid and len(points) > 2 else []
            rings += [stroke(a, b, pen) for a, b in zip(points, points[1:] + points[:1] * closed)] if pen else []
        area = shapely.union_all([shapely.make_valid(shapely.Polygon(r), method="structure", keep_collapsed=False) for r in rings], grid_size=1e-6)
        # shortcut: a pad of several islands keeps the largest, write the others as copper when a real one has them
        land = max(shapely.get_parts(area), key=lambda part: part.area)
        if holes := [hole.coords[:-1] for hole in land.interiors if shapely.Polygon(hole).area > 1e-6]:
            holed.add(what)
        return keyholed(land.exterior.coords[:-1], holes), 0.0
    raise ValueError(f"{what}: a {shape} pad")


def lands_left_out(pad: list[Any], copper: list[str]) -> dict[str, float]:
    """The round lands of a hole without plating, by layer, where KiCad draws them on the screen and in no Gerber file: it
    leaves out all as soon as one is no larger than the hole."""
    drill, own = _one(pad, "drill"), {str(n[1]): _one(n, "size")[0] for n in _all(_one_list(pad, "padstack"), "layer")}
    if pad[2:4] != ["np_thru_hole", "circle"] or not drill or not isinstance(drill[0], float):
        return {}
    usual = _one(pad, "size")[0]
    sizes = {name: usual if name == "F.Cu" else own.get(name, own.get("Inner", usual) if name != "B.Cu" else usual) for name in copper}
    return {name: size for name, size in sizes.items() if size > drill[0]} if min(sizes.values()) <= drill[0] else {}


def settled(p: Pad, layers: int) -> Pad:
    """A drilled pad with lands of its own by layer, without those that have no size or go with the hole."""
    def seen(land: Shape | None) -> Shape | None:
        across = (land.box[2] - land.box[0], land.box[3] - land.box[1]) if land else (0.0, 0.0)
        return land if min(across) > 1e-4 and max(across) > p.hole + 1e-4 else None

    return p.with_lands({i: seen(p.land_on(i)) for i in range(layers)}) if p.hole and p.lands and p.part else p


def _tented(node: list[Any], usual: tuple[bool, ...]) -> tuple[bool, ...]:
    """Whether the mask covers vias above and below; `usual` where the record does not say."""
    said = _one(node, "tenting")
    sides = {str(v[0]): str(v[1]) for v in said if isinstance(v, list)}  # (front no) (back yes), since KiCad 10
    if sides or not said:
        return tuple({"yes": True, "no": False}.get(sides.get(side, ""), covered) for side, covered in zip(("front", "back"), usual))
    return "front" in said, "back" in said


def read_board(path: Path) -> Board:
    data = path.read_bytes()
    tree = parse(as_ten(data.decode("utf-8")))
    if tree[0] != "kicad_pcb":
        raise ValueError(f"{path} is not a KiCad board")
    named = [str(row[1]) for row in _one(tree, "layers") if isinstance(row, list) and str(row[1]).endswith(".Cu")]
    copper = [n for n in named if n != "B.Cu"] + ["B.Cu"]
    index = {name: i for i, name in enumerate(copper)}
    numbered = {int(n[1]): str(n[2]) for n in _all(tree, "net") if len(n) > 2}

    def net_of(node: list[Any]) -> str:
        value = _one(node, "net")
        if not value:
            return str((_one(node, "net_name") or [""])[0])
        return numbered.get(int(value[0]), "") if isinstance(value[-1], float) else str(value[-1])

    def layers_of(node: list[Any]) -> frozenset[int] | None:
        """Copper layers a record names; None for all of them."""
        names = [str(v) for v in _one(node, "layers") or _one(node, "layer")]
        if "*.Cu" in names:
            return None
        found = {index[n] for n in names if n in index} | ({0, len(copper) - 1} if "F&B.Cu" in names else set())
        return None if len(found) == len(copper) and len(copper) > 1 else frozenset(found)

    setup = _one_list(tree, "setup")
    drawn_open = str((_one(_one_list(setup, "pcbplotparams"), "viasonmask") or ["no"])[0]) in ("yes", "true")  # before KiCad 9
    covered = _tented(setup, (not drawn_open,) * 2)
    swell = float((_one(setup, "pad_to_mask_clearance") or [0.0])[0])

    figures: list[Figure] = []
    painted = 0  # pads that are drawn on the silkscreen, too, where the mask is open
    ringed = 0  # holes without plating whose lands KiCad leaves out of its Gerber files

    def said(common: str, nodes: Iterable[list[Any]], *names: str) -> float:
        return float(next((v[0] for v in (*(_one(n, w) for n in nodes for w in names), _one(setup, common)) if v), 0.0))

    def openings(pad: list[Any], footprint: list[Any], land: list[Point], place: Callable[[Point], Point], of: tuple[str, Point],
                 layers: frozenset[int] | None, bore: float) -> tuple[float | None, ...]:
        """What the mask and the stencil leave open of a pad, wider than its land by so much: above, below, above, below.
        What EasyEDA's pads have no opening for is a figure: one in the stencil that lies over a hole or is not as much wider
        one way as the other, and one on the side of the board where the pad has no copper. So is a pad on the silkscreen, unless
        the mask is open there: a factory cuts the silkscreen off."""
        nonlocal painted
        nodes, names, (w, h), kind = (pad, footprint), {str(n) for n in _one(pad, "layers")}, _one(pad, "size"), str(pad[3])
        h = w if kind == "circle" else h
        simple, bare = kind in ("circle", "rect", "roundrect", "oval") and not _one(pad, "chamfer"), layers == frozenset()
        if not simple:  # the size may be that of a point the pad is drawn around
            x0, y0, x1, y1 = box_of(land)
            w, h = x1 - x0, y1 - y0
        mask = 0.0 if bare else said("pad_to_mask_clearance", nodes, "solder_mask_margin")
        ratio = 0.0 if bare else said("pad_to_paste_clearance_ratio", nodes, "solder_paste_margin_ratio", "solder_paste_ratio")
        paste = 0.0 if bare else said("pad_to_paste_clearance", nodes, "solder_paste_margin")
        found: list[float | None] = []
        for i, layer in enumerate(("F.Mask", "B.Mask", "F.Paste", "B.Paste", "F.SilkS", "B.SilkS")):
            dx, dy = ((mask, mask), (paste + ratio * w, paste + ratio * h), (0.0, 0.0))[i // 2]
            open_ = bool(names & {layer, f"*{layer[1:]}"}) and min(w + 2 * dx, h + 2 * dy) > 1e-4
            if i > 3 and open_ and not bare and mask >= 0 and names & {f"{layer[0]}.Mask", "*.Mask"}:
                painted, open_ = painted + 1, False
            other_side = not bore and layers is not None and (0, len(copper) - 1)[i % 2] not in layers
            if not open_ or not other_side and (i < 2 or i < 4 and not bore and (not simple or abs(dx - dy) < 1e-4)):
                found.append(mask if open_ and i < 2 else paste + ratio * min(w, h) if open_ else None)
                continue
            if simple:
                x, y = w + 2 * dx, h + 2 * dy
                r = max(0.0, dx) if kind == "rect" else min(x, y) * (float((_one(pad, "roundrect_rratio") or [0.25])[0]) if kind == "roundrect" else 0.5)
                runs = circle(place((0.0, 0.0)), place((x / 2, 0.0))) if kind == "circle" else tuple((place(a), place(b), turn) for a, b, turn in rounded(x, y, r))
            else:  # shortcut: one narrower than a land of another shape is as wide as it
                runs = straight(map(place, land), True)
            figures.append(Figure(layer, runs, 0.0 if simple else max(0.0, 2 * min(dx, dy)), filled=True, of=of))
            found.append(None)
        return tuple(found[:4])

    def drawing(node: list[Any], place: Callable[[Point], Point], of: tuple[str, Point] | None) -> None:
        """A figure on the silkscreen, in the mask or in the stencil."""
        names = {str(v) for v in _one(node, "layers") or _one(node, "layer")}
        on = [n for n in LAYERS.values() if n in names or f"*{n[1:]}" in names]
        if not on:
            return
        runs, closed = _runs({"segment": ["gr_line", *node[1:]], "arc": ["gr_arc", *node[1:]]}.get(str(node[0]), node))
        filled, width = pen(node, closed)
        if any(n.endswith(".Cu") for n in names):  # an opening over copper that is drawn
            width += 2 * said("pad_to_mask_clearance", (node,), "solder_mask_margin")
        if width > 0 and max((math.dist(runs[0][0], b) for _, b, _ in runs), default=0.0) < 1e-3:  # a dot
            spot = _at(_one(node, "start") or _one(node, "center") or [0, 0])
            runs, filled, width = circle(spot, (spot[0] + width / 2, spot[1])), True, 0.0
        if runs and (filled or width > 0):
            ways = [tuple((place(a), place(b), turn) for a, b, turn in runs)]
            if filled and node[0].endswith("_poly"):
                ring = Figure("", ways[0]).ring()
                if (plain := solid(ring)) != [ring]:
                    ways = [straight(one, True) for one in plain]
            figures.extend(Figure(n, way, 0.0 if filled and width <= HAIR else width, filled, of) for n in on for way in ways)

    def pen(node: list[Any], closed: bool) -> tuple[bool, float]:
        """Whether a figure is filled, and the width of the pen around it."""
        width = float((_one(_one_list(node, "stroke"), "width") or _one(node, "width") or [0])[0])
        filled = closed and str((_one(node, "fill") or ["no"])[0]) in ("yes", "solid")
        return filled, width if filled or width > 0 else PEN

    pads: list[Pad] = []
    holes: list[tuple[Point, float, str]] = []
    bare: list[tuple[str, Point, float | None, float | None]] = []  # holes without copper: how much wider the mask opens above and below
    segments: list[Segment] = []
    pours: list[Pour] = []
    keepouts: list[tuple[frozenset[int] | None, Shape]] = []
    edges: list[list[Point]] = []
    arcs: Bows = {}  # of the edge
    parts: list[tuple[str, str]] = []
    footprints: dict[str, tuple[str, bool]] = {}
    footprint_copper: list[tuple[str, int, Shape]] = []  # part, copper layer, area
    custom: set[tuple[str, str]] = set()
    holed: set[str] = set()  # kinds of objects, and pads, with an area that has holes
    fills: list[tuple[str, int, tuple[Point, ...]]] = []  # poured copper: net, layer, outline
    waiting: list[tuple[Pad, set[int]]] = []  # with the layers they have a land on only where something of their net comes to the hole
    firm: dict[int, set[int]] = {}  # by the id of such a pad, the layers it has a land on whatever comes

    def lands(node: list[Any], pad: Pad, placed: Callable[[list[Any], list[Any]], Shape | None]) -> None:
        """The layers on which a drilled pad or a via has a land of its own, or none."""
        for own in _all(_one_list(node, "padstack"), "layer"):
            for layer in range(1, len(copper) - 1) if own[1] == "Inner" else [index[str(own[1])]] if own[1] in index else []:
                if (land := placed(own, _one(own, "offset") or [0.0, 0.0])) != pad.shape:
                    pad.lands[layer] = land
        said = lambda name: next(((n[1:] or ["yes"])[0] == "yes" for n in _all(node, name)), False)  # noqa: E731
        every = set(range(len(copper)) if pad.layers is None else pad.layers)
        if said("start_end_only"):
            pad.lands.update(dict.fromkeys(every - {min(every), max(every)}))
        elif said("remove_unused_layers"):
            poured = {index[str(n)] for n in _one(node, "zone_layer_connections") if n in index}
            firm[id(pad)] = {min(every), max(every)} if said("keep_end_layers") else set()
            waiting.append((pad, every - poured - firm[id(pad)]))

    def figure(node: list[Any], place: Any, owner: str) -> None:
        layers = layers_of(node)
        edge = "Edge.Cuts" in _one(node, "layer")
        if not edge and layers == frozenset():
            return
        runs, closed = _runs(node)
        runs = tuple((place(a), place(b), turn) for a, b, turn in runs)
        if not runs:
            return
        if edge:
            arcs.update(bows(runs))
            edges.append(line_of(runs))
            return
        filled, width = pen(node, closed)
        on = range(len(copper)) if layers is None else sorted(layers)
        if not filled and owner == "copper shape":
            for layer in on:
                for run in runs:
                    segments.extend(traced(net_of(node), layer, width, run, len(segments)))
            return
        if not filled:
            arcs.update(bows(runs))
            footprint_copper.extend((owner, layer, Shape(tuple(line_of(runs)), width / 2)) for layer in on)
            return
        rings = solid(points := line_of(runs)[:-1], width / 2 if width > HAIR else 0.0, seamed if owner == "copper shape" else keyholed)
        if rings != [points]:
            holed.add("copper shapes" if owner == "copper shape" else "copper in footprints")
        for shape in (Shape(tuple(ring), filled=True) for ring in rings):
            if owner != "copper shape":
                footprint_copper.extend((owner, layer, shape) for layer in on)
                continue
            pads.append(Pad(owner, str(len(pads)), net_of(node) or None, layers, shape, shape.centre(), copper=True))

    def zone(node: list[Any], of: tuple[str, Point] | None = None) -> None:
        layers, ban = layers_of(node), _one_list(node, "keepout")
        for piece in _all(node, "filled_polygon"):  # an area with a hatch or a gap of its own on the silkscreen or in the mask
            name = str((_one(piece, "layer") or _one(node, "layer") or [""])[0])
            if name in LAYERS.values() and len(ring := _points(piece)) > 2:
                figures.append(Figure(name, straight(ring, True), filled=True, of=of))
        for piece in _all(node, "filled_polygon"):
            on = layers_of(piece) if _one(piece, "layer") else layers
            fills.extend((net_of(node), layer, tuple(_points(piece))) for layer in on or ())
        rings = [r for r in map(_points, _all(node, "polygon")) if len(r) > 2]
        for ring in ([keyholed(rings[0], rings[1:])] if len(rings) > 1 else solid(rings[0])) if rings else ():  # the others are holes
            if len(ring) != len(rings[0]):
                holed.add("keep-outs" if ban else "pours")
            if ban:
                if _one(ban, "tracks") == ["not_allowed"] and layers != frozenset():
                    keepouts.append((layers, Shape(tuple(ring), filled=True)))
                continue
            for layer in sorted(range(len(copper)) if layers is None else layers):
                if _one_list(_one_list(node, "attr"), "teardrop"):
                    poured = list(_all(node, "filled_polygon"))  # its copper keeps clear of the neighbours, its outline does not
                    shape = Shape(tuple(_points(poured[0]) if len(poured) == 1 else ring), filled=True)
                    pads.append(Pad("copper shape", str(len(pads)), net_of(node) or None, frozenset({layer}), shape,
                                    shape.centre(), copper=True))
                    continue
                pours.append(Pour(net_of(node) or None, layer, bool(list(_all(node, "filled_polygon"))), "4 spoke",
                                  tuple(ring), priority=int((_one(node, "priority") or [0])[0]),
                                  clearance=float((_one(_one_list(node, "connect_pads"), "clearance") or [0])[0])))

    for node in _all(tree, "footprint", "module"):
        x, y, *turned = _one(node, "at")
        turn, at = math.radians(turned[0] if turned else 0.0), _at([x, y])
        texts = {str(p[1]): str(p[2]) for p in _all(node, "property")}
        texts |= {{"reference": "Reference", "value": "Value"}.get(str(t[1]), "-"): str(t[2]) for t in _all(node, "fp_text")
                  if t[1] in ("reference", "value")}
        refdes = texts.get("Reference", "")
        parts.append((refdes, texts.get("Value", "")))
        footprints[refdes] = (str(node[1]).rpartition(":")[2], _one(node, "layer") == ["B.Cu"])

        def place(p: Point, at: Point = at, turn: float = turn) -> Point:
            return transform(p, at=at, angle=turn)

        for pad in _all(node, "pad"):
            px, py, *own = _one(pad, "at")
            spot, angle = place(_at([px, py])), math.radians(own[0] if own else 0.0)
            drill = _one(pad, "drill")
            sizes = [v for v in drill if isinstance(v, float)]
            bore = min(sizes) if sizes else 0.0
            shift = _one(drill, "offset") or [0.0, 0.0]
            layers = layers_of(pad)
            what = f"{refdes}.{pad[1]}"
            if bore:
                holes.append((spot, bore, refdes))
            land, radius = _land(pad, what, holed)
            if pad[3] == "custom":
                custom.add((refdes, str(pad[1])))
            if not bore:  # a pad without a hole is where its copper is
                spot, shift = transform((shift[0], -shift[1]), at=spot, angle=angle), [0.0, 0.0]

            def at_pad(p: Point, spot: Point = spot, angle: float = angle, shift: list[Any] = shift) -> Point:
                return transform((p[0] + shift[0], p[1] - shift[1]), at=spot, angle=angle)

            if pad[2] == "np_thru_hole" and (layers == frozenset() or max(_one(pad, "size")) <= max(sizes) + 1e-4):
                # a hole without copper; its size is the opening in the mask
                wider = (min(_one(pad, "size")) - bore) / 2 + said("pad_to_mask_clearance", (pad, node), "solder_mask_margin")
                bare.append((refdes, spot, *(wider if {f"{side}.Mask", "*.Mask"} & {str(n) for n in _one(pad, "layers")} else None for side in "FB")))
                stencil = [n for n in _one(pad, "layers") if str(n).endswith(".Paste")]
                openings([*pad[:4], *(v for v in pad[4:] if v[0] != "layers"), ["layers", *stencil]], node, land, at_pad, (refdes, at), None, bore)
                continue
            if bore and layers is not None and len(layers & {0, len(copper) - 1}) != 1:  # else a hole with a land on one side of the board
                layers = None
            seen, names = pad, [str(n) for n in _one(pad, "layers")]
            below = next((v for v in _all(_one_list(pad, "padstack"), "layer") if v[1] == "B.Cu"), None) if bore else None
            if below and {"B.Paste", "*.Paste"} & {*names}:  # the stencil below is as wide as the land there
                rest = [v for v in pad[4:] if v[0] in ("solder_paste_margin", "solder_paste_margin_ratio")]
                own_ = [*pad[:3], *_one(below, "shape"), *below[2:], *rest, ["layers", "B.Paste"]]
                off = _one(below, "offset") or [0.0, 0.0]
                openings(own_, node, _land(own_, what, holed)[0], lambda p, at_pad=at_pad, off=off: at_pad(p, shift=off), (refdes, at), None, bore)
                left = [n.replace("*.Paste", "F.Paste") for n in names if n != "B.Paste"]
                seen = [*pad[:4], *(v for v in pad[4:] if v[0] != "layers"), ["layers", *left]]
            wider = openings(seen, node, land, at_pad, (refdes, at), layers, bore)
            if layers == frozenset():  # an opening of the mask or the stencil alone
                continue

            def placed(land: tuple[list[Point], float], shift: list[Any], spot: Point = spot, angle: float = angle) -> Shape:
                return Shape(tuple(transform((a + shift[0], b - shift[1]), at=spot, angle=angle) for a, b in land[0]), land[1], filled=not land[1])

            number = str(int(pad[1])) if isinstance(pad[1], float) else str(pad[1])
            pads.append(Pad(refdes, number, net_of(pad) or None, layers, placed((land, radius), shift), spot, bore, angle=angle, openings=wider))
            if layers is None:
                ringed += pad[2] == "np_thru_hole" and bool(lands_left_out(pad, copper))
                lands(pad, pads[-1], lambda own, shift, pad=pad, what=what, placed=placed: placed(
                    _land([*pad[:3], *_one(own, "shape"), *own[2:]], what, holed), shift))
        for item in _all(node, "fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve"):
            figure(item, place, refdes)
            drawing(item, place, (refdes, at))
        for item in _all(node, "zone"):
            zone(item, (refdes, at))
    for item in _all(tree, "gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly", "gr_curve"):
        figure(item, lambda p: p, "copper shape")
        drawing(item, lambda p: p, None)
    for item in _all(tree, "segment", "arc"):
        drawing(item, lambda p: p, None)
        if _one(item, "layer")[0] not in index:
            continue  # KiCad does not make this copper either
        for run in _bow(item) if item[0] == "arc" else ((_at(_one(item, "start")), _at(_one(item, "end")), 0.0),):
            segments += traced(net_of(item), index[_one(item, "layer")[0]], _one(item, "width")[0], run, len(segments))
    for item in _all(tree, "via"):
        at, size, bore = _at(_one(item, "at")), _one(item, "size")[0], _one(item, "drill")[0]
        ends = {index[n] for n in _one(item, "layers") if n in index}
        through = ends == {0, len(copper) - 1}
        pads.append(Pad("via", "", net_of(item) or None, None if through else frozenset(range(min(ends), max(ends) + 1)),
                        Shape((at,), size / 2), at, bore, via=True,
                        openings=(*(None if shut or not through and end not in ends else swell
                                    for shut, end in zip(_tented(item, covered), (0, len(copper) - 1))), None, None)))
        # one no larger than the hole goes with it
        lands(item, pads[-1], lambda own, _, at=at, bore=bore: Shape((at,), size / 2) if (size := _one(own, "size")[0]) > bore + 1e-4 else None)
        holes.append((at, bore, "via"))
    for item in _all(tree, "zone"):
        zone(item)
    if waiting:
        tree_of = shapely.STRtree(shapely.linestrings([(s.a, s.b) for s in segments]))
        widest = max((s.width for s in segments), default=0.0)
        drilled = [p for p in pads if p.hole]
        lands_of = shapely.STRtree([shapely.box(*p.shape.box) for p in drilled])

        def copper_of(pad: Pad) -> tuple[set[int], list[tuple[Shape, set[int]]]]:
            every = set(range(len(copper)) if pad.layers is None else pad.layers)
            return every, [(pad.shape, firm.get(id(pad), every)), (Shape((pad.at,), pad.hole / 2), every)]

        for pad, sides in waiting:
            near = (segments[i] for i in tree_of.query(shapely.Point(pad.at), "dwithin", (pad.hole + widest) / 2))
            used = {s.layer for s in near if s.net == (pad.net or "") and point_segment_distance(pad.at, s.a, s.b) <= (pad.hole + s.width) / 2}
            every, mine = copper_of(pad)
            for other in (drilled[i] for i in lands_of.query(shapely.box(*pad.shape.box))):
                # to KiCad two holes whose copper overlaps on one layer are joined on all they share; that it touches is not enough
                if other is not pad and (other.net or "") == (pad.net or ""):
                    shared, theirs = copper_of(other)
                    if any(every & shared & a & b and shapely.dwithin(one.bone, two.bone, max(one.radius + two.radius - 1e-6, 0.0))
                           for one, a in mine for two, b in theirs):
                        used |= every & shared
            pad.lands.update(dict.fromkeys(sides - used))

    pads = [settled(p, len(copper)) for p in pads]

    rings = sorted(_rings(edges), key=lambda r: abs(polygon_area(r)))
    outline = tuple(rings.pop()) if rings else ()
    return Board(path=path, source_sha256=hashlib.sha256(data).hexdigest(), outline=outline, layers=list(range(len(copper))),
                 layer_names=dict(enumerate(copper)), pads=pads, segments=segments, turns=[], pours=pours, texts=[], strokes=[],
                 holes=holes, ratlines=0, ratline_ends=[], clearances={}, silk_clearance=None, class_clearance=None,
                 stats={"source": "KiCad", "figures": figures, "footprint_copper": footprint_copper, "custom": custom,
                        "bare": bare, "fills": fills, "holed": holed, "cutouts": rings, "arcs": arcs, "painted": painted, "ringed": ringed,
                        "targets": len(list(_all(tree, "target"))),
                        # what a pad and a via have that say nothing of their openings
                        "openings": (swell, float((_one(setup, "pad_to_paste_clearance") or [0.0])[0]),
                                     *(None if shut else swell for shut in covered)),
                        "bottom_components": sum(under for _, under in footprints.values()),
                        "arc_segments_as_chords": sum(s.arc for s in segments), "outline_arcs_as_chords": 0,
                        "pad_shapes_as_rectangle": Counter()}, parts=parts, footprints=footprints,
                 keepouts=keepouts)
