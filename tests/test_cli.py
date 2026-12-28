"""The one command: which converter takes which files, and what it leaves behind."""

import io
import json
import re
import sys
from pathlib import Path

import pytest
from shapely.geometry import MultiPolygon, box

from easyeda_conv import chinese, cli, diptrace_easyeda, easyeda_kicad, foreign, gerber, kicad_easyeda, odb, odb_kicad
from easyeda_conv.proof import Layer


def layer(name, here, there):
    return Layer(name, MultiPolygon([here]), MultiPolygon([there]), gerber.compare(here, there, 0.02))


@pytest.fixture
def called(monkeypatch, tmp_path):
    """The converters replaced by what they are given; `proof` is what they find."""
    for name in ("a.PcbDoc", "a.SchDoc", "a.lay6"):
        (tmp_path / name).touch()
    said = {"proof": [layer("F.Cu", box(0, 0, 9, 5), box(0, 0, 9, 5))]}

    def fake(module):
        def convert(*args, **options):
            said["by"] = module.__name__.rpartition(".")[2], args, options
            return {"written": str(args[-1 if module is easyeda_kicad else 2 if module is diptrace_easyeda else 1]), "sha256": "0", "compared": {"pads": 2}, "changed": ["<one> thing"],
                    "not_carried": [], "source_sheets_and_board_differ": [], "proof": said["proof"], **said.get("more", {})}
        monkeypatch.setattr(module, "convert", convert)

    for module in (diptrace_easyeda, easyeda_kicad, foreign, kicad_easyeda):
        fake(module)
    return said


def test_files_go_to_the_converter_that_reads_them(tmp_path, called):
    (tmp_path / "b.kicad_pcb").write_text("(kicad_pcb (version 20260206))")
    tools = ["--editor", "none", "--kicad-cli", "none"]
    for files, by in ((["b.kicad_pro"], "kicad_easyeda"), (["b.kicad_sch", "b.kicad_pcb"], "kicad_easyeda"), (["a.PcbDoc", "a.SchDoc"], "foreign"),
                      (["a.lay6"], "foreign"), (["a.dchxml", "a.dipxml"], "diptrace_easyeda"), (["a.eprj2#Main"], "easyeda_kicad")):
        assert cli.main([*(str(tmp_path / f) for f in files), "--out", str(tmp_path / "x.epro2"), *tools]) == 0
        assert called["by"][0] == by
    assert called["by"][1][0].name == "a.eprj2#Main"
    assert cli.main([str(tmp_path / "b.kicad_pcb"), "--out", "x.epro2", "--no-proof", *tools]) == 0
    assert called["by"][1][0] == tmp_path / "b.kicad_pcb" and called["by"][2]["proven"] is False


@pytest.mark.parametrize("files, message", [(["a.dipxml"], "in pairs"), (["none.kicad_sch"], "is not there"), (["a.epro2", "b.epro2"], "one EasyEDA project"),
                                            (["a.kicad_pcb", "b.PcbDoc"], "one project at a time")])
def test_files_that_do_not_go_together(tmp_path, called, capsys, files, message):
    assert cli.main([*(str(tmp_path / f) for f in files), "--out", str(tmp_path / "x.epro2"), "--editor", "none", "--kicad-cli", "none"]) == 2
    assert message in capsys.readouterr().err


def test_folders_that_are_not_there_are_made_before_the_work(tmp_path, called):
    out, page, tools = tmp_path / "new/deep/x.eprj2", tmp_path / "reports/x.html", ["--editor", "none", "--kicad-cli", "none"]
    assert cli.main([str(tmp_path / "a.PcbDoc"), "--out", str(out), "--report", str(page), *tools]) == 0
    assert out.parent.is_dir() and page.is_file()
    del called["by"]
    assert cli.main([str(tmp_path / "a.PcbDoc"), "--out", str(out), "--report", str(tmp_path / "a.lay6/x.html"), *tools]) == 2  # a file stands there
    assert "by" not in called


def test_a_layer_that_differs_is_said_and_drawn(tmp_path, called, capsys):
    called["proof"].append(layer("B.SilkS", box(0, 0, 4, 4), box(0, 0, 4, 3)))
    page, data = tmp_path / "r.html", tmp_path / "r.json"
    assert cli.main([str(tmp_path / "a.PcbDoc"), "--out", str(tmp_path / "x.epro2"), "--editor", "none", "--kicad-cli", "none",
                     "--report", str(page), "--report", str(data)]) == cli.DIFFERS
    assert "B.SilkS DIFFERS: 0.000 mm² more, 3.920 mm² less" in capsys.readouterr().out
    facts = {row["layer"]: row for row in json.loads(data.read_text(encoding="utf-8"))["proof"]}
    assert facts["F.Cu"]["same"] and facts["B.SilkS"]["within_mm"] is None and facts["B.SilkS"]["less_mm2"] == 3.92
    text = page.read_text(encoding="utf-8")
    assert text.count("<svg") == 2 and text.count('class="less"') == 1 and "&lt;one&gt; thing" in text and "verdict bad" in text
    assert not re.search("[\u4e00-\u9fff]", text)
    assert cli.main([str(tmp_path / "a.PcbDoc"), "--out", str(tmp_path / "x.epro2"), "--editor", "none", "--kicad-cli", "none", "--lang", "zh", "--report", str(page)]) == cli.DIFFERS
    assert all(said in page.read_text(encoding="utf-8") for said in ('lang="zh"', "顶层铜 / F.Cu", "有 1 层与源工程不一致 / Layers that differ"))
    assert cli.main([str(tmp_path / "a.PcbDoc"), "--out", "x.epro2", "--report", "r.txt"]) == 2


def test_the_page_speaks_chinese():
    assert chinese.word("In2.Cu") == "内层铜 2 / In2.Cu" and chinese.word("NetR1") == "NetR1"
    assert chinese.sentence("18 x wires that lead nowhere: the net is named after its pin") == "没有接到别处的导线：网络以其引脚命名（18 处）"
    assert chinese.sentence("sheets: 3 pins differ, such as C1.1: '{x}' in the source, 'GND' here") == "原理图：3 个引脚不同，例如 C1.1：源工程为 '{x}'，这里为 'GND'"
    for module in (foreign, kicad_easyeda, odb, odb_kicad):
        for said in re.findall(r'(?:changed|odd)\[f?"([^"]+)"\]', Path(module.__file__).read_text(encoding="utf-8")):
            assert chinese.sentence(said) != said, said


@pytest.mark.parametrize("file, out, part", [("a.PcbDoc", "x.eprj2", "editor"), ("a.eprj2", "x", "kicad_check")])
def test_a_net_that_is_open_only_here_is_a_difference(tmp_path, called, capsys, file, out, part):
    for only, code in (([], 0), (["GND"], cli.DIFFERS)):
        called["more"] = {part: {"drc_errors": 1, "OPEN_ONLY_HERE": only}}
        assert cli.main([str(tmp_path / file), "--out", str(tmp_path / out), "--editor", "none", "--kicad-cli", "none"]) == code
        assert ("DIFFERS   connections: joined in the source, open here by the DRC: GND" in capsys.readouterr().out) == bool(only)


def test_letters_a_pipe_of_windows_cannot_take(tmp_path, monkeypatch):
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp936", write_through=True)
    monkeypatch.setattr(sys, "stderr", pipe)
    assert cli.main([str(tmp_path / "0.1 mm².brd"), "--out", str(tmp_path / "a.epro2")]) == 2
    assert b"0.1 mm?.brd is not there" in pipe.buffer.getvalue()
