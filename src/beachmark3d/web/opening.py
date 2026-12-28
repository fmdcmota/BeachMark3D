"""The file the program was started with: a command line or a double click on it."""

from __future__ import annotations

import base64
from pathlib import Path

from ..api import InputError
from . import service

# Files the page opens as it opens a dropped one. All other designs are read as a folder.
WHOLE = (".beach", ".step", ".stp")
MOST = 47 * 1024 * 1024  # bytes, so that the page can send it back in one request


def start(design: Path) -> dict:
    """What the page is told to open."""
    design = Path(design)
    if design.suffix.lower() not in WHOLE:
        files, main = service.folder_files(design)
        return {"files": files, "main": main}
    try:
        if design.stat().st_size > MOST:
            raise InputError(f"{design.name} is too large to open: the most is {MOST >> 20} MB")
        given = _sent(design)
        told = {"files": {}, "main": None, "given": given}
        mates = _mates(design)
        if mates:
            told["mates"] = _sent(mates)
    except OSError as error:
        raise InputError(f"cannot read {design.name}: {error.strerror}") from error
    return told


def _sent(file: Path) -> dict[str, str]:
    return {"name": file.name, "data": base64.b64encode(file.read_bytes()).decode("ascii")}


def _mates(design: Path) -> Path | None:
    """The mates that the SolidWorks macro wrote beside a STEP file, under its name."""
    if design.suffix.lower() == ".beach":
        return None
    for name in (f"{design.stem}.mates.json", f"{design.name}.mates.json"):
        file = design.with_name(name)
        if file.is_file() and file.stat().st_size <= MOST:
            return file
    return None
