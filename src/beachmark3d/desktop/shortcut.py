"""An entry in the Start menu or applications menu, and on the desktop."""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Mapping
from pathlib import Path

from . import choose, icon, state

NAME = "BeachMark3D"
ABOUT = "See what in a mechanism breaks first"


def command() -> list[str]:
    """What the entry starts: the installed program, or Python with no console."""
    exe = "BeachMark3D.exe" if sys.platform == "win32" else "BeachMark3D"
    installed = Path(sysconfig.get_path("scripts")) / exe
    if installed.is_file():
        return [str(installed)]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return [str(windowless if windowless.is_file() else python), "-m", "beachmark3d.desktop"]


def folders(on: str) -> dict[str, Path]:
    """Where the menu entry and the desktop one go."""
    if on == "windows":
        from .win32 import known_folder

        return {
            "menu": known_folder("A77F5D77-2E2B-44C3-A6A2-ABA601054A51"),
            "desktop": known_folder("B4BFCC3A-DB2C-424C-B029-7FE99A87C641"),
        }
    data = state.data_folder().parent
    asked = shutil.which("xdg-user-dir")
    desktop = ""
    if asked:
        desktop = subprocess.run([asked, "DESKTOP"], capture_output=True, text=True).stdout.strip()
    return {"menu": data / "applications", "desktop": Path(desktop or Path.home() / "Desktop")}


def _quoted(argument: str) -> str:
    """One argument of an Exec line, as the desktop entry format quotes it."""
    if argument and not any(c in " \t\n\"'\\><~|&;$*?#()`%" for c in argument):
        return argument
    for mark in ("\\", '"', "`", "$"):
        argument = argument.replace(mark, "\\" + mark)
    # The file's own escaping comes on top of the quoting, and % starts a field code.
    return '"' + argument.replace("\\", "\\\\").replace("%", "%%") + '"'


def desktop_entry(start: list[str], picture: Path) -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={NAME}",
            f"Comment={ABOUT}",
            f"Exec={' '.join(map(_quoted, start))} %f",
            f"Icon={picture}",
            "Terminal=false",
            "Categories=Engineering;Science;",
            "StartupWMClass=beachmark3d",
            "",
        ]
    )


def _files(on: str, where: Mapping[str, Path], desktop: bool) -> list[Path]:
    name = f"{NAME}.lnk" if on == "windows" else "beachmark3d.desktop"
    return [where[place] / name for place in ["menu", "desktop"][: 2 if desktop else 1]]


def install(
    on: str | None = None, where: Mapping[str, Path] | None = None, *, desktop: bool = False
) -> list[Path]:
    """Make the entries and say where they are."""
    on = on or choose.system()
    if on not in ("windows", "linux"):
        raise OSError(0, "shortcuts are made on Windows and Linux only")
    where = where or folders(on)
    start = command()
    picture = icon.write(state.data_folder(), "icon.ico" if on == "windows" else "icon.png")
    made = _files(on, where, desktop)
    for file in made:
        file.parent.mkdir(parents=True, exist_ok=True)
        if on == "windows":
            _link(file, start, picture)
        else:
            file.write_text(desktop_entry(start, picture), encoding="utf-8", newline="\n")
            file.chmod(0o755)  # a desktop runs only what may be run
    return made


def remove(on: str | None = None, where: Mapping[str, Path] | None = None) -> list[Path]:
    """Take away every entry there is."""
    on = on or choose.system()
    if on not in ("windows", "linux"):
        return []
    gone = [f for f in _files(on, where or folders(on), True) if f.is_file()]
    for file in gone:
        file.unlink()
    return gone


def _link(file: Path, start: list[str], picture: Path) -> None:
    """Write a .lnk. It carries the same id as the window, so that Windows takes them for
    one program on the taskbar."""
    from .win32 import com, create, ole32, query, release, set_string_property
    from .window import APP_ID

    ole32.CoInitializeEx(None, 2)
    link = create("00021401-0000-0000-C000-000000000046", "000214F9-0000-0000-C000-000000000046")
    text = (ctypes.c_wchar_p,)
    com(link, 20, start[0], types=text)
    com(link, 11, subprocess.list2cmdline(start[1:]), types=text)
    com(link, 7, ABOUT, types=text)
    com(link, 9, str(Path.home()), types=text)
    com(link, 17, str(picture), 0, types=(ctypes.c_wchar_p, ctypes.c_int))
    set_string_property(link, "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3", 5, APP_ID)
    saver = query(link, "0000010B-0000-0000-C000-000000000046")
    com(saver, 6, str(file), True, types=(ctypes.c_wchar_p, ctypes.c_int))
    release(saver)
    release(link)
