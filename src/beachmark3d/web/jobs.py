"""The tests under way: how far each is, and the word to stop it.

The page names each test with a random word, so that two windows stay apart.
"""

from __future__ import annotations

import threading
import time

UNHEARD = 10.0  # s without a question after which the window is taken to be closed
_KEPT = 64  # names kept, for a stop or a finding that comes before its test
_jobs: dict[str, Job] = {}
_lock = threading.Lock()


class Stopped(Exception):
    """The test is not wanted any more."""


class Job:
    def __init__(self):
        self.share: float | None = 0.0
        self.words = ""
        self.stopped = False
        self.heard = time.monotonic()
        self._clashes: dict | None = None
        self._found = threading.Event()

    def tell(self, share: float | None, words: str) -> None:
        """Note how far the test is, 0 to 1, or None where that cannot be said."""
        if self.stopped or time.monotonic() - self.heard > UNHEARD:
            raise Stopped
        if share is not None:
            share = max(share, self.share or 0.0)  # a second round does not take it back
        self.share, self.words = share, words

    def ask(self) -> dict:
        self.heard = time.monotonic()
        return {"share": self.share, "words": self.words}

    def found(self, clashes: dict | None) -> None:
        self._clashes = clashes
        self._found.set()

    def clashes(self) -> dict | None:
        """What the page's search for parts that hit each other found, when it has."""
        while not self._found.wait(0.1):
            self.tell(None, "Looking for parts that hit each other")
        return self._clashes


def job(name: str) -> Job:
    """The job of that name, made if there is none."""
    with _lock:
        if name not in _jobs:
            while len(_jobs) >= _KEPT:
                del _jobs[next(iter(_jobs))]
            _jobs[name] = Job()
        return _jobs[name]


def known(name: str) -> Job | None:
    return _jobs.get(name)


def done(name: str) -> None:
    with _lock:
        _jobs.pop(name, None)
