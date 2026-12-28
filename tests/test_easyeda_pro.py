"""EasyEDA Pro projects read as boards. The project below is written here by hand, row by row."""

import base64
import gzip
import json
import math
import random
import re
import sqlite3
import zipfile

import pytest

from easyeda_conv import easyeda_pro
from easyeda_conv.board_reader import Pad, read_board
from easyeda_conv.geom import Shape, distance
from easyeda_conv.schematic_reader import read_schematic

MIL = 0.0254
R0603 = [
    ["DOCTYPE", "FOOTPRINT", "1.8"],
    ["PAD", "e1", 0, "", 1, "1", -30, 0, 0, None, ["RECT", 32, 34, 0], [], 0, 0, 90, 1, 0, 2, 2, 0, 0, 0],
    ["PAD", "e2", 0, "", 1, "2", 30, 10, 0, None, ["RECT", 32, 34, 0], [], 0, 0, 90, 1, 0, 2, 2, 0, 0, 0],
    ["POLY", "e3", 0, "", 3, 6, [-50, 30, "L", 50, 30], 0],
    ["ATTR", "e4", 0, "", 3, None, None, "Footprint", "R0603", 0, 0, "default", 45, 6, 0, 0, 3, 0, 0, 0, 0, 0],
]
HEADER = [
    ["DOCTYPE", "FOOTPRINT", "1.8"],
    ["PAD", "e1", 0, "", 12, "1", 0, 0, 0, ["ROUND", 40, 40], ["ELLIPSE", 70, 70], [], 0, 0, 0, 1, 0, None, None, None, None, 0],
    ["PAD", "e2", 0, "", 12, "2", 100, 0, 0, ["SLOT", 60, 30], ["OVAL", 60, 100], [], 0, 0, 90, 1, 0, None, None, None, None, 0],
]


def board(footprint_attr=True, own=()):
    def part(cid, layer, x, y, rot, ref, fp, nets):
        rows = [["COMPONENT", cid, 0, layer, x, y, rot, {}, 0, None],
                ["ATTR", cid + "a", 0, cid, 3, x, y + 50, "Designator", ref, 0, 1, "default", 45, 6, 0, 0, 3, 0, 0, 0, 0, 0],
                ["ATTR", cid + "d", 0, cid, 3, None, None, "Device", "dev-" + fp, 0, 0, "default", 45, 6, 0, 0, 3, 0, 0, 0, 0, 0]]
        if footprint_attr:
            rows.append(["ATTR", cid + "f", 0, cid, 3, None, None, "Footprint", fp, 0, 0, "default", 45, 6, 0, 0, 3, 0, 0, 0, 0, 0])
        return rows + [["PAD_NET", cid, number, net, "x"] for number, net in nets.items()]

    rows = [list(r) for doc in own for r in doc]
    rows += [
        ["DOCTYPE", "PCB", "1.8"], ["HEAD", {"editorVersion": "2.2.47.7"}], ["CANVAS", 0, 0, "mm", 5, 5, 5, 5, 1, 1, 2, 0, 5],
        ["LAYER", 1, "TOP", "Top Layer", 3, "#f00", 1, "#700", 0.5], ["LAYER", 2, "BOTTOM", "Bottom Layer", 3, "#00f", 1, "#007", 0.5],
        ["LAYER", 15, "SIGNAL", "Inner1", 3, "#990", 1, "#440", 0.5], ["LAYER", 16, "SIGNAL", "Inner2", 0, "#080", 1, "#040", 0.5],
        ["LAYER", 11, "OUTLINE", "Board Outline Layer", 3, "#f0f", 1, "#707", 0.5],
        ["NET", "SIG", None, None, 1, None, 0, None], ["NET", "GND", None, None, 1, None, 0, None],
        ["RULE", "1", "clearance", 1, ["mm", [[6.0], [6.0, 6.0]]]], ["RULE", "3", "track", 1, ["mm", 5, 10, 100]],
        ["POLY", "e1", 0, "", 11, 10, ["R", 0, 1000, 2000, 1000, 0, 0], 0],
        ["VIA", "e2", 0, "SIG", "", 1000, 500, 12, 24, 0, None, None, 0, []],
        ["LINE", "e3", 0, "SIG", 1, 530, 510, 1000, 510, 10, 0], ["LINE", "e4", 0, "SIG", 1, 1000, 510, 1000, 500, 10, 0],
        ["LINE", "e5", 0, "SIG", 2, 1000, 500, 1500, 470, 10, 0], ["LINE", "e6", 0, "", 3, 0, 0, 100, 0, 6, 0],
        ["ARC", "e7", 0, "GND", 15, 100, 100, 200, 200, 90, 10, 0],
        ["POUR", "e8", 0, "GND", 2, 8, "POUR1", 1, [["R", 0, 1000, 2000, 1000, 0, 0]], ["SOLID", 8], 0, 0],
        ["POURED", "e9", "e8", 0, True, [[0, 100, "L", 200, 100, 200, 0, 0, 0, 0, 100]]],
        ["PAD", "e10", 0, "GND", 12, "1", 1800, 800, 0, ["ROUND", 36, 36], ["ELLIPSE", 60, 60], [], 0, 0, 0, 1, 0, None, None, None, None, 0, None, None, None, None, []],
    ]
    rows += part("c1", 1, 500, 500, 0, "R1", "fp-r", {"1": "GND", "2": "SIG"})
    rows += part("c2", 2, 1500, 500, 90, "R2", "fp-r", {"1": "SIG", "2": "GND"})
    rows += part("c3", 1, 300, 800, 0, "J1", "fp-j", {"1": "SIG", "2": "GND"})
    return rows


def text(rows):
    return "\n".join(json.dumps(r) for r in rows)


@pytest.fixture
def epro(tmp_path):
    path = tmp_path / "demo.epro"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({"pcbs": {"b1": "PCB1"}, "footprints": {"fp-r": {"title": "R0603"}}}))
        z.writestr("PCB/b1.epcb", text(board()))
        z.writestr("FOOTPRINT/fp-r.efoo", text(R0603))
        z.writestr("FOOTPRINT/fp-j.efoo", text(HEADER))
    return path


def pad(b, owner, number):
    return next(p for p in b.pads if p.owner == owner and p.number == number)


def near(a, b):
    return a == pytest.approx(b, abs=1e-6)


def test_the_board_comes_out_in_mm_with_parts_on_both_sides(epro):
    b = read_board(epro)
    assert b.layer_names == {0: "Top", 1: "Inner1", 2: "Bottom"}  # the inner layer the board does not use is left out
    assert sorted(b.parts) == [("J1", ""), ("R1", ""), ("R2", "")] and b.footprints["R2"] == ("R0603", True)
    assert near(pad(b, "R1", "2").at, (530 * MIL, 510 * MIL)) and pad(b, "R1", "2").layers == frozenset({0})
    # R2 is on the bottom, turned 90: its footprint is mirrored in Y first, so pad 1 (-30, 0) lands at (1500, 470)
    assert near(pad(b, "R2", "1").at, (1500 * MIL, 470 * MIL)) and pad(b, "R2", "1").layers == frozenset({2})
    assert near(pad(b, "R2", "2").at, (1510 * MIL, 530 * MIL)) and pad(b, "R2", "2").net == "GND"
    assert pad(b, "J1", "1").layers is None and pad(b, "J1", "1").hole == pytest.approx(40 * MIL)
    assert pad(b, "J1", "2").hole == pytest.approx(30 * MIL)  # a slot counts by its narrow side
    assert pad(b, "board", "1").net == "GND"
    via = next(p for p in b.pads if p.via)
    assert via.net == "SIG" and via.hole == pytest.approx(12 * MIL) and via.shape.radius == pytest.approx(12 * MIL)
    assert near(b.outline[0], (0.0, 1000 * MIL)) and len(b.outline) == 4
    assert b.clearances[None]["TraceToTrace"] == pytest.approx(6 * MIL) and b.sizes[None]["MinTrace"] == pytest.approx(5 * MIL)
    assert [(p.net, p.layer, p.poured, p.fill) for p in b.pours] == [("GND", 2, True, None)]
    assert any(layer == "Top Silk" and label.startswith("R1") for layer, _shape, label in b.strokes)
    assert any(t.owner == "R2" and t.text == "R2" for t in b.texts)


def test_traces_end_on_copper_of_their_net(epro):
    b = read_board(epro)
    sig = [s for s in b.segments if s.net == "SIG"]
    assert [(s.layer, round(s.width / MIL)) for s in sig] == [(0, 10), (0, 10), (2, 10)]
    assert len({s.trace for s in sig}) == 1  # three runs that meet end to end are one trace
    for point in (sig[0].a, sig[-1].b):  # the two free ends lie on R1 pad 2 and on R2's SIG pad on the other side
        assert any(p.net == "SIG" and p.part and distance(Shape((point,)), p.shape) < 0.3 for p in b.pads), point
    arc = [s for s in b.segments if s.net == "GND"]
    assert all(s.arc and s.layer == 1 for s in arc) and len(arc) == 9  # within 0.01 mm of the arc
    assert sum(s.length for s in arc) == pytest.approx(100 * MIL * 3.14159265 / 2, rel=1e-3)
    assert b.stats["arc_segments_as_chords"] == 1 and b.stats["bottom_components"] == 1


def test_the_editor_database_reads_the_same(tmp_path, epro):
    """A project database: packed documents, the footprint named by the device, one footprint changed on the board."""
    pack = lambda rows: "base64" + base64.b64encode(gzip.compress(text(rows).encode())).decode()  # noqa: E731
    wide = [["DOCTYPE", "FOOTPRINT", "1.8"], ["HEAD", {"uuid": "b1_c1", "title": "R0603"}],
            *[r for r in R0603 if r[0] == "PAD" and r[5] == "1"],
            ["PAD", "e2", 0, "", 1, "2", 30, 10, 0, None, ["RECT", 60, 34, 0], [], 0, 0, 90, 1, 0, 2, 2, 0, 0, 0]]
    path = tmp_path / "demo.eprj"
    db = sqlite3.connect(path)
    db.execute("create table documents (uuid, title, docType, dataStr)")
    db.execute("create table components (uuid, title, docType, dataStr)")
    db.execute("create table attributes (key, value, device_uuid)")
    db.execute("insert into documents values ('b1', 'PCB1', 3, ?)", (pack(board(footprint_attr=False, own=[wide])),))
    db.executemany("insert into components values (?, ?, 4, ?)", [("fp-r", "R0603", pack(R0603)), ("fp-j", "HDR", text(HEADER))])
    db.executemany("insert into attributes values ('Footprint', ?, ?)", [("fp-r", "dev-fp-r"), ("fp-j", "dev-fp-j")])
    db.commit()
    db.close()
    a, b = read_board(epro), read_board(path)
    assert [(p.owner, p.number, p.net, p.layers, p.at) for p in a.pads] == [(p.owner, p.number, p.net, p.layers, p.at) for p in b.pads]
    assert a.segments == b.segments and a.outline == b.outline
    box = lambda p: round((p.shape.box[2] - p.shape.box[0]) / MIL)  # noqa: E731
    assert box(pad(a, "R1", "2")) == 32 and box(pad(b, "R1", "2")) == 60 and box(pad(b, "R2", "2")) == 34


def test_a_file_that_is_no_project_is_refused(tmp_path):
    path = tmp_path / "x.epro"
    path.write_bytes(b"not a project")
    with pytest.raises(ValueError, match="not an EasyEDA Pro project"):
        read_board(path)


# --- sheets -----------------------------------------------------------------------------------------------------

def symbol(kind, pins, section=""):
    rows = [["DOCTYPE", "SYMBOL", "1.1"], ["HEAD", {"symbolType": kind}], ["PART", section, {"BBOX": [-10, -10, 10, 10]}]]
    for i, (number, x, y, turn) in enumerate(pins):
        rows += [["PIN", f"p{i}", 1, None, x, y, 10, turn, None, 0, 0, 1],
                 ["ATTR", f"p{i}n", f"p{i}", "NAME", f"P{number}", False, True, 0, 0, 0, "st", 0],
                 ["ATTR", f"p{i}u", f"p{i}", "NUMBER", number, False, True, 0, 0, 0, "st", 0],
                 ["ATTR", f"p{i}t", f"p{i}", "Pin Type", "Passive", False, False, 0, 0, 0, "st", 0]]
    return rows


TWO_PIN = symbol(2, [("1", -20, 0, 0), ("2", 20, 0, 180)], "R.1")
BENT = symbol(2, [("1", 0, 0, 0), ("2", 20, 10, 180)], "J.1")  # not symmetric: a mirror or a wrong turn moves pin 2
FLAG = symbol(18, [("1", 0, 0, 90)])
PORT = symbol(19, [("1", 0, 0, 0)])


def sheet():
    def comp(cid, section, x, y, rot, mirror, sym, **attrs):
        rows = [["COMPONENT", cid, section, x, y, rot, mirror, {}, 0], ["ATTR", cid + "s", cid, "Symbol", sym, None, None, None]]
        return rows + [["ATTR", cid + k, cid, k.replace("_", " "), v, None, None, None] for k, v in attrs.items()]

    rows = [["DOCTYPE", "SCH", "1.1"], ["HEAD", {"version": "2"}]]
    rows += comp("s1", "R.1", 100, 100, 0, 0, "sym-r", Designator="R1", Device="dev-fp-r")   # pins at (80,100) and (120,100)
    rows += comp("s2", "R.1", 300, 100, 90, 0, "sym-r", Designator="R2", Device="dev-fp-r")  # pins at (300,80) and (300,120)
    # J1 is turned 90 and mirrored: pin 2 (20, 10) turns to (-10, 20), mirrors to (10, 20): it lands at (210, 320)
    rows += comp("s3", "J.1", 200, 300, 90, 1, "sym-j", Designator="J1", Device="dev-fp-j")
    rows += comp("s4", "", 80, 100, 0, 0, "sym-flag", Global_Net_Name="GND", Name="GND")      # a flag right on R1 pin 1
    rows += comp("s5", "", 300, 150, 0, 0, "sym-flag", Global_Net_Name="GND", Name="GND")
    rows += comp("s6", "", 200, 250, 0, 0, "sym-port", Name="SIG")
    rows += comp("s7", "", 0, 0, 0, 0, "sym-frame")
    rows += [
        ["WIRE", "w1", [[120, 100, 200, 100], [200, 100, 300, 100], [300, 100, 300, 80]], "st", 0],  # R1.2 to R2.1
        ["ATTR", "w1n", "w1", "NET", "SIG", 0, 0, 0, 0, 0, "st", 0],
        ["WIRE", "w2", [[300, 120, 300, 150]], "st", 0], ["ATTR", "w2n", "w2", "NET", "", 0, 0, 0, 0, 0, "st", 0],  # R2.2 to the flag
        ["WIRE", "w3", [[200, 250, 200, 300]], "st", 0],  # the port to J1 pin 1
        ["WIRE", "w4", [[210, 320, 250, 320], [250, 320, 250, 150], [250, 150, 300, 150]], "st", 0],  # J1 pin 2 to GND
        ["WIRE", "w5", [[150, 100, 150, 400]], "st", 0], ["ATTR", "w5n", "w5", "NET", "FAR", 0, 0, 0, 0, 0, "st", 0],  # ends on w1's middle
    ]
    return rows


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "full.epro"
    devices = {"dev-fp-r": {"attributes": {"Footprint": "fp-r", "Value": "10k"}}, "dev-fp-j": {"attributes": {"Footprint": "fp-j"}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({
            "schematics": {"sch1": {"name": "Main", "sheets": [{"name": "Power", "id": 1, "uuid": "u1"}]}},
            "pcbs": {"b1": "PCB1"}, "boards": {"main": {"schematic": "sch1", "pcb": "b1"}}, "devices": devices,
            "footprints": {"fp-r": {"title": "R0603"}, "fp-j": {"title": "HDR"}}}))
        z.writestr("PCB/b1.epcb", text(board()))
        z.writestr("FOOTPRINT/fp-r.efoo", text(R0603))
        z.writestr("FOOTPRINT/fp-j.efoo", text(HEADER))
        z.writestr("SHEET/sch1/1.esch", text(sheet()))
        for name, rows in (("sym-r", TWO_PIN), ("sym-j", BENT), ("sym-flag", FLAG), ("sym-port", PORT),
                           ("sym-frame", [["DOCTYPE", "SYMBOL", "1.1"], ["HEAD", {"symbolType": 20}]])):
            z.writestr(f"SYMBOL/{name}.esym", text(rows))
    return path


def test_nets_are_worked_out_from_where_pins_and_wires_lie(project):
    sch = read_schematic(project)
    assert [s.name for s in sch.sheets.values()] == ["Power"]
    nets = {net.name: sorted(f"{sch.parts[p].refdes}.{sch.parts[p].pins[i].number}" for p, i in net.pins
                             if not sch.parts[p].port) for net in sch.nets}
    # FAR's wire ends on the middle of SIG's wire: one net, and it keeps one of the two names
    assert sorted(nets.values()) == [["J1.1", "R1.2", "R2.1"], ["J1.2", "R1.1", "R2.2"]]
    assert {name for name, pins in nets.items() if "R1.1" in pins} == {"GND"}
    assert sch.supply_names == {"GND"} and sch.stats["parts_without_symbol"] == []
    parts = {p.refdes: p for p in sch.parts.values() if not p.port}
    assert parts["R1"].value == "10k" and parts["R1"].pattern == "fp-r" and sch.patterns["fp-r"] == ("R0603", {"1": "1", "2": "2"})
    assert parts["J1"].pins[1].tip == pytest.approx((210 * 0.254, 320 * 0.254))
    assert sum(p.port for p in sch.parts.values()) == 3  # two flags and a port; the sheet's frame is no part
    wire = next(w for net in sch.nets for w in net.wires if w.points[0] == pytest.approx((120 * 0.254, 100 * 0.254)))
    assert wire.ends[0].kind == "Pin" and sch.parts[str(wire.ends[0].obj)].refdes == "R1" and wire.ends[1].kind == "Wire"


def test_a_section_without_pins_has_none(project, tmp_path):
    """A frame drawn as a section of its own is not taken for the first section that has pins."""
    more = {"SYMBOL/sym-j.esym": [["PART", "J.2", {}]], "SHEET/sch1/1.esch": [
        ["COMPONENT", "s8", "J.2", 500, 500, 0, 0, {}, 0], *(["ATTR", f"s8{key}", "s8", key, value, None, None, None]
                                                             for key, value in (("Symbol", "sym-j"), ("Designator", "J1")))]}
    path = tmp_path / "bare.epro"
    with zipfile.ZipFile(project) as old, zipfile.ZipFile(path, "w") as new:
        for name in old.namelist():
            new.writestr(name, old.read(name).decode() + "\n" + text(more.get(name, [])))
    assert {p.section: len(p.pins) for p in read_schematic(path).parts.values() if p.refdes == "J1"} == {"J.1": 2, "J.2": 0}


def test_an_outline_drawn_in_pieces_is_one_ring(tmp_path, epro):
    out = tmp_path / "pieces.epro"
    pieces = [["POLY", "o1", 0, "", 11, 4, [0, 0, "L", 2000, 0, 2000, 1000], 0], ["POLY", "o2", 0, "", 11, 4, [0, 1000, "L", 0, 2], 0],
              ["POLY", "o3", 0, "", 11, 4, [2000, 1000, "ARC", 30, 0, 1000], 0], ["POLY", "o4", 0, "", 11, 4, ["CIRCLE", 500, 500, 50], 0]]
    with zipfile.ZipFile(epro) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith(".epcb"):
                rows = [json.loads(line) for line in data.decode().splitlines()]
                data = text([r for r in rows if r[:2] != ["POLY", "e1"]] + pieces).encode()
            dst.writestr(item, data)
    b = read_board(out)
    xs, ys = zip(*b.outline)
    assert min(xs) == pytest.approx(0.0) and max(xs) == pytest.approx(2000 * MIL) and min(ys) == pytest.approx(0.0)
    assert max(ys) > 1000 * MIL and len(b.outline) > 5  # the arc bulges past its chord; the 2 mil gap at (0, 0) closes


def test_a_project_with_two_boards_asks_which(project, tmp_path):
    two = tmp_path / "two.epro"
    with zipfile.ZipFile(project) as src, zipfile.ZipFile(two, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "project.json":
                index = json.loads(data)
                index["pcbs"]["b2"] = "PCB2"
                index["schematics"]["sch2"] = {"name": "Other", "sheets": [{"name": "P1", "id": 1, "uuid": "u2"}]}
                index["boards"]["other"] = {"schematic": "sch2", "pcb": "b2"}
                data = json.dumps(index).encode()
            dst.writestr(item, data)
        dst.writestr("PCB/b2.epcb", text([r for r in board() if r[0] != "LINE"]))
        dst.writestr("SHEET/sch2/1.esch", text([r for r in sheet() if r[:2] != ["WIRE", "w1"]]))
    with pytest.raises(ValueError, match="holds 2 boards.*two.epro#PCB1"):
        read_board(two)
    boards, sheets = ([read(two.with_name(f"two.epro#{name}")) for name in ("PCB1", "pcb2")] for read in (read_board, read_schematic))
    assert len(boards[0].segments) > len(boards[1].segments)
    joined = [{(s.parts[p].refdes, i) for n in s.nets if len(n.pins) > 1 for p, i in n.pins} for s in sheets]
    assert joined[0] > joined[1]  # the second board's own sheet lacks a wire


# --- the archive of editor 3, and what else a board holds ------------------------------------------------------------

def stream(kind, uuid, meta, rows):
    """The rows above as editor 3 writes them: records with named fields, a sheet and a symbol with Y down."""
    out = [({"type": "DOCHEAD"}, {"docType": kind, "uuid": uuid}), ({"type": "META", "id": "META"}, meta)]
    for r in rows:
        t, f = r[0], None
        key = lambda *k: json.dumps([t, *k])  # noqa: E731, B023
        if kind in ("PCB", "FOOTPRINT"):
            if t == "LAYER":
                out.append(({"type": t, "id": key(r[1])}, {"layerType": r[2], "layerName": r[3], "use": bool(r[4] & 1)}))
            elif t == "COMPONENT":
                f = {"layerId": r[3], "x": r[4], "y": r[5], "angle": r[6], "attrs": {}}
            elif t == "ATTR":
                f = {"parentId": r[3], "layerId": r[4], "x": r[5], "y": r[6], "key": r[7], "value": r[8], "fontSize": 45, "strokeWidth": 6}
            elif t == "PAD":
                land = {"padType": "POLYGON", "path": r[10][1]} if r[10][0] == "POLY" else \
                    {"padType": r[10][0], "width": r[10][1], "height": r[10][2]}
                f = {"netName": r[3], "layerId": r[4], "num": r[5], "centerX": r[6], "centerY": r[7], "padAngle": r[8],
                     "hole": {"holeType": r[9][0], "width": r[9][1], "height": r[9][2]} if r[9] else None, "defaultPad": land}
            elif t == "PAD_NET":
                out.append(({"type": t, "id": key(r[1], r[2], "x")}, {"padNet": r[3]}))
            elif t == "VIA":
                f = {"netName": r[3], "centerX": r[5], "centerY": r[6], "holeDiameter": r[7], "viaDiameter": r[8]}
            elif t == "LINE":
                f = {"netName": r[3], "layerId": r[4], "startX": r[5], "startY": r[6], "endX": r[7], "endY": r[8], "width": r[9]}
            elif t == "ARC":
                f = {"netName": r[3], "layerId": r[4], "startX": r[5], "startY": r[6], "endX": r[7], "endY": r[8], "angle": r[9],
                     "width": r[10], "arcType": "DOT"}
            elif t == "REGION":
                f = {"layerId": r[3], "width": r[4], "prohibitType": r[5], "path": r[6], "regionType": "PROHIBIT"}
            elif t == "CANVAS":
                out.append(({"type": t, "id": t}, {"originX": r[1], "originY": r[2]}))
            elif t == "POLY":
                f = {"netName": r[3], "layerId": r[4], "width": r[5], "path": r[6]}
            elif t == "POUR":
                f = {"netName": r[3], "layerId": r[4], "width": r[5], "name": r[6], "order": r[7], "path": r[8]}
            elif t == "POURED":
                out.append(({"type": t, "id": key(r[2])}, {"pourFill": []}))
            elif t == "NET":
                out.append(({"type": t, "id": key(r[1])}, {"differentialName": r[5], "isPositiveNet": bool(r[6])}))
            elif t == "RULE" and r[1] == "1":
                out.append(({"type": t, "id": json.dumps([t, "SAFE", r[2]])}, {"ruleState": "DEFAULT" if r[3] else "NORMAL", "ruleContext": {"safeSpacing": [{"content": r[4][1]}]}}))
            elif t == "RULE":
                out.append(({"type": t, "id": json.dumps([t, "TRACK", r[2]])}, {"ruleState": "DEFAULT" if r[3] else "NORMAL", "ruleContext": {"track": {"content": [{"stroMin": r[4][1]}]}}}))
        elif kind == "SYMBOL":
            if t == "PIN":
                f = {"partId": "S.1", "x": r[4], "y": -r[5], "length": r[6], "rotation": r[7]}
            elif t == "ATTR":
                f = {"parentId": r[2], "key": {"NUMBER": "Pin Number", "NAME": "Pin Name"}.get(r[3], r[3]), "value": r[4]}
        elif t == "COMPONENT":
            f = {"partId": r[2] or "pid1", "x": r[3], "y": -r[4], "rotation": r[5], "isMirror": bool(r[6])}
        elif t == "ATTR":
            f = {"parentId": r[2], "key": r[3], "value": r[4]}
        elif t == "WIRE":
            out.append(({"type": t, "id": r[1]}, {}))
            out += [({"type": "LINE", "id": f"{r[1]}-{i}"}, {"lineGroup": r[1], "startX": a, "startY": -b, "endX": c, "endY": -d})
                    for i, (a, b, c, d) in enumerate(r[2])]
        if f is not None:
            out.append(({"type": t, "id": r[1]}, f))
    return "".join(f"{json.dumps(h)}||{json.dumps(f)}|\n" for h, f in out)


def whole_stream():
    rows = board()
    # a second rule set of each kind that is not the default: it must not take the default's place
    rows += [["RULE", "1", "wide", 0, ["mm", [[20.0]]]], ["RULE", "3", "wide", 0, ["mm", 30]]]
    parts = [stream("BOARD", "pair1", {"title": "main"}, []), stream("SCH", "sch1", {"title": "Main", "board": "pair1"}, []),
             stream("PCB", "b1", {"title": "PCB1", "board": "pair1"}, rows),
             stream("PCB", "b2", {"title": "PCB1_1", "board": ""}, rows),  # a copy of the board tied to no schematic
             stream("SCH_PAGE", "u1", {"title": "Power", "schematic": "sch1", "zIndex": 1}, sheet()),
             stream("FOOTPRINT", "fp-r", {"title": "R0603"}, R0603), stream("FOOTPRINT", "fp-j", {"title": "HDR"}, HEADER),
             stream("DEVICE", "dev-fp-r", {"title": "R", "attributes": {"Footprint": "fp-r", "Value": "10k"}}, []),
             stream("DEVICE", "dev-fp-j", {"title": "J", "attributes": {"Footprint": "fp-j"}}, []),
             stream("SYMBOL", "sym-frame", {"title": "frame", "docType": 20}, [])]
    parts += [stream("SYMBOL", name, {"title": name, "docType": kind}, sym)
              for name, kind, sym in (("sym-r", 2, TWO_PIN), ("sym-j", 2, BENT), ("sym-flag", 18, FLAG), ("sym-port", 19, PORT))]
    return "".join(parts)


def test_the_archive_of_editor_3_reads_as_the_same_project(project, tmp_path):
    path = tmp_path / "full.epro2"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("full.epru", whole_stream())
    old, new = read_board(project), read_board(tmp_path / "full.epro2#PCB1")
    facts = lambda b: sorted((p.owner, p.number, p.net or "", tuple(sorted(p.layers or ())), p.at, round(p.hole, 6)) for p in b.pads)  # noqa: E731
    assert facts(new) == facts(old) and new.outline == old.outline and len(new.pours) == 1
    assert new.segments == old.segments and any(s.arc for s in new.segments)
    assert new.clearances == old.clearances and new.sizes == old.sizes
    nets = lambda s: sorted((n.name, sorted((s.parts[p].refdes, s.parts[p].pins[i].number) for p, i in n.pins)) for n in s.nets)  # noqa: E731
    assert nets(read_schematic(tmp_path / "full.epro2#PCB1")) == nets(read_schematic(project))


def test_a_folder_of_files_reads_as_the_archive(project, tmp_path):
    """An .eprj3: a file for each page and each board, and Y up on the sheets and in the symbols."""
    docs = re.split(r'(?m)^(?=\{"type": "DOCHEAD"\})', whole_stream())[1:]

    def up(doc):
        found = []
        for line in doc.splitlines():
            head, _, fields = line.partition("||")
            f = json.loads(fields.rstrip("|"))
            if any(k in f for k in ("y", "startY")):
                f = {k: -v if k in ("y", "startY", "endY") else v for k, v in f.items()} | {"yAxisDirection": "up"}
            found.append(f"{head}||{json.dumps(f)}|")
        return "\n".join(found) + "\n"

    of = lambda *kinds: [d for d in docs if json.loads(d.splitlines()[0].partition("||")[2].rstrip("|"))["docType"] in kinds]  # noqa: E731
    files = {"demo.eprj3": json.dumps({"name": "demo", "format": "folder", "config": {"defaultSheet": ""}}),
             "sch/Main/Main.ecfg": of("SCH")[0], "sch/Main/Power.esch2": "".join([*map(up, of("SYMBOL")), *of("FOOTPRINT", "DEVICE"), *map(up, of("SCH_PAGE"))]),
             "pcb/PCB1.epcb2": "".join([*of("FOOTPRINT"), of("PCB")[0]])}
    for name, text_ in files.items():
        (tmp_path / "three" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "three" / name).write_text(text_)
    here, there = (read_schematic(p) for p in (project, tmp_path / "three" / "demo.eprj3"))
    pins = lambda s: {(p.refdes, q.number): q.net for p in s.parts.values() for q in p.pins}  # noqa: E731
    assert pins(here) == pins(there) and any(pins(there).values())
    here, there = read_board(project), read_board(tmp_path / "three" / "demo.eprj3")
    assert [(p.owner, p.number, p.at) for p in here.pads if p.part] == [(p.owner, p.number, p.at) for p in there.pads if p.part]
    page = tmp_path / "three" / "sch" / "Main" / "Power.esch2"
    page.write_text(page.read_text() + "\n")
    assert read_board(tmp_path / "three" / "demo.eprj3").source_sha256 != there.source_sha256  # a change in any file is another revision


def test_copper_fills_and_declared_pairs_are_read(tmp_path):
    rows = board() + [["FILL", "e90", 0, "GND", 1, 0.2, 0, [["R", 1700, 300, 100, 50, 0, 0]], 0],
                      ["FILL", "e91", 0, "", 3, 0.2, 0, [["R", 0, 0, 10, 10, 0, 0]], 0],  # silk: no copper
                      ["REGION", "e92", 0, 1, 0.2, [5], [["R", 100, 900, 50, 50, 0, 0]], 0],
                      ["REGION", "e93", 0, 2, 0.2, [7], [["R", 100, 900, 50, 50, 0, 0]], 0],  # no pours here: tracks may pass
                      ["NET", "USB_P", None, None, 1, "USB", 1, None], ["NET", "USB_N", None, None, 1, "USB", 0, None]]
    path = tmp_path / "more.epro"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({"pcbs": {"b1": "PCB1"}}))
        z.writestr("PCB/b1.epcb", text(rows))
        z.writestr("FOOTPRINT/fp-r.efoo", text(R0603))
        z.writestr("FOOTPRINT/fp-j.efoo", text(HEADER))
    b = read_board(path)
    copper = [p for p in b.pads if p.copper]
    assert [(p.net, p.layers) for p in copper] == [("GND", frozenset({0}))] and b.stats["copper_shapes"] == 1
    assert copper[0].shape.filled and copper[0].shape.box == pytest.approx((1700 * MIL, 250 * MIL, 1800 * MIL, 300 * MIL))
    assert b.diff_pairs == [("USB_P", "USB_N", 0.0)]
    assert [(on, area.box) for on, area in b.keepouts] == [(frozenset({0}), pytest.approx((100 * MIL, 850 * MIL, 150 * MIL, 900 * MIL)))]


def test_the_database_of_editor_4_names_the_sheets_of_each_board(tmp_path):
    """An .eprj2: the same tables, plus the project's structure, which ties a board to its schematic."""
    from easyeda_conv import easyeda_pro
    path = tmp_path / "v4.eprj2"
    db = sqlite3.connect(path)
    db.execute("create table documents (uuid, title, docType, dataStr)")
    db.execute("create table components (uuid, title, docType, dataStr)")
    db.execute("create table attributes (key, value, device_uuid)")
    db.execute("create table project_structures (ticket, structure)")
    db.executemany("insert into documents values (?, ?, ?, ?)", [
        ("b1", "pcb1", 3, text(board())), ("b2", "pcb2", 3, text(board())),
        ("u1", "main", 1, text(sheet())), ("u2", "other", 1, text([["DOCTYPE", "SCH", "1.1"]]))])
    db.execute("insert into project_structures values (1, ?)", (json.dumps({
        "schematics": {"s1": {"board": "pair1"}, "s2": {"board": "pair2"}},
        "sheets": {"u1": {"schematic_uuid": "s1", "zIndex": 1}, "u2": {"schematic_uuid": "s2", "zIndex": 1}},
        "pcbs": {"b1": {"board": "pair1"}, "b2": {"board": ""}}}),))
    db.commit()
    db.close()
    assert easyeda_pro.is_project(path)
    project = easyeda_pro.load(path)
    assert project.pairs == {"b1": "s1"} and easyeda_pro._sheets_of(project, "pcb1") == ["s1/0001-u1"]


# --- the saved history of editor 4 -----------------------------------------------------------------------------------

def test_the_history_cipher_is_aes_128_gcm():
    from easyeda_conv.easyeda_history import Gcm
    # test cases 1 and 2 of the GCM specification; the editor itself uses nonces of 16 bytes
    assert Gcm(bytes(16)).encrypt(bytes(12), b"").hex() == "58e2fccefa7e3061367f1d57a4e7455a"
    assert Gcm(bytes(16)).encrypt(bytes(12), bytes(16)).hex() == "0388dace60b6a392f328c2b971b2fe78ab6e47d42cec13bdf53a67b21257bddf"
    gcm = Gcm(bytes(range(16)))
    for size in (0, 1, 15, 16, 17, 1000):
        data = bytes(i % 251 for i in range(size))
        assert gcm.decrypt(bytes(range(16)), gcm.encrypt(bytes(range(16)), data)) == data
    closed = bytearray(gcm.encrypt(bytes(16), b"some records"))
    closed[3] ^= 1
    with pytest.raises(ValueError, match="damaged"):
        gcm.decrypt(bytes(16), bytes(closed))


SAVES = [("aa" * 16, None, 0), ("bb" * 16, "aa" * 16, 2)]  # id, the save before it, how many more pieces it took


def history_project(path, first, *later):
    """An .eprj2 as editor 4 leaves it: `documents` as they were once, the saves in the history. `later` are the pieces
    of the second save, up to three."""
    from easyeda_conv.easyeda_history import Gcm
    db = sqlite3.connect(path)
    db.execute("create table documents (uuid, title, docType, dataStr)")
    db.execute("insert into documents values ('b1', 'PCB1', 3, ?)", (text([r for r in board() if r[0] != "LINE"]),))  # out of date
    db.execute("create table components (uuid, title, docType, dataStr)")
    db.execute("create table attributes (key, value, device_uuid)")
    db.execute("create table projects (uuid, branch_uuid)")
    db.execute("insert into projects values ('p', 'br-1')")
    db.execute("create table branches (uuid, history_uuid, node)")
    db.execute("create table history_data (id integer primary key, uuid unique, history_uuid, dataStr)")
    db.execute("create table project_history_br_1 (id integer primary key, uuid, parent, snapshot, key, num integer default 0)")
    db.executemany("insert into branches values (?, ?, ?)", [("start", None, 1), ("br-1", ("bb" if later else "aa") * 16, 0)])
    for (entry, parent, _), pieces in zip(SAVES, ([first], list(later))):
        if pieces:
            db.execute("insert into project_history_br_1 (uuid, parent, key, num) values (?, ?, ?, ?)",
                       (entry, parent, "0f" * 16, len(pieces) - 1))
        for n, piece in enumerate(pieces):
            data = base64.b64encode(Gcm(b"\x0f" * 16).encrypt(bytes.fromhex(entry), gzip.compress(piece.encode()))).decode()
            db.execute("insert into history_data (uuid, history_uuid, dataStr) values (?, ?, ?)",
                       (entry if n == 0 else f"{entry}-{n}", entry, data))
    db.commit()
    db.close()
    return path


def head(uuid, *rest):
    return "\n".join([f'{{"type":"DOCHEAD","ticket":900}}||{{"docType":"PCB","uuid":"{uuid}"}}|', *rest])


def test_a_project_saved_in_editor_4_is_read_from_its_history(project, tmp_path):
    plain = history_project(tmp_path / "one.eprj2", whole_stream())
    old, new = read_board(project), read_board(tmp_path / "one.eprj2#PCB1")
    assert new.segments == old.segments and new.clearances == old.clearances and new.sizes == old.sizes
    assert len(read_schematic(tmp_path / "one.eprj2#PCB1").nets) == len(read_schematic(project).nets)
    assert plain.exists()
    later = history_project(
        tmp_path / "more.eprj2", whole_stream(),
        head("b1", '{"type":"LINE","ticket":901,"id":"e5"}||'),  # taken out; the editor writes no closing bar here
        head("b1", '{"type":"VIA","ticket":902,"id":"e2"}||{"netName":"SIG","centerX":900,"centerY":500,"holeDiameter":12,"viaDiameter":24}|'),
        head("b2", '{"type":"DELETE_DOC","ticket":903,"id":"DELETE_DOC"}||{"isDelete":true}'))
    b = read_board(later)  # one board is left: no name is needed
    assert len(b.segments) == len(old.segments) - 1 and not any(s.net == "SIG" and s.layer == 2 for s in b.segments)
    assert [p.at for p in b.pads if p.via] == [pytest.approx((900 * MIL, 500 * MIL))]


def test_a_history_with_a_hole_is_refused(tmp_path):
    path = history_project(tmp_path / "hole.eprj2", whole_stream(), head("b1"))
    db = sqlite3.connect(path)
    db.execute("delete from history_data where uuid = ?", ("aa" * 16,))
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="history lacks the save"):
        read_board(tmp_path / "hole.eprj2#PCB1")


def test_a_part_stands_on_its_footprints_origin(epro, tmp_path):
    moved = [R0603[0], ["CANVAS", 40, -15, "mm"], *R0603[1:]]
    path = tmp_path / "origin.epro"
    with zipfile.ZipFile(epro) as old, zipfile.ZipFile(path, "w") as z:
        for item in old.infolist():
            z.writestr(item, text(moved) if item.filename == "FOOTPRINT/fp-r.efoo" else old.read(item.filename))
    was, now = pad(read_board(epro), "R1", "1").at, pad(read_board(path), "R1", "1").at
    assert now == pytest.approx((was[0] - 40 * MIL, was[1] + 15 * MIL))


def test_lands_differ_from_layer_to_layer(epro, tmp_path):
    rows = board() + [["LAYER", 15, "SIGNAL", "Inner1", 1], ["LAYER", 16, "SIGNAL", "Inner2", 1]]
    text_ = "".join([stream("PCB", "b1", {"title": "PCB1"}, rows), stream("FOOTPRINT", "fp-r", {"title": "R0603"}, R0603),
                     stream("FOOTPRINT", "fp-j", {"title": "HDR"}, HEADER)])
    square = {"padType": "RECT", "width": 80, "height": 80, "radius": 0}
    hole = {"padType": "ELLIPSE", "width": 40, "height": 40}
    special = [{"startLayer": 2, "endLayer": 2, "pad": square}, {"startLayer": 16, "endLayer": 16, "pad": hole}]
    text_ = re.sub(r'(\{"type": "PAD", "id": "e1"\}\|\|\{"netName": "", "layerId": 12, )', lambda m: f'{m[1]}"specialPad": {json.dumps(special)}, ', text_)
    text_ = re.sub(r'(\{"type": "PAD", "id": "e2"\}\|\|\{"netName": "", "layerId": 12, )', r'\1"unusedInnerLayers": [15], ', text_)
    stream_file(tmp_path / "lands.epro2", text_)
    pads = {p.number: p for p in read_board(tmp_path / "lands.epro2").pads if p.owner == "J1"}
    assert {i: land and near(land.box[2] - land.box[0], 80 * MIL) for i, land in pads["1"].lands.items()} == {2: None, 3: True}
    assert pads["1"].layers is None and pads["2"].lands == {1: None}


def test_a_margin_next_to_one_the_record_gives(tmp_path):
    """As the editor's own Gerbers have it: a pad's missing margins are 0 next to one that is there, a via has both or neither."""
    land = [None, ["RECT", 30, 30, 0], [], 0, 0, 0, 1, 0]
    rows = board() + [["RULE", "9", "mask", 1, ["mm", 2, 2, 3, 3]], ["RULE", "8", "paste", 1, ["mm", -1, -1]],
                      ["VIA", "v1", 0, "A", "", 100, 500, 12, 24, 0, None, 5], ["VIA", "v2", 0, "B", "", 200, 500, 12, 24, 0, -1000, 5],
                      ["PAD", "p1", 0, "GND", 1, "7", 1700, 800, 0, *land, 4, None, None, None], ["PAD", "p2", 0, "GND", 1, "8", 1600, 800, 0, *land, *[None] * 4],
                      ["PAD", "p3", 0, "GND", 12, "9", 1500, 800, 0, ["ROUND", 20, 20], *land[1:], -1000, None, 0, 0]]
    with zipfile.ZipFile(tmp_path / "margins.epro", "w") as z:
        z.writestr("project.json", json.dumps({"pcbs": {"b1": "PCB1"}, "footprints": {"fp-r": {"title": "R0603"}}}))
        z.writestr("PCB/b1.epcb", text(rows))
        z.writestr("FOOTPRINT/fp-r.efoo", text(R0603))
        z.writestr("FOOTPRINT/fp-j.efoo", text(HEADER))
    found = {p.number or p.net: tuple(None if v is None else round(v / MIL, 6) for v in p.openings) for p in read_board(tmp_path / "margins.epro").pads
             if p.via or p.owner == "board"}
    assert found == {"SIG": (3, 3, None, None), "A": (3, 3, None, None), "B": (None, 5, None, None), "1": (2, 2, None, None),
                     "7": (4, None, 0, None), "8": (2, None, -1, None), "9": (None, 0, None, None)}


def test_the_keep_outs_of_a_stream_are_read(tmp_path):
    ring = [["R", 100, 900, 50, 50, 0, 0]]
    rows = board() + [["REGION", "k1", 0, 1, 0.2, ["TRACK", "FILL"], ring], ["REGION", "k2", 0, 12, 0.2, [5], ring],
                      ["REGION", "k3", 0, 2, 0.2, ["COPPER"], ring]]  # pours alone are kept out: tracks may pass
    path = tmp_path / "keep.epro2"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("keep.epru", stream("PCB", "b1", {"title": "PCB1"}, rows))
    assert [on for on, _ in read_board(path).keepouts] == [frozenset({0}), None]


def stream_file(path, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("x.epru", text)
    return path


def test_a_log_is_read_whatever_order_and_names_it_has(project, tmp_path):
    from easyeda_conv import easyeda_pro
    log = whole_stream() + "\n".join([
        head("b2", '{"type":"DELETE_DOC","ticket":901,"id":"DELETE_DOC"}||'),
        '{"type":"EDIT_HEAD","ticket":902}||{"editVersion":"4"}|', '{"type":"LINE","ticket":903,"id":"e5"}||',  # after a deleted board
        '{"type":"DOCHEAD","ticket":904}||{"docType":"SCH_PAGE","uuid":"u1"}|',
        '{"type":"WIRE","ticket":905,"id":"w1"}||', '{"type":"WIRE","ticket":906,"id":"w1"}||{}|',  # taken out and put back
        head("b1", '{"type":"NET","ticket":907,"id":"[\\"NET\\",\\"A||B\\"]"}||{"note":"one\u2028two"}|')])
    path = stream_file(tmp_path / "log.epro2", log)
    assert list(easyeda_pro.load(path).boards) == ["b1"]
    pins = lambda f: sorted((n.name, len(n.pins)) for n in read_schematic(f).nets)  # noqa: E731
    assert pins(path) == pins(project)
    plain = stream_file(tmp_path / "plain.epro2", whole_stream().replace('"ruleState": "DEFAULT", ', ""))
    assert read_board(tmp_path / "plain.epro2#PCB1").clearances and plain.exists()


@pytest.mark.parametrize("damage", ["update branches set history_uuid = null", "update projects set branch_uuid = 'start'",
                                    "update projects set branch_uuid = 'gone'", "drop table project_history_br_1",
                                    "update project_history_br_1 set key = null"])
def test_a_history_that_cannot_be_followed_is_never_replaced_by_the_old_tables(tmp_path, damage):
    db = sqlite3.connect(history_project(tmp_path / "odd.eprj2", whole_stream()))
    db.execute(damage)
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="history"):
        read_board(tmp_path / "odd.eprj2#PCB1")


def test_the_runs_of_a_trace_come_head_to_tail_in_any_order_of_the_file(tmp_path):
    line = lambda x0, y0, x1, y1: ["LINE", "", 0, "SIG", 1, x0, y0, x1, y1, 10, 0]  # noqa: E731
    laid = [line(530, 510, 900, 510), line(900, 510, 910, 500), line(910, 500, 1200, 500), line(1200, 500, 1200, 700),
            line(1200, 700, 300, 700), line(1200, 700, 1200, 900)]  # a branch at 1200, 700
    rest = [r for r in board() if r[0] not in ("LINE", "ARC", "VIA")]
    seen = []
    for seed in range(6):
        rows, dice = list(laid), random.Random(seed)
        if seed:
            dice.shuffle(rows)
            rows = [r[:5] + r[7:9] + r[5:7] + r[9:] if dice.random() < 0.5 else r for r in rows]
        path = tmp_path / f"{seed}.epro"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("project.json", json.dumps({"pcbs": {"b1": "PCB1"}, "footprints": {}}))
            z.writestr("PCB/b1.epcb", text(rest + [[r[0], f"t{i}", *r[2:]] for i, r in enumerate(rows)]))
            z.writestr("FOOTPRINT/fp-r.efoo", text(R0603))
            z.writestr("FOOTPRINT/fp-j.efoo", text(HEADER))
        seen.append(read_board(path).segments)
    assert all(other == seen[0] for other in seen[1:]) and len({s.trace for s in seen[0]}) == 3
    assert all(one.trace != two.trace or near(one.b, two.a) for one, two in zip(seen[0], seen[0][1:]))


def test_an_arc_is_laid_within_a_hundredth_of_a_millimetre():
    for radius, count in ((0.5, 12), (2.54, 18), (50.0, 79)):  # small ones by 15 degrees
        points = easyeda_pro._arc((radius, 0.0), (-radius, 0.0), math.pi)
        assert len(points) == count + 1 and all(math.dist(p, (0, 0)) == pytest.approx(radius) for p in points)
        assert radius - min(math.hypot((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(points, points[1:])) < 0.01
    assert len(easyeda_pro._arc((0.0, 0.0), (0.0, 1e-4), 2 * math.pi)) <= 1001  # nothing real, and no endless list


def test_a_distance_is_a_plain_number_and_the_quick_way_gives_the_same():
    dice = random.Random(1)
    spot = lambda: (dice.uniform(-3, 3), dice.uniform(-3, 3))  # noqa: E731
    for _ in range(200):
        a, b = (Shape(tuple(spot() for _ in range(dice.choice((1, 2)))), dice.uniform(0, 0.5)) for _ in range(2))
        assert distance(a, b) == pytest.approx(max(0.0, a.bone.distance(b.bone) - a.radius - b.radius), abs=1e-12)
    square = Shape(((5.0, 0.0), (6.0, 0.0), (6.0, 1.0), (5.0, 1.0)), filled=True)
    assert type(distance(Shape(((0.0, 0.0),), 0.1), square)) is float and distance(Shape(((0.0, 0.0),), 0.1), square) == pytest.approx(4.9)


def test_a_pin_in_a_hole_with_copper_on_one_side_is_no_surface_mount_pad():
    round_, one_side = Shape(((0.0, 0.0),), 1.0), frozenset({1})
    assert Pad("J1", "1", "A", one_side, round_, (0.0, 0.0), 0.8).through and Pad("J1", "1", "A", None, round_, (0.0, 0.0), 0.8).through
    assert not Pad("R1", "1", "A", one_side, round_, (0.0, 0.0)).through and not Pad("via", "", "A", one_side, round_, (0.0, 0.0), 0.3, via=True).through
