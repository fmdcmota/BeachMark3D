"""One project in one file: `name.beach`, a zip of the design and of what was done with it.

    project.json        the setup, the sizes, the views, the notes and which tests there are
    files/...           the design files
    tests/N.json        test N: its setup and its results
    meshes/N.bin        an STL that takes the place of a drawing, as 32-bit floats

A project may come from somebody else, so it is read as untrusted: the sizes are capped, no name
leaves the design, nothing is written to disk, and the report of a stored test is built again
from the tags and attributes that a report uses.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import io
import json
import os
import re
import time
import zipfile
import zlib
from html import escape
from html.parser import HTMLParser
from pathlib import Path

FORMAT = 1
MOST_FILE = 40 * 1024 * 1024  # bytes of the zip
MOST_OPEN = 160 * 1024 * 1024  # bytes of everything in it, unpacked
MOST_ENTRIES = 700
MOST_TESTS = 10


class ProjectError(ValueError):
    """The file is not a project that can be read."""


def pack(project: dict, files: dict[str, str]) -> bytes:
    """The bytes of a project file. `project` is what project.js gathers."""
    project = dict(project)
    tests = list(project.pop("tests", []))[-MOST_TESTS:]
    meshes = project.pop("meshes", {}) or {}
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(f"files/{name}", text.encode("utf-8"))
        for i, test in enumerate(tests, 1):
            archive.writestr(f"tests/{i}.json", _dumps(test))
        kept = []
        for i, (name, mesh) in enumerate(meshes.items(), 1):
            archive.writestr(f"meshes/{i}.bin", base64.b64decode(mesh["data"]))
            kept.append({"name": name, "key": str(mesh.get("key", ""))})
        head = {**project, "format": FORMAT, "meshes": kept, "tests": len(tests)}
        archive.writestr("project.json", _dumps(head))
    data = held.getvalue()
    if len(data) > MOST_FILE:
        raise ProjectError("the project is too large to save; 40 MB is the most")
    return data


def unpack(data: bytes, safe) -> tuple[dict, dict[str, str]]:
    """(project, files) of a project file. `safe` checks the name of a design file."""
    if len(data) > MOST_FILE:
        raise ProjectError("that project file is larger than 40 MB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _read(archive, safe)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, OSError) as error:
        raise ProjectError("this is not a project file that can be opened") from error


def _read(archive: zipfile.ZipFile, safe) -> tuple[dict, dict[str, str]]:
    entries = archive.infolist()
    if len(entries) > MOST_ENTRIES:
        raise ProjectError("that project file holds too many files")
    left = MOST_OPEN
    content = {}
    for entry in entries:
        if entry.is_dir():
            continue
        # The size in the zip's own list is only a claim, so the bytes are counted as read.
        with archive.open(entry) as stream:
            raw = stream.read(left + 1)
        left -= len(raw)
        if left < 0:
            raise ProjectError("that project file unpacks to too much")
        content[entry.filename] = raw
    project = _loads(content.get("project.json"), "project.json")
    if not isinstance(project, dict) or not isinstance(project.get("format"), int):
        raise ProjectError("this is not a project file of BeachMark3D")
    if project["format"] > FORMAT:
        raise ProjectError("this project was saved by a newer BeachMark3D; update to open it")
    files = {}
    for name, raw in content.items():
        if name.startswith("files/"):
            try:
                files[safe(name[len("files/") :])] = raw.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ProjectError(f"{name} in the project is not text") from error
    if not files:
        raise ProjectError("the project holds no design")
    count = project.get("tests")
    count = min(count, MOST_TESTS) if isinstance(count, int) else 0
    tests = []
    for i in range(1, count + 1):
        test = _loads(content.get(f"tests/{i}.json"), f"test {i}")
        if not isinstance(test, dict) or not isinstance(test.get("result"), dict):
            raise ProjectError(f"test {i} in the project cannot be read")
        page = test["result"].get("html")
        test["result"]["html"] = clean_report(page) if isinstance(page, str) else ""
        tests.append(test)
    meshes = {}
    listed = project.get("meshes")
    for i, mesh in enumerate(listed if isinstance(listed, list) else [], 1):
        raw = content.get(f"meshes/{i}.bin")
        if not raw or len(raw) % 36 or not isinstance(mesh, dict):
            continue
        meshes[str(mesh.get("name"))] = {
            "data": base64.b64encode(raw).decode("ascii"),
            "key": str(mesh.get("key", "")),
        }
    return {**project, "tests": tests, "meshes": meshes}, files


def _dumps(value) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _loads(raw: bytes | None, what: str):
    def refuse(_):
        raise ValueError("not a finite number")

    try:
        return json.loads((raw or b"").decode("utf-8"), parse_constant=refuse)
    except (ValueError, RecursionError) as error:
        raise ProjectError(f"{what} in the project cannot be read") from error


def from_base64(data) -> bytes:
    try:
        return base64.b64decode(data, validate=True)
    except (TypeError, ValueError, binascii.Error) as error:
        raise ProjectError("the project file did not arrive whole") from error


# The report of a stored test is HTML from the file, so it is built again.

_TAGS = frozenset(
    "html head meta title style body div p span br hr h1 h2 h3 h4 table thead tbody tfoot tr th td "
    "ul ol li strong em b i sub sup code details summary img svg g line path rect circle polyline "
    "polygon text tspan".split()
)
_ATTRS = frozenset(
    "class id lang charset name content colspan rowspan scope open role style src alt width height "
    "viewbox preserveaspectratio x y x1 y1 x2 y2 cx cy r rx ry d points transform text-anchor fill "
    "stroke stroke-width stroke-dasharray opacity vector-effect dominant-baseline".split()
)
_VOID = frozenset("meta br hr img".split())
_MARKS = re.compile(r"date|changed|picture|notes|clashes|clash \d+")
# What in a style could fetch something, however it is spelled: the report's own has only the
# rules for screens and paper, so any other @, an entity or an address is refused.
_LOADS = re.compile(
    r"url\s*\(|image(?:-set)?\s*\(|expression\s*\(|\\|&|//|https?:"
    r"|@(?!(?:media|page|(?:top|bottom)-(?:left|center|right))\b)",
    re.IGNORECASE,
)
_URL = re.compile(r"url\s*\(|\\", re.IGNORECASE)  # in an attribute such as fill


class _Rebuilt(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.inside = ""  # "style" while in one, a tag that is dropped with its text

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "iframe", "object", "noscript", "template"):
            self.inside = tag
        # A meta with http-equiv can send the reader elsewhere.
        if tag not in _TAGS or any(name == "http-equiv" for name, _ in attrs):
            return
        kept = [tag]
        for name, value in attrs:
            value = value or ""
            if name.startswith("aria-") or name.startswith("data-"):
                pass
            elif name not in _ATTRS:
                continue
            if name == "src" and not value.startswith("data:image/"):
                continue
            if name == "style" and _LOADS.search(value):
                continue
            if name not in ("src", "alt", "content", "d") and _URL.search(value):
                continue
            kept.append(f'{name}="{escape(value)}"')
        self.out.append(f"<{' '.join(kept)}>")
        if tag == "style":
            self.inside = "style"

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == self.inside:
            self.inside = ""
        if tag in _TAGS and tag not in _VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if self.inside == "style":
            self.out.append("" if _LOADS.search(data) or "<" in data else data)
        elif not self.inside:
            self.out.append(escape(data, quote=False))

    def handle_comment(self, data):
        if _MARKS.fullmatch(data):
            self.out.append(f"<!--{data}-->")

    def handle_decl(self, decl):
        if decl.lower() == "doctype html":
            self.out.append("<!doctype html>")


def clean_report(page: str) -> str:
    """The page built again from what a report uses: no scripts, links or anything fetched."""
    parser = _Rebuilt()
    parser.feed(page)
    parser.close()
    return "".join(parser.out)


def save(payload: dict, files: dict[str, str]) -> bytes:
    """`pack` for what the app sends, with a refusal in words for what is not as it should be."""
    project = payload.get("project")
    if not isinstance(project, dict):
        raise ProjectError("there is nothing to save")
    try:
        return pack(project, files)
    except (TypeError, KeyError, AttributeError, binascii.Error) as error:
        raise ProjectError(
            "the project cannot be saved: a part of it is not as expected"
        ) from error
    except RecursionError as error:
        raise ProjectError("the project is nested too deeply to save") from error
    except ValueError as error:
        raise ProjectError(str(error)) from error


LIVE = 150  # seconds: a window that has not spoken for longer is taken to be gone
_WINDOW = re.compile(r"[a-z0-9]{6,32}")
_held: dict[str, object] = {}  # lock files of the windows that this process serves


def _lock(file) -> None:
    """Takes the lock on an open file, or raises OSError."""
    file.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _hold(lock: Path) -> None:
    """Locked for as long as this process runs, so that another knows the window has a program."""
    if str(lock) not in _held:
        file = lock.open("a+b")
        try:
            _lock(file)
        except OSError:
            file.close()
        else:
            _held[str(lock)] = file


def _live(about: Path) -> bool:
    """Whether the window that wrote this copy is still open."""
    try:
        if time.time() - about.stat().st_mtime > LIVE:
            return False
        with about.with_suffix(".lock").open("r+b") as file:
            _lock(file)  # closing the file lets it go again
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _drop(about: Path) -> None:
    lock = about.with_suffix(".lock")
    if file := _held.pop(str(lock), None):
        file.close()
    for path in (about.with_suffix(".beach"), about, lock):
        with contextlib.suppress(OSError):
            path.unlink()


def recovery(folder: Path | None, payload: object) -> dict:
    """The copies of unsaved work in the data folder, one for each window. With the window's "id":
    "data" writes its copy, "alive" says it is still open, "gone" that it has closed, "clear" takes
    the copy away, and "find" reads a copy that another window left behind."""
    if folder is None or not isinstance(payload, dict):
        return {"kept": False}
    own = payload.get("id")
    if not isinstance(own, str) or not _WINDOW.fullmatch(own):
        return {"kept": False}
    root = folder / "recovery"
    held, about = root / f"{own}.beach", root / f"{own}.json"
    try:
        if payload.get("find"):
            left = [
                a
                for a in root.glob("*.json")
                if a != about and a.with_suffix(".beach").is_file() and not _live(a)
            ]
            if not left:
                return {"kept": False}
            newest = max(left, key=lambda a: a.with_suffix(".beach").stat().st_mtime)
            meta = json.loads(newest.read_text(encoding="utf-8"))
            data = base64.b64encode(newest.with_suffix(".beach").read_bytes()).decode()
            return {"kept": True, **meta, "id": newest.stem, "data": data}
        if payload.get("clear"):
            _drop(about)
        elif isinstance(payload.get("data"), str):
            raw = from_base64(payload["data"])
            if len(raw) > MOST_FILE:
                return {"kept": False}
            root.mkdir(parents=True, exist_ok=True)
            _hold(about.with_suffix(".lock"))
            new = root / f"{own}.tmp"
            new.write_bytes(raw)
            new.replace(held)
            meta = {"name": str(payload.get("name", ""))[:200], "at": payload.get("at")}
            about.write_text(json.dumps(meta), encoding="utf-8")
        elif not about.is_file():
            return {"kept": False}
        elif payload.get("gone"):
            os.utime(about, (0, 0))
        else:
            os.utime(about)
    except (OSError, ValueError, TypeError):
        return {"kept": False}
    return {"kept": True}
