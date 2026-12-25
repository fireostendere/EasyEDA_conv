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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry.base import BaseGeometry

from . import easyeda_editor, gerber, kicad_program
from .kicad_board import lands_left_out
from .sexpr import _children, _one, parse

SIDES = {"F.Cu": "TopLayer", "B.Cu": "BottomLayer", "F.Mask": "TopSolderMaskLayer", "B.Mask": "BottomSolderMaskLayer",
         "F.Paste": "TopPasteMaskLayer", "B.Paste": "BottomPasteMaskLayer", "F.SilkS": "TopSilkscreenLayer", "B.SilkS": "BottomSilkscreenLayer"}
TOLERANCE = 0.02  # mm: how far a point of one picture may lie from the other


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
    """The same for an EasyEDA project."""
    with zipfile.ZipFile(project) as old, zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name.endswith(".epru"):
                kept = []
                for line in data.decode("utf-8").split("\n"):
                    head, mark, fields = line.partition("||")
                    kind = json.loads(head)["type"] if mark else ""
                    if kind == "ATTR":
                        line = f"{head}||" + re.sub(r'"(key|value)Visible": ?true', r'"\1Visible":false', fields)
                    if kind not in ("POUR", "POURED", "STRING"):
                        kept.append(line)
                data = "\n".join(kept).encode()
            new.writestr(name, data)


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
    folder, said = show(out) + ("/" if show is str else "\\"), b""
    for what in (["gerbers", "--layers", ",".join([*copper, *SIDES, "Edge.Cuts"]), "--no-protel-ext", "--exclude-refdes", "--exclude-value"],
                 ["drill", "--excellon-separate-th"]):
        done = kicad_program.run(kicad_cli, "pcb", "export", *what, "-o", folder, show(bare))
        said += done.stdout + done.stderr
    found = {p.stem.partition("-")[2].replace("Silkscreen", "SilkS").replace("_", ".") if p.suffix == ".gbr" else p.name: p.read_text(encoding="utf-8")
             for p in out.iterdir() if p.suffix in (".gbr", ".drl")}
    if "Edge.Cuts" not in found:
        raise ValueError(f"KiCad made no Gerber files: {said.decode('utf-8', 'replace')[-300:]}")
    return copper, found


def prove(board: Path, project: Path, kicad_cli: str, editor: str) -> list[Layer]:
    """The layers of the KiCad `board` and of the EasyEDA `project` (.epro2) made of it, compared as each program makes them."""
    work = easyeda_editor._workplace()
    try:
        with ThreadPoolExecutor(1) as aside:
            theirs = aside.submit(_of_easyeda, project, work, editor)
            copper, ours = _of_kicad(board, work, kicad_cli)
            files = theirs.result()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    nothing = shapely.MultiPolygon()
    drills = {"PTH": r"[-_]PTH", "NPTH": r"NPTH", "through": r"PTH(_Through.*)?\.drl$"}  # KiCad's names and EasyEDA's
    bored = [{word: shapely.union_all([nothing, *(gerber.drilled(text) for name, text in made.items() if name.lower().endswith(".drl") and re.search(mark, name, re.I))])
              for word, mark in drills.items()} for made in (ours, files)]
    named = lambda word: next((t for n, t in files.items() if re.search(rf"_{word}\.", n)), "")  # noqa: E731
    found = []

    def add(name: str, here: BaseGeometry, there: BaseGeometry) -> None:
        found.append(Layer(name, here, there, gerber.compare(here, there, TOLERANCE)))

    inner = [n for n in copper if n not in SIDES]
    names = ("F.SilkS", "F.Paste", "F.Mask", "F.Cu", *inner, "B.Cu", "B.Mask", "B.Paste", "B.SilkS")
    pictures = {name: [gerber.picture(ours[name]), gerber.picture(named(SIDES.get(name) or f"InnerLayer{inner.index(name) + 1}"))] for name in names}
    for name in names:
        # copper in a hole through the board and the mask in one that is not plated go with the drill, and what two programs'
        # chords leave at its rim; the silkscreen is not printed where the mask is open
        away = [shapely.buffer(b["through" if name.endswith(".Cu") else "NPTH"], 0.002) for b in bored] if name.endswith((".Cu", ".Mask")) else \
            pictures[f"{name[0]}.Mask"] if name.endswith(".SilkS") else [nothing, nothing]
        add(name, *(p.difference(a) for p, a in zip(pictures[name], away)))
    add("plated holes", *(b["PTH"] for b in bored))
    add("edge, cut-outs and holes not plated", *(gerber.surface(t).difference(b["NPTH"]) for t, b in zip((ours["Edge.Cuts"], named("BoardOutlineLayer")), bored)))
    return found
