"""A second start goes to the first window, and what must last is kept in the data folder."""

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from beachmark3d.desktop import one
from beachmark3d.web import kept, server

DESIGN = Path(__file__).parent.parent / "examples" / "slider_crank" / "main.asm.txt"


@pytest.fixture
def running(tmp_path):
    served = server.make_server(settings=tmp_path)
    thread = threading.Thread(target=served.serve_forever, args=(0.05,))
    thread.start()
    yield served
    served.shutdown()
    served.server_close()
    thread.join()


def post(served, path, payload, headers):
    connection = HTTPConnection("127.0.0.1", served.server_address[1], timeout=30)
    connection.request("POST", path, json.dumps(payload).encode(), headers)
    response = connection.getresponse()
    answer = json.loads(response.read())
    connection.close()
    return response.status, answer


def test_a_second_start_hands_its_design_over(running, tmp_path):
    came = []
    running.word = one.announce(tmp_path, running.server_address[1], 1)
    assert not one.hand_over(tmp_path, DESIGN)  # no window yet: it starts its own
    running.forward = came.append
    assert one.hand_over(tmp_path, DESIGN)
    assert came == [True] and running.start["main"] == "main.asm.txt"
    assert one.hand_over(tmp_path, None) and came == [True, False]
    assert not one.hand_over(tmp_path, tmp_path / "gone.asm.txt")
    one.withdraw(tmp_path, "another window's")
    assert (tmp_path / one.FILE).is_file()
    one.withdraw(tmp_path, running.word)
    assert not (tmp_path / one.FILE).is_file() and not one.hand_over(tmp_path, None)


def test_the_word_is_not_the_key(running, tmp_path):
    running.word = one.announce(tmp_path, running.server_address[1], 1)
    running.forward = lambda design: None
    assert post(running, "/api/hand", {}, {one.HEADER: "wrong"})[0] == 403
    assert post(running, "/api/hand", {}, {"X-BeachMark-Key": running.key})[0] == 403
    assert post(running, "/api/samples", {}, {"X-BeachMark-Key": running.word})[0] == 403


def test_what_must_last_is_kept_with_the_key_only(running, tmp_path):
    key = {"X-BeachMark-Key": running.key}
    assert post(running, "/api/kept", {"name": "recent"}, {})[0] == 403
    value = {"at": 5, "list": [{"name": "Crank"}]}
    assert post(running, "/api/kept", {"name": "recent", "value": value}, key)[1]["kept"]
    assert post(running, "/api/kept", {"name": "recent"}, key)[1]["value"] == value
    assert not post(running, "/api/kept", {"name": "../window", "value": "x"}, key)[1]["kept"]
    assert post(running, "/api/kept", {"name": "layout", "value": '{"slim":true}'}, key)[1]["kept"]
    connection = HTTPConnection("127.0.0.1", running.server_address[1], timeout=30)
    connection.request("GET", "/early.js")
    script = connection.getresponse().read().decode()
    connection.close()
    assert 'localStorage.setItem("beachmark-layout", "{\\"slim\\":true}")' in script


def test_the_number_of_samples_is_there_on_another_port(tmp_path):
    # The page keeps it with its layout; early.js of a server on any port puts that back.
    layout = '{"samples":1500}'
    assert kept.put(tmp_path, "layout", layout)
    assert f'setItem("beachmark-layout", {json.dumps(layout)})' in kept.script(tmp_path)
