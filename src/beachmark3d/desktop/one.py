"""One window: a second start hands its design to the first and ends.

The first window writes running.json into the data folder: its port, and a word that lets the
holder do one thing only, which is to bring the window forward with a design. The word is not
the key of the server, and the folder is the user's own.
"""

from __future__ import annotations

import json
import secrets
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path

FILE = "running.json"
HEADER = "X-BeachMark-Hand"


def announce(data: Path, port: int, pid: int) -> str:
    """Say where this program listens, and give the word that it will ask for."""
    word = secrets.token_urlsafe(16)
    try:
        said = json.dumps({"port": port, "word": word, "pid": pid})
        (data / FILE).write_text(said, encoding="utf-8")
    except OSError:
        pass  # a second start then opens its own window
    return word


def withdraw(data: Path, word: str) -> None:
    """Take the note back, unless a later window has written its own."""
    try:
        if json.loads((data / FILE).read_text(encoding="utf-8")).get("word") == word:
            (data / FILE).unlink()
    except (OSError, ValueError, AttributeError):
        pass


def hand_over(data: Path, design: str | Path | None) -> bool:
    """Whether a window that is already open took this start."""
    try:
        told = json.loads((data / FILE).read_text(encoding="utf-8"))
        port, word, pid = int(told["port"]), str(told["word"]), int(told["pid"])
        if sys.platform == "win32":
            import ctypes

            # Only the program that was just started may let another come to the front.
            ctypes.windll.user32.AllowSetForegroundWindow(pid)
        path = None if design is None else str(Path(design).resolve())
        connection = HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            body = json.dumps({"design": path}).encode()
            connection.request("POST", "/api/hand", body, {HEADER: word})
            response = connection.getresponse()
            answer = json.loads(response.read())
            return response.status == 200 and answer.get("ok") is True
        finally:
            connection.close()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, HTTPException):
        return False
