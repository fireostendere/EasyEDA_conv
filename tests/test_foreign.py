"""Projects of other tools by KiCad 11: its new board format, and what its importers leave to be put right."""


import pytest

from easyeda_conv import altium, foreign, kicad_program, kicad_rules
from easyeda_conv.kicad_11 import Unsupported, as_ten
from easyeda_conv.kicad_board import read_board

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


def test_altium_s_clearances_by_kind_of_copper():
    rule = lambda priority, gap, one="All", two="All", **more: {  # noqa: E731
        "RULEKIND": "Clearance", "NAME": f"rule {priority}", "PRIORITY": str(priority), "GAP": f"{gap}mil", "SCOPE1EXPRESSION": one, "SCOPE2EXPRESSION": two, **more}
    kinds = "ClearanceObj_Track-ClearanceObj_Track:60000;ClearanceObj_Track-ClearanceObj_THPad:80000;ClearanceObj_Via-ClearanceObj_Hole:110000"
    said, least, odd = altium.clearances([  # the weakest first
        rule(6, 12, OBJECTCLEARANCES=kinds), rule(5, 7, "InNet('A') Or (InNetClass('Power'))"), rule(4, 20, "InPolygon"),
        rule(3, 9, "(InLayerClass('Signal Layers') AND IsTrack)", "((IsVia))"), rule(2, 0, "IsKeepOut", "InComponentClass('Opto')"),
        rule(1, 1, "(InNet('A') Or InNet('B')) And IsPad")])
    assert least == pytest.approx(6 * 0.0254) and odd == ["rule 2", "rule 1"]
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
    assert [round(c.low / 0.0254, 3) for c in kicad_rules.custom(said) if c.what == "hole_clearance"] == [11]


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


def test_kicad_that_breaks_down_is_run_again(tmp_path):
    program = tmp_path / "kicad-cli"
    program.write_text(f"#!/bin/sh\necho x >> {tmp_path}/runs\n[ $(wc -l < {tmp_path}/runs) -lt 2 ] && exit 5\necho 11.0.0\n")
    program.chmod(0o755)
    assert kicad_program.release(str(program)) == 11 and len((tmp_path / "runs").read_text().split()) == 2
    assert kicad_program.release(str(tmp_path / "none")) == 0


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
    assert [p.name for p in found.paths] == ["b.PcbDoc", "top.SchDoc"]  # the sheet below comes with the one on top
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
    assert source.twice == {("R1", "1")}  # two parts with one designator: neither net is taken for the other
