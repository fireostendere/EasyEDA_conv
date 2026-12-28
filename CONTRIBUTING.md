# Contributing

## A project converts wrong or not at all

This is the most useful report there is. Open an [issue](https://github.com/fireostendere/EasyEDA_conv/issues/new/choose) with:

1. what `easyeda-conv doctor` prints,
2. the command and everything it printed, or the `.json` report,
3. the source files, or a link to them. If the design is private, a small board that shows the same fault is just as good.

Attach only files that you may publish.

## Changing the code

```
git clone https://github.com/fireostendere/EasyEDA_conv
cd EasyEDA_conv
pip install -e ".[node]" pytest ruff
python -m pytest
ruff check --select F,E9 src tests cases
```

The tests need neither KiCad nor EasyEDA and take about a minute. They run on Windows, Linux and macOS for every pull request.

A change to a reader or a converter also has to pass the cases on real projects, on a Windows computer with both programs:

```
python cases/run.py                    # 8 cases, some minutes
python cases/run.py --projects PADS    # the public projects of the format you changed
```

Please keep to these:

- A conversion that is not proven is refused. Never let a difference pass in silence: carry it over right, or name it in the report.
- Fix the cause for every project, not the one file that showed it, and add a test that fails without the change.
- Add no project or library whose license does not allow it. Name the origin and the license in
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

By contributing you agree that your work is licensed under [Apache-2.0](LICENSE).

## Where things are

| Path | What it holds |
|---|---|
| `src/easyeda_conv/cli.py` | the command; picks the converter by the files |
| `foreign.py`, `kicad_easyeda.py`, `diptrace_easyeda.py`, `odb.py` | the ways into EasyEDA Pro |
| `easyeda_kicad*.py` | the way back to KiCad |
| `easyeda_pro.py`, `easyeda_editor.py` | EasyEDA's files, and its command line |
| `proof.py`, `gerber.py`, `report.py` | the comparison of the Gerber files, and the report |
| `cases/` | example projects and the script that runs them |
| `docs/results.md` | results on 175 public projects |
