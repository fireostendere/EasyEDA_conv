# Example cases

Each case runs `easyeda-conv` the way a user would and compares the exit code, the report and the written files with what they have to be.

```
python cases/run.py                    # all cases
python cases/run.py altium broken      # some of them
python cases/run.py --projects         # the public projects of projects.json, fetched and checked by sha256
python cases/run.py --projects PADS    # those of one source format (ODB++ and so on), or some by name
python cases/run.py --projects --own   # the same, and what the editor's own import makes of each
```

Install the program first (see the [main page](../README.md)) and run `easyeda-conv doctor`. Everything is written to `cases/out/`. The
exit code is 0 when every case gave what it has to give.

| Case | Input | Command | Expected |
|---|---|---|---|
| `kicad` | KiCad, four layers, schematic and board: [mikoto](https://github.com/zhiayang/mikoto) | `--out mikoto.eprj3` | exit code 0; all 12 layers the same; 0 DRC errors |
| `altium` | Altium project, schematic and board: [WUTE_PDB](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS) | `--out pdb.eprj3` | exit code 0; all 12 layers the same; 0 DRC errors |
| `eagle` | Eagle, four layers, schematic and board: [prudaq](https://github.com/google/prudaq) | `--out prudaq.epro2` | exit code 0; all 12 layers the same |
| `odb` | ODB++ written by Altium Designer, four layers, blind and buried vias: [wolv](https://github.com/wolvwatch/wolv) | `--out wolv.eprj2` | exit code 0; all 16 layers the same, each set of drills included; 0 DRC errors |
| `broken` | an Eagle file cut off in the middle | `--out broken.epro2` | exit code 2; the reason is given; no file is written |
| `moved` | the result of `eagle` with one track moved by 0.1 mm | `--check prudaq-moved.epro2` | exit code 3; names layer F.Cu and the track |
| `imported` | KiCad's demo `ecc83-pp` as the editor's own import makes it | `--check ecc83-own.epro2` | exit code 3; names the supply shorted to GND on the schematic |
| `back` | the result of `kicad` | `--out back/` | exit code 0; the KiCad project matches the EasyEDA project |

The input files are unchanged copies from public repositories, each in a folder with its license and the sha256 of every file
(`SOURCE.md`):

| Folder | Repository | Commit | License |
|---|---|---|---|
| `kicad-mikoto` | zhiayang/mikoto | [`86318f6`](https://github.com/zhiayang/mikoto/tree/86318f6c69495b8308354b6393d85229177b26ae) | Apache-2.0 |
| `altium-pdb` | Caler10/WUTE_PDB_STM32F407_FreeRTOS | [`879fbd1`](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS/tree/879fbd1505edb9abd8a5fdd96d7114b7058813b3/Hardware/PDB_V1.0/Projects/PDB_V1.0_MultiBoard/PDB_V1.0_Core) | Apache-2.0 |
| `eagle-prudaq` | google/prudaq | [`8ef53f4`](https://github.com/google/prudaq/tree/8ef53f45aab16a095edc50d1e144e191d13303c1/eagle) | Apache-2.0 |
| `odb-wolv` | wolvwatch/wolv | [`818b1b9`](https://github.com/wolvwatch/wolv/tree/818b1b9c7944c09158579de924da8713d8dc9c17/Hardware/SmartWatch/output/ODB) | MIT |

`imported` uses a demo that comes with KiCad and is left out if KiCad was installed without its demos.

Two of these projects given to an AI agent, with the requests, the expected answers and a whole conversation: [agent](agent/README.md).
