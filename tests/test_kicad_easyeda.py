"""The KiCad -> EasyEDA Pro converter on a small project: a sheet used twice, two PWR_FLAGs, a hidden supply pin, a
keep-out inside a footprint. `importer.epro2` is what EasyEDA Pro 4.1.128's own importer made of the prepared copies,
`mini.xml` what KiCad 10 says of the nets, so neither program is needed here."""

import json
import math
import re
import subprocess
import zipfile
from collections import Counter
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from easyeda_conv import easyeda_editor, easyeda_pro, figures, kicad_easyeda
from easyeda_conv.board_reader import Pad, moved
from easyeda_conv.cli import main
from easyeda_conv.connectivity import copper_of, land_of, pieces
from easyeda_conv.easyeda_editor import _bare_pours, _open_ends, _without_doubled
from easyeda_conv.geom import CUT, Shape, keyholed, polygon_area, seamed, solid, transform
from easyeda_conv.kicad_board import MIL, _land, read_board
from easyeda_conv.kicad_easyeda import (KEY, TWIN, Copies, Mended, _records, _text, alike, as_on_sheets, board_off, bridges, check, contents, convert,
                                        read_source, told_apart, touching)
from easyeda_conv.sexpr import _one, parse
from easyeda_conv.xml_load import parse_xml

MINI = Path(__file__).parent / "fixtures" / "kicad_easyeda"
BOARD = MINI / "mini.kicad_pcb"
A, B = "/a/IN/1", "/b/IN/1"
NETS = {("R1", "1"): A, ("R1", "2"): "GND", ("R2", "1"): A, ("R2", "2"): "GND", ("R3", "1"): B, ("R3", "2"): "GND",
        ("U1", "1"): B, ("U1", "2"): "GND"}


def imported() -> str:
    with zipfile.ZipFile(MINI / "importer.epro2") as archive:
        return archive.read(next(n for n in archive.namelist() if n.endswith(".epru"))).decode()


@pytest.fixture
def tools(monkeypatch):
    """KiCad and EasyEDA replaced by what they said; the test may change EasyEDA's part."""
    said = {"stream": imported()}
    monkeypatch.setattr(kicad_easyeda, "netlist", lambda root, cli: parse_xml((MINI / "mini.xml").read_bytes()))
    monkeypatch.setattr(kicad_easyeda, "run_importer", lambda editor, copies, work: said["stream"])
    return said


def test_board_is_read_where_kicad_has_it():
    b = read_board(BOARD)
    pads = {(p.owner, p.number): p for p in b.pads if p.part}
    assert b.layer_names == {0: "F.Cu", 1: "B.Cu"} and len(pads) == 8  # the unplated hole has no pad
    assert pads["R2", "1"].at == pytest.approx((120, -109 - 2))  # turned by 90 degrees, Y up
    gate = pads["U1", "1"]  # its hole lies on the part, its land 0.4 below the hole
    assert gate.at == pytest.approx((110, -120)) and gate.hole == 0.8
    assert gate.shape.box == pytest.approx((109.2, -121.6, 110.8, -119.2))
    assert [len(ring) > 40 for ring in b.stats["cutouts"]] == [False, True]
    assert sorted((size, owner) for _, size, owner in b.holes) == [(0.3, "via"), (0.8, "U1"), (0.8, "U1"), (3.0, "H1")]
    assert sum(s.length for s in b.segments if s.arc) == pytest.approx(3.1416, abs=1e-3)
    assert [(on, area.box) for on, area in b.keepouts] == [(None, (125, -107, 131, -101))]
    assert [(p.net, p.layer, p.clearance) for p in b.pours] == [("GND", 0, 0.3)]


def test_importer_is_given_flat_pages(tools):
    before = {p.name: p.read_bytes() for p in MINI.iterdir()}
    source = read_source(BOARD, "", MINI)
    files = Copies(source).files
    assert list(files) == ["mini.kicad_pcb", "mini.kicad_sch", "easyconv page 1.kicad_sch", "easyconv page 2.kicad_sch"]
    used = [re.findall(r'\(reference "(\w+)"\)', files[n]) for n in list(files)[1:]]
    assert used == [["R1", "U1"], ["R2"], ["R3"]]  # flags are named by '#' and are not words
    trees = [parse(files[n]) for n in list(files)[1:]]
    assert not any(row[0] in ("sheet", "hierarchical_label") or row[0] == "symbol" and "PWR_FLAG" in str(row)
                   for tree in trees for row in tree if isinstance(row, list))
    ports = [re.findall(r'\(global_label "([^"]+)"', files[n]) for n in list(files)[1:]]
    assert ports[0] == [*ports[1], *ports[2]] and len(set(ports[0])) == 2  # one name for both ends, another for each use
    board = parse(files["mini.kicad_pcb"])
    assert sum(row[0] == "zone" for row in board if isinstance(row, list)) == 2
    assert "{slash}" not in files["mini.kicad_pcb"]
    assert {p.name: p.read_bytes() for p in MINI.iterdir()} == before


def test_project_holds_kicads_nets(tools, tmp_path):
    out = tmp_path / "mini.epro2"
    report = convert(BOARD, out, "", kicad_cli="kicad-cli")
    assert report["compared"]["pins"] == 8 and report["compared"]["keep-outs"] == 2 and report["compared"]["cut-outs"] == 1
    assert report["source_sheets_and_board_differ"] == []
    sheets = easyeda_pro.read_schematic(out)
    assert {(p.refdes, q.number): q.net for p in sheets.parts.values() if not p.port for q in p.pins} == NETS
    assert [s.name for s in sheets.sheets.values()] == ["mini", "a", "b"]
    with zipfile.ZipFile(out) as archive:
        records = _records(archive.read("mini.epru").decode())
    kinds = [f["docType"] for h, f in records if h["type"] == "DOCHEAD"]
    assert (kinds.count("SCH"), kinds.count("BOARD"), kinds.count("SCH_PAGE"), kinds.count("PCB")) == (1, 1, 3, 1)
    rules = {json.loads(h["id"])[1]: f["ruleContext"] for h, f in records
             if h["type"] == "RULE" and f["ruleState"] == "DEFAULT"}
    spacing = rules["SAFE"]["safeSpacing"][0]["content"]
    assert [round(v * 0.0254, 3) for v in (spacing[0][0], spacing[7][0], spacing[8][0])] == [0.15, 0.3, 0.4]
    assert next(f["nets"] for h, f in records if h["type"] == "NET_CLASS") == ["GND"]
    unfitted = {f["parentId"] for h, f in records if h["type"] == "ATTR" and f["key"] == "Add into BOM" and f["value"] == "no"}
    marks = [f["value"] for h, f in records if h["type"] == "ATTR" and f["key"] == "Designator" and f["parentId"] in unfitted]
    assert set(marks) >= {"U1"}  # DNP in KiCad
    assert {f["value"] for h, f in records if h["type"] == "ATTR" and f["key"] == "File"} >= {"mini.kicad_sch", "half.kicad_sch"}
    assert not [f["value"] for h, f in records if h["type"] == "ATTR" and f["valueVisible"] and str(f["value"]).startswith("#")]


def test_a_project_something_else_made_is_checked_by_what_its_nets_join(tools, tmp_path, monkeypatch):
    out, said = tmp_path / "mini.epro2", {f"{ref}.{number}": net for (ref, number), net in NETS.items()}
    convert(BOARD, out, "", kicad_cli="kicad-cli")
    monkeypatch.setattr(easyeda_editor, "netlist", lambda editor, project: said)
    look = lambda: check(BOARD, out, "", kicad_cli="kicad-cli")["differs"]  # noqa: E731
    assert look() == []
    records = _records(easyeda_pro.stream(out))
    for _, fields in records:  # another name for a net, wherever it is used, is no fault
        fields.update({key: "PWR_FLAG" for key in ("netName", "padNet") if (fields or {}).get(key) == "GND"})
    easyeda_pro.pack(out, "mini", _text(records))
    said.update({pin: "PWR_FLAG" for pin, net in said.items() if net == "GND"})
    assert look() == []
    track = next(f for h, f in records if h["type"] == "LINE" and "netName" in f and f["startX"] != f["endX"])
    track["startX"] += 4  # 0.1 mm
    easyeda_pro.pack(out, "mini", _text(records))
    assert [line.split(",")[0] for line in look()] == ["tracks: 1 missing", "tracks: 1 that the source does not have"]
    said["R3.1"] = "PWR_FLAG"  # the sheets now join a signal with the ground
    assert look()[-1] == f"sheets: 1 pins differ, such as R3.1: {B!r} in the source, 'GND' here"


def test_a_board_that_lies_elsewhere_as_a_whole_is_the_same(tools, tmp_path, monkeypatch):
    """The editor's own importer lays boards of Altium and Eagle at another place of the sheet."""
    source = read_source(BOARD, "", tmp_path)
    here = replace(source.sent, stats={**source.sent.stats, "bare": [("H1", (100.0, -100.0), 0.05, None)]})
    there = moved(here, -46.9, 181.2)
    assert kicad_easyeda.lies_off(here, there) == pytest.approx((-46.9, 181.2)) and board_off(here, there)
    assert not board_off(here, moved(there, 46.9, -181.2))
    assert kicad_easyeda.lies_off(here, here) == (0.0, 0.0)
    part = next(p.owner for p in here.pads if p.part)  # one part that lies elsewhere is no board that does
    assert kicad_easyeda.lies_off(here, replace(here, pads=[replace(p, at=(p.at[0] + 5, p.at[1])) if p.owner == part else p for p in here.pads])) == (0.0, 0.0)
    out, seen, read = tmp_path / "mini.epro2", [], easyeda_pro.read_board
    convert(BOARD, out, "", kicad_cli="kicad-cli")
    placed = lambda board: replace(board, stats={**board.stats, "origin": (25.4, 25.4)})  # noqa: E731
    monkeypatch.setattr(easyeda_editor, "netlist", lambda editor, project: {f"{ref}.{number}": net for (ref, number), net in NETS.items()})
    monkeypatch.setattr(easyeda_pro, "read_board", lambda project: placed(moved(read(project), 12.5, 3)))
    monkeypatch.setattr(kicad_easyeda.proof, "prove", lambda *given: seen.append(given[-1]) or [])
    report = check(BOARD, out, "", kicad_cli="kicad-cli", proven=True)
    assert report["differs"] == [] and report["whole_board_off_mm"] == [12.5, 3.0] and seen == [pytest.approx((12.5 - 25.4, 3 - 25.4))]


def test_what_kicad_itself_finds_too_near_in_the_source(tools, tmp_path, monkeypatch):
    source = read_source(BOARD, "kicad-cli", tmp_path)
    found = [{"type": kind, "severity": "error"} for kind in ("hole_clearance", "clearance", "hole_clearance", "silk_overlap")]

    def run(program, *args, **options):
        board = Path(args[-1])
        assert json.loads(board.with_suffix(".kicad_pro").read_text()) == source.settings and board.parent != BOARD.parent
        Path(args[args.index("-o") + 1]).write_text(json.dumps({"violations": found}))

    monkeypatch.setattr(kicad_easyeda.kicad_program, "run", run)
    assert kicad_easyeda.too_near(source, "kicad-cli") == {"hole_clearance": 2, "clearance": 1}
    monkeypatch.setattr(kicad_easyeda.kicad_program, "run", lambda *args, **options: None)
    assert kicad_easyeda.too_near(source, "kicad-cli") == ["KiCad did not say"]


def test_nets_are_paired_by_the_pins_they_share():
    here = {"R1.1": "A", "R1.2": "GND", "R2.1": "A", "R2.2": "GND", "R3.1": "VCC", "R3.2": None, "R4.1": None}
    there = {"R1.1": "$1", "R1.2": "A", "R2.1": "$1", "R2.2": "A", "R3.1": "A", "R3.2": "unconnected-(R3-Pad2)", "R4.1": None}
    # what is called A there is the ground, with VCC on it; a net on one pin is none
    assert alike(here, there) == {"$1": "A", "A": "GND", "unconnected-(R3-Pad2)": None}
    assert alike({"a": "X", "b": None, "c": None}, {"a": "Y", "b": "Z", "c": "Z"}) == {"Y": "X", "Z": "Z of its own"}


def test_both_sides_of_a_part_agree(tools, tmp_path):
    """What the editor's DRC compares: an attribute one side lacks, or a stale Channel ID, is its "Netlist Error"."""
    out, records = tmp_path / "mini.epro2", _records(tools["stream"])
    page = next(i for i, (_, f) in enumerate(records) if f.get("docType") == "SCH_PAGE")
    at = next(i for i, (_, f) in enumerate(records) if i > page and f.get("key") == "Designator" and f["value"] == "U1")
    for n, key in enumerate(("Made  by", "Made by")):  # the editor keeps one of two records with one id
        records.insert(at, [{**records[at + n][0], "id": f"extra{n}"}, {**records[at + n][1], "key": key}])
    tools["stream"] = _text(records)
    convert(BOARD, out, "", kicad_cli="kicad-cli")
    with zipfile.ZipFile(out) as archive:
        records = _records(archive.read("mini.epru").decode())
    sides: dict[str, dict[str, dict[str, str]]] = {"PCB": {}, "SCH_PAGE": {}}
    kind, order, nth, numbered = "", 0, 0, {}
    for head, fields in records:
        if head["type"] == "DOCHEAD":
            kind, nth, own = fields["docType"], 0, {}
        elif head["type"] == "META" and kind == "SCH_PAGE":
            order = fields["zIndex"]
        elif head["type"] == "COMPONENT":
            nth += 1
            numbered[kind, order, head["id"]] = f"${order}ie{nth}"
        elif head["type"] == "ATTR" and kind in sides:
            own.setdefault(fields["parentId"], {})[fields["key"]] = fields["value"]
            if fields["key"] == "Designator" and fields["value"] and not fields["value"].startswith("#"):
                own[fields["parentId"]]["at"] = numbered.get((kind, order, fields["parentId"]), "")
                sides[kind][fields["value"]] = own[fields["parentId"]]
    ids = Counter((sum(h["type"] == "DOCHEAD" for h, _ in records[:i + 1]), h["id"]) for i, (h, _) in enumerate(records) if h["type"] == "ATTR")
    assert max(ids.values()) == 1
    board, sheets = sides["PCB"], sides["SCH_PAGE"]
    assert {"Made  by", "Made by"} <= board["U1"].keys() and board["H1"]["Convert to PCB"] == "no" and board.keys() - sheets.keys() == {"H1"}  # no sheet has it
    for ref, mine in sheets.items():
        assert board[ref]["Channel ID"] == mine["at"]
        same = board[ref].keys() | mine.keys() - {"Symbol"}
        assert {k for k in same if board[ref].get(k) != mine.get(k)} <= {"Channel ID", "at", "Symbol"}, ref
    assert not any(str(f["key"]).startswith("ki_") for h, f in records if h["type"] == "ATTR")


def changed_board(tmp_path, *edits: tuple[str, str]) -> Path:
    text = BOARD.read_text()
    for old, new in edits:
        assert old in text
        text = text.replace(old, new, 1)
    for file in MINI.glob("*.kicad_*"):
        (tmp_path / file.name).write_bytes(file.read_bytes())
    (tmp_path / BOARD.name).write_text(text)
    return tmp_path / BOARD.name


def test_what_the_importer_would_lose_is_put_where_it_reads_it(tools, tmp_path):
    figure = '(stroke (width {}) (type solid)) (fill {}) (layer "{}") (uuid "0"))'
    r2 = '(footprint "mini:R" (layer "F.Cu") (uuid "' + re.search(r'"mini:R" \(layer "F.Cu"\) \(uuid "([^"]+)"\) \(at 120 110 90\)',
                                                               BOARD.read_text())[1] + '") (at 120 110 90)'
    board = changed_board(
        tmp_path, (r2, r2 + "(fp_line (start -1 0) (end 1 0) " + figure.format(.2, "no", "F.Cu")  # joins its two pads
                   + "(fp_line (start 0 0) (end 2 1) " + figure.format(.1, "no", "Edge.Cuts")),
        ('(drill 3) (layers "*.Cu" "*.Mask")', '(drill 3) (layers "*.Mask")'),
        ('(layers "F&B.Cu")', '(layers "F.Cu" "F.Mask" "Edge.Cuts")'))
    source = read_source(board, "", tmp_path)
    (layer, ring, nets), = source.joined
    assert (layer, nets, source.joiners) == (0, [A, "GND"], {"R2"}) and source.sent.stats["footprint_copper"] == []
    xs, ys = zip(*ring)
    assert (min(xs), min(ys), max(xs), max(ys)) == pytest.approx((119.9, -111.1, 120.1, -108.9))
    tree = parse(Copies(source).files["mini.kicad_pcb"])
    inside = {row[0] for part in tree if part[0] == "footprint" for row in part if isinstance(row, list)}
    assert not inside & {"fp_line", "zone"}
    edge = next(row for row in tree if row[0] == "gr_line")
    assert (edge[1], edge[2]) == (["start", 120.0, 110.0], ["end", 121.0, 108.0])  # turned with its part
    ban = next(row for row in tree if row[0] == "zone" and any(r[0] == "keepout" for r in row if isinstance(r, list)))
    assert next(r for r in ban if r[0] == "layers") == ["layers", "F.Cu"]
    hole = next(pad for part in tree if part[0] == "footprint" for pad in part if pad[0] == "pad" and pad[2] == "np_thru_hole")
    assert ["layers", "*.Cu", "*.Mask"] in hole


def test_one_piece_bridges_the_nets_of_an_antenna():
    """Two feeds and the arm they stand on: EasyEDA refuses two touching pieces of bridging copper."""
    line = lambda a, b: (0, Shape((a, b), radius=0.3))  # noqa: E731
    pads = [Pad("AE1", n, net, frozenset({0}), Shape(((x, 0.0),), radius=0.3), (x, 0.0))
            for n, net, x in (("1", "RF", 2.0), ("2", "GND", 0.0))]
    drawn = [line((0, 4), (20, 4)), line((0, 0), (0, 4)), line((2, 0), (2, 4)), line((20, 4), (20, 8))]
    board = replace(read_board(BOARD), pads=pads, stats={"footprint_copper": [("AE1", *d) for d in drawn], "arcs": {}})
    areas, parts = touching(board)
    assert parts == {"AE1"} and [nets for _, _, nets in areas] == [["GND", "RF"], ["GND"], ["RF"], ["GND"]]


def test_teardrop_goes_over_as_poured():
    zone = '(zone (net 1) (attr (teardrop (type padvia))) (polygon (pts (xy 0 0) (xy 9 0) (xy 9 9))) ' \
        '(filled_polygon (layer "F.Cu") (pts (xy 1 1) (xy 8 1) (xy 8 8))))'
    assert "(polygon (pts (xy 1 1) (xy 8 1) (xy 8 8)))" in Copies.teardrop(zone)
    assert Copies.teardrop(pour := zone.replace("(teardrop (type padvia))", "")) == pour


def test_wire_to_nowhere_names_the_pad_too(tools, tmp_path, monkeypatch):
    """EasyEDA gives such a wire a net of its own, and a pad without it is a netlist error."""
    xml = parse_xml((MINI / "mini.xml").read_bytes())
    for net in xml.findall("nets/net"):
        for node in net.findall("node"):
            if node.get("ref") == "U1" and node.get("pin") == "1":
                net.remove(node)
    lone = kicad_easyeda.ET.SubElement(xml.find("nets"), "net", name="unconnected-(U1-A-Pad1)")
    kicad_easyeda.ET.SubElement(lone, "node", ref="U1", pin="1")
    monkeypatch.setattr(kicad_easyeda, "netlist", lambda root, cli: xml)
    source = read_source(BOARD, "", tmp_path)
    assert source.pins["U1", "1"] is None
    copies = Copies(source)
    mended = Mended(imported(), copies, "mini", tmp_path)
    pin = next(p for part in easyeda_pro.read_schematic(MINI / "importer.epro2").parts.values() if part.refdes == "U1"
               for p in part.pins if p.number == "1")
    assert mended.name_alone(pin) == "U1_1" == source.pins["U1", "1"]
    assert {p.net for p in source.sent.pads if (p.owner, p.number) == ("U1", "1")} == {"U1_1"}
    (_, board), = mended.of("PCB")
    assert "U1_1" in {f["padNet"] for h, f in board if h["type"] == "PAD_NET"}


def test_blind_via_keeps_its_layers(tmp_path):
    board = changed_board(tmp_path, ('(31 "B.Cu" signal)', '(1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)'),
                          ('(via (at 114 118) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")',
                           '(via blind (at 114 118) (size 0.6) (drill 0.3) (layers "F.Cu" "In2.Cu")'))
    assert [p.layers for p in read_board(board).pads if p.via] == [frozenset({0, 1, 2})]
    records = _records(imported())
    for head, fields in records:
        if head["type"] == "VIA":
            fields.update(viaType="BLIND", ruleName="low")
        elif head["type"] == "RULE" and json.loads(head["id"])[1] == "BLIND":
            fields["ruleContext"]["blinds"]["content"] = [{"name": "low", "staLayerId": 16, "endLayerId": 2, "viaSizeRule": ""}]
        elif head["type"] == "LAYER" and json.loads(head["id"])[1] in (15, 16):
            fields["use"] = True
    easyeda_pro.pack(tmp_path / "blind.epro2", "blind", _text(records))
    assert [p.layers for p in easyeda_pro.read_board(tmp_path / "blind.epro2").pads if p.via] == [frozenset({2, 3})]


def test_designators_of_kicad_6_stand_in_the_root_sheet(tools, tmp_path):
    for file in MINI.glob("*.kicad_*"):
        (tmp_path / file.name).write_bytes(file.read_bytes())
    listed = []
    root = str(parse((MINI / "mini.kicad_sch").read_text())[4][1])
    for name in ("mini.kicad_sch", "half.kicad_sch"):
        text = (MINI / name).read_text()
        for symbol in (row for row in parse(text) if row[0] == "symbol"):
            ident = next(r[1] for r in symbol if r[0] == "uuid")
            for path in next(r for r in symbol if r[0] == "instances")[1][2:]:
                listed.append(f'(path "{path[1][len(root) + 1:]}/{ident}" (reference "{path[2][1]}") (unit 1))')
        text = re.sub(r'\(instances \(project "mini" (?:\(path "[^"]+" \(reference "[^"]+"\) \(unit 1\)\) ?)+\)\)', "", text)
        assert "(unit 1))" not in text
        (tmp_path / name).write_text(text)
    top = tmp_path / "mini.kicad_sch"
    top.write_text(top.read_text().rstrip().removesuffix(")") + f"(symbol_instances {' '.join(listed)}))")
    new, old = (Copies(read_source(folder / "mini.kicad_pcb", "", tmp_path)).files for folder in (tmp_path, MINI))
    used = [[re.findall(r'\(reference "([^"]+)"\)', files[n]) for n in list(files)[1:]] for files in (new, old)]
    assert used[0] == used[1] and used[0][1][0] == "R2" and used[0][2][0] == "R3" and KEY in new["mini.kicad_sch"]


def test_importer_that_joins_or_moves_something_leaves_no_file(tools, tmp_path):
    out = tmp_path / "mini.epro2"
    out.write_bytes(b"the old one")
    good = _records(tools["stream"])
    moved = json.loads(json.dumps(good))
    next(f for h, f in moved if h["type"] == "VIA")["centerX"] += 10
    tools["stream"] = _text(moved)
    with pytest.raises(ValueError, match="vias: 1 missing"):
        convert(BOARD, out, "", kicad_cli="kicad-cli")
    r2 = next(p for p in easyeda_pro.read_schematic(MINI / "importer.epro2").parts.values() if p.refdes == "R2")
    (x0, y0), (x1, y1) = ((x / 0.254, -y / 0.254) for x, y in (pin.tip for pin in r2.pins))
    at = next(i for i, (h, f) in enumerate(good) if h["type"] == "LINE" and [f["startX"], f["startY"]] == pytest.approx([x0, y0]))
    good.insert(at, [dict(good[at][0], id="across"), dict(good[at][1], startX=x0, startY=y0, endX=x1, endY=y1)])
    tools["stream"] = _text(good)
    with pytest.raises(ValueError, match="drew these nets as one: /a/IN/1, GND"):
        convert(BOARD, out, "", kicad_cli="kicad-cli")
    assert out.read_bytes() == b"the old one" and [p.name for p in tmp_path.iterdir()] == ["mini.epro2"]


def test_corner_of_a_pad_is_a_percentage():
    points = easyeda_pro._pad_outline(["RECT", 40, 20, 50], Counter())
    flat = [x for x, y in points if y == pytest.approx(10)]  # the straight part of the long side
    assert (min(flat), max(flat)) == pytest.approx((-15, 15))


def test_a_folder_project_takes_its_own_folder(tools, tmp_path, monkeypatch):
    def finish(editor, draft, title, classes, pins, kind, doubled):
        made = tmp_path / ".made" / f"{title}.eprj3"
        (made.parent / "pcb").mkdir(parents=True)
        with zipfile.ZipFile(draft) as z:
            (made.parent / "pcb" / "x.epcb2").write_text(z.read(next(n for n in z.namelist() if n.endswith(".epru"))).decode())
        made.write_text('{"config": {}}')
        return made, {"open_ends": [], "open_nets": [], "drc_errors": 0}
    monkeypatch.setattr(kicad_easyeda.easyeda_editor, "finish", finish)
    out = tmp_path / "new" / "board.eprj3"
    convert(BOARD, out, "", title="mini", kicad_cli="kicad-cli")
    assert sorted(p.name for p in out.parent.iterdir()) == ["board.eprj3", "pcb"] and sorted(p.name for p in tmp_path.iterdir()) == ["new"]
    with pytest.raises(ValueError, match="is not empty"):
        convert(BOARD, out, "", kicad_cli="kicad-cli")
    with pytest.raises(ValueError, match="must end in"):
        convert(BOARD, tmp_path / "x.zip", "", kicad_cli="kicad-cli")


def test_command_says_what_is_missing(tmp_path, capsys):
    board = tmp_path / "alone.kicad_pcb"
    board.write_bytes(BOARD.read_bytes())
    assert main([str(board), "--out", str(tmp_path / "x.epro2"), "--editor", "none", "--kicad-cli", "none"]) == 2
    assert "no schematic beside the board" in capsys.readouterr().err and len(list(tmp_path.iterdir())) == 1


def square(x: float, y: float, side: float) -> list[tuple[float, float]]:
    return [(x, y), (x + side, y), (x + side, y + side), (x, y + side)]


def test_outline_of_shapes_that_overlap():
    ring = keyholed(square(0, 0, 4), [square(1, 1, 2)])  # EasyEDA takes the hole for copper unless the cut into it has a width
    assert polygon_area(ring) == pytest.approx(12 - CUT) and len({*ring}) == len(ring)
    pair = keyholed(square(0, 0, 9), [square(1, 1, 2), square(5, 1, 2)])  # two in a row, corners at one height
    assert polygon_area(pair) == pytest.approx(81 - 8, abs=5 * CUT) and len({*pair}) == len(pair)
    notch = [(1, .5), (6, .5), (6.1, 2), (5.5, 2.015), (5, 1), (3, 1), (3, 4), (6, 4), (6, 5), (1, 5)]  # an S: copper behind its tip
    assert polygon_area(keyholed(square(0, 0, 9), [notch])) == pytest.approx(81 - polygon_area(notch), abs=8 * CUT)
    corner = [(1, 1), (3, 1), (3, 4), (1, 3)]  # one hole's corner lies on the outline
    assert polygon_area(solid(seamed(square(0, 0, 4), [corner]))[0]) == pytest.approx(16 - polygon_area(corner), abs=5 * CUT)
    slit = [(4, 3), (4, 4), (0, 4), (0, 0), (4, 0), (4, 3), (3, 3), (3, 1), (1, 1), (1, 3), (3, 3)]  # as KiCad keeps it
    (whole,) = solid(slit)
    assert polygon_area(whole) == pytest.approx(12 - CUT) and solid(square(0, 0, 2)) == [square(0, 0, 2)]
    assert sum(map(polygon_area, solid([(0, 0), (6, 0), (6, 1), (3, 1), (3, -3), (4, -3), (4, 2), (0, 2)]))) == pytest.approx(13)  # crosses itself
    assert len(solid([(0, 0), (2, 2), (2, 0), (0, 2)])) == 2


PAD = '(pad "9" smd custom (at 0 0) (size 0.2 0.2) (layers "F.Cu") (options (anchor rect)) (primitives {}) (uuid "0"))'


def test_figures_kicad_has_and_the_importer_misreads(tmp_path):
    """A pad of two areas, one with a pen; a zone with a hole; a circle written as an arc; a hole in the mask alone."""
    pad = PAD.format('(gr_poly (pts (xy 0 0) (xy 2 0) (xy 2 1) (xy 0 1)) (width 0) (fill yes)) '
                     '(gr_poly (pts (xy 1 0) (xy 3 0) (xy 3 1) (xy 1 1)) (width 0.2) (fill yes))')
    part = f'(footprint "mini:P" (layer "F.Cu") (uuid "1") (at 50 50) (property "Reference" "P1") {pad} ' \
        '(pad "" np_thru_hole circle (at 9 9) (size 3 3) (drill 2) (layers "*.Mask") (uuid "2")))'
    circle = '(gr_poly (pts (arc (start 60 50) (mid 62 50) (end 60 50))) (stroke (width 0) (type solid)) (fill yes) ' \
        '(layer "F.Cu") (net "GND") (uuid "3"))'
    zone = '(zone (net 1) (net_name "GND") (layer "F.Cu") (uuid "4") (polygon (pts (xy 70 50) (xy 74 50) (xy 74 54) (xy 70 54))) ' \
        '(polygon (pts (xy 71 51) (xy 73 51) (xy 73 53) (xy 71 53))))'
    board = changed_board(tmp_path, (' (zone (net 1)', f" {part}\n {circle}\n {zone}\n (zone (net 1)"))
    b = read_board(board)
    mine, = (p for p in b.pads if p.owner == "P1")
    assert mine.shape.box == pytest.approx((49.9, -51.1, 53.1, -49.9), abs=.01)
    assert polygon_area(mine.shape.points) == pytest.approx(.9 * 1 + .02 + 2.2 * 1.2, abs=.02)
    disc = next(p for p in b.pads if p.copper and p.net == "GND")
    assert disc.shape.box == pytest.approx((60, -51, 62, -49), abs=.01)
    assert polygon_area(b.pours[0].outline) == pytest.approx(12, abs=2 * CUT) and b.stats["holed"] == {"pours"}
    assert (2.0, "P1") in {(size, owner) for _, size, owner in b.holes}
    hole = Copies.bare_hole('(pad "" np_thru_hole circle (at 9 9) (size 3 3) (drill 2) (layers "*.Mask") (uuid "2"))')
    assert '(size 2 2) (solder_mask_margin 0.5)' in hole and '(layers "*.Cu" "*.Mask")' in hole


def test_the_stencil_is_open_over_a_hole_without_copper(tmp_path):
    """As the locating holes of connectors are drawn in some libraries: EasyEDA's holes have no opening there, so it is a figure."""
    hole = '(pad "" np_thru_hole circle (at 9 9) (size 2 2) (drill 2) (layers "*.Cu" "*.Mask" "F.Paste") (uuid "2"))'
    part = f'(footprint "mini:P" (layer "F.Cu") (uuid "1") (at 50 50) (property "Reference" "P1") {hole})'
    b = read_board(changed_board(tmp_path, (' (zone (net 1)', f" {part}\n (zone (net 1)")))
    figure, = (f for f in b.stats["figures"] if f.layer == "F.Paste" and f.of == ("P1", (50.0, -50.0)))
    assert Shape(tuple(figure.ring())).box == pytest.approx((58, -60, 60, -58), abs=.01) and figure.filled
    assert [spot for owner, spot, *_ in b.stats["bare"] if owner == "P1"] == [pytest.approx((59, -59))]


def test_a_land_whose_corners_nearly_coincide():
    """Half a jumper as Altium wrote it: twice two corners lie 0.00002 mm apart."""
    spots = """-0.978013 0.519219 -0.913497 0.578416 -0.763846 0.669361 -0.59933 0.729361 -0.426267 0.756112 -0.251312 0.748589 -0.081185 0.707075 0.077572 0.633171
        0.218862 0.529712 0.278057 0.465196 0.278062 0.465214 0.337265 0.4007 0.428217 0.251051 0.488224 0.086533 0.514978 -0.086533 0.507455 -0.261493 0.465941 -0.43162
        0.39203 -0.59038 0.288565 -0.731667 0.224044 -0.790859 -0.978006 0.519219""".split()
    drawn = " ".join(f"(xy {x} {y})" for x, y in zip(spots[::2], spots[1::2]))
    pad = PAD.format(f"(gr_poly (pts {drawn}) (width 0) (fill yes))").replace("(size 0.2 0.2)", "(size 0.702234 0.702234)").replace("rect", "circle")
    assert polygon_area(_land(parse(pad), "", set())[0]) == pytest.approx(1.2454, abs=2e-3)


def test_a_slot_without_copper_at_an_angle(tools, tmp_path):
    """The mask's margin is about the slot's own sides, not about the box around it."""
    records = _records(tools["stream"])
    for head, fields in records:
        if head["type"] == "PAD" and not fields["plated"]:
            fields.update(padAngle=45, relativeAngle=0, hole={"holeType": "SLOT", "width": 70, "height": 47}, topSolderExpansion=2, bottomSolderExpansion=2,
                          defaultPad={"padType": "OVAL", "width": 70, "height": 47})
    easyeda_pro.pack(tmp_path / "slot.epro2", "slot", _text(records))
    (_, _, *margins), = easyeda_pro.read_board(tmp_path / "slot.epro2").stats["bare"]
    assert margins == pytest.approx([2 * MIL] * 2, abs=1e-5)


def test_what_the_importer_moved_is_drawn_anew(tools, tmp_path):
    records = _records(tools["stream"])
    kind = ""
    for head, fields in records:
        kind = fields["docType"] if head["type"] == "DOCHEAD" else kind
        if kind == "PCB" and head["type"] == "LINE":
            fields["startX"] += 5
        elif kind == "PCB" and head["type"] in ("REGION", "POUR"):
            fields["path"][0][3] += 900
        elif kind == "FOOTPRINT" and head["type"] == "PAD" and (fields["padOffsetX"] or fields["padOffsetY"]):
            fields.update(padOffsetX=-fields["padOffsetX"], padOffsetY=-fields["padOffsetY"])  # a real error of the importer
    tools["stream"] = _text([r for r in records if not (r[0]["type"] == "FILL" and r[1]["layerId"] == 12)])
    report = convert(BOARD, tmp_path / "mini.epro2", "", kicad_cli="kicad-cli")
    anew = {line.split(":")[0].split(" drawn")[0].split(" x ")[-1] for line in report["changed"] if "drawn anew" in line}
    assert anew >= {"tracks", "keep-outs", "pours", "cut-outs", "pads"}
    drawn = [ident for _, records in easyeda_pro.load(tmp_path / "mini.epro2").records.values() for _, ident in records
             if ident.startswith("easyconv")]
    assert drawn and len(drawn) == len({*drawn})  # the editor keeps one of two records with one id


def test_an_area_of_copper_in_a_footprint_is_not_its_outline():
    area, board = Shape(((0, 0), (2, 0), (2, 1)), filled=True), read_board(BOARD)
    here, there = (replace(board, stats={**board.stats, "footprint_copper": [("U1", 0, s)]})
                   for s in (area, Shape((*area.points, area.points[0]))))
    assert board_off(here, there).keys() == {"copper in footprints"} and not board_off(here, here)


def test_kicad_leaves_nothing_in_the_folder_of_the_source(tmp_path, monkeypatch):
    def run(cli, *args):
        Path(args[args.index("-o") + 1]).write_text("<export/>")
        Path(args[-1]).with_suffix(".kicad_prl").write_text("windows")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(kicad_easyeda.kicad_program, "run", run)
    (tmp_path / "mine.kicad_prl").write_text("the user's own")
    for name in ("a", "mine"):
        assert kicad_easyeda.netlist(tmp_path / f"{name}.kicad_sch", "kicad-cli").tag == "export"
    assert [p.name for p in tmp_path.iterdir()] == ["mine.kicad_prl"]


def test_round_corners_show_on_an_area_as_large_as_the_board():
    board = read_board(BOARD)
    here, there = (replace(board, stats={**board.stats, "figures": [figures.Figure("F.Mask", figures.rounded(96, 63, r), filled=True)]}) for r in (0.125, 0))
    assert board_off(here, there).keys() == {kicad_easyeda.FIGURES}


def test_an_area_with_a_hole_is_the_same_in_a_part_that_is_turned():
    outline, hole = [(0, 0), (10, 0), (9.2, 4), (10, 8), (0, 8)], [(3, 2), (6, 3), (7.5, 5), (4, 6)]
    found = []
    for angle, side in product((0.0, 0.7, math.pi / 2, math.pi), (1, -1)):  # the cut into the hole goes along x, wherever that is
        ring, inner = ([(x, y * side) for x, y in (transform(p, angle=angle) for p in r)] for r in (outline, hole))
        (_, (*_, around)), = figures.facts([figures.Figure("F.SilkS", figures.straight(keyholed(ring, [inner]), True), filled=True)])
        found.append(around)
    assert max(found) - min(found) < 5e-4 and 20 * math.exp(found[0] / 20 - 1) == pytest.approx(49.58, abs=0.35)  # the way round both, without the cut


def test_an_area_with_many_holes_is_the_same_however_it_is_cut():
    """As a text cut out of an area on the silkscreen: each cut leaves a trace in the way round it."""
    outline, holes = [(0, 0), (60, 0), (60, 8), (0, 8)], [[(i * 1.5 + x * s, y + z * s) for x, z in ((3, 2), (6, 3), (7.5, 5), (4, 6))]
                                                         for i in range(36) for y, s in ((0.5, 0.2), (3, 0.25), (5, 0.3))]
    around = []
    for angle in (0.0, 0.7, math.pi / 2, math.pi):
        turned = [[transform(p, angle=angle) for p in ring] for ring in (outline, *holes)]
        (_, (*_, way)), = figures.facts([figures.Figure("B.SilkS", figures.straight(keyholed(turned[0], turned[1:]), True), filled=True)])
        around.append(way)
    assert max(around) - min(around) < 2e-3


def test_openings_and_figures_are_kicads(tools, tmp_path):
    """The recorded importer knows nothing of all this, so what comes back was drawn here."""
    text = BOARD.read_text()
    land = '(pad "2" thru_hole circle (at 3 0 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask")'
    hole = '(pad "" np_thru_hole circle (at 0 0 0) (size 3 3) (drill 3) (layers "*.Cu" "*.Mask")'
    pen = '(stroke (width {}) (type solid))'
    drawn = f"""(fp_poly (pts (xy 4 4) (xy 6 4) (xy 6 5)) {pen.format(0)} (fill yes) (layer "F.Mask") (uuid "1"))
      (fp_arc (start 4 6) (mid 5 7) (end 6 6) {pen.format(0.2)} (layer "F.SilkS") (uuid "2"))
      (pad "" smd roundrect (at 5 9 45) (size 1 2) (layers "B.Paste") (roundrect_rratio 0.25) (uuid "3"))"""
    new = re.sub(r'(\(size 1 1\.2\) \(layers "F\.Cu" "F\.Paste" "F\.Mask"\))', r"\1 (solder_paste_margin_ratio -0.1)", text)
    new = new.replace(land, f"{drawn} {land} (solder_mask_margin 0.2)").replace(hole, f"{hole} (solder_mask_margin 0.3)")
    new = new.replace("(pad_to_mask_clearance 0)", "(pad_to_mask_clearance 0.05)").replace(' (via (at', f""" (gr_circle (center 103 103) (end 103 104)
      {pen.format(0.1)} (fill yes) (layer "B.SilkS") (uuid "4"))
     (segment (start 102 128) (end 102.000002 128) (width 0.4) (layer "B.Cu") (net 1) (uuid "5"))
     (segment (start 109 110.000001) (end 109 110) (width 0.2) (layer "F.Cu") (net 2) (uuid "6"))
     (via (at""", 1)
    records = _records(tools["stream"])
    for head, fields in records:
        if head["type"] == "PAD" and not fields["plated"]:
            fields["defaultPad"].update(width=20, height=20)  # a land smaller than the hole: EasyEDA opens the mask about the land
    tools["stream"] = _text(records)
    report = convert(changed_board(tmp_path, (text, new)), tmp_path / "out.epro2", "", kicad_cli="kicad-cli")
    b = easyeda_pro.read_board(tmp_path / "out.epro2")
    openings = {(p.owner, p.number): p.openings for p in b.pads}
    mm = lambda v: pytest.approx(v, abs=1e-5)  # noqa: E731
    assert openings["U1", "2"] == (mm(0.2), mm(0.2), None, None)
    assert openings["U1", "1"][0] == mm(0.05) and openings["via", ""] == (None,) * 4  # KiCad 8 covers vias unless told
    assert openings["R1", "1"] == (mm(0.05), None, None, None)  # narrower one way than the other: the stencil's opening is a figure
    assert b.stats["bare"] == [("H1", pytest.approx((128, -104)), mm(0.3), mm(0.3))]
    figures = Counter((f.layer, f.filled, f.of and f.of[0]) for f in b.stats["figures"])
    assert figures == {("F.Mask", True, "U1"): 1, ("F.SilkS", False, "U1"): 1, ("B.Paste", True, "U1"): 1, ("B.SilkS", True, None): 1, ("B.SilkS", False, None): 1,
                       **{("F.Paste", True, f"R{i}"): 2 for i in (1, 2, 3)}}
    assert [round(s.length, 4) for s in b.segments if round(s.width, 3) == 0.4] == [0.01]  # a dot of copper no other covers
    assert "tracks shorter than 0.005 mm under the end of another one, left out" in report["changed"]


def test_a_via_the_mask_covers_on_one_side(tools, tmp_path):
    board = changed_board(tmp_path, ('(via (at 114 118) (size 0.6)', '(via (at 114 118) (tenting front) (size 0.6)'))
    convert(board, tmp_path / "out.epro2", "", kicad_cli="kicad-cli")
    via, = (f for h, f in _records(easyeda_pro.stream(tmp_path / "out.epro2")) if h["type"] == "VIA")
    assert (via["topSolderExpansion"], via["bottomSolderExpansion"]) == (easyeda_pro.CLOSED, 0)  # with one of them the editor takes neither


def test_figures_of_two_parts_with_one_designator_in_one_place(tools, tmp_path):
    source = read_source(BOARD, "", tmp_path)
    mended = Mended(tools["stream"], Copies(source), "mini", tmp_path)
    (_, board), = mended.of("PCB")
    attrs = mended.attrs(board)
    r1, u1 = (next(f for h, f in board if h["type"] == "COMPONENT" and attrs[h["id"]]["Designator"]["value"] == ref) for ref in ("R1", "U1"))
    next(a for a in attrs.values() if a.get("Designator", {}).get("value") == "U1")["Designator"]["value"] = "R1"
    u1.update(x=r1["x"], y=r1["y"])
    line = figures.Figure("F.SilkS", (((100, -100), (101, -100), 0.0),), 0.1, of=("R1", (r1["x"] * easyeda_pro.MIL, r1["y"] * easyeda_pro.MIL)))
    source.sent.stats["figures"] = [line, replace(line, width=0.2)]
    mended.mend_figures()
    assert sum(h["type"] == "POLY" and f["layerId"] == 3 for _, doc in mended.of("FOOTPRINT") for h, f in doc) == 2


def test_pads_easyeda_does_not_have_are_drawn(tmp_path):
    """A pad on all layers without a hole, one with paste over its hole, one open on the other side of the board."""
    line = '(stroke (width {}) (type solid)) (fill {}) (layer "{}"))'
    (tmp_path / "b.kicad_pcb").write_text(f"""(kicad_pcb (version 20241229)
      (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal))
      (gr_arc (start 1 1) (mid 2 2) (end 3 1) {line.format(0, 'no', 'F.Cu')}
      (gr_circle (center 5 5) (end 6 5) {line.format(0.2, 'yes', 'B.Cu')}
      (footprint "a:b" (layer "F.Cu") (at 10 10) (property "Reference" "J1" (at 0 0) (layer "F.SilkS"))
        (fp_line (start 0 5) (end 2 5) {line.format(0, 'no', 'F.SilkS')}
        (fp_circle (center 20 0) (end 22 0) {line.format(0.5, 'no', 'F.Cu')}
        (pad "1" smd rect (at 0 0) (size 2 1) (layers "*.Cu" "*.Mask" "F.Paste") (net "A")
          (padstack (mode front_inner_back) (layer "Inner" (shape circle) (size 1 1)) (layer "B.Cu" (shape rect) (size 3 1))))
        (pad "2" thru_hole circle (at 5 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask" "F.Paste" "F.SilkS") (net "B")
          (padstack (mode front_inner_back) (layer "Inner" (shape circle) (size 0.7 0.7)) (layer "B.Cu" (shape circle) (size 1.6 1.6))))
        (pad "3" smd rect (at 8 0) (size 1 1) (layers "B.Cu" "*.Mask") (net "C"))
        (pad "4" smd rect (at 20 2) (size 1 1) (layers "F.Cu" "F.Mask" "F.SilkS") (solder_mask_margin -0.1) (net "D")))
      (target plus (at 86 13) (size 5) (width 0.1) (layer "Edge.Cuts")))""")
    source = read_source(tmp_path / "b.kicad_pcb", "", tmp_path, alone=True)
    b = source.sent
    assert sorted((p.number, *p.layers, round(p.shape.box[2] - p.shape.box[0], 3)) for p in b.pads if p.part and p.layers) == [
        ("1", 0, 2), ("1", 3, 3), ("3", 3, 1), ("4", 0, 1)]
    assert [p.lands for p in b.pads if p.part and p.hole] == [{1: None, 2: None}]  # a land no larger than the hole is none
    copper = sorted((*p.layers, p.net or "", round(polygon_area(p.shape.points), 2)) for p in b.pads if p.copper)
    ring = pytest.approx(math.pi * 2 * 0.5 + math.pi * 0.25 ** 2, abs=0.01)  # half a ring, its round ends beyond the middle
    assert copper == [(0, "D", ring), (0, "D", ring), (1, "A", 0.78), (2, "A", 0.78), (3, "", 3.8)]
    assert {(p.number, p.openings) for p in b.pads if p.part} == {("1", (0, None, 0, None)), ("1", (None, 0, None, None)), ("2", (0, 0, None, None)),
                                                                  ("3", (None, 0, None, None)), ("4", (-0.1, None, None, None))}
    drawn = sorted((f.layer, round(polygon_area(f.ring()), 2), f.width) for f in b.stats["figures"])
    assert drawn == [("F.Mask", 1, 0), ("F.Paste", 2.01, 0), ("F.SilkS", 0, 0.1), ("F.SilkS", 1, 0)]
    assert [(s.arc, s.width) for s in b.segments] == [(True, 0.1)] * len(b.segments) and sum(s.length for s in b.segments) == pytest.approx(math.pi)
    pads = [row for row in _one(parse(Copies(source).files["b.kicad_pcb"]), "footprint") if row[0] == "pad" and row[1] == "1"]
    assert [next(row for row in pad if row[0] == "layers")[1:] for pad in pads] == [["F.Cu", "F.Mask", "F.Paste"], ["B.Cu", "B.Mask"]]
    said = " ".join(f"{n} x {what}" for what, n in source.changed.items())
    assert "1 x pads drawn on the silkscreen, too" in said and "1 x alignment targets, left out" in said


def test_an_outline_keeps_its_arcs(tmp_path):
    edge = '(stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
    figures_ = f"""(gr_line (start 1 0) (end 9 0) {edge} (gr_arc (start 10 1) (mid 9.707107 0.292893) (end 9 0) {edge}
      (gr_line (start 10 1) (end 10 6) {edge} (gr_line (start 10 6) (end 0 6) {edge} (gr_line (start 0 1) (end 0 6) {edge}
      (gr_arc (start 0 1) (mid 0.292893 0.292893) (end 1 0) {edge} (gr_circle (center 5 3) (end 6 3) {edge}
      (gr_poly (pts (arc (start 3 3) (mid 2 3) (end 3 3))) (stroke (width 0) (type solid)) (fill yes) (layer "F.SilkS"))"""
    (tmp_path / "b.kicad_pcb").write_text(f'(kicad_pcb (version 20241229) (layers (0 "F.Cu" signal) (31 "B.Cu" signal)) {figures_})')
    b = read_board(tmp_path / "b.kicad_pcb")
    runs = figures.along(b.outline, b.stats["arcs"])
    assert sorted(round(abs(turn)) for *_, turn in runs) == [0, 0, 0, 0, 90, 90] and len({turn > 0 for *_, turn in runs if turn}) == 1
    assert figures.path_of(figures.along(b.stats["cutouts"][0], b.stats["arcs"]))[0] == "CIRCLE"
    assert b.stats["figures"][0].whole_circle == pytest.approx((2.5, -3, 0.5))


def test_sections_of_a_part_get_one_symbol():
    """KiCad's import of Altium gives each section the symbol its sheet holds; the editor makes several parts of them."""
    def symbol(name):
        own = [[{"type": kind, "id": ident}, fields] for section in "12" for kind, ident, fields in (
            ("PART", section, {"title": section}), ("PIN", f"p{section}", {"partId": section, "x": name}),
            ("ATTR", f"n{section}", {"partId": section, "parentId": f"p{section}", "key": "Pin Number", "value": name + section}))]
        bare = [[{"type": "PART", "id": "3"}, {"title": "3"}], [{"type": "ATTR", "id": "v"}, {"partId": "3", "parentId": "3", "key": "Value", "value": ""}]]
        return "SYMBOL", name, [[{"type": "DOCHEAD"}, {"uuid": name}], *own, *bare]

    page = [[{"type": "COMPONENT", "id": f"c{section}"}, {"partId": section}] for section in "123"]
    page += [[{"type": "ATTR", "id": f"{key}{section}"}, {"parentId": f"c{section}", "key": key, "value": value}]
             for section, own in (("1", "a"), ("2", "b"), ("3", "b")) for key, value in (("Designator", "U1"), ("Symbol", own), ("Device", own))]
    project = Mended.__new__(Mended)
    project.docs = [symbol("a"), symbol("b"), ("SCH_PAGE", "s", page)]
    project.one_symbol()
    (one,) = {f["value"] for h, f in page if f.get("key") == "Symbol"}
    assert {f["value"] for h, f in page if f.get("key") == "Device"} == {"a"}
    made = dict(project.of("SYMBOL"))[one]
    assert made[0][1] == {"uuid": one} and [h["id"] for h, _ in made if h["type"] == "PART"] == ["1", "2", "3"]
    pins = {h["id"]: f["x"] for h, f in made if h["type"] == "PIN"}
    assert [(pins.get(f["parentId"], f["parentId"]), f["value"]) for h, f in made if h["type"] == "ATTR"] == [("a", "a1"), ("b", "b2"), ("3", "")]
    # the editor takes a section without any drawing for a second copy of the first
    assert [(f["partId"], f["points"]) for h, f in made if h["type"] == "POLY"] == [("3", [{"x": 0, "y": 0}] * 2)]


def test_parts_drawn_twice_are_compared_by_their_nets():
    pins, doubled = {"R1.1": "A", "C1.2": "GND"}, [("C1", "1", "$N1"), ("C1", "2", "GND"), ("C1", "1", "A"), ("C1", "2", "GND")]
    found = {"R1.1": "A", "C1.1": "$1N7", "C1.2": "GND", "C9.1": "A", "C9.2": "GND"}  # C9 is the editor's name for the other one
    assert _without_doubled(pins, found, doubled) == ({"R1.1": "A"}, {"R1.1": "A"})
    assert _without_doubled(pins, {"R1.1": "A"}, doubled) == ({"R1.1": "A"}, {"R1.1": "A"})  # of two on one page it has neither
    with pytest.raises(ValueError, match=r"without a number \(C1\) otherwise: \[\('1', 'A'\)\] in the source"):
        _without_doubled(pins, {**found, "C9.1": "GND"}, doubled)


def test_a_part_the_editor_numbers_is_found_under_its_new_name(tools, tmp_path):
    out = tmp_path / "mini.epro2"
    convert(BOARD, out, "", kicad_cli="kicad-cli")
    source = read_source(BOARD, "kicad-cli", tmp_path)
    records, on_sheet = _records(easyeda_pro.stream(out)), False
    for head, fields in records:
        on_sheet = fields["docType"] == "SCH_PAGE" if head["type"] == "DOCHEAD" else on_sheet
        if on_sheet and fields and fields.get("key") == "Designator" and fields["value"] == "R3":
            fields["value"] = "R9"
    easyeda_pro.pack(out, "mini", _text(records))
    assert kicad_easyeda.compare(source, out)[0][0].startswith("sheets: 4 pins differ")
    source.doubled = [("R3", number, net) for (ref, number), net in NETS.items() if ref == "R3"]
    assert kicad_easyeda.compare(source, out)[0] == []
    source.doubled = [("R3", "1", "GND"), ("R3", "2", "GND")]
    assert "parts with one designator" in kicad_easyeda.compare(source, out)[0][0]


def test_nets_of_a_circuit_drawn_twice_are_not_joined_by_their_labels():
    nets = [({(1, "A")}, "A", "/", True), ({(8, "A")}, "A", "/copy/", True), ({(8, "A"), "port"}, "A", "/copy/", False), ({"port"}, "B", "/copy/in/", False),
            ({(8, "GND")}, "GND", "/copy/", True), ({(3, "GND")}, "GND", "/c/", False)]
    # what hangs together has one name, another net's name stands with the path, and what has no pins keeps its label
    assert told_apart(nets, {"GND"}) == ["A", "/copy/A", "/copy/A", "/copy/A", "/copy/GND", None]


def test_only_the_corners_kicad_cuts_are_cut(tmp_path):
    pad = '(pad "1" smd roundrect (at 0 0 0) (size 2 2) (layers "F.Cu") (roundrect_rratio 0.25) (chamfer_ratio 0.25) (chamfer top_left) (uuid "7"))'
    board = changed_board(tmp_path, (' (zone (net 1)', f' (footprint "x" (layer "F.Cu") (at 50 50) (property "Reference" "P1") {pad})\n (zone (net 1)'))
    ring = next(p.shape.points for p in read_board(board).pads if p.owner == "P1")
    assert polygon_area(ring) == pytest.approx(4 - 0.125 - 3 * 0.25 * (1 - 3.14159 / 4), abs=1e-2)
    assert min(x + -y for x, y in ring) == pytest.approx(100 - 1.5, abs=1e-3)  # the straight cut is up on the left


def test_a_test_build_of_kicad_9_says_how_it_numbers_the_layers(tools, tmp_path):
    for number, version in ((2, 20241229), (31, 20241030)):
        board = changed_board(tmp_path, ("(version 20240108)", "(version 20241030)"), ('(31 "B.Cu"', f'({number} "B.Cu"'))
        assert Copies(read_source(board, "", tmp_path)).files["mini.kicad_pcb"].startswith(f"(kicad_pcb (version {version})")


def test_what_lies_on_a_layer_the_board_does_not_have_is_left_out(tools, tmp_path):
    ends = '(start 105 105) (end 115 105)'
    board = changed_board(tmp_path, (' (zone (net 1)', f' (segment {ends} (width 0.2) (layer "In1.Cu") (net 1) (uuid "8"))\n'
                                     f' (gr_line {ends} (stroke (width 0.2) (type solid)) (layer "In1.Cu") (uuid "9"))\n (zone (net 1)'))
    copies = Copies(read_source(board, "", tmp_path))
    assert "In1.Cu" not in copies.files["mini.kicad_pcb"]
    assert copies.source.changed["tracks and areas on a copper layer the board does not have, left out"] == 2


@pytest.mark.parametrize("offset, disc", [("", 0.8), (" (offset 0 0.3)", 0.2), (" (offset 0 0.5)", 0.1 * MIL)])
def test_a_land_on_one_side_of_a_hole_stays_on_that_side(tools, tmp_path, offset, disc):
    """A one-sided board, as Sprint-Layout makes them: the importer lays the copper of its pads on the top. Where there is no
    land the editor wants one all the same: a disc that goes with the hole."""
    drilled = '(pad "2" thru_hole circle (at 3 0 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask")'
    lower = drilled.replace("thru_hole", "np_thru_hole").replace("*.", "B.").replace("(drill 0.8)", f"(drill 0.8{offset})")
    board = changed_board(tmp_path, (drilled, lower))
    source = read_source(board, "", tmp_path)
    assert next(p for p in source.sent.pads if (p.owner, p.number) == ("U1", "2")).layers == {1}
    assert lower.replace("B.", "*.") in Copies(source).files["mini.kicad_pcb"]
    convert(board, tmp_path / "mini.epro2", "", kicad_cli="kicad-cli")
    back = next(p for p in easyeda_pro.read_board(tmp_path / "mini.epro2").pads if (p.owner, p.number) == ("U1", "2"))
    assert back.layers == {1} and back.hole == pytest.approx(0.8)
    above, = (f["specialPad"][0]["pad"] for h, f in _records(easyeda_pro.stream(tmp_path / "mini.epro2")) if h["type"] == "PAD" and f["specialPad"])
    assert above["width"] * MIL == above["height"] * MIL == pytest.approx(disc, abs=1e-5)


def test_a_drawn_land_that_ends_in_its_hole(tools, tmp_path):
    """A hole on the edge of the board: its land is copper drawn on the board, and nothing of the pad shows beyond the hole."""
    drilled = '(pad "2" thru_hole circle (at 3 0 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask")'
    half = "(gr_poly (pts (xy -0.8 -0.8) (xy 0 -0.8) (xy 0 0.8) (xy -0.8 0.8)) (width 0) (fill yes))"
    source = read_source(changed_board(tmp_path, (drilled, drilled.replace("circle", "custom").replace("1.6 1.6", "0.01 0.01") + f""" (solder_mask_margin 0.05)
        (options (clearance outline) (anchor circle)) (primitives {half}) (padstack (mode custom) (layer "B.Cu" (shape circle) (size 0 0)))""")), "", tmp_path)
    pad = next(p for p in source.sent.pads if (p.owner, p.number) == ("U1", "2"))
    land, = (p for p in source.sent.pads if p.copper and p.number.startswith("land"))
    assert polygon_area(land.shape.points) == pytest.approx(1.28, abs=1e-3) and pad.shape.box == pytest.approx((112.6, -120.4, 113.4, -119.6))
    assert pad.openings[0] is None and any(f.layer == "F.Mask" and f.width == pytest.approx(0.1) for f in source.sent.stats["figures"])


def test_a_pad_has_its_own_land_on_each_side(tools, tmp_path):
    """U1.2 is a rectangle below, which EasyEDA has a shape for; U1.1 is cut at a corner there, which it draws on every layer
    or on none: that land is copper on the board."""
    below = lambda land: f'(padstack (mode front_inner_back) (layer "Inner" (shape circle) (size 1.6 1.6)) (layer "B.Cu" {land}))'  # noqa: E731
    gate, drain = (f'(pad "{n}" thru_hole {rest} (layers "*.Cu" "*.Mask")' for n, rest in (
        (1, "oval (at 0 0 0) (size 1.6 2.4) (drill 0.8 (offset 0 0.4))"), (2, "circle (at 3 0 0) (size 1.6 1.6) (drill 0.8)")))
    board = changed_board(tmp_path, (gate, f"{gate} {below('(shape roundrect) (size 2 3) (roundrect_rratio 0) (chamfer_ratio 0.2) (chamfer top_left)')}"),
                          (drain, f"{drain} {below('(shape rect) (size 2 1.2)')}"))
    ours = {p.number: p for p in read_board(board).pads if p.owner == "U1"}
    assert ours["2"].lands[1].box == pytest.approx((112, -120.6, 114, -119.4)) and polygon_area(ours["1"].lands[1].points) == pytest.approx(5.92)
    report = convert(board, tmp_path / "mini.epro2", "", kicad_cli="kicad-cli")
    b = easyeda_pro.read_board(tmp_path / "mini.epro2")
    pads = {p.number: p for p in b.pads if p.owner == "U1"}
    assert pads["2"].lands[1].box == pytest.approx((112, -120.6, 114, -119.4), abs=1e-5) and pads["2"].layers is None
    assert pads["1"].layers is None and pads["1"].at == pytest.approx((110, -120), abs=1e-5)
    assert pads["1"].lands[1].box == pytest.approx((109.005, -121.395, 110.995, -119.405), abs=1e-4)  # round, in the copper that is drawn
    copper = next(p for p in b.pads if p.copper)
    assert copper.net == "/b/IN/1" and copper.layers == {1} and copper.shape.box == pytest.approx((109, -121.5, 111, -118.5), abs=1e-5)
    assert ("B.Mask", True) in {(f.layer, f.filled) for f in b.stats["figures"]}
    assert any("copper on the board" in line for line in report["changed"])


def test_lands_no_track_comes_to_are_left_out(tmp_path):
    board = changed_board(tmp_path, ('(31 "B.Cu"', '(1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu"'), (' (via (at', """
     (via (at 125 125) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes) (net 1) (uuid "1"))
     (segment (start 125.1 125) (end 127 125) (width 0.2) (layer "In2.Cu") (net 1) (uuid "2"))
     (segment (start 125 127) (end 125 125.35) (width 0.2) (layer "In1.Cu") (net 1) (uuid "3"))
     (via (at 128 128) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes)
      (zone_layer_connections "In1.Cu") (net 1) (uuid "4"))
     (via (at 132 128) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes) (net 1) (uuid "5"))
     (via (at 132.7 128.1) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes) (net 1) (uuid "6"))
     (via (at 135 128) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes) (net 1) (uuid "7"))
     (via (at 135 128.8) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (remove_unused_layers yes) (keep_end_layers yes) (net 1) (uuid "8"))
     (via (at"""))
    vias = {tuple(round(v) for v in p.at): p.lands for p in read_board(board).pads if p.via}
    # those at 132 overlap, those at 135 only touch
    assert vias == {(114, -118): {}, (125, -125): {1: None}, (128, -128): {2: None}, (132, -128): {}, (133, -128): {},
                    (135, -128): {1: None, 2: None}, (135, -129): {1: None, 2: None}}


def test_parts_of_one_name_stay_apart(tools, tmp_path):
    """The importer takes footprints of one name, and parts of one designator, for the first of them."""
    text = BOARD.read_text()
    r3 = text[text.index('(footprint "mini:R"', text.index("(at 120 110 90)")):text.index('(footprint "mini:U"')]
    odd = re.sub(r'(\(pad "1".*?\(size )', r"\g<1>9", r3, count=1, flags=re.S).replace('"R3"', '"R1"')
    files = Copies(read_source(changed_board(tmp_path, (r3, r3 + odd + r3.replace('"R3"', '" R2"'))), "", tmp_path)).files
    parts = [row for row in parse(files["mini.kicad_pcb"]) if isinstance(row, list) and row[0] == "footprint"]
    assert [p[1] for p in parts] == ["mini:R", "mini:R", "mini:R", "mini:R_2", "mini:R", "mini:U", "mini:H"]
    refs = [next(r[2] for r in p if r[0] == "property" and r[1] == "Reference") for p in parts]
    assert refs[0] == "R1" and refs[3].startswith(KEY) and refs[4].startswith(KEY)
    under = '(footprint "x" (layer "B.Cu") (at 5 5 270) (pad "1" smd rect (at 1 -2 270) (size 1 2) (layers "B.Cu")))'
    over = '(footprint "x" (layer "F.Cu") (at 9 9 90) (pad "1" smd rect (at 1 2 90) (size 1 2) (layers "F.Cu")))'
    assert contents(parse(under)) == contents(parse(over))


def test_symbols_that_are_no_parts(tools, tmp_path):
    """A logo and an old supply have only their designator to tell that they are no parts; a flag for the rule check goes."""
    board = changed_board(tmp_path)
    symbol = '(symbol "x:{0}" (property "Reference" "#{0}") (symbol "{0}_1_1" {1})) '
    pin = '(pin {} line (at 0 0 0) (length 0) (name "V") (number "1"))'
    new = symbol.format("LOGO", "") + symbol.format("VCC", pin.format("power_in")) + symbol.format("FLG", pin.format("power_out"))
    sheet = board.with_suffix(".kicad_sch")
    sheet.write_text(sheet.read_text().replace("(lib_symbols", f"(lib_symbols {new}", 1))
    library = next(row for row in parse(Copies(read_source(board, "", tmp_path)).files["mini.kicad_sch"]) if row[0] == "lib_symbols")
    assert {s[1]: ["power"] in s for s in library[1:] if s[1].startswith("x:")} == {"x:LOGO": True, "x:VCC": True, "x:FLG": False}


def spacings(tools, folder, *changes):
    """The clearance table, in mm, and the gap of holes in the project made of a board whose settings are changed."""
    board = changed_board(folder)
    settings = board.with_suffix(".kicad_pro")
    text = settings.read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new, 1)
    settings.write_text(text)
    convert(board, folder / "mini.epro2", "", kicad_cli="kicad-cli")
    with zipfile.ZipFile(folder / "mini.epro2") as archive:
        rules = {json.loads(h["id"])[1]: f["ruleContext"] for h, f in _records(archive.read("mini.epru").decode())
                 if h["type"] == "RULE" and f["ruleState"] == "DEFAULT"}
    return [[round(gap * 0.0254, 3) for gap in row] for row in rules["SAFE"]["safeSpacing"][0]["content"]], round(rules["OTHER"]["holeClearance"] * 0.0254, 3)


def test_edge_check_switched_off_in_kicad(tools, tmp_path):
    rows, _ = spacings(tools, tmp_path, ('{"rules":', '{"rule_severities": {"copper_edge_clearance": "ignore"}, "rules":'))
    assert rows[11][0] == 0 and rows[11][7] == 0.4  # a pour keeps its distance even so


def test_gaps_of_holes_and_those_a_source_does_not_give(tools, tmp_path):
    rows, holes = spacings(tools, tmp_path, ('"min_hole_to_hole": 0.25', '"min_hole_to_hole": 0.3, "min_hole_clearance": 0.35'))
    assert (rows[0], rows[12][:8], holes) == ([.15], [.35] * 8, .3)
    # null is what the importers of other tools' files leave where they found nothing: EasyEDA's own stay
    rows, holes = spacings(tools, tmp_path, ('0.4, "min_hole_to_hole": 0.25', 'null, "min_hole_to_hole": null, "min_hole_clearance": null'),
                           ('"clearance": 0.15', '"clearance": null'))
    assert (rows[0], rows[5][0], rows[11][0], rows[12][0], holes) == ([.102], .152, .3, .175, .3)


def test_vias_that_stand_on_one_another():
    via = lambda x, *on: Pad("via", "", "A", frozenset(on), Shape(((x, 0),), .2), (x, 0), .1, via=True)  # noqa: E731
    board = replace(read_board(BOARD), pads=[via(0, 0, 1), via(0, 1, 2), via(1, 0, 1), via(1, 2, 3), via(2, 0, 1)])
    assert kicad_easyeda._stacked(board) == 2  # those at 1 have no layer in common


def test_height_of_a_part_has_its_unit(tools, tmp_path):
    value = '(property "Value" "x"'
    copies = Copies(read_source(changed_board(tmp_path, (value, '(property "Height" "0.75" (at 0 0 0) (layer "F.Fab")) ' + value)), "", tmp_path))
    assert '"Height" "0.75mm"' in copies.files["mini.kicad_pcb"] and any("height" in k for k in copies.source.changed)


def test_pins_and_wires_easyeda_would_join(tools):
    copies = Copies(read_source(BOARD, "", MINI))
    pin = '(pin {} line (at {} 0 0) (length 2.54) (name "N") (number "{}"))'
    library = '(lib_symbols (symbol "x:U" (symbol "U_1_1" ' + " ".join(
        (pin.format("no_connect", -5, 1), pin.format("no_connect", -5, 2), pin.format("passive", 5, 3), pin.format("passive", 9, 3))) + ")))"
    pins = [p for p in parse(copies.pins_apart(library))[1][2] if p[0] == "pin"]
    assert [p[3][1] for p in pins] == [-5, -4.8412, 5, 9]  # the second unused pin starts a little further in
    assert [p[-1][1] for p in pins] == ["1", "2", "3", f"3{TWIN}1"]
    wire = '(wire (pts (xy {} {}) (xy {} {})) (uuid "11363980-7324-5510-9276-14a68868827f"))'
    text = f'(kicad_sch (lib_symbols) {wire.format(0, 0, 10, 0)} {wire.format(4, 0, 4, 5)} {wire.format(8, 0, 8, 5)} (junction (at 8 0)))'
    tree = parse(copies.apart(text, parse(text), copies.source.pages[0]))
    assert [[p[1:] for p in row[1][1:]] for row in tree if row[0] == "wire"][:2] == [[[0, 0], [3.365, 0]], [[4.635, 0], [10, 0]]]
    names = [row[1] for row in tree if row[0] == "label"]
    assert len(names) == 2 and len({*names}) == 1


def test_board_takes_the_names_of_the_sheets():
    pad = lambda ref, number, net: Pad(ref, number, net, None, Shape(((0.0, 0.0),), radius=1), (0.0, 0.0))  # noqa: E731
    board = replace(read_board(BOARD), pads=[pad("D1", "1", "Net-(D1-Pad1)"), pad("R1", "1", "Net-(D1-Pad1)"), pad("R1", "2", "A"),
                                             pad("R2", "1", "B"), pad("R2", "2", "OLD"), pad("J1", "1", "Net-(J1-Pad1)")])
    pins = {("D1", "1"): "Net-(D1-K)", ("R1", "1"): "Net-(D1-K)", ("R1", "2"): "B", ("R2", "1"): "A", ("R2", "2"): "NEW",
            ("J1", "1"): None, ("J2", "1"): None}
    board.pads += [pad("J2", "1", "SIG"), pad("U7", "1", "SIG")]  # U7 is two parts of the sheets: its pins are not known there
    assert as_on_sheets(pins, board) == {"Net-(D1-Pad1)": "Net-(D1-K)", "OLD": "NEW"}  # A and B changed places: a real difference
    assert pins["J1", "1"] == "Net-(J1-Pad1)" and pins["J2", "1"] is None  # a pin the sheets leave open, with copper of its own on the board


def test_short_track_where_the_pour_of_kicad_is_copper(tools):
    source = read_source(BOARD, "", MINI)
    pads = [Pad("U9", "1", "GND", frozenset({0}), Shape(tuple(square(x, 0, 1)), filled=True), (x + .5, .5)) for x in (0, 3, 9)]
    around = [(-1, -1), (4, -1), (4, 3), (1.8, 3), (1.8, 1.5), (-1, 1.5)]  # KiCad's copper goes to the second pad and up
    source.sent.pads, source.sent.stats["fills"] = pads, [("GND", 0, tuple(map(tuple, around)))]
    lone = ("GND", "U9_1", (.5, .5)), ("GND", "U9_1", (9.5, .5))
    track, = bridges(source, {0: 1, 1: 2}, [*lone], {})
    assert track.a == (.5, .5) and 3 < track.b[0] < 4 and (track.net, track.width) == ("GND", .25)  # the third has no way
    assert len(bridges(source, {0: 1, 1: 2}, [("GND", "", (50, 50))], {})) == 1  # the editor names a figure of copper for a piece, no pad
    source.sent.pads, source.sent.stats["fills"] = [pads[0], replace(pads[0], number="2", shape=Shape(tuple(square(1, 0, 1)), filled=True))], []
    met, = bridges(source, {0: 1, 1: 2}, [lone[0], ("GND", "U9_2", (1.5, .5))], {})  # two pads that touch, and the editor calls both open
    assert met.a[0] < 1 < met.b[0] or met.b[0] < 1 < met.a[0]
    source.sent.pads, source.sent.stats["fills"] = pads, [("GND", 0, tuple(map(tuple, around)))]
    # all three open: the way leads to the editor's own copper instead, around the corner of KiCad's
    way = bridges(source, {0: 1, 1: 2}, [*lone, ("GND", "U9_1", (3.5, .5))], {("GND", 1): [[square(2, 2, 1)]]})
    assert all(s.width >= min(t.width for t in source.sent.segments) for s in way)
    assert {s.a for s in way} >= {(.5, .5), (3.5, .5)} and max(s.b[1] for s in way) > 2 and all(s.b[1] < 1.5 or s.b[0] > 1.8 for s in way)
    tree = [{"name": "Connection Error", "list": [{"errorType": "Connection Error", "obj1": {"suffix": "(GND): J2_B4_A9"},
                                                   "explanation": {"errData": {"position": {"x": 100, "y": -200}}}}]}]
    assert _open_ends(tree) == [("GND", "J2_B4_A9", (pytest.approx(25.4), pytest.approx(-50.8)))]


def test_the_search_for_short_tracks_ends_where_an_area_goes_around_another(tools):
    """The middle of the bent area lies on the other one: what starts there has arrived, and has joined nothing."""
    source = read_source(BOARD, "", MINI)
    bent = Shape(((0, 0), (4, 0), (4, .5), (.5, .5), (.5, 4), (0, 4)), filled=True)
    source.sent.pads = [Pad("", "1", "GND", frozenset({0}), bent, bent.centre()),
                        *(Pad("", "2", "GND", frozenset({0}), Shape(tuple(square(x, 1.5, 1)), filled=True), (x + .5, 2)) for x in (1.5, 2))]
    source.sent.stats["fills"] = []
    assert bridges(source, {0: 1, 1: 2}, [("GND", "", bent.centre())], {}) == []


def test_short_tracks_go_from_pad_to_pad_to_the_copper_a_via_holds(tools):
    """A row of narrow pads KiCad joins by spokes as narrow, up to an island that is not the pour's largest."""
    source, bar = read_source(BOARD, "", MINI), lambda x0, y0, x1, y1: ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    pads = [Pad("C", str(y), "GND", frozenset({0}), Shape(bar(-.15, y - .5, .15, y + .5), filled=True), (0, y)) for y in (0, 2)]
    source.sent.pads = [*pads, Pad("", "", "GND", None, Shape(((1, 4),), .3), (1, 4), .3, via=True)]
    source.sent.stats["fills"] = [("GND", 0, bar(-.13, .4, .13, 3.5)), ("GND", 0, bar(-2, 3, 2, 5))]
    islands = [[[*bar(-2, 3, 2, 5)]], [[*bar(10, 10, 30, 30)]], [[(0, 2), (0, 3.1)]]]  # the last is a spoke the editor does not count
    way = bridges(source, {0: 1, 1: 2}, [("GND", "C_0", (0, 0)), ("GND", "C_2", (0, 2))], {("GND", 1): islands})
    copper = [([0], land_of(p.shape)) for p in pads] + [([0], land_of(s.shape)) for s in way] + [([0], copper_of(islands[0]))]
    assert len(way) == 2 and len(set(pieces(copper))) == 1
    source.sent.segments = [replace(source.sent.segments[0], width=.3)]  # wider than KiCad's spokes, a track of the board has no room
    assert {s.width for s in bridges(source, {0: 1, 1: 2}, [("GND", "C_0", (0, 0)), ("GND", "C_2", (0, 2))], {("GND", 1): islands[:2]})} == {.25}


def test_short_tracks_from_a_hole_without_a_land_are_as_many_as_kicad_s_spokes(tools):
    source, bar = read_source(BOARD, "", MINI), lambda x0, y0, x1, y1: ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    pin = Pad("J", "1", "GND", None, Shape(((0, 0),), .8), (0, 0), 1.0, lands={1: None})
    source.sent.pads = [pin, Pad("", "", "GND", None, Shape(((2, 2),), .3), (2, 2), .3, via=True)]
    spokes = bar(-2, -.13, 2, .13), bar(-.13, -2, .13, 2)
    source.sent.stats["fills"] = [("GND", 1, ring) for ring in (*spokes, bar(1, -3, 3, 3), bar(-3, -3, -1, 3), bar(-3, 1, 3, 3), bar(-3, -3, 3, -1))]
    around = [[*bar(-3, -3, 3, 3)], [*bar(-1, -1, 1, 1)]]  # the editor's own, without a spoke; under it lies a land, on another layer
    way = bridges(source, {0: 1, 1: 2}, [("GND", "J_1", (0, 0))], {("GND", 2): [around]})
    assert {s.layer for s in way} == {1} and {s.width for s in way} == {.25} and len(way) == 4
    assert {(round(s.b[0]), round(s.b[1])) for s in way} == {(1, 0), (-1, 0), (0, 1), (0, -1)}


def test_pours_the_editor_left_empty_are_named(tmp_path):
    """Right after the import no pour holds copper."""
    records = _records(imported())
    easyeda_pro.pack(tmp_path / "bare.epro2", "bare", _text(records))
    bare = _bare_pours(tmp_path / "bare.epro2")
    assert len(bare) == sum(h["type"] == "POUR" for h, _ in records) and all(name.startswith("GND on layer") for name in bare)
    at, ident = next((i, h["id"]) for i, (h, _) in enumerate(records) if h["type"] == "POUR")
    records.insert(at + 1, [{"type": "POURED", "ticket": 1, "id": json.dumps(["POURED", ident])}, {"pourFill": [{"path": [[0, 0]]}]}])
    easyeda_pro.pack(tmp_path / "full.epro2", "full", _text(records))
    assert len(_bare_pours(tmp_path / "full.epro2")) == len(bare) - 1


def test_a_hole_that_rounding_flattened_is_left_out():
    """A hole of two corners in an area makes the editor leave the whole area out of its Gerber files."""
    hole, flat = [(2, 2), (4, 2), (4, 4)], [(6, 6), (8, 6), (8, 6.00002)]
    outline, *holes = kicad_easyeda._paths(Shape(tuple(seamed([(0, 0), (10, 0), (10, 10), (0, 10)], [hole, flat])), filled=True))
    assert len(outline) >= 11 and [len(ring) for ring in holes] == [9]
