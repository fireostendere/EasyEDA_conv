# Changelog

## Unreleased

- The `.html` report is in English; `--lang zh` writes it in Chinese with the English beside it, as before.
- The main page, the example cases, the results and the agent skill are in English. The main page is also there in Chinese and Russian.
- Folders of `--out` and `--report` that do not exist are made before the work starts.

## 0.1.0

- Altium, KiCad, Eagle, PADS, OrCAD/Allegro, CADSTAR, P-CAD, DipTrace, gEDA/Lepton, Sprint-Layout, Fabmaster, Protel Autotrax and ODB++ to
  EasyEDA Pro (`.eprj3`, `.eprj2`, `.epro2`).
- EasyEDA Pro to KiCad.
- Proof of every conversion: read back, Gerber files compared layer by layer, DRC.
- `--check` for an EasyEDA project made in any other way, `doctor` for the environment.
