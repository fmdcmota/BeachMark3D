"""What the page must not forget, kept in the data folder.

The page's own storage belongs to its address, so it is lost when the port changes. Only the
names below are kept: the designs opened lately, the layout, the commands used lately, your
own keys and quick toolbar, and whether the tour was offered.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# name -> the key of the page's storage that early.js fills before the page starts
STORAGE = {
    "recent": None,
    "layout": "beachmark-layout",
    "used": "beachmark-used",
    "parts": "beachmark-parts",
    "materials": None,
    "printer": None,
    "keys": "beachmark-keys",
    "quick": "beachmark-quick",
    "tour": "beachmark-tour",
    "units": "beachmark-units",
}
MOST_SMALL = 64 * 1024  # characters; the layout and the commands used are far smaller


def get(folder: Path, name: str) -> object:
    """What was kept, or None."""
    try:
        return json.loads((folder / f"kept-{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def put(folder: Path, name: str, value: object) -> bool:
    if STORAGE[name] and not (isinstance(value, str) and len(value) <= MOST_SMALL):
        return False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        new = folder / f"kept-{name}.{os.getpid()}.tmp"
        new.write_text(json.dumps(value), encoding="utf-8")
        new.replace(folder / f"kept-{name}.json")
    except OSError:
        return False
    return True


def script(folder: Path) -> str:
    """Puts back into the page's storage what was kept of it, before the page reads it."""
    lines = []
    for name, key in STORAGE.items():
        value = get(folder, name) if key else None
        if isinstance(value, str):
            lines.append(f"try {{ localStorage.setItem({json.dumps(key)}, {json.dumps(value)}); }}")
            lines.append("catch {}\n")
    return "".join(lines)
