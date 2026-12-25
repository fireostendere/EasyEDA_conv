"""KiCad's command line: where it is, which release it is, and running it."""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any


def start(*command: str, **more: Any) -> subprocess.CompletedProcess[bytes]:
    """The command, again where WSL under load gave up waiting for the Windows program to come up."""
    for _ in range(3):
        done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, **more)
        if b"UtilAcceptVsock" not in done.stdout + done.stderr:
            break
    return done


@lru_cache
def _settings(program: str) -> dict[str, str]:
    """An environment in which KiCad finds settings of ours instead of the user's: it speaks English and writes numbers with a
    point. In the language of a Russian Windows it writes rules with 0,762 mm, which it cannot read itself."""
    folder = Path(tempfile.mkdtemp(prefix="easyconv-kicad-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    own = folder / ".".join(version(program).split(".")[:2])
    own.mkdir(exist_ok=True)
    (own / "kicad_common.json").write_text(json.dumps({"system": {"language": "English"}}), encoding="utf-8")
    return {**os.environ, "KICAD_CONFIG_HOME": str(folder), "WSLENV": f"{os.environ.get('WSLENV', '')}:KICAD_CONFIG_HOME/p"}  # WSL names it as Windows does


def run(program: str, *args: str, timeout: int = 600, own: bool = True) -> subprocess.CompletedProcess[bytes]:
    """The command, again where it breaks down: the test builds of KiCad 11 do so at random. Codes from 5 on are not KiCad's
    own but the system's: a memory error of Windows is 5 as WSL sees it."""
    for _ in range(3):
        done = start(program, *args, timeout=timeout, env=_settings(program) if own else None)
        if done.returncode in range(5):
            break
    return done


def said(done: subprocess.CompletedProcess[bytes]) -> str:
    """The end of what a command printed, with the names of files instead of their paths."""
    text = (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r", "").strip()
    return re.sub(r"'[^'\n]*[\\/]([^'\\/\n]+)'", r"'\1'", text)[-600:]


@lru_cache
def version(program: str) -> str:
    """What a KiCad calls its release, nothing for a program that does not say."""
    try:
        return run(program, "version", timeout=60, own=False).stdout.decode("ascii", "replace").strip()
    except OSError:
        return ""


def release(program: str) -> int:
    return int((re.match(r"\d+", version(program)) or [0])[0])


def local(program: str) -> str:
    """A Windows path given inside WSL as WSL names it."""
    if os.name == "nt" or not re.match(r"[A-Za-z]:[\\/]", program):
        return program
    return subprocess.run(["wslpath", "-u", program], capture_output=True, text=True, check=True).stdout.strip()


def places() -> list[Path]:
    """The folders of Windows that programs are installed in, as this system names them."""
    return [p for drive in ("/mnt/c", "C:/") for p in (Path(drive, "Program Files"), *Path(drive, "Users").glob("*/AppData/Local/Programs"))]


def find(least: int = 0) -> str:
    """kicad-cli: on PATH, else the newest release up to KiCad 10, which most have. The importers of other tools' files
    came with version 11, `least` for them."""
    installed = {p: [int(n) for n in re.findall(r"\d+", p.parts[-3])] or [0]
                 for place in places() for shape in ("KiCad/*", "KiCad*") for p in place.glob(f"{shape}/bin/kicad-cli.exe")}
    if (on_path := shutil.which("kicad-cli")) and (not least or release(on_path) >= least):
        return on_path
    fit = [p for p, v in installed.items() if v[0] >= least] if least else [p for p, v in installed.items() if v[0] < 11] or list(installed)
    if not fit:
        raise ValueError(f"KiCad {least} or newer reads the files of other tools: install it or give --kicad-cli" if least else
                         "KiCad gives the netlist to compare with: install it or give --kicad-cli")
    return str(max(fit, key=installed.__getitem__))
