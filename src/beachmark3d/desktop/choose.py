"""What this computer can show the app with."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

_CLIENT = r"Microsoft\EdgeUpdate\ClientState\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
RUNTIME_KEYS = [
    ("HKLM", rf"SOFTWARE\WOW6432Node\{_CLIENT}"),
    ("HKCU", rf"SOFTWARE\{_CLIENT}"),
    ("HKLM", rf"SOFTWARE\{_CLIENT}"),  # 32-bit Windows
]
_WINDOWS_BROWSERS = [
    r"Microsoft\Edge\Application\msedge.exe",
    r"Google\Chrome\Application\chrome.exe",
]
_LINUX_BROWSERS = [
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
    "microsoft-edge",
]


def system() -> str:
    """windows, wsl, linux or other."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "wsl" if "microsoft" in platform.release().lower() else "linux"
    return "other"


def ways(on: str, webview2: bool, env: Mapping[str, str] = os.environ) -> list[str]:
    """The ways of showing the app to try, best first. The last one always works."""
    if on == "windows":
        found = ["webview2"] if webview2 else []
        found.append("browser")
    elif on == "wsl":
        found = ["windows-edge"]
    elif on == "linux" and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        found = ["gtk", "browser"]
    else:
        found = []
    return [*found, "tab"]


def missing(found: list[str]) -> str | None:
    """Why the best window is already ruled out, if it is."""
    return "WebView2 is not installed." if found[0] == "browser" else None


def _registry(hive: str, key: str) -> str | None:
    import winreg

    root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(root, key) as opened:
            return winreg.QueryValueEx(opened, "EBWebView")[0]
    except OSError:
        return None


def find_webview2(
    read: Callable[[str, str], str | None] | None = None, built_for: str | None = None
) -> Path | None:
    """The library of the installed WebView2 runtime, made for this Python."""
    if read is None:
        if sys.platform != "win32":
            return None
        read = _registry
    # The interpreter's build, not the processor: an x64 Python also runs on ARM.
    arch = {"win-amd64": "x64", "win-arm64": "arm64"}.get(built_for or sysconfig.get_platform())
    for hive, key in RUNTIME_KEYS:
        folder = read(hive, key)
        if folder:
            dll = Path(folder) / "EBWebView" / (arch or "x86") / "EmbeddedBrowserWebView.dll"
            if dll.is_file():
                return dll
    return None


def find_browser(
    on: str,
    env: Mapping[str, str] = os.environ,
    which: Callable[[str], str | None] = shutil.which,
    mounted: str = "/mnt/c",
) -> str | None:
    """An installed Edge, Chrome or Chromium. In WSL the one of Windows."""
    if on == "windows":
        roots = [env.get(n) for n in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        places = [Path(root) / exe for exe in _WINDOWS_BROWSERS for root in roots if root]
    elif on == "wsl":
        roots = ["Program Files (x86)", "Program Files"]
        places = [Path(mounted, r, *_WINDOWS_BROWSERS[0].split("\\")) for r in roots]
    else:
        return next((found for name in _LINUX_BROWSERS if (found := which(name))), None)
    return next((str(place) for place in places if place.is_file()), None)


def browser_command(browser: str, address: str, profile: str) -> list[str]:
    return [
        browser,
        f"--app={address}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",  # so that closing the window ends it
        "--window-size=1360,860",
    ]


def run_browser(browser: str, address: str, data: Path, *, windows: bool = False) -> None:
    """Show the app in `browser` and wait until that window is closed."""
    with _slot(data) as name:
        profile = rf"{_windows_data()}\{name}" if windows else str(data / name)
        command = browser_command(browser, address, profile)
        subprocess.run(command, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _windows_data() -> str:
    """The data folder as Windows names it, asked from WSL."""
    found = subprocess.run(
        ["cmd.exe", "/d", "/c", "echo %LOCALAPPDATA%"],
        capture_output=True,
        text=True,
        errors="replace",
        cwd="/mnt/c",
        check=True,
    )
    return found.stdout.strip() + r"\BeachMark3D"


@contextmanager
def _slot(data: Path) -> Iterator[str]:
    """A browser profile that no other running copy uses. A second browser with the same
    one would hand its window to the first and end at once."""
    data.mkdir(parents=True, exist_ok=True)
    for number in range(1, 100):
        name = f"browser-{number}"
        with open(data / f"{name}.lock", "w") as lock:
            try:
                _lock(lock.fileno())
            except OSError:
                continue
            yield name
            return
    raise OSError(0, "too many copies are running")


def _lock(file: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
