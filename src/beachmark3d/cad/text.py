"""The text of a STEP file (ISO 10303-21): instances are found at once and read when asked for.

A plain instance is (TYPE, [arguments]). One of several types, "( A(..) B(..) )", is
("", {TYPE: [arguments]}). An argument is a Ref, float, int, str, Enum ("T" for .T.),
None ($), "*", a list, or a typed value such as LENGTH_MEASURE(1.0) as (TYPE, [1.0]).
"""

from __future__ import annotations

import re

from ..api import InputError

MOST_TEXT = 150_000_000  # characters
MOST_INSTANCES = 2_500_000

_PIECE = re.compile(r"'[^']*'|/\*.*?(?:\*/|\Z)|;", re.S)
_HEAD = re.compile(r"\s*#(\d+)\s*=\s*")
_TOKEN = re.compile(
    r"\#(\d+)|([+-]?\d[\d.]*(?:[eE][+-]?\d+)?)|([(),])|'((?:[^']|'')*)'|\.(\w+)\."
    r"|([$*])|([A-Za-z!]\w*)"
)


class Ref(int):
    pass


class Enum(str):
    pass


def damaged(why: str = "") -> InputError:
    return InputError(
        "The STEP file is damaged and cannot be read. Save it again from the CAD program."
        + (f" ({why})" if why else "")
    )


def _text(raw: str) -> str:
    r"""\X2\00E9\X0\ and \X\E9 are letters outside plain ASCII; '' is one quote."""
    if "\\" in raw:
        wide = lambda m: bytes.fromhex(m[1]).decode("utf-16-be", "replace")  # noqa: E731
        raw = re.sub(r"\\X2\\((?:[0-9A-Fa-f]{4})+)\\X0\\", wide, raw)
        long = lambda m: bytes.fromhex(m[1]).decode("utf-32-be", "replace")  # noqa: E731
        raw = re.sub(r"\\X4\\((?:[0-9A-Fa-f]{8})+)\\X0\\", long, raw)
        raw = re.sub(r"\\X\\([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), raw)
        raw = re.sub(r"\\S\\(.)", lambda m: chr(ord(m[1]) + 128), raw)
        raw = raw.replace("\\\\", "\\")
    return raw.replace("''", "'")


def arguments(source: str):
    """A plain instance, or one of several types."""
    out: list = []
    stack: list = []
    name = None
    for ref, num, mark, string, enum, void, word in _TOKEN.findall(source):
        if mark == ",":
            continue
        if ref:
            out.append(Ref(ref))
        elif num:
            out.append(float(num) if "." in num or "e" in num or "E" in num else int(num))
        elif mark == "(":
            stack.append((out, name))
            if len(stack) > 40:
                raise damaged("brackets too deep")
            out, name = [], None
        elif mark == ")":
            inner, (out, name) = out, stack.pop()
            out.append(inner if name is None else (name, inner))
            name = None
        elif enum:
            out.append(Enum(enum.upper()))
        elif void:
            out.append(None if void == "$" else "*")
        elif word:
            name = word.upper()
        else:
            out.append(_text(string))
    first = out[0]
    return ("", dict(first)) if isinstance(first, list) else first


class File:
    def __init__(self, text: str, tick=lambda: None):
        start = text[:2000].lstrip("\ufeff \t\r\n")
        if not start.startswith("ISO-10303-21"):
            raise InputError(
                "This is not a STEP file. In the CAD program choose File, Save As, "
                "STEP AP214, and open that file."
            )
        if len(text) > MOST_TEXT:
            raise InputError(
                f"The file is {len(text) // 1_000_000} MB, more than can be read here. "
                "Save a smaller part of the assembly."
            )
        end = text.rfind("END-ISO-10303-21")
        if end < 0 or len(text[end + 16 : end + 100_000].strip(" ;\t\r\n\x00\x1a")) > 2000:
            raise InputError(
                "The file is cut off: it ends before its last line. Copy or save it again."
            )
        self.raw: dict[int, str] = {}
        self.kinds: dict[str, list[int]] = {}
        self.read: dict = {}
        self.writer = self.schema = ""
        begin, pieces = 0, []
        for n, m in enumerate(_PIECE.finditer(text)):
            if not n % 4096:
                tick()
            mark = m[0]
            if mark[0] == "'":
                continue
            if mark[0] == "/":  # a comment is left out
                pieces.append(text[begin : m.start()])
                begin = m.end()
                continue
            statement = text[begin : m.start()]
            if pieces:
                statement = " ".join(pieces) + " " + statement
                pieces = []
            begin = m.end()
            self._take(statement)
        if not self.raw:
            raise damaged("it holds no data")

    def _take(self, statement: str):
        head = _HEAD.match(statement)
        if head:
            key, source = int(head[1]), statement[head.end() :]
            self.raw[key] = source
            kind = source[: source.find("(")].strip().upper()
            self.kinds.setdefault(kind, []).append(key)
            if len(self.raw) > MOST_INSTANCES:
                raise InputError(
                    "The file holds more than can be read here. Save a smaller part of the "
                    "assembly, or leave bought parts out."
                )
            return
        word = statement.lstrip()[:12].upper()
        if word.startswith("FILE_NAME"):
            given = arguments(statement)[1]
            names = [s for s in given[4:6] if isinstance(s, str) and s]
            self.writer = names[-1] if names else ""
        elif word.startswith("FILE_SCHEMA"):
            found = re.search(r"'([^']*)'", statement)
            self.schema = found[1].split()[0] if found and found[1].strip() else ""

    def __contains__(self, key) -> bool:
        return key in self.raw

    def __getitem__(self, key: int):
        value = self.read.get(key)
        if value is None:
            source = self.raw.get(key)
            if source is None:
                raise damaged(f"#{int(key)} is named but not there")
            value = self.read[key] = arguments(source)
        return value

    def triple(self, key: int) -> tuple[float, float, float]:
        """The numbers of a point or a direction, without reading the rest of it."""
        source = self.raw.get(key, "")
        start = source.rfind("(") + 1
        try:
            x, y, z = source[start : source.index(")", start)].split(",")
            return float(x), float(y), float(z)
        except ValueError:
            raise damaged(f"#{int(key)} is not a point or a direction") from None

    def link(self, key: int) -> tuple[int, bool]:
        """The last instance a plain instance names, and whether a .T. follows it: what
        ORIENTED_EDGE is read for, without reading the rest."""
        source = self.raw.get(key, "")
        start = source.rfind("#")
        end = source.find(",", start)
        try:
            return int(source[start + 1 : end]), ".T." in source[end:].upper()
        except ValueError:
            raise damaged(f"#{int(key)} is not an edge") from None

    def kind(self, key: int) -> str:
        source = self.raw.get(key, "")
        return source[: source.find("(")].strip().upper()

    def all(self, kind: str) -> list[int]:
        return self.kinds.get(kind, [])

    def several(self, *words: str):
        """Instances of several types, one of which is among `words`, with their types."""
        for key in self.kinds.get("", []):
            source = self.raw[key]
            if any(word in source for word in words):
                yield key, self[key][1]
