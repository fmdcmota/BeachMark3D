"""A test that says how far it is, stops when asked, and takes the clashes when they come."""

from __future__ import annotations

import tempfile
import threading
import time

import pytest

from beachmark3d import loadcase as loadcases
from beachmark3d.web import jobs, service

CLASHES = {"found": [], "untested": [{"part": "crank", "why": "open_mesh"}], "meshed": 0}


@pytest.fixture(autouse=True)
def _patient(monkeypatch):
    """No page asks after these tests, and a busy computer is slow."""
    monkeypatch.setattr(jobs, "UNHEARD", 600)


@pytest.fixture(scope="module")
def asked():
    folder = service.SAMPLES / "slider_crank"
    files, main = service.folder_files(folder / "main.asm.txt")
    loadcase = loadcases.read(folder / "loadcase.toml")
    return {"files": files, "main": main, "loadcase": loadcase, "samples": 100}


def answer(payload):
    got = service.handle("run", payload)
    assert got["ok"], got
    return got


@pytest.fixture(scope="module")
def plain(asked):
    return answer(asked | {"clashes": CLASHES})


def test_saying_how_far_it_is_changes_nothing(asked, plain, monkeypatch):
    heard = []
    tell = jobs.Job.tell

    def spy(job, share, words):
        tell(job, share, words)
        heard.append((job.share, words))

    monkeypatch.setattr(jobs.Job, "tell", spy)
    assert answer(asked | {"clashes": CLASHES, "job": "a"}) == plain
    shares = [share for share, _ in heard if share is not None]
    assert shares == sorted(shares) and shares[-1] == 1
    assert {"Loads through the cycle", "Checking each joint", "Trying changes"} <= {
        words for _, words in heard
    }
    assert jobs.known("a") is None


def test_clashes_that_come_late_give_the_same_answer(asked, plain):
    out = {}
    run = threading.Thread(
        target=lambda: out.update(answer(asked | {"job": "b", "clashes_later": True}))
    )
    run.start()
    words = ""
    while run.is_alive() and words != "Looking for parts that hit each other":
        time.sleep(0.05)
        words = service.handle("progress", {"job": "b"})["words"]
    assert run.is_alive()
    service.handle("clashes", {"job": "b", "clashes": CLASHES})
    run.join(30)
    assert out == plain


def test_a_stopped_test_leaves_nothing_behind(asked, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    threads = threading.active_count()
    out, other = {}, {}
    run = threading.Thread(
        target=lambda: out.update(
            service.handle("run", asked | {"job": "c", "clashes_later": True})
        )
    )
    # Another window's test, under its own name, runs on.
    second = threading.Thread(target=lambda: other.update(answer(asked | {"job": "d"})))
    run.start()
    second.start()
    time.sleep(0.2)
    service.handle("stop", {"job": "c"})
    run.join(120)
    second.join(300)
    assert out == {"ok": False, "stopped": True, "error": "the test was stopped", "problems": []}
    assert other["ok"]
    assert jobs.known("c") is None
    assert threading.active_count() == threads
    assert not list(tmp_path.iterdir())


def test_a_stop_that_arrives_first_still_stops(asked):
    service.handle("stop", {"job": "e"})
    assert service.handle("run", asked | {"job": "e"})["stopped"]


def test_a_test_that_nobody_asks_about_is_given_up(asked, monkeypatch):
    monkeypatch.setattr(jobs, "UNHEARD", -1)
    assert service.handle("run", asked | {"job": "f"})["stopped"]
