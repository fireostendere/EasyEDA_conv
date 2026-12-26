"""Projects of other PCB tools into EasyEDA Pro, by the importers of KiCad 11.

KiCad's command takes one board and one sheet at a time. Here the files of a project are found, all its sheets become one
project whose names reach as far as they do in the tool itself, and the parts of the board are called as on the sheets.
Then `kicad_easyeda` converts it, reads it back and compares."""

from __future__ import annotations

import html
import json
import re
import shutil
import tempfile
import uuid
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from . import altium, eagle, easyeda_editor, kicad_easyeda, kicad_program, odb, odb_kicad
from .diptrace_easyeda import GRID
from .kicad_easyeda import NEAR, QUOTED, Tips, pin_tips, plain
from .sexpr import _children, parse

NAME = "design"  # what the project is called inside the working folder
BESIDE = {".brd": (".sch", ".dsn"), ".sch": (".brd", ".pcb"), ".pcb": (".sch",), ".cpa": (".csa",), ".csa": (".cpa",), ".dip": (".dch",),
          ".dch": (".dip",), ".asc": (".txt",)}  # one half of a project -> what the other may be called
JOBS = 4
USUAL = 0.2  # mm: the clearance of a net class in a new project of KiCad
LIMITS = {"min_copper_edge_clearance": (0.5, "copper and the board's edge"), "min_hole_to_hole": (0.25, "one hole and another"),
          "min_hole_clearance": (0.25, "a hole and copper")}  # more numbers of such a project, in mm, and what they are kept between
EMPTY = ('(kicad_pcb (version 20221018) (generator "easyconv") (general (thickness 1.6)) (paper "A4") '
         '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user)) (setup) (net 0 ""))\n')  # for sheets without a board


@dataclass
class Files:
    """What of a project is converted."""
    paths: list[Path]  # KiCad tells itself which is the board and which the sheet
    altium: altium.Project | None = None  # of Altium: its one board, if any, and the sheets on top
    job: odb.Job | None = None  # of any tool: what it wrote for the factory


@dataclass
class Brought:
    """The project as KiCad has it."""
    board: Path
    joined: Path | None  # the sheets once more, with names that reach as far as in the tool: the netlist is taken from these
    changed: dict[str, int]


def gather(paths: Iterable[Path]) -> Files:
    """The files of the project that `paths` name: a project file, a board and its sheets, or one of them, whose other
    half is found by the project file beside it or by its name."""
    paths = [Path(p) for p in paths]
    if len(paths) == 1 and odb.is_job(paths[0]):
        return Files(paths, job=odb.read(paths[0]))
    for p in paths:
        if not p.is_file():
            raise ValueError(f"{p} is not a file")
    kinds = {p.suffix.lower() for p in paths}
    if not kinds <= altium.BOARDS | altium.SHEETS | {".prjpcb"}:
        if len(paths) == 1:
            paths += [p for p in sorted(paths[0].parent.iterdir()) if p.stem.lower() == paths[0].stem.lower()
                      and p.suffix.lower() in BESIDE.get(paths[0].suffix.lower(), ())][:1]
        return Files(paths)
    if kinds == {".prjpcb"}:
        found = altium.Project.read(paths[0])
        if not found.boards and not found.rows:
            raise ValueError(f"{paths[0].name} names no board and no sheet that is there: name the files themselves")
    elif len(paths) == 1 and kinds <= altium.BOARDS:
        projects = (altium.Project.read(p) for p in sorted(paths[0].parent.iterdir()) if p.suffix.lower() == ".prjpcb")
        if found := next((p for p in projects if paths[0] in p.boards), None):
            found.boards = paths
        else:
            found = altium.Project(paths + [p for p in sorted(paths[0].parent.iterdir()) if p.stem.lower() == paths[0].stem.lower()
                                            and p.suffix.lower() in altium.SHEETS])
    else:
        found = altium.Project(paths)
    if len(found.boards) > 1:
        raise ValueError(f"one board at a time: name one of {', '.join(p.name for p in found.boards)}")
    return Files([*found.boards, *found.tops], found)


def symbols(sheet: Path) -> list[Path]:
    """What a sheet of LTspice or gEDA is drawn with, beside it, and the sheets it may hold: other tools keep the symbols in
    the sheet itself."""
    if sheet.suffix.lower() == ".asc":
        return [*sheet.parent.glob("*.asy")]
    with sheet.open("rb") as file:
        geda = sheet.suffix.lower() == ".sch" and re.match(rb"v \d{8} ", file.read(11))
    return [p for shape in ("**/*.sym", "gafrc", "gschemrc", "*.sch") for p in sheet.parent.glob(shape)] if geda else []


def bring(files: Files, work: Path, kicad_cli: str) -> Brought:
    """The project in KiCad's form in `work`."""
    windows = kicad_cli.lower().endswith(".exe")
    changed: Counter[str] = Counter()
    board, project = work / f"{NAME}.kicad_pcb", work / f"{NAME}.kicad_pro"
    if files.job:
        return Brought(board, None, odb_kicad.write(files.job, board) | {"the board alone: a job for the factory has no sheets and no rules": 1})
    twin, given = work / "joined", work / "given"
    twin.mkdir()
    given.mkdir()
    for p in dict.fromkeys([*files.paths, *(files.altium.rows if files.altium else ())]):
        if (given / p.name).exists():
            raise ValueError(f"two files of the project are called {p.name}: give one of them another name")
        shutil.copyfile(p, given / p.name)  # KiCad writes rules it reads beside the source, and looks for sheets there
        for q in {*symbols(p)} - {p}:
            (at := given / q.relative_to(p.parent)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(q, at)

    def run(sources: list[Path], *args: str, out: Path) -> None:
        show = easyeda_editor._windows if windows else str
        target = show(out.parent) + ("\\" if windows else "/") + out.name  # it is not there yet
        done = kicad_program.run(kicad_cli, *args, *(show(given / p.name) for p in sources), "-o", target)
        if done.returncode:
            raise ValueError(f"KiCad does not take {', '.join(p.name for p in sources)}: {kicad_program.said(done)}")

    if files.altium:
        with ThreadPoolExecutor(JOBS) as pool:
            first = pool.submit(run, files.altium.boards, "import", out=project.with_suffix("")) if files.altium.boards else None
            folders = [work / f"sheet {nth}" for nth in range(len(files.altium.tops))]
            for folder in folders:
                folder.mkdir()  # each sheet on top has one of its own: the importer writes its libraries beside it
            list(pool.map(lambda sheet, folder: run([sheet], "sch", "import", out=folder / f"{NAME}.kicad_sch"), files.altium.tops, folders))
            if first:
                first.result()
        one_project(files.altium, folders, project, twin)
        if board.is_file():
            changed += ruled(project, altium.clearances(altium.rules(files.altium.boards[0])))
            text, n = designated(board.read_text(encoding="utf-8"), files.altium.designators())
            if n:
                board.write_text(text, encoding="utf-8")
                changed["parts with another text on the board than on the sheets: they have the designator of the sheets, the text is kept"] = n
    else:
        run(files.paths, "import", out=project.with_suffix(""))
        settings = json.loads(project.read_text(encoding="utf-8"))
        for top in (settings.get("schematic") or {}).get("top_level_sheets") or []:
            top["filename"] = PureWindowsPath(top["filename"]).name  # KiCad writes the way from the folder of the source
        project.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
        if board.is_file():
            own = next((found for p in files.paths if p.suffix.lower() == ".brd" and (found := eagle.clearances(p))), None)
            changed += ruled(project, own)
        for p in (project, *work.glob("*.kicad_sch")):
            shutil.copyfile(p, twin / p.name)
    if names := unnumbered(files.paths):
        for p in (board, *work.glob("*.kicad_sch"), *twin.glob("*.kicad_sch")):
            if p.is_file():
                p.write_text(own_names(p.read_text(encoding="utf-8"), names), encoding="utf-8")
    if not board.is_file():
        board.write_text(EMPTY, encoding="utf-8")
        changed["the sheets alone: no board is given, the one in the project is empty"] = 1
    for sheet in twin.glob("*.kicad_sch"):
        sheet.write_text(for_netlist(sheet.read_text(encoding="utf-8")), encoding="utf-8")
    for sheet in (*work.glob("*.kicad_sch"), *twin.glob("*.kicad_sch")):
        sheet.write_text(met(called(sheet.read_text(encoding="utf-8"))), encoding="utf-8")
    joined = twin / f"{NAME}.kicad_sch"
    if not joined.is_file():
        changed["the board alone: no sheets are given, the project has no schematic"] = 1
    return Brought(board, joined if joined.is_file() else None, dict(changed))


def unnumbered(paths: Iterable[Path]) -> dict[str, str]:
    """What KiCad calls the parts of Eagle whose names have no number at the end -> their own names: it adds a 0."""
    own = {json.dumps(html.unescape(name), ensure_ascii=False)[1:-1] for p in paths if p.suffix.lower() in (".brd", ".sch")
           for name in re.findall(r'<(?:element|part) name="([^"]+)"', p.read_text(encoding="utf-8", errors="replace"))}
    return {f"{name}0": name for name in own if not name[-1].isdigit() and f"{name}0" not in own}


def own_names(text: str, names: dict[str, str]) -> str:
    """A board or a sheet whose parts are called as in the source."""
    return re.sub(rf'(\((?:property "Reference"|reference)\s+){QUOTED}', lambda m: f'{m[1]}"{names.get(m[2], m[2])}"', text)


def ruled(project: Path, own: altium.Clearances | None) -> Counter[str]:
    """The clearances of the source in the project KiCad made, and null where KiCad's importer left its own usual number: the
    source says nothing then, and EasyEDA's rule stays. Returns what of them has no place there."""
    settings = json.loads(project.read_text(encoding="utf-8"))
    limits, classes = settings["board"]["design_settings"]["rules"], settings["net_settings"]["classes"]
    least = own.least if own else limits.get("min_clearance")
    if own:
        project.with_suffix(".kicad_dru").write_text(own.written(), encoding="utf-8")
        limits.update(own.limits)
    if least:  # KiCad has one number, which none of its rules goes below, and its importers leave the classes at the usual one
        limits["min_clearance"] = least
    for kind in classes:
        if kind.get("clearance") == USUAL or own and least and kind["name"] == "Default":
            kind["clearance"] = least or None
    unsaid = [] if least else ["copper and copper"]
    for key, (usual, between) in LIMITS.items():
        if limits.get(key, usual) == usual and key not in (own.limits if own else ()):
            limits[key] = None
            unsaid.append(between)
    project.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    return Counter([f"the clearance rule {name}: it speaks of more than nets and kinds of copper, EasyEDA has no such rule"
                    for name in (own.odd if own else ())] + [f"the source gives no gap between {between} for the whole board: EasyEDA's own rule stays" for between in unsaid])


def one_project(found: altium.Project, folders: list[Path], project: Path, twin: Path) -> None:
    """The sheets KiCad imported one by one, each with those below it, as one project, and once more in `twin` with names
    that reach as far as they do in Altium."""
    settings = json.loads(project.read_text(encoding="utf-8")) if project.is_file() else {}
    tops, (ports, labels) = [], found.reach()
    for nth, folder in enumerate(folders):
        mine = {p.relative_to(folder).as_posix(): f"{nth + 1} {p.name}" if len(folders) > 1 else p.name for p in folder.glob("**/*.kicad_sch")}
        mine[f"{NAME}.kicad_sch"] = f"{NAME} {nth + 1}.kicad_sch" if nth else f"{NAME}.kicad_sch"
        for old, new in mine.items():
            text = re.sub(r'(\(property "Sheet ?file" ")((?:[^"\\]|\\.)*)"', lambda m: f'{m[1]}{mine.get(m[2], m[2])}"',
                          (folder / old).read_text(encoding="utf-8"))
            on_top = old == f"{NAME}.kicad_sch"
            (project.parent / new).write_text(text, encoding="utf-8")
            (twin / new).write_text(reaching(text, ports or on_top, labels), encoding="utf-8")
            if on_top:
                ident = re.search(r'\(uuid "([0-9a-f-]{36})"\)', text)
                tops.append({"filename": new, "name": found.tops[nth].stem, "uuid": ident[1] if ident else ""})
        shutil.rmtree(folder)
    settings.setdefault("schematic", {})["top_level_sheets"] = tops
    for folder in (project.parent, twin):
        (folder / project.name).write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")


def reaching(sheet: str, ports: bool, labels: bool) -> str:
    """A sheet of Altium for KiCad's netlist: ports and net labels that join all sheets are global labels, and so is a
    net label called like a power port of its sheet. A power port without a name is gone: KiCad would name the net so."""
    pieces = [(name, a, b, sheet[a:b]) for name, a, b in _children(sheet)]
    ports_of = power(sheet)
    supplies = {a: value[1] for name, a, _, piece in pieces if name == "symbol" and (kind := re.search(rf"\(lib_id\s+{QUOTED}", piece))
                and kind[1] in ports_of and (value := re.search(rf'\(property "Value"\s+{QUOTED}', piece))}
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


def for_netlist(sheet: str) -> str:
    """A sheet whose parts KiCad's netlist has as the tool does: it takes the suffix of a sheet used several times off the names
    of the parts, and counts a power port as a part unless its name begins with #."""
    out, cursor = [], 0
    ports = power(sheet)
    for name, a, b in _children(sheet):
        piece = sheet[a:b]
        if name == "sheet":
            piece = re.sub(rf'(\(property "Reference Suffix"\s+){QUOTED}', r'\1""', piece)
        elif name == "symbol" and (kind := re.search(rf"\(lib_id\s+{QUOTED}", piece)) and kind[1] in ports:
            piece = re.sub(r'(\((?:reference|property "Reference")\s+")(?!#)', r"\1#", piece)
        else:
            continue
        out += [sheet[cursor:a], piece]
        cursor = b
    return "".join(out) + sheet[cursor:]


def called(sheet: str) -> str:
    """A sheet whose parts show the designator they have: the importer of gEDA gives it for a sheet that is not there."""
    out, cursor = [], 0
    for name, a, b in _children(sheet):
        if name == "symbol" and len(refs := set(re.findall(rf"\(reference {QUOTED}\)", sheet[a:b]))) == 1:
            ref = refs.pop()
            out += [sheet[cursor:a], re.sub(rf'(\(property "Reference"\s+){QUOTED}', lambda m: f'{m[1]}"{ref}"', sheet[a:b], count=1)]
            cursor = b
    return "".join(out) + sheet[cursor:]


def met(sheet: str) -> str:
    """A sheet whose wires end on the pins they lead to: the importer rounds both, and KiCad does not join what is apart."""
    tips = Tips(pin_tips(parse(sheet)), NEAR * GRID)
    on_pin = lambda m: f"(xy {tip[0]:.4f} {tip[1]:.4f})" if (tip := tips.beside((float(m[1]), float(m[2])))) else m[0]  # noqa: E731
    out, cursor = [], 0
    for name, a, b in _children(sheet):
        if name == "wire" and (piece := re.sub(r"\(xy (\S+) ([^\s)]+)\)", on_pin, sheet[a:b])) != sheet[a:b]:
            out += [sheet[cursor:a], piece]
            cursor = b
    return "".join(out) + sheet[cursor:]


def power(sheet: str) -> set[str]:
    """The symbols of a sheet that are power ports."""
    library = next((sheet[a:b] for name, a, b in _children(sheet) if name == "lib_symbols"), "()")
    return {m[1] for name, a, b in _children(library) if name == "symbol" and re.search(r"\(power\b", library[a:b])
            if (m := re.match(rf"\(symbol\s+{QUOTED}", library[a:b]))}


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


def convert(paths: Iterable[Path], out: Path, editor: str, *, title: str | None = None, kicad_cli: str | None = None,
            proven: bool = False, check: bool = False) -> dict[str, Any]:
    """Write the project the files make at `out` and return the report, as `kicad_easyeda.convert` does; or, to `check`, compare
    with them the project that is there."""
    files = gather(paths)
    kicad = kicad_program.local(kicad_cli) if kicad_cli else kicad_program.find(0 if files.job else 11)
    with tempfile.TemporaryDirectory() as folder:
        brought = bring(files, Path(folder), kicad)
        how: dict[str, Any] = {"kicad_cli": kicad, "joined": brought.joined, "alone": brought.joined is None, "proven": proven, "job": files.job}
        report = kicad_easyeda.check(brought.board, out, editor, **how) if check else \
            kicad_easyeda.convert(brought.board, out, editor, title=title, **how)
    if not check:
        report["changed"] = [f"{n} x {what}" if n > 1 else what for what, n in brought.changed.items()] + report["changed"]
    report["source"] = {"files": [p.name for p in files.paths]}
    if files.altium and files.altium.missing:
        report["source"]["named_in_the_project_but_not_there"] = files.altium.missing
    return report
