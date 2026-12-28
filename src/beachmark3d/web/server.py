"""Serves the app to this computer only."""

from __future__ import annotations

import hmac
import json
import secrets
import sys
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .. import crash, project
from ..api import InputError
from . import kept, opening, service

STATIC = Path(__file__).parent / "static"
MOST_BODY = 64 * 1024 * 1024
SHORT_BODY = 65536  # taken in even when the request is refused
_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".LICENSE": "text/plain; charset=utf-8",
}
_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' blob: data:",
        "connect-src 'self' blob: data:",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


class _Handler(BaseHTTPRequestHandler):
    server_version = "BeachMark3D"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 60
    unread = 0  # length of the body that came with the request, until it is read

    def log_message(self, format, *args):  # the base class names the argument
        pass

    def end_headers(self):
        self.send_header("Content-Security-Policy", _POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def _send(self, status: int, kind: str, body: bytes, cache: str = "no-cache") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _answer(self, status: int, result: dict) -> None:
        body = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
        self._send(status, "application/json", body, "no-store")

    def _refuse(self, status: int, why: str) -> None:
        # Whatever was sent with the request is not used, so the connection cannot go on. A short
        # one is taken in all the same: Windows drops the answer when it is closed unread.
        self.close_connection = True
        if 0 < self.unread <= SHORT_BODY:
            self.rfile.read(self.unread)
        self._answer(status, {"ok": False, "error": why, "problems": []})

    def _hosts(self) -> list[str]:
        """The names this server goes by. A browser leaves out port 80."""
        port = self.server.server_address[1]
        ends = [f":{port}", ""] if port == 80 else [f":{port}"]
        return [host + end for host in ("127.0.0.1", "localhost") for end in ends]

    def _ours(self) -> bool:
        """Whether the request names this server, which stops another site's page using a
        name of its own that points here."""
        if self.headers.get("Host", "").lower() in self._hosts():
            return True
        self._refuse(403, "this app only answers on 127.0.0.1 and localhost")
        return False

    def _hand(self, payload: object) -> None:
        given = self.headers.get("X-BeachMark-Hand", "").encode("latin-1", "replace")
        word = self.server.word
        if not word or not hmac.compare_digest(given, word.encode()):
            self._refuse(403, "this is for another start of BeachMark3D")
            return
        forward = self.server.forward
        if forward is None:
            self._refuse(409, "there is no window to bring forward")
            return
        design = payload.get("design") if isinstance(payload, dict) else None
        if design:
            try:
                opened = opening.start(Path(str(design)))
            except (InputError, OSError) as error:
                self._refuse(400, str(error))
                return
            self.server.start = opened
        forward(bool(design))
        self._answer(200, {"ok": True})

    def _kept(self, payload: object) -> None:
        """Read, or with "value" write, one of the things that must last."""
        folder = self.server.settings
        name = payload.get("name") if isinstance(payload, dict) else None
        if folder is None or not isinstance(name, str) or name not in kept.STORAGE:
            self._answer(200, {"ok": True, "kept": False})
        elif "value" in payload:
            self._answer(200, {"ok": True, "kept": kept.put(folder, name, payload["value"])})
        else:
            self._answer(200, {"ok": True, "kept": True, "value": kept.get(folder, name)})

    def do_GET(self):
        if not self._ours():
            return
        path = unquote(urlsplit(self.path).path)
        file = _checks_doc() if path == "/help/checks.md" else _static(path)
        if file is None:
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        body = file.read_bytes()
        if file.name == "early.js" and self.server.settings:
            put_back = kept.script(self.server.settings).encode()
            body = _theme_script(self.server.settings) + put_back + body
        self._send(200, _TYPES.get(file.suffix, "application/octet-stream"), body)

    do_HEAD = do_GET

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        self.unread = int(length) if length.isdecimal() else 0
        if not self._ours():
            return
        origin = self.headers.get("Origin")
        if origin and origin not in [f"http://{host}" for host in self._hosts()]:
            self._refuse(403, "requests from other sites are not answered")
            return
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            self._refuse(404, "there is nothing here")
            return
        if not length.isdecimal():
            self._refuse(411, "the request does not say how long it is")
            return
        if int(length) > MOST_BODY:
            self._refuse(413, "the files are too large; the most is 64 MB")
            return
        try:
            self.unread = 0
            payload = json.loads(self.rfile.read(int(length)) or b"{}")
        except (ValueError, RecursionError):
            self._refuse(400, "the request is not JSON")
            return
        action = path.removeprefix("/api/")
        if action == "hand":  # a second start, which knows the word in place of the key
            self._hand(payload)
            return
        if action == "enter":
            if self.server.redeem(payload.get("ticket") if isinstance(payload, dict) else None):
                self._answer(200, {"ok": True, "key": self.server.key})
            else:
                self._refuse(403, "this address was already used")
            return
        given = self.headers.get("X-BeachMark-Key", "").encode("latin-1", "replace")
        if not hmac.compare_digest(given, self.server.key.encode()):
            self._refuse(403, "open the app from the address that 'beachmark ui' prints")
            return
        if action == "theme":
            self.server.keep_theme(payload.get("chosen") if isinstance(payload, dict) else None)
            self._answer(200, {"ok": True})
        elif action == "kept":
            self._kept(payload)
        elif action == "recovery":
            self._answer(200, {"ok": True, **project.recovery(self.server.settings, payload)})
        elif action == "fault":
            self._answer(200, {"ok": True, **_fault(payload)})
        elif action == "start":
            self._answer(200, {"ok": True, **self.server.start})
        else:
            self._answer(200, service.handle(action, payload))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # The page asks for all its files at once. With the usual 5, a busy computer drops some.
    request_queue_size = 64
    # Windows would let two programs share a port, and either might get the calls.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port: int, start: dict, settings: Path | None):
        super().__init__(("127.0.0.1", port), _Handler)
        self.start, self.settings = start, settings
        # Asked of every call, so that no other program or account reads the design.
        self.key = secrets.token_urlsafe(16)
        self._tickets: set[str] = set()
        # Set by the program's own window: what a second start must say, and what then happens.
        self.word = ""
        self.forward: Callable[[bool], None] | None = None

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        if not isinstance(error, ConnectionError | TimeoutError):  # a page that was closed
            crash.note(crash.lines_of(error), ["a request"])
            super().handle_error(request, client_address)

    def ticket(self) -> str:
        """A word that gets the key, once."""
        ticket = secrets.token_urlsafe(16)
        self._tickets.add(ticket)
        return ticket

    def redeem(self, ticket: object) -> bool:
        try:
            self._tickets.remove(ticket)
        except (KeyError, TypeError):
            return False
        return True

    def keep_theme(self, chosen: object) -> None:
        from ..desktop import state

        if self.settings and chosen in state.THEMES:
            state.save(self.settings, {**state.load(self.settings), "chosen": chosen})


def _fault(payload: object) -> dict:
    """Write down an error of the page, and say what this program is."""
    given = payload if isinstance(payload, dict) else {}
    lines, pressed = (
        [str(x) for x in given.get(k, [])][:60] if isinstance(given.get(k), list) else []
        for k in ("lines", "pressed")
    )
    if lines:
        crash.note(crash.clean(lines), [p[:80] for p in pressed[-8:]])
    return crash.about()


def _theme_script(settings: Path) -> bytes:
    """Puts back the theme chosen last time. The page's own memory belongs to its address,
    and the port may differ from run to run."""
    from ..desktop import state

    chosen = state.load(settings).get("chosen")
    if chosen is None:
        return b""
    change = 'removeItem("beachmark-theme")'
    if chosen != "system":
        change = f'setItem("beachmark-theme", "{chosen}")'
    return f"try {{ localStorage.{change}; }} catch {{}}\n".encode()


def _checks_doc() -> Path | None:
    """The reference of the checks, which the help shows: the copy that building the package
    put beside the data, else the one of the source folder."""
    package = STATIC.parents[1]
    copies = [package / "data" / "CHECKS.md", package.parents[1] / "docs" / "CHECKS.md"]
    return next((file for file in copies if file.is_file()), None)


def _static(path: str) -> Path | None:
    """The file of the app that a URL path names. Nothing outside it, and no listings."""
    if "\\" in path or "\0" in path or ":" in path:
        return None
    root = STATIC.resolve()
    try:
        file = (root / (path.lstrip("/") or "index.html")).resolve()
        return file if file.is_relative_to(root) and file.is_file() else None
    except (OSError, ValueError):
        return None


def make_server(
    port: int = 0, design: str | Path | None = None, settings: Path | None = None
) -> _Server:
    """A server on 127.0.0.1, not yet serving. `design` is what the app opens first, and
    `settings` the folder where the chosen theme is kept."""
    crash.folder = settings
    start = {"files": {}, "main": None}
    if design is not None:
        start = opening.start(Path(design))
    return _Server(port, start, settings)


def serve(
    port: int = 0,
    open_browser: bool = True,
    design: str | Path | None = None,
    settings: Path | None = None,
) -> None:
    """Run the app until Ctrl+C."""
    with make_server(port, design, settings) as server:
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"BeachMark3D is running at {address}#k={server.key}  (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(f"{address}#t={server.ticket()}")
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            sys.stdout.write("\n")
