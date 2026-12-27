"""Partdown text to numbered statements, and statements to tokens."""

from __future__ import annotations

import re
from pathlib import Path


class PartdownError(Exception):
    """A design file that cannot be read at all."""

    def __init__(self, message: str, file: str, line: int):
        super().__init__(f"{file}:{line}: {message}")
        self.message, self.file, self.line = message, file, line


class Refused(PartdownError):
    """A design that is refused as a whole, not read around."""

    def __init__(self, message: str):
        Exception.__init__(self, message)
        self.message = message


def follow(chain: tuple[Path, ...], path: Path) -> tuple[Path, ...]:
    """The files that lead to `path`, and `path`, which must not be one of them already."""
    path = path.resolve()
    if path in chain:
        names = " -> ".join(p.name for p in (*chain[chain.index(path) :], path))
        raise Refused(f"{path.name} uses itself: {names}")
    return (*chain, path)


DEEPEST = 50  # brackets inside one another in a statement; more would exhaust the reader
_STRING = r'"(?:\\.|[^"\\])*"'
# A quote that is never closed is taken whole. Left to be tried again at each later
# quote, a long line of them would take quadratic time.
_COMMENT = re.compile(rf'({_STRING}|"(?:(?!//).)*+)|//.*')
_QUOTED = re.compile(rf'({_STRING})|(".*+)')
_HEADER = re.compile(rf"\s*partdown\s+(\d+)\s+(part|assembly)\s+({_STRING})\s*\{{")
_TOKEN = re.compile(
    rf"(?P<num>(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?:\s*(?P<unit>(?:kg/m3|g/mm3|g/cm3|mm|cm|deg|rad|kg|g|m|inch|MPa|GPa)(?![\w])))?"
    rf"|(?P<str>{_STRING})|(?P<name>[A-Za-z_]\w*)|(?P<op>\.\.|[<>=!]=|\S)"
)
# After a quote that is never closed no later one can be, so strings are not looked for.
_UNQUOTED = re.compile(_TOKEN.pattern.replace(rf"(?P<str>{_STRING})", r"(?P<str>(?!))"))


def tokens(text: str) -> list[tuple[str, str, str | None]]:
    """(kind, text, unit) triples; kind is num, str, name or op."""
    out = []
    pattern, end = _TOKEN, 0
    while m := pattern.search(text, end):
        end = m.end()
        if m["op"] == '"':
            pattern = _UNQUOTED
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
        bare = _QUOTED.sub(lambda m: m[2] or '""', line)
        deepest = depth
        for bracket in re.findall(r"[(\[{}\])]", bare):
            depth += 1 if bracket in "([{" else -1
            deepest = max(deepest, depth)
        if deepest > DEEPEST:
            raise PartdownError(f"brackets more than {DEEPEST} deep", path.name, number)
        if depth < 0:
            raise PartdownError("unmatched closing bracket", path.name, number)
        if depth == 0:
            statements.append((start, "\n".join(held)))
            held = []
    if held:
        raise PartdownError("a bracket is never closed", path.name, start)
    return int(head[1]), head[2], head[3][1:-1], statements
