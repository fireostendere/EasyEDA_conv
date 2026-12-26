"""The comparison of the factory files, with the files both programs would make."""

import re
import zipfile
from pathlib import Path

from easyeda_conv import proof
from easyeda_conv.kicad_board import read_board

MINI = Path(__file__).parent / "fixtures" / "kicad_easyeda"
HEAD = "%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\n%ADD10C,1*%\n%ADD11C,0.1*%\n"


def dots(*spots: tuple[float, float]) -> str:
    return HEAD + "D10*\n" + "".join(f"X{x * 10**6}Y{y * 10**6}D03*\n" for x, y in spots) + "M02*\n"


EDGE = HEAD + "D11*\nX0Y0D02*\nX9000000Y0D01*\nX9000000Y9000000D01*\nX0Y9000000D01*\nX0Y0D01*\nM02*\n"


def test_pours_and_texts_are_left_out(tmp_path):
    text = (MINI / "mini.kicad_pcb").read_text().replace('(31 "B.Cu" signal)', '(31 "B.Cu" signal "solder side")').replace(
        ' (gr_rect', ' (gr_text "word" (at 1 1) (layer "F.Cu"))\n (target plus (at 1 1) (size 5) (width 0.1) (layer "Edge.Cuts"))\n (gr_rect', 1)
    bare, copper = proof.bare_board(text)
    assert copper == ["F.Cu", "B.Cu"] and not any(word in bare for word in ("solder side", "word", "target"))
    (tmp_path / "b.kicad_pcb").write_text(bare)
    before, after = read_board(MINI / "mini.kicad_pcb"), read_board(tmp_path / "b.kicad_pcb")
    assert before.pours and not after.pours and after.keepouts == before.keepouts
    assert len(after.pads) == len(before.pads) and after.segments == before.segments and after.parts[0] == ("R1", "x")
    project = tmp_path / "p.epro2"
    with zipfile.ZipFile(project, "w") as z:
        z.writestr("p.epru", '{"type":"POUR"}||{"a":1}|\n{"type":"STRING"}||{"text":"x"}|\n{"type":"LINE"}||{"b":2}|\n'
                             '{"type":"ATTR"}||{"key":"Designator","keyVisible":false,"valueVisible":true}|')
    proof.bare_project(project, tmp_path / "bare.epro2")
    with zipfile.ZipFile(tmp_path / "bare.epro2") as z:
        assert z.read("bare.epru").decode() == '{"type":"LINE"}||{"b":2}|\n{"type":"ATTR"}||{"key":"Designator","keyVisible":false,"valueVisible":false}|'


def test_layers_are_compared_as_the_factory_gets_them(tmp_path, monkeypatch):
    names = ["F.Cu", "In1.Cu", "B.Cu", "F.Mask", "B.Mask", "F.Paste", "B.Paste", "F.SilkS", "B.SilkS"]
    drill = lambda says, d, x: f"{says}\nMETRIC\nT1C{d}\nT1\nX{x}Y{x}\n"  # noqa: E731
    k, e = "; #@! TF.FileFunction,", ";Layer: "  # how the two say which layers a file goes through
    ours = {**{n: dots() for n in names}, "F.Cu": dots((1, 1)), "In1.Cu": dots((3, 3)), "F.Mask": dots((1, 1)), "Edge.Cuts": EDGE,
            "F.SilkS": dots((1, 1)),  # on open copper, where no factory prints it
            "bare-PTH.drl": drill(k + "Plated,1,3,PTH", .3, 1), "bare-NPTH.drl": drill(k + "NonPlated,1,3,NPTH", 1, 5),
            "bare-front-in1.drl": drill(k + "Plated,1,2,Blind", .2, 7), "bare-in1-back.drl": drill(k + "Plated,2,3,Blind", .2, 8)}
    theirs = {"Gerber_TopLayer.GTL": dots((1, 1), (5, 5)),  # EasyEDA's copper in a hole that is not plated
              "Gerber_TopSilkscreenLayer.GTO": dots((1, 1)).replace("C,1*", "C,1.02*"),  # a hair around the opening
              "Gerber_InnerLayer1.G1": dots((3, 4)), "Gerber_TopSolderMaskLayer.GTS": dots((1, 1)), "Gerber_BoardOutlineLayer.GKO": EDGE,
              "Drill_PTH_Through_Via.DRL": drill(e + "PTH_Through_Via", .3, 1), "Drill_NPTH_Through.DRL": drill(e + "NPTH_Through", 1, 5),
              "Drill_PTH_Top_to_Inner1.DRL": drill(e + "PTH_Top_to_Inner1", .2, 7)}
    monkeypatch.setattr(proof, "_of_kicad", lambda board, work, cli: (["F.Cu", "In1.Cu", "B.Cu"], ours))
    monkeypatch.setattr(proof, "_of_easyeda", lambda project, work, editor: theirs)
    monkeypatch.setattr(proof.easyeda_editor, "_workplace", lambda: tmp_path / "work")
    found = {layer.name: layer.off for layer in proof.prove(Path("b"), Path("p"), "", "")}
    assert [n for n, off in found.items() if not off.same] == ["In1.Cu", "plated holes, copper layers 2 to 3"]
    assert found["In1.Cu"].more.area > 0 and found["In1.Cu"].less.area > 0
    assert len(found) == 13 and found["edge, cut-outs and holes not plated"].area > 80
    # the whole project 20 mm to the right
    elsewhere = lambda t: re.sub(r"(?<!LA)X(\d+)Y", lambda m: f"X{int(m[1]) + 20 * (1 if 'METRIC' in t else 10 ** 6)}Y", t)  # noqa: E731
    monkeypatch.setattr(proof, "_of_easyeda", lambda project, work, editor: {n: elsewhere(t) for n, t in theirs.items()})
    assert {n for n, off in found.items() if off.same} == {layer.name for layer in proof.prove(Path("b"), Path("p"), "", "", off=(20, 0)) if layer.off.same}
