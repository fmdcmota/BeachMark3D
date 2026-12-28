"""Where in the setup or the design a suggested change belongs."""

from __future__ import annotations

import posixpath
import re

from ..api import InputError
from ..model import Mechanism
from ..trial import DRIVE_SETTINGS, with_lead

_TABLES = {"joint": "interfaces", "gear": "gears", "contact": "contacts", "part": "members"}


def edits(change: dict, loadcase: dict, mech: Mechanism) -> dict:
    """What `_edits` says, in words that fit a part imported from STEP: it has no files to
    change here, and what is typed into the setup does not alter its drawing."""
    found = _edits(change, loadcase, mech)
    if not mech.imported:
        return found
    if found.get("manual"):
        found["manual"] = "Change this in SolidWorks, save the STEP file again and open it."
    elif any(e.get("path", [""])[0] in ("joint", "part", "gear") for e in found.get("edits", [])):
        found["remark"] = "This changes the calculation only. The drawing keeps its size."
    return found


def _edits(change: dict, loadcase: dict, mech: Mechanism) -> dict:
    """{"edits": [...]} that make a change from the report, or {"manual": why not}.

    An edit is {"path": [table, name, key], "value"} in the load case, or
    {"part", "param", "value"} in the design.
    """
    if change.get("also"):  # one change for several inputs: all of them or none
        keys = [change["parameter"], *change["also"]]
        found = [_edits({**change, "parameter": k, "also": []}, loadcase, mech) for k in keys]
        manual = next((one for one in found if "edits" not in one), None)
        return manual or {"edits": [edit for one in found for edit in one["edits"]]}
    if change["to"] is None:
        return {"manual": ""}
    where, _, key = change["parameter"].rpartition(".")
    value = f"{change['to']:g} {change['unit']}".strip()
    if change["parameter"] in DRIVE_SETTINGS:
        return {"edits": [{"path": ["drive", key], "value": value}]}
    if key == "module":
        return {"manual": "Larger teeth need the shafts moved. Change both in the design's files."}
    if key == "lead" and with_lead(mech, where, 1.0)[1]:
        return {"manual": "The nut's travel goes with the lead. Change both in the design's files."}
    table = next((t for t, group in _TABLES.items() if where in getattr(mech, group)), None)
    given = loadcase.get(table, {}).get(where)
    if not isinstance(given, dict):
        return {"manual": "Change this in the design's files, then open them again."}
    now = given.get(key)
    size = re.fullmatch(r"=(.+)\.([\w-]+)", now.strip()) if isinstance(now, str) else None
    if size is None:
        if table == "gear" and key not in given:
            return {"manual": "Change this in the files of both gears, then open them again."}
        return {"edits": [{"path": [table, where, key], "value": value}]}
    part, param = size.groups()
    parts = [part]
    if table == "gear" and key == "face_width":
        # Teeth are only as strong as the width over which they meet.
        mesh = mech.gears[where]
        parts += [p for p in (mesh.part_a, mesh.part_b) if p and p != part]
    stuck = [p for p in parts if not _can_change(mech, p, param)]
    if stuck:
        names = " and ".join(parts)
        return {"manual": f"Change {param} in the file of {names}, then open the design again."}
    return {"edits": [{"part": p, "param": param, "value": value} for p in parts]}


def _can_change(mech: Mechanism, part: str, param: str) -> bool:
    """Only a part that the main assembly uses itself can have its sizes changed."""
    body = mech.bodies.get(part) or mech.bodies.get(f"{part}[0]")  # copies share their sizes
    return bool(body) and "." not in part and param in body.param_info


# Putting changed sizes into the source of a design

_NUMBER = r"-?\s*(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_UNIT = r"(?:kg/m3|g/mm3|g/cm3|mm|cm|deg|rad|kg|g|m|inch|MPa|GPa)(?!\w)"
_LITERAL = re.compile(rf"\s*({_NUMBER}(?:\s*{_UNIT})?)")
_VALUE = re.compile(rf"{_NUMBER}(?:\s*{_UNIT})?")
_TEXT_OR_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*')


def _bare(text: str) -> str:
    """`text` with comments and the insides of strings blanked, and every place kept."""

    def blank(m):
        found = m[0]
        return " " * len(found) if found.startswith("//") else f'"{"_" * (len(found) - 2)}"'

    return _TEXT_OR_COMMENT.sub(blank, text)


def _one(pattern: str, bare: str, start: int = 0, end: int | None = None):
    found = list(re.compile(pattern).finditer(bare, start, len(bare) if end is None else end))
    return found[0] if len(found) == 1 else None


def _closing(bare: str, opened: int) -> int:
    """Where the bracket that was opened just before `opened` closes."""
    depth = 1
    for i in range(opened, len(bare)):
        depth += (bare[i] in "([{") - (bare[i] in ")]}")
        if not depth:
            return i
    return len(bare)


def _literal(bare: str, at: int, after: str) -> tuple[int, int] | None:
    """The span of the plain number at `at`, if `after` follows it, so it is all of the value."""
    found = _LITERAL.match(bare, at)
    if not found or not re.compile(after).match(bare, found.end()):
        return None
    return found.span(1)


def _part_file(files: dict[str, str], main: str, named: str) -> str | None:
    path = posixpath.normpath(posixpath.join(posixpath.dirname(main), named.replace("\\", "/")))
    by_case = {name.casefold(): name for name in files}
    return next(
        (by_case[n.casefold()] for n in (path, f"{path}.txt") if n.casefold() in by_case), None
    )


def place(files: dict[str, str], main: str, params: dict) -> dict[str, str]:
    """The files with each changed size written where the design states it, and nothing
    else touched. `params` is {use: {name: text}}. Raises InputError with every value that
    has no such place."""
    assembly = _bare(files[main])
    spans: dict[tuple[str, int, int], str] = {}  # (file, from, to) -> new text
    problems = []
    for use, changes in params.items():
        opened = _one(rf"\buse\s+{re.escape(use)}\s*=\s*part\s*\(", assembly)
        end = _closing(assembly, opened.end()) if opened else 0
        quoted = opened and re.compile(r'\s*"_*"').match(assembly, opened.end())
        part = None
        if quoted:
            first = assembly.index('"', opened.end())
            part = _part_file(files, main, files[main][first + 1 : quoted.end() - 1])
        for name, value in changes.items():
            where = f"{use}.{name}"
            if not part:
                problems.append(f"{where}: the line that uses {use} was not found in {main}")
                continue
            if not _VALUE.fullmatch(value.strip()):
                problems.append(f"{where}: '{value}' cannot be written into a part file")
                continue
            word = re.escape(name)
            passed = _one(rf"(?<![\w.]){word}\s*:", assembly, opened.end(), end)
            if passed:  # the assembly gives this size, over what the part says
                file, span = main, _literal(assembly, passed.end(), r"\s*[,)]")
            else:
                file = part
                bare = _bare(files[part])
                stated = _one(rf"\bparam\s+{word}\s*(?::\s*\w+\s*)?=", bare)
                after = r'[ \t\r]*(?:$|\n|in\b|"|\})'
                span = stated and _literal(bare, stated.end(), after)
            if not span:
                problems.append(
                    f"{where}: in {file} it is not a plain number, so change it there by hand"
                )
            elif spans.setdefault((file, *span), value.strip()) != value.strip():
                problems.append(f"{where}: {file} states one value for parts that now differ")
    if problems:
        raise InputError("Some new values cannot be put into the files", problems)
    out = dict(files)
    for (file, start, stop), value in sorted(spans.items(), reverse=True):
        out[file] = out[file][:start] + value + out[file][stop:]
    return out
