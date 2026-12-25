"""Projects of other PCB tools into EasyEDA Pro, by the importers of KiCad 11.

KiCad's command takes one board and one sheet at a time. Here the files of a project are found, all its sheets become one
project whose names reach as far as they do in the tool itself, and the parts of the board are called as on the sheets.
Then `kicad_easyeda` converts it, reads it back and compares."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import uuid
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import altium, easyeda_editor, kicad_easyeda
from .kicad_easyeda import QUOTED, plain
from .sexpr import _children

NAME = "design"  # what the project is called inside the working folder
PAIRS = {".brd": (".sch", ".dsn"), ".pcb": (".sch",), ".cpa": (".csa",), ".dip": (".dch",), ".asc": (".txt", ".sch"),  # board -> sheets beside it
         **{b: tuple(sorted(altium.SHEETS)) for b in altium.BOARDS}}
JOBS = 4
EMPTY = ('(kicad_pcb (version 20221018) (generator "easyconv") (general (thickness 1.6)) (paper "A4") '
         '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user)) (setup) (net 0 ""))\n')  # for sheets without a board


@dataclass
class Files:
    """What of a project is converted."""
    board: Path | None = None
    sheets: list[Path] = field(default_factory=list)  # those on top, in the order of the project
    altium: altium.Project | None = None


@dataclass
class Brought:
    """The project as KiCad has it."""
    board: Path
    joined: Path | None  # the sheets once more, with names that reach as far as in the tool: the netlist is taken from these
    changed: dict[str, int]


def gather(paths: Iterable[Path]) -> Files:
    """The files of the project that `paths` name: a project file, a board and its sheets, or a board whose sheets are
    found by the project file beside it or by their name."""
    paths = [Path(p) for p in paths]
    for p in paths:
        if not p.is_file():
            raise ValueError(f"{p} is not a file")
    boards = [p for p in paths if p.suffix.lower() in PAIRS]
    if len(boards) > 1:
        raise ValueError(f"one board at a time, not {', '.join(p.name for p in boards)}")
    kinds = {p.suffix.lower() for p in paths}
    if kinds == {".prjpcb"}:
        found = altium.Project.read(paths[0])
        if len(found.boards) > 1:
            raise ValueError(f"{paths[0].name} holds {len(found.boards)} boards: name one of {', '.join(p.name for p in found.boards)}")
        if not found.boards and not found.rows:
            raise ValueError(f"{paths[0].name} names no board and no sheet that is there: name the files themselves")
        return Files(*found.boards or [None], found.tops, found)
    if boards and len(paths) == 1:
        board = boards[0]
        if board.suffix.lower() in altium.BOARDS:
            for path in sorted(p for p in board.parent.iterdir() if p.suffix.lower() == ".prjpcb"):
                if board in (found := altium.Project.read(path)).boards:
                    return Files(board, found.tops, found)
        paths += [p for p in sorted(board.parent.iterdir()) if p.stem.lower() == board.stem.lower()
                  and p.suffix.lower() in PAIRS[board.suffix.lower()]][:1]
    if kinds <= altium.BOARDS | altium.SHEETS:
        found = altium.Project(paths)
        return Files(*boards or [None], found.tops, found)
    return Files(*boards or [None], [p for p in paths if p not in boards])


def bring(files: Files, work: Path, kicad_cli: str) -> Brought:
    """The project in KiCad's form in `work`."""
    windows = kicad_cli.lower().endswith(".exe")

    def run(source: Path, *args: str, out: Path) -> None:
        show = easyeda_editor._windows if windows else str
        target = show(out.parent) + ("\\" if windows else "/") + out.name  # it is not there yet
        done = subprocess.run([kicad_cli, *args, show(source), "-o", target], capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
        if done.returncode:
            said = (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r", "").strip()
            raise ValueError(f"KiCad does not take {source.name}: {said[-600:]}")

    def sheet(nth: int) -> Path:
        """One sheet on top with those below it, in a folder of its own: the importer writes its libraries beside them."""
        folder = work / f"sheet {nth}"
        folder.mkdir()
        run(files.sheets[nth], "sch", "import", out=folder / f"{NAME}.kicad_sch")
        return folder

    changed: Counter[str] = Counter()
    board, project = work / f"{NAME}.kicad_pcb", work / f"{NAME}.kicad_pro"
    with ThreadPoolExecutor(JOBS) as pool:
        first = pool.submit(run, files.board, "import", out=project.with_suffix("")) if files.board else None
        folders = list(pool.map(sheet, range(len(files.sheets))))
        if first:
            first.result()
    settings = json.loads(project.read_text(encoding="utf-8")) if project.is_file() else {}
    twin, tops = work / "joined", []
    twin.mkdir()
    ports, labels = files.altium.reach() if files.altium else (False, False)
    for nth, folder in enumerate(folders):
        mine = {p.relative_to(folder).as_posix(): f"{nth + 1} {p.name}" if len(folders) > 1 else p.name for p in folder.glob("**/*.kicad_sch")}
        mine[f"{NAME}.kicad_sch"] = f"{NAME} {nth + 1}.kicad_sch" if nth else f"{NAME}.kicad_sch"
        for old, new in mine.items():
            text = re.sub(r'(\(property "Sheet ?file" ")((?:[^"\\]|\\.)*)"', lambda m: f'{m[1]}{mine.get(m[2], m[2])}"',
                          (folder / old).read_text(encoding="utf-8"))
            (work / new).write_text(text, encoding="utf-8")
            on_top = old == f"{NAME}.kicad_sch"
            (twin / new).write_text(reaching(text, ports or on_top, labels) if files.altium else text, encoding="utf-8")
            if on_top:
                ident = re.search(r'\(uuid "([0-9a-f-]{36})"\)', text)
                tops.append({"filename": new, "name": files.sheets[nth].stem, "uuid": ident[1] if ident else ""})
        shutil.rmtree(folder)
    if tops:
        settings.setdefault("schematic", {})["top_level_sheets"] = tops
    for folder in (work, twin):
        (folder / project.name).write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    if files.board and files.altium:
        text, n = designated(board.read_text(encoding="utf-8"), files.altium.designators())
        if n:
            board.write_text(text, encoding="utf-8")
            changed["parts with another text on the board than on the sheets: they have the designator of the sheets, the text is kept"] = n
    if not files.board:
        board.write_text(EMPTY, encoding="utf-8")
        changed["the sheets alone: no board is given, the one in the project is empty"] = 1
    if not tops:
        changed["the board alone: no sheets are given, the project has no schematic"] = 1
    return Brought(board, twin / f"{NAME}.kicad_sch" if tops else None, dict(changed))


def reaching(sheet: str, ports: bool, labels: bool) -> str:
    """A sheet of Altium for KiCad's netlist: ports and net labels that join all sheets are global labels, and so is a
    net label called like a power port of its sheet. A power port without a name is gone: KiCad would name the net so."""
    pieces = [(name, a, b, sheet[a:b]) for name, a, b in _children(sheet)]
    library = next((piece for name, *_, piece in pieces if name == "lib_symbols"), "")
    power = {m[1] for name, a, b in _children(library or "()") if name == "symbol" and re.search(r"\(power\b", library[a:b])
             if (m := re.match(rf"\(symbol\s+{QUOTED}", library[a:b]))}
    supplies = {a: value[1] for name, a, _, piece in pieces if name == "symbol" and (kind := re.search(rf"\(lib_id\s+{QUOTED}", piece))
                and kind[1] in power and (value := re.search(rf'\(property "Value"\s+{QUOTED}', piece))}
    out, cursor = [], 0
    for name, a, b, piece in pieces:
        text = re.match(rf"\((?:hierarchical_)?label\s+{QUOTED}", piece)
        if name == "hierarchical_label" and ports:
            piece = piece.replace("(hierarchical_label", "(global_label", 1)
        elif name == "label" and text and text[1].strip() and (labels or text[1] in supplies.values()):
            piece = f'(global_label "{text[1]}" (shape passive){piece[text.end():]}'
        elif supplies.get(a) == "":
            piece = ""
        else:
            continue
        out += [sheet[cursor:a], piece]
        cursor = b
    return "".join(out) + sheet[cursor:]


def designated(board: str, names: dict[str, str]) -> tuple[str, int]:
    """The board with every part called as on the sheets, and how many had another text there. That text stays where it was."""
    parts = []
    for name, a, b in _children(board):
        if name == "footprint":
            path = re.search(r'\(path "[^"]*?([0-9a-f-]{36})"\)', board[a:b])
            ref = next(((a + c, a + d, m[1]) for what, c, d in _children(board[a:b]) if what == "property"
                        and (m := re.match(rf'\(property "Reference"\s+{QUOTED}', board[a + c:a + d]))), None)
            if ref:
                parts.append((names.get(path[1], "") if path else "", *ref))
    wanted, shown = Counter(p[0] for p in parts), {p[3] for p in parts}
    out, cursor, n = [], 0, 0
    for name, a, b, old in parts:
        if not name or name == plain(old) or wanted[name] > 1 or name in shown:
            continue
        piece = board[a:b]
        named = re.sub(rf'(\(property "Reference"\s+){QUOTED}', lambda m: m[1] + json.dumps(name, ensure_ascii=False), piece, count=1)
        if "(hide yes)" not in piece:
            layer = re.search(rf"\(layer {QUOTED}\)", named)
            assert layer is not None
            named = named.replace(layer[0], layer[0] + " (hide yes)", 1) + "\n" + re.sub(
                r'\(uuid "[^"]*"\)', f'(uuid "{uuid.uuid4()}")', piece.replace('(property "Reference"', "(fp_text user", 1))
        out += [board[cursor:a], named]
        cursor, n = b, n + 1
    return "".join(out) + board[cursor:], n


def convert(paths: Iterable[Path], out: Path, editor: str, *, title: str | None = None, kicad_cli: str | None = None) -> dict[str, Any]:
    """Write the project the files make at `out` and return the report, as `kicad_easyeda.convert` does."""
    files, kicad = gather(paths), kicad_easyeda._local(kicad_cli) if kicad_cli else kicad_easyeda._kicad(11)
    with tempfile.TemporaryDirectory() as folder:
        brought = bring(files, Path(folder), kicad)
        report = kicad_easyeda.convert(brought.board, out, editor, title=title, kicad_cli=kicad, joined=brought.joined,
                                       alone=brought.joined is None)
    report["changed"] = [f"{n} x {what}" if n > 1 else what for what, n in brought.changed.items()] + report["changed"]
    report["source"] = {"board": files.board and files.board.name, "sheets": [p.name for p in files.sheets]}
    if files.altium and files.altium.missing:
        report["source"]["named_in_the_project_but_not_there"] = files.altium.missing
    return report
