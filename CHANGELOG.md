# Changelog

## Unreleased

- Node.js is installed with `easyeda-conv[node]` and no longer always: programs that only read projects do not need it.
- EasyEDA Pro projects: the runs of a trace come head to tail whatever their order in the file, an arc is laid within 0.01 mm, and the
  checksum of an `.eprj3` project covers every file of its folder.
- [makePCB](https://github.com/fireostendere/makePCB) reads its files with the readers of this package.

## 0.1.0 (2026-12-28)

The first release.

- Altium, KiCad, Eagle, PADS, OrCAD/Allegro, CADSTAR, P-CAD, DipTrace, gEDA/Lepton, Sprint-Layout, Fabmaster, Protel Autotrax and ODB++ to
  EasyEDA Pro (`.eprj3`, `.eprj2`, `.epro2`).
- EasyEDA Pro to KiCad.
- Proof of every conversion: read back, Gerber files compared layer by layer, DRC.
- `--check` for an EasyEDA project made in any other way, `doctor` for the environment.
- `--report` as `.html`, in English or with `--lang zh` in Chinese, or as `.json`.
- An agent skill, and the main page in English, Chinese and Russian.
