# EasyEDA_conv

Projects of other PCB tools as EasyEDA Pro projects: sheets and board together, read back after writing and compared with
their source. If the result is not what the source holds, no file is written.

Work in progress. What runs today:

| From | To | Command |
|---|---|---|
| KiCad 5 to 10 | `.epro2`, `.eprj2` | `python -m easyeda_conv.kicad_easyeda board.kicad_pcb --out project.epro2 --editor <easyeda-pro.exe>` |
| DipTrace XML | `.epro2`, `.eprj2` | `python -m easyeda_conv.diptrace_easyeda board.dipxml schematic.dchxml --out project.epro2` |
| EasyEDA Pro | KiCad | `python -m easyeda_conv.easyeda_kicad project.epro2 --out folder` |

## Origin

This repository was started on 2026-12-25. Its first commits come from the author's own
[makePCB](https://github.com/fireostendere/makePCB) (Apache-2.0) with their real dates:

- the EasyEDA Pro reader and the KiCad and DipTrace converters were written there on 2026-12-21 to 2026-12-23;
- `geom.py`, `text.py`, `xml_load.py`, `board_reader.py` and `schematic_reader.py` are that project's older base, written from
  2026-11-28 on; they came over in one commit, from makePCB at `f294629`.

Everything after that commit is written here.
