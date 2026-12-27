"""Serves the app to this computer only."""

from __future__ import annotations

import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import service

STATIC = Path(__file__).parent / "static"
MOST_BODY = 64 * 1024 * 1024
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
        # Whatever was sent with the request is not read, so the connection cannot go on.
        self.close_connection = True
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

    def do_GET(self):
        if not self._ours():
            return
        file = _static(unquote(urlsplit(self.path).path))
        if file is None:
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        self._send(200, _TYPES.get(file.suffix, "application/octet-stream"), file.read_bytes())

    do_HEAD = do_GET

    def do_POST(self):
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
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal():
            self._refuse(411, "the request does not say how long it is")
            return
        if int(length) > MOST_BODY:
            self._refuse(413, "the files are too large; the most is 64 MB")
            return
        try:
            payload = json.loads(self.rfile.read(int(length)) or b"{}")
        except (ValueError, RecursionError):
            self._refuse(400, "the request is not JSON")
            return
        action = path.removeprefix("/api/")
        if action == "start":
            self._answer(200, {"ok": True, **self.server.start})
        else:
            self._answer(200, service.handle(action, payload))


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


def make_server(port: int = 0, design: str | Path | None = None) -> ThreadingHTTPServer:
    """A server on 127.0.0.1, not yet serving. `design` is what the app opens first."""
    start = {"files": {}, "main": None}
    if design is not None:
        start["files"], start["main"] = service.folder_files(Path(design))
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    server.daemon_threads = True
    server.start = start
    return server


def serve(port: int = 0, open_browser: bool = True, design: str | Path | None = None) -> None:
    """Run the app until Ctrl+C."""
    with make_server(port, design) as server:
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"BeachMark3D is running at {address}  (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(address)
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            sys.stdout.write("\n")
