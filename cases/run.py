"""The acceptance cases: each runs the command as a user would and compares its answer with what the case has to give.

    python cases/run.py                    all cases
    python cases/run.py altium broken      some of them
    python cases/run.py --projects         the public projects of projects.json, fetched at their pinned commits
    python cases/run.py --projects PADS    those of one tool, or some by their names
    python cases/run.py --projects --own   the same, and beside each what the editor's own import makes of it

What is written goes to cases/out. Exit code 0: everything is as it has to be."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from easyeda_conv import easyeda_editor, easyeda_pro, kicad_easyeda, kicad_program

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OWN = {"KiCad": "kicad", "Altium": "altium", "Eagle": "eagle"}  # what the editor's importers are called


def command(*args: Any) -> tuple[int, str]:
    """The exit code and the words of `easyeda-conv ...`."""
    done = subprocess.run([sys.executable, "-m", "easyeda_conv.cli", *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
    return done.returncode, (done.stdout + done.stderr).strip()


def shown(*args: Any) -> tuple[int, str]:
    print("$ easyeda-conv", *(os.path.relpath(a, HERE) if isinstance(a, Path) else a for a in args), flush=True)
    code, said = command(*args)
    print("  " + said.replace("\n", "\n  ") + f"\n  exit {code}", flush=True)
    return code, said


def report(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def converted(source: str, out: str, errors: int | None = None) -> str:
    """What is wrong with a conversion that has to succeed; nothing if all is well."""
    target, facts = OUT / out, OUT / f"{Path(out).stem}.json"
    if target.suffix == ".eprj3":  # a folder of files, which has to be new or empty
        shutil.rmtree(target.parent, ignore_errors=True)
    code, _ = shown(HERE / source, "--out", target, "--report", facts)
    if code:
        return f"exit {code}, not 0"
    made = report(facts)
    if off := [layer["layer"] for layer in made["proof"] if not layer["same"]]:
        return f"layers that differ: {off}"
    if errors is not None and (found := made["editor"]["drc_errors"]) != errors:
        return f"{found} DRC errors, not {errors}"
    return ""


def kicad() -> str:
    """KiCad, sheets and a board of 4 layers -> .eprj3: every layer the same, no DRC error"""
    return converted("kicad-mikoto/mikoto.kicad_pcb", "mikoto/mikoto.eprj3", 0)


def altium() -> str:
    """Altium project -> .eprj3: sheets and board together, every layer the same, no DRC error"""
    return converted("altium-pdb/PDB_V1.0_Core.PrjPcb", "pdb/pdb.eprj3", 0)


def eagle() -> str:
    """Eagle, 4 layers -> .epro2: every layer the same"""
    return converted("eagle-prudaq/daq-beaglebone.brd", "prudaq.epro2")


def odb() -> str:
    """ODB++ written by Altium Designer, 4 layers, blind and buried vias -> .eprj2: every layer the same, no DRC error"""
    return converted("odb-wolv/odb.zip", "wolv.eprj2", 0)


def broken() -> str:
    """A file cut off in the middle: exit 2, a message, and no file written"""
    whole, cut, out = HERE / "eagle-prudaq/daq-beaglebone.brd", OUT / "broken/cut.brd", OUT / "broken.epro2"
    cut.parent.mkdir(exist_ok=True)
    cut.write_bytes(whole.read_bytes()[:whole.stat().st_size // 2])
    out.unlink(missing_ok=True)
    code, said = shown(cut, "--out", out)
    return f"exit {code}, not 2" if code != 2 else "a file was written" if out.exists() else "" if said else "no message"


def moved() -> str:
    """One track of a finished project moved by 0.1 mm: --check has to name the layer, exit 3"""
    good, bad = OUT / "prudaq.epro2", OUT / "prudaq-moved.epro2"
    if not good.is_file() and (wrong := eagle()):
        return wrong
    lines = easyeda_pro.stream(good).split("\n")
    for i, line in enumerate(lines):
        head, _, fields = line.rstrip("|").partition("||")
        track = json.loads(fields) if '"type":"LINE"' in head and fields else {}
        if track.get("layerId") == 1 and track.get("netName") and math.dist((track["startX"], track["startY"]), (track["endX"], track["endY"])) > 100:
            break
    side = "startY" if abs(track["startX"] - track["endX"]) > abs(track["startY"] - track["endY"]) else "startX"
    for key in (side, side.replace("start", "end")):
        track[key] += 0.1 / 0.0254  # mil
    lines[i] = f"{head}||{json.dumps(track, ensure_ascii=False)}|"
    easyeda_pro.pack(bad, "prudaq", "\n".join(lines))
    code, said = shown(HERE / "eagle-prudaq/daq-beaglebone.brd", "--check", bad)
    return f"exit {code}, not 3" if code != 3 else "" if "F.Cu DIFFERS" in said and "tracks: 1 missing" in said else "the layer or the track is not named"


def imported() -> str:
    """The editor's own import of KiCad's demo ecc83-pp: --check has to find its supply joined with GND on the sheet, exit 3"""
    demo = Path(kicad_program.find()).parent.parent / "share/kicad/demos/ecc83/ecc83-pp.kicad_pcb"
    if not demo.is_file():
        print("  left out: this KiCad was installed without its demos")
        return ""
    own_import("KiCad", [demo.with_suffix(s) for s in (".kicad_pcb", ".kicad_sch", ".kicad_pro")], OUT / "ecc83-own.epro2")
    code, said = shown(demo, "--check", OUT / "ecc83-own.epro2")
    return f"exit {code}, not 3" if code != 3 else "" if "sheets: 3 pins differ" in said and "'GND' here" in said else "the short is not named"


def back() -> str:
    """The project of the first case back into KiCad: read back and compared, exit 0"""
    made = OUT / "mikoto/mikoto.eprj3"
    if not made.is_file() and (wrong := kicad()):
        return wrong
    folder = OUT / "back"
    shutil.rmtree(folder, ignore_errors=True)
    code, _ = shown(made, "--out", folder)
    return f"exit {code}, not 0" if code else "" if any(folder.rglob("*.kicad_pcb")) else "no board was written"


CASES: dict[str, Callable[[], str]] = {f.__name__: f for f in (kicad, altium, eagle, odb, broken, moved, imported, back)}


def own_import(tool: str, files: list[Path], out: Path) -> None:
    """The project the editor's own importer makes of the files with the settings its menu starts with."""
    editor, node, work = easyeda_editor.find(), easyeda_editor.node(), easyeda_editor._workplace()
    try:
        base = Path(os.path.commonpath([f.parent for f in files]))
        with zipfile.ZipFile(work / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for file in files:
                archive.write(file, file.relative_to(base))
        params = work / "params.json"
        params.write_text(json.dumps({
            "decodingOptions": {"decodingType": OWN[tool], "decodingFilePath": str(work / "source.zip"),
                                "decoderOptions": {"borderSource": "keepout", "DeviceNameSource": "design-item-id"}},
            "encodingOptions": {"encodingType": "easyeda-pro-2", "savingDirPath": str(work), "savingFileName": "made.epro2",
                                "encoderOptions": {"useDefaultStyle": True, "viaSolderExpansion": "cover", "associate3D": True}}}), encoding="utf-8")
        done = subprocess.run([node, "--max-old-space-size=6144", str(kicad_easyeda._importer(kicad_program.local(editor))), "--cmd", "conversion",
                               "--params-path", str(params)], cwd=work, capture_output=True, stdin=subprocess.DEVNULL, timeout=900)
        if not (work / "made.epro2").is_file():
            raise ValueError("the editor's importer made no project: " + (done.stdout + done.stderr).decode("utf-8", "replace")[-200:])
        shutil.copyfile(work / "made.epro2", out)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def alone(project: dict[str, Any], folder: Path) -> list[Path]:
    """The files of the board that is converted: a folder may hold others, and the editor's importer takes all it is given."""
    first, names = Path(project["convert"][0]), list(project["files"])
    if first.suffix.lower() == ".prjpcb":
        said = (folder / first).read_text(encoding="utf-8", errors="replace")
        names = [n for n in names if n in project["convert"] or Path(n).name in said]
    elif first.suffix.lower() == ".brd":
        names = [n for n in names if Path(n).with_suffix("") == first.with_suffix("")]
    return [folder / n for n in names]


def fetched(project: dict[str, Any]) -> Path:
    """The project's files under cases/out, each as its checksum says."""
    folder = OUT / "projects" / project["name"]
    for path, checksum in project["files"].items():
        file = folder / path
        if not file.is_file():
            file.parent.mkdir(parents=True, exist_ok=True)
            address = f"https://raw.githubusercontent.com/{project['repo']}/{project['commit']}/{urllib.parse.quote(path)}"
            with urllib.request.urlopen(address, timeout=120) as answer:
                file.write_bytes(answer.read())
        if hashlib.sha256(file.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"{file} is not the file whose checksum is on the list")
    return folder


def tried(project: dict[str, Any], own: bool) -> dict[str, Any]:
    """One public project: converted, proven and checked, and what the editor's own import makes of it."""
    began, found = time.monotonic(), {k: project[k] for k in ("name", "tool", "by", "repo", "commit", "license") if k in project}
    try:
        folder = fetched(project)
        sources = [folder / path for path in project["convert"]]
        facts, out = OUT / "projects" / f"{project['name']}.json", OUT / "projects" / f"{project['name']}.eprj2"
        facts.unlink(missing_ok=True)
        code, said = command(*sources, "--out", out, "--report", facts)
        found |= {"exit": code, "seconds": round(time.monotonic() - began)}
        if not facts.is_file():
            return found | {"said": said[-400:]}
        made = report(facts)
        proof = made.get("proof", [])  # none for sheets alone, or a board without an outline
        found |= {"layers": len(proof), "differ": [x["layer"] for x in proof if not x["same"]], "compared": made["compared"],
                  "drc": made["editor"]["drc_errors"], "open_only_here": made["editor"]["OPEN_ONLY_HERE"],
                  "open_in_the_source_too": len(made["editor"]["open_in_the_source_too"]), "source": made["editor"].get("kicad_finds_in_the_source", {})}
        if own and project["tool"] in OWN:
            theirs, seen = out.with_name(f"{project['name']}-own.epro2"), out.with_name(f"{project['name']}-own.json")
            seen.unlink(missing_ok=True)
            try:
                own_import(project["tool"], alone(project, folder), theirs)
                code, said = command(*sources, "--check", theirs, "--report", seen)
                made = report(seen) if seen.is_file() else {"proof": [], "differs": [said[-400:]]}
                found["own"] = {"exit": code, "layers": len(made["proof"]), "differ": [x["layer"] for x in made["proof"] if not x["same"]],
                                "differs": made["differs"]}
            except (ValueError, subprocess.TimeoutExpired) as error:
                found["own"] = {"exit": 2, "layers": 0, "differ": [], "differs": [str(error)[:400]]}
    except Exception as error:  # noqa: BLE001 - one project that fails must not hide the others
        found |= {"exit": -1, "said": f"{type(error).__name__}: {error}"[:400]}
    return found


def projects(names: list[str], own: bool, jobs: int) -> bool:
    """All public projects, a line for each, and the table of the results."""
    listed = [p for p in json.loads((HERE / "projects.json").read_text(encoding="utf-8")) if not names or p["name"] in names or p["tool"] in names]
    (OUT / "projects").mkdir(parents=True, exist_ok=True)
    found = []
    with ThreadPoolExecutor(jobs) as pool:
        for one in pool.map(lambda p: tried(p, own), listed):
            found.append(one)
            print(one["name"], f"exit {one['exit']}", one.get("said") or f"{one['layers'] - len(one['differ'])} of {one['layers']} layers, {one['drc']} DRC errors",
                  f"| own import: {_own(one)}" if "own" in one else "", flush=True)
            (OUT / "projects.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")  # each time: the run takes hours
            (OUT / "projects.md").write_text(summary(found) + "\n" + table(found), encoding="utf-8")
    good = sum(one["exit"] == 0 for one in found)
    print(f"{good} of {len(found)} projects converted, every layer compared is the same; the table: {OUT / 'projects.md'}")
    return good == len(found)


def _own(one: dict[str, Any]) -> str:
    own = one["own"]
    if not own["layers"]:
        return "no project"
    pins = next((line.split()[1] for line in own["differs"] if line.startswith("sheets:")), "0")
    return f"{own['layers'] - len(own['differ'])}/{own['layers']}, {pins} pins"


def _source(one: dict[str, Any]) -> str:
    """What KiCad finds of such errors in the source; it stops counting at 199 or 499."""
    found = one.get("source") or {}
    said = [f"{kind} {n}{'+' if n in (199, 499) else ''}" for kind, n in found.items()] if isinstance(found, dict) else found
    return ", ".join([*said, *([f"{n} nets open"] if (n := one.get("open_in_the_source_too")) else [])])


def _rows(head: list[str], rows: list[list[str]]) -> str:
    return "\n".join("| " + " | ".join(row) + " |" for row in (head, ["---"] * len(head), *rows)) + "\n"


def summary(found: list[dict[str, Any]]) -> str:
    """The results of each format in a row, and of all together."""
    own = any("own" in one for one in found)
    head = ["来源 / from", "工程 / projects", "已转换 / converted", "每层一致，在可比的工程中 / every layer the same, of those with layers to compare", "有网络仅迁移后断开 / with a net open only here"] + (
        ["自带导入：全部一致 / own import: nothing differs"] if own else [])

    def row(name: str, those: list[dict[str, Any]]) -> list[str]:
        made = [one for one in those if "layers" in one]
        theirs = [one["own"] for one in those if "own" in one]
        held = [one for one in made if one["layers"]]
        return [name, str(len(those)), str(len(made)), f"{sum(not one['differ'] for one in held)}/{len(held)}" if held else "–", str(sum(bool(one["open_only_here"]) for one in made))] + (
            [f"{sum(not o['exit'] for o in theirs)}/{len(theirs)}" if theirs else "–"] if own else [])
    return _rows(head, [*(row(tool, [one for one in found if one["tool"] == tool]) for tool in dict.fromkeys(one["tool"] for one in found)), row("合计 / all", found)])


def table(found: list[dict[str, Any]]) -> str:
    """The results as Markdown."""
    own = any("own" in one for one in found)
    head = ["工程 / project", "来源 / from", "Gerber 层一致 / layers the same", "仅迁移后断开 / open only here", "DRC", "KiCad 在源工程中发现 / KiCad finds in the source"] + \
        (["自带导入：层一致，错误引脚 / own import: layers, pins on a wrong net"] if own else [])
    rows = [[f"[{one['repo']}](https://github.com/{one['repo']}/tree/{one['commit']}) `{one['name']}`", " · ".join(filter(None, (one["tool"], one.get("by")))),
             (f"{one['layers'] - len(one['differ'])}/{one['layers']}" if one["layers"] else "没有可比的层 / no layers to compare") if "layers" in one else "✗ " + textwrap.shorten(one["said"].removeprefix("ERROR: ").replace("|", "/"), 120, placeholder=" …"),
             str(len(one["open_only_here"])) if "layers" in one else "", str(one.get("drc", "")), _source(one)] + ([_own(one) if "own" in one else ""] if own else []) for one in found]
    return _rows(head, rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help=f"some of: {', '.join(CASES)}; with --projects, names of projects.json")
    parser.add_argument("--projects", action="store_true", help="the public projects instead of the cases")
    parser.add_argument("--own", action="store_true", help="with --projects: also check what the editor's own import makes")
    parser.add_argument("--jobs", type=int, default=2, help="with --projects: how many at a time (default 2)")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")  # into a pipe Windows writes the letters of its own language alone
    OUT.mkdir(exist_ok=True)
    if args.projects:
        return 0 if projects(args.names, args.own, args.jobs) else 1
    if unknown := set(args.names) - set(CASES):
        parser.error(f"no such case: {', '.join(sorted(unknown))}")
    results = {}
    for name in args.names or CASES:
        print(f"\n== {name}: {CASES[name].__doc__}", flush=True)
        results[name] = CASES[name]()
        print(f"  {'PASS' if not results[name] else 'FAIL: ' + results[name]}", flush=True)
    print("\n" + "\n".join(f"{'PASS' if not wrong else 'FAIL'}  {name}  {wrong}".rstrip() for name, wrong in results.items()))
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
