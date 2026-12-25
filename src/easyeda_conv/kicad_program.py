"""KiCad's command line: where it is, which release it is, and running it."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


def run(program: str, *args: str, timeout: int = 600) -> subprocess.CompletedProcess[bytes]:
    """The command, again where it breaks down: the test builds of KiCad 11 do so at random. Codes from 5 on are not KiCad's
    own but the system's: a memory error of Windows is 5 as WSL sees it."""
    for _ in range(3):
        done = subprocess.run([program, *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
        if done.returncode in range(5):
            break
    return done


@lru_cache
def version(program: str) -> str:
    """What a KiCad calls its release, nothing for a program that does not say."""
    try:
        return run(program, "version", timeout=60).stdout.decode("ascii", "replace").strip()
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
