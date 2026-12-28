"""Open a design, change it, run it and read the results from Python. See docs/SCRIPTING.md.

    from beachmark3d import scripting
    design = scripting.open_design("examples/slider_crank")
    design.set("joint.crank_pin.length", "12 mm")
    result = design.run()
    print(result.lowest)

A mistake in the design, the load case or a change raises `beachmark3d.api.InputError`.
"""

from __future__ import annotations

import copy
import csv
import io
import math
from pathlib import Path

from . import report
from .api import InputError, _still_fitting, analyse_mechanism, sized


class Design:
    """A design and its load case, which `set` and `set_size` change in memory. The files
    are never written."""

    def __init__(self, design: str | Path, loadcase: str | Path | None = None):
        from .loadcase import LoadCaseError, read

        path = Path(design)
        if path.is_dir():
            path = path / "main.asm.txt"
        if not path.is_file():
            raise InputError(f"there is no file {path}")
        case = Path(loadcase) if loadcase else path.parent / "loadcase.toml"
        try:
            self.case = read(case)
        except LoadCaseError as error:
            raise InputError(str(error), error.errors) from error
        self.path, self.loadcase = path, case

    def set(self, key: str, value) -> Design:
        """Change one value of the load case, named as its table and key with dots:
        "drive.speed", "joint.crank_pin.length", "duty.life". A load is found by its
        name: "load.press force.force"."""
        parts = key.split(".")
        table = self.case
        if parts[0] in ("load", "pair") and len(parts) == 3:
            found = [x for x in table.get(parts[0], []) if x.get("name") == parts[1]]
            if not found:
                raise InputError(f"there is no {parts[0]} named {parts[1]!r} in {self.loadcase}")
            table, parts = found[0], parts[2:]
        if len(parts) < 2 and table is self.case:
            raise InputError(f"give a table and a key, such as drive.speed, not {key!r}")
        for name in parts[:-1]:
            table = table.setdefault(name, {})
            if not isinstance(table, dict):
                raise InputError(f"{key}: {name} is not a table")
        table[parts[-1]] = value
        return self

    def set_size(self, part: str, name: str, value) -> Design:
        """Change a size that the design itself names, such as the thickness of the rod."""
        self.case.setdefault("size", {}).setdefault(part, {})[name] = value
        return self

    def run(self, *, samples: int = 1000, steps: int = 72, seed: int = 1) -> Result:
        """Test the design as it now stands."""
        if samples < 100 or steps < 24:
            raise InputError("give at least 100 samples and 24 steps")
        data = copy.deepcopy(self.case)
        measured, notes = _still_fitting(self.path, data)
        mech = sized(self.path, data.get("size"))
        if mech.imported:
            from .cad.design import weigh

            measured = {**weigh(mech, self.path.parent), **measured}
        ctx, ranking = analyse_mechanism(
            mech,
            data,
            samples=samples,
            steps=steps,
            seed=seed,
            folder=self.path.parent,
            masses=measured,
            notes=notes,
            shapes=lambda: sized(self.path, data.get("size"), shapes=True),
        )
        return Result(ctx, ranking)


def open_design(design: str | Path, loadcase: str | Path | None = None) -> Design:
    """A design file, or a folder with main.asm.txt in it. The load case is the
    loadcase.toml beside it unless given."""
    return Design(design, loadcase)


class Result:
    def __init__(self, ctx, ranking):
        self.context, self.ranking = ctx, ranking
        works = ranking.works
        self.verdict = " ".join(filter(None, [works and works.verdict, ranking.verdict]))
        #: "yes", "barely", "no" or "unknown": whether the machine works at all
        self.works = works.state if works else "unknown"
        #: failure id to its load reserve at typical values, weakest first
        found = {s.mode.id: float(s.mode.reserve[0]) for s in ranking.standings}
        self.reserves = dict(sorted(found.items(), key=lambda item: item[1]))
        #: (what, title, reason) of everything that was not checked: none of it has passed
        gaps = [*(works.gaps if works else []), *ranking.not_assessed]
        self.not_assessed = list(dict.fromkeys((n.where, n.title, n.reason) for n in gaps))
        #: the checks of whether it works that it fails
        self.stops = [c.mode.id for c in (works.checks if works else []) if c.state == "fails"]

    @property
    def lowest(self) -> tuple[str, float] | None:
        """The failure with the least reserve, or None where nothing could be ranked."""
        return next(iter(self.reserves.items()), None)

    def problems(self, at_least: float, allow=()) -> tuple[list[str], list[str]]:
        """What keeps this from passing: (failed or below `at_least`, not assessed).

        `allow` names what may stay unassessed, by the first field of `not_assessed`, such as
        "parts" for the search for parts that hit, which only the app makes. "all" allows
        everything that was not assessed. Nothing allows a failure.
        """
        if not math.isfinite(at_least) or at_least <= 0:
            raise InputError("the reserve asked for has to be a number above 0")
        below = [f"{name} stops it working" for name in self.stops]
        below += [f"{k} has a reserve of {v:.3g}" for k, v in self.reserves.items() if v < at_least]
        gaps = [f"{where}: {title}" for where, title, _ in self.not_assessed]
        gaps = [g for g, n in zip(gaps, self.not_assessed, strict=True) if n[0] not in allow]
        if not self.reserves and not below:
            gaps.append("nothing could be ranked")
        return below, [] if "all" in allow else gaps

    def to_dict(self) -> dict:
        """Everything, as `beachmark run --json` writes it."""
        return report.to_dict(self.context, self.ranking)

    def to_text(self) -> str:
        return report.to_text(self.to_dict())


PASSED, BELOW, UNREADABLE, GAPS = 0, 1, 2, 3  # exit codes, the last is not a pass
HEADINGS = ["Design", "Result", "Lowest reserve (x)", "Set by", "Fails or below", "Not assessed"]


def check(design, at_least: float = 1.0, allow=(), **run) -> tuple[list[str], int]:
    """One row of the table for one design, and its exit code."""
    name = str(design)
    try:
        result = open_design(design).run(**run)
        below, gaps = result.problems(at_least, allow)
    except InputError as error:
        return [name, "could not be run", "", "", str(error), ""], UNREADABLE
    least = result.lowest
    code = BELOW if below else GAPS if gaps else PASSED
    word = {BELOW: "fails", GAPS: "not all assessed", PASSED: "passes"}[code]
    first = [f"{least[1]:.3g}", least[0]] if least else ["", ""]
    return [name, word, *first, "; ".join(below), "; ".join(gaps)], code


def table(designs, at_least: float = 1.0, allow=(), **run) -> tuple[list[list[str]], int]:
    """The rows, headings first, and the exit code of them all: the worst, where a design
    that could not be run comes before one that fails, and that before one with gaps."""
    if not math.isfinite(at_least) or at_least <= 0:
        raise InputError("the reserve asked for has to be a number above 0")
    done = [check(design, at_least, allow, **run) for design in designs]
    codes = {code for _, code in done}
    worst = next((c for c in (UNREADABLE, BELOW, GAPS) if c in codes), PASSED)
    return [HEADINGS, *(row for row, _ in done)], worst


def to_csv(rows) -> str:
    out = io.StringIO()
    # a cell that a spreadsheet would read as a formula is written as text
    safe = [["'" + c if c[:1] in ("=", "+", "-", "@") else c for c in row] for row in rows]
    csv.writer(out, lineterminator="\n").writerows(safe)
    return "\ufeff" + out.getvalue()
