"""The EasyEDA Pro -> KiCad converter on the small projects of the reader's tests. KiCad itself is asked where it is
installed; elsewhere its part is left out and the files are read back by this package alone."""

import json
import math
import re
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from test_easyeda_pro import R0603, board, epro, project, text  # noqa: F401

from easyeda_conv import easyeda_kicad, easyeda_pro, kicad_program
from easyeda_conv.cli import main
from easyeda_conv.easyeda_kicad import convert
from easyeda_conv.easyeda_kicad_board import Written, middle, smooth
from easyeda_conv.easyeda_kicad_sheets import Names, Sheets, escaped, whole
from easyeda_conv.geom import polygon_area
from easyeda_conv.kicad_board import read_board

MINI = Path(__file__).parent / "fixtures" / "kicad_easyeda"
MIL = 0.0254


def installed() -> bool:
    try:
        return bool(kicad_program.find())
    except ValueError:
        return False


needs_kicad = pytest.mark.skipif(not installed(), reason="KiCad is not installed")


def changed(source: Path, out: Path, *pairs: tuple[bytes, bytes]) -> Path:
    """A copy of a project with some of its text replaced; KiCad takes an even number of copper layers alone."""
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(out, "w") as b:
        for item in a.infolist():
            data = a.read(item.filename)
            for old, new in ((b'"Inner2", 0', b'"Inner2", 3'), *pairs):
                data = data.replace(old, new)
            b.writestr(item, data)
    return out


@pytest.fixture
def silent(monkeypatch):
    """KiCad's check with nothing to say; the test may put in what KiCad does to the board and which nets it calls open."""
    said = {"does": lambda file: None, "open": []}

    def checked(folder, title, sheets, cli):
        said["does"](folder / f"{title}.kicad_pcb")
        return {"violations": [], "unconnected_items": [{"items": [{"description": f"Track [{net}] on F.Cu"}]} for net in said["open"]]}

    monkeypatch.setattr(easyeda_kicad, "checked", checked)
    monkeypatch.setattr(kicad_program, "find", lambda: "kicad-cli")
    return said


def test_a_board_goes_over_whole(tmp_path, epro, silent):  # noqa: F811
    report = convert(changed(epro, tmp_path / "in.epro"), tmp_path / "out")
    assert report["compared"] == {"pads": 7, "tracks": 3, "arcs": 1, "vias": 1, "pours": 1, "outline": 1, "holes": 3,
                                  "areas of pads": 7, "openings of pads": 14}
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == \
        ["fp-lib-table", "out.kicad_dru", "out.kicad_pcb", "out.kicad_pro", "out.pretty"]
    b = read_board(tmp_path / "out" / "out.kicad_pcb")
    assert b.footprints["R2"][1] and not b.footprints["R1"][1]  # the lower side and the upper
    assert {(p.owner, p.number): p.net for p in b.pads if p.part and p.owner[0] in "RJ"} == {
        ("R1", "1"): "GND", ("R1", "2"): "SIG", ("R2", "1"): "SIG", ("R2", "2"): "GND", ("J1", "1"): "SIG", ("J1", "2"): "GND"}
    rules = json.loads((tmp_path / "out" / "out.kicad_pro").read_text())
    assert rules["net_settings"]["classes"][0]["clearance"] == pytest.approx(6 * MIL, abs=1e-4)
    assert rules["board"]["design_settings"]["rules"]["min_track_width"] == pytest.approx(5 * MIL, abs=1e-4)
    with pytest.raises(ValueError, match="not empty"):
        convert(epro, tmp_path / "out")


def test_a_board_that_comes_back_otherwise_is_not_kept(tmp_path, epro, silent):  # noqa: F811
    source = changed(epro, tmp_path / "in.epro")
    silent["does"] = lambda file: file.write_text(re.sub(r"\n\s*\(segment .*", "", file.read_text(), count=1))
    with pytest.raises(ValueError, match="tracks: 1 missing"):
        convert(source, tmp_path / "out")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["demo.epro", "in.epro"]  # no folder, no draft
    assert main([str(source), "--out", str(tmp_path / "out"), "--kicad-cli", "kicad-cli"]) == 2


def test_nets_that_touch_in_the_source_are_named_and_no_reason_to_stop(tmp_path, epro, silent):  # noqa: F811
    def merges(file):  # as KiCad does with the tracks of two nets that touch
        t = file.read_text()
        net = {name: re.search(rf'\(net (\d+)\) \(net_name "{name}"|\(net (\d+) "{name}"\)', t) for name in ("SIG", "GND")}
        a, b = (next(g for g in net[n].groups() if g) for n in ("SIG", "GND"))
        file.write_text(re.sub(rf"(\(segment [^\n]*)\(net {a}\)", rf"\g<1>(net {b})", t, count=1))

    silent["does"] = merges
    report = convert(changed(epro, tmp_path / "in.epro"), tmp_path / "out")
    assert report["SHORTED_IN_THE_SOURCE"] == ["SIG touches GND: KiCad gives 1 of its tracks and vias the net GND"]


def test_copper_without_a_net_may_take_the_one_it_touches(tmp_path, epro, silent, monkeypatch):  # noqa: F811
    def names(file):  # as KiCad does with an area that touches a net and has none
        file.write_text(re.sub(r'(\(gr_poly [^\n]*\(layer "F.Cu"\))', r'\g<1> (net 1)', file.read_text(), count=1))

    area = b'["FILL", "f1", 0, "", 1, 0.2, 0, [[200, 200, "L", 400, 200, 400, 400, 200, 400, 200, 200]], 0]'
    silent["does"], silent["open"] = names, ["GND", "SIG"]
    monkeypatch.setattr(easyeda_kicad, "open_nets", lambda b: {"GND", "SIG"} if b.stats.get("fills") is not None else set())
    report = convert(changed(epro, tmp_path / "in.epro", (b'["PAD", "e10"', area + b'\n["PAD", "e10"')), tmp_path / "out")
    assert report["SHORTED_IN_THE_SOURCE"] == [] and "copper without a net, which KiCad gives the net of what it touches" in report["changed"]
    assert report["kicad_check"]["OPEN_ONLY_HERE"] == ["GND", "SIG"]  # no net is excused for it, as one that touches another is


def test_an_open_net_is_believed_when_its_copper_is_in_pieces(tmp_path, epro, silent):  # noqa: F811
    source, silent["open"] = changed(epro, tmp_path / "in.epro"), ["SIG"]
    for pieces, only in ((set(), []), ({"SIG"}, ["SIG"])):
        out = tmp_path / f"out{len(pieces)}"
        with pytest.MonkeyPatch.context() as patch:  # the source is whole; what KiCad saved is whole or not
            patch.setattr(easyeda_kicad, "open_nets", lambda board, pieces=pieces: pieces if board.stats.get("fills") is not None else set())
            report = convert(source, out)
        assert report["kicad_check"]["OPEN_ONLY_HERE"] == only
        assert any("calls open though their copper is in one piece (SIG)" in line for line in report["changed"]) == (not only)


def written(path: Path) -> tuple[Written, str]:
    source = easyeda_pro.load(path)
    names = Names()
    made = Written(source, easyeda_pro._board_key(source, None), "x", repr, {}, {}, lambda i: names.of(i, i), Counter(), Counter())
    return made, made.text_of()


@pytest.mark.parametrize("rule", [b"11.811", b"11.8111", b"11.81102"])  # 0.3 mm, however EasyEDA rounded it
def test_a_limit_is_no_wider_than_the_track_it_was_made_for(tmp_path, epro, rule):  # noqa: F811
    made, t = written(changed(epro, tmp_path / "in.epro", (b'["mm", 5, 10, 100]', b'["mm", %s, 11.811, 100]' % rule),
                              (b'530, 510, 1000, 510, 10', b'530, 510, 1000, 510, 11.811')))
    least = made.settings()[0]["board"]["design_settings"]["rules"]["min_track_width"]
    assert f"(width {least})" in t and least == pytest.approx(0.3, abs=1e-5)


def test_idle_pads_of_one_number_are_not_to_be_joined(epro):  # noqa: F811
    made, _ = written(epro)
    source = [*R0603, ["PAD", "e5", *R0603[2][2:]]]  # two pads with the number 2
    idle = "unconnected-(R9-Pad2)"
    nets = lambda: set(re.findall(r"unconnected-\(R9-Pad2\)\w*", "".join(  # noqa: E731
        made.footprint(source, 0.0, False, "R9", lambda pad: idle if pad == "2" else "", "k")[0])))
    assert nets() == {idle, f"{idle}_1"}
    made.wired.add(idle)  # a track joins them in the source
    assert nets() == {idle}


def test_the_edge_is_closed_and_has_no_scraps(tmp_path, epro):  # noqa: F811
    # 2 mil open at one corner, and a piece of 0.01 mil in the middle of a side
    edge = b'["POLY", "e1", 0, "", 11, 10, [0, 0, "L", 1000, 0, 1000.01, 0, 2000, 0, 2000, 1000, 0, 1000, 0, 2], 0]'
    made, t = written(changed(epro, tmp_path / "in.epro", (b'["POLY", "e1", 0, "", 11, 10, ["R", 0, 1000, 2000, 1000, 0, 0], 0]', edge)))
    pieces = [re.findall(r"\((?:start|end) (\S+) (\S+)\)", line) for line in t.split("\n") if "Edge.Cuts" in line and "gr_line" in line]
    assert len(pieces) == 6 and set(Counter(end for piece in pieces for end in piece).values()) == {2}
    assert made.changed["gaps of less than 0.1 mm in the board's outline, closed"] == 1
    assert smooth([((0, 0), (5, 0), 0.0), ((5, 0), (5.01, 0), 0.0), ((5.01, 0), (9, 0), 0.0)]) == [((0, 0), (5, 0), 0.0), ((5, 0), (9, 0), 0.0)]


def test_an_edge_of_pieces_shorter_than_the_gaps_it_may_have_is_whole():
    # a round cut-out of 48 pieces, each 0.066 mm long; open ends are joined across 0.127 mm
    ring = [(0.5 * math.cos(math.tau * i / 48), 0.5 * math.sin(math.tau * i / 48)) for i in range(48)]
    assert [len(r) for r in easyeda_pro._rings([[a, b] for a, b in zip(ring, ring[1:] + ring[:1])])] == [48]
    assert [len(r) for r in easyeda_pro._rings([[(0, 0.05), (0, 3), (3, 3)], [(3, 3), (3, 0), (0, 0)]])] == [5]  # a gap of 0.05 mm


def test_an_edge_drawn_twice_or_with_a_line_across_is_the_outermost_ring():
    sides = [[(0, 0), (9, 0)], [(9, 0), (9, 5)], [(9, 5), (0, 5)], [(0, 5), (0, 0)]]
    slot = [[(2, 2), (3, 2)], [(3, 2), (3, 3)], [(3, 3), (2, 3)], [(2, 3), (2, 2)]]
    rings = easyeda_pro._rings([*sides, *(side[::-1] for side in sides), [(4, 0), (4, 5)], *slot, [(7, 1), (8, 1)]])
    assert sorted(polygon_area(r) for r in rings) == [1, 45]
    assert easyeda_pro._rings(sides[:3]) == [] and easyeda_pro._rings([]) == []


def test_copper_drawn_on_a_pad_belongs_to_it(tmp_path, epro):  # noqa: F811
    area = lambda ident, x0, x1: ["FILL", ident, 0, "", 1, 0, 0, [[x0, -5, "L", x1, -5, x1, 5, x0, 5, x0, -5]]]  # noqa: E731
    first = json.dumps(R0603[-1]).encode()
    one = changed(epro, tmp_path / "one.epro", (first, first + b"\n" + json.dumps(area("f1", -80, -30)).encode()))
    t = written(one)[1]
    assert len(re.findall(r'\(pad "1" smd custom', t)) == 2 and "net_tie" not in t  # on R1 and on R2
    both = changed(epro, tmp_path / "both.epro", (first, first + b"\n" + json.dumps(area("f1", -30, 30)).encode()))
    t = written(both)[1]
    assert t.count('(net_tie_pad_groups "1, 2")') == 2 and "smd custom" not in t


def test_lands_and_openings_of_each_layer_go_over(tmp_path, epro, silent):  # noqa: F811
    """What a via and a drilled pad have on one layer and not on another, and an area of copper with a hole."""
    layers = lambda first, last, **pad: {"startLayer": first, "endLayer": last, "pad": {"padType": "ELLIPSE", **pad}}  # noqa: E731
    new = [["RULE", "9", "mask", 1, ["mm", 2, 2, None, None]],
           ["VIA", "v1", 0, "SIG", "", 700, 800, 12, 24, 0, 2, -1000, [15]],  # open above as pads are, no land on the third layer
           ["VIA", "v2", 0, "SIG", "", 800, 800, 12, 24, 0, -1000, 5, []],  # open below, wider than KiCad's vias can be
           ["PAD", "p1", 0, "GND", 12, "7", 1700, 300, 0, ["ROUND", 36, 36], ["ELLIPSE", 60, 60], [layers(2, 2, width=80, height=80)],
            0, 0, 0, 1, 0, 0, 0, None, None, 0, [15, 16]],
           ["PAD", "p2", 0, "GND", 12, "8", 1850, 300, 90, ["ROUND", 36, 36], ["RECT", 60, 90, 0], [layers(2, 2, width=20, height=20)],
            0, 0, 0, 1, 0, None, None, None, None, 0, [16]],
           ["PAD", "p3", 0, "GND", 12, "9", 1850, 600, 90, ["ROUND", 36, 36], ["RECT", 60, 90, 0],
            [{"startLayer": 2, "endLayer": 2, "pad": {"padType": "POLYGON", "path": [1800, 550, "L", 1900, 550, 1850, 660, 1800, 550]}}], 0, 0, 0, 1, 0, None, None],
           ["PAD", "p4", 0, "", 12, "5", 1700, 900, 0, ["ROUND", 36, 36], ["ELLIPSE", 60, 60], [], 0, 0, 0, 0, 0, None, None],  # no plating: KiCad drops its number
           ["FILL", "f1", 0, "GND", 1, 0.2, 0, [[200, 200, "L", 400, 200, 400, 400, 200, 400, 200, 200], [260, 260, "L", 260, 340, 340, 340, 340, 260, 260, 260],
                                                      ["CIRCLE", 230, 230, 10, False]], 0]]  # the second goes round as the outline does: no hole
    more = "\n".join(json.dumps(r) for r in new).encode()
    report = convert(changed(epro, tmp_path / "in.epro", (b'["PAD", "e10"', more + b'\n["PAD", "e10"')), tmp_path / "out")
    assert report["compared"]["lands of vias"] == 1 and report["compared"]["lands of pads"] == 4 and report["compared"]["openings of vias"] == 1
    assert any("openings of the mask over vias, drawn" in line for line in report["changed"])
    b = read_board(tmp_path / "out" / "out.kicad_pcb")
    lands = {p.number: {i: land and round(polygon_area(land.points) ** 0.5 if land.filled else 2 * land.radius, 2) for i, land in p.lands.items()} for p in b.pads if p.number in "789"}
    assert lands["7"] == {1: None, 2: None, 3: 2.03} and lands["8"] == {} and lands["9"][3] == pytest.approx(1.88, abs=0.01)
    assert next(p for p in b.pads if p.number == "8").layers == {0, 1}  # a land no larger than the hole is none
    assert polygon_area(next(p for p in b.pads if p.copper).shape.points) == pytest.approx((200 ** 2 - 80 ** 2) * MIL ** 2, rel=1e-4)
    assert [f.layer for f in b.stats["figures"] if f.layer.endswith("Mask")] == ["B.Mask"]


def test_small_things():
    assert escaped("A/B") == "A{slash}B"
    assert middle((0, 0), (2, 0), 180.0) == pytest.approx((1, -1)) and middle((0, 0), (2, 0), 0.0) == pytest.approx((1, 0))
    assert isinstance(whole(12.3), int)


def test_the_sheet_is_written_as_drawn(tmp_path, project):  # noqa: F811
    source, sch = easyeda_pro.load(project), easyeda_pro.read_schematic(project)
    sheets = Sheets(source, sch, easyeda_pro._sheets_of(source, None), "x", repr, lambda i: i, Counter(), Counter())
    page = sheets.files()["x.kicad_sch"]
    assert len(re.findall(r'\(lib_id "x:', page)) == 5  # three parts and two flags; the port is a label
    assert Counter(re.findall(r'\(global_label "(\w+)"', page)) == {"SIG": 2, "FAR": 1}
    assert sheets.names_of["SIG"] == {"SIG", "FAR"} and sheets.parts["R1"].fields["Value"] == "10k"


@needs_kicad
def test_kicad_joins_the_same_pins_and_finds_no_fault(tmp_path, project):  # noqa: F811
    report = convert(changed(project, tmp_path / "in.epro"), tmp_path / "out")
    assert report["compared"]["pins"] == 6 and report["source_sheets_and_board_differ"] == []
    check = report["kicad_check"]
    assert (check["errors"], check["sheets_and_board"], check["OPEN_ONLY_HERE"]) == ({}, {}, [])
    assert "net SIG, which the sheets call FAR too: KiCad takes that name" in report["changed"]


@needs_kicad
def test_a_hidden_supply_pin_is_not_joined_by_its_name(tmp_path):
    """U1.2 is a hidden pin GND that nothing reaches: KiCad would join it to GND, EasyEDA does not."""
    report = convert(MINI / "importer.epro2", tmp_path / "out")
    assert report["compared"]["pins"] == 8 and report["compared"]["keep-outs"] == 2 and report["kicad_check"]["errors"] == {}


def test_a_copy_that_makepcb_edited_has_the_nets_of_the_source():
    """The file is mini.kicad_pcb converted here, its tracks tidied by makePCB, whose tests hold the project before that."""
    pins = [{(p.owner, p.number): (p.net or "").replace("{slash}", "/") for p in b.pads if p.part} for b in (read_board(MINI / "mini.kicad_pcb"), easyeda_pro.read_board(MINI / "makepcb.epro2"))]
    assert pins[0] == pins[1] and len(pins[0]) == 8


@needs_kicad
def test_a_copy_that_makepcb_edited_goes_on_to_kicad(tmp_path):
    report = convert(MINI / "makepcb.epro2", tmp_path / "out")
    assert report["compared"]["pins"] == 8 and report["compared"]["tracks"] == 8 and report["kicad_check"]["OPEN_ONLY_HERE"] == []
