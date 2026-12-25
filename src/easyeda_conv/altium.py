"""What of an Altium project KiCad's importer leaves out: which files belong to it, how far its names reach, and which part
of the board is which on the sheets. Read from Altium's own files."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Iterable
from configparser import ConfigParser, Error
from pathlib import Path, PureWindowsPath

import olefile

BOARDS = {".pcbdoc", ".cmpcbdoc", ".cspcbdoc", ".swpcbdoc"}
SHEETS = {".schdoc", ".cmschdoc", ".csschdoc", ".swschdoc"}
PORT, ENTRY, BOX, PART, DESIGNATOR = "18", "16", "33", "1", "34"  # numbers of records; BOX is the file name of a sheet symbol
AUTOMATIC, GLOBAL = 0, 3  # HierarchyMode of the project file; 1 is flat, 2 and 4 are hierarchical
IDS = uuid.UUID("6f9619ff-8b86-d011-b42d-00cf4fc964ff")  # KiCad makes the path of a footprint from Altium's id with this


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
    found = []
    for row in rows:
        fields: dict[str, str] = {}
        for piece in row.rstrip(b"\0").split(b"|"):
            key, mark, value = piece.partition(b"=")
            name = key.decode("latin-1").upper()
            if mark and name.startswith("%UTF8%"):
                fields[name[6:]] = value.decode("utf-8", "replace")
            elif mark:
                fields.setdefault(name, value.decode("cp1252", "replace"))
        found.append(fields)
    return found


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
        there = {p.name.lower(): p for p in path.parent.iterdir()}
        found = [path.parent.joinpath(*PureWindowsPath(n).parts) for n in named if n]
        found = [p if p.is_file() else there.get(p.name.lower(), p) for p in found]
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
