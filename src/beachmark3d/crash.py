"""What is written down when something inside goes wrong, so that it can be reported.

The lines stay on this computer, in errors.txt in the data folder. Nothing sends them.
"""

from __future__ import annotations

import datetime
import platform
import re
import sys
import traceback
from pathlib import Path

from . import __version__

FILE = "errors.txt"
MOST = 200 * 1024  # bytes of the file; the oldest lines go first

folder: Path | None = None  # where the file is; set by the server, none in the tests of one module

_PACKAGE = str(Path(__file__).parent.parent)


def lines_of(error: BaseException) -> list[str]:
    """The lines of an error, without the folders of this computer."""
    text = "".join(traceback.format_exception(error))
    return clean(text.splitlines())


def clean(lines: list[str]) -> list[str]:
    """The paths cut to what lies inside the program, and the user's folder taken out."""
    home = str(Path.home())
    out = []
    for line in lines[-60:]:
        line = str(line)[:500].replace(_PACKAGE, "")
        # An error that quotes a path doubles its backslashes.
        line = line.replace(home, "~").replace(home.replace("\\", "\\\\"), "~")
        out.append(re.sub(r"([Ff]ile \")[^\"]*[\\/](?=(beachmark3d|[^\\/\"]+\"))", r"\1", line))
    return out


def system() -> str:
    """The system by the name its user knows: Windows 11 still calls itself version 10."""
    if sys.platform == "win32":
        build = sys.getwindowsversion().build
        return f"Windows {11 if build >= 22000 else 10}, build {build}"
    return platform.platform()


def about() -> dict:
    return {"version": __version__, "system": system()}


def note(lines: list[str], pressed: list[str] | None = None, into: Path | None = None) -> None:
    """Add one entry to errors.txt. A file that cannot be written is left as it is."""
    into = into or folder
    if into is None:
        return
    info = about()
    head = f"--- {datetime.datetime.now():%Y-%m-%d %H:%M} {info['version']} {info['system']}"
    body = [head, *([f"pressed: {', '.join(pressed)}"] if pressed else []), *lines, ""]
    try:
        into.mkdir(parents=True, exist_ok=True)
        file = into / FILE
        old = file.read_bytes() if file.is_file() else b""
        whole = old + "\n".join(body).encode("utf-8", "replace")
        if len(whole) > MOST:
            whole = whole[-MOST:]
            whole = whole[whole.find(b"\n") + 1 :]
        file.write_bytes(whole)
    except OSError:
        pass
