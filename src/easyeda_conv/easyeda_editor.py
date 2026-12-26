"""EasyEDA Pro 4 driven from its command line in a hidden window. The user's own windows are not touched."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Collection
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from . import easyeda_pro, kicad_program

NAMES = "easyeda-pro", "lceda-pro"  # the international edition and the one for mainland China
PIECE = 900_000  # letters of base64 in one call
MINE = "easyconv-"  # how the names of temporary folders begin
KINDS = ".epro2", ".eprj2", ".eprj3"  # an archive; what the editor works on: a database, or a folder of text files with its index


def find() -> str:
    """The editor: on PATH, else where it is usually installed."""
    if on_path := next(filter(None, map(shutil.which, NAMES)), None):
        return on_path
    for place in [*kicad_program.places(), Path("/opt")]:
        for name in NAMES:
            if found := next((p for p in (place / name / f"{name}.exe", place / name / name) if p.is_file()), None):
                return str(found)
    raise ValueError("EasyEDA Pro 4 (easyeda-pro or lceda-pro) is needed: install it, or give --editor")


def version(editor: str) -> str:
    try:
        return str(json.loads(Path(editor).with_name("resources").joinpath("app", "package.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "of an unknown version"


def node() -> str:
    """Node.js, which runs the importers that come with the editor: the one installed with this package, else that on PATH."""
    if (spec := find_spec("nodejs_wheel")) and spec.origin:
        own = Path(spec.origin).parent / ("node.exe" if os.name == "nt" else "bin/node")
        if own.is_file():
            return str(own)
    if not (found := shutil.which("node")):
        raise ValueError("EasyEDA's importers run under Node.js: pip install nodejs-wheel-binaries, or put `node` on PATH")
    return found


def home(out: Path) -> Path:
    """Where the drafts of `out` lie until it is kept: in its folder, or beside the folder an .eprj3 is."""
    if out.suffix.lower() not in KINDS:
        raise ValueError(f"--out must end in {', '.join(KINDS[:-1])} or {KINDS[-1]}")
    if out.suffix.lower() != ".eprj3":
        return out.parent
    if out.parent.exists() and any(out.parent.iterdir()):
        raise ValueError(f"{out.parent} is not empty: an .eprj3 project is a folder of files and wants one of its own")
    return out.absolute().parent.parent


def keep(made: Path, out: Path) -> None:
    """Put what was made in its place."""
    if out.suffix.lower() != ".eprj3":
        os.replace(made, out)
        return
    if out.parent.exists():
        out.parent.rmdir()  # empty, says `home`
    made = made.rename(made.with_name(out.name))
    os.replace(made.parent, out.absolute().parent)


def drop(made: Path | None) -> None:
    """Take a draft away, if it is still there."""
    if made is not None and made.suffix == ".eprj3":
        shutil.rmtree(made.parent, ignore_errors=True)
    elif made is not None:
        made.unlink(missing_ok=True)


def _windows(path: Path) -> str:
    if os.name == "nt":
        return str(path.resolve())
    return subprocess.run(["wslpath", "-w", str(path.resolve())], capture_output=True, text=True, check=True).stdout.strip()


def _workplace() -> Path:
    """A new directory in the Windows user's temporary files. The editor's process keeps projects it has closed open
    until it quits itself, so what cannot be deleted at the end must not lie beside the user's files. It goes here, a day later."""
    where = tempfile.gettempdir()
    if os.name != "nt":
        said = kicad_program.start("cmd.exe", "/u", "/c", "echo %TEMP%", cwd="/mnt/c").stdout.decode("utf-16-le", "replace")  # /u: a user's name in any script
        where = subprocess.run(["wslpath", "-u", said.strip()], capture_output=True, text=True, check=True).stdout.strip()
    for old in Path(where).glob(f"{MINE}*"):
        with contextlib.suppress(FileNotFoundError):  # another run at the same time has just deleted its own
            if re.fullmatch(r"[a-z0-9_]{8}", old.name[len(MINE):]) and time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
    return Path(tempfile.mkdtemp(prefix=MINE, dir=where))


class Session:
    """One hidden window, closed on the way out."""

    def __init__(self, editor: str, work: Path, project: Path | None = None) -> None:
        self.editor, self.work, self.project, self.id = editor, work, project, ""

    def cli(self, *args: str, timeout: float = 60) -> dict[str, Any]:
        done = kicad_program.start(self.editor, *args, timeout=timeout, cwd=self.work)
        text = done.stdout.decode("utf-8", "replace")
        try:
            answer = json.loads(text[text.index('{"ok"'):])
        except ValueError:
            raise ValueError(f"EasyEDA did not answer: {(text + done.stderr.decode('utf-8', 'replace'))[-400:]}") from None
        if not answer.get("ok"):
            raise ValueError(f"EasyEDA refused {args[0]}: {json.dumps(answer, ensure_ascii=False)[:600]}")
        return answer

    def __enter__(self) -> Session:
        where = ["--path", _windows(self.project)] if self.project else []
        self.id = self.cli("open", *where, "--headless", "true")["value"]["sessionId"]
        try:
            time.sleep(1)
            if self.project:
                self.wait("eda.dmt_Project.getCurrentProjectInfo()", "EasyEDA did not load the project")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_: object) -> None:
        self.cli("session", "close", "--session", self.id, "--destroy", "true")

    def js(self, code: str, seconds: int = 900) -> Any:
        """What `code` returns. The time is for a hang alone: a board of thousands of parts takes minutes to open or to pour."""
        script = self.work / f"{secrets.token_hex(6)}.js"
        script.write_text(code, encoding="utf-8")
        try:
            return self.cli("invoke", "--session", self.id, "--code-file", _windows(script), "--timeout", str(seconds * 1000),
                            timeout=seconds + 20).get("value")
        finally:
            script.unlink(missing_ok=True)

    def large(self, code: str) -> Any:
        """What `code` returns, in pieces: the editor hands over 8 MB at a time, and a board with many faults has a longer list."""
        size = self.js(f"globalThis.easyconv = JSON.stringify(await (async () => {{ {code} }})() ?? null); return globalThis.easyconv.length")
        return json.loads("".join(self.js(f"return globalThis.easyconv.slice({i}, {i + PIECE})") for i in range(0, size, PIECE)))

    def wait(self, call: str, failure: str) -> Any:
        """What `call` gives as soon as it gives anything: the editor answers before it has loaded a project."""
        until = time.monotonic() + 120
        while time.monotonic() < until:
            if found := self.js(f"return await {call} ?? null"):
                return found
            time.sleep(1)
        raise ValueError(failure)

    def first(self, listing: str) -> str:
        """Id of the project's first document of a kind."""
        return str(self.wait(f"eda.{listing}().then(all => all?.[0]?.uuid)", f"EasyEDA lists no documents by {listing}"))

    def open(self, document: str) -> None:
        self.wait(f"eda.dmt_EditorControl.openDocument({json.dumps(document)})", "EasyEDA did not open the document")
        self.js(f"return await eda.dmt_EditorControl.waitForDocumentReady({json.dumps(document)}) ?? null")


def _errors(tree: list[dict[str, Any]] | None, path: str = "") -> Counter[str]:
    """The editor's DRC tree as counts by heading."""
    found: Counter[str] = Counter()
    for node in tree or []:
        name = str(node.get("name") or node.get("title") or node.get("errorType") or "")
        found += _errors(node["list"], f"{path}{name}: ") if node.get("list") else Counter([path + name])
    return found


def _open_ends(tree: list[dict[str, Any]] | None) -> list[tuple[str, str, tuple[float, float]]]:
    """What the editor's DRC calls unconnected, one object for each piece a net falls into: the net, part_number of a pad as
    the editor writes it, place in mm. The editor counts in 10 mil here."""
    found = []
    for node in tree or []:
        found += _open_ends(node.get("list"))
        spot, what = ((node.get("explanation") or {}).get("errData") or {}).get("position"), node.get("obj1") or {}
        named = re.fullmatch(r"\((.*)\): (?:(.+_.*)|.*)", str(what.get("suffix")))
        if spot and named and node.get("errorType") == "Connection Error":
            found.append((named[1], named[2] or "", (spot["x"] * 0.254, spot["y"] * 0.254)))
    return found


POUR = """for (const p of await eda.pcb_PrimitivePour.getAll()) if (p.getState_Layer() == %d) await p.rebuildCopperRegion();
return 1"""
CLASSES = """const have = new Set((await eda.pcb_Drc.getAllNetClasses()).map(c => c.name)), wanted = %s;
for (const [name, nets] of Object.entries(wanted))
  if (!have.has(name) && !await eda.pcb_Drc.createNetClass(name, nets, null)) return name;
const rules = await eda.pcb_Drc.getNetRules();
for (const c of rules) if (c.type == 'netClass' && c.name in wanted) { c.Track = c.name; for (const n of c.sub) n.Track = c.name }
return await eda.pcb_Drc.overwriteNetRules(rules) ? null : 'their track rules'"""


def _bare_pours(project: Path) -> list[str]:
    """The pours the saved project holds no copper for, by net and layer."""
    bare = []
    for _, records in easyeda_pro.load(project).records.values():
        filled = {json.loads(ident)[1] for (kind, ident), (_, fields) in records.items() if kind == "POURED" and fields["pourFill"]}
        bare += [f"{fields['netName']} on layer {fields['layerId']}" for (kind, ident), (_, fields) in records.items()
                 if kind == "POUR" and ident not in filled]
    return sorted(bare)


def imported(editor: str, archive: Path, title: str, work: Path, kind: str = ".eprj2") -> Path:
    """`archive` as the project the editor makes of it in `work`."""
    with Session(editor, work) as s:
        time.sleep(2)
        data = base64.b64encode(archive.read_bytes()).decode()
        s.js("globalThis.easyconv = ''; return 1")
        for i in range(0, len(data), PIECE):
            s.js(f"globalThis.easyconv += '{data[i:i + PIECE]}'; return 1")
        place = {"operation": "Offline Client Local Path", "folderPath": _windows(work), "fileFormat": kind[1:]}
        s.js("const raw = atob(globalThis.easyconv), u = new Uint8Array(raw.length);"
             "for (let i = 0; i < raw.length; i++) u[i] = raw.charCodeAt(i);"
             f"return await eda.sys_FileManager.importProjectByProjectFile(new File([u], {json.dumps(title + '.epro2')}),"
             f" 'EasyEDA Pro', undefined, {json.dumps(place)}) ?? null")
    made = sorted(work.rglob(f"*{kind}"))
    if len(made) != 1:
        raise ValueError(f"EasyEDA made {len(made)} projects out of the import")
    return made[0]


def finish(editor: str, archive: Path, title: str, classes: dict[str, list[str]],
           pins: dict[str, str], kind: str = ".eprj2", doubled: Collection[tuple[str, str, str]] = ()) -> tuple[Path, dict[str, Any]]:
    """Import `archive`, set the net classes, pour, run DRC, save. Returns the project's file, beside `archive`, and
    what the editor says of it. Raises ValueError when its own netlist is not `pins`; without pins it has no sheets.
    `doubled` are designator, pin and net of the parts the sheets draw twice or without a number."""
    work = _workplace()
    try:
        made = imported(editor, archive, title, work, kind)
        with Session(editor, work, made) as s:
            board = s.first("dmt_Pcb.getAllPcbsInfo")
            s.open(board)
            if classes and (wrong := s.js(f"{CLASSES % json.dumps(classes, ensure_ascii=False)}")):
                raise ValueError(f"EasyEDA did not take the net class {wrong}")
            # layer by layer: poured in one go, the DRC of the same session calls joined copper broken
            # and twice: a pour that lies inside one not yet poured gets no spokes to its through-hole pads
            layers = s.js("return [...new Set((await eda.pcb_PrimitivePour.getAll()).map(p => p.getState_Layer()))]")
            for layer in layers * 2:
                s.js(POUR % layer)
                s.js("return (await eda.pcb_Drc.check(true, false, true)).length")
            if not s.js(f"return await eda.pcb_Document.save({json.dumps(board)})"):
                raise ValueError("EasyEDA did not save the board")
            time.sleep(2)
        with Session(editor, work, made) as s:  # as a user opens it
            s.open(board)
            tree = s.large("return await eda.pcb_Drc.check(true, false, true)")
            errors = _errors(tree)
            found = _joined(s) if pins else {}
        if doubled:
            pins, found = _without_doubled(pins, found, doubled)
        odd = [(k, pins.get(k), found.get(k)) for k in sorted(pins.keys() | found.keys()) if pins.get(k) != found.get(k)]
        # the editor names a net after a pin that is alone on it
        odd = [o for o in odd if not (o[1] is None and list(found.values()).count(o[2] or "") == 1)]
        if odd:
            raise ValueError(f"EasyEDA's own netlist differs on {len(odd)} pins (pin: source, EasyEDA): "
                             + "; ".join(f"{k}: {a!r}, {b!r}" for k, a, b in odd[:8]))
        final = archive.with_name(f".{secrets.token_hex(6)}{kind if kind == '.eprj2' else ''}")
        if kind == ".eprj2":
            shutil.copyfile(made, final)
        else:
            final = Path(shutil.copytree(made.parent, final)) / made.name
        return final, {"open_ends": _open_ends(tree), "netlist_pins": len(found), "drc_errors": sum(errors.values()),
                       "drc": dict(errors.most_common(12)),
                       "pours_without_copper": _bare_pours(final),
                       "open_nets": sorted({k.split(": ")[1] for k in errors if k.startswith("Connection Error: ")})}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def netlist(editor: str, project: Path) -> dict[str, str]:
    """The editor's own netlist of a project that is there: designator and pin -> net."""
    work = _workplace()
    try:
        easyeda_pro.pack(work / "check.epro2", "check", easyeda_pro.stream(project) or "")
        with Session(editor, work, imported(editor, work / "check.epro2", "check", work)) as s:
            return _joined(s)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _joined(s: Session) -> dict[str, str]:
    first = s.first("dmt_Schematic.getAllSchematicPagesInfo")
    # of several schematics the one the board is of: the editor's own importer makes more of one project
    s.open(s.js("const board = (await eda.dmt_Pcb.getAllPcbsInfo())?.[0]?.parentBoardName, all = await eda.dmt_Schematic.getAllSchematicsInfo();"
                "return all?.find(one => board && one.parentBoardName === board)?.page?.[0]?.uuid ?? null") or first)
    time.sleep(3)
    raw = s.large("return await eda.sch_Netlist.getNetlist('EasyEDA')")
    return _netlist(json.loads(raw) if isinstance(raw, str) else raw)


def _without_doubled(pins: dict[str, str], found: dict[str, str],
                     doubled: Collection[tuple[str, str, str]]) -> tuple[dict[str, str], dict[str, str]]:
    """Of two parts with one designator the editor gives one another, or leaves both out, and one without a number it numbers: what
    it has of these is to be in the source, by the pins of each number on each net. A net without a name has a new one in every program."""
    of = lambda pin: pin.rpartition(".")[0]  # noqa: E731
    own, named = {of(k) for k in pins} - {ref for ref, *_ in doubled}, {*pins.values()}
    wanted = Counter((number, net if net in named else "") for _, number, net in doubled)
    there = Counter((k.rpartition(".")[2], net if net in named else "") for k, net in found.items() if of(k) not in own)
    if there - wanted:
        raise ValueError(f"EasyEDA's own netlist joins the parts drawn twice or without a number ({', '.join(sorted({ref for ref, *_ in doubled}))}) "
                         f"otherwise: {[*(wanted - there)][:4]} in the source, {[*(there - wanted)][:4]} in EasyEDA")
    return {k: v for k, v in pins.items() if of(k) in own}, {k: v for k, v in found.items() if of(k) in own}


def _netlist(raw: dict[str, Any]) -> dict[str, str]:
    found = {}
    for part in raw.get("components", raw).values():
        for number, pin in (part.get("pinInfoMap") or part.get("pins") or {}).items():
            net = pin.get("net") if isinstance(pin, dict) else pin
            if net:
                found[f"{part.get('props', {}).get('Designator')}.{pin.get('number', number) if isinstance(pin, dict) else number}"] = net
    return found
