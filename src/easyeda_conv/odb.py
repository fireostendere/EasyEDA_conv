"""ODB++, which most PCB tools write for the factory: the way in for tools whose own files nothing here reads.

A job holds the copper, the mask, the stencil and the silkscreen as they are made, the holes, the nets and the parts. It has
no sheets and no design rules, and its pours are finished copper. All is taken in mm, x to the right and y up, as in the file."""

from __future__ import annotations

import gzip
import io
import math
import re
import tarfile
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

import shapely
from shapely import affinity
from shapely.geometry.base import BaseGeometry

from . import connectivity, gerber
from .figures import Run, line_of, middle
from .geom import Point

INCH = 25.4
COPPER = {"SIGNAL", "POWER_GROUND", "MIXED"}
SIDES = {"SOLDER_MASK": "Mask", "SOLDER_PASTE": "Paste", "SILK_SCREEN": "SilkS"}
N = r"(-?\d+(?:\.\d+)?)"
TEXT = re.compile(r"""T +(\S+) +(\S+) +\S+ +([PN]) +(?:([89]) +(\S+)|([0-7])) +(\S+) +(\S+) +(\S+) +['"\u201c](.*)['"\u201d]""")
FAR = 1e5  # mm: no board is there, DipTrace writes such places for some letters
HAIR = 0.1  # mm: the pen of a line that has none
TOOL = 0.3  # mm: a thinner line mills no slot, it is the drawing of an edge
SPOT = 0.002  # mm: two things no farther apart are in one place
ROUND = 0.05  # mm: by so much an opening may differ in its corners: KiCad and EasyEDA round them by the margin


@dataclass(frozen=True)
class Symbol:
    """What a pad covers about 0, 0: one of the shapes other tools have a word for, or any other area."""
    kind: str  # circle, rect, roundrect, oval, or "" for any other
    size: tuple[float, float]
    corner: float
    area: BaseGeometry


@dataclass(frozen=True)
class Feature:
    """One thing drawn on a layer. A line has its runs, one or the two halves of a circle, and a round pen; an area only its area."""
    kind: str  # line, pad, area or text
    dark: bool
    said: dict[str, str]  # its attributes
    runs: tuple[Run, ...] = ()
    pen: float = 0.0
    at: Point = (0.0, 0.0)
    symbol: Symbol | None = None  # of a text only its size: that of a letter with the gap behind it
    turn: float = 0.0  # clockwise, before the mirroring
    mirrored: bool = False
    area: BaseGeometry | None = None
    text: str = ""

    @cached_property
    def covers(self) -> BaseGeometry:
        if self.kind == "line":
            (a, b, turn), *_ = self.runs
            return shapely.LineString(line_of(self.runs)).buffer(self.pen / 2) if turn else shapely.Polygon(gerber._stroke(a, b, self.pen / 2))
        if self.kind == "pad":
            assert self.symbol is not None
            return affinity.affine_transform(self.symbol.area, [*self.matrix, *self.at])
        return self.area or shapely.MultiPolygon()

    @property
    def angle(self) -> float:
        """How far KiCad turns the pad, against the clock."""
        return round((self.turn if self.mirrored else -self.turn) % 360, 6) % 360

    @property
    def matrix(self) -> tuple[float, float, float, float]:
        c, s = math.cos(math.radians(self.turn)), math.sin(math.radians(self.turn))
        return (-c, -s, -s, c) if self.mirrored else (c, s, -s, c)


@dataclass
class Layer:
    name: str
    kind: str
    span: tuple[str, str]  # of a drill layer: the copper layers it goes from and to
    features: list[Feature]
    tools: list[dict[str, str]] = field(default_factory=list)

    @cached_property
    def picture(self) -> BaseGeometry:
        """The area of the layer: what is drawn later covers, or takes away, what was there before."""
        found, run, sign = shapely.MultiPolygon(), [], True
        for f in [*self.features, None]:
            if run and (f is None or f.dark != sign):
                found = found.union(shapely.union_all(run)) if sign else found.difference(shapely.union_all(run))
                run = []
            if f is not None:
                sign = f.dark
                run.append(f.covers)
        return found


@dataclass
class Pin:
    name: str
    at: Point
    net: str
    drawn: Point | None  # where it is in the package itself


@dataclass
class Part:
    ref: str
    package: str
    value: str
    under: bool
    at: Point
    turn: float  # clockwise
    said: dict[str, str]  # its properties
    pins: list[Pin]  # in the order of the file, by which the net data calls them
    reach: float = 0.0  # how far from its place its package goes

    @property
    def angle(self) -> float:
        """How far KiCad turns the part, against the clock. The tools say it for the lower side each in its own way, so it is
        measured by the pins; there KiCad mirrors a package top to bottom before it turns it."""
        rows = [((x, y if self.under else -y), (pin.at[0] - self.at[0], self.at[1] - pin.at[1])) for pin in self.pins if pin.drawn for x, y in (pin.drawn,)]
        usual = (180 + self.turn if self.under else -self.turn) % 360
        (x, y), (u, v) = max(rows, key=lambda r: math.hypot(*r[0]), default=((0.0, 0.0), (0.0, 0.0)))
        if math.hypot(x, y) < 0.01:
            return usual
        found = math.degrees(math.atan2(y, x) - math.atan2(v, u)) % 360
        c, s = math.cos(math.radians(found)), math.sin(math.radians(found))
        fits = all(math.dist((p * c + q * s, q * c - p * s), there) < 0.02 for (p, q), there in rows)
        return round(found, 3) % 360 if fits else usual


@dataclass(frozen=True)
class Hole:
    at: Point
    size: tuple[float, float]  # along and across
    turn: float  # of the long side, against the clock
    plated: bool
    span: tuple[str, str]  # the copper layers it goes from and to, from the top
    area: BaseGeometry


@dataclass
class Job:
    name: str
    layers: list[Layer]  # from the top side to the bottom one, the drill layers after them
    outline: list[tuple[bool, tuple[Run, ...]]]  # rings, each an outline or a cut-out
    thickness: float | None
    parts: list[Part]
    owners: dict[tuple[str, int], tuple[str, tuple[object, ...]]]  # by layer and number of a feature: its net, and the pin, via or other piece of copper it is of
    odd: Counter[str]  # what the file says that cannot be so, and what was made of it
    paths: set[tuple[str, int]] = field(default_factory=set)  # lines of the drill and milling layers that are no hole of their own

    @property
    def copper(self) -> list[Layer]:
        return [layer for layer in self.layers if layer.kind in COPPER]

    @property
    def inside(self) -> BaseGeometry:
        """The board within its outline, without the cut-outs."""
        return _area(self.outline)

    @cached_property
    def called(self) -> dict[str, str]:
        """The layers a board is made of, by the names KiCad has for them."""
        copper = [nth for nth, layer in enumerate(self.layers) if layer.kind in COPPER]
        names = ["F.Cu", *(f"In{i}.Cu" for i in range(1, len(copper) - 1)), "B.Cu"]
        return {self.layers[nth].name: name for nth, name in zip(copper, names)} | {
            layer.name: f"{'F' if nth < copper[0] else 'B'}.{SIDES[layer.kind]}" for nth, layer in enumerate(self.layers)
            if layer.kind in SIDES and not copper[0] < nth < copper[-1]}

    @cached_property
    def holes(self) -> dict[tuple[str, int], Hole]:
        """What is drilled, and the slots, by layer and number of the feature."""
        order, found, once = [layer.name for layer in self.copper], {}, set()
        for layer in self.layers:
            kinds = {tool.get("TYPE", "").upper() for tool in layer.tools}
            ends = sorted((n for n in layer.span if n in order), key=order.index) or [order[0], order[-1]]
            for nth, f in enumerate(layer.features if layer.kind in ("DRILL", "ROUT") else ()):
                if f.kind not in ("pad", "line") or (layer.name, nth) in self.paths:
                    continue
                if f.kind == "line":
                    (a, b, bow), *_ = f.runs
                    if bow:
                        raise ValueError("a slot along an arc, which this does not read")
                    at, size, turn = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (math.dist(a, b) + f.pen, f.pen), math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                else:
                    assert f.symbol is not None
                    w, h = f.symbol.size
                    at, size, turn = f.at, (max(w, h), min(w, h)), f.angle + 90.0 * (h > w + 1e-9)
                plated = ".rout_plated" in f.said or (f.said[".drill"] != "1" if ".drill" in f.said else kinds != {"NON_PLATED"})
                found[layer.name, nth] = Hole(at, size, turn, plated, (ends[0], ends[-1]), f.covers)
        for key in sorted(found, key=lambda k: k not in self.owners):  # EasyEDA writes a slot twice: of the two the one whose owner is known
            what = *(round(v, 3) for v in (*found[key].at, *found[key].size)), found[key].plated, found[key].span
            if what in once:
                del found[key]
            once.add(what)
        return found


def _unpacked(data: bytes) -> bytes:
    """A file called .Z: packed by the old `compress`, or by what the tool had at hand."""
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return z.read(z.namelist()[0])
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    if data[:2] != b"\x1f\x9d":
        return data
    most, resets = data[2] & 31, data[2] & 128
    first = [bytes((i,)) for i in range(256)] + [b""] * bool(resets)
    table, width, start, bit, last, out = [*first], 9, 24, 24, b"", []

    def onward() -> int:  # codes come eight at a time: the rest of the eight is empty when their width changes
        return start - (start - bit) // (8 * width) * (8 * width)

    while bit + width <= 8 * len(data):
        code = int.from_bytes(data[bit >> 3:(bit >> 3) + 4], "little") >> (bit & 7) & ((1 << width) - 1)
        bit += width
        if resets and code == 256:
            start = bit = onward()
            table, width, last = [*first], 9, b""
            continue
        if code > len(table) or code == len(table) and not last:
            raise ValueError("a packed file (.Z) that is damaged")
        word = table[code] if code < len(table) else last + last[:1]
        if last and len(table) < 1 << most:
            table.append(last + word[:1])
        out.append(word)
        last = word
        if len(table) == 1 << width and (width < most or width == 9):  # of a table of 9 bits, too, the codes grow when it is full
            start = bit = onward()
            width += 1
    return b"".join(out)


def is_job(path: Path) -> bool:
    """Whether a folder or an archive holds a job."""
    if path.is_dir():
        return any(any(path.glob(shape)) for shape in ("matrix/matrix*", "*/matrix/matrix*"))
    if not path.is_file():
        return False
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    elif re.search(r"\.(tgz|tar|tar\.gz)$", path.name, re.I) and tarfile.is_tarfile(path):
        with tarfile.open(path) as t:
            names = t.getnames()
    else:
        return False
    return any(re.search(r"(^|/)matrix/matrix(\.z)?$", n.replace("\\", "/").lower()) for n in names)


def _files(path: Path) -> dict[str, bytes]:
    """The files of a job, in a folder or an archive, by their names inside it in small letters."""
    if path.is_dir():
        found = {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            found = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    else:
        with tarfile.open(path) as t:
            found = {m.name: file.read() for m in t if m.isfile() and (file := t.extractfile(m))}
    found = {n.replace("\\", "/").removeprefix("./").lower(): data for n, data in found.items()}
    tops = [n.removesuffix("matrix/matrix") for n in found if n == "matrix/matrix" or n.endswith("/matrix/matrix")]
    if not tops:
        raise ValueError(f"{path.name} holds no ODB++ job: there is no matrix/matrix in it")
    top = min(tops, key=len)
    return {n[len(top):].removesuffix(".z"): _unpacked(data) if n.endswith(".z") else data for n, data in found.items() if n.startswith(top)}


def _text(data: bytes) -> str:
    for how in ("utf-8", "gb18030"):
        try:
            return data.decode(how).replace("\r\n", "\n")
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1").replace("\r\n", "\n")


def _blocks(text: str, word: str) -> list[dict[str, str]]:
    return [{k.upper(): v.strip() for k, v in re.findall(r"^[ \t]*(\w+)[ \t]*=([^\n]*)$", body, re.M)}
            for body in re.findall(rf"^[ \t]*{word}[ \t]*\{{(.*?)\}}", text, re.M | re.S)]


def _unit(text: str, usual: float) -> float:
    """How many mm the numbers of a file count."""
    said = re.search(r"^\s*(?:UNITS\s*=|U\s)\s*(MM|INCH)", text, re.M)
    return (1.0 if said[1] == "MM" else INCH) if said else usual


def _ring(corner: float, w: float, h: float, which: str, round_: bool) -> list[Point]:
    """A rectangle about 0, 0 with some of its corners (1 top right, then against the clock) round or cut."""
    points: list[Point] = []
    for i, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        x, y, a = sx * (w / 2 - corner), sy * (h / 2 - corner), math.pi / 2 * i
        if str(i + 1) not in which or corner <= 0:
            points.append((sx * w / 2, sy * h / 2))
        elif round_:
            points += gerber._arc((x, y), corner, a, a + math.pi / 2)
        else:
            points += [(x + corner * math.cos(b), y + corner * math.sin(b)) for b in (a, a + math.pi / 2)]
    return points


def _symbol(name: str, mm: float) -> Symbol | None:
    """The symbols the format itself knows, with the sizes in their names; None for one of the job's own."""
    word, own = re.fullmatch(r"(\S+)(?:\s+([IM]))?\s*", name).groups()  # type: ignore[union-attr]
    unit = {"I": 0.0254, "M": 0.001}.get(own or "", 0.001 if mm == 1.0 else 0.0254)

    def sizes(shape: str) -> list[float] | None:
        found = re.fullmatch(shape.replace("#", N), word)
        return [float(v) * unit for v in found.groups()] if found else None

    box = lambda w, h, r=0.0, which="1234", round_=True: shapely.Polygon(_ring(r, w, h, which, round_))  # noqa: E731
    disc = lambda d: shapely.Polygon(gerber._disc((0.0, 0.0), d / 2))  # noqa: E731
    if (v := sizes("r#")) and v[0] <= 0:  # so DipTrace calls a pen that is as wide as it likes
        return Symbol("circle", (0.0, 0.0), 0.0, shapely.MultiPolygon())
    if v:
        return Symbol("circle", (v[0], v[0]), v[0] / 2, disc(v[0]))
    if v := sizes("s#"):
        return Symbol("rect", (v[0], v[0]), 0.0, box(v[0], v[0]))
    if v := sizes("rect#x#"):
        return Symbol("rect", (v[0], v[1]), 0.0, box(*v))
    if v := sizes("oval#x#"):
        return Symbol("oval", (v[0], v[1]), min(v) / 2, box(*v, min(v) / 2))
    if found := re.fullmatch(rf"rect{N}x{N}x([rc]){N}(?:x([1-4]+))?", word):
        w, h, r = (float(found[i]) * unit for i in (1, 2, 4))
        r, which = min(r, w / 2, h / 2), found[5] or "1234"
        plain = found[3] == "r" and len(set(which)) == 4
        return Symbol(("oval" if 2 * r > min(w, h) - 1e-6 else "roundrect") if plain else "", (w, h), r, box(w, h, r, which, found[3] == "r"))
    around = lambda points: shapely.Polygon(points)  # noqa: E731
    area: BaseGeometry | None = None
    if v := sizes("di#x#"):
        w, h = v
        area = around([(w / 2, 0), (0, h / 2), (-w / 2, 0), (0, -h / 2)])
    elif v := sizes("oct#x#x#"):
        w, h, r = v
        area = box(w, h, r, "1234", False)
    elif v := sizes("hex_l#x#x#"):
        w, h, r = v
        area = around([(w / 2, 0), (w / 2 - r, h / 2), (r - w / 2, h / 2), (-w / 2, 0), (r - w / 2, -h / 2), (w / 2 - r, -h / 2)])
    elif v := sizes("hex_s#x#x#"):
        w, h, r = v
        area = around([(0, h / 2), (-w / 2, h / 2 - r), (-w / 2, r - h / 2), (0, -h / 2), (w / 2, r - h / 2), (w / 2, h / 2 - r)])
    elif v := sizes("donut_r#x#"):
        area = disc(v[0]).difference(disc(v[1]))
    elif v := sizes("donut_s#x#"):
        area = box(v[0], v[0]).difference(box(v[1], v[1]))
    elif v := sizes("donut_sr#x#"):
        area = box(v[0], v[0]).difference(disc(v[1]))
    elif v := sizes("donut_rc#x#x#"):
        w, h, line = v
        area = box(w, h).difference(box(w - 2 * line, h - 2 * line))
    elif v := sizes("donut_rc#x#x#xr#"):
        w, h, line, r = v
        area = box(w, h, r).difference(box(w - 2 * line, h - 2 * line, max(0.0, r - line)))
    elif v := sizes("donut_o#x#x#"):
        w, h, line = v
        area = box(w, h, min(w, h) / 2).difference(box(w - 2 * line, h - 2 * line, min(w, h) / 2 - line))
    elif v := sizes("tri#x#"):
        w, h = v
        area = around([(-w / 2, -h / 2), (w / 2, -h / 2), (0, h / 2)])
    elif v := sizes("oval_h#x#"):
        w, h = v
        area = box(w, h, h / 2, "14")
    elif v := sizes("el#x#"):
        area = affinity.scale(disc(1.0), v[0], v[1], origin=(0, 0))
    elif v := sizes("thr#x#x#x#x#"):  # the gap in the copper around a hole, in pieces with round ends, a spoke between each two
        pen, middle_, most = (v[0] - v[1]) / 2, (v[0] + v[1]) / 4, round(v[3] / unit)
        spoke = 2 * math.asin(min(1.0, (v[4] + pen) / 2 / middle_))
        starts = [math.radians(v[2] / unit) + 2 * math.pi * k / most + spoke / 2 for k in range(most)]
        length = 2 * math.pi / most - spoke
        area = shapely.union_all([shapely.LineString([(middle_ * math.cos(a + length * i / 24), middle_ * math.sin(a + length * i / 24)) for i in range(25)]).buffer(pen / 2)
                                  for a in starts])
    elif v := sizes("null#"):
        area = shapely.MultiPolygon()
    if area is None:
        return None
    x0, y0, x1, y1 = area.bounds if not area.is_empty else (0.0,) * 4
    return Symbol("", (x1 - x0, y1 - y0), 0.0, area)


class _Reader:
    def __init__(self, path: Path) -> None:
        self.files = _files(path)
        info = self.text("misc/info") or ""
        self.usual = _unit(info, INCH)
        self.symbols: dict[tuple[str, float], Symbol] = {}
        self.odd: Counter[str] = Counter()

    def text(self, name: str) -> str | None:
        return _text(self.files[name]) if name in self.files else None

    def symbol(self, name: str, mm: float) -> Symbol:
        """A symbol by its name, of the format or of the job itself."""
        if (name, mm) not in self.symbols:
            found = _symbol(name, mm)
            if found is None:
                drawn = self.text(f"symbols/{name.split()[0].lower()}/features")
                if drawn is None:
                    raise ValueError(f"the symbol {name} is not in the job, and this does not know it")
                area = Layer(name, "", ("", ""), list(self.features(drawn))).picture
                x0, y0, x1, y1 = area.bounds if not area.is_empty else (0.0,) * 4
                found = Symbol("", (x1 - x0, y1 - y0), 0.0, area)
            self.symbols[name, mm] = found
        return self.symbols[name, mm]

    def rings(self, lines: list[str], mm: float) -> list[tuple[bool, tuple[Run, ...]]]:
        """The rings of an area, each an island or a hole in the one before."""
        found: list[tuple[bool, tuple[Run, ...]]] = []
        runs: list[Run] = []
        here, island = (0.0, 0.0), True
        for line in lines:
            f = line.split()
            if f[0] == "OB":
                here, island, runs = (float(f[1]) * mm, float(f[2]) * mm), f[3].upper() != "H", []
            elif f[0] == "OS":
                there = float(f[1]) * mm, float(f[2]) * mm
                if there != here:
                    runs.append((here, there, 0.0))
                here = there
            elif f[0] == "OC":
                there, centre = (float(f[1]) * mm, float(f[2]) * mm), (float(f[3]) * mm, float(f[4]) * mm)
                runs += _bow(here, there, centre, f[5].upper() == "Y")
                here = there
            elif f[0] == "OE":
                if runs and math.dist(runs[0][0], here) > 1e-9:
                    runs.append((here, runs[0][0], 0.0))
                found.append((island, tuple(runs)))
        return found

    def features(self, text: str) -> Iterator[Feature]:
        """What a file of features draws, in its order: their numbers in the net data are counted so."""
        mm = _unit(text, self.usual)
        names = {int(k): v.strip() for k, v in re.findall(r"^\$(\d+)[ \t]+([^\n]+)$", text, re.M)}
        attrs = {int(k): v.strip().lower() for k, v in re.findall(r"^@(\d+)[ \t]+([^\n]+)$", text, re.M)}
        words = {int(k): v.strip() for k, v in re.findall(r"^&(\d+)[ \t]+([^\n]+)$", text, re.M)}
        lines = iter(text.split("\n"))
        for line in lines:
            kind = line[:2]
            if kind not in ("L ", "A ", "P ", "S ", "T ", "B "):
                continue
            if letters := TEXT.match(line):
                x, y, sign, any_, turn, step, w, h, pen, words_ = letters.groups()
                yield Feature("text", sign == "P", {}, pen=float(pen) * 12 * 0.0254, at=(float(x) * mm, float(y) * mm), text=words_,
                              symbol=Symbol("", (float(w) * mm, float(h) * mm), 0.0, shapely.MultiPolygon()),
                              turn=float(turn) if any_ else 90.0 * (int(step) % 4), mirrored=any_ == "9" or not any_ and int(step) > 3)
                continue
            head, _, rest = line.partition(";")
            said = {attrs[int(k)]: words.get(int(v), v) if v.isdigit() and attrs[int(k)] in WORDY else v
                    for k, v in re.findall(r"(\d+)(?:=([^,;\s]*))?", rest.partition(";")[0]) if int(k) in attrs}
            f = head.split()
            if kind in ("L ", "A ", "P ") and max(abs(float(v)) for v in f[1:3 if kind == "P " else 5]) * mm > FAR:
                self.odd["things drawn farther away than any board reaches, left out"] += 1
                yield Feature("area", True, said)  # what follows is counted with it
            elif kind == "L ":
                yield self.line(f, names, mm, said, [((float(f[1]) * mm, float(f[2]) * mm), (float(f[3]) * mm, float(f[4]) * mm), 0.0)], f[5], f[6])
            elif kind == "A ":
                a, b, centre = ((float(f[i]) * mm, float(f[i + 1]) * mm) for i in (1, 3, 5))
                yield self.line(f, names, mm, said, _bow(a, b, centre, f[10].upper() == "Y"), f[7], f[8])
            elif kind == "P ":
                if f[3] == "-1":
                    raise ValueError("a pad whose symbol is resized, which this does not read")
                turn, mirrored = (float(f[7]), f[6] == "9") if f[6] in ("8", "9") else (90.0 * (int(f[6]) % 4), int(f[6]) > 3)
                yield Feature("pad", f[4] == "P", said, at=(float(f[1]) * mm, float(f[2]) * mm), symbol=self.symbol(names[int(f[3])], mm),
                              turn=turn, mirrored=mirrored)
            elif kind == "S ":
                body = []
                for line in lines:
                    if line.startswith("SE"):
                        break
                    if line[:1] == "O":
                        body.append(line)
                yield Feature("area", f[1] == "P", said, area=_area(self.rings(body, mm)))
            else:
                self.odd["bar codes and texts this cannot read, left out"] += 1
                yield Feature("area", True, said)

    def line(self, f: list[str], names: dict[int, str], mm: float, said: dict[str, str], runs: list[Run], pen: str, sign: str) -> Feature:
        symbol = self.symbol(names[int(pen)], mm)
        if symbol.kind == "circle":
            self.odd["lines whose pen has no width, drawn 0.1 mm wide"] += not symbol.size[0]
            return Feature("line", sign == "P", said, tuple(runs), symbol.size[0] or HAIR)
        if runs[0][2] or symbol.kind != "rect":
            raise ValueError(f"a line drawn with the symbol {names[int(pen)]}, which this does not know")
        ends = [affinity.translate(symbol.area, *p) for p in runs[0][:2]]
        return Feature("area", sign == "P", said, area=shapely.union_all(ends).convex_hull)


WORDY = {".geometry", ".string", ".nomenclature"}  # attributes whose value is a text


def _area(rings: list[tuple[bool, tuple[Run, ...]]]) -> BaseGeometry:
    """What rings enclose. A hole is one in the smallest island around it, of those named before it: Altium names all the islands first."""
    islands: list[tuple[list[Point], list[list[Point]]]] = []
    holes: list[tuple[int, list[Point]]] = []
    for island, ring in rings:
        points = line_of(ring)[:-1]
        if len(points) > 2 and island:
            islands.append((points, []))
        elif len(points) > 2 and islands:
            holes.append((len(islands), points))
    shells, cuts = [shapely.Polygon(shell) for shell, _ in islands], [shapely.Polygon(points) for _, points in holes]
    around: dict[int, list[int]] = defaultdict(list)
    if len(islands) > 1 and holes:
        for hole, shell in shapely.STRtree(shells).query([cut.representative_point() for cut in cuts], predicate="intersects").T:
            if shell < holes[hole][0] and shells[shell].area >= cuts[hole].area:
                around[hole].append(shell)
    for nth, (before, points) in enumerate(holes):
        islands[min(around[nth], key=lambda i: shells[i].area, default=before - 1)][1].append(points)
    found = [shapely.Polygon(shell, inside) for shell, inside in islands]
    return shapely.union_all([p if p.is_valid else shapely.make_valid(p, method="structure", keep_collapsed=False) for p in found])


def _bow(a: Point, b: Point, centre: Point, clockwise: bool) -> list[Run]:
    """An arc as runs, a whole circle as its two halves."""
    way = [math.atan2(p[1] - centre[1], p[0] - centre[0]) for p in (a, b)]
    turn = math.degrees(way[1] - way[0]) % 360
    turn = turn - 360 if clockwise else turn
    if math.dist(a, b) > 1e-9 and math.dist(a, b) * math.tan(math.radians(min(turn % 360, -turn % 360)) / 4) / 2 < 1e-6:
        return [(a, b, 0.0)]  # as good as straight, whichever way it was meant
    if math.dist(a, b) < 1e-9:
        turn = -360.0 if clockwise else 360.0
        far = 2 * centre[0] - a[0], 2 * centre[1] - a[1]
        return [(a, far, turn / 2), (far, b, turn / 2)]
    return [(a, b, turn)]


def read(path: Path) -> Job:
    """The design in a job: of several steps the one that has the most parts."""
    r = _Reader(path)
    steps = {m[1] for n in r.files if (m := re.match(r"steps/([^/]+)/eda/data$", n))}
    if not steps:
        raise ValueError(f"{path.name} has no nets and no parts (eda/data): it is a drawing for the factory, not a design")
    parts_in = lambda s: sum(len(re.findall(r"^CMP ", r.text(f"steps/{s}/layers/comp_+_{side}/components") or "", re.M)) for side in ("top", "bot"))  # noqa: E731
    step = max(sorted(steps), key=parts_in)
    home = f"steps/{step}/"
    layers, drawings, planes, below = [], [], [], False
    rows = sorted(_blocks(r.text("matrix/matrix") or "", "LAYER"), key=lambda b: int(b.get("ROW") or 0))
    drilled = {b.get(end, "").lower() for b in rows if b.get("TYPE") == "DRILL" for end in ("START_NAME", "END_NAME")}
    deepest = max((nth for nth, b in enumerate(rows) if b.get("NAME", "").lower() in drilled), default=len(rows))
    for nth, said in enumerate(rows):
        name, kind = said.get("NAME", "").lower(), said.get("TYPE", "")
        folder = f"{home}layers/{name}/"
        below |= kind in (*SIDES, "COMPONENT") and any(layer.kind in COPPER for layer in layers)
        # behind the bottom side, where no hole goes, Altium lists layers that are not in the stack
        if said.get("CONTEXT") != "BOARD" or kind not in (*COPPER, *SIDES, "DRILL", "ROUT") or kind in COPPER and below and nth > deepest:
            if re.search(r"^[LPAST] ", r.text(folder + "features") or "", re.M):
                drawings.append(name)
            continue
        if kind in COPPER and said.get("POLARITY") == "NEGATIVE":
            planes.append(name)
        layers.append(Layer(name, kind, (said.get("START_NAME", "").lower(), said.get("END_NAME", "").lower()),
                            list(r.features(r.text(folder + "features") or "")), _blocks(r.text(folder + "tools") or "", "TOOLS")))
    if not any(layer.kind in COPPER for layer in layers):
        raise ValueError(f"{path.name} has no copper layers: whoever exported it left them out")
    profile = r.text(home + "profile") or ""
    outline = r.rings([line for line in profile.split("\n") if line[:1] == "O"], _unit(profile, r.usual))
    thick = next((float(m[1]) * _unit(said, r.usual) for name in (home + "attrlist", "misc/attrlist") if (said := r.text(name))
                  and (m := re.search(r"^\s*\.board_thickness\s*=\s*([\d.]+)", said, re.M)) and float(m[1])), None)
    if drawings:
        named = ", ".join(drawings)
        r.odd[f"layers that hold drawings, left out (the edge of the board is the job's profile): {named}"] = 1
    job = Job(step, layers, outline, thick / INCH if thick and thick > 20 else thick, *_nets(r, home), +r.odd)  # some write mm and do not say so
    _mill(job)
    if not (board := job.inside).is_empty:
        _trim(job, board, planes)
    if planes:
        if board.is_empty:
            raise ValueError(f"the copper layer {planes[0]} is drawn in the negative, and the job has no outline of the board to take it from")
        job.odd["copper layers drawn in the negative: the board without what is drawn there"] = len(planes)
        job.owners = {key: owner for key, owner in job.owners.items() if key[0] not in planes}  # these are of what isolates them
        for layer in job.layers:
            if layer.name in planes:
                layer.features = [Feature("area", True, {}, area=part) for part in shapely.get_parts(board.difference(layer.picture)) if part.area > SPOT]
                del layer.picture
    _adopt(job)
    for layer in job.layers:
        if layer.name in planes:
            _hold(job, layer)
    return job


def _mill(job: Job) -> None:
    """What the lines of a milling layer are that no net data names. As wide as a tool they are slots. A thin one is the edge of a
    cut-out, and so are the arcs with which EasyEDA draws a round hole on a drill layer."""
    board = job.inside
    rings: list[tuple[Run, ...]] = []
    for layer in job.layers:
        loose: list[tuple[int, Feature, list[Run]]] = []
        for nth, f in enumerate(layer.features if layer.kind in ("DRILL", "ROUT") else ()):
            if f.kind == "line" and (layer.name, nth) not in job.owners and (layer.kind == "ROUT" or f.pen < TOOL or f.runs[0][2]):
                job.paths.add((layer.name, nth))
                spot = shapely.Point(middle(*f.runs[0]))
                if (board.is_empty or board.contains(spot) and board.boundary.distance(spot) > f.pen / 2 + SPOT) and (
                        f.pen >= TOOL or math.dist(f.runs[0][0], f.runs[0][1]) > SPOT):
                    loose.append((nth, f, [*f.runs]))
        while loose:
            chain = [loose.pop()]
            runs = chain[0][2]
            while math.dist(runs[0][0], runs[-1][1]) > SPOT and (
                    onward := next(((i, turned) for i, (*_, own) in enumerate(loose) for turned in (False, True)
                                    if math.dist(runs[-1][1], own[-1][1] if turned else own[0][0]) <= SPOT), None)):
                chain.append(loose.pop(onward[0]))
                more = chain[-1][2]
                runs = [*runs, *([(b, a, -bow) for a, b, bow in more[::-1]] if onward[1] else more)]
            if math.dist(runs[0][0], runs[-1][1]) <= SPOT and len(around := line_of(runs)) > 3 and (
                    shapely.Polygon(around).area > SPOT * shapely.LineString(around).length):
                rings.append((*runs[:-1], (runs[-1][0], runs[0][0], runs[-1][2])))
                job.odd["cut-outs of which only the milled path is there: its line is taken for their edge"] += 1
            elif len(thin := [f for _, f, _ in chain if f.pen < TOOL]):
                job.odd["thin lines on a milling layer that enclose nothing, left out"] += len(thin)
            else:
                job.paths -= {(layer.name, nth) for nth, *_ in chain}
    for ring in sorted(rings, key=lambda ring: -shapely.Polygon(line_of(ring)).area):
        job.outline.append((not job.outline, ring))


def _trim(job: Job, board: BaseGeometry, planes: list[str]) -> None:
    """Leave out what Altium can add to every layer alike, copper and mask and silkscreen: the frame and title of a sheet, the
    board's edge. Without a silkscreen, where a land may lie on all layers too, only what is off the board or along its edge."""
    edge = board.boundary.buffer(SPOT)
    shapely.prepare([board, edge])
    layers = [layer for layer in job.layers if layer.kind in (*COPPER, *SIDES) and layer.name not in planes]
    silk = any(layer.kind == "SILK_SCREEN" for layer in layers)
    alike: dict[bytes, list[tuple[Layer, int]]] = defaultdict(list)
    for layer in layers:
        for nth, f in enumerate(layer.features):
            if (layer.name, nth) not in job.owners and not f.covers.is_empty:
                alike[f.covers.wkb].append((layer, nth))
    for places in alike.values():
        f = places[0][0].features[places[0][1]]
        if len({layer.name for layer, _ in places}) == len(layers) and (
                silk or not board.intersects(f.covers) or f.kind == "line" and edge.covers(shapely.LineString(line_of(f.runs)))):
            for layer, nth in places:
                layer.features[nth] = replace(layer.features[nth], kind="area", area=shapely.MultiPolygon())  # the others keep their numbers
            job.odd["things drawn on every layer alike, a frame or the board's edge, left out"] += 1


def _adopt(job: Job) -> None:
    """Give what the net data leaves out an owner: a plated hole is of what its lands are, other copper is of the net it touches."""
    lands: dict[tuple[int, int], list[tuple[Point, tuple[str, int]]]] = defaultdict(list)
    copper, keys = [], []
    for level, layer in enumerate(job.copper):
        for nth, f in enumerate(layer.features):
            if f.dark and not f.covers.is_empty:
                keys.append((layer.name, nth))
                copper.append(([level], f.covers))
            if (f.kind == "pad" or f.kind == "line" and job.owners.get((layer.name, nth), ("", ("",)))[1][0] == "pin") and (layer.name, nth) in job.owners:
                at = f.at if f.kind == "pad" else middle(*f.runs[0])  # so Fusion draws a land that is an oval
                lands[round(at[0] * 50), round(at[1] * 50)].append((at, (layer.name, nth)))
    order = [layer.name for layer in job.copper]
    for key, hole in job.holes.items():
        x, y = round(hole.at[0] * 50), round(hole.at[1] * 50)
        near = [land for i in (-1, 0, 1) for j in (-1, 0, 1) for at, land in lands.get((x + i, y + j), ()) if math.dist(at, hole.at) <= SPOT]
        if key not in job.owners and near:
            job.owners[key] = job.owners[near[0]]
        if hole.plated:
            keys.append(key)
            copper.append((range(order.index(hole.span[0]), order.index(hole.span[1]) + 1), hole.area))
    if all(key in job.owners for key in keys):
        return
    piece = connectivity.pieces(copper)
    nets: dict[int, set[str]] = defaultdict(set)
    for which, key in zip(piece, keys):
        if net := job.owners.get(key, ("",))[0]:
            nets[which].add(net)
    for nth, (which, key) in enumerate(zip(piece, keys)):
        if key not in job.owners and len(nets[which]) == 1:
            job.owners[key] = next(iter(nets[which])), ("copper", -nth)


def _hold(job: Job, layer: Layer) -> None:
    """A land within the copper of a plane for each hole that it joins: EasyEDA joins none by the wall of the hole alone."""
    order = [each.name for each in job.copper]
    lands = {(round(f.at[0], 2), round(f.at[1], 2)): f for each in job.copper[::-1] for nth, f in enumerate(each.features) if f.kind == "pad" and (each.name, nth) in job.owners}
    areas = [(f.covers, job.owners.get((layer.name, nth), ("",))[0]) for nth, f in enumerate(layer.features)]
    tree = shapely.STRtree([area for area, _ in areas])
    for key, hole in job.holes.items():
        if not hole.plated or not order.index(hole.span[0]) <= order.index(layer.name) <= order.index(hole.span[1]) or not (owner := job.owners.get(key)):
            continue
        for area in (areas[i][0] for i in tree.query(hole.area, predicate="within") if areas[i][1] == owner[0] != ""):
            land = lands.get((round(hole.at[0], 2), round(hole.at[1], 2)))
            if land is None or not area.covers(land.covers):
                ring = area.boundary.distance(hole.area) - SPOT
                size = hole.size[0] + 2 * ring, hole.size[1] + 2 * ring
                shape = shapely.Polygon(_ring(min(size) / 2, *size, "1234", True))
                land = Feature("pad", True, {}, at=hole.at, symbol=Symbol("oval", size, min(size) / 2, shape), turn=-hole.turn) if ring > SPOT else None
            if land:
                layer.features.append(replace(land, said={}))
                job.owners[layer.name, len(layer.features) - 1] = owner


def _nets(r: _Reader, home: str) -> tuple[list[Part], dict[tuple[str, int], tuple[str, tuple[object, ...]]]]:
    """The parts, and of each feature the net and what it is a piece of."""
    data = r.text(home + "eda/data") or ""
    names: list[str] = []
    nets: list[str] = []
    mil = _unit(data, r.usual)
    owners: dict[tuple[str, int], tuple[str, tuple[object, ...]]] = {}
    packages: list[tuple[str, list[tuple[str, Point]], float]] = []
    piece: tuple[object, ...] = ()
    for line in data.split("\n"):
        f = line.partition(";")[0].split()
        if not f:
            continue
        if f[0] == "LYR":
            names = [n.lower() for n in f[1:]]
        elif f[0] == "NET":
            nets.append("" if f[1].upper() == "$NONE$" else f[1])
        elif f[0] == "SNT":
            piece = ("pin", f[2], int(f[3]), int(f[4])) if f[1] == "TOP" else ("via" if f[1] == "VIA" else "copper", len(owners))
        elif f[0] == "FID" and nets and int(f[2]) < len(names):
            owners[names[int(f[2])], int(f[3])] = nets[-1], piece
        elif f[0] == "PKG":
            packages.append((f[1], [], max(math.hypot(float(x), float(y)) for x in f[3:6:2] for y in f[4:7:2]) * mil))
        elif f[0] == "PIN" and packages:
            packages[-1][1].append((f[1], (float(f[3]) * mil, float(f[4]) * mil)))
    parts = []
    for side, under in (("top", False), ("bot", True)):
        text = r.text(f"{home}layers/comp_+_{side}/components") or ""
        mm = _unit(text, r.usual)
        for line in text.split("\n"):
            f = line.partition(";")[0].split()
            if f[:1] == ["CMP"]:
                package = packages[int(f[1])] if int(f[1]) < len(packages) else ("", [], 0.0)
                parts.append(Part(f[6], package[0], f[7] if len(f) > 7 else "", under, (float(f[2]) * mm, float(f[3]) * mm), float(f[4]), {}, [], package[2]))
            elif f[:1] == ["PRP"] and parts and (said := re.match(r"PRP\s+(\S+)\s+'(.*?)'", line)):
                parts[-1].said[said[1].replace("_", " ")] = said[2].strip()
            elif f[:1] == ["TOP"] and parts:
                nth, net = int(f[1]), int(f[6])
                name, drawn = package[1][nth] if nth < len(package[1]) else (str(nth + 1), None)
                parts[-1].pins.append(Pin(f[8] if len(f) > 8 else name, (float(f[2]) * mm, float(f[3]) * mm), nets[net] if 0 <= net < len(nets) else "", drawn))
    return parts, owners
