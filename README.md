# EasyEDA_conv

Projects of other PCB tools as EasyEDA Pro projects: sheets and board together, read back after writing and compared with
their source. If a net, a pad or a track differs, no file is written. Then the Gerber files EasyEDA itself makes of the
result are compared, layer by layer, with those KiCad makes of the source.

    easyeda-conv board.PcbDoc --out project.eprj2 --report report.html
    easyeda-conv doctor

| From | To |
|---|---|
| KiCad 5 to 10 | `.epro2`, `.eprj2`, `.eprj3` |
| Altium, Eagle, PADS, OrCAD and Allegro, CADSTAR, P-CAD, DipTrace, Sprint-Layout, gEDA and the other formats KiCad 11 imports | the same |
| DipTrace XML | the same |
| EasyEDA Pro | a KiCad project |

It needs EasyEDA Pro 4 (`lceda-pro` or `easyeda-pro`), KiCad and Node.js; for the files of other tools the KiCad has to be
version 11 or newer. Work in progress.

## Origin

This repository was started on 2026-12-25. Its first commits come from the author's own
[makePCB](https://github.com/fireostendere/makePCB) (Apache-2.0) with their real dates:

- the EasyEDA Pro reader and the KiCad and DipTrace converters were written there on 2026-12-21 to 2026-12-23;
- `geom.py`, `text.py`, `xml_load.py`, `board_reader.py` and `schematic_reader.py` are that project's older base, written from
  2026-11-28 on; they came over in one commit, from makePCB at `f294629`.

Everything after that commit is written here.
