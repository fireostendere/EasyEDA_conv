"""Convert a KiCad project (board and schematic; the schematic saved by KiCad 6 or newer) into one EasyEDA Pro project.

  python -m easyeda_conv.kicad_easyeda board.kicad_pcb --out project.epro2 --editor "C:\\...\\easyeda-pro.exe"
  python -m easyeda_conv.kicad_easyeda board.kicad_pcb --out project.eprj2 --editor "C:\\...\\easyeda-pro.exe"

EasyEDA's own KiCad importer does the drawing; it runs from the editor's files under Node.js. Taken as it is it joins
every net that has a PWR_FLAG, makes a schematic of its own of every sub-sheet and loses keep-outs inside footprints.
So it is given copies of the files without those traps: each sheet of the hierarchy as a flat page. Then every wire
gets the name KiCad gives its net, and the project is read back and compared with the board and with KiCad's own
netlist before it is kept. For an .eprj2 the editor also imports it in a hidden window, pours the copper, runs its DRC
and gives its own netlist. The KiCad files are never written.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import shapely

from . import easyeda_editor, easyeda_pro, figures, kicad_11, kicad_legacy, kicad_program, kicad_rules, odb, proof
from .connectivity import CONTACT, conductors, copper_of, land_of, open_nets, pieces
from .board_reader import Board, Pad, Pour, Segment, moved, rounded_rectangle
from .diptrace_easyeda import GRID, MIL, TOLERANCE, Unsupported, _json, _m, _objects, _off, _pins, _pins_off, _ring, _side, fit_rule
from .easyeda_pro import CLOSED, MULTI, OUTLINE
from .geom import Point, Shape, box_of, distance, point_segment_distance, polygon_area, segment_distance, transform
from .kicad_board import _all, _one, _points, _through, read_board, traced
from .sexpr import _children, parse, unquoted
from .schematic_reader import Pin
from .xml_load import parse_xml, read_bytes

REACH, STEP = 4.0, 0.025  # mm: how far a short track goes for a pad the pour leaves open, and the grid it is looked for on
CHECKS = {"min_copper_edge_clearance": {"copper_edge_clearance"}, "min_hole_clearance": {"hole_clearance"},
          "min_hole_to_hole": {"hole_to_hole", "hole_near_hole"}}  # a number of KiCad's board setup -> the check it is for
TOO_NEAR = {"clearance", "shorting_items", "tracks_crossing", "diff_pair_gap_out_of_range"}.union(*CHECKS.values())
WIDE = (0.25, 0.2, 0.15, 0.125, 0.1)  # mm: its width, the first that KiCad's copper has room for; less than the board's narrowest track only at need
NOTCH = 0.05  # mm: half the width of a gap in one net's copper that has no room for another's, such as beside a spoke at its pad
DUST = 0.005  # mm: the importer drops tracks shorter than about this; one that is all the copper of its place is made twice as long
NEAR = 0.01  # units of a sheet, 0.0025 mm: no two pins stand that near
ESCAPED = {"{slash}": "/", "{backslash}": "\\", "{colon}": ":", "{lt}": "<", "{gt}": ">", "{bar}": "|", "{space}": " "}
KICAD_7 = 20221018  # a board of KiCad 7 or newer says this version or a later one
KICAD_9 = 20241229
KEY = "easyconv-port-"  # what a port is called on its way through the importer
TWIN = "easyconv-twin-"  # and the second pin of one number
QUOTED = r'"((?:[^"\\]|\\.)*)"'
FIGURES = "figures on silkscreen, mask and stencil"


def plain(name: str) -> str:
    """A net's name as the netlist has it: files write some letters as words."""
    return re.sub(r"\{\w+\}", lambda m: ESCAPED.get(m[0], m[0]), name)


@dataclass
class Page:
    """One sheet of the hierarchy as it is used in one place."""
    file: Path
    path: str  # "/root uuid/sheet uuid/..."
    name: str  # "/", "/power/"
    number: int = 0


@dataclass
class Source:
    board: Path
    root: Path
    pages: list[Page]
    pins: dict[tuple[str, str], str | None]  # KiCad's netlist
    classes: dict[str, list[str]]  # net class -> nets
    settings: dict[str, Any]
    unfitted: set[str]  # parts KiCad keeps out of the BOM or marks DNP
    absent: set[str]  # parts of the sheets KiCad keeps off the board
    sent: Board  # the board under the names and nets it goes over with
    joined: list[tuple[int, tuple[Point, ...], list[str]]]  # copper of footprints on their pads: layer, outline, nets
    joiners: set[str]  # the parts it is drawn in
    net: Callable[[str], str | None]  # what a net of the board's file is called here
    twice: dict[tuple[str, str], set[str | None]]  # pins of a designator that stands for two parts on the sheets, and the nets of both
    lone: dict[tuple[str, str], str]  # pins of the board with a net on one of their pads and none on another
    dots: list[Segment]  # tracks that are too short for the importer, longer
    cut: bool  # wires that only touch are apart in the netlist: up to KiCad 10, from 11 on they are joined, as in EasyEDA
    changed: Counter[str] = field(default_factory=Counter)
    doubled: list[tuple[str, str, str]] = field(default_factory=list)  # designator, pin, net of parts the editor names anew: drawn twice, or as U?


def _pages(root: Path, settings: dict[str, Any]) -> list[Page]:
    """Every use of every sheet reachable from the root, in the order of their page numbers. A project of KiCad 10 may
    have several sheets on top."""
    found: list[Page] = []

    def visit(file: Path, path: str, name: str, number: int, above: tuple[Path, ...]) -> None:
        if file in above:
            raise Unsupported(f"sheet {file.name} holds itself")
        tree = parse(file.read_text(encoding="utf-8"))
        path = path or "/" + str((_one(tree, "uuid") or [""])[0])  # none in files from before KiCad 6
        found.append(Page(file, path, name, number))
        for sheet in _all(tree, "sheet"):
            texts = {str(p[1]): str(p[2]) for p in _all(sheet, "property")}
            child = file.parent / (texts.get("Sheetfile") or texts.get("Sheet file") or "")
            label = texts.get("Sheetname") or texts.get("Sheet name") or child.stem
            if not child.is_file():
                raise ValueError(f"the sheet {label!r} of {file.name} needs {child}, which is not there")
            here = next((p for project in _one_node(sheet, "instances")[1:] for p in _all(project, "path") if p[1] == path), [])
            page = str((_one(here, "page") or [""])[0])
            visit(child.resolve(), f"{path}/{_one(sheet, 'uuid')[0]}", f"{name}{label}/",
                  int(page) if page.isdecimal() else sys.maxsize, (*above, file))

    tops = (settings.get("schematic") or {}).get("top_level_sheets") or []
    for i, top in enumerate(tops if len(tops) > 1 else ()):
        visit((root.parent / top["filename"]).resolve(), f"/{top['uuid']}", f"/{top['name']}/", i, ())
    if not found:
        visit(root.resolve(), "", "/", 0, ())
    return found[:1] + sorted(found[1:], key=lambda p: p.number)


def pin_tips(tree: list[Any]) -> list[Point]:
    """Where the pins of a sheet's symbols end, in the sheet's millimetres."""
    found, library = [], {str(s[1]): s for s in _all(_one_node(tree, "lib_symbols"), "symbol")}
    for node in _all(tree, "symbol"):
        symbol = library.get(str((_one(node, "lib_name") or _one(node, "lib_id"))[0]))
        x, y, turn = (*_one(node, "at"), 0.0)[:3]
        flip, unit = _one(node, "mirror"), {0, int((_one(node, "unit") or [1])[0])}
        for part in _all(symbol or [], "symbol"):
            if int(str(part[1]).split("_")[-2]) in unit and int(str(part[1]).split("_")[-1]) in (0, 1):
                for pin in _all(part, "pin"):
                    px, py = transform(tuple(_one(pin, "at")[:2]), angle=math.radians(turn))
                    found.append((x + (-px if flip == ["y"] else px), y - (-py if flip == ["x"] else py)))
    return found


class Tips:
    """Pins by their place, to find the one a wire's end is meant to be on."""

    def __init__(self, tips: Iterable[Point], near: float) -> None:
        self.near = near
        self.at = {self.cell(x + dx, y + dy): (x, y) for x, y in tips for dx in (-near, near) for dy in (-near, near)}

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return math.floor(x / self.near / 10), math.floor(y / self.near / 10)

    def beside(self, end: Point) -> Point | None:
        """The pin this end is near to and not on."""
        tip = self.at.get(self.cell(*end))
        return tip if tip and 1e-6 < math.dist(end, tip) < self.near else None


def netlist(root: Path, kicad_cli: str) -> ET.Element:
    """KiCad's own netlist of a schematic."""
    kept = root.with_suffix(".kicad_prl")  # KiCad leaves the state of its windows beside the source
    there = kept.exists()
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "netlist.xml"
        show = easyeda_editor._windows if kicad_cli.lower().endswith(".exe") else str
        done = kicad_program.run(kicad_cli, "sch", "export", "netlist", "--format", "kicadxml", "-o", show(target), show(root))
        if not there:
            kept.unlink(missing_ok=True)
        if done.returncode or not target.is_file():
            raise ValueError("KiCad did not export the netlist: " + kicad_program.said(done))
        return parse_xml(re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", read_bytes(target)))  # KiCad writes them into fields as they are


def renewed(board: Path, kicad_cli: str, work: Path) -> Path:
    """The board, or a copy in the form KiCad 7 to 10 write: an older file is saved anew by KiCad."""
    if kicad_11.version(text := board.read_text(encoding="utf-8")) < KICAD_7:
        fresh = work / board.name
        shutil.copyfile(board, fresh)
        show = easyeda_editor._windows if kicad_cli.lower().endswith(".exe") else str
        done = kicad_program.run(kicad_cli, "pcb", "upgrade", show(fresh))
        if done.returncode:
            raise ValueError("KiCad did not renew the board: " + kicad_program.said(done))
        text = fresh.read_text(encoding="utf-8")
        board = fresh
    if (ten := kicad_11.as_ten(text)) == text:
        return board
    fresh = work / board.name
    fresh.write_text(ten, encoding="utf-8")
    return fresh


def touching(board: Board) -> tuple[list[tuple[int, tuple[Point, ...], list[str]]], set[str]]:
    """The copper drawn in footprints on their own pads, as areas with the nets of those pads. EasyEDA wants a
    clearance between a footprint's copper and its pads, so it goes over as copper of the board."""
    drawn: dict[str, list[tuple[int, Shape]]] = defaultdict(list)
    for owner, layer, shape in board.stats["footprint_copper"]:
        drawn[owner].append((layer, shape))
    areas: list[tuple[int, tuple[Point, ...], list[str]]] = []
    parts = set()
    for owner, shapes in drawn.items():
        pads = [p for p in board.pads if p.part and p.owner == owner and p.net]
        nets = [{p.net or "" for p in pads if (p.layers is None or layer in p.layers) and distance(p.shape, shape) < 1e-3}
                for layer, shape in shapes]
        if not any(nets):
            continue
        parts.add(owner)
        near = [[j for j, (other, shape) in enumerate(shapes) if j != i and other == layer and distance(shape, mine) < 1e-3]
                for i, (layer, mine) in enumerate(shapes)]
        # what touches it carries the net on. Where two nets meet one piece bridges them, and its neighbours keep one
        # net each: EasyEDA calls two touching pieces of bridging copper an error
        waiting = [i for i, mine in enumerate(nets) if not mine]
        while reached := [i for i in waiting if any(nets[j] for j in near[i])]:
            i = max(reached, key=lambda i: len({n for j in near[i] if len(nets[j]) == 1 for n in nets[j]}))
            nets[i] = {n for j in near[i] if len(nets[j]) == 1 for n in nets[j]} or {min(n for j in near[i] for n in nets[j])}
            waiting.remove(i)
        for i, mine in enumerate(nets):
            if len(mine) == 1:
                nets[i] = mine | {n for j in near[i] if len(nets[j]) == 1 for n in nets[j]}
        for (layer, shape), mine in zip(shapes, nets):
            areas += [(layer, tuple(shape.points), sorted(mine))] if shape.filled else []
            areas += [(layer, tuple(figures.swept(run, shape.radius)), sorted(mine)) for run in figures.along(
                shape.points, board.stats["arcs"], closed=False)] if shape.radius else []
    return areas, parts


def old_rules(board: Path) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """The net classes a board of KiCad 5 holds itself, as today's project file has them, and their nets."""
    kinds, nets = [], {}
    for row in _all(parse(board.read_text(encoding="utf-8")), "net_class"):
        kinds.append({"name": str(row[1])} | {new: _one(row, old)[0] for old, new in (
            ("clearance", "clearance"), ("trace_width", "track_width"), ("via_dia", "via_diameter"), ("via_drill", "via_drill"),
            ("diff_pair_width", "diff_pair_width"), ("diff_pair_gap", "diff_pair_gap")) if _one(row, old)})
        if row[1] != "Default":
            nets[str(row[1])] = [plain(str(n[1])) for n in _all(row, "add_net")]
    # KiCad 5 kept no distance from copper to the board's edge
    return {"net_settings": {"classes": kinds}, "board": {"design_settings": {"rules": {"min_copper_edge_clearance": 0.0}}}} \
        if kinds else {}, {k: v for k, v in nets.items() if v}


def as_on_sheets(pins: dict[tuple[str, str], str | None], board: Board) -> dict[str, str]:
    """Nets of the board under another name than the net of the sheets with the same pins, and that name: a board an older
    KiCad named, or one not updated since. A net of one pin the sheets leave open stands for None there."""
    there: dict[str, set[tuple[str, str]]] = defaultdict(set)
    here: dict[str, set[tuple[str, str]]] = defaultdict(set)
    every = Counter(net for *_, net in {(p.owner, p.number, p.net) for p in board.pads if p.part})
    for p in board.pads:
        if p.part and p.net and (p.owner, p.number) in pins:
            there[p.net].add((p.owner, p.number))
            if name := pins[p.owner, p.number]:
                here[name].add((p.owner, p.number))
    found = {}
    for old, mine in there.items():
        name, *more = {pins[pin] for pin in mine}
        if not more and name and name != old and name not in there and here[name] == mine:
            found[old] = name
        elif name is None and every[old] == 1:
            pins[next(iter(mine))] = old  # `unconnected` has passed it: it has copper of its own
    return found


def read_source(board: Path, kicad_cli: str, work: Path, joined_sheets: Path | None = None, alone: bool = False) -> Source:
    """What is converted. For a project of another tool, `joined_sheets` are its sheets with names that reach as far as
    there: the netlist is taken from these, and nets keep the names the tool gave them on the board. A board may stand
    `alone`, without sheets."""
    root, lost = board.with_suffix(".kicad_sch"), Counter[str]()
    if not root.is_file() and not alone:
        if not (old := root.with_suffix(".sch")).is_file():
            raise ValueError(f"no schematic beside the board: {root}")
        root = kicad_legacy.upgraded(old, kicad_cli, work, lost)
    tree = ET.Element("export") if alone else netlist(joined_sheets or root, kicad_cli)
    nets: dict[tuple[str, str], set[str | None]] = defaultdict(set)
    classes: dict[str, list[str]] = defaultdict(list)
    for net in tree.findall("nets/net"):
        name, nodes = net.get("name") or "", net.findall("node")
        on = sorted({(n.get("ref") or "", n.get("pin") or "") for n in nodes})
        idle = name.startswith("unconnected-(")  # so it calls a net marked as not connected, however many pins are on it
        open_pin = idle and len(on) == 1
        if idle and not open_pin:
            name = name.replace("unconnected-(", "Net-(", 1)
        elif not name and on:  # a power port without a name
            name = f"Net-({on[0][0]}-Pad{on[0][1]})"
        for pin in on:
            nets[pin].add(None if open_pin else name)
        kind = next((c for c in (net.get("class") or "").split(",") if c != "Default"), "")
        if kind and not open_pin:
            classes[kind].append(name)
    pins = {pin: name for pin, (name, *more) in nets.items() if not more}
    twice = {pin: names for pin, names in nets.items() if pin not in pins}
    if not pins and not alone and not joined_sheets:
        raise ValueError(f"KiCad finds no parts in {root.name}: open it with its board in KiCad and save it")
    project = board.with_suffix(".kicad_pro")
    settings = json.loads(project.read_text(encoding="utf-8")) if project.is_file() else {}
    if not settings:
        settings, classes = old_rules(board)
    fresh = renewed(board, kicad_cli, work)
    there = read_board(fresh)
    last = len(there.layers) - 1
    lands: list[Pad] = []
    both = 0
    for p in there.pads:
        if not p.part or p.hole or p.layers is not None and len(p.layers) < 2:
            lands.append(p)
            continue
        both += 1  # EasyEDA has such a pad on one side of the board alone
        for layer in there.layers if p.layers is None else sorted(p.layers):
            if (land := p.land_on(layer)) and layer in (0, last):
                lands.append(replace(p, layers=frozenset({layer}), shape=land, lands={}, openings=tuple(
                    o if (last if i % 2 else 0) == layer else None for i, o in enumerate(p.openings))))
            elif land:
                lands.append(drawn_copper(p.net, layer, land, f"inside {len(lands)}"))
    there.pads = lands
    uneven = 0
    for p in there.pads:
        if p.via and (own := {i for i, land in p.lands.items() if land or i in (0, last)}):
            uneven += 1
            p.lands = {i: land for i, land in p.lands.items() if i not in own}
    drawn = drawn_lands(there)
    known = {(p.owner, p.number): p.net for p in there.pads if p.part and p.number and p.net}
    lone = {pin: known[pin] for p in there.pads if p.part and not p.net and (pin := (p.owner, p.number)) in known}
    there.pads = [replace(p, net=lone[p.owner, p.number]) if p.part and not p.net and (p.owner, p.number) in lone else p for p in there.pads]
    idle = unconnected(there, pins)
    renamed = as_on_sheets(pins, replace(there, pads=[replace(p, net=None if not p.net or plain(p.net) in idle else plain(p.net))
                                                      for p in there.pads]))
    if joined_sheets:
        own = {new: old for old, new in renamed.items() if old not in pins.values()}
        pins = {pin: own.get(name or "", name) for pin, name in pins.items()}
        classes = defaultdict(list, {kind: [own.get(n, n) for n in nets] for kind, nets in classes.items()})
        twice = {pin: {own.get(name or "", name) for name in names} for pin, names in twice.items()}
        renamed = {old: new for old, new in renamed.items() if new not in own}
    net = lambda name: None if not name or plain(name) in idle else renamed.get(plain(name), plain(name))  # noqa: E731
    ends: dict[tuple[int, int, int], list[tuple[Point, float]]] = defaultdict(list)
    for s in there.segments:
        for p in (s.a, s.b) if s.length >= DUST else ():
            ends[s.layer, round(p[0] * 20), round(p[1] * 20)].append((p, s.width))
    dust = [s for s in there.segments if s.length < DUST]
    dots = [replace(s, a=(s.a[0] - DUST, s.a[1]), b=(s.a[0] + DUST, s.a[1]), arc=False, arc_length=None) for s in dust if not any(
        math.dist(s.a, p) < 2 * DUST and w > s.width - 1e-6 for i in (-1, 0, 1) for j in (-1, 0, 1)
        for p, w in ends[s.layer, round(s.a[0] * 20) + i, round(s.a[1] * 20) + j])]
    drilled, milled = [], []  # the importer makes a hole of a round cut-out
    for ring in there.stats["cutouts"]:
        x0, y0, x1, y1 = box_of(ring)
        at, r = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2
        round_one = len(ring) > 8 and all(abs(math.dist(at, p) - r) < 1e-3 for p in ring)
        (drilled if round_one else milled).append((at, 2 * r, "cut-out") if round_one else ring)
    classes = {kind: [renamed.get(n, n) for n in nets] for kind, nets in classes.items()}
    sent = replace(there, holes=there.holes + drilled, pads=[replace(p, net=net(p.net)) for p in there.pads],
                   segments=[replace(s, net=net(s.net) or "") for s in [*(s for s in there.segments if s.length >= DUST), *dots]],
                   pours=[replace(p, net=net(p.net)) for p in there.pours])
    joined, joiners = touching(sent)
    for i, (layer, ring, nets) in enumerate(joined):
        area = Shape(ring, filled=True)
        sent.pads.append(Pad("copper shape", f"joined {i}", nets[0] if len(nets) == 1 else None, frozenset({layer}), area,
                             area.centre(), copper=True))
    sent.diff_pairs = [(plus, minus, 0.0) for plus, minus in kicad_rules.pairs(
        {p.net for p in sent.pads if p.net} | {s.net for s in sent.segments if s.net})]
    sent.stats = {**there.stats, "cutouts": milled, "fills": [(net(name) or "", *rest) for name, *rest in there.stats["fills"]],
                  "footprint_copper": [c for c in there.stats["footprint_copper"] if c[0] not in joiners]}

    def marked(*marks: str) -> set[str]:
        return {comp.get("ref") or "" for comp in tree.findall("components/comp")
                if {p.get("name") for p in comp.findall("property")} & {*marks}}

    source = Source(fresh, root, [] if alone else _pages(root, settings), pins, dict(classes), settings, marked("dnp", "exclude_from_bom"),
                    marked("exclude_from_board"), sent, joined, joiners, net, twice, lone, sent.segments[len(sent.segments) - len(dots):], not alone and kicad_program.release(kicad_cli) < 11)
    if renamed:
        source.changed["nets of the board that join the same pins as a net of the sheets under another name: they have that name"] = \
            len(renamed)
    source.changed.update({f"{what}, left out": n for what, n in lost.items()})
    if lone:
        source.changed["pads without a net that have it now: another pad of their number is on it, and EasyEDA has one net for all of them"] = len(lone)
    if both:
        source.changed["pads on several layers without a hole: a pad on each side of the board, copper on the layers inside"] = both
    if ringed := there.stats["ringed"]:
        source.changed["holes without plating with a land on some layers alone: they keep it, KiCad leaves it out of its Gerber files"] = ringed
    if painted := there.stats["painted"]:
        source.changed["pads drawn on the silkscreen, too, left out there: a factory cuts the silkscreen off where the mask is open"] = painted
    if targets := there.stats["targets"]:
        source.changed["alignment targets, left out: EasyEDA has none"] = targets
    if drawn:
        source.changed["lands of pads that differ from layer to layer and that EasyEDA has no shape for, now copper on the board"] = drawn
    if uneven:
        source.changed["vias with a land of another size on some layer: that of the upper side on all, EasyEDA has one"] = uneven
    if drilled:
        source.changed["round cut-outs of the board, holes there"] = len(drilled)
    if len(dust) > len(dots):
        source.changed[f"tracks shorter than {DUST:g} mm under the end of another one, left out"] = len(dust) - len(dots)
    if dots:
        source.changed[f"tracks shorter than {DUST:g} mm, now {2 * DUST:g} mm long"] = len(dots)
    if joined:
        source.changed["areas of copper drawn in footprints on their pads, now on the board"] = len(joined)
    return source


# ---- the copies the importer is given

class Copies:
    """The flat pages and what each port name on them stands for."""

    def __init__(self, source: Source) -> None:
        self.source = source
        self.files: dict[str, str] = {}  # name in the archive -> text
        self.titles: dict[str, tuple[int, str, Page]] = {}  # stem -> order, title of the page
        self.ports: dict[tuple[str, str], str] = {}  # (path of the lower sheet, its label) -> key
        self.words: dict[str, str] = {}  # key -> label
        self.twins = 0  # pins of one symbol with one number
        self.refs: dict[str, str] = {}  # a designator on the copy of the board -> the one that is not alone there
        self.listed = {str(p[1]): p for p in _one(parse(source.root.read_text(encoding="utf-8")), "symbol_instances")} \
            if source.pages else {}  # of KiCad 6
        self.files[source.board.name] = self.board_text()
        for i, page in enumerate(source.pages):
            stem = source.board.stem if not i else f"easyconv page {i}"
            self.titles[stem] = i + 1, page.name.strip("/") or source.root.stem, page
            self.files[stem + ".kicad_sch"] = self.page_text(page)
        for name, text in self.files.items():  # EasyEDA takes a bare number for mil; the libraries that write it mean mm
            self.files[name], n = re.subn(r'(\(property "Height" "\d*\.?\d+)"', r'\1mm"', text)
            if n and name == source.board.name:
                source.changed["parts with a height: it is in mm, as EasyEDA would take a bare number for mil"] = n

    def port(self, path: str, label: str) -> str:
        key = self.ports.setdefault((path, label), f"{KEY}{len(self.ports)}")
        self.words[key] = plain(label)  # as it is read, without the quotes of the file
        return key

    def board_text(self) -> str:
        """Keep-outs of footprints stand on the board itself; a pad KiCad knows as unconnected has no net."""
        text = self.source.board.read_text(encoding="utf-8")
        edits: list[tuple[int, int, str]] = []
        moved: list[str] = []
        named: set[str] = set()
        kinds: dict[str, list[str]] = defaultdict(list)  # a footprint's name -> what footprints of that name hold
        layers = {str(row[1]): row[0] for row in _one(parse(next(text[a:b] for name, a, b in _children(text) if name == "layers").join("()")), "layers")}
        copper = {f'"{name}"' for name in layers if name.endswith(".Cu")} | {'"*.Cu"', '"F&B.Cu"'}
        for name, a, b in _children(text):
            if name == "version" and layers.get("B.Cu") == 2 and kicad_11.version(text) < KICAD_9:
                edits.append((a, b, f"(version {KICAD_9})"))  # test builds numbered the layers this way before; the importer goes by the version
            if (name in ("zone", "segment", "arc") or name.startswith("gr_")) and (on := re.search(r"\(layers?\s[^)]*\)", text[a:b])) and \
                    (on := {*re.findall(r'"[^"]*\.Cu"', on[0])}) and not on & copper:
                edits.append((a, b, ""))
                self.source.changed["tracks and areas on a copper layer the board does not have, left out"] += 1
                continue
            if name == "via" and text.startswith("(via buried", a):  # the importer knows blind ones only, and takes these for through ones
                edits.append((a, a + 11, "(via blind"))
            if name == "zone":
                edits.append((a, b, self.teardrop(self.keepout(text[a:b]))))
            if name != "footprint":
                continue
            inner = text[a:b]
            ref = re.search(rf'\((?:property "Reference"|fp_text reference) (?:{QUOTED}|([^\s()]+))', inner)
            joiner = ref is not None and (ref[1] or ref[2]) in self.source.joiners
            head = re.match(rf"\(footprint\s+{QUOTED}", inner)
            if head:  # the importer takes all footprints of one name for the first
                alike, held = kinds[head[1]], contents(parse(inner))
                if held not in alike:
                    alike.append(held)
                if alike.index(held):
                    edits.append((a + head.start(1), a + head.end(1), f"{head[1]}_{alike.index(held) + 1}"))
            if ref:  # and all parts of one designator, too, spaces around it left out
                mine = unquoted(ref[1] or ref[2] or "")
                if not mine or mine != mine.strip() or mine in named:
                    self.refs[alias := f"{KEY}{len(self.refs)}"] = mine
                    edits.append((a + ref.start(1), a + ref.end(1), alias) if ref[1] is not None else
                                 (a + ref.start(2), a + ref.end(2), alias))
                named.add(mine)
            for what, c, d in _children(inner):
                piece = inner[c:d]
                if what == "zone":
                    # the part itself stands in its own keep-out, which KiCad does not count
                    moved.append(re.sub(r"\((footprints|pads) not_allowed\)", r"(\1 allowed)", self.keepout(piece)))
                    edits.append((a + c, a + d, ""))
                elif what.startswith("fp_") and re.search(r"\(layer\s+\"?Edge\.Cuts\b", piece):
                    moved.append(self.on_board(piece, inner))  # the importer leaves a board's edge in the footprint
                    edits.append((a + c, a + d, ""))
                elif joiner and what.startswith("fp_") and re.search(r"\(layers?\s[^)]*\.Cu\b", piece):
                    edits.append((a + c, a + d, ""))
                elif what == "pad" and (new_pad := self.pad(piece, inner)) != piece:
                    edits.append((a + c, a + d, new_pad))
        if inside := sum("(keepout" in m for m in moved):
            self.source.changed["keep-outs inside footprints, now on the board: they stop tracks, vias and pours, not parts"] = inside
        end, cursor, kept = text.rstrip().rindex(")"), 0, []
        for a, b, piece in sorted(edits):
            kept += [text[cursor:a], piece]
            cursor = b
        text = "".join([*kept, text[cursor:end], *(f"\n{z}" for z in moved), "\n)\n"])
        new = self.source.net
        text = re.sub(rf"\((net|net_name) (\d+ )?{QUOTED}\)", lambda m: m[0] if not m[3] else "" if (name := new(unquoted(m[3]))) is None else
                      f"({m[1]} {m[2] or ''}{json.dumps(name, ensure_ascii=False)})", text)
        return re.sub(r"\{slash\}", "/", text)

    def pad(self, piece: str, footprint: str) -> str:
        """A pad as the importer reads it rightly."""
        kind, layers = re.match(r'\(pad\s+(?:"(?:[^"\\]|\\.)*"|\S+)\s+(\w+)', piece), re.search(r"\(layers\s[^)]*\)", piece)
        if kind is None or layers is None:
            return piece
        if "(arc" in piece:  # it drops one with an arc in its outline
            piece = re.sub(r"\(arc\s+\(start[^()]*\)\s*\(mid[^()]*\)\s*\(end[^()]*\)\s*\)", lambda m: " ".join(
                f"(xy {x:.6f} {-y:.6f})" for x, y in _points(["polygon", ["pts", parse(m[0])]])), piece)
        if shift := re.search(r"\(drill\s+\(offset (\S+) ([^\s)]+)\)\s*\)", piece):
            piece = self.without_hole(piece.replace(shift[0], ""), float(shift[1]), float(shift[2]), footprint)
        sides = set(re.findall(r'"([^"]+)\.Cu"', layers[0]))
        if kind[1] == "np_thru_hole" and not sides:
            return self.bare_hole(piece)
        if "(drill" in piece and len(sides) == 1 and sides < {"F", "B"}:
            return piece.replace(layers[0], '(layers "*.Cu" "*.Mask")')  # it lays any land on one side on the top: see `mend_pads`
        if kind[1] in ("smd", "connect") and (sides & {"*", "F&B"} or {"F", "B"} <= sides):
            names = [name.split(".", 1) for name in re.findall(r'"([^"]+)"', layers[0])]
            own = {side: " ".join(f'"{side}.{what}"' for on, what in names if on in ("*", "F&B", side)) for side in "FB"}
            return "\n".join(re.sub(r'\(uuid "[^"]*"\)', f'(uuid "{uuid.uuid4()}")', piece.replace(layers[0], f"(layers {own[side]})")) for side in "FB")
        return piece

    @staticmethod
    def bare_hole(pad: str) -> str:
        """A hole with an opening in the mask alone. Off the copper layers the importer drops it, on them its land must be
        no larger than the hole; the opening stays as the mask's margin."""
        node = parse(pad)
        bore = [v for v in _one(node, "drill") if isinstance(v, float)]
        size, margin = _one(node, "size"), float((_one(node, "solder_mask_margin") or [0.0])[0])
        pad = re.sub(r"\(solder_mask_margin [^)]*\)", "", pad.replace("(layers ", '(layers "*.Cu" ', 1))
        return re.sub(r"\(size [^)]*\)", f"(size {bore[0]:g} {bore[-1]:g}) (solder_mask_margin {margin + (size[0] - bore[0]) / 2:g})", pad, count=1)

    @staticmethod
    def without_hole(pad: str, dx: float, dy: float, footprint: str) -> str:
        """A pad whose land lies off its place, without a hole: the land's place is the pad's. The importer drops it."""
        angle = lambda text: float((re.search(r"\(at \S+ [^\s)]+(?: ([^\s)]+))?\)", text) or [0, 0])[1] or 0)  # noqa: E731
        turn = math.radians(angle(pad) - angle(footprint))
        return re.sub(r"\(at (\S+) ([^\s)]+)", lambda m: f"(at {float(m[1]) + dx * math.cos(turn) + dy * math.sin(turn):.6f} "
                      f"{float(m[2]) - dx * math.sin(turn) + dy * math.cos(turn):.6f}", pad, count=1)

    @staticmethod
    def on_board(figure: str, footprint: str) -> str:
        """A figure of a footprint as one of the board, where the footprint has it."""
        x, y, *turned = _one(parse(re.search(r"\(at [^)]*\)", footprint)[0].join(("(f ", ")"))), "at")  # type: ignore[index]
        turn = math.radians(turned[0] if turned else 0.0)

        def place(m: re.Match[str]) -> str:
            a, b = float(m[2]), float(m[3])
            return f"({m[1]} {x + a * math.cos(turn) + b * math.sin(turn):.6f} {y - a * math.sin(turn) + b * math.cos(turn):.6f})"

        return re.sub(r"\((start|mid|end|center|xy) (\S+) ([^\s)]+)\)", place, figure.replace("(fp_", "(gr_", 1))

    @staticmethod
    def teardrop(zone: str) -> str:
        """A teardrop as KiCad poured it: the importer makes copper of its outline, which may come too near to others."""
        parts = {name: zone[a:b] for name, a, b in _children(zone)}
        if zone.count("(filled_polygon") != 1 or "(teardrop" not in parts.get("attr", ""):
            return zone
        points = re.search(r"\(pts\b.*\)(?=\s*\)$)", parts["filled_polygon"], re.S)
        return zone.replace(parts["polygon"], f"(polygon {points[0]})") if points else zone

    @staticmethod
    def keepout(zone: str) -> str:
        """A keep-out on its copper layers alone: the importer lays it on the top copper once more for every other one."""
        return re.sub(r"\(layers\s([^)]*)\)", lambda m: "(layers " + " ".join(f'"{n}"' for n in re.findall(r'[^\s"]+\.Cu\b', m[1])) + ")", zone, count=1) \
            if "(keepout" in zone and re.search(r"\(layers\s[^)]*\.Cu\b", zone) else zone

    def page_text(self, page: Page) -> str:
        text = page.file.read_text(encoding="utf-8")
        space, below = uuid.uuid5(uuid.NAMESPACE_OID, page.path), page.path.count("/") > 1
        renew = (lambda old: str(uuid.uuid5(space, old))) if below else (lambda old: old)
        if not _one(tree := parse(text), "uuid"):
            text = re.sub(r"\(paper\b", f'(uuid "{space}") (paper', text, count=1)
        own = renew(str((_one(tree, "uuid") or [space])[0]))
        if self.source.cut:
            text = self.apart(text, tree, page)
        out, cursor, marks = [], 0, set()

        def put(a: int, b: int, piece: str) -> None:
            nonlocal cursor
            out.extend((text[cursor:a], piece))
            cursor = b

        for name, a, b in _children(text):
            piece = text[a:b]
            if name == "lib_symbols":
                piece = self.pins_apart(piece)
                # a power symbol without a power input is an ERC mark: it names no net
                for s in _all(parse(piece), "symbol"):
                    kinds = {p[1] for unit in _all(s, "symbol") for p in _all(unit, "pin")}
                    supply = bool(list(_all(s, "power")))
                    hidden = any(p[1] == "Reference" and str(p[2]).startswith("#") for p in _all(s, "property"))
                    if supply and "power_in" not in kinds or hidden and kinds == {"power_out"}:
                        marks.add(str(s[1]))
                    # an old one is a power symbol by its designator alone; a logo without pins is no part to the editor as one
                    elif hidden and not supply and (not kinds or "power_in" in kinds):
                        old = f'(symbol "{s[1]}"'
                        piece = piece.replace(old, old + " (power)", 1)
                put(a, b, piece)
            elif name == "symbol":
                node = parse(piece)
                if str((_one(node, "lib_name") or _one(node, "lib_id"))[0]) in marks:
                    put(a, b, "")
                    self.source.changed["ERC marks (PWR_FLAG) left out: EasyEDA takes them for one net"] += 1
                    continue
                put(a, b, self.symbol(piece, node, page, own))
            elif name in ("hierarchical_label", "sheet"):
                put(a, b, self.label(piece, page.path) if name == "hierarchical_label" else self.box(piece, page))
            elif name in ("sheet_instances", "symbol_instances"):
                put(a, b, "")
        out.append(text[cursor:])
        return re.sub(r'(\(uuid )"?([0-9a-fA-F-]{36})"?', lambda m: f'{m[1]}"{renew(m[2])}"', "".join(out)) \
            if below else "".join(out)

    def pins_apart(self, library: str) -> str:
        """Pins of one number get numbers of their own for the importer, which would count on; unused pins KiCad lets
        stand on one another are moved apart, since EasyEDA joins pins that touch."""
        out, cursor = [], 0
        for name, a, b in _children(library):
            if name != "symbol":
                continue
            for unit, c, d in _children(library[a:b]):
                if unit != "symbol":
                    continue
                inner, numbers, tips = library[a + c:a + d], set(), Counter()
                for what, e, f in _children(inner):
                    if what != "pin":
                        continue
                    pin, start = inner[e:f], a + c + e
                    node = parse(pin)
                    number, (x, y, turn), length = str(_one(node, "number")[0]), _one(node, "at"), (_one(node, "length") or [0.0])[0]
                    new = pin
                    if number in numbers:
                        self.twins += 1
                        new = re.sub(rf'\(number {QUOTED}', lambda m: f'(number "{m[1]}{TWIN}{self.twins}"', new, count=1)
                    numbers.add(number)
                    if node[1] == "no_connect":
                        if n := tips[x, y]:
                            step = n * (length / 16 if length else 0.254)
                            new = re.sub(r"\(at [^)]*\)", f"(at {x + step * math.cos(math.radians(turn)):.4f} "
                                         f"{y + step * math.sin(math.radians(turn)):.4f} {turn:g})", new, count=1)
                            new = re.sub(r"\(length [^)]*\)", f"(length {max(length - step, 0):.4f})", new, count=1)
                            self.source.changed["unused pins drawn on one another in a symbol, moved apart"] += 1
                        tips[x, y] += 1
                    if new != pin:
                        out += [library[cursor:start], new]
                        cursor = start + len(pin)
        return "".join(out) + library[cursor:]

    def apart(self, text: str, tree: list[Any], page: Page) -> str:
        """A wire that KiCad takes past the end of another one or of a pin, without a junction, touches it to EasyEDA: it
        is cut there, and both sides get one name."""
        spot = lambda p: (round(p[0], 3), round(p[1], 3))  # noqa: E731
        wires = [(a, b, *(spot(p[1:]) for p in _one(parse(text[a:b]), "pts"))) for name, a, b in _children(text) if name == "wire"]
        joints = {spot(_one(j, "at")) for j in _all(tree, "junction")}
        ends = {p for _, _, *points in wires for p in points} | {*map(spot, pin_tips(tree))}
        edits = []
        for a, b, p, q in wires:
            on = sorted((e for e in ends - joints - {p, q} if point_segment_distance(e, p, q) < 1e-3), key=lambda e: math.dist(p, e))
            if not on:
                continue
            stops, pieces = [p, *on, q], []
            for i, (u, v) in enumerate(pairwise(stops)):
                gap = min(0.635, math.dist(u, v) / 4)
                along = ((v[0] - u[0]) / math.dist(u, v) * gap, (v[1] - u[1]) / math.dist(u, v) * gap)
                pieces.append((u if not i else (u[0] + along[0], u[1] + along[1]),
                               v if i == len(on) else (v[0] - along[0], v[1] - along[1])))
            wire, key = text[a:b], self.port(page.path, f"cut wire {len(self.ports)}")
            made = [re.sub(r"\(pts\b.*?\)\s*\)", f"(pts (xy {u[0]:.4f} {u[1]:.4f}) (xy {v[0]:.4f} {v[1]:.4f}))", re.sub(
                r"[0-9a-fA-F-]{36}", str(uuid.uuid4()), wire), count=1, flags=re.S) for u, v in pieces]
            made += [f'(label "{key}" (at {(u[0] + v[0]) / 2:.4f} {(u[1] + v[1]) / 2:.4f} 0) (effects (font (size 1.27 1.27)) '
                     f'(justify left bottom)) (uuid "{uuid.uuid4()}"))' for u, v in pieces]
            edits.append((a, b, "\n".join(made)))
            self.source.changed["wires that pass the end of another one without a junction, cut there: EasyEDA would join them"] += 1
        for a, b, piece in sorted(edits, reverse=True):
            text = text[:a] + piece + text[b:]
        return text

    def symbol(self, piece: str, node: list[Any], page: Page, own: str) -> str:
        """The symbol with the one designator and unit it has on this page."""
        here = next((p for project in _one_node(node, "instances")[1:] for p in _all(project, "path") if p[1] == page.path), None) \
            or self.listed.get(f"/{page.path.partition('/')[2].partition('/')[2]}/{_one(node, 'uuid')[0]}".replace("//", "/"))
        if here is None:  # KiCad falls back on what the symbol itself shows
            here = [["reference", *(p[2] for p in _all(node, "property") if p[1] == "Reference")], ["unit", *_one(node, "unit")]]
        ref, unit = str(_one(here, "reference")[0]), int((_one(here, "unit") or [1])[0])
        said = json.dumps(ref, ensure_ascii=False)
        a, b = next(((a, b) for what, a, b in _children(piece) if what == "instances"), (len(piece) - 1, len(piece) - 1))
        piece = f'{piece[:a]}(instances (project "easyconv" (path "/{own}" (reference {said}) (unit {unit})))){piece[b:]}'
        piece = re.sub(rf'(\(property "Reference" ){QUOTED}', lambda m: m[1] + said, piece, count=1)
        return re.sub(r"\(unit \d+\)", f"(unit {unit})", piece, count=1)

    def label(self, piece: str, path: str) -> str:
        """A sheet's port as a global label under a name of its own; a bus's as plain text."""
        name = re.match(rf"\(hierarchical_label\s+{QUOTED}", piece)
        if name is None:
            raise Unsupported("a hierarchical label without a name")
        if re.search(r"\[\d+\.\.\d+\]|\{.*\}", re.sub(r"~\{([^}]*)\}", r"\1", plain(name[1]))):  # ~{X} is X with a bar
            return re.sub(r"\(shape \w+\)", "", piece.replace("hierarchical_label", "text", 1))
        return f'(global_label "{self.port(path, unquoted(name[1]))}"' + piece[name.end():]

    def box(self, piece: str, page: Page) -> str:
        """A sheet symbol as a drawn box with its name; its pins as labels, one with the ports of the page below."""
        node = parse(piece)
        (x, y), (w, h) = _one(node, "at")[:2], _one(node, "size")
        texts = {str(p[1]): str(p[2]) for p in _all(node, "property")}
        ident = str(_one(node, "uuid")[0])
        new = lambda what: uuid.uuid5(uuid.UUID(ident), what)  # noqa: E731
        name = json.dumps(texts.get("Sheetname") or texts.get("Sheet name") or "", ensure_ascii=False)
        font = "(effects (font (size 1.27 1.27)) (justify left bottom))"
        made = [f'(rectangle (start {x:g} {y:g}) (end {x + w:g} {y + h:g}) (stroke (width 0) (type solid)) (fill (type none)) '
                f'(uuid "{new("box")}"))', f'(text {name} (at {x:g} {y - .8:g} 0) {font} (uuid "{new("name")}"))']
        for what, a, b in _children(piece):
            if what == "pin":
                pin = piece[a:b]
                head = re.match(rf"\(pin\s+{QUOTED}\s+(\w+)", pin)
                if head is None:
                    raise Unsupported(f"a pin of the sheet {name} without a name")
                # the name of a sheet's pin reads into the sheet, a label's away from its place: half a turn apart
                turned = re.sub(r"\(at (\S+) (\S+) (\d+)\)", lambda m: f"(at {m[1]} {m[2]} {(int(m[3]) + 180) % 360})",
                                pin[head.end():], count=1)
                made.append(self.label(f'(hierarchical_label "{head[1]}" (shape {head[2]})' + turned, f"{page.path}/{ident}"))
        return "\n".join(made)


def contents(footprint: list[Any]) -> str:
    """What a footprint holds, seen from the top and unturned, without the nets and texts of the part it is of."""
    under, turn = _one(footprint, "layer") == ["B.Cu"], (_one(footprint, "at") + [0.0, 0.0, 0.0])[2]

    def seen(node: Any) -> Any:
        if isinstance(node, str) and under and node[:2] in ("F.", "B."):
            return "FB"[node[0] == "F"] + node[1:]
        if not isinstance(node, list) or not node:
            return round(node, 3) + 0.0 if isinstance(node, float) else node
        if node[0] in ("start", "mid", "end", "center", "xy", "offset") and under:
            return [node[0], round(node[1], 3) + 0.0, round(-node[2], 3) + 0.0]
        if node[0] == "at" and len(node) > 2:
            own = ((node[3] if len(node) > 3 and isinstance(node[3], float) else 0.0) - turn) * (-1 if under else 1)
            return ["at", round(node[1], 3) + 0.0, round(-node[2] if under else node[2], 3) + 0.0, round(own % 360, 2) % 360]
        return [seen(n) for n in node if not (isinstance(n, list) and n and n[0] in (
            "net", "uuid", "tstamp", "pinfunction", "pintype", "effects", "locked"))]

    return repr([seen(c) for c in _all(footprint, "pad", "fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve", "fp_text", "solder_mask_margin",
                                       "solder_paste_margin", "solder_paste_margin_ratio", "solder_paste_ratio")
                 if c[1] not in ("reference", "value")])


def _one_node(node: list[Any], name: str) -> list[Any]:
    return next(_all(node, name), [name])


def unconnected(board: Board, pins: dict[tuple[str, str], str | None]) -> set[str]:
    """Nets KiCad made up for unconnected pads, where no other copper is on them. KiCad 5 called them like others."""
    copper = {s.net for s in board.segments} | {p.net for p in board.pads if not p.part} | {p.net for p in board.pours}
    pads: dict[str, list[Pad]] = defaultdict(list)
    for p in board.pads:
        if p.part and p.net and p.net not in copper:
            pads[p.net].append(p)
    return {plain(net) for net, on in pads.items() if len({(p.owner, p.number) for p in on}) == 1 and (
            net.startswith("unconnected-(") or net.startswith("Net-(") and pins.get((on[0].owner, on[0].number), "") is None)}


# ---- the importer and what it made

def _importer(editor: str) -> Path:
    found = sorted(Path(editor).parent.glob("resources/app/assets/chameleon/*/js/convert-node-server.js"))
    if not found:
        raise ValueError(f"no KiCad importer beside {editor}: EasyEDA Pro 4 keeps it in resources/app/assets/chameleon")
    return found[-1]


def run_importer(editor: str, copies: Copies, work: Path) -> str:
    """The importer's stream of records for the copies."""
    node = easyeda_editor.node()
    archive = work / "copy.zip"
    files = dict(copies.files)
    project = copies.source.root.with_suffix(".kicad_pro")
    if project.is_file():
        files[project.name] = project.read_text(encoding="utf-8")
    with zipfile.ZipFile(archive, "w") as z:
        for name, text in files.items():
            # the importer misreads a file so small that Node.js keeps it in a buffer shared with others: 64 KB of blanks
            z.writestr(name, text + " " * 65536)
    params = work / "params.json"
    params.write_text(json.dumps({
        "decodingOptions": {"decodingType": "kicad", "decodingFilePath": str(archive), "decoderOptions": {}},
        "encodingOptions": {"encodingType": "easyeda-pro-2", "savingDirPath": str(work), "savingFileName": "made.epro2",
                            "encoderOptions": {"useDefaultStyle": True, "viaSolderExpansion": "cover", "associate3D": True}}}),
        encoding="utf-8")
    done = kicad_program.start(node, "--max-old-space-size=6144", str(_importer(editor)), "--cmd", "conversion", "--params-path", str(params),
                               cwd=work, timeout=600)
    made = work / "made.epro2"
    if not made.is_file():
        raise ValueError("EasyEDA's importer made no project: " + (done.stderr + done.stdout).decode(errors="replace")[-600:])
    with zipfile.ZipFile(made) as z:
        return z.read(next(n for n in z.namelist() if n.endswith(".epru"))).decode("utf-8")


Record = list[Any]  # [head, fields]


def _records(stream: str) -> list[Record]:
    found = []
    for line in stream.split("\n"):
        if line.startswith("{"):
            head, end = json.JSONDecoder().raw_decode(line)
            found.append([head, json.loads(line[end + 2:].rstrip("\r").rstrip("|") or "null")])
    return found


def _text(records: list[Record]) -> str:
    return "\n".join(f"{_json(head)}||{_json(fields)}|" for head, fields in records) + "\n"


def channel(page: int, nth: int) -> str:
    """The Channel ID of a part whose section 1 is the nth component of a page: on loading, the editor numbers the
    components of each page anew. A board part with another one is a netlist error in its DRC."""
    return f"${page}ie{nth}"


def _net_mark(wire: str, name: str, at: Point, order: int, shown: bool) -> Record:
    return [{"type": "ATTR", "ticket": 1, "id": f"easyconv{order}n"}, {
        "partId": "", "groupId": "", "locked": False, "zIndex": order, "parentId": wire, "key": "NET", "value": name,
        "keyVisible": False, "valueVisible": shown, "x": at[0], "y": at[1], "rotation": 0, "color": None, "fillColor": None,
        "fontFamily": None, "fontSize": 5, "strikeout": False, "underline": False, "italic": False, "fontWeight": False,
        "align": "LEFT_BOTTOM"}]


def told_apart(nets: list[tuple[set[Any], str, str, bool]], used: set[str]) -> list[str | None]:
    """Names for drawn nets of which no pin says one, given as the labels each hangs together with others by, what its first label
    says, the path of its page, and whether it has pins: as the label says, with the path before it where another net is called
    that. What has no pins on it joins nothing, and keeps its labels."""
    whole: dict[Any, Any] = {}

    def first(key: Any) -> Any:
        while (above := whole.setdefault(key, key)) != key:
            key = above
        return key

    for keys, *_ in nets:
        for key in keys:
            whole[first(key)] = first(min(keys, key=str))
    joining, found = {first(key) for keys, *_, pinned in nets if pinned for key in keys}, {}
    for keys, word, path, _ in nets:
        if (net := first(min(keys, key=str))) in joining and net not in found:
            name = word if word not in used else path + word
            while name in used:
                name += "'"
            found[net] = name
            used = used | {name}
    return [found.get(first(min(keys, key=str))) for keys, *_ in nets]


class Mended:
    """The importer's records with one schematic, KiCad's net names and the board's rules."""

    def __init__(self, stream: str, copies: Copies, title: str, work: Path) -> None:
        self.copies, self.source, self.title, self.work = copies, copies.source, title, work
        self.docs: list[tuple[str, str, list[Record]]] = []  # type, id, records
        self.drawn = 0
        for record in _records(stream):
            if record[0]["type"] == "DOCHEAD":
                self.docs.append((record[1]["docType"], record[1]["uuid"], []))
            self.docs[-1][2].append(record)
        for _, _, records in self.docs:
            for head, fields in records:
                if head["type"] == "ATTR":
                    fields.setdefault("value", "")
                    if fields["key"] == "Pin Number":
                        fields["value"] = str(fields["value"]).partition(TWIN)[0]
        escaped = {said: name for name in {p.net for p in self.source.sent.pads if p.net} | {s.net for s in self.source.sent.segments}
                   if (said := json.dumps(name, ensure_ascii=False)[1:-1]) != name}  # the importer keeps a file's backslashes
        for _, records in self.of("PCB") if escaped else ():
            for head, fields in records:
                if head["type"] == "NET":
                    head["id"] = _json(["NET", escaped.get(json.loads(head["id"])[1], json.loads(head["id"])[1])])
                for key in ("netName", "padNet"):
                    if fields.get(key) in escaped:
                        fields[key] = escaped[fields[key]]
        self.one_schematic()
        self.name_nets()
        self.hide()
        self.one_symbol()
        self.link_parts()
        for _, records in self.of("PCB"):
            for head, fields in records:
                if head["type"] == "ATTR" and fields["key"] == "Designator":
                    fields["value"] = copies.refs.get(fields["value"], fields["value"])
        self.lay_joined()
        self.mend_board()
        self.rules()

    def of(self, kind: str) -> list[tuple[str, list[Record]]]:
        return [(ident, records) for k, ident, records in self.docs if k == kind]

    @staticmethod
    def meta(records: list[Record]) -> dict[str, Any]:
        return next(f for h, f in records if h["type"] == "META")

    @staticmethod
    def attrs(records: list[Record]) -> dict[str, dict[str, dict[str, Any]]]:
        """Component or wire id -> key -> the fields of that attribute."""
        found: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        for head, fields in records:
            if head["type"] == "ATTR":
                found[fields["parentId"]][fields["key"]] = fields
        return found

    def one_schematic(self) -> None:
        if len(self.of("PCB")) != 1:
            raise ValueError(f"EasyEDA's importer made {len(self.of('PCB'))} boards")
        pcb = self.meta(self.of("PCB")[0][1])
        if not self.copies.titles:  # a board alone
            pcb["title"] = self.title
            return
        home = next((i for i, r in self.of("SCH") if self.meta(r)["board"] == pcb["board"]), None)
        pages = {self.meta(r)["title"]: r for _, r in self.of("SCH_PAGE")}
        if home is None or pages.keys() != self.copies.titles.keys():
            raise ValueError(f"EasyEDA's importer made the pages {sorted(pages)} of {sorted(self.copies.titles)}")
        for stem, records in pages.items():
            order, name, page = self.copies.titles[stem]
            self.meta(records).update(schematic=home, zIndex=order, title=name)
            for head, fields in records:  # the title block names the copy
                if head["type"] == "ATTR" and fields["key"] in ("File", "Sheet"):
                    fields["value"] = page.file.name if fields["key"] == "File" else page.name
        pcb["title"] = self.title
        self.docs = [d for d in self.docs if not (d[0] == "INSTANCE" or d[0] == "SCH" and d[1] != home
                                                  or d[0] == "BOARD" and d[1] != pcb["board"])]
        for kind in ("BOARD", "SCH"):
            self.meta(self.of(kind)[0][1])["title"] = self.title if kind == "BOARD" else "Schematic"

    def name_nets(self) -> None:
        """What is drawn as one net gets the name KiCad gives it, on its wires, flags and ports."""
        if not self.copies.titles:
            return
        kinds = {i: self.meta(r).get("docType") for i, r in self.of("SYMBOL")}
        pages = {self.meta(r)["zIndex"]: (r, self.attrs(r)) for _, r in self.of("SCH_PAGE")}
        flags = {(z, h["id"]) for z, (records, attrs) in pages.items() for h, _ in records
                 if h["type"] == "COMPONENT" and kinds.get(attrs[h["id"]].get("Symbol", {}).get("value")) in (18, 19)}
        # read once without any name: what is one net then is so by its drawing alone
        bare = [(k, i, [[h, dict(f, title=str(f["zIndex"])) if k == "SCH_PAGE" and h["type"] == "META" else f] for h, f in records
                        if not (k == "SCH_PAGE" and h["type"] == "ATTR" and (
                            f["key"] == "NET" or (self.meta(records)["zIndex"], f["parentId"]) in flags
                            and f["key"] in ("Name", "Global Net Name", "Designator")))]) for k, i, records in self.docs]
        probe = self.work / "probe.epro2"
        easyeda_pro.pack(probe, "probe", _text([r for _, _, records in bare for r in records]))
        drawn = easyeda_pro.read_schematic(probe)
        page_of = {sheet: int(s.name) for sheet, s in drawn.sheets.items()}
        moved = 0
        for z, (records, _) in pages.items():  # what does not meet is not joined, and rounding parts ends of wires from their pins
            tips = Tips([(round(q.tip[0] / GRID, 6), round(-q.tip[1] / GRID, 6)) for p in drawn.parts.values() if page_of[p.sheet] == z for q in p.pins], NEAR)
            for head, line in records:
                for end in ("start", "end") if head["type"] == "LINE" and line.get("lineGroup") else ():
                    if tip := tips.beside((line[end + "X"], line[end + "Y"])):
                        line[end + "X"], line[end + "Y"] = tip
                        moved += 1
        if moved:
            easyeda_pro.pack(probe, "probe", _text([r for _, _, records in bare for r in records]))
            drawn = easyeda_pro.read_schematic(probe)

        groups: list[tuple[set[str], set[Any], list[dict[str, Any]], tuple[int, str] | None, list[Pin]]] = []
        for net in drawn.nets:
            names, keys, marks = set(), set(), []
            wires = [(page_of[sheet], ident) for sheet, ident in drawn.stats["wire_records"][net.name]]
            for z, ident in wires:
                if mark := pages[z][1][ident].get("NET"):
                    keys.add((z, mark["value"]))
                    marks.append(mark)
            for part, index in net.pins:
                p = drawn.parts[part]
                if p.port:
                    mine = pages[page_of[p.sheet]][1][p.refdes]
                    marks += [mine[k] for k in ("Name", "Global Net Name") if k in mine]
                    keys.add(mine["Name"]["value"])
                elif name := self.source.pins.get((p.refdes, p.pins[index].number)):
                    names.add(name)
            groups.append((names, keys, marks, min(wires, default=None), [drawn.parts[p].pins[i] for p, i in net.pins]))
        known: dict[Any, str] = {}
        for _ in groups:  # a drawn net without pins is named by what it is joined to by name, page after page
            before = len(known)
            for names, keys, *_ in groups:
                names |= {known[k] for k in keys if k in known}
                if len(names) > 1:
                    raise ValueError(f"EasyEDA's importer drew these nets as one: {', '.join(sorted(names))}")
                known.update(dict.fromkeys(keys, *names) if names else {})
            if len(known) == before:
                break
        # what joins only parts whose designators others have too is not known by its pins
        loose = [g for g in groups if not g[0] and g[2]]
        said = lambda mark: self.copies.words.get(mark["value"], plain(str(mark["value"])))  # noqa: E731
        paths = {order: page.name for order, _, page in self.copies.titles.values()}
        for (names, *_), name in zip(loose, told_apart(
                [(keys, said(marks[0]), paths[wire[0] if wire else page_of[tips[0].part.sheet]], any(not p.part.port for p in tips))
                 for _, keys, marks, wire, tips in loose], {name for names, *_ in groups for name in names})):
            names |= {name} - {None}
        alone = Counter(name for name in self.source.pins.values() if name)
        for pad in [p for p in self.source.sent.pads if p.part and not p.net]:
            if (name := self.source.pins.get((pad.owner, pad.number))) and alone[name] == 1:
                self.give(pad.owner, pad.number, name)  # a pin alone on its net, which the board leaves without
        bare_pins: list[tuple[str, Pin]] = []
        for names, _, marks, wire, tips in groups:
            name = next(iter(names), None)
            if not name and not marks and wire and len(tips) == 1:
                name = self.name_alone(tips[0])
            for mark in marks:
                mark["value"] = name or said(mark)
            if name and not marks and wire:
                records, _ = pages[wire[0]]
                at = next(f for h, f in records if h["type"] == "LINE" and f["lineGroup"] == wire[1])
                records.append(_net_mark(wire[1], name, (at["startX"], at["startY"]), len(records), False))
            elif name and not marks:
                bare_pins.append((name, tips[0]))
        for part in drawn.parts.values():
            for pin in part.pins if not part.port else ():
                name = self.source.pins.get((part.refdes, pin.number))
                if name and pin.net is None:  # KiCad joins a hidden supply pin by its name alone
                    bare_pins.append((name, pin))
        for name, pin in bare_pins:
            self.stub(pages[page_of[pin.part.sheet]][0], [q for p in drawn.parts.values() if p.sheet == pin.part.sheet
                                                          for q in p.pins], pin, name)
        if bare_pins:
            self.source.changed["pins KiCad joins by name without a wire: each has a short wire with that name"] = len(bare_pins)

    def name_alone(self, pin: Pin) -> str:
        """A pin with a wire to nowhere has a net to EasyEDA, which must be the pad's too: named after the pin."""
        name = f"{pin.part.refdes}_{pin.number}"
        self.source.pins[pin.part.refdes, pin.number] = name
        self.give(pin.part.refdes, pin.number, name)
        key = "wires that lead nowhere: the net is named after its pin"
        self.source.changed[key] = self.source.changed.get(key, 0) + 1
        return name

    def give(self, ref: str, number: str, name: str) -> None:
        """The pad gets a net."""
        self.source.sent.pads[:] = [replace(p, net=name) if p.part and (p.owner, p.number) == (ref, number) else p
                                    for p in self.source.sent.pads]
        (_, board), = self.of("PCB")
        places = {i for i, a in self.attrs(board).items() if a.get("Designator", {}).get("value") == ref}
        for head, fields in board:
            if head["type"] == "PAD_NET" and json.loads(head["id"])[1] in places and json.loads(head["id"])[2] == number:
                fields["padNet"] = name

    def stub(self, records: list[Record], pins: list[Pin], pin: Pin, name: str) -> None:
        """A short named wire at the pin, where it touches nothing else."""
        runs = [((f["startX"], f["startY"]), (f["endX"], f["endY"])) for h, f in records if h["type"] == "LINE"]
        spot = lambda q: (round(q.tip[0] / GRID, 3), round(-q.tip[1] / GRID, 3))  # noqa: E731
        (x, y), (bx, by) = spot(pin), (pin.base[0] / GRID, -pin.base[1] / GRID)
        away = math.atan2(y - by, x - bx) if math.dist((x, y), (bx, by)) > 1e-6 else 0.0
        for length, turn in ((n, t) for n in (10, 5, 3) for t in (0, 90, -90, 180)):
            end = (round(x + length * math.cos(away + math.radians(turn)), 3), round(y + length * math.sin(away + math.radians(turn)), 3))
            if all(segment_distance((x, y), end, *run) > 0.5 for run in runs) and \
                    all(point_segment_distance(spot(q), (x, y), end) > 0.5 for q in pins if spot(q) != (x, y)):
                break
        else:
            raise Unsupported(f"no room beside {pin.part.refdes}.{pin.number} for a wire that names its net {name}")
        ident = f"easyconv{len(records)}"
        base = {"partId": "", "groupId": "", "locked": False, "zIndex": len(records)}
        records.append([{"type": "WIRE", "ticket": 1, "id": ident}, base])
        records.append([{"type": "LINE", "ticket": 1, "id": ident + "l"}, {
            "lineGroup": ident, "startX": x, "startY": y, "endX": end[0], "endY": end[1], "strokeColor": None, "strokeWidth": 1,
            "strokeStyle": "SOLID", "fillColor": None, "fillStyle": "NONE"}])
        records.append(_net_mark(ident, name, (x, y), len(records), True))

    def one_symbol(self) -> None:
        """The sections of a part are drawn from one symbol and belong to one device: where each sheet keeps its own, one is
        made of theirs. The editor takes the sections of another symbol or device for another part, and a section in which
        nothing is drawn for a second copy of the first: that gets a dot."""
        for _, records in self.of("SYMBOL"):
            sections = [head["id"] for head, _ in records if head["type"] == "PART"]
            drawn_in = {fields.get("partId") for head, fields in records if head["type"] != "ATTR" and fields}
            records += [[{"type": "POLY", "ticket": 1, "id": f"easyconvdot{section}"}, {
                "partId": section, "groupId": "", "locked": False, "zIndex": 0, "points": [{"x": 0, "y": 0}, {"x": 0, "y": 0}],
                "closed": False, "strokeColor": None, "strokeWidth": 0.1, "strokeStyle": "SOLID", "fillColor": None, "fillStyle": "NONE"}]
                for section in sections if len(sections) > 1 and section not in drawn_in]
        parts: dict[str, list[tuple[str, dict[str, Any], dict[str, Any]]]] = defaultdict(list)  # designator -> its sections, the attributes naming both
        for _, records in self.of("SCH_PAGE"):
            attrs = self.attrs(records)
            for head, fields in records:
                mine = attrs.get(head["id"], {}) if head["type"] == "COMPONENT" else {}
                if "Symbol" in mine and mine.get("Designator", {}).get("value"):
                    parts[mine["Designator"]["value"]].append((str(fields["partId"]), mine["Symbol"], mine.get("Device", {})))
        for sections in parts.values():
            sections.sort(key=lambda s: s[0])
            drawn = {section: symbol["value"] for section, symbol, _ in sections}
            if len(drawn) < len(sections):  # a section that is there twice is an error of the sheets
                continue
            for *_, device in sections:
                device["value"] = sections[0][2].get("value")
            if len({*drawn.values()}) < 2:
                continue
            name = uuid.uuid5(uuid.NAMESPACE_OID, _json(drawn)).hex[:16]
            if name not in (library := dict(self.of("SYMBOL"))):
                first = next(iter(drawn.values()))
                made = copy.deepcopy([r for r in library[first] if (r[1] or {}).get("partId") not in drawn])
                made[0][1]["uuid"] = name
                for section, symbol in drawn.items():
                    for head, fields in copy.deepcopy([r for r in library[symbol] if (r[1] or {}).get("partId") == section]):
                        if head["type"] == "ATTR" and fields["parentId"] not in ("", section):  # those of the section itself keep it
                            fields["parentId"] += f"of{section}"
                        made.append([{**head, "id": f"{head['id']}of{section}"}, fields])
                self.docs.insert(next(i for i, d in enumerate(self.docs) if d[1] == first), ("SYMBOL", name, made))
            for _, symbol, _ in sections:
                symbol["value"] = name

    def link_parts(self) -> None:
        """A part's sections on the sheets carry the Unique ID, device, footprint and name of the part on the board, as
        after EasyEDA's own update; the importer leaves the footprints of many out, and puts every part into the BOM.
        Whatever attribute one side has and the other lacks is a netlist error to the editor's DRC."""
        (_, board), = self.of("PCB")
        places = {h["id"]: f for h, f in board if h["type"] == "COMPONENT"}
        there = {a["Designator"]["value"]: (places[i]["attrs"].get("Unique ID"), a) for i, a in self.attrs(board).items()
                 if i in places and "Designator" in a}
        pages = sorted((records for _, records in self.of("SCH_PAGE")), key=lambda r: self.meta(r)["zIndex"])
        sides: dict[str, list[tuple[list[Record], str, dict[str, dict[str, Any]]]]] = defaultdict(list)  # its records
        channels: dict[str, tuple[str, str]] = {}  # the least section and its place
        for records in [*pages, board]:
            attrs, nth = self.attrs(records), 0
            for head, fields in records:
                if head["type"] != "COMPONENT":
                    continue
                nth += 1
                mine = attrs.get(head["id"], {})
                ref = mine["Designator"]["value"] if "Designator" in mine else ""
                if not ref or ref.startswith("#"):
                    continue
                sides[ref].append((records, head["id"], mine))
                if records is board:
                    continue
                section = (str(fields.get("partId") or "").zfill(4), channel(self.meta(records)["zIndex"], nth))
                channels[ref] = min(channels.get(ref, section), section)
                if ref in there and there[ref][0]:
                    fields["attrs"]["Unique ID"] = there[ref][0]
        pinned = {ref for ref, _ in self.source.pins}
        lacked: dict[str, set[str]] = defaultdict(set)  # symbol -> what some part of it has not, and would get from it
        library = {ident: {f["key"] for h, f in records if h["type"] == "ATTR"} for ident, records in self.of("SYMBOL")}
        for ref, mine in sides.items():
            known, facts = there.get(ref, (None, {}))
            both = {key: f["value"] for _, _, attrs in reversed(mine) for key, f in attrs.items()}
            fixed = {key: facts[key]["value"] for key in ("Device", "Footprint", "Name") if key in facts}
            if known:
                fixed["Unique ID"] = known
            if ref in self.source.unfitted:
                fixed["Add into BOM"] = "no"
            # on one side alone, and KiCad wants it so; a symbol without pins, such as a logo, is no part to the editor
            if ref not in channels or ref in self.source.absent or ref not in pinned:
                fixed["Convert to PCB"] = "no"
            for records, ident, attrs in mine:
                wanted = {**{key: v for key, v in both.items() if key not in attrs and key not in ("Symbol", "Channel ID")}, **fixed}
                if records is board and ref in channels:
                    # a field that says something else on the board is one the board has not been updated with
                    wanted.update({key: v for key, v in both.items() if key in attrs and key not in (
                        *fixed, "Symbol", "Designator", "Channel ID", "Unique ID", "Device", "Footprint", "Name")})
                    wanted["Channel ID"] = channels[ref][1]
                    if len(mine) > 2:
                        wanted.setdefault("Multi-Part Group", "")
                if records is not board and "Symbol" in attrs:
                    symbol = attrs["Symbol"]["value"]
                    lacked[symbol] |= {key for key in library.get(symbol, ()) if not key.startswith("Pin ")} - attrs.keys() - wanted.keys()
                for key, value in wanted.items():
                    if key in attrs:
                        attrs[key]["value"] = value
                    else:
                        self.drawn += 1
                        records.append([{"type": "ATTR", "ticket": 1, "id": f"easyconvattr{self.drawn}"}, {
                            **attrs["Designator"], "key": key, "value": value, "keyVisible": False, "valueVisible": False}])
        for ident, records in self.of("SYMBOL"):
            records[:] = [r for r in records if not (r[0]["type"] == "ATTR" and r[1]["key"] in lacked[ident])]

    def hide(self) -> None:
        """The numbers of power symbols, which KiCad does not show and the importer does. The library's search words go:
        the board has none, and the editor's DRC compares them."""
        for _, _, records in self.docs:
            records[:] = [r for r in records if not (r[0]["type"] == "ATTR" and str(r[1]["key"]).startswith("ki_"))]
        for _, records in [*self.of("SYMBOL"), *self.of("SCH_PAGE")]:
            for head, fields in records:
                if head["type"] == "ATTR" and fields["key"] == "Designator" and str(fields["value"]).startswith("#"):
                    fields["valueVisible"] = False

    def lay_joined(self) -> None:
        """The copper that joins pads of one part. EasyEDA's name for copper of several nets is bridging copper."""
        for layer, ring, nets in self.source.joined:
            self.fill(self.ids[layer], _ring(ring), nets=nets, mark="easyconvjoin")

    @property
    def ids(self) -> dict[int, int]:
        """EasyEDA's numbers of the copper layers."""
        layers = self.source.sent.layers
        return {layer: 2 if layer == layers[-1] else 14 + layer if layer else 1 for layer in layers}

    def lay(self, kind: str, mark: str = "easyconvown", **fields: Any) -> None:
        (_, records), = self.of("PCB")
        self.drawn += 1  # not the count of records, which falls when some are dropped: of two with one id the editor keeps one
        records.append([{"type": kind, "ticket": 1, "id": f"{mark}{self.drawn}"}, {
            "partitionId": None, "groupId": "", "locked": False, "zIndex": len(records), "specialColor": None, **fields}])

    def track(self, s: Segment, turn: float = 0.0) -> None:
        self.lay("ARC" if turn else "LINE", netName=s.net, layerId=self.ids[s.layer], startX=_m(s.a[0]), startY=_m(s.a[1]), endX=_m(s.b[0]),
                 endY=_m(s.b[1]), width=_m(s.width), **({"angle": math.degrees(turn), "arcType": "DOT"} if turn else {}))

    def allow(self, width: float) -> None:
        """A track so narrow passes the board's rules."""
        (_, records), = self.of("PCB")
        for head, fields in records:
            if head["type"] == "RULE" and json.loads(head["id"])[1] == "TRACK":
                row = fields["ruleContext"]["track"]["content"][0]
                row["stroMin"] = min(row["stroMin"], _m(width))

    def fill(self, layer: int, *paths: list[Any], nets: Sequence[str] = (), mark: str = "easyconvown") -> None:
        """An area: its outline and the holes in it."""
        self.lay("FILL", mark, netName=nets[0] if len(nets) == 1 else "", layerId=layer, width=0.2, fillStyle="SOLID", path=[*paths],
                 isBridgingCopper=len(nets) > 1, networkList=[*nets] if len(nets) > 1 else [], refs=None)

    def read(self) -> Board:
        probe = self.work / "probe.epro2"
        easyeda_pro.pack(probe, "probe", self.stream())
        return easyeda_pro.read_board(probe)

    def mend_board(self) -> None:
        """What the importer drew otherwise than KiCad has it is drawn anew: each kind of object that differs whole."""
        for (ref, number), name in self.source.lone.items():
            self.give(ref, number, self.source.net(name) or "")
        self.open_mask()
        for s in self.source.dots:
            self.track(s)
        there, holed = self.read(), self.source.sent.stats["holed"]  # EasyEDA misreads areas with holes as the importer writes them
        kinds = {"copper shapes", "copper in footprints", "keep-outs", "pours"}
        if (board_off(self.source.sent, there).keys() & {"pads", "holes", "areas of pads", "lands of pads", "openings of pads", "openings of holes"} or holed - kinds) and self.mend_pads(there):
            there = self.read()
        off = {**dict.fromkeys(sorted(holed & kinds), []), **board_off(self.source.sent, there)}
        b, ids, (_, records) = self.source.sent, self.ids, *self.of("PCB")
        copper = {*ids.values()}

        def drop(*kinds: str, on: set[int] | None = None) -> None:
            records[:] = [r for r in records if not (r[0]["type"] in kinds and (on is None or r[1].get("layerId") in on)
                                                     and not str(r[0]["id"]).startswith("easyconvjoin"))]

        if "copper in footprints" in off:  # stands on the board from now on
            for _, footprint in self.of("FOOTPRINT"):
                footprint[:] = [r for r in footprint if not (r[0]["type"] in ("FILL", "POLY", "LINE", "ARC") and r[1]["layerId"] in copper)]
            for owner, layer, shape in b.stats["footprint_copper"]:
                if shape.filled:
                    b.pads.append(drawn_copper(None, layer, shape, f"of {owner}"))
                for run in figures.along(shape.points, b.stats["arcs"], closed=False) if shape.radius else ():
                    b.segments += traced("", layer, 2 * shape.radius, run, len(b.segments))
            self.source.changed["figures of copper in footprints, now on the board"] = len(b.stats["footprint_copper"])
            b.stats["footprint_copper"] = []
        if off.keys() & {"tracks", "arcs", "copper shapes", "copper in footprints"}:
            drop("LINE", "ARC", "FILL", "POLY", on=copper)
            runs: dict[int, list[Segment]] = defaultdict(list)
            for i, s in enumerate(b.segments):
                runs[s.trace if s.arc else -1 - i].append(s)
            for run in runs.values():
                whole = replace(run[0], b=run[-1].b)
                self.track(whole, _through(whole.a, run[len(run) // 2].a, whole.b) if whole.arc else 0.0)
            for p in b.pads:
                for layer in (b.layers if p.layers is None else sorted(p.layers)) if p.copper and not p.number.startswith("joined") else ():
                    self.fill(ids[layer], *_paths(p.shape), nets=[p.net] if p.net else [])
        if "keep-outs" in off:
            records[:] = [r for r in records if not (r[0]["type"] == "REGION" and "TRACK" in r[1]["prohibitType"])]
            for layers, area in b.keepouts:
                for layer in b.layers if layers is None else sorted(layers):
                    self.lay("REGION", layerId=ids[layer], width=0.2, prohibitType=["TRACK", "COPPER"], path=[_ring(area.points)],
                             name="", regionType="PROHIBIT")
        if "pours" in off:
            drop("POUR")
            for i, pour in enumerate(b.pours):
                self.lay("POUR", netName=pour.net or "", layerId=ids[pour.layer], width=0.2, name=f"POUR{i + 1}", order=i + 1,
                         path=[_ring(pour.outline)], pourType={"pourType": "SOLID", "fineness": 0}, keepIsland=False)
        if off.keys() & {"outline", "cut-outs", "holes"}:
            drop("POLY", "LINE", "ARC", "FILL", on={OUTLINE, MULTI})
            if b.outline:
                self.lay("POLY", polyType="NORMAL", netName="", layerId=OUTLINE, width=5, path=figures.path_of(figures.along(b.outline, b.stats["arcs"])))
            for ring in b.stats["cutouts"]:
                self.fill(MULTI, figures.path_of(figures.along(ring, b.stats["arcs"])))
            for (x, y), size, owner in b.holes:
                if owner == "cut-out":
                    self.fill(MULTI, ["CIRCLE", _m(x), _m(y), _m(size / 2)])
        if FIGURES in off:
            self.mend_figures()
        for what in off.keys() - {"differential pairs"}:
            self.source.changed[f"{what}: drawn anew from KiCad's file, the importer has them otherwise"] = 1

    def open_mask(self) -> None:
        """The mask over vias and what pads leave open by rule, as KiCad has them: the importer covers every via, and takes
        the mask's margin for the stencil's, too."""
        b, (_, records) = self.source.sent, *self.of("PCB")
        mask, paste, *vias = b.stats["openings"]
        for head, fields in records:
            if head["type"] == "RULE" and (rule := json.loads(head["id"])[1]) in ("SOLDER", "PASTE"):
                fields["ruleContext"].update(dict.fromkeys(("padTopExpan", "padBotExpan"), _m(mask if rule == "SOLDER" else paste)))
                if rule == "SOLDER":
                    fields["ruleContext"].update(viaTopExpan=_wider(vias[0]), viaBotExpan=_wider(vias[1]))
        ours: dict[tuple[int, int], list[Pad]] = defaultdict(list)
        for p in b.pads:
            if p.via:
                ours[round(p.at[0] * 10), round(p.at[1] * 10)].append(p)
        found = [p for p in self.read().pads if p.via]  # in the order of the records
        for via, fields in zip(found, [f for h, f in records if h["type"] == "VIA"], strict=True):
            near = [p for i in (-1, 0, 1) for j in (-1, 0, 1) for p in ours.get((round(via.at[0] * 10) + i, round(via.at[1] * 10) + j), ())
                    if p.layers == via.layers]
            mine = min(near, key=lambda p: math.dist(p.at, via.at), default=None)
            fields["unusedInnerLayers"] = sorted(self.ids[i] for i in mine.lands) if mine else []
            reached = [via.layers is None or b.layers[side] in via.layers for side in (0, -1)]
            wanted = mine.openings if mine else vias
            own = any(there and margin != usual for there, margin, usual in zip(reached, wanted, vias))
            for there, name, margin in zip(reached, ("topSolderExpansion", "bottomSolderExpansion"), wanted):
                fields[name] = _wider(margin if there else None) if own else None  # with one side given the editor takes neither

    def mend_figures(self) -> None:
        """What is drawn on the silkscreen, in the mask and in the stencil, in each footprint and on the board."""
        (_, board), = self.of("PCB")
        attrs, docs = self.attrs(board), dict(self.of("FOOTPRINT"))
        drawn: dict[tuple[str, Point] | None, list[figures.Figure]] = defaultdict(list)
        for f in self.source.sent.stats["figures"]:
            drawn[f.of].append(f)
        numbers = {name: layer for layer, name in figures.LAYERS.items()}

        def draw(records: list[Record], wanted: Iterable[figures.Figure], place: Callable[[Point], Point], under: bool) -> None:
            records[:] = [r for r in records if not (r[0]["type"] in ("LINE", "ARC", "POLY", "FILL") and r[1].get("layerId") in figures.LAYERS)]
            for f in wanted:
                layer = numbers[f.layer]
                for kind, fields in replace(f, runs=f.placed(place, under)).records(easyeda_pro.FLIP.get(layer, layer) if under else layer):
                    self.drawn += 1
                    records.append([{"type": kind, "ticket": 1, "id": f"easyconvown{self.drawn}"}, {
                        "partitionId": None, "groupId": "", "locked": False, "zIndex": len(records), "specialColor": None, **fields}])

        parts: dict[str, list[tuple[str, Point]]] = defaultdict(list)
        for of in drawn:
            if of:
                parts[of[0]].append(of)
        seen: set[str] = set()
        for head, part in list(board):
            mine = attrs.get(head["id"], {}) if head["type"] == "COMPONENT" else {}
            footprint = (mine.get("Footprint") or {}).get("value")
            if footprint not in docs or footprint in seen:
                continue
            seen.add(footprint)
            at, under, turn = (part["x"] * MIL, part["y"] * MIL), part["layerId"] == 2, math.radians(part["angle"] or 0.0)

            def inside(p: Point, at: Point = at, turn: float = turn, under: bool = under) -> Point:
                x, y = transform((p[0] - at[0], p[1] - at[1]), angle=-turn)
                return x, -y if under else y

            near = min(parts.get(mine["Designator"]["value"], ()), key=lambda of: math.dist(of[1], at), default=None)
            # of parts with one designator in one place the first has the figures of all
            draw(docs[footprint], drawn.pop(near, ()) if near and math.dist(near[1], at) < 0.01 else (), inside, under)
        draw(board, drawn[None], lambda p: p, False)

    def layered(self, pad: dict[str, Any], ours: Pad, inside: Callable[[Point], Point], under: bool) -> None:
        """A pad with lands that differ from layer to layer, or none on some."""
        ids = {layer: easyeda_pro.FLIP.get(i, i) if under else i for layer, i in self.ids.items()}
        (x0, y0), (x1, y1) = inside((0.0, 0.0)), inside((math.cos(ours.angle), math.sin(ours.angle)))
        own = math.atan2(y1 - y0, x1 - x0)
        lands, middle = _plain_lands(ours, ids, lambda p: transform(inside(p), angle=-own))
        usual = next(iter(lands.values()))
        bore, at = transform(inside(ours.at), angle=-own), transform(middle, angle=own)
        gone = round(max(ours.hole / MIL - 2 * math.dist(bore, middle), 0.1), 5)  # goes with the hole, also where that is off the middle
        lands |= {layer: {"width": gone, "height": gone, "padType": "ELLIPSE"} for layer in {min(ids), max(ids)} - lands.keys()}
        turned = (pad["relativeAngle"] or 0) + (pad["padAngle"] or 0) - math.degrees(own)
        pad.update(centerX=round(at[0], 5), centerY=round(at[1], 5), padAngle=round(math.degrees(own) % 360, 5), relativeAngle=round(turned % 360, 5),
                   padOffsetX=round(bore[0] - middle[0], 5), padOffsetY=round(bore[1] - middle[1], 5), defaultPad=usual,
                   specialPad=[{"startLayer": i, "endLayer": i, "pad": lands[layer]} for i, layer in sorted(zip(ids.values(), ids))
                               if lands.get(layer, usual) != usual],
                   unusedInnerLayers=sorted(ids[layer] for layer in ids.keys() - lands.keys()))

    def mend_pads(self, there: Board) -> bool:
        """The pads the importer has otherwise than KiCad, in the footprint of the first part that shows it."""
        (_, board), = self.of("PCB")
        attrs, docs, seen, mended, opened = self.attrs(board), dict(self.of("FOOTPRINT")), set(), 0, 0
        called = [f for h, f in board if h["type"] == "ATTR" and f["key"] == "Designator"]
        names = {f["parentId"]: f["value"] for f in called}
        for f in called:  # read once more without designators, each part goes by its id: two parts may have one or none
            f["value"] = ""
        there = self.read()
        for f in called:
            f["value"] = names[f["parentId"]]
        sides = []
        for b in (self.source.sent, there):
            pads: dict[tuple[str, str], list[Pad]] = defaultdict(list)
            for p in b.pads:
                if p.part:
                    pads[p.owner, p.number].append(p)
            sides.append(pads)
        facts = lambda p: (*(p.at if p.hole else p.shape.centre()), *p.shape.box, p.hole, area(p),  # noqa: E731
                           0 if p.hole or p.layers is None else 1 + min(p.layers, default=0))  # one land above the other: which is on which side
        pairs: dict[tuple[str, str], dict[int, tuple[float, Pad]]] = {}  # for each pad here, in the order of the records: KiCad's
        taken: dict[tuple[str, str], set[int]] = defaultdict(set)
        for key, theirs in sides[1].items():
            mine = names.get(key[0], ""), key[1]
            pairs[key], used = {}, taken[mine]
            for off, i, j in sorted((max(abs(a - b) for a, b in zip(facts(p), facts(q))), i, j)
                                    for i, p in enumerate(theirs) for j, q in enumerate(sides[0].get(mine, [])) if j not in used):
                if i not in pairs[key] and j not in used:
                    pairs[key][i] = off, sides[0][mine][j]
                    used.add(j)
        for head, part in board:
            mine = attrs.get(head["id"], {}) if head["type"] == "COMPONENT" else {}
            footprint = (mine.get("Footprint") or {}).get("value")
            if footprint not in docs or footprint in seen:
                continue
            seen.add(footprint)
            ref, under, turn = mine["Designator"]["value"], part["layerId"] == 2, math.radians(part["angle"] or 0.0)
            at = (part["x"] * MIL, part["y"] * MIL)

            def inside(p: Point) -> Point:  # a place of the board in the footprint, mil
                x, y = transform((p[0] - at[0], p[1] - at[1]), angle=-turn)
                return x / MIL, (-y if under else y) / MIL

            nth: Counter[str] = Counter()
            mask, paste = self.source.sent.stats["openings"][:2]
            holes = [(inside(spot), sides[::-1] if under else sides) for owner, spot, *sides in self.source.sent.stats["bare"] if owner == names.get(head["id"], "")]
            for kind, pad in docs[footprint]:
                if kind["type"] != "PAD":
                    continue
                if not pad["plated"] and max(pad["defaultPad"].get(k) or math.inf for k in ("width", "height")) <= max(
                        pad["hole"]["width"], pad["hole"]["height"]) + 0.04:  # a hole without copper
                    here = pad["centerX"], pad["centerY"]
                    spot, sides = min(holes, key=lambda h: math.dist(h[0], here), default=(None, None))
                    less = (min(pad["defaultPad"]["width"], pad["defaultPad"]["height"]) - min(pad["hole"]["width"], pad["hole"]["height"])) / 2 * MIL
                    if spot and math.dist(spot, here) < 1 and (sides != [mask, mask] or abs(less) > 1e-3):  # the mask opens about the land
                        above, below = (_wider(None if side is None else side - less) for side in sides)
                        pad.update(topSolderExpansion=above, bottomSolderExpansion=below, topPasteExpansion=CLOSED, bottomPasteExpansion=CLOSED)
                        opened += 1
                    continue
                number = str(pad["num"])
                off, ours = pairs.get((head["id"], number), {}).get(nth[number], (0.0, None))
                nth[number] += 1
                if ours is None:
                    continue
                mine = [ours.openings[i ^ under] for i in range(4)]
                sides = {1: (0, 2), 2: (1, 3)}.get(pad["layerId"], range(4))  # the ones it has a land on
                by_rule = all(mine[i] == (mask if i < 2 else None if ours.hole else paste) for i in sides)
                x0, y0, x1, y1 = ours.shape.box
                for i, name in enumerate(("topSolder", "bottomSolder", "topPaste", "bottomPaste")):  # next to one of its own no rule holds for the others
                    pad[name + "Expansion"] = None if by_rule else _wider(mine[i if i in sides else i ^ 1], min(x1 - x0, y1 - y0))
                opened += not by_rule
                if ours.hole and (ours.lands or ours.layers is not None):
                    self.layered(pad, ours, inside, under)
                    mended += 1
                    continue
                if off < 2e-3 and f"{ref}.{number}" not in self.source.sent.stats["holed"]:
                    continue
                points, r = [inside(p) for p in ours.shape.points], ours.shape.radius / MIL
                x, y = middle = inside(ours.shape.centre())
                own = 0.0
                if not r:
                    pad["defaultPad"] = {"padType": "POLYGON", "path": _ring([(a * MIL, b * MIL) for a, b in points])}
                elif len(points) == 1:
                    pad["defaultPad"] = {"padType": "ELLIPSE", "width": round(2 * r, 5), "height": round(2 * r, 5)}
                else:
                    own = math.atan2(points[1][1] - points[0][1], points[1][0] - points[0][0])
                    pad["defaultPad"] = {"padType": "OVAL", "width": round(math.dist(*points) + 2 * r, 5), "height": round(2 * r, 5)}
                if ours.hole:
                    bore = inside(ours.at)
                    off = transform((bore[0] - x, bore[1] - y), angle=-own)
                    pad.update(padOffsetX=round(off[0], 5), padOffsetY=round(off[1], 5))
                    pad["relativeAngle"] = ((pad["relativeAngle"] or 0) + (pad["padAngle"] or 0) - math.degrees(own)) % 360
                pad.update(centerX=round(middle[0], 5), centerY=round(middle[1], 5), padAngle=round(math.degrees(own), 5))
                mended += 1
        if mended:
            self.source.changed["pads drawn anew from KiCad's file, the importer has them otherwise"] = mended
        return bool(mended or opened)

    def rules(self) -> None:
        """KiCad's clearances, widths, vias, net classes, pairs and custom rules: the importer leaves EasyEDA's defaults."""
        b, design = self.source.sent, (self.source.settings.get("board") or {}).get("design_settings") or {}
        kinds = {c["name"]: c for c in (self.source.settings.get("net_settings") or {}).get("classes") or []}
        usual = kinds.get("Default") or {}
        limits = design.get("rules") or {}
        unsaid = {key for key, gap in {**limits, "clearance": usual.get("clearance", 0.2)}.items() if gap is None}  # see `foreign.ruled`
        off = {check for check, how in (design.get("rule_severities") or {}).items() if how == "ignore"}
        checked = lambda key: 0.0 if off & CHECKS[key] else limits.get(key)  # noqa: E731
        (_, records), = self.of("PCB")
        base = {json.loads(head["id"])[1]: fields for head, fields in records if head["type"] == "RULE"}
        standard = copy.deepcopy(base["SAFE"]["ruleContext"]["safeSpacing"][0]["content"])  # EasyEDA's own
        floor = float(limits.get("min_clearance") or 0.0)
        safe = max(float(usual.get("clearance") or 0.2) if "clearance" not in unsaid else min(map(min, standard[:7])) * MIL, floor)
        around: Counter[float] = Counter()  # EasyEDA has one gap for all pours: the largest planes set it
        for p in b.pours:
            around[max(p.clearance or 0.0, safe)] += polygon_area(p.outline)
        pour = around.most_common(1)[0][0] if around else safe
        if len(around) > 1:
            self.source.changed[f"pours keep {', '.join(f'{v:g}' for v in sorted(around))} mm: all pour by {pour:g} mm"] += 1
        edge, hole = "min_copper_edge_clearance", "min_hole_clearance"

        def spacing(context: dict[str, Any], gap: float) -> None:
            fit_rule("SAFE", context, b, gap, max(pour, gap), float(limits.get(edge) or max(pour, gap)))  # a pour keeps it, checked or not
            rows = context["safeSpacing"][0]["content"]
            rows[kicad_rules.HOLE][7] = max(rows[kicad_rules.HOLE][7], _m(float(limits.get(hole) or 0.0)))
            for i, key in (*((i, "clearance") for i in range(7)), *((i, edge) for i in kicad_rules.EDGES), (kicad_rules.HOLE, hole)):
                if key in unsaid and (i > 6 or gap == safe):
                    rows[i] = standard[i][:]
                elif i > 6 and (own := checked(key)) is not None:  # one for all copper, may be 0
                    rows[i][:7] = [_m(float(own))] * 7

        for rule, fields in base.items():
            context = fields["ruleContext"]
            if rule == "SAFE":
                spacing(context, safe)
                continue
            fit_rule(rule, context, b, safe, pour, 0.0)
            if rule == "TRACK":
                context["track"]["content"][0]["stroDef"] = _m(float(usual.get("track_width") or 0.25))
            elif rule == "OTHER":  # KiCad has no rule of its own from a hole's pad to an SMD pad
                context["thru2SmdClearance"] = 0
                if "min_hole_to_hole" not in unsaid:
                    own = checked("min_hole_to_hole")
                    context["holeClearance"] = _m(0.25 if own is None else float(own))
                if n := _stacked(b):
                    self.source.changed["vias that stand on another via: EasyEDA calls each a hole too near, so its check of hole to hole is off"] = n
                    context["holeClearance"] = 0
        tables = kicad_rules.Tables(base, safe, spacing)
        for name in self.source.classes:
            tables.net_class(name, {**usual, **{k: v for k, v in (kinds.get(name) or {}).items() if v is not None}}, floor)
        named = kicad_rules.titles([(plus, minus) for plus, minus, _ in b.diff_pairs])
        kind = {net: ("NET_CLASS", name) for name, nets in self.source.classes.items() for net in nets}
        scope_of = {title: kind.get(plus, kicad_rules.ALL) for title, (plus, _) in named.items()}
        for scope in sorted({*scope_of.values()}):
            nets = {n for title, two in named.items() if scope_of[title] == scope for n in two}
            mine = {k: v for k, v in (kinds.get(scope[1]) or {}).items() if v is not None}
            tables.pair(scope, {**usual, **mine}, floor, min((s.width for s in b.segments if s.net in nets), default=None))
        custom = self.source.root.with_suffix(".kicad_dru")
        for one in kicad_rules.custom(custom.read_text(encoding="utf-8")) if custom.is_file() else ():
            tables.take(one, {*scope_of.values()}, {*kind.values(), *(("NET", s.net) for s in b.segments)})
        self.lost, self.source.changed = tables.lost, self.source.changed + tables.wider
        records += tables.records(self.source.classes, named, scope_of)
        # the importer mixes up which pour goes first where one zone lies on many layers
        pours = [f for h, f in records if h["type"] == "POUR"]
        ranks = {}
        for f in pours:  # one that holds no copper in the source comes last: the editor keeps its place free, and others need it
            pour = self.kicad_pour(f)
            ranks[f["zIndex"]] = (not pour.poured and any(p.poured for p in b.pours), -pour.priority, polygon_area(pour.outline))
        for i, f in enumerate(sorted(pours, key=lambda f: ranks[f["zIndex"]])):
            f["order"] = i + 1
        for head, fields in records:
            if head["type"] == "FILL" and fields["layerId"] == MULTI:
                fields["netName"] = ""  # a cut-out: the importer writes a scrap of KiCad's record here
        for head, fields in records:  # a via from the top to the bottom is no blind one, whatever its file calls it
            if head["type"] == "VIA" and fields["viaType"] == "BLIND" and fields.get("ruleName") == "F.Cu-B.Cu":
                fields.update(viaType="NORMAL", ruleName=None)
        for name, nets in self.source.classes.items():
            self.of("SCH")[0][1].append([{"type": "NET_CLASS", "ticket": 1, "id": _json(["NET_CLASS", name])}, {"nets": nets}])

    def kicad_pour(self, record: dict[str, Any]) -> Pour:
        """The KiCad zone a poured area came from: of its net, the one whose box is nearest."""
        box = box_of([(x * MIL, y * MIL) for x, y in easyeda_pro._path(record["path"][0])[0]])
        same = [p for p in self.source.sent.pours if (p.net or "") == (record["netName"] or "")]
        if not same:
            raise ValueError(f"EasyEDA's importer made a pour of {record['netName']!r}, which KiCad does not have")
        return min(same, key=lambda p: max(abs(a - b) for a, b in zip(box, box_of(p.outline))))

    def stream(self) -> str:
        return _text([r for _, _, records in self.docs for r in records])


# ---- the comparison and the command

def _wider(margin: float | None, across: float = 0.0) -> float:
    """An opening's margin as EasyEDA has it, mil; none is one that closes a land so wide."""
    return min(CLOSED, -_m(across)) if margin is None else _m(margin)


def drawn_copper(net: str | None, layer: int, shape: Shape, name: str) -> Pad:
    """An area of copper on the board."""
    if shape.radius:
        shape = Shape(tuple(figures.swept((shape.points[0], shape.points[-1], 0.0), shape.radius)), filled=True)
    return Pad("copper shape", name, net, frozenset({layer}), shape, shape.centre(), copper=True)


def _plain_lands(pad: Pad, layers: Iterable[int], seen: Callable[[Point], Point] = lambda p: p) -> tuple[dict[int, dict[str, Any]], Point]:
    """The lands of `pad` that EasyEDA has a shape for, by layer, and the middle they share; `seen` turns a place of the
    board into the pad's own frame, mil."""
    found = {layer: _plain_land([seen(p) for p in land.points], land.radius / MIL) for layer in sorted(layers) if (land := pad.land_on(layer))}
    middle = next((of[1] for of in found.values() if of), seen(pad.at))
    return {layer: of[0] for layer, of in found.items() if of and math.dist(of[1], middle) < 0.05}, middle


def drawn_lands(b: Board) -> int:
    """EasyEDA draws one outline a pad, on all layers. Where a drilled pad has not the same land on every layer, one that is
    neither round nor oval nor a rectangle about the pad's middle is copper on the board from now on, and the pad has a round
    land inside it, which is joined to that copper. Returns how many are."""
    count, sides = 0, (b.layers[0], b.layers[-1])
    for n, p in enumerate(b.pads):
        if not (p.part and p.hole and (p.lands or p.layers is not None)):
            continue
        plain, middle = _plain_lands(p, b.layers, lambda q, p=p: transform((q[0] / MIL, q[1] / MIL), angle=-p.angle))
        x, y = transform(middle, angle=p.angle)
        lands, at = {layer: p.land_on(layer) for layer in b.layers}, shapely.Point(x * MIL, y * MIL)
        for layer in [layer for layer, land in lands.items() if land and layer not in plain]:
            land, count = lands[layer], count + 1
            b.pads.append(drawn_copper(p.net, layer, land, f"land {count}"))
            for side, mask, wider in zip(sides, ("F.Mask", "B.Mask"), p.openings):
                if layer == side and wider is not None:
                    runs = figures.capsule(land.points[0], land.points[-1], land.radius) if land.radius else figures.straight(land.points, True)
                    b.stats["figures"].append(figures.Figure(mask, runs, 2 * wider, filled=True))
            around = land_of(land)
            r = around.boundary.distance(at) - 0.005 if around.contains(at) else 0.0
            lands[layer] = Shape((at.coords[0],), r) if r > math.dist(at.coords[0], p.at) + p.hole / 2 else None
        opened = [None if p.land_on(side) and not lands[side] else wider for side, wider in zip(sides, p.openings)]  # the figure says it
        if not any(lands.values()):  # the hole wants a land to stand in, one that goes with it
            lands |= dict.fromkeys(sides, Shape((p.at,), p.hole / 2))
        b.pads[n] = replace(p.with_lands(lands), openings=(*opened, *p.openings[2:]))
    return count


def _plain_land(points: list[Point], r: float) -> tuple[dict[str, Any], Point] | None:
    """A land in its pad's own frame, mil, as one of EasyEDA's shapes with its middle; None for one that has to be drawn."""
    x0, y0, x1, y1 = box_of(points)
    middle, w, h = ((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0 + 2 * r, y1 - y0 + 2 * r
    size = {"width": round(w, 5), "height": round(h, 5)}
    if r:
        return ({"padType": "ELLIPSE" if len(points) == 1 else "OVAL", **size}, middle) if min(x1 - x0, y1 - y0) < 0.01 else None
    corner = w / 2 + middle[0] - max(x for x, y in points if y > y1 - 0.01)
    whole = rounded_rectangle(w, h, corner if corner > 0.01 else 0.0, *middle)
    if shapely.hausdorff_distance(shapely.LinearRing(points), shapely.LinearRing(whole)) > 0.05:
        return None
    return {"padType": "RECT", **size, "radius": round(max(0.0, 200 * corner / min(w, h)), 5)}, middle


def _paths(shape: Shape) -> list[list[Any]]:
    """An area of copper as EasyEDA has it: the outline and the holes, which are holes there when they go round the other way.
    A hole so narrow that two corners are left of it is none: with one the editor leaves the whole area out of its Gerber files."""
    area = max(shapely.get_parts(shape.bone), key=lambda part: part.area)
    if not area.interiors:
        return [_ring(shape.points)]
    area = shapely.orient_polygons(area)
    outline, *holes = (_ring(ring.coords[:-1]) for ring in (area.exterior, *area.interiors))
    return [outline, *(hole for hole in holes if len(hole) >= 9)]  # x, y, "L", two corners more, and back to the first


def area(pad: Pad) -> float:
    """The side of the square as large as a pad with straight edges: no copper of a round one is left to compare."""
    return math.sqrt(polygon_area(pad.shape.points)) if pad.shape.filled else 0.0


def _facts(board: Board, custom: set[tuple[str, str]]) -> dict[str, list[Any]]:
    # a keep-out on all layers comes back as one on each; a part without a designator is called by its record's id;
    # some of the tracks left out as dust the importer keeps
    called = lambda owner: "" if re.fullmatch(r"ie\d+", owner) else owner  # noqa: E731
    board = replace(board, segments=[s for s in board.segments if s.length > DUST - 1e-4], keepouts=[(frozenset(board.layers) if on is None else on, shape) for on, shape in board.keepouts],
                    pads=[replace(p, owner=called(p.owner)) if p.part else p for p in board.pads])
    # a drawn pad stands on a point of its copper, each program on one of its own
    board.pads = [replace(p, at=p.shape.centre()) if p.part and (p.owner, p.number) in custom and not p.hole else p for p in board.pads]
    facts = _objects(board)
    facts["tracks"] = [(key, line) for key, line in facts["tracks"] if not 0 < math.dist(line[:2], line[2:4]) <= DUST]
    facts["copper shapes"] = [((p.net or "", k), (*p.shape.box, math.sqrt(p.shape.bone.area))) for p in board.pads if p.copper and p.shape.filled
                              for k in (_side(p.layers, board.layers) or range(len(board.layers)))]  # with what its holes take away
    return {**facts, "cut-outs": [((), box_of(ring)) for ring in board.stats["cutouts"]],
            "copper in footprints": [((owner, layer, s.filled), (*s.box, math.sqrt(polygon_area(s.points)) if s.filled else 0.0))
                                     for owner, layer, s in board.stats["footprint_copper"]],
            "areas of pads": [((p.owner, p.number), (*p.at, area(p))) for p in board.pads if p.part],
            **{f"lands of {what}": [((p.owner, p.number, i, land is None), (*p.at, *(land.box if land else ())))
                                    for p in board.pads if not p.copper and p.via == (what == "vias") for i, land in p.lands.items()] for what in ("pads", "vias")},
            FIGURES: figures.facts(board.stats["figures"]),
            "openings of holes": [((called(owner), side), (*at, margin)) for owner, at, *sides in board.stats["bare"] for side, margin in enumerate(sides)
                                  if margin is not None],
            **{f"openings of {what}": [((p.owner, p.number, side), (*p.at, margin)) for p in board.pads if not p.copper and p.via == (what == "vias")
                                       for side, margin in enumerate(p.openings) if margin is not None] for what in ("pads", "vias")}}


def board_off(here: Board, there: Board) -> dict[str, list[str]]:
    """The kinds of objects in which two boards differ, and how."""
    ours, theirs = _facts(here, here.stats["custom"]), _facts(there, here.stats["custom"])
    return {what: lines for what in ours if (lines := _off(ours[what], theirs[what], what))}


def compare(source: Source, project: Path) -> tuple[list[str], dict[str, int]]:
    """Differences between KiCad's files and `project` as this package reads each, and how much was compared."""
    off = [line for lines in board_off(source.sent, easyeda_pro.read_board(project)).values() for line in lines]
    if not source.pages:
        return off, _counted(source)
    # what is numbered with a # is no part to KiCad
    sheets = easyeda_pro.read_schematic(project)
    parts = [p for p in sheets.parts.values() if not p.port and p.pins and not p.refdes.startswith("#")]
    places = Counter((p.refdes, p.section) for p in parts)
    twice = {ref for (ref, _), n in places.items() if n > 1 or ref.endswith("?")}  # the editor numbers a part without a number
    again = {ref for ref, *_ in source.doubled}  # what it saved: one of two parts with one designator has another there
    twice |= again
    fresh = {ref for ref, _ in places} - {ref for ref, _ in (*source.pins, *source.twice)} if again else set()
    doubled = [(p.refdes, q.number, q.net) for p in parts if p.refdes in twice | fresh for q in p.pins if q.net]
    found = {pin: net for pin, net in _pins(sheets).items() if not pin[0].startswith("#") and pin not in source.twice and pin[0] not in fresh | again}
    off += _pins_off({pin: net for pin, net in source.pins.items() if pin[0] not in again}, found, "sheets")
    named = {*source.pins.values()}  # what joins only such parts has a name of its own in every program
    if source.doubled:
        spread = lambda pins: Counter((number, net if net in named else "") for _, number, net in pins)  # noqa: E731
        wrong = [*((spread(source.doubled) - spread(doubled)) + (spread(doubled) - spread(source.doubled)))]
    else:
        both = lambda nets: (len(own := {*nets} - {None}), own & named)  # noqa: E731
        wrong = [pin for pin, nets in source.twice.items() if both(nets) != both(net for *of, net in doubled if (*of,) == pin)]
        source.doubled = doubled
    if wrong:
        off.append(f"parts with one designator: {len(wrong)} pins differ, such as {'.'.join(wrong[0])}")
    drawn: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))  # designator -> section -> symbols
    for part in sheets.parts.values():
        if not part.port:
            drawn[part.refdes][part.section].add(part.style)
    if odd := [ref for ref, own in drawn.items() if len(set().union(*own.values())) > 1 == max(map(len, own.values()))]:
        off.append(f"parts whose sections have several symbols, which the editor takes for several parts: {', '.join(odd[:8])}")
    return off, {"pins": len(source.pins), **_counted(source)}


def alike(here: dict[Any, str | None], there: dict[Any, str | None]) -> dict[str, str | None]:
    """Nets of `there` -> those of `here`, both given by pin, whatever they are called: the two that have the most pins in common.
    A net on one pin joins nothing and is none; one that is like no other keeps a name that no other has."""
    shared = Counter((net, here[pin]) for pin, net in there.items() if net and here.get(pin))
    pins, found, taken = Counter(there.values()), {}, set()
    for (theirs, ours), _ in shared.most_common():
        if theirs not in found and ours not in taken:
            found[theirs] = ours
            taken.add(ours)
    return found | {net: None if n == 1 else f"{net} of its own" for net, n in pins.items() if net and net not in found}


def lies_off(here: Board, there: Board) -> Point:
    """How far all of a board lies from where it was: other importers lay it elsewhere, which no factory sees."""
    spots = [{(p.owner, p.number): p.at for p in b.pads if p.part} for b in (there, here)]
    pairs = [(spots[0][pad], spots[1][pad]) for pad in spots[0].keys() & spots[1].keys()]
    if not pairs:
        return 0.0, 0.0
    x, y = (statistics.median(a[i] - b[i] for a, b in pairs) for i in (0, 1))
    with_it = sum(math.dist(a, (b[0] + x, b[1] + y)) <= TOLERANCE for a, b in pairs)
    return (x, y) if math.hypot(x, y) > TOLERANCE and 2 * with_it > len(pairs) else (0.0, 0.0)


def matched(source: Source, board: Board, project: Path, editor: str) -> list[str]:
    """Differences between KiCad's files and a project that something else made of them. Names of nets may differ, what they
    join may not; what the sheets join the editor says itself."""
    by_pad = lambda b: {(p.owner, p.number): p.net for p in b.pads if p.part}  # noqa: E731
    nets = alike(by_pad(source.sent), by_pad(board))
    called = lambda net: nets.get(net or "", net)  # noqa: E731
    board = replace(board, pads=[replace(p, net=called(p.net)) for p in board.pads], pours=[replace(p, net=called(p.net)) for p in board.pours],
                    segments=[replace(s, net=called(s.net) or "") for s in board.segments], diff_pairs=source.sent.diff_pairs)
    off = [line for lines in board_off(source.sent, board).values() for line in lines]
    if source.pages:
        twins = {ref for ref, _ in source.twice}
        pins = {pin: net for pin, net in source.pins.items() if pin[0] not in twins}
        known = {".".join(pin): pin for pin in pins}  # there may be a dot in either half
        found = {known.get(pin, tuple(pin.rpartition(".")[::2])): net for pin, net in easyeda_editor.netlist(editor, project).items()}
        nets = alike(pins, found)
        # the editor names no pin without a net
        off += _pins_off(pins, dict.fromkeys(pins) | {pin: nets[net] for pin, net in found.items() if nets[net] and (not twins or pin in pins)}, "sheets")
    return off


def _counted(source: Source) -> dict[str, int]:
    return {k: len(v) for k, v in _facts(source.sent, source.sent.stats["custom"]).items() if v}


def disagreements(source: Source) -> list[str]:
    """Where KiCad's own sheets and board differ: both are carried over as they are."""
    pads = {(p.owner, p.number): p.net for p in source.sent.pads if p.part and p.number}
    if not source.pages or not pads:  # one half of a project
        return []
    parts = {ref for ref, _ in source.pins} | {ref for ref, _ in source.twice}
    return [f"{r}: " + ("parts of the sheets have no number, EasyEDA gives them one" if r.endswith("?") else "two parts on the sheets have this designator, EasyEDA's own netlist gives one of them another or has neither")
            for r in sorted({r for r, *_ in [*source.twice, *source.doubled]})] + \
        [f"{r}.{n}: {net} on the sheet, {pads[r, n]} on the board" for (r, n), net in source.pins.items()
            if (r, n) in pads and net != pads[r, n]] + \
        [f"{r}.{n}: {net} on the board, no such pin on the sheet" for (r, n), net in pads.items()
         if net and (r, n) not in source.pins and r in parts] + \
        [f"{r}: on the sheet, not on the board" for r in sorted(parts - {r for r, _ in pads} - source.absent)] + \
        [f"{r}: on the board, not on the sheet" for r in sorted({r for (r, _), net in pads.items() if net} - parts)]


Island = list[list[Point]]  # an outline and its holes


def poured(project: Path) -> dict[tuple[str, int], list[Island]]:
    """The copper the editor poured: net and EasyEDA's layer -> its islands."""
    found: dict[tuple[str, int], list[Island]] = defaultdict(list)
    for _, records in easyeda_pro.load(project).records.values():
        for (kind, ident), (_, fields) in records.items():
            if kind == "POURED" and (pour := records.get(("POUR", json.loads(ident)[1]))):
                found[pour[1]["netName"], pour[1]["layerId"]] += [
                    [[(x * GRID, y * GRID) for x, y in easyeda_pro._path(path)[0]] for path in piece["path"]] for piece in fields["pourFill"]]
    return found


def bridges(source: Source, ids: dict[int, int], ends: list[tuple[str, str, Point]],
            there: dict[tuple[str, int], list[Island]]) -> list[Segment]:
    """Short tracks for the nets the editor calls open, from each piece of theirs to the copper that joins most of their pads, where
    KiCad's own pour is copper all the way: EasyEDA lays no spokes between neighbouring pads, nor narrow ones to a narrow pad, nor
    any to a hole without a land, and fills fewer corners."""
    b, found = source.sent, []
    thin = min((s.width for s in b.segments), default=0.15)
    lone: dict[str, list[Pad]] = defaultdict(list)
    for net, name, at in ends:
        named = [p for p in b.pads if p.net == net and p.part and f"{p.owner}_{p.number}" == name] if name else []
        lone[net] += sorted(named, key=lambda p: math.dist(p.shape.centre(), at))[:1] if name else [
            *(p for p in b.pads if p.via and p.net == net and math.dist(p.at, at) < 0.01),
            *(Pad("", "", net, frozenset({s.layer}), s.shape, s.shape.centre(), drilled=False) for s in b.segments
              if s.net == net and point_segment_distance(at, s.a, s.b) < 0.01)]
    for net, waiting in lone.items():
        own = [*(p for p in b.pads if p.net == net and (p.drilled or not p.via)), *(p for p in waiting if not p.drilled)]
        copper = conductors([*own, *(s for s in b.segments if s.net == net)], b.layers)
        ours = {n: shapely.STRtree([*(copper_of([ring]) for name, on, ring in b.stats["fills"] if on == n and name == net),
                                    *(it for on, it in copper if n in on)]) for n in b.layers}
        held = [land_of(p.shape) for p in waiting]
        for n in b.layers:  # what the editor poured; a spoke, a line that starts in its pad, holds nothing where the pad is called open
            copper += [([n], copper_of(rings) if len(rings[0]) > 2 else shapely.LineString(rings[0])) for rings in there.get((net, ids[n]), [])
                       if len(rings[0]) > 2 or not any(shapely.dwithin(it, shapely.Point(rings[0][0]), CONTACT) for it in held)]
        # copper that only touches lies apart by a hair in the editor's own numbers, and that is a gap to it
        which = pieces([(on, shapely.buffer(it, -CONTACT) if it.area else it) for on, it in copper])
        called = [any(p is w for w in waiting) for p in own]
        joined = Counter(piece for piece, open_ in zip(which, called) if not open_)
        main = joined.most_common(1)[0][0] if joined else which[max(range(len(own), len(copper)), key=lambda i: copper[i][1].area, default=0)]
        apart = {*which[:len(own)]} - {main}  # the editor names one object of each piece, a figure of copper too
        vain: set[tuple[int, int]] = set()
        while apart:
            goals = {n: shapely.STRtree([it for (on, it), piece in zip(copper, which) if piece == main and n in on]) for n in b.layers}
            starts = sorted((far[0], i, n) for i, piece in enumerate(which[:len(own)]) if piece in apart for n in copper[i][0] if (i, n) not in vain
                            for far in [goals[n].query_nearest(copper[i][1], max_distance=REACH, return_distance=True)[1]] if len(far))
            for _, i, n in starts:
                (x, y), (x0, y0, x1, y1) = own[i].shape.centre(), own[i].shape.box
                if not shapely.covers(copper[i][1], shapely.Point(x, y)):  # the middle of a ring is not on it
                    (x, y), = copper[i][1].representative_point().coords
                window = shapely.box(x - REACH, y - REACH, x + REACH, y + REACH)
                near = [[shapely.clip_by_rect(it, *window.bounds) for it in tree.geometries.take(tree.query(window))] for tree in (ours[n], goals[n])]
                widest = max(thin, min(WIDE[0], x1 - x0, y1 - y0))
                ways: list[Any] = []
                # to a hole without a land every spoke counts: they are all that joins it on this layer
                while len(ways) < (1 if own[i].land_on(n) else 4) and (
                        way := _path_on(*near, (x, y), [*(w for w in WIDE if thin < w <= widest), thin, *(w for w in WIDE if w < thin)])):
                    ways.append(land_of(Shape(tuple(way[1]), way[0] / 2)))
                    found += [Segment(net, n, way[0], p, q, len(b.segments) + len(found) + k) for k, (p, q) in enumerate(pairwise(way[1]))]
                    near[0] = [shapely.difference(it, shapely.difference(ways[-1], copper[i][1])) for it in near[0]]
                if ways:
                    break
                vain.add((i, n))
            else:
                break
            track = shapely.union_all(ways)
            met = {which[i], *(piece for (on, it), piece in zip(copper, which) if n in on and piece in apart and shapely.dwithin(it, track, CONTACT))}
            which = [main if piece in met else piece for piece in which] + [main]
            copper.append(([n], track))
            apart -= met
            vain = {(k, m) for k, m in vain if math.dist(own[k].shape.centre(), (x, y)) > 2 * REACH}  # these have a new goal
    return found


def _stacked(board: Board) -> int:
    """Vias in the same place as another one and on a layer with it."""
    places: dict[tuple[float, float], list[Pad]] = defaultdict(list)
    for p in board.pads:
        if p.via and p.drilled and p.layers:
            places[round(p.at[0], 3), round(p.at[1], 3)].append(p)
    return sum(any(p is not q and p.layers & q.layers for q in same) for same in places.values() for p in same)


def _path_on(copper: list[Any], goal: list[Any], start: Point, widths: list[float]) -> tuple[float, list[Point]] | None:
    """A way for a track of the first of `widths` that finds one, from `start` over copper into the goal's copper."""
    n = int(REACH / STEP)
    grid = [(i, j) for i in range(-n, n + 1) for j in range(-n, n + 1)]
    spot = lambda c: (start[0] + c[0] * STEP, start[1] + c[1] * STEP)  # noqa: E731

    def cells(place: Any) -> set[tuple[int, int]]:
        shapely.prepare(place)
        return {c for c, on in zip(grid, shapely.intersects_xy(place, *zip(*map(spot, grid)))) if on}

    whole = shapely.buffer(shapely.GeometryCollection(copper), NOTCH)
    for wide in widths:
        free = shapely.buffer(whole, 2e-4 - NOTCH - wide / 2)  # where the middle of the pen stays on copper
        inner = [shapely.buffer(it, -wide / 2) for it in goal]
        there = [shapely.buffer(it, -0.02) if small.is_empty else small for it, small in zip(goal, inner)]
        free = next((part for part in shapely.get_parts(free) if part.covers(shapely.Point(start)) and shapely.intersects(part, there).any()), None)
        if free is None:
            continue
        target, open_, came = set().union(*map(cells, there)), cells(free), {(0, 0): (0, 0)}
        queue = [(0, 0)]
        for c in queue:
            if c in target:
                way = [c]
                while way[-1] != (0, 0):
                    way.append(came[way[-1]])
                way, points = way[::-1], [0]
                while points[-1] < len(way) - 1:  # as few straight pieces as the copper allows
                    points.append(next(k for k in range(len(way) - 1, points[-1], -1) if k == points[-1] + 1 or
                                       shapely.covers(free, shapely.LineString([spot(way[points[-1]]), spot(way[k])]))))
                return wide, [spot(way[k]) for k in points]
            for step in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                to = c[0] + step[0], c[1] + step[1]
                if to not in came and to in open_:
                    came[to] = c
                    queue.append(to)
    return None


def check(board: Path, project: Path, editor: str, *, kicad_cli: str | None = None, joined: Path | None = None, alone: bool = False,
          proven: bool = False, job: odb.Job | None = None) -> dict[str, Any]:
    """Compare an EasyEDA project, whoever made it, with KiCad's files, and return the report."""
    editor, cli = kicad_program.local(editor), kicad_program.local(kicad_cli) if kicad_cli else kicad_program.find()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as aside:
        source = read_source(board, cli, Path(folder), joined, alone)
        there = easyeda_pro.read_board(project)
        (x, y), origin = lies_off(source.sent, there), there.stats["origin"]  # which the editor's Gerber files go by
        layers = aside.submit(proof.prove, source.board, project, cli, editor, job, (x - origin[0], y - origin[1])) if proven else None
        report: dict[str, Any] = {"checked": str(project), "compared": {"pins": len(source.pins), **_counted(source)},
                                  "differs": matched(source, moved(there, -x, -y), project, editor)}
        if x or y:
            report["whole_board_off_mm"] = [round(x, 4), round(y, 4)]
        if layers:
            report["proof"] = layers.result()
    report["sha256"] = hashlib.sha256(project.read_bytes()).hexdigest()
    report["source_sheets_and_board_differ"] = disagreements(source)
    return report


def too_near(source: Source, kicad_cli: str) -> dict[str, int] | list[str]:
    """How often KiCad's own check finds in the source what EasyEDA's finds here: copper and holes too near each other or
    touching, by its names for them. It lists no more than 199 or 499 of a kind."""
    with tempfile.TemporaryDirectory() as folder:
        board, target = Path(folder) / "design.kicad_pcb", Path(folder) / "drc.json"
        shutil.copyfile(source.board, board)
        board.with_suffix(".kicad_pro").write_text(json.dumps(source.settings), encoding="utf-8")
        if (custom := source.root.with_suffix(".kicad_dru")).is_file():
            shutil.copyfile(custom, board.with_suffix(".kicad_dru"))
        show = easyeda_editor._windows if kicad_cli.lower().endswith(".exe") else str
        try:
            kicad_program.run(kicad_cli, "pcb", "drc", "--format", "json", "--severity-error", "-o", show(target), show(board), timeout=300)
            found = Counter(v["type"] for v in json.loads(target.read_text(encoding="utf-8"))["violations"])
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            return ["KiCad did not say"]
        return {kind: n for kind, n in found.most_common() if kind in TOO_NEAR}


def convert(board: Path, out: Path, editor: str, *, title: str | None = None, kicad_cli: str | None = None,
            joined: Path | None = None, alone: bool = False, proven: bool = False, job: odb.Job | None = None) -> dict[str, Any]:
    """Write the project at `out` and return the report. Raises ValueError and leaves `out` as it was when the
    project read back is not what KiCad's files hold. With `proven`, the report holds the layers both programs draw for a
    factory, compared: where these differ the project is written all the same. An ODB++ `job` stands there for the `board`
    that was made of it."""
    home, kind = easyeda_editor.home(out), out.suffix.lower()
    title = title or out.stem
    if not re.fullmatch(r"[\w .()+-]+", title):
        raise ValueError(f"the title {title!r} is also a file's name: letters, digits, spaces and _.()+- only")
    editor, cli = kicad_program.local(editor), kicad_program.local(kicad_cli) if kicad_cli else kicad_program.find()
    draft = home / f".{secrets.token_hex(6)}.epro2"
    made: Path | None = None
    try:
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as aside:
            source = read_source(board, cli, Path(folder), joined, alone)
            copies = Copies(source)
            mended = Mended(run_importer(editor, copies, Path(folder)), copies, title, Path(folder))
            easyeda_pro.pack(draft, title, mended.stream())
            off, counted = compare(source, draft)
            if off:
                raise ValueError("the project read back is not the source's:\n  " + "\n  ".join(off))
            report: dict[str, Any] = {"written": str(out), "compared": counted}
            layers = None
            if proven and (source.sent.outline or source.sent.pads):
                layers = aside.submit(proof.prove, source.board, Path(shutil.copy(draft, Path(folder) / "proven.epro2")), cli, editor, job)
            if kind != ".epro2":
                wanted = {".".join(k): v for k, v in source.pins.items() if v and k[0] not in source.absent}
                made, report["editor"] = easyeda_editor.finish(editor, draft, title, {}, wanted, kind, source.doubled)
                if short := bridges(source, mended.ids, report["editor"]["open_ends"], poured(made)):
                    for s in short:
                        mended.track(s)
                    mended.allow(min(s.width for s in short))
                    source.sent.segments += short
                    source.changed["short tracks between pads that KiCad's pour joins and EasyEDA's does not"] = len(short)
                    easyeda_pro.pack(draft, title, mended.stream())
                    easyeda_editor.drop(made)
                    made, report["editor"] = easyeda_editor.finish(editor, draft, title, {}, wanted, kind, source.doubled)
                called = {f"{p.owner}_{p.number}": f"{p.owner}.{p.number}" for p in source.sent.pads if p.part}
                report["editor"]["open_ends"] = [f"{net}: " + (called.get(name, name) or "at {:.3f}, {:.3f} mm".format(*at))
                                                 for net, name, at in report["editor"]["open_ends"]]
                if off := compare(source, made)[0]:
                    raise ValueError("the project the editor saved is not the source's:\n  " + "\n  ".join(off))
                broken = {n.upper() for n in open_nets(source.sent)}  # as the editor calls a net that has no pads
                there = report["editor"].pop("open_nets")
                report["editor"]["open_in_the_source_too"] = [n for n in there if n.upper() in broken]
                report["editor"]["OPEN_ONLY_HERE"] = [n for n in there if n.upper() not in broken]
                if report["editor"]["drc_errors"] and source.sent.pads:
                    report["editor"]["kicad_finds_in_the_source"] = too_near(source, cli)
            if layers:
                report["proof"] = layers.result()
        easyeda_editor.keep(made or draft, out)
    finally:
        easyeda_editor.drop(draft)
        easyeda_editor.drop(made)
    report["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    report["changed"] = [f"{n} x {what}" if n > 1 else what for what, n in source.changed.items()]
    report["source_sheets_and_board_differ"] = disagreements(source)
    report["not_carried"] = ["pours: their copper is here as areas, which do not flow around what you move"] if job else [
        "the poured copper itself: EasyEDA pours anew by its own rules", "the search words of KiCad's libraries",
        *(f"the custom rule {name}: EasyEDA has no such condition or limit" for name in mended.lost)]
    return report
