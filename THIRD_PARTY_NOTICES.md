# Third-party notices

easyeda-conv itself is licensed under [Apache-2.0](LICENSE). This page lists what is not its own.

## Files in this repository

| Files | Origin | License |
|---|---|---|
| `cases/kicad-mikoto` | [zhiayang/mikoto](https://github.com/zhiayang/mikoto), unchanged | [Apache-2.0](cases/kicad-mikoto/LICENSE) |
| `cases/altium-pdb` | [Caler10/WUTE_PDB_STM32F407_FreeRTOS](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS), unchanged | [Apache-2.0](cases/altium-pdb/LICENSE) |
| `cases/eagle-prudaq` | [google/prudaq](https://github.com/google/prudaq), unchanged | [Apache-2.0](cases/eagle-prudaq/LICENSE) |
| `cases/agent/daq-beaglebone.epro2` | made from `cases/eagle-prudaq`: converted to EasyEDA Pro, then one track of the net `ADC_DISABLE` moved by 0.1 mm | [Apache-2.0](cases/eagle-prudaq/LICENSE) |
| `cases/odb-wolv` | [wolvwatch/wolv](https://github.com/wolvwatch/wolv), unchanged | [MIT](cases/odb-wolv/LICENSE) |
| `src/easyeda_conv/easyeda_blank.jsonl` | the layer table and default rules of an empty project, as EasyEDA Pro 4.1.128 saves it | settings of a project file, no program code |
| `docs/*.png` | pictures of the boards above | as the board shown |
| `tests/fixtures/attiny85-*` | example board of [mcp_diptrace](https://github.com/fireostendere/mcp_diptrace), by the same author | Apache-2.0 |

The `SOURCE.md` in each folder of `cases` gives the commit and the sha256 of every file. The public projects of
[`cases/projects.json`](cases/projects.json) are not part of this repository: `cases/run.py --projects` fetches them from their authors, and
the list names the license of each.

## Python packages it installs

| Package | License |
|---|---|
| [nodejs-wheel-binaries](https://pypi.org/project/nodejs-wheel-binaries/) (Node.js), only with `[node]` | MIT; Node.js brings the notices of its own parts |
| [olefile](https://pypi.org/project/olefile/) | BSD-2-Clause |
| [Shapely](https://pypi.org/project/shapely/) (with GEOS) | BSD-3-Clause; GEOS is LGPL-2.1 |
| [NumPy](https://pypi.org/project/numpy/), needed by Shapely | BSD-3-Clause and others |

## Programs it runs

EasyEDA Pro and KiCad are installed by the user under their own terms. easyeda-conv starts them on the user's computer and contains no
program code of either.

EasyEDA and JLCPCB, KiCad, Altium, Eagle and the other names are trademarks of their owners. This project is not affiliated with them.
