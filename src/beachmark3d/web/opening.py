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
        data = design.read_bytes()
    except OSError as error:
        raise InputError(f"cannot read {design.name}: {error.strerror}") from error
    given = {"name": design.name, "data": base64.b64encode(data).decode("ascii")}
    return {"files": {}, "main": None, "given": given}
