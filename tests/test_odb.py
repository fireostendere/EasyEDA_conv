"""ODB++: what a job says, and the board that is made of it."""

import base64
import gzip
import io
import math
import zipfile

import pytest
import shapely

from easyeda_conv import foreign, gerber, odb, odb_kicad
from easyeda_conv.connectivity import land_of
from easyeda_conv.figures import line_of
from easyeda_conv.kicad_board import read_board

# packed by the rules of the old `compress`, which gzip opens too: the codes grow from 9 bits to 10 on the way
PACKED = """H52QUEDAcAEDhkCCBg0GTAhiB4weMBQsdDHjxsEYMUBkXCiw4cMYEg/eoHGQBkkZIDgadNhDRsgYLjAezJGjo0qPPWa8dEEDh0YXN2xoTNlx5UMaO3HUACED6FKU
N1lGDNhUBsoZLnIIVVgUJ0iqLmrUrEGx5sauLF2C1QriBsGTRBmy1BkQ64wZIHBkzchV7tGQWG8kpIj3rF+IIWkQtNjUBtyoHxPzJEk2hsW+HdNKxpHRbQ6UhjM/pAuiss+BVpnGFd0D
aUCyNZZipcF3tVHEr7OitOECB2jbXkPylmF2II2nwDUH5G1DKFYbeDHfJu0WBl63godCbh3SLQ2DMGeghIr24dS2QC2SxRE9eeSAemOQjDGwhtDQt9XmDZtRMY7H5eUUkl44+EQfQbVt
5xoIObggw1KK3VCYe7gx6IINoA00A4CHfWUhTaWFxdB2+h04w1a9GUghaQdKiF4MyCn4Ekz0MZXVZRSehxFPFjVog4rbebjjfyHmwCFrJVaVUVM0oCQdTiw2VYNPDd5gFoULxtBUDkvx
dsOSOb5k11W9LfUkS0I+Z5aDGeGHU4mKwSBUgzQIRd5hLCpGw3UOboWlAg=="""

MATRIX = "".join(f"LAYER {{\n ROW={i}\n CONTEXT=BOARD\n TYPE={kind}\n NAME={name}\n POLARITY=POSITIVE\n START_NAME={a}\n END_NAME={b}\n}}\n" for i, (name, kind, a, b) in enumerate((
    ("COMP_+_TOP", "COMPONENT", "", ""), ("SMT", "SOLDER_MASK", "", ""), ("TOP", "SIGNAL", "", ""), ("BOT", "SIGNAL", "", ""), ("DRILL", "DRILL", "TOP", "BOT")), 1))
JOB = {
    "matrix/matrix": MATRIX, "misc/info": "UNITS=MM\n",
    "steps/pcb/profile": "UNITS=MM\nS P 0\nOB 0 0 I\nOS 20 0\nOS 20 10\nOS 0 10\nOE\nOB 18 5 H\nOC 18 5 17 5 Y\nOE\nSE\n",
    # R1 stands on its end: its pads are 1 x 0.5 mm turned by 90, and a track with a round pen goes from it to the via
    "steps/pcb/layers/top/features": "UNITS=MM\n$0 rect1000x500\n$1 r600\n$2 r200\n$3 own\n$4 rect1500x1500xc300x1\n@0 .smd\n"
        "P 5 4 0 P 0 1 ;0\nP 5 6 0 P 0 1 ;0\nP 10 6 1 P 0 0\nL 5 6 10 6 2 P 0\nP 2 2 3 P 0 5\nP 14 7 4 P 0 0\n"
        "S P 0\nOB 6 1 I\nOS 6 3\nOS 12 3\nOS 12 1\nOE\nOB 8 2 H\nOC 8 2 8.5 2 Y\nOE\nSE\n",
    "steps/pcb/layers/bot/features": "UNITS=MM\n$0 r600\n$1 r1500\nP 10 6 0 P 0 0\nP 14 7 1 P 0 0\n",
    "steps/pcb/layers/smt/features": "UNITS=MM\n$0 rect1100x600\n$1 r400\nP 5 4 0 P 0 1\nP 5 5.8 1 P 0 0\nP 5 6.2 1 P 0 0\n",
    "steps/pcb/layers/drill/features": "UNITS=MM\n$0 r300\n$1 r700\n$2 r1000\n@0 .drill\n&0 plated\nP 10 6 0 P 0 0 ;0=0\nP 14 7 1 P 0 0 ;0=0\nP 18 1.5 2 P 0 0 ;0=1\n",
    "symbols/own/features": "UNITS=MM\n$0 r100\nL 0 0 1 0 0 P 0\nL 1 0 1 0.5 0 P 0\n",
    # the net data does not name the track, the via's hole and the area: they are of what they touch
    "steps/pcb/eda/data": "HDR test\nUNITS=MM\nLYR smt top bot drill\nNET GND\nSNT TOP T 0 1\nFID C 1 0\nNET VCC\nSNT TOP T 0 0\nFID C 1 1\n"
        "SNT TOP T 1 0\nFID C 1 5\nFID C 2 1\nSNT VIA\nFID C 1 2\nFID C 2 0\n"
        "PKG R0402 2 -1.5 -0.5 1.5 0.5\nPIN 1 S -1 0 0 E S\nPIN 2 S 1 0 0 E S\nPKG J 0 -1 -1 1 1\nPIN 1 T 0 0 0 E T\n",
    "steps/pcb/layers/comp_+_top/components": "UNITS=MM\nCMP 0 5 5 90 N R1 10k ;\nPRP Supplier_Part 'C25744'\nTOP 0 5 6 90 N 1 0 1\nTOP 1 5 4 90 N 0 0 2\n"
        "CMP 1 14 7 0 N J1 pin ;\nTOP 0 14 7 0 N 1 0 1\n",
}


def zipped(path, files=JOB, top="job/"):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(top + name, text)
    return path


def test_packed_files_open():
    text = "".join(f"P {i * 0.37:.2f} {i * i % 97 * 0.11:.2f} {i % 3} P 0 0 ;0={i % 5}\n" for i in range(40)).encode()
    inside = io.BytesIO()
    with zipfile.ZipFile(inside, "w") as z:  # what DipTrace calls .Z
        z.writestr("features", text)
    assert all(odb._unpacked(data) == text for data in (base64.b64decode(PACKED), gzip.compress(text), inside.getvalue(), text))
    with pytest.raises(ValueError, match="damaged"):
        odb._unpacked(base64.b64decode(PACKED)[:3] + b"\xff" * 9)


@pytest.mark.parametrize("name, mm, kind, size, area", [
    ("r100", odb.INCH, "circle", (2.54, 2.54), math.pi * 1.27 ** 2), ("r1000", 1.0, "circle", (1, 1), math.pi / 4), ("r10 I", 1.0, "circle", (0.254, 0.254), 0.05067),
    ("s1000", 1.0, "rect", (1, 1), 1), ("rect2000x1000xr100", 1.0, "roundrect", (2, 1), 2 - 0.04 + math.pi * 0.01), ("oval2000x1000", 1.0, "oval", (2, 1), 1 + math.pi / 4),
    ("rect2000x1000xr200x13", 1.0, "", (2, 1), 2 - 0.08 + math.pi * 0.02), ("donut_r1000x500", 1.0, "", (1, 1), math.pi * (0.25 - 0.0625)), ("r-13.1234", odb.INCH, "circle", (0, 0), 0),
    ("oct1000x1000x250", 1.0, "", (1, 1), 1 - 0.125), ("thr1000x600x45x4x100", 1.0, "", (1, 1), 0.3823), ("oval_h2000x1000", 1.0, "", (2, 1), 1.5 + math.pi / 8)])
def test_symbols_of_the_format(name, mm, kind, size, area):
    found = odb._symbol(name, mm)
    assert found.kind == kind and found.size == pytest.approx(size, rel=1e-4) and found.area.area == pytest.approx(area, rel=0.01)


def test_a_mirrored_pad_is_turned_first():
    corner = odb._symbol("rect2000x1000xc400x1", 1.0)  # cut at the top right
    pad = odb.Feature("pad", True, {}, symbol=corner, turn=90.0, mirrored=True)
    x, y = pad.covers.convex_hull.symmetric_difference(shapely.box(-0.5, -1, 0.5, 1)).centroid.coords[0]
    assert (x < 0, y < 0) == (True, True)  # clockwise it goes to the bottom right, and then to the left


def test_a_job_becomes_a_board(tmp_path):
    path = zipped(tmp_path / "job.zip")
    assert odb.is_job(path) and foreign.gather([path]).job.name == "pcb"
    job = odb.read(path)
    r1, j1 = job.parts
    assert (r1.ref, r1.value, r1.angle, r1.said, [(p.name, p.net) for p in r1.pins]) == ("R1", "10k", 270.0, {"Supplier Part": "C25744"}, [("1", "VCC"), ("2", "GND")])
    assert job.owners["top", 3][0] == job.owners["drill", 0][0] == "VCC" and ("top", 6) not in job.owners
    assert job.owners["drill", 1] == job.owners["top", 5]  # the hole is of the pin whose lands are around it
    board = tmp_path / "b.kicad_pcb"
    assert odb_kicad.write(job, board) == {"openings of the mask and the stencil whose corners are now rounded by their margin, by less than 0.05 mm": 1}
    made = read_board(board)
    pads = {(p.owner, p.number): p for p in made.pads if p.part}
    assert {k: (p.net, tuple(round(v, 3) for v in p.at), round(p.hole, 3)) for k, p in pads.items() if k[0]} == {
        ("R1", "1"): ("VCC", (5, 6), 0), ("R1", "2"): ("GND", (5, 4), 0), ("J1", "1"): ("VCC", (14, 7), 0.7)}
    assert pads["R1", "2"].openings[0] == pytest.approx(0.05)  # 0.05 mm wider all around
    assert len([f for f in made.stats["figures"] if f.layer == "F.Mask" and f.of and f.of[0] == "R1"]) == 2  # two small windows over the other pad go with it
    via, = {(p.net, p.at, p.hole) for p in made.pads if p.via}
    assert via == ("VCC", (10, 6), 0.3)
    for level, layer in enumerate(job.copper):
        copper = shapely.union_all([land_of(p.land_on(level) or p.shape) for p in made.pads if p.layers is None or level in p.layers] +
                                   [land_of(s.shape) for s in made.segments if s.layer == level])
        assert gerber.compare(copper, layer.picture, 0.005).same
    assert sorted(shapely.Polygon(ring).area for ring in made.stats["cutouts"]) == pytest.approx([math.pi / 4, math.pi], rel=0.01)


def test_a_hole_is_in_the_island_around_it():
    def ring(x, y, r):
        corners = [(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)]
        return tuple((a, b, 0.0) for a, b in zip(corners, corners[1:] + corners[:1]))

    large, small, within, clearance, other = ring(0, 0, 10), ring(30, 0, 5), ring(0, 0, 1), ring(0, 0, 3), ring(30, 0, 1)
    for order in ([(True, large), (False, clearance), (True, within), (True, small), (False, other)],  # as most write them
                  [(True, large), (True, small), (True, within), (False, clearance), (False, other)]):  # as Altium does
        assert odb._area(order).area == pytest.approx(400 - 36 + 4 + 100 - 4)


def test_what_a_milling_layer_cuts(tmp_path):
    row = "LAYER {\n ROW=%d\n CONTEXT=BOARD\n TYPE=%s\n NAME=%s\n POLARITY=POSITIVE\n}\n"
    files = {**JOB, "matrix/matrix": MATRIX + row % (0, "SILK_SCREEN", "SST") + row % (9, "ROUT", "ROUT") + row % (10, "DOCUMENT", "FAB")}
    files["steps/pcb/layers/fab/features"] = "UNITS=MM\n$0 r100\nL 0 0 9 9 0 P 0\n"
    files["steps/pcb/layers/sst/features"] = "UNITS=MM\n$0 r0\nP 3 3 0 P 0 0\nT 3 3 standard P 1 0.9 1 0.5 'A;1' 0;ID=7\n"
    files["steps/pcb/layers/rout/features"] = (
        "UNITS=MM\n$0 r600\n$1 r150\n$2 r0\n@0 .rout_plated\nL 2 8 4 8 0 P 0 ;0\n"  # a plated slot
        "L 15 2 16 2 1 P 0\nL 16 2 16 3 1 P 0\nL 15 3 16 3 1 P 0\nL 15 3 15 2 1 P 0\n"  # a square, one side of it drawn the other way
        "L 8 8 9 8 2 P 0\nL 0 0 20 0 1 P 0\n")  # what leads nowhere, and the board's own edge
    files["steps/pcb/layers/drill/features"] += "$3 r150\nA 4 2 5 2 4.5 2 3 P 0 N\nA 5 2 4 2 4.5 2 3 P 0 N\n"  # EasyEDA's round hole
    job = odb.read(zipped(tmp_path / "job.zip", files))
    slot = job.holes["rout", 0]
    assert (slot.at, slot.size, slot.plated) == ((3, 8), pytest.approx((2.6, 0.6)), True) and [k[0] for k in job.holes].count("drill") == 3
    assert [shapely.Polygon(line_of(ring)).area for _, ring in job.outline] == pytest.approx([200, math.pi, 1, math.pi / 4], rel=0.01)
    assert sorted(job.odd.values()) == [1, 1, 1, 2]  # the line without a width, that it leads nowhere, the drawing, the two cut-outs
    assert any(said.endswith("profile): fab") for said in job.odd)
    board = tmp_path / "b.kicad_pcb"
    odb_kicad.write(job, board)
    assert '(gr_text "A;1" (at 3 -3 270) (layer "F.SilkS")' in (text := board.read_text(encoding="utf-8")) and "(size 1 0.9) (thickness 0.1524)" in text
    made = read_board(board)
    assert len(made.stats["cutouts"]) == 4 and [p.hole for p in made.pads if p.hole and not p.net] == [0.6]


def test_a_plane_drawn_in_the_negative(tmp_path):
    """What is drawn is where the copper is not, and a plane is of the net of the holes that nothing keeps off it."""
    before, after = MATRIX.split("LAYER {\n ROW=4\n")
    plane = "LAYER {\n ROW=4\n CONTEXT=BOARD\n TYPE=POWER_GROUND\n NAME=GND\n POLARITY=NEGATIVE\n}\n"
    files = {**JOB, "matrix/matrix": f"{before}{plane}LAYER {{\n ROW=4\n{after}", "steps/pcb/layers/gnd/features": (
        "UNITS=MM\n$0 r1000\n$1 r200\n$2 r900\n$3 thr1500x1000x45x4x300\n$4 r1400\nL 0 0 20 0 0 P 0\nL 20 0 20 10 0 P 0\nL 20 10 0 10 0 P 0\nL 0 10 0 0 0 P 0\n"
        "L 12 0 12 10 1 P 0\nP 10 6 2 P 0 0\nP 14 7 3 P 0 0\nP 18 1.5 4 P 0 0\n")}  # its edge, a line that splits it, the via of another net, the pin of its own
    job = odb.read(zipped(tmp_path / "job.zip", files))
    layer = job.copper[1]
    assert [(f.kind, job.owners.get(("gnd", nth), ("",))[0]) for nth, f in enumerate(layer.features)] == [("area", ""), ("area", "VCC"), ("pad", "VCC")]
    there = [shapely.contains_xy(layer.picture, *p) for p in ((14.45, 7.45), (14.62, 7), (10.4, 6), (12, 5), (0.4, 5), (18, 5), (5, 5))]
    assert there == [True, False, False, False, False, False, True]  # a spoke, a gap beside it, around the via, the split, the edge, the cut-out
    board = tmp_path / "b.kicad_pcb"
    odb_kicad.write(job, board)
    pads = {p.owner: p for p in read_board(board).pads if p.hole}
    assert pads["J1"].land_on(1).radius == pytest.approx(0.498, abs=0.001) and pads["via"].land_on(1) is None  # within the spokes, and none


def test_what_altium_lists_and_draws_beside_the_board(tmp_path):
    row = "LAYER {\n ROW=%d\n CONTEXT=BOARD\n TYPE=%s\n NAME=%s\n POLARITY=POSITIVE\n}\n"
    files = {**JOB, "matrix/matrix": MATRIX + row % (6, "COMPONENT", "COMP_+_BOT") + row % (7, "SIGNAL", "MID"), "steps/pcb/layers/mid/features": "UNITS=MM\n$0 r100\nL 1 1 9 9 0 P 0\n"}
    for name in ("top", "bot", "smt"):
        files[f"steps/pcb/layers/{name}/features"] += "$9 r100\nL 0 0 20 0 9 P 0\nL 30 0 30 5 9 P 0\nL 4 1 5 1 9 P 0\n"  # the edge, a frame, a mark on the board
    files["steps/pcb/layers/smt/features"] += "L 0 10 20 10 9 P 0\n"  # the mask alone is open along the edge
    job = odb.read(zipped(tmp_path / "job.zip", files))
    assert [layer.name for layer in job.copper] == ["top", "bot"] and any(said.endswith("profile): mid") for said in job.odd)
    lines = [[f.runs[0][:2] for f in layer.features if f.kind == "line"][-2:] for layer in job.layers if layer.kind != "DRILL"]
    mark, edge = ((4, 1), (5, 1)), ((0, 10), (20, 10))
    said = "things drawn on every layer alike, a frame or the board's edge, left out"
    assert lines == [[mark, edge], [((5, 6), (10, 6)), mark], [mark]] and job.odd[said] == 2
    files |= {"matrix/matrix": files["matrix/matrix"] + row % (0, "SILK_SCREEN", "SST"), "steps/pcb/layers/sst/features": "UNITS=MM\n$9 r100\nL 0 0 20 0 9 P 0\nL 30 0 30 5 9 P 0\nL 4 1 5 1 9 P 0\n"}
    job = odb.read(zipped(tmp_path / "silk.zip", files))
    assert job.odd[said] == 3 and all(f.covers.is_empty for f in job.layers[0].features)  # on the silkscreen too, the mark is no copper either


def test_a_land_that_only_the_bottom_has(tmp_path):
    """What KiCad's pad says of itself is its land on the top: without one there it is no larger than the hole."""
    top = JOB["steps/pcb/layers/top/features"].replace("P 14 7 4 P 0 0\n", "")
    job = odb.read(zipped(tmp_path / "job.zip", JOB | {"steps/pcb/layers/top/features": top, "steps/pcb/eda/data": JOB["steps/pcb/eda/data"].replace("FID C 1 5\n", ""),
        "matrix/matrix": MATRIX + "LAYER {\n ROW=9\n CONTEXT=BOARD\n TYPE=SOLDER_PASTE\n NAME=SPB\n POLARITY=POSITIVE\n}\n",
        "steps/pcb/layers/spb/features": "UNITS=MM\n$0 r1500\nP 14 7 0 P 0 0\n"}))
    odb_kicad.write(job, tmp_path / "b.kicad_pcb")
    board = read_board(tmp_path / "b.kicad_pcb")
    pad, = (p for p in board.pads if p.owner == "J1")
    assert pad.layers == {1} and land_of(pad.land_on(1)).area == pytest.approx(math.pi * 0.75 ** 2, rel=0.01)
    stencil, = (f for f in board.stats["figures"] if f.layer == "B.Paste")
    assert stencil.whole_circle == pytest.approx((14, 7, 0.75))


def test_what_cannot_be_read_is_said(tmp_path):
    for change, says in (({"matrix/matrix": MATRIX.replace("SIGNAL", "DOCUMENT")}, "has no copper layers"), ({"steps/pcb/eda/data": None}, "drawing for the factory"), ({"matrix/matrix": MATRIX.replace("SIGNAL\n NAME=BOT\n POLARITY=POSITIVE", "SIGNAL\n NAME=BOT\n POLARITY=NEGATIVE"), "steps/pcb/profile": None}, "drawn in the negative, and the job has no outline"),
                         ({"symbols/own/features": None}, "the symbol own is not in the job")):
        files = {k: v for k, v in {**JOB, **change}.items() if v is not None}
        with pytest.raises(ValueError, match=says):
            odb.read(zipped(tmp_path / "bad.zip", files))
