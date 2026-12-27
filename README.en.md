# EasyEDA_conv

Moves projects from Altium, KiCad, Eagle, PADS, OrCAD/Allegro and other tools into EasyEDA Pro (嘉立创EDA专业版), sheets and
board together, and the boards of any tool that exports ODB++. It **proves every time that nothing was moved wrong**.
[中文](README.md) is the main page.

- **Read back.** The project is read again after it was written, and its nets, pins, pads, tracks, vias, holes and silkscreen
  are compared one by one with the source. One difference, and no file is written.
- **Factory files.** KiCad exports the Gerber files of the source, EasyEDA exports its own of the result, and the two sets
  are compared layer by layer, by area.
- **DRC, told apart.** The board is poured and checked in the editor. Nets that were open in the source already are listed
  apart from nets that are open only after the move.

![The report of one conversion](docs/report.png)

## Why

The editor's own import opens the file, but does not say what it moved wrong. One case you can repeat yourself: KiCad 10's
demo `ecc83-pp`, brought in by the editor's own import, has a perfect board, while on the sheets its two `PWR_FLAG` have
become one net and the supply is shorted to ground.

```
> easyeda-conv ecc83-pp.kicad_pcb --check made-by-the-editor.epro2
  DIFFERS   sheets: 3 pins differ, such as C1.1: 'Net-(P3-P1)' in the source, 'GND' here
  Gerber    10 of 10 layers agree within 0.001 mm
  exit 3
```

`--check` takes an EasyEDA project made in any way: by the editor's import, by another tool, by hand.

## Start

You need Windows 10 or 11, Python 3.11 or newer, and:

| Program | What for |
|---|---|
| EasyEDA Pro 4.x, the desktop client ([download](https://easyeda.com/page/download), Chinese edition: [lceda.cn](https://lceda.cn/page/download)) | its own command line imports, pours, runs the DRC and exports the Gerber files; no window opens, no extension is needed |
| KiCad ([download](https://www.kicad.org/download/)) | reads the source and exports the Gerber files to compare with. 10.x for KiCad projects, either for ODB++, 11.0 for the projects of other tools (still a [test build](https://downloads.kicad.org/kicad/windows/explore/nightlies); it can stand beside 10.x) |

```
pip install https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip
easyeda-conv doctor
easyeda-conv project.PrjPcb --out new.eprj2 --report report.html
```

`doctor` looks at each thing the conversion needs and says what is missing.

```
easyeda-conv board.kicad_pcb --out new.eprj3          # a project that is a folder, good for Git
easyeda-conv board.brd board.sch --out new.epro2      # an archive to import
easyeda-conv job.tgz --out new.eprj2                  # ODB++ of any tool: a folder, .zip or .tgz
easyeda-conv board.brd --check other.eprj2            # converts nothing, checks a project that is there
easyeda-conv new.eprj3 --out kicad/                   # the way back: an EasyEDA project as a KiCad project
```

Exit codes: `0` the same; `2` refused, nothing was written; `3` written (or checked), but something differs, and the report
names it. `--report` writes `.html` (Chinese and English, with a picture of every layer) or `.json` (for CI).

Formats, measured results and the acceptance table are on the [Chinese page](README.md); the tables read without Chinese.
The cases are in [cases](cases/README.md), the results on public projects in [docs/results.md](docs/results.md).

## With an AI agent

The program does the conversion and the comparison, and needs no language model. A model is an option on top: it takes the
request in plain words, runs the command and explains the report. Whether two projects are the same is always the program's word.

Put the folder [`skills/easyeda-conv`](skills/easyeda-conv/SKILL.md) among the agent's skills (OpenCode: `~/.config/opencode/skills/`)
and say, for instance: "Convert the project in the altium folder to EasyEDA and tell me whether I can rely on it."

Tried with the free DeepSeek V4.1 Flash in OpenCode 2.2.5, two tasks, four runs each, all eight answers right. The samples, the
expected answers, the steps to repeat it and a whole conversation are in [cases/agent](cases/agent/README.md) (Chinese).

## How it works

The editor's own conversion engine makes the draft, so the objects are those a manual import makes. EasyEDA_conv then goes by
the source file and corrects what the engine read wrong or dropped: tented vias, stencil openings, the layers of blind and
buried vias, pads without inner lands or with another land on each layer, silkscreen, rule tables. Altium's clearance rules
(by kind of copper, net and net class) and Eagle's design rules are read from the source file itself, because KiCad's
importer takes one number of them.

KiCad has no importer for ODB++, so EasyEDA_conv reads such a job itself: the stack, the symbols of the lands, nets, parts and
pins, drills, milled slots, the outline, and planes drawn in the negative. A job holds poured copper but not the settings of its
pours: the copper comes as areas of that very shape, is compared by layer like the rest, and does not flow around what you move
later. Where the least gap on the board is smaller than EasyEDA's own value, it becomes the rule.

EasyEDA pours the copper anew by the same rules, so the pours are left out of the comparison by layer; whether they join
what they should is told by the DRC and the source's own connections. Where the editor's pour leaves a pad open that the
source joins, a short track is added and named in the report.

## With makePCB

[makePCB](https://github.com/fireostendere/makePCB) checks a board by the rules of manufacture and wiring, tidies its tracks and writes
the edits into a copy of the EasyEDA project. The two are separate programs, neither needs the other, and they meet in files:

```
easyeda-conv project.PrjPcb --out board.eprj2                     # this tool: any source to EasyEDA Pro
makepcb board.eprj2                                               # makePCB: its checks
makepcb-cleanup board.eprj2 --out plan.json                       # makePCB: a proposal for the tracks
makepcb-easyeda-apply board.eprj2 plan.json --out edited.eprj2    # makePCB: written into a copy
easyeda-conv edited.eprj2 --out kicad/                            # this tool again, where KiCad is wanted
```

Take an `.eprj2`: the editor has poured its copper.

## Limits

- The poured copper is EasyEDA's own and does not have the source's exact shape (that of an ODB++ job does).
- Text is set in EasyEDA's font and is not compared by layer; its place and content are kept.
- Rules EasyEDA has no word for (for one part or one layer only) are listed in the report.
- In rare cases a connection that a pour makes is lost when EasyEDA pours anew; the report lists such nets under
  `OPEN_ONLY_HERE`.
- ODB++ holds the board alone, no sheets and no rules; the corners of mask and stencil openings may differ by up to 0.05 mm.
- Projects of other tools are read by KiCad 11's importers; what they read wrong cannot be found here.

## Development

```
pip install -e . pytest
python -m pytest            # needs neither KiCad nor the editor
python cases/run.py         # needs both
```

## Origin

This repository was started on 2026-12-25, during the contest. Its first commits come from the author's own open-source project
[makePCB](https://github.com/fireostendere/makePCB) (Apache-2.0) with their real dates: the EasyEDA Pro reader and the KiCad
and DipTrace converters, written 2026-12-21 to 2026-12-23; and `geom.py`, `text.py`, `xml_load.py`, `board_reader.py` and
`schematic_reader.py`, older base code of that project (from 2026-11-28 on), brought over from makePCB's `f294629` in one
commit. All that came after was made here: Altium, Eagle, PADS, Allegro, Sprint-Layout and the other formats, the proof by
Gerber files, `--check`, the reading of rules, the report, the cases.

License: [Apache-2.0](LICENSE)
