"""Projects of other tools by KiCad 11: its new board format, and what its importers leave to be put right."""

import json
import os

import pytest

from easyeda_conv import altium, eagle, foreign, kicad_program, kicad_rules
from easyeda_conv.kicad_11 import Unsupported, as_ten
from easyeda_conv.kicad_board import read_board

SCRIPT = pytest.mark.skipif(os.name == "nt", reason="a script of the shell stands in for KiCad")
BOARD = '''(kicad_pcb (version 20261217) (generator "pcbnew")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user) (25 "Edge.Cuts" user))
 (footprint "lib:one" (layer "F.Cu") (uuid "00000000-0000-0000-0000-000000000001")
  (transform (translate 100 50) (rotate 90) (scale 1 1))
  (property "Reference" "USB" (at 1 2 0) (layer "F.SilkS") (uuid "00000000-0000-0000-0000-000000000002") (effects (font (size 1 1))))
  (path "/00000000-0000-0000-0000-0000000000aa/%s")
  (pad "1" smd rect (at 2 0 90) (size 1 0.5) (layers "F.Cu") (net "A"))
  (pad "2" non_component circle (at 0 0 90) (size 1 1) (drill 0.5) (layers "*.Cu") (net "B"))
  (zone (net "A") (layer "F.Cu") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 2))))
  (model (type extruded) (overall_height 1))))
'''


def test_a_board_of_kicad_11_reads_as_one_of_kicad_10(tmp_path):
    ten = as_ten(BOARD)
    assert "(at 100.000000 50.000000 90)" in ten and "transform" not in ten and "extruded" not in ten
    assert "(at 1 2 90)" in ten  # a text's angle counts from the board
    assert "(xy 102.000000 49.000000)" in ten  # and a zone lies on the board
    (tmp_path / "b.kicad_pcb").write_text(BOARD)
    pads = {p.number: p for p in read_board(tmp_path / "b.kicad_pcb").pads}
    assert pads["1"].at == pytest.approx((100, -48)) and pads["2"].hole == 0.5
    with pytest.raises(Unsupported, match="scaled"):
        as_ten(BOARD.replace("(scale 1 1)", "(scale 2 1)"))


def test_a_part_is_called_as_on_the_sheets_and_keeps_its_text(tmp_path):
    ident = str(altium.uuid.uuid5(altium.IDS, "\\HDORYLVI"))
    text, n = foreign.designated(BOARD % ident, {ident: "J1"})
    assert n == 1 and '(property "Reference" "J1" (at 1 2 0) (layer "F.SilkS") (hide yes)' in text and '(fp_text user "USB" (at 1 2 0)' in text
    assert foreign.designated(BOARD % ident, {ident: "USB"})[1] == 0


def test_a_part_of_eagle_without_a_number_keeps_its_name(tmp_path):
    (tmp_path / "a.brd").write_text('<element name="BATT+" x="1"/><element name="R" x="1"/><element name="R0" x="1"/><element name="C1" x="1"/>')
    (tmp_path / "a.sch").write_text('<part name="A&amp;B" library="x"/>')
    old = [bytes((0x10, 0, 1)), b"\x2f\0R-3D-FIX1", b"\x2f\0GND", b"\x2f\0\x7f\0\x09\0", b"\x22\0LINE", b"FGPMMOPA6B"]
    (tmp_path / "b.brd").write_bytes(b"".join(record.ljust(24, b"\0") for record in old))  # as version 5 wrote it
    assert foreign.unnumbered([tmp_path / "b.brd"]) == {"R-3D-FIX0": "R-3D-FIX", "GND0": "GND", "FGPMMOPA6B0": "FGPMMOPA6B"}
    names = foreign.unnumbered([tmp_path / "a.brd", tmp_path / "a.sch"])
    assert names == {"BATT+0": "BATT+", "A&B0": "A&B"}  # R0 is a part of its own
    assert foreign.own_names('(property "Reference" "BATT+0" (at 0 0)) (reference "BATT+0") (property "Value" "BATT+0") (reference "C10")', names) == \
        '(property "Reference" "BATT+" (at 0 0)) (reference "BATT+") (property "Value" "BATT+0") (reference "C10")'


def test_altium_s_clearances_by_kind_of_copper():
    rule = lambda priority, gap, one="All", two="All", **more: {  # noqa: E731
        "RULEKIND": "Clearance", "NAME": f"rule {priority}", "PRIORITY": str(priority), "GAP": f"{gap}mil", "SCOPE1EXPRESSION": one, "SCOPE2EXPRESSION": two, **more}
    kinds = "ClearanceObj_Track-ClearanceObj_Track:60000;ClearanceObj_Track-ClearanceObj_THPad:80000;ClearanceObj_Via-ClearanceObj_Hole:110000"
    own = altium.clearances([  # the weakest first
        rule(6, 12, OBJECTCLEARANCES=kinds), rule(5, 7, "InNet('A') Or (InNetClass('Power'))"), rule(4, 20, "InPolygon"),
        rule(3, 9, "(InLayerClass('Signal Layers') AND IsTrack)", "((IsVia))"), rule(2, 0, "IsKeepOut", "InComponentClass('Opto')"),
        rule(1, 1, "(InNet('A') Or InNet('B')) And IsPad"), rule(1, 20, RULEKIND="BoardOutlineClearance", OBJECTCLEARANCES="ClearanceObj_Track-ClearanceObj_OutlineEdge:250000"),
        rule(1, 8, RULEKIND="HoleToHoleClearance"), rule(2, 10, RULEKIND="DiffPairsRouting", MINLIMIT="10mil", MOSTFREQGAP="10mil"),
        rule(1, 10, "InDifferentialPair('USB')", RULEKIND="DiffPairsRouting", MINLIMIT="4mil", MOSTFREQGAP="5mil"), rule(7, 3, "OnLayer('Top Overlay')", RULEKIND="BoardOutlineClearance")])
    said = own.written()
    assert own.least == pytest.approx(6 * 0.0254) and own.odd == ["rule 2", "rule 1", "rule 7"]
    assert {k: round(v / 0.0254, 3) for k, v in own.limits.items()} == {"min_copper_edge_clearance": 20, "min_hole_to_hole": 8,
                                                                         "min_hole_clearance": 11}
    assert [(c.kinds[0], round(c.low / 0.0254, 3)) for c in kicad_rules.custom(said) if c.what == "edge_clearance"] == [((0,), 25)]
    assert [(round(c.low / 0.0254, 3), round(c.best / 0.0254, 3)) for c in kicad_rules.custom(said) if c.what == "diff_pair_gap"] == [(4, 5)]
    got = {}
    for one in kicad_rules.custom(said):  # the later ones are the stronger
        assert one.exact
        for i in one.kinds[0] or ():
            for j in one.kinds[1] or ():
                got[one.scope, max(i, j), min(i, j)] = round(one.low / 0.0254, 3)
    TRACK, SMD, HOLED, VIA, POUR = 0, 1, 2, 5, 7
    everywhere = {pair: got[kicad_rules.ALL, *pair] for pair in ((TRACK, TRACK), (HOLED, TRACK), (SMD, TRACK), (VIA, TRACK), (POUR, TRACK), (POUR, POUR))}
    assert everywhere == {(TRACK, TRACK): 6, (HOLED, TRACK): 8, (SMD, TRACK): 12, (VIA, TRACK): 9, (POUR, TRACK): 20, (POUR, POUR): 20}
    assert [got[scope, i, TRACK] for scope in (("NET", "A"), ("NET_CLASS", "Power")) for i in (TRACK, SMD, VIA, POUR)] == [7, 7, 9, 20] * 2


def test_eagle_s_clearances_are_the_larger_of_its_rules_and_its_classes(tmp_path):
    values = {"WireWire": "6mil", "WirePad": "7mil", "WireVia": "0.2mm", "PadPad": "6mil", "PadVia": "6mil", "ViaVia": "6mil",
              "CopperDimension": "15mil", "Drill": "10mil"}
    rings = {"PadTop": "10mil", "PadInner": "10mil", "PadBottom": "10mil", "ViaOuter": "5mil", "ViaInner": "8mil"}
    board = tmp_path / "a.brd"
    board.write_text('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE eagle SYSTEM "eagle.dtd">\n<eagle version="6.4"><drawing><board>'
                     f'<designrules>{"".join(f"""<param name="{k}" value="{v}"/>""" for k, v in ({f"md{k}": v for k, v in values.items()} | {f"rlMin{k}": v for k, v in rings.items()}).items())}</designrules>'
                     '<classes><class number="0" name="default" width="0" drill="0"/>'
                     '<class number="1" name="power" width="0" drill="0"><clearance class="1" value="0.18"/></class>'
                     '<class number="2" name="HV" width="0" drill="0"><clearance class="1" value="0.9"/></class></classes>'
                     '</board></drawing></eagle>')
    own = eagle.clearances(board)
    got = {(scope, pair): round(gap, 4) for scope, table in own.tables.items() for pair, gap in table.items()}
    of = lambda scope: [got[scope, pair] for pair in (("Track", "Track"), ("Track", "SMDPad"), ("Poly", "Via"), ("THPad", "Via"))]  # noqa: E731
    assert (of(""), of("A.hasNetclass('power')")) == ([.1524, .1778, .2, .1524], [.18, .18, .2, .18]) and len(own.tables) == 2
    assert own.odd == ["0.9 mm between the net classes HV and power", "0.381 mm between copper and a hole that is not plated"]
    assert own.limits == {"min_copper_edge_clearance": pytest.approx(.381), "min_hole_to_hole": pytest.approx(.254),
                          "min_hole_clearance": pytest.approx(.2794)}  # a via's ring and the gap around it
    board.write_bytes(b"\x10\x80")  # up to version 5
    assert eagle.clearances(board) is None


@pytest.mark.parametrize("own", [None, altium.Clearances({"": {("Track", "Track"): .1}}, ["odd"], {"min_hole_to_hole": .3})])
def test_the_rules_of_the_source_take_the_place_of_kicad_s_own(tmp_path, own):
    project = tmp_path / "design.kicad_pro"
    classes = [{"name": "Default", "clearance": .2}, {"name": "power", "clearance": .4}, {"name": "x", "clearance": .2}]
    project.write_text(json.dumps({"board": {"design_settings": {"rules": {"min_clearance": .15}}}, "net_settings": {"classes": classes}}))
    lost = foreign.ruled(project, own)
    made = json.loads(project.read_text())
    least = .1 if own else .15
    assert made["board"]["design_settings"]["rules"] == {"min_clearance": least, "min_copper_edge_clearance": None,  # KiCad's own numbers
                                                         "min_hole_to_hole": .3 if own else None, "min_hole_clearance": None}
    assert [c["clearance"] for c in made["net_settings"]["classes"]] == [least, .4, least] and len(lost) == 3
    assert project.with_suffix(".kicad_dru").is_file() == (own is not None)


def test_a_source_without_any_rule(tmp_path):
    project = tmp_path / "design.kicad_pro"
    rules, classes = {"min_clearance": 0.0, "min_copper_edge_clearance": .3}, [{"name": "Default", "clearance": .2}, {"name": "power", "clearance": .4}]
    project.write_text(json.dumps({"board": {"design_settings": {"rules": rules}}, "net_settings": {"classes": classes}}))
    assert "the source gives no gap between copper and copper for the whole board: EasyEDA's own rule stays" in foreign.ruled(project, None)
    made = json.loads(project.read_text())
    assert [c["clearance"] for c in made["net_settings"]["classes"]] == [None, .4]
    assert made["board"]["design_settings"]["rules"]["min_copper_edge_clearance"] == .3


SHEET = '''(kicad_sch (version 20261130)
 (lib_symbols (symbol "l:GND" (power global) (property "Value" "GND")) (symbol "l:none" (power global)) (symbol "l:R" (property "Value" "R")))
 (symbol (lib_id "l:GND") (property "Value" "GND")) (symbol (lib_id "l:none") (property "Value" ""))
 (hierarchical_label "IN" (shape input) (at 0 0 0)) (label "GND" (at 1 0 0)) (label "SDA" (at 2 0 0)))
'''


def test_names_reach_as_far_as_in_altium():
    flat = foreign.reaching(SHEET, ports=True, labels=False)
    assert '(global_label "IN" (shape input)' in flat and '(label "SDA"' in flat
    assert '(global_label "GND" (shape passive)' in flat  # a net label called like a power port of its sheet is on that net
    assert '(lib_id "l:none")' not in flat  # a power port without a name names nothing
    assert '(global_label "SDA"' in foreign.reaching(SHEET, ports=True, labels=True)
    assert "hierarchical_label" in foreign.reaching(SHEET, ports=False, labels=False)


PARTS = '''(kicad_sch (version 20261130)
 (lib_symbols (symbol "l:GND" (power global)) (symbol "l:R" (symbol "R_1_1" (pin passive line (at 0 5.08 270) (length 1.27) (number "1")))))
 (wire (pts (xy 72.5839 39.9918) (xy 80 39.9918)))
 (sheet (property "Reference Suffix" "_CH1"))
 (symbol (lib_id "l:GND") (at 0 0 0) (property "Reference" "NetPort1") (instances (project "p" (path "/a" (reference "NetPort1")))))
 (symbol (lib_id "l:R") (at 72.5841 45.0718 0) (property "Reference" "R") (instances (project "" (path "/b" (reference "R1"))))))
'''


def test_what_the_importers_leave_to_be_put_right():
    assert '"R1") (instances' in foreign.called(PARTS)  # the designator KiCad has under a sheet that is not there
    assert "(xy 72.5841 39.9918) (xy 80 39.9918)" in foreign.met(PARTS)  # a wire that rounding parted from its pin
    netlist = foreign.for_netlist(PARTS)
    assert netlist.count('"#NetPort1"') == 2 and '"Reference Suffix" "")' in netlist and '"Reference" "R"' in netlist


def test_a_sheet_of_altium_saved_as_text(tmp_path):
    (tmp_path / "a.SchDoc").write_bytes(b"|HEADER=Protel for Windows|WEIGHT=2\r\n|RECORD=31|FONTIDCOUNT=1\r\n|RECORD=1|UniqueID=AB|%UTF8%Text=\xce\xa9\r\n")
    assert altium.records(tmp_path / "a.SchDoc")[2] == {"RECORD": "1", "UNIQUEID": "AB", "TEXT": "\u03a9"}
    (tmp_path / "b.SchDoc").write_text("no sheet")
    with pytest.raises(ValueError, match="no sheet of Altium"):
        altium.records(tmp_path / "b.SchDoc")


@SCRIPT
def test_kicad_that_breaks_down_is_run_again(tmp_path):
    program = tmp_path / "kicad-cli"
    # it breaks down once, and once WSL gives up waiting for it
    program.write_text(f"#!/bin/sh\necho x >> {tmp_path}/runs\nn=$(wc -l < {tmp_path}/runs)\n[ $n = 1 ] && exit 5\n"
                       "[ $n = 2 ] && echo '<3>WSL (1 - ) ERROR: UtilAcceptVsock:281: accept4 failed 110' >&2 && exit 1\necho 11.0.0\n")
    program.chmod(0o755)
    assert kicad_program.release(str(program)) == 11 and len((tmp_path / "runs").read_text().split()) == 3
    assert kicad_program.release(str(tmp_path / "none")) == 0


@SCRIPT
def test_kicad_speaks_english_whatever_the_system_speaks(tmp_path):
    program = tmp_path / "kicad-cli"
    program.write_text("#!/bin/sh\n[ $1 = version ] && echo 11.0.0 && exit\ncat $KICAD_CONFIG_HOME/11.0/kicad_common.json\n"
                       r"""printf "%s\n" "Unable to read '\\\\wsl\\tmp\\a b\\cut.brd' of '/tmp/x/y.brd'" >&2""" + "\nexit 3\n")
    program.chmod(0o755)
    said = kicad_program.said(kicad_program.run(str(program), "import"))
    assert '"language": "English"' in said and said.endswith("Unable to read 'cut.brd' of 'y.brd'")


def test_the_files_of_an_altium_project(tmp_path, monkeypatch):
    rows = {"top.SchDoc": [{}, {"RECORD": "33", "TEXT": "LOW.schdoc"}, {"RECORD": "18"}],
            "low.SchDoc": [{}, {"RECORD": "1", "UNIQUEID": "HDORYLVI"}, {"RECORD": "34", "OWNERINDEX": "0", "TEXT": "J1"}]}
    monkeypatch.setattr(altium, "records", lambda path: rows[path.name])
    for name in (*rows, "b.PcbDoc", "other.PcbDoc"):
        (tmp_path / name).write_text("")
    project = tmp_path / "p.PrjPcb"
    project.write_text("[Design]\nHierarchyMode=0\n[Document1]\nDocumentPath=top.SchDoc\n[Document2]\nDocumentPath=B.PcbDoc\n"
                       "[Document3]\nDocumentPath=..\\gone\\lost.SchDoc\n")
    found = foreign.gather([project])
    assert [p.name.lower() for p in found.paths] == ["b.pcbdoc", "top.schdoc"]  # the sheet below comes with the one on top
    assert found.altium.missing == ["lost.SchDoc"] and found.altium.reach() == (True, False)
    assert found.altium.designators()[str(altium.uuid.uuid5(altium.IDS, "\\HDORYLVI"))] == "J1"
    assert foreign.gather([tmp_path / "b.PcbDoc"]).paths == found.paths  # the board alone leads to its project
    rows["top.SchDoc"].append({"RECORD": "16"})
    assert altium.Project.read(project).reach() == (False, False)
    project.write_text("[Document1]\nDocumentPath=gone.SchDoc\n")
    with pytest.raises(ValueError, match="names no board and no sheet"):
        foreign.gather([project])


def test_a_net_marked_as_not_connected_still_joins_its_pins(monkeypatch, tmp_path):
    from easyeda_conv import kicad_easyeda
    net = lambda name, *pins: f'<net name="{name}">' + "".join(f'<node ref="{r}" pin="{p}"/>' for r, p in pins) + "</net>"  # noqa: E731
    tree = kicad_easyeda.ET.fromstring("<export><nets>" + net("unconnected-(U1-NR-Pad4)", ("U1", "4"), ("C1", "2")) + net("unconnected-(U1-NC-Pad5)", ("U1", "5"))
                                       + net("", ("U1", "1"), ("C1", "1")) + net("A", ("R1", "1")) + net("B", ("R1", "1")) + "</nets></export>")
    monkeypatch.setattr(kicad_easyeda, "netlist", lambda *_: tree)
    (tmp_path / "e.kicad_pcb").write_text(foreign.EMPTY)
    (tmp_path / "e.kicad_sch").write_text('(kicad_sch (version 20260306) (uuid "00000000-0000-0000-0000-000000000001"))')
    source = kicad_easyeda.read_source(tmp_path / "e.kicad_pcb", "", tmp_path)
    assert source.pins == {("U1", "4"): "Net-(U1-NR-Pad4)", ("C1", "2"): "Net-(U1-NR-Pad4)", ("U1", "5"): None,
                           ("U1", "1"): "Net-(C1-Pad1)", ("C1", "1"): "Net-(C1-Pad1)"}
    assert source.twice == {("R1", "1"): {"A", "B"}}  # two parts with one designator: neither net is taken for the other
