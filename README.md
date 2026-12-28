<h1 align="center">easyeda-conv</h1>

<p align="center">
  <b>Convert PCB projects from Altium, KiCad, Eagle, PADS, OrCAD/Allegro and others to EasyEDA Pro.<br>
  Every conversion is checked against its source, down to the Gerber files.</b>
</p>

<p align="center">
  <a href="https://github.com/fireostendere/EasyEDA_conv/actions/workflows/test.yml"><img alt="Tests" src="https://github.com/fireostendere/EasyEDA_conv/actions/workflows/test.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
  <a href="pyproject.toml"><img alt="Python 3.11 or newer" src="https://img.shields.io/badge/python-3.11%2B-3776AB"></a>
  <img alt="Platform: Windows and WSL" src="https://img.shields.io/badge/platform-Windows%20%7C%20WSL-555">
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.ru.md">Русский</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/proof-dark.png">
  <img alt="The top copper of one board three times: from the Altium source, from the converted EasyEDA project, and the two laid over each other without a difference" src="docs/proof-light.png">
</picture>

<p align="center"><sub>An Altium project from <a href="cases/README.md">the example cases</a>. Poured copper is left out: each program pours by its own rules.</sub></p>

An importer opens your file. It does not tell you what it got wrong. easyeda-conv moves schematic and board together and then proves
the result in three ways:

- **Read back.** The written project is read again and compared with the source: nets, pins, pads, tracks, vias, holes, silkscreen. If
  anything differs, no file is written.
- **Gerber against Gerber.** KiCad plots the source, EasyEDA plots the result, and the two sets are compared layer by layer, by area.
- **DRC with a memory.** The board is poured and checked in EasyEDA. Nets that were already open in the source are listed apart from
  nets that opened on the way.

It also works in the other direction, from EasyEDA Pro to KiCad, and `--check` audits an EasyEDA project that some other tool made.

## Quick start

You need Windows 10 or 11, Python 3.11 or newer, and two free programs:

| Program | What it does here |
|---|---|
| **EasyEDA Pro 4.x**, desktop client ([international](https://easyeda.com/page/download), [Chinese edition](https://lceda.cn/page/download)) | Imports, pours copper, runs the DRC and plots the Gerber files through its own command line. No window opens, no extension is needed. |
| **KiCad** ([download](https://www.kicad.org/download/)) | Reads the source and plots the Gerber files to compare with. KiCad projects need 10.x. Projects of other tools need 11.0, which is still a [test build](https://downloads.kicad.org/kicad/windows/explore/nightlies) and installs beside 10.x. ODB++ works with either. |

```
pip install "easyeda-conv[node] @ https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip"
easyeda-conv doctor
easyeda-conv project.PrjPcb --out new.eprj2 --report report.html
```

`[node]` brings the Node.js that EasyEDA's own importers run under; leave it out if `node` is on your PATH. `doctor` checks each thing a
conversion needs and names what is missing.

A four-layer Altium project (STM32F407 board, 344 pins) prints this, shortened here:

```
written   new.eprj2
compared  344 pins, 349 pads, 1835 tracks, 9 arcs, 140 vias, 3 pours, 1 outline, 18 holes, ... : all equal
Gerber    12 of 12 layers agree within 0.001 mm
EasyEDA   0 DRC errors
changed   the clearance rule KeepoutOvRide: ... EasyEDA has no such rule
changed   pours keep 0.3048, 0.508 mm: all pour by 0.3048 mm
...
```

## Usage

```
easyeda-conv board.kicad_pcb --out new.eprj3          # a project as a folder of files, good for Git
easyeda-conv board.brd board.sch --out new.epro2      # an archive to import by hand
easyeda-conv job.tgz --out new.eprj2                  # ODB++ from any tool: a folder, .zip or .tgz
easyeda-conv board.brd --check other.eprj2            # convert nothing, check an existing project
easyeda-conv new.eprj3 --out kicad/                   # the way back: EasyEDA Pro to KiCad
```

| Exit code | Meaning |
|---|---|
| `0` | The project matches its source. |
| `2` | Refused. The reason is printed and no project is written. |
| `3` | Written (or checked), but something differs. The report names it. |

`--report` writes `.html` with a picture of every layer ([example](docs/report.png)), or `.json` for CI. Add `--lang zh` for a Chinese page. The source files are
never changed.

### Why `--check` exists

KiCad ships a demo called `ecc83-pp`. Brought in by the editor's own import, its board is perfect, while on the schematic two
`PWR_FLAG` symbols have become one net and the supply is shorted to ground:

```
> easyeda-conv ecc83-pp.kicad_pcb --check made-by-the-editor.epro2
  DIFFERS   sheets: 3 pins differ, such as C1.1: 'Net-(P3-P1)' in the source, 'GND' here
  Gerber    10 of 10 layers agree within 0.001 mm
  exit 3
```

And this is a single track that someone moved by 0.1 mm:

![From the report of --check, the place enlarged: the track is red where it was and green where it is now](docs/report-moved.png)

## Supported formats

Tried on 175 public projects, each pinned to a commit and a checksum:

| Source | Files | Schematic | Board | Projects | Converted | All Gerber layers the same |
|---|---|:---:|:---:|---:|---:|---:|
| KiCad 5–11 | `.kicad_pcb` + `.kicad_sch` | ✓ | ✓ | 18 | 18 | 18 / 18 |
| Altium Designer | `.PrjPcb`, or `.PcbDoc` + `.SchDoc` | ✓ | ✓ | 25 | 25 | 25 / 25 |
| Eagle | `.brd` + `.sch` | ✓ | ✓ | 31 | 31 | 31 / 31 |
| PADS | `.asc` + `.txt` | ✓ | ✓ | 6 | 6 | 6 / 6 |
| OrCAD / Allegro | `.dsn`, `.brd` | ✓ | ✓ | 7 | 7 | 6 / 6 |
| DipTrace | `.dip` + `.dch` | ✓ | ✓ | 4 | 3 | 3 / 3 |
| CADSTAR | `.cpa` + `.csa` | ✓ | ✓ | 2 | 2 | 2 / 2 |
| P-CAD | `.pcb` + `.sch` | ✓ | ✓ | 1 | 1 | – |
| gEDA / Lepton | `.pcb` + `.sch` | ✓ | ✓ | 3 | 3 | 3 / 3 |
| Sprint-Layout | `.lay6` | – | ✓ | 6 | 6 | 6 / 6 |
| Fabmaster | `.txt`, `.fab` | – | ✓ | 1 | 1 | 1 / 1 |
| Protel Autotrax | `.pcb` | – | ✓ | 2 | 2 | 2 / 2 |
| **ODB++** from any tool that exports it | folder, `.zip`, `.tgz` | – | ✓ | 69 | 66 | 66 / 66 |
| **Total** | | | | **175** | **171** | **169 / 169** |

The last column counts projects that have layers to compare; two have none. Your tool is not on the list? Export ODB++ from it.

## Results

Measured on 2026-12-26 at `949c882`, one project again at `a38bd4c`:

- 776,527 objects of 171 projects read back equal to their source.
- 1864 of 1864 Gerber layers agree: 1793 within 0.02 mm, and 71 solder mask layers from ODB++ within 0.05 mm, because EasyEDA rounds the
  corners of their openings.
- One project has nets that opened on the way. The report lists them.
- The 4 projects that did not convert were refused with a reason: three ODB++ jobs without copper or nets, and one DipTrace schematic
  that KiCad's importer reads with connections missing.

The editor's own import, with its default settings and checked by the same `--check`:

| Source | Projects | Import gives no project to check | Import: every layer the same | Import: copper and holes the same | Import: pins on another net | **easyeda-conv: every layer the same** |
|---|---:|---:|---:|---:|---:|---:|
| KiCad | 18 | 0 | 5 | 16 | 10 | **18** |
| Altium | 25 | 0 | 0 | 20 | 1 | **25** |
| Eagle | 28 | 6 | 0 | 6 | 9 | **28** |

For KiCad the source itself is the reference. For Altium and Eagle it is what KiCad 11 reads, so a difference there is not always the
import's mistake, but it is worth a look before you order. A shift of the whole board is not counted. Every project has its row in
[docs/results.md](docs/results.md), and the eight cases you can run yourself are in [cases](cases/README.md).

## How it works

```mermaid
flowchart TD
  S[Source project] -->|KiCad's importers| K[KiCad project]
  O[ODB++] -->|read by easyeda-conv| K
  K -->|EasyEDA's own conversion engine| D[Draft]
  K -->|read by easyeda-conv| F[Facts: nets, pads, tracks, rules]
  D -->|corrected by the facts| P[EasyEDA project]
  P -->|read again| C{Same as the facts?}
  C -->|no| X[Refused]
  C -->|yes| E[EasyEDA: pour, DRC, Gerber]
  K -->|KiCad plots Gerber| G{Layer by layer}
  E --> G
  G --> R[Project + report]
```

EasyEDA's own conversion engine makes the draft, so the objects are the ones a manual import would give you. easyeda-conv then goes by
the source file and corrects what the engine misread or dropped: tented vias, stencil openings, the layers of blind and buried vias,
pads without inner lands, silkscreen shapes, rule tables. Clearance rules of Altium (by kind of copper, net and net class) and design
rules of Eagle are read from the source file itself, because KiCad's importer keeps a single number of them.

KiCad has no importer for ODB++, so easyeda-conv reads those jobs itself: layer stack, pad symbols, nets, parts and pins, drills, milled
slots, outline, and planes drawn in the negative. A job holds poured copper but not the settings of the pours, so the copper comes in as
fixed areas of the same shape.

EasyEDA pours the copper anew by the same rules. Pours are therefore left out of the layer comparison, and the DRC tells whether they
join what they should. Where a pour leaves a pad open that the source had joined, a short track is added and named in the report.

Everything on EasyEDA's side goes through the command line that ships with EasyEDA Pro 4 (`open --headless`, `invoke` and the `eda.*`
API). There is no mouse automation and no bridge extension. Tested with 4.1.128 (international) and 4.1.140 (Chinese edition).

## With an AI agent

The program converts and compares on its own and needs no language model. An agent is an option on top: it takes a request in plain
words, runs the command and explains the report. Copy [`skills/easyeda-conv`](skills/easyeda-conv/SKILL.md) into your agent's skills
folder (for OpenCode `~/.config/opencode/skills/`) and ask:

> Convert the project in the altium folder to EasyEDA and tell me whether I can rely on it.

Tried with the free DeepSeek V4.1 Flash in OpenCode, two tasks in each of five runs (four in Chinese, one in English):

| Task | Right answers |
|---|---|
| Convert an Altium project and say whether to rely on it | 5 of 5: it matches, but four clearance rules did not come along |
| Check a project in which one track had been moved by 0.1 mm, without being told | 5 of 5: do not order it, with the net, the layer and the offset |

The sample files, the steps to repeat it and a whole conversation are in [cases/agent](cases/agent/README.md).

## With makePCB

[makePCB](https://github.com/fireostendere/makePCB) checks a board against manufacturing and routing rules, tidies its tracks and writes
the edits into a copy of the EasyEDA project. It reads them with easyeda-conv's readers, and the two programs meet in files:

```
easyeda-conv project.PrjPcb --out board.eprj2                     # any source to EasyEDA Pro
makepcb board.eprj2                                               # the checks
makepcb-cleanup board.eprj2 --out plan.json                       # a proposal for the tracks
makepcb-easyeda-apply board.eprj2 plan.json --out edited.eprj2    # written into a copy
easyeda-conv edited.eprj2 --out kicad/                            # and on to KiCad, if you want
```

Use `.eprj2` here: its copper has been poured by the editor.

## Limitations

- Poured copper is EasyEDA's own and will not have exactly the source's shape. ODB++ is the exception: its copper keeps the shape, but
  does not flow around what you move later.
- Texts are set in EasyEDA's font and are not compared by layer. Their place and content are kept.
- Rules that EasyEDA has no equivalent for, such as a clearance for one part only, are listed in the report.
- In rare cases a connection made by a pour is lost when EasyEDA pours again. The report lists such nets under `OPEN_ONLY_HERE`.
- ODB++ holds a board without schematic and rules. Rounded corners of mask and stencil openings may differ by up to 0.05 mm.
- Projects of other tools are read by KiCad 11's importers. What they misread cannot be found here.
- The command line of the KiCad 11 test build crashes now and then; easyeda-conv runs it again.

Look over the poured copper and the texts in the editor before you order a board.

## Contributing

Bug reports with a file that converts wrong are the most useful thing you can send. See [CONTRIBUTING.md](CONTRIBUTING.md).

```
git clone https://github.com/fireostendere/EasyEDA_conv
cd EasyEDA_conv
pip install -e ".[node]" pytest ruff
python -m pytest            # needs neither KiCad nor EasyEDA
python cases/run.py         # needs both
```

## License and credits

easyeda-conv is licensed under [Apache-2.0](LICENSE). The example projects in [`cases`](cases/README.md) belong to their authors and keep
their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The first commits come from the author's own [makePCB](https://github.com/fireostendere/makePCB) (Apache-2.0) and keep their real dates.

This is an independent project. It is not affiliated with or endorsed by EasyEDA, JLCPCB, KiCad, Altium, Autodesk or any other vendor
named here. All product names are trademarks of their owners.
