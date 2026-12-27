"""What the program remembers between runs: where its window was, and the theme."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

FIRST = (1360, 860)
LEAST = (960, 620)
Rect = tuple[int, int, int, int]  # left, top, right, bottom


def data_folder(env: Mapping[str, str] = os.environ) -> Path:
    if env.get("BEACHMARK3D_HOME"):
        return Path(env["BEACHMARK3D_HOME"])
    if sys.platform == "win32":
        base = env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    else:
        base = env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "BeachMark3D"


def usable_folder(env: Mapping[str, str] = os.environ) -> tuple[Path, bool]:
    """The data folder, or a temporary one if nothing can be written there; and whether it
    is temporary."""
    folder = data_folder(env)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return folder, False
    except OSError:
        return Path(tempfile.mkdtemp(prefix="beachmark3d-")), True


THEMES = ("light", "dark", "system")


def load(folder: Path) -> dict:
    try:
        saved = json.loads((folder / "window.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    if saved.get("chosen") not in THEMES:
        saved.pop("chosen", None)
    return saved


def save(folder: Path, saved: dict) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        new = folder / f"window.{os.getpid()}.tmp"
        new.write_text(json.dumps(saved), encoding="utf-8")
        new.replace(folder / "window.json")
    except OSError:
        pass  # forgetting the window's place is no reason to fail


def place(saved: dict, screens: list[Rect], scale: float) -> Rect:
    """Where the window goes. `screens` are the work areas, the main one first, and
    `scale` is that of the main one."""
    rect = saved.get("rect")
    if isinstance(rect, list) and len(rect) == 4 and all(type(x) is int for x in rect):
        left, top, right, bottom = rect
        # Enough of the title bar must be on a screen to take hold of it.
        for x0, y0, x1, y1 in screens:
            seen = min(right, x1) - max(left, x0)
            if seen >= 100 and y0 - 10 <= top < y1 - 30 and right > left and bottom > top:
                # A snapped window reaches a few pixels past the screen, by its frame.
                left, right = _inside(left, right, x0 - 10, x1 + 10)
                top, bottom = _inside(top, bottom, y0 - 10, y1 + 10)
                return left, top, right, bottom
    x0, y0, x1, y1 = screens[0]
    width = min(round(FIRST[0] * scale), x1 - x0)
    height = min(round(FIRST[1] * scale), y1 - y0)
    left, top = x0 + (x1 - x0 - width) // 2, y0 + (y1 - y0 - height) // 2
    return left, top, left + width, top + height


def _inside(start: int, end: int, low: int, high: int) -> tuple[int, int]:
    """The stretch from `start` to `end`, cut and moved to lie between `low` and `high`."""
    length = min(end - start, high - low)
    start = min(max(start, low), high - length)
    return start, start + length


def least(scale: float, work: Rect) -> tuple[int, int]:
    """The smallest the window may be made: never more than the screen has room for."""
    x0, y0, x1, y1 = work
    return min(round(LEAST[0] * scale), x1 - x0), min(round(LEAST[1] * scale), y1 - y0)
