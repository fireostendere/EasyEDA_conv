"""What a factory gets: the Gerber and drill files EasyEDA itself makes of a converted project against those KiCad makes
of its source, layer by layer, as areas. Neither project is read by this package here, so an error of its readers shows.

Poured copper and texts are taken out of both first: each program pours by its own rules and has its own letters. What
is left (tracks, pads, vias, drawn copper, openings of the mask and the stencil, drawings of the silkscreen as far as
the mask lies under them, holes, the board's edge) is to agree."""

from __future__ import annotations

import base64
import json
import re
import shutil
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely
from shapely import affinity
from shapely.geometry.base import BaseGeometry

from . import easyeda_editor, easyeda_pro, gerber, kicad_program, odb
from .kicad_board import lands_left_out
from .sexpr import _children, _one, parse

SIDES = {"F.Cu": "TopLayer", "B.Cu": "BottomLayer", "F.Mask": "TopSolderMaskLayer", "B.Mask": "BottomSolderMaskLayer",
         "F.Paste": "TopPasteMaskLayer", "B.Paste": "BottomPasteMaskLayer", "F.SilkS": "TopSilkscreenLayer", "B.SilkS": "BottomSilkscreenLayer"}
TOLERANCE = 0.02  # mm: how far a point of one picture may lie from the other
RIM = 0.005  # mm: two programs' chords, and half of the 0.2 mil pen with which EasyEDA draws a round figure


@dataclass(frozen=True)
class Layer:
    name: str
    here: BaseGeometry  # what KiCad's file draws
    there: BaseGeometry  # what EasyEDA's does
    off: gerber.Difference

    def facts(self) -> dict[str, Any]:
        return {"layer": self.name, "same": self.off.same, "area_mm2": round(self.off.area, 3), "more_mm2": round(self.off.more.area, 4),
                "less_mm2": round(self.off.less.area, 4), "within_mm": self.off.within}


def bare_board(text: str) -> tuple[str, list[str]]:
    """A KiCad board without pours, texts and alignment targets and without the user's names of layers, by which KiCad calls the files; and its copper layers."""
    found, at = [], 0
    for name, a, b in _children(text):
        piece = text[a:b]
        if name == "zone" and "(keepout" not in piece and "(teardrop" not in piece and ".Cu" in piece or name in ("gr_text", "gr_text_box", "target"):
            piece = ""
        elif name == "layers":
            piece = re.sub(r'(\(\d+ "[^"]*" \w+) "[^"]*"', r"\1", piece)
            copper = re.findall(r'"([^"]*\.Cu)"', piece)
        elif name == "footprint":
            inner, last = [], 0
            for what, c, d in _children(piece):
                if what == "pad" and " np_thru_hole circle" in piece[c:d]:
                    pad = parse(piece[c:d])
                    spot = " ".join(map(str, _one(pad, "at")))
                    inner += [piece[last:d], *(f'(pad "" smd circle (at {spot}) (size {size} {size}) (layers "{layer}"))'
                                               for layer, size in lands_left_out(pad, copper).items())]
                    last = d
                if what in ("fp_text", "fp_text_box") or what == "property" and not re.match(r'\(property "(Reference|Value)"', piece[c:d]):
                    inner.append(piece[last:c])
                    last = d
            piece = "".join(inner) + piece[last:]
        found += [text[at:a], piece]
        at = b
    return "".join(found) + text[at:], copper


def bare_project(project: Path, to: Path) -> None:
    """The same for an EasyEDA project, as an archive."""
    if (text := easyeda_pro.stream(project)) is None:
        raise ValueError(f"{project.name} is a project of an older editor: save it with EasyEDA Pro 4 first")
    kept = []
    for line in text.split("\n"):
        head, mark, fields = line.partition("||")
        kind = json.loads(head)["type"] if mark else ""
        if kind == "ATTR":
            line = f"{head}||" + re.sub(r'"(key|value)Visible": ?true', r'"\1Visible":false', fields)
        if kind not in ("POUR", "POURED", "STRING"):
            kept.append(line)
    easyeda_pro.pack(to, "bare", "\n".join(kept))


def _of_easyeda(project: Path, work: Path, editor: str) -> dict[str, str]:
    """The Gerber files EasyEDA makes of `project`: name -> text."""
    bare = work / "bare.epro2"
    bare_project(project, bare)
    with easyeda_editor.Session(editor, work, easyeda_editor.imported(editor, bare, "proof", work)) as s:
        s.open(s.first("dmt_Pcb.getAllPcbsInfo"))
        raw = s.js("const f = await eda.pcb_ManufactureData.getGerberFile('proof'); if (!f) return null;"
                   "const b = new Uint8Array(await f.arrayBuffer()); let t = '';"
                   "for (let i = 0; i < b.length; i += 8192) t += String.fromCharCode(...b.subarray(i, i + 8192)); return btoa(t)")
    if not raw:
        raise ValueError("EasyEDA made no Gerber files")
    files = work / "easyeda.zip"
    files.write_bytes(base64.b64decode(raw))
    with zipfile.ZipFile(files) as z:
        return {n: z.read(n).decode("latin-1") for n in z.namelist()}


def _of_kicad(board: Path, work: Path, kicad_cli: str) -> tuple[list[str], dict[str, str]]:
    """The board's copper layers and the files KiCad makes of it: name -> text."""
    show = easyeda_editor._windows if kicad_cli.lower().endswith(".exe") else str
    bare, out = work / "bare.kicad_pcb", work / "kicad"
    out.mkdir()
    text, copper = bare_board(board.read_text(encoding="utf-8"))
    bare.write_text(text, encoding="utf-8")
    folder, said = show(out) + ("/" if show is str else "\\"), ""
    for what in (["gerbers", "--layers", ",".join([*copper, *SIDES, "Edge.Cuts"]), "--no-protel-ext", "--exclude-refdes", "--exclude-value"],
                 ["drill", "--excellon-separate-th"]):
        done = kicad_program.run(kicad_cli, "pcb", "export", *what, "-o", folder, show(bare))
        said += kicad_program.said(done)
    found = {p.stem.partition("-")[2].replace("Silkscreen", "SilkS").replace("_", ".") if p.suffix == ".gbr" else p.name: p.read_text(encoding="utf-8")
             for p in out.iterdir() if p.suffix in (".gbr", ".drl")}
    if "Edge.Cuts" not in found:
        raise ValueError(f"KiCad made no Gerber files: {said[-300:]}")
    return copper, found


def _bored(files: dict[str, str], last: int) -> dict[tuple[int, int] | None, BaseGeometry]:
    """The holes of the drill files by the copper layers, counted from 1, that each goes from and to; None are those not plated."""
    found: dict[tuple[int, int] | None, list[BaseGeometry]] = defaultdict(list, {None: [], (1, last): []})
    for name, text in files.items():
        if not name.lower().endswith(".drl"):
            continue
        if of_kicad := re.search(r"TF\.FileFunction,(\w+),(\d+),(\d+)", text):
            plated, span = of_kicad[1] == "Plated", (int(of_kicad[2]), int(of_kicad[3]))
        elif of_easyeda := re.search(r";Layer: (N?)PTH_(\w+)", text):
            ends = [{"Top": 1, "Bottom": last}.get(end) or int(end.removeprefix("Inner")) + 1 for end in of_easyeda[2].split("_to_")] \
                if "_to_" in of_easyeda[2] else (1, last)
            plated, span = not of_easyeda[1], (ends[0], ends[1])
        else:
            raise ValueError(f"the drill file {name} does not say which layers it goes through")
        found[span if plated else None].append(gerber.drilled(text))
    return {span: shapely.union_all([shapely.MultiPolygon(), *holes]) for span, holes in found.items()}


def _filled(board: BaseGeometry) -> BaseGeometry:
    """The board without its cut-outs."""
    return shapely.union_all([shapely.Polygon(part.exterior) for part in shapely.get_parts(board)])


def _of_job(job: odb.Job) -> tuple[list[str], dict[str, BaseGeometry], dict[tuple[int, int] | None, BaseGeometry], BaseGeometry]:
    """The same of an ODB++ job, which is itself what a factory gets: its copper layers, pictures, holes and board."""
    pictures: dict[str, BaseGeometry] = defaultdict(shapely.MultiPolygon)
    for layer in job.layers:
        if name := job.called.get(layer.name):
            pictures[name] = pictures[name].union(layer.picture)
    copper = [layer.name for layer in job.copper]
    bored: dict[tuple[int, int] | None, list[BaseGeometry]] = defaultdict(list, {None: [], (1, len(copper)): []})
    for hole in job.holes.values():
        bored[(copper.index(hole.span[0]) + 1, copper.index(hole.span[1]) + 1) if hole.plated else None].append(hole.area)
    return [job.called[name] for name in copper], pictures, {span: shapely.union_all([shapely.MultiPolygon(), *own]) for span, own in bored.items()}, job.inside


def prove(board: Path, project: Path, kicad_cli: str, editor: str, job: odb.Job | None = None, off: tuple[float, float] = (0.0, 0.0)) -> list[Layer]:
    """The layers of the KiCad `board` and of the EasyEDA `project` made of it, compared as each program makes them. If the
    board was made of an ODB++ `job`, that stands for it. The whole project may lie `off` the board, mm."""
    work = easyeda_editor._workplace()
    try:
        with ThreadPoolExecutor(1) as aside:
            theirs = aside.submit(_of_easyeda, project, work, editor)
            if job:
                copper, here, holes, inside = _of_job(job)
            else:
                copper, ours = _of_kicad(board, work, kicad_cli)
                here, holes, inside = {name: gerber.picture(ours[name]) for name in [*copper, *SIDES]}, _bored(ours, len(copper)), gerber.surface(ours["Edge.Cuts"])
            files = theirs.result()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    nothing, through = shapely.MultiPolygon(), (1, len(copper))
    back = lambda area: affinity.translate(area, -off[0], -off[1]) if any(off) else area  # noqa: E731
    bored = [holes, {span: back(area) for span, area in _bored(files, len(copper)).items()}]
    named = lambda word: next((t for n, t in files.items() if re.search(rf"_{word}\.", n)), "")  # noqa: E731
    found = []

    opened = odb.ROUND if job else TOLERANCE  # other tools leave the corners of an opening sharp, EasyEDA rounds them by the margin

    def add(name: str, here: BaseGeometry, there: BaseGeometry) -> None:
        found.append(Layer(name, here, there, gerber.compare(here, there, opened if name.endswith(("Mask", "Paste")) else TOLERANCE)))

    inner = [n for n in copper if n not in SIDES]
    names = ("F.SilkS", "F.Paste", "F.Mask", "F.Cu", *inner, "B.Cu", "B.Mask", "B.Paste", "B.SilkS")
    pictures = {name: [here[name], back(gerber.picture(named(SIDES.get(name) or f"InnerLayer{inner.index(name) + 1}")))] for name in names}
    edges = [inside, back(gerber.surface(named("BoardOutlineLayer")))]
    for name in names:
        # copper in a hole through the board and the mask where there is no board go with the drill, and what two programs' chords
        # leave at the rim; the silkscreen is not printed where the mask is open, nor is a hair of it left where both end
        if name.endswith(".Cu"):
            away = [shapely.buffer(b[None].union(b[through]), 0.002) for b in bored]
        elif name.endswith(".Mask"):
            away = [shapely.buffer(b[None].union(_filled(edge).difference(edge)), RIM) for b, edge in zip(bored, edges)]
        else:
            away = [shapely.buffer(shapely.union_all(pictures[f"{name[0]}.Mask"]), opened) if name.endswith(".SilkS") else nothing] * 2
        add(name, *(p.difference(a) for p, a in zip(pictures[name], away)))
    for span in sorted({span for b in bored for span in b if span}, key=lambda span: (span != through, span)):
        add("plated holes" if span == through else f"plated holes, copper layers {span[0]} to {span[1]}", *(b.get(span, nothing) for b in bored))
    add("edge, cut-outs and holes not plated", *(edge.difference(b[None]) for edge, b in zip(edges, bored)))
    return found
