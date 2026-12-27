"""BeachMark3D as a program with a window of its own."""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

from ..api import InputError
from ..web.server import make_server
from . import choose, state


class Unavailable(Exception):
    """This way of showing the app does not work here, so the next one is tried."""


def open_app(design: str | Path | None = None, port: int = 0) -> None:
    """Serve the app and show it, until its window is closed."""
    with make_server(port, design) as server:
        failed: list[str] = []
        serving = threading.Thread(target=_serve, args=(server, failed), daemon=True)
        serving.start()
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        try:
            with contextlib.suppress(KeyboardInterrupt):
                _show(address, failed)
        finally:
            server.shutdown()
            serving.join(5)


def _serve(server, failed: list[str]) -> None:
    try:
        server.serve_forever(poll_interval=0.2)
    except Exception:  # whatever it was, the window has to say so
        failed.append(traceback.format_exc(limit=3))


def _show(address: str, failed: list[str]) -> None:
    ways = choose.ways(choose.system(), choose.find_webview2() is not None)
    why = choose.missing(ways)
    for way in ways:
        try:
            if way == "webview2":
                from .window import Window

                Window(address, state.data_folder(), failed).run()
            elif way == "gtk":
                from . import gtk

                gtk.run(address)
            elif way == "tab":
                _tab(address, why)
            else:
                _app_window(way, address, why)
            return
        except Unavailable as reason:
            why = str(reason)


def _app_window(way: str, address: str, why: str | None) -> None:
    """A window of an installed Edge or Chrome, with no tabs and no address bar."""
    browser = choose.find_browser("wsl" if way == "windows-edge" else choose.system())
    if browser is None:
        raise Unavailable(why or "No Edge, Chrome or Chromium is installed.")
    if why:
        _say(f"{why} BeachMark3D opens in a {Path(browser).stem} window instead.")
    if way == "windows-edge":
        # localhost is what Windows forwards to Linux.
        address = address.replace("127.0.0.1", "localhost")
    try:
        choose.run_browser(browser, address, state.data_folder(), windows=way == "windows-edge")
    except OSError as error:
        raise Unavailable(f"{browser} does not start: {error.strerror}.") from error


def _tab(address: str, why: str | None) -> None:
    if why:
        _say(f"{why} BeachMark3D opens in your web browser instead.")
    webbrowser.open(address)
    if sys.platform == "win32" and not _has_console():
        from .win32 import message

        # Without a console this box is the only way to stop the program.
        message(f"BeachMark3D is running at {address}\n\nPress OK to stop it.")
        return
    print(f"BeachMark3D is running at {address}  (Ctrl+C to stop)", flush=True)
    threading.Event().wait()


def _say(text: str) -> None:
    print(f"beachmark: {text}", file=sys.stderr, flush=True)


def _has_console() -> bool:
    return not isinstance(sys.stderr, io.StringIO)


def main(argv: list[str] | None = None) -> int:
    """Start without a console, so that everything that goes wrong is shown in a box."""
    said = io.StringIO()
    if sys.stdout is None:
        sys.stdout = said
    if sys.stderr is None:
        sys.stderr = said
    parser = argparse.ArgumentParser(prog="BeachMark3D")
    parser.add_argument("design", nargs="?", help="a .asm.txt file to open straight away")
    parser.add_argument("--port", type=int, default=0, help="default: any free port")
    try:
        args = parser.parse_args(argv)
        open_app(args.design, args.port)
    except SystemExit as stopped:
        if stopped.code:
            _report(said.getvalue())
        return int(stopped.code or 0)
    except InputError as error:
        _report(str(error))
        return 2
    except Exception:
        _report(traceback.format_exc(limit=5))
        return 1
    return 0


def _report(text: str) -> None:
    if _has_console():
        _say(text)
    elif sys.platform == "win32":
        from .win32 import message

        message(text, error=True)
