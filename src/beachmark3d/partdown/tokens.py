"""Partdown text to numbered statements, and statements to tokens."""

from __future__ import annotations

import re
from pathlib import Path


class PartdownError(Exception):
    """A design file that cannot be read at all."""

    def __init__(self, message: str, file: str, line: int):
        super().__init__(f"{file}:{line}: {message}")
        self.message, self.file, self.line = message, file, line


_STRING = r'"(?:\\.|[^"\\])*"'
_COMMENT = re.compile(rf"({_STRING})|//.*")
_HEADER = re.compile(rf"\s*partdown\s+(\d+)\s+(part|assembly)\s+({_STRING})\s*\{{")
_TOKEN = re.compile(
    rf"(?P<num>(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?:\s*(?P<unit>(?:kg/m3|g/mm3|g/cm3|mm|cm|deg|rad|kg|g|m|inch|MPa|GPa)(?![\w])))?"
    rf"|(?P<str>{_STRING})|(?P<name>[A-Za-z_]\w*)|(?P<op>\.\.|[<>=!]=|\S)"
)


def tokens(text: str) -> list[tuple[str, str, str | None]]:
    """(kind, text, unit) triples; kind is num, str, name or op."""
    out = []
    for m in _TOKEN.finditer(text):
        if m["num"]:
            out.append(("num", m["num"], m["unit"]))
        elif m["str"]:
            out.append(("str", m["str"][1:-1].replace('\\"', '"'), None))
        else:
            kind = "name" if m["name"] else "op"
            out.append((kind, m[kind], None))
    return out


def load(path: Path) -> tuple[int, str, str, list[tuple[int, str]]]:
    """Read one file: version, part or assembly, title and (line number, statement) pairs."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise PartdownError(f"cannot read the file ({error})", path.name, 0) from error
    text = "\n".join(_COMMENT.sub(lambda m: m[1] or "", line) for line in raw.split("\n"))
    head = _HEADER.match(text)
    if not head:
        raise PartdownError("no 'partdown N part|assembly \"name\" {' header", path.name, 1)
    body = text[head.end() :].rstrip()
    first = text.count("\n", 0, head.end()) + 1
    if not body.endswith("}"):
        raise PartdownError("the closing '}' is missing", path.name, text.rstrip().count("\n") + 1)
    statements: list[tuple[int, str]] = []
    depth, start, held = 0, 0, []
    for number, line in enumerate(body[:-1].split("\n"), first):
        if not held and not line.strip():
            continue
        if not held:
            start = number
        held.append(line.strip())
        bare = re.sub(_STRING, '""', line)
        depth += sum(map(bare.count, "([{")) - sum(map(bare.count, ")]}"))
        if depth < 0:
            raise PartdownError("unmatched closing bracket", path.name, number)
        if depth == 0:
            statements.append((start, "\n".join(held)))
            held = []
    if held:
        raise PartdownError("a bracket is never closed", path.name, start)
    return int(head[1]), head[2], head[3][1:-1], statements
