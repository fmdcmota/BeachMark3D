"""BeachMark3D as a program with a window of its own."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import shutil
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

from .. import _threads, crash  # noqa: F401  (_threads before numpy)
from ..api import InputError
from ..web.server import make_server
from . import choose, one, state


class Unavailable(Exception):
    """This way of showing the app does not work here, so the next one is tried."""


def open_app(design: str | Path | None = None, port: int = 0) -> None:
    """Serve the app and show it, until its window is closed."""
    data, temporary = state.usable_folder()
    if port == 0 and not temporary and one.hand_over(data, design):
        return  # the window that is open has it now
    with _serve_from(port, design, data) as server:
        failed: list[str] = []
        serving = threading.Thread(target=_serve, args=(server, failed), daemon=True)
        serving.start()
        server.word = one.announce(data, server.server_address[1], os.getpid())
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        try:
            with contextlib.suppress(KeyboardInterrupt):
                _show(address, failed, data, server)
        finally:
            one.withdraw(data, server.word)
            server.shutdown()
            serving.join(5)
            if temporary:
                shutil.rmtree(data, ignore_errors=True)


def _serve_from(port: int, design: str | Path | None, data: Path):
    """A server on the port of last time, if it is free. The list of recent designs belongs
    to the page's address, so it is lost with another port."""
    last = state.load(data).get("port")
    if type(last) is not int or not 1024 <= last <= 65535:
        last = None
    if port == 0 and last:
        with contextlib.suppress(OSError):
            return make_server(last, design, data)
    server = make_server(port, design, data)
    if port == 0 and last is None:
        state.save(data, {**state.load(data), "port": server.server_address[1]})
    return server


def _serve(server, failed: list[str]) -> None:
    try:
        server.serve_forever(poll_interval=0.2)
    except Exception as error:  # whatever it was, the window has to say so
        crash.note(crash.lines_of(error), ["the server"])
        failed.append(traceback.format_exc(limit=3))


def _show(address: str, failed: list[str], data: Path, server=None) -> None:
    ways = choose.ways(choose.system(), choose.find_webview2() is not None)
    why = choose.missing(ways)
    key = server.key if server else ""
    for way in ways:
        # A browser is handed a ticket that works once, because other accounts of the
        # computer may read the command line it is started with.
        entry = f"{address}#t={server.ticket()}" if server else address
        try:
            if way == "webview2":
                from .window import Window

                Window(address, data, failed, key, server).run()
            elif way == "gtk":
                from . import gtk

                gtk.run(entry)
            elif way == "tab":
                _tab(entry, why, f"{address}#k={key}" if server else address)
            else:
                _app_window(way, entry, why, data)
            return
        except Unavailable as reason:
            why = str(reason)
        except (OSError, AttributeError) as error:  # a function or a file that is not there
            if way == "tab":
                raise
            why = f"The window does not start ({error})."


def _app_window(way: str, address: str, why: str | None, data: Path) -> None:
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
        failure = choose.run_browser(browser, address, data, windows=way == "windows-edge")
    except OSError as error:
        raise Unavailable(f"{browser} does not start: {error.strerror}.") from error
    if failure:
        raise Unavailable(f"{browser} {failure}.")


def _tab(address: str, why: str | None, shown: str) -> None:
    if why:
        _say(f"{why} BeachMark3D opens in your web browser instead.")
    webbrowser.open(address)
    if sys.platform == "win32" and not _has_console():
        from .win32 import message

        # Without a console this box is the only way to stop the program.
        message("BeachMark3D is running in your web browser.\n\nPress OK to stop it.")
        return
    print(f"BeachMark3D is running at {shown}  (Ctrl+C to stop)", flush=True)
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
    parser.add_argument("design", nargs="?", help="an .asm.txt, .step, .stp or .beach file to open")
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
    except Exception as error:
        crash.note(crash.lines_of(error), ["starting"], into=state.data_folder())
        _report(traceback.format_exc(limit=5))
        return 1
    return 0


def _report(text: str) -> None:
    if _has_console():
        _say(text)
    elif sys.platform == "win32":
        from .win32 import message

        message(text, error=True)
