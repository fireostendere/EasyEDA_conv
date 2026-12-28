---
name: easyeda-conv
description: Convert PCB projects from Altium, KiCad, Eagle, PADS, OrCAD/Allegro, CADSTAR, P-CAD, DipTrace, Sprint-Layout and others, or an ODB++ job from any tool, to EasyEDA Pro / LCEDA Pro (嘉立创EDA专业版; .eprj3, .eprj2, .epro2); check whether an EasyEDA project matches its source; turn an EasyEDA Pro project into a KiCad project. Use when the user wants to import, convert or migrate a PCB project into EasyEDA Pro, to verify such an import, or to get from EasyEDA Pro to KiCad.
---

# Convert a PCB project to EasyEDA Pro and show the evidence

Use the command `easyeda-conv`. Do not edit project files yourself and do not click through the editor's import. Answer in the user's language.

## 1. Check the environment

```
easyeda-conv doctor
```

- Command not found: `pip install "easyeda-conv[node] @ https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip"` (Windows, Python 3.11 or newer).
- A line with `missing`: pass it on to the user as it stands. KiCad and EasyEDA Pro are for the user to install. KiCad projects need KiCad 10, projects of other tools need KiCad 11, ODB++ works with either.
- Programs in an unusual place: give their paths with `--editor` and `--kicad-cli`.

## 2. Choose input and output

| Source project | Files to give |
|---|---|
| Altium | the `.PrjPcb`; without one, the `.PcbDoc` and every `.SchDoc` |
| KiCad | the `.kicad_pcb` (sheets and rules of the same name are read with it) |
| Other tools | the board file and the schematic file; one is enough if both lie side by side under the same name |
| A tool not on the list (Xpedition, Fusion 360 and so on) | ask the user to export ODB++ and give the folder, `.zip` or `.tgz`; that is the board alone, without a schematic |
| EasyEDA to KiCad | the `.eprj3`, `.eprj2` or `.epro2`, and a new folder for `--out` |

The extension decides what is written: `.eprj3` is a project as a folder of files and needs an empty folder of its own, for example `--out new/new.eprj3`; `.eprj2` is a single file; `.epro2` is an archive to import, without poured copper and without a DRC. Use `.eprj2` unless the user asks for something else.

```
easyeda-conv SOURCE... --out new.eprj2 --report report.json --report report.html
easyeda-conv SOURCE... --check existing.eprj2 --report check.json --report check.html     # checks only: writes no project, runs no DRC
```

For a user who writes Chinese add `--lang zh`: the `.html` report is then in Chinese.

A small board takes about a minute, a board with thousands of pads can take more than ten. Run it in the background, do not stop it halfway, and do not run it twice on one project at the same time. The source files are not changed.

## 3. Read the result

The exit code first:

| Exit code | Meaning | What to say |
|---|---|---|
| 0 | the project matches its source | it can be handed over |
| 2 | refused, no project was written | pass on the reason after `ERROR`; do not claim that it worked |
| 3 | written or checked, but something differs | go through each `DIFFERS` line; the user decides whether to use it |

In Windows PowerShell 5.1 end the command with `; exit $LASTEXITCODE`, or 2 and 3 both arrive as 1. Read reports there with `Get-Content -Raw -Encoding UTF8`, or letters beyond ASCII come out garbled.

Then `report.json`:

- `compared`: how many objects were compared.
- `differs`: what differs; missing or empty means nothing. The brackets hold an example: net or designator first, then place and size (mm, Y upwards); for a track start, end and width.
- `proof`: the Gerber comparison by layer. Report every layer whose `same` is `false`; `more_mm2` and `less_mm2` are the areas it has too much and too little, `within_mm` is the upper bound of the deviation in mm (empty: beyond the largest step, usually a whole shape added or missing).
- `editor.drc_errors`, `editor.drc`: EasyEDA's DRC, present only for `.eprj2` and `.eprj3`. With `--check` and `.epro2` there is no `editor` part: say that no DRC was run. `editor.kicad_finds_in_the_source` appears when the DRC has errors and holds what KiCad finds of the same kind in the source: those errors were there before the conversion.
- `editor.open_in_the_source_too`: nets that were already open in the source. `editor.OPEN_ONLY_HERE`: nets that opened in the conversion; always tell the user.
- `source_sheets_and_board_differ`: where the source's own schematic and board disagree. The conversion did not cause it, but tell the user.
- `whole_board_off_mm`: only with `--check`; the whole board lies elsewhere on its sheet. No factory sees that, and it is compared after moving it back.
- `changed`: what was changed so that the editor shows it right. `not_carried`: what did not come along.

## 4. Answer the user

1. The verdict in one sentence: matches, differs, or refused.
2. The full paths of the project and the `.html` report. Under WSL give them as Windows paths (`C:\...`).
3. The number of DRC errors, and which of them were in the source already.
4. The entries of `changed` and `not_carried` that matter for production, such as rules that did not come along or short tracks that were added.

Do not say that the poured copper is identical: EasyEDA pours it anew by the same rules and it is not part of the comparison by layer. (ODB++ is the exception: its copper is written in its own shape and compared, but it does not flow around what is moved later.) Ask the user to look over the pours and texts in the editor before ordering.

## Common cases

| What you see | What to do |
|---|---|
| `KiCad 11 ...` not found | install it from https://downloads.kicad.org/kicad/windows/explore/nightlies, beside KiCad 10, or name it with `--kicad-cli` |
| `... is not there: a KiCad project is converted with its board` | a KiCad project with schematics alone cannot be converted yet |
| the output folder is not empty | `.eprj3` and KiCad output need a new or empty folder: choose another name, do not delete the user's files |
| the result differs from the editor's own import | run `--check` on the project that import made and compare the two reports |
