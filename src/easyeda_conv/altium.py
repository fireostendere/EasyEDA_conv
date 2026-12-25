"""What of an Altium project KiCad's importer leaves out: which files belong to it, how far its names reach, which part
of the board is which on the sheets, and the clearances by kind of copper. Read from Altium's own files."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Iterable
from configparser import ConfigParser, Error
from dataclasses import dataclass, field
from itertools import combinations_with_replacement
from pathlib import Path, PureWindowsPath

import olefile

BOARDS = {".pcbdoc", ".cmpcbdoc", ".cspcbdoc", ".swpcbdoc"}
SHEETS = {".schdoc", ".cmschdoc", ".csschdoc", ".swschdoc"}
PORT, ENTRY, BOX, PART, DESIGNATOR = "18", "16", "33", "1", "34"  # numbers of records; BOX is the file name of a sheet symbol
AUTOMATIC, GLOBAL = 0, 3  # HierarchyMode of the project file; 1 is flat, 2 and 4 are hierarchical
IDS = uuid.UUID("6f9619ff-8b86-d011-b42d-00cf4fc964ff")  # KiCad makes the path of a footprint from Altium's id with this
KINDS = {"Track": "{0}.Type == 'Track'", "SMDPad": "{0}.Type == 'Pad' && {0}.Pad_Type == 'SMD'",
         "THPad": "{0}.Type == 'Pad' && {0}.Pad_Type == 'Through-hole'", "Via": "{0}.Type == 'Via'", "Region": "{0}.Type == 'Graphic'",
         "Poly": "{0}.Type == 'Zone'"}  # Altium's kinds of copper, but for texts, in the words of KiCad's custom rules
LIMITS = {"BoardOutlineClearance": "min_copper_edge_clearance", "HoleToHoleClearance": "min_hole_to_hole"}  # rules KiCad has a number for
WORDS = {"all": tuple(KINDS), "istrack": ("Track",), "ispad": ("SMDPad", "THPad"), "isvia": ("Via",), "isthruvia": ("Via",),
         "inpolygon": ("Poly",), "inpoly": ("Poly",), "inlayerclass('signal layers')": tuple(KINDS)}  # of Altium's queries


@dataclass
class Clearances:
    """What KiCad's importers leave out of a board's rules, in mm."""
    tables: dict[str, dict[tuple[str, str], float]]  # of which nets, in KiCad's words, "" for all -> two kinds of copper -> their gap
    odd: list[str]  # rules that say more than nets and kinds of copper
    limits: dict[str, float] = field(default_factory=dict)  # numbers of KiCad's board setup
    edges: dict[str, float] = field(default_factory=dict)  # a kind of copper -> its gap to the board's edge, where it has one of its own
    pair: tuple[float, float] | None = None  # between the two tracks of a differential pair: the least and the usual gap

    @property
    def least(self) -> float | None:
        return min(self.tables[""].values(), default=None)

    def written(self) -> str:
        """As KiCad's custom rules."""
        said = ["(version 1)"]
        for nets, table in self.tables.items():
            for pair, gap in table.items():
                for a, b in {pair, pair[::-1]} if nets else (pair,):  # the net may be that of either
                    when = " && ".join(filter(None, (nets, KINDS[a].format("A"), KINDS[b].format("B"))))
                    said.append(f'(rule "Clearance of {a} and {b}" (condition {_quoted(when)}) (constraint clearance (min {gap:.5f}mm)))')
        for kind, gap in self.edges.items():
            said.append(f'(rule "Clearance of {kind} and the edge" (condition {_quoted(KINDS[kind].format("A"))}) (constraint edge_clearance (min {gap:.5f}mm)))')
        if self.pair:
            said.append('(rule "Gap of a pair" (constraint diff_pair_gap (min {:.5f}mm) (opt {:.5f}mm)))'.format(*self.pair))
        return "\n".join(said) + "\n"


def records(path: Path) -> list[dict[str, str]]:
    """The records of a sheet: field names in capitals -> text."""
    if olefile.isOleFile(path):
        with olefile.OleFileIO(path) as ole:
            data = ole.openstream("FileHeader").read()
        rows, at = [], 0
        while at + 4 <= len(data):
            size = int.from_bytes(data[at:at + 4], "little") & 0xFFFFFF  # the top byte marks a record that is no text
            rows.append(data[at + 4:at + 4 + size])
            at += 4 + size
    else:  # saved as text: a record a line
        rows = [line for line in path.read_bytes().splitlines() if line.startswith(b"|")]
        if not rows:
            raise ValueError(f"{path.name} is no sheet of Altium")
    return [_fields(row) for row in rows]


def _fields(row: bytes) -> dict[str, str]:
    fields: dict[str, str] = {}
    for piece in row.rstrip(b"\0").split(b"|"):
        key, mark, value = piece.partition(b"=")
        name = key.decode("latin-1").upper()
        if mark and name.startswith("%UTF8%"):
            fields[name[6:]] = value.decode("utf-8", "replace")
        elif mark:
            fields.setdefault(name, value.decode("cp1252", "replace"))
    return fields


def rules(board: Path) -> list[dict[str, str]]:
    """The board's design rules that are switched on, the weakest first."""
    rows, at = [], 0
    if olefile.isOleFile(board):
        with olefile.OleFileIO(board) as ole:
            data = ole.openstream("Rules6/Data").read() if ole.exists("Rules6/Data") else b""
        while at + 6 <= len(data):
            size = int.from_bytes(data[at + 2:at + 6], "little") & 0xFFFFFF  # the two bytes before say which kind of rule it is
            rows.append(_fields(data[at + 6:at + 6 + size]))
            at += 6 + size
    return sorted((r for r in rows if r.get("ENABLED") == "TRUE"), key=lambda r: -int(r.get("PRIORITY") or 1))


def _bare(query: str) -> str:
    """The query without parentheses around the whole of it."""
    query = query.strip()
    while query.startswith("(") and query.endswith(")"):
        depth = [query[:i].count("(") - query[:i].count(")") for i in range(1, len(query))]
        if min(depth) < 1:
            break
        query = query[1:-1].strip()
    return query


def _alternatives(query: str) -> list[tuple[str, tuple[str, ...]]]:
    """What a query speaks of: the net or net class, in KiCad's words, and the kinds of copper, for each of its alternatives.
    Raises ValueError when it says more than that."""
    found = []
    for part in re.split(r"\s+or\s+", _bare(query), flags=re.IGNORECASE):
        nets, kinds = "", tuple(KINDS)
        for atom in map(_bare, re.split(r"\s+and\s+", _bare(part), flags=re.IGNORECASE)):
            if (m := re.fullmatch(r"(InNet|InNetClass)\('([^']+)'\)", atom, re.IGNORECASE)) and not nets:
                nets = f"A.NetName == '{m[2]}'" if m[1].lower() == "innet" else f"A.hasNetclass('{m[2]}')"
            elif atom.lower() in WORDS:
                kinds = tuple(k for k in kinds if k in WORDS[atom.lower()])
            else:
                raise ValueError(query)
        found.append((nets, kinds))
    return found


def clearances(found: list[dict[str, str]]) -> Clearances:
    """The clearance rules among `found`: KiCad's importer takes one number for all copper of the board."""
    tables: dict[str, dict[tuple[str, str], float]] = {"": {}}
    odd: list[str] = []
    limits: dict[str, float] = {}
    edges: dict[str, float] = {}
    pairs: list[tuple[float, float]] = []
    mm = lambda text: float(text) * 0.0254  # noqa: E731
    for row in found:
        if row.get("RULEKIND") == "DiffPairsRouting" and "MINLIMIT" in row:
            least = mm(row["MINLIMIT"].removesuffix("mil"))
            pairs.append((least, max(least, mm(row.get("MOSTFREQGAP", row["MINLIMIT"]).removesuffix("mil")))))
        if row.get("RULEKIND") not in ("Clearance", *LIMITS):
            continue
        try:
            usual = mm(row["GAP"].removesuffix("mil"))
            own = {frozenset(k.replace("ClearanceObj_", "") for k in pair.split("-")): mm(value) / 10000
                   for pair, _, value in (p.partition(":") for p in row.get("OBJECTCLEARANCES", "").split(";") if p)}
            if limit := LIMITS.get(row["RULEKIND"]):
                if _bare(row["SCOPE1EXPRESSION"]).lower() != "all" or _bare(row["SCOPE2EXPRESSION"]).lower() != "all":
                    raise ValueError(row["SCOPE1EXPRESSION"])
                limits[limit] = usual
                edges.update({k: own[pair] for k in KINDS if (pair := frozenset((k, "OutlineEdge"))) in own})
                continue
            sides = [(a, b) for a in _alternatives(row["SCOPE1EXPRESSION"]) for b in _alternatives(row["SCOPE2EXPRESSION"])]
            if row.get("NETSCOPE") == "SameNet" or row.get("LAYERKIND", "SameLayer") != "SameLayer" or any(a[0] and b[0] for a, b in sides):
                raise ValueError(row["NETSCOPE"])
        except (KeyError, ValueError):
            odd.append(row.get("NAME", "?"))
            continue
        for (nets, ones), (more, others) in sides:
            nets = nets or more
            for table in (tables.setdefault(nets, dict(tables[""])),) if nets else tables.values():
                table.update({(a, b): own.get(frozenset((a, b)), usual) for a, b in combinations_with_replacement(KINDS, 2)
                              if a in ones and b in others or b in ones and a in others})
            if not nets and set(ones) == set(others) == set(KINDS):
                limits["min_hole_clearance"] = min(own.get(frozenset((k, "Hole")), usual) for k in KINDS)
    return Clearances(tables, odd, limits, edges, min(pairs, default=None))  # shortcut: the loosest rule for all pairs, till one has more kinds of them


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Project:
    """The boards and sheets of a project, from its file or as they are named."""

    def __init__(self, files: Iterable[Path], mode: int = AUTOMATIC) -> None:
        files = list(files)
        self.boards = [p for p in files if p.suffix.lower() in BOARDS]
        self.mode = mode
        self.missing: list[str] = []
        self.rows = {p: records(p) for p in files if p.suffix.lower() in SHEETS}
        beside = {q.name.lower(): q for p in self.rows for q in p.parent.iterdir()}
        below = {p: self.below(p) - {p.name.lower()} for p in self.rows}
        while new := {beside[n] for names in below.values() for n in names if n in beside} - self.rows.keys():
            for p in new:  # a sheet that only a sheet symbol names
                self.rows[p] = records(p)
                below[p] = self.below(p) - {p.name.lower()}
        held = set().union(*below.values()) if below else set()
        self.tops = [p for p in self.rows if p.name.lower() not in held] or list(self.rows)

    @classmethod
    def read(cls, path: Path) -> Project:
        reader = ConfigParser(strict=False, interpolation=None, allow_no_value=True, delimiters=("=",), comment_prefixes=())
        try:
            reader.read_string("[head]\n" + path.read_bytes().decode("utf-8-sig", "replace"))
        except Error as error:
            raise ValueError(f"{path.name} is no project of Altium: {error}") from error
        named = [reader[s].get("documentpath") for s in reader.sections() if re.fullmatch(r"Document\d+", s)]
        beside = list(path.parent.iterdir())  # as they are spelled: macOS finds B.PcbDoc where b.PcbDoc lies
        there = {p.name.lower(): p for p in beside}
        found = [path.parent.joinpath(*PureWindowsPath(n).parts) for n in named if n]
        found = [p if p in beside or p.parent != path.parent and p.is_file() else there.get(p.name.lower(), p) for p in found]
        mode = reader["Design"].get("hierarchymode") if reader.has_section("Design") else None
        made = cls(dict.fromkeys(p for p in found if p.is_file()), int(mode) if (mode or "").isdigit() else AUTOMATIC)
        made.missing = [p.name for p in found if not p.is_file() and p.suffix.lower() in BOARDS | SHEETS]
        return made

    def below(self, sheet: Path) -> set[str]:
        """The file names, in small letters, of the sheets this one holds."""
        return {PureWindowsPath(name).name.lower() for row in self.rows[sheet] if row.get("RECORD") == BOX
                for name in row.get("TEXT", "").split(";") if name}

    def reach(self) -> tuple[bool, bool]:
        """Whether ports and whether net labels join all sheets by their names."""
        kinds = {row.get("RECORD") for rows in self.rows.values() for row in rows}
        if self.mode == AUTOMATIC:
            return ENTRY not in kinds, not kinds & {ENTRY, PORT}
        return self.mode in (1, GLOBAL), self.mode == GLOBAL

    def designators(self) -> dict[str, str]:
        """The id KiCad gives a part of the board -> its designator on the sheets."""
        names: dict[str, set[str]] = defaultdict(set)
        for rows in self.rows.values():
            parts = {str(i - 1): row["UNIQUEID"] for i, row in enumerate(rows) if row.get("RECORD") == PART and "UNIQUEID" in row}
            for row in rows:
                if row.get("RECORD") == DESIGNATOR and row.get("OWNERINDEX") in parts and row.get("TEXT"):
                    names[parts[row["OWNERINDEX"]]].add(row["TEXT"])
        return {str(uuid.uuid5(IDS, mark + ident)): name for ident, (name, *more) in names.items() if not more for mark in ("", "\\")}
