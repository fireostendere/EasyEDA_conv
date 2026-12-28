"""Projects of other PCB tools as EasyEDA Pro projects, sheets and board together, and EasyEDA Pro projects as KiCad's.

What is written is read back and compared with the source: if a net, a pad, a track or anything else counted differs, no
file is written. Then EasyEDA's own Gerber files are compared with KiCad's of the source, layer by layer.

  easyeda-conv board.PcbDoc --out project.eprj2 --report report.html
  easyeda-conv board.PcbDoc --check project.eprj2     compare a project that is there, whoever converted it
  easyeda-conv doctor        what the conversions need, and what of it is here"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from . import __version__, diptrace_easyeda, easyeda_editor, easyeda_kicad, foreign, kicad_11, kicad_easyeda, kicad_program, odb, report

EASYEDA = {".eprj3", ".eprj2", ".epro2", ".eprj", ".epro"}
KICAD = {".kicad_pcb", ".kicad_pro", ".kicad_sch"}
DIPTRACE = {".dipxml", ".dchxml"}
DIFFERS = 3  # the exit code when a project is there, but a layer of its Gerber files, a net or an object is not the source's


def convert(paths: Iterable[Path], out: Path, *, title: str | None = None, editor: str | None = None, kicad_cli: str | None = None,
            proven: bool = True, check: bool = False) -> dict[str, Any]:
    """Convert a project by what its files are, and return the report. Raises ValueError, and writes nothing, when the project
    read back is not the source's. To `check`, compare the EasyEDA project that is at `out` with its source, whoever made it."""
    paths = [Path(p) for p in paths]
    kinds = {p.suffix.partition("#")[0].lower() for p in paths}  # project.eprj2#Board names one of several boards
    kicad, easyeda = kicad_cli, editor
    if check and kinds <= EASYEDA | DIPTRACE:
        raise ValueError("a project is checked against files that KiCad reads")
    if check and not out.is_file():
        raise ValueError(f"{out} is not a file")
    if kinds <= EASYEDA:
        if len(paths) > 1:
            raise ValueError("one EasyEDA project at a time")
        kicad = kicad or kicad_program.find()
        made = easyeda_kicad.convert(paths[0], out, kicad_cli=kicad)
    elif kinds <= DIPTRACE:
        if len(kinds) != 2 or len(paths) != 2:
            raise ValueError("DipTrace's XML goes in pairs: the board (.dipxml) and its schematic (.dchxml)")
        board, sheets = sorted(paths, key=lambda p: p.suffix.lower() == ".dchxml")
        if out.suffix.lower() != ".epro2":
            easyeda = easyeda or easyeda_editor.find()
        made = diptrace_easyeda.convert(board, sheets, out, title=title, editor=easyeda)
    else:
        if kinds & KICAD:
            boards = {p.with_suffix(".kicad_pcb") for p in paths}
            if len(boards) > 1 or not kinds <= KICAD:
                raise ValueError("one project at a time: KiCad's sheets and board have one name")
            board = boards.pop()
            if not board.is_file():
                raise ValueError(f"{board} is not there: a KiCad project is converted with its board")
            easyeda = easyeda or easyeda_editor.find()
            kicad = kicad or kicad_program.find(11 if kicad_11.version(board.read_text(encoding="utf-8")) > kicad_11.KICAD_10 else 0)
            made = kicad_easyeda.check(board, out, easyeda, kicad_cli=kicad, proven=proven) if check else \
                kicad_easyeda.convert(board, out, easyeda, title=title, kicad_cli=kicad, proven=proven)
        else:
            if gone := [p for p in paths if not p.exists()]:
                raise ValueError(f"{gone[0]} is not there")
            easyeda = easyeda or easyeda_editor.find()
            kicad = kicad or kicad_program.find(0 if odb.is_job(paths[0]) else 11)
            made = foreign.convert(paths, out, easyeda, title=title, kicad_cli=kicad, proven=proven, check=check)
    if only := (made.get("editor") or made.get("kicad_check") or {}).get("OPEN_ONLY_HERE"):
        made["differs"] = [*made.get("differs", ()), f"connections: joined in the source, open here by the DRC: {', '.join(only)}"]
    programs = [f"easyeda-conv {__version__}", *([f"KiCad {kicad_program.version(kicad_program.local(kicad))}"] if kicad else []),
                *([f"EasyEDA Pro {easyeda_editor.version(kicad_program.local(easyeda))}"] if easyeda else [])]
    return {"title": title or out.stem, "source": {"files": [p.name for p in paths]}, **made, "made_with": programs}


def doctor() -> int:
    """Say what the conversions need and what of it is here."""
    def answers() -> str:
        work = easyeda_editor._workplace()
        try:
            with easyeda_editor.Session(easyeda_editor.find(), work):
                return "a hidden window opens"
        finally:
            shutil.rmtree(work, ignore_errors=True)

    wants: list[tuple[str, Callable[[], str]]] = [
        ("KiCad, for its own projects", kicad_program.find), ("KiCad 11, for the projects of other tools", lambda: kicad_program.find(11)),
        ("Node.js, for EasyEDA's importers", easyeda_editor.node), ("EasyEDA Pro 4", easyeda_editor.find), ("EasyEDA Pro answers", answers)]
    missing = 0
    for what, look in wants:
        try:
            print(f"ok       {what}: {look()}")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            missing += 1
            print(f"missing  {what}: {error}")
    return 2 if missing else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # into a file or a pipe Windows writes the letters of its own language alone
            stream.reconfigure(errors="replace")
    if argv == ["doctor"]:
        return doctor()
    parser = argparse.ArgumentParser(prog="easyeda-conv", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", type=Path, nargs="+", help="the project's file, or its board and sheets; one of them is enough where the "
                        "others lie beside it under the same name")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--check", type=Path, metavar="PROJECT", help="write no project, compare this one (.epro2, .eprj2 or .eprj3) with its source")
    what.add_argument("--out", type=Path, help="what to write: .epro2 (an archive to import), .eprj2 or .eprj3 (with the "
                        "copper poured, and checked by the editor); for an EasyEDA project, the new folder of the KiCad project")
    parser.add_argument("--title", help="the project's name (default: the name of --out)")
    parser.add_argument("--report", type=Path, action="append", default=[], help="write what was compared and changed: .html with pictures, or .json")
    parser.add_argument("--lang", choices=("en", "zh"), default="en", help="the language of the .html report: en (default), or zh with the English beside it")
    parser.add_argument("--no-proof", action="store_true", help="leave out the comparison of the Gerber files, which opens the editor's hidden window")
    parser.add_argument("--editor", help="path of easyeda-pro or lceda-pro (default: on PATH, then where it is usually installed)")
    parser.add_argument("--kicad-cli", help="path of kicad-cli (default: on PATH, then the newest that fits)")
    args = parser.parse_args(argv)
    try:
        if odd := [p for p in args.report if p.suffix.lower() not in (".html", ".json")]:
            raise ValueError(f"--report must end in .html or .json: {odd[0]}")
        for file in filter(None, (args.out, *args.report)):  # now: what cannot be made is not to be found out after the conversion
            file.parent.mkdir(parents=True, exist_ok=True)
        made = convert(args.files, args.out or args.check, title=args.title, editor=args.editor, kicad_cli=args.kicad_cli, proven=not args.no_proof,
                       check=bool(args.check))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    for file in args.report:
        file.write_text(report.page(made, args.lang) if file.suffix.lower() == ".html" else
                        json.dumps(made, ensure_ascii=False, indent=1, default=lambda layer: layer.facts()) + "\n", encoding="utf-8")
    print("\n".join(report.lines(made)))
    return DIFFERS if made.get("differs") or any(not layer.off.same for layer in made.get("proof") or ()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
