"""The local server of the app."""

import json
import socket
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from beachmark3d.cli import main
from beachmark3d.web import server

FOLDER = Path(__file__).parent.parent / "examples" / "slider_crank"


KEYS = {}  # port -> the key its server asks for


@pytest.fixture(scope="module")
def port():
    running = server.make_server(design=FOLDER / "main.asm.txt")
    assert running.server_address[0] == "127.0.0.1"
    thread = threading.Thread(target=running.serve_forever, args=(0.05,))
    thread.start()
    KEYS[running.server_address[1]] = running.key
    yield running.server_address[1]
    running.shutdown()
    running.server_close()
    thread.join()


def call(port: int, method: str, path: str, body: bytes | None = None, **headers):
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def post(port: int, action: str, payload: dict, **headers):
    headers = {"X_BeachMark_Key": KEYS.get(port, ""), **headers}
    response, data = call(port, "POST", f"/api/{action}", json.dumps(payload).encode(), **headers)
    return response, json.loads(data)


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/style.css", "text/css"),
        ("/theme.js", "text/javascript"),
        ("/vendor/manifold.wasm", "application/wasm"),
    ],
)
def test_static_files(port, path, kind):
    response, data = call(port, "GET", path)
    assert response.status == 200 and response.headers["Content-Type"].startswith(kind)
    assert data == (server.STATIC / path[1:]).read_bytes()
    policy = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy and "'wasm-unsafe-eval'" in policy


@pytest.mark.parametrize(
    "path",
    ["/vendor", "/vendor/", "/../service.py", "/%2e%2e/service.py", "/..%5cservice.py", "/none.js"],
)
def test_nothing_outside_and_no_listings(port, path):
    assert call(port, "GET", path)[0].status == 404


def test_api(port):
    response, result = post(port, "samples", {}, Origin=f"http://127.0.0.1:{port}")
    assert response.status == 200 and result["ok"] and len(result["samples"]) == 6
    assert response.headers["Cache-Control"] == "no-store"


def test_the_design_on_the_command_line(port):
    result = post(port, "start", {})[1]
    assert result["main"] == "main.asm.txt" and "loadcase.toml" in result["files"]


@pytest.mark.parametrize(
    "headers",
    [{"Host": "example.com"}, {"Origin": "http://example.com"}, {"Origin": "null"}],
)
def test_other_sites_are_refused(port, headers):
    response, result = post(port, "samples", {}, **headers)
    assert response.status == 403 and not result["ok"]


def test_wrong_host_gets_no_files(port):
    assert call(port, "GET", "/style.css", Host=f"evil.test:{port}")[0].status == 403


def test_bodies_over_the_limit_and_bad_json(port):
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    connection.putrequest("POST", "/api/open")
    connection.putheader("Content-Length", str(server.MOST_BODY + 1))
    connection.endheaders()
    assert connection.getresponse().status == 413
    connection.close()
    assert call(port, "POST", "/api/open", b"{")[0].status == 400


def test_ui_command_with_a_missing_design(tmp_path, capsys):
    assert main(["ui", str(tmp_path / "none.asm.txt"), "--no-browser"]) == 2
    assert "there is no file" in capsys.readouterr().err


@pytest.mark.parametrize("key", ["", "wrong", "\u00e9"])
def test_the_design_is_given_to_those_with_the_key_only(port, key):
    response, answer = post(port, "start", {}, X_BeachMark_Key=key)
    assert response.status == 403 and "files" not in answer


def test_a_ticket_gets_the_key_once_and_the_theme_is_kept(tmp_path):
    running = server.make_server(settings=tmp_path)
    threading.Thread(target=running.serve_forever, args=(0.05,), daemon=True).start()
    at = running.server_address[1]
    try:
        ticket = running.ticket()
        first = post(at, "enter", {"ticket": ticket})[1]
        assert first == {"ok": True, "key": running.key}
        for given in ({"ticket": ticket}, {"ticket": []}, {}):
            assert post(at, "enter", given)[0].status == 403
        assert b"localStorage.setItem" not in call(at, "GET", "/early.js")[1].split(b"(() =>")[0]
        KEYS[at] = running.key
        assert post(at, "theme", {"chosen": "dark"})[0].status == 200
        post(at, "theme", {"chosen": "); alert(1"})
        assert b'setItem("beachmark-theme", "dark")' in call(at, "GET", "/early.js")[1]
    finally:
        running.shutdown()
        running.server_close()


def test_a_page_that_asks_for_many_files_at_once_gets_them_all():
    with server.make_server() as running:
        address = running.server_address
        # Nobody answers yet, as on a busy computer.
        waiting = [socket.create_connection(address, 5) for _ in range(40)]
        threading.Thread(target=running.serve_forever, args=(0.05,), daemon=True).start()
        try:
            for call in waiting:
                host = f"127.0.0.1:{address[1]}"
                call.sendall(f"GET /style.css HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
            assert all(b" 200 OK" in call.recv(100) for call in waiting)
        finally:
            for call in waiting:
                call.close()
            running.shutdown()
