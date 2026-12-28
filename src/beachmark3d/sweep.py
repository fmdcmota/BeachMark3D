"""Changes one value over a range and tests the machine at each, to see how the reserve of
each failure goes; finds the value that meets a goal; and does the same over two values at once.

Every point is one run of the checks at typical values: no spread, and nobody looks whether
parts run into each other. A value is named `rod.thick` (a size of a part, as drawn) or by
its place in the setup, such as `drive.speed`, `load.0.force` or `joint.crank_pin.length`.

The app and the command line share all of this. They differ only in who calls `point` with
which value, and `nearer` says which one is worth trying next.
"""

from __future__ import annotations

import copy
import csv
import functools
import io
import math
import re
from collections.abc import Callable

import numpy as np

from . import loadcase as loadcases
from . import names, partup, units
from .api import (
    InputError,
    _drawn_clearances,
    _drawn_parts,
    _fill_measured,
    _kept_masses,
    _refuse_layers,
    _say_open,
    _without_mass,
    check_sizes,
)
from .checks.base import Context
from .checks.run import run_checks
from .library import Library
from .model import GROUND, Mechanism
from .partdown import PartdownError
from .sampling import NameClash, Sampler
from .solver import SolveError

GOAL = 1.5  # the reserve that a search aims for unless told otherwise
HOLDS = "every failure that was checked stays above 1×"
POINTS = 9
MOST_POINTS = 25
SIDE = 7  # values along each side of a map
MOST_LINES = 6
NO_LIMIT = 1e6  # reserves beyond this are one and the same
CAPTION = "Typical values. The spread is not shown: run a test at the value you choose."
NOBODY_LOOKED = "Nobody looked whether parts run into each other at these values."
WEIGHTS_KEPT = "Weights are kept as they are now."

# What a setting is measured in, and what it is called.
_SETTINGS = {
    "drive.speed": ("rpm", "Speed"),
    "drive.stroke_time": ("s", "Time for one stroke"),
    "drive.motor_torque": ("N*m", "Motor torque"),
    "drive.motor_force": ("N", "Motor force"),
    "drive.motor_speed": ("rpm", "Motor speed with no load"),
    "duty.life": ("h", "Running time wanted"),
    "duty.ambient": ("degC", "Air temperature"),
}
_JOINT_SIZES = {"d": "pin diameter", "length": "length", "clearance": "play"}


# Which values there are


def variables(mech: Mechanism, data: dict) -> list[dict]:
    """Every value that can be changed over a range: {key, label, unit, now, low, high, group}.

    `mech` is the design as read, with its sizes, and `data` the setup.
    """
    out = []
    for body in mech.bodies.values():
        if body.name == GROUND or "." in body.name or re.search(r"\[[1-9]\d*\]$", body.name):
            continue
        part = re.sub(r"\[0\]$", "", body.name)
        for name, (label, low, high) in body.param_info.items():
            value = body.params.get(name)
            if value is None or value.unit == "":
                continue
            factor, offset = _unit(value.unit)
            label = label or name.replace("_", " ")
            entry = _entry(
                f"{part}.{name}",
                f"{names.cap(names.plain(part))}, {label[:1].lower()}{label[1:]}",
                value.unit,
                (value.nominal - offset) / factor,
                "Sizes of the parts",
            )
            if low is not None and high is not None:
                entry["low"], entry["high"] = (_tidy((x - offset) / factor) for x in (low, high))
                entry["stated"] = True  # the design says which range is meant
            out.append(entry)
    try:
        applied = loadcases.apply(copy.deepcopy(mech), copy.deepcopy(data))
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    drive = data.get("drive", {})
    slides = applied.drive is not None and not _turns(applied)
    for key, (unit, label) in _SETTINGS.items():
        table, name = key.split(".")
        if name not in data.get(table, {}) and name not in ("life", "ambient"):
            continue
        if slides and name in ("speed", "motor_speed"):
            unit = "mm/s"
        value = None
        if name == "ambient":
            value = applied.duty.ambient.nominal
        elif name == "life":
            value = applied.duty.life.nominal
        elif name == "speed":
            value = abs(applied.drive.speed)
        elif name == "stroke_time":
            value = applied.drive.stroke_time
        elif name == "motor_speed":
            value = applied.drive.no_load and applied.drive.no_load.nominal
        elif applied.drive.effort is not None:
            value = applied.drive.effort.nominal
        if value is None or (name == "speed" and "speed" not in drive):
            continue
        factor, offset = _unit(unit)
        out.append(_entry(key, label, unit, (value - offset) / factor, "Drive and duty"))
    for i, load in enumerate(data.get("load", [])):
        for kind, unit in (("force", "N"), ("moment", "N*m")):
            if kind not in load or i >= len(applied.loads):
                continue
            found = next((x for x in applied.loads if x.name == load.get("name")), applied.loads[i])
            size = found.size
            said = names.cap(names.plain(load.get("name") or f"load {i + 1}"))
            if kind not in said.lower():
                said += f", {kind}"
            number = abs(size.nominal) / _unit(unit)[0]
            out.append(_entry(f"load.{i}.{kind}", said, unit, number, "Loads"))
    for where, joint in applied.interfaces.items():
        for name, label in _JOINT_SIZES.items():
            if name in joint.dims and where in data.get("joint", {}):
                if name == "d":
                    label = "thread diameter" if "screw" in joint.kind else "pin diameter"
                number = joint.dims[name].nominal * 1000
                said = f"{names.cap(names.plain(where))}, {label}"
                out.append(_entry(f"joint.{where}.{name}", said, "mm", number, "Joints"))
    for where, mesh in applied.gears.items():
        if "face_width" in mesh.dims and where in data.get("gear", {}):
            number = mesh.dims["face_width"].nominal * 1000
            said = f"{names.cap(names.plain(where))}, face width"
            out.append(_entry(f"gear.{where}.face_width", said, "mm", number, "Joints"))
    return out


def _turns(mech: Mechanism) -> bool:
    joint = mech.joints.get(mech.drive.joint)
    return joint is None or joint.kind != "prismatic"


def _unit(text: str) -> tuple[float, float]:
    """(factor, offset) such that SI = factor * number + offset."""
    if text == "degC":
        return 1.0, 273.15
    try:
        return units.parse_unit(text)[0], 0.0
    except (ValueError, KeyError):
        return 1.0, 0.0


def _tidy(x: float) -> float:
    return float(f"{x:.6g}")


def _entry(key: str, label: str, unit: str, now: float, group: str) -> dict:
    now = _tidy(now)
    low, high = (now / 2, now * 2) if now > 0 else (now - 10, now + 10)
    if unit == "degC":
        low, high = 0.0, 50.0
    return {
        "key": key,
        "label": label,
        "unit": unit,
        "now": now,
        "low": _tidy(low),
        "high": _tidy(high),
        "group": group,
    }


def find(listed: list[dict], key: str) -> dict:
    """The variable called `key`, or a message that says which there are."""
    for entry in listed:
        if entry["key"] == key:
            return entry
    loads = [e for e in listed if re.fullmatch(rf"load\.\d+\.{re.escape(key[5:])}", e["key"])]
    if key.startswith("load.") and len(loads) == 1:
        return loads[0]
    known = ", ".join(e["key"] for e in listed)
    raise InputError(f"'{key}' is not a value that can be changed here. There are: {known}")


def spaced(low: float, high: float, count: int, now: float | None = None) -> list[float]:
    """`count` values from `low` to `high`, evenly, with the present one among them."""
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise InputError("give a range: a first value and a larger last one")
    if not 2 <= count <= MOST_POINTS:
        raise InputError(f"points must be from 2 to {MOST_POINTS}")
    values = [_tidy(float(x)) for x in np.linspace(low, high, count)]
    if now is not None and low <= now <= high and now not in values:
        near = min(range(count), key=lambda i: abs(values[i] - now))
        # It takes the place of a value next to it, or else is one more.
        if 0 < near < count - 1 and abs(values[near] - now) < 0.25 * (high - low) / (count - 1):
            values[near] = now
        else:
            values = sorted([*values, now])
    return values


# One point


def point(
    design: Callable[[dict, bool], Mechanism],
    data: dict,
    at: dict[str, float],
    listed: list[dict],
    *,
    params: dict | None = None,
    folder=None,
    masses: dict | None = None,
    steps: int = 72,
) -> dict:
    """The machine with the values of `at` put in, tested at typical values.

    `design(params, shapes)` reads the design with sizes changed, `params` are the sizes that
    are changed already and `listed` is what `variables` gave. A value that cannot be read,
    solved or made gives {"at", "gap": why} and no results.
    """
    data = copy.deepcopy(data)
    params = copy.deepcopy(params or {})
    for key, value in at.items():
        entry = find(listed, key)
        text = f"{_tidy(value):g} {entry['unit']}"
        head, _, rest = entry["key"].partition(".")
        if entry["group"] == "Sizes of the parts":
            params.setdefault(head, {})[rest] = text
        elif head == "load":
            index, kind = rest.split(".")
            data["load"][int(index)][kind] = text
        elif head in ("joint", "gear"):
            where, name = rest.rsplit(".", 1)
            data[head][where][name] = text
        else:
            if rest == "speed" and str(data["drive"].get("speed", "")).strip().startswith("-"):
                text = f"-{text}"  # it keeps its direction
            data.setdefault(head, {})[rest] = text
    try:
        return {"at": dict(at), **_tested(design, params, data, folder, masses, steps)}
    except (InputError, loadcases.LoadCaseError, PartdownError, NameClash, ValueError) as error:
        said = getattr(error, "errors", None) or getattr(error, "problems", None) or [str(error)]
        return {"at": dict(at), "gap": str(said[0]).split("\n")[0]}
    except (SolveError, ArithmeticError) as error:
        return {"at": dict(at), "gap": f"the mechanism cannot be solved: {error}"}


def _tested(design, params, data, folder, masses, steps) -> dict:
    mech = design(params, False)
    check_sizes(mech, params, lambda: design({}, False))
    designed = {name: body.material for name, body in mech.bodies.items()}
    mech = loadcases.apply(mech, data)
    shapes = functools.cache(lambda: design(params, True))
    _drawn_clearances(mech, shapes)
    _drawn_parts(mech, shapes)
    library = Library.load()
    _refuse_layers(mech, library)
    _fill_measured(mech, masses or {}, library)
    if folder:
        partup.fill_mass(mech, folder, library)
    _without_mass(mech, data)
    sampler = Sampler(0)
    try:
        motion = solve(mech, sampler, library, steps, compare=False)
    except (Stuck, Undriven) as error:
        motion = blocked(mech, sampler, steps, error)
    _kept_masses(mech, designed)
    modes, missed = run_checks(Context(mech, motion, sampler, library))
    _say_open(mech, missed)
    results = {}
    for mode in modes:
        reserve = float(mode.reserve[0])
        if math.isnan(reserve):
            continue
        results[mode.id] = {
            "reserve": round(min(max(reserve, 0.0), NO_LIMIT), 5),
            "title": names.of_failure(mode.where, mode.title, mode.id),
            "where": mode.where,
        }
    out = {
        "results": results,
        "missed": sorted({f"{names.cap(names.plain(m.where))}: {m.title}" for m in missed}),
    }
    if motion.blocked:
        out["gap"] = f"the loads cannot be worked out: {motion.blocked}"
    return out


# Reading the points


def _unnumbered(title: str) -> str:
    """A title without the number of the copy: "Sun 1 sun teeth" is "Sun teeth"."""
    bare = re.sub(r" \d+\b", "", title)
    return re.sub(r"\b(\w+) \1\b", r"\1", bare, flags=re.IGNORECASE)


def lines(points: list[dict]) -> list[dict]:
    """Each failure as one line: {id, ids, label, where, values: [reserve or None]}.

    Copies that come out the same everywhere are one line, so that three planet pins are not
    drawn on top of each other. Lowest first.
    """
    # A point with a gap says nothing, whatever could still be looked at there.
    points = [{} if p.get("gap") else p for p in points]
    ids: dict[str, dict] = {}
    for p in points:
        for ident, r in p.get("results", {}).items():
            ids.setdefault(ident, r)
    merged: dict = {}
    for ident, first in ids.items():
        values = [p.get("results", {}).get(ident, {}).get("reserve") for p in points]
        alike = _unnumbered(first["title"])
        key = (alike, tuple(None if v is None else float(f"{v:.3g}") for v in values))
        if key in merged:
            merged[key]["ids"].append(ident)
        else:
            merged[key] = {"id": ident, "ids": [ident], "where": first["where"], "values": values}
            merged[key]["label"] = first["title"]
            merged[key]["one"] = alike
    out = list(merged.values())
    for line in out:
        one = line.pop("one")
        if len(line["ids"]) > 1:
            line["label"] = f"{one}, all {len(line['ids'])}"
        line["label"] = line["label"].replace(" past its limit", " out")
    return sorted(
        out, key=lambda x: min((v for v in x["values"] if v is not None), default=NO_LIMIT)
    )


def _lowest(all_lines: list[dict], i: int) -> list[tuple[float, int]]:
    """(reserve, line) at point i, lowest first."""
    return sorted(
        (x["values"][i], k) for k, x in enumerate(all_lines) if x["values"][i] is not None
    )


def chosen(all_lines: list[dict], count: int) -> list[int]:
    """The lines to draw: each that is among the two lowest at any point, six at most."""
    found: dict[int, tuple] = {}
    for i in range(count):
        for rank, (reserve, k) in enumerate(_lowest(all_lines, i)[:2]):
            if reserve >= NO_LIMIT:  # nothing to draw
                continue
            found[k] = min(found.get(k, (9, NO_LIMIT)), (rank, reserve))
    # A line that is the lowest somewhere goes before one that is only ever second.
    return sorted(sorted(found, key=lambda k: found[k])[:MOST_LINES])


def _log(x: float) -> float:
    return math.log(max(x, 1e-6))


def _between(x0: float, x1: float, t: float) -> float:
    """A share `t` of the way from x0 to x1, on a log scale where both are above zero."""
    if x0 > 0 and x1 > 0:
        return x0 * (x1 / x0) ** t
    return x0 + (x1 - x0) * t


def amount(x: float, unit: str) -> str:
    """A value as a person would write it: "11.5 mm"."""
    shown = f"{float(f'{x:.3g}'):g}" if abs(x) < 1000 else f"{round(x):,}"
    printed = {"degC": "°C", "N*m": "N·m"}.get(unit, unit)
    return f"{shown} {printed}".rstrip()


def times(reserve: float) -> str:
    if reserve >= 10:
        return ">10×"
    return "0×" if reserve == 0 else f"{reserve:#.2g}".rstrip(".") + "×"


def _xs(points: list[dict], key: str) -> list[float]:
    return [p["at"][key] for p in points]


def _the(label: str) -> str:
    label = re.sub(r", all \d+$", "", label)
    return "the " + label[:1].lower() + label[1:]


def crossings(xs: list[float], all_lines: list[dict], level: float = 1.0) -> list[dict]:
    """Where the lowest reserve passes `level`: {x, up}, up if larger values pass.

    Between two points each line is taken as straight on log scales, so the lowest passes
    when the last of the lines below it does, or the first to fall below.
    """
    out = []
    for i in range(1, len(xs)):
        both = [(x["values"][i - 1], x["values"][i]) for x in all_lines]
        both = [(a, b) for a, b in both if a is not None and b is not None]
        if not both:
            continue
        before, after = (min(side) < level for side in zip(*both, strict=True))
        if before == after:
            continue
        at = [
            (_log(level) - _log(a)) / (_log(b) - _log(a))
            for a, b in both
            if (a < level) != (b < level) and (a < level) == before
        ]
        t = max(at) if before else min(at)
        out.append({"x": _between(xs[i - 1], xs[i], t), "up": before})
    return out


def _holding(xs, low, all_lines, unit, what: str) -> str:
    """The first half of the sentence: where every failure that was checked stays above 1×.

    Never "nothing fails": the values are typical ones, and some things are not assessed."""
    known = [v for v in low if v is not None]
    if not known:
        return "No value in this range could be tested."
    if max(known) < 1:
        return f"No {what} in this range is enough."
    if min(known) >= 1:
        return f"{names.cap(HOLDS)} over the whole range."
    found = crossings(xs, all_lines)
    if not found:  # the change is across a gap
        return f"Something fails at some of these values, and at others {HOLDS}."
    if len(found) == 1:
        side = "From" if found[0]["up"] else "Up to"
        return f"{side} {amount(found[0]['x'], unit)} {HOLDS}."
    if len(found) == 2 and found[0]["up"]:
        ends = f"{amount(found[0]['x'], unit)} to {amount(found[1]['x'], unit)}"
        return f"From {ends} {HOLDS}."
    where = ", ".join(amount(c["x"], unit) for c in found)
    return f"It passes 1× more than once, at {where}."


def sentence(points: list[dict], variable: dict) -> str:
    """What the points say, in two sentences: where nothing fails, and where the weakest
    link changes."""
    all_lines = lines(points)
    xs, unit = _xs(points, variable["key"]), variable["unit"]
    ranked = [_lowest(all_lines, i) for i in range(len(points))]
    low = [r[0][0] if r else None for r in ranked]
    what = "value" if variable["group"] != "Sizes of the parts" else "size"
    first = _holding(xs, low, all_lines, unit, what)
    have = [i for i in range(len(points)) if ranked[i] and not points[i].get("gap")]
    if len(have) < 2:
        return first
    change = None
    for i, j in zip(have, have[1:], strict=False):
        a, b = ranked[i][0][1], ranked[j][0][1]
        if a == b:
            continue
        # Where the two lines meet; if one of them is missing at a side, half way.
        d0 = [all_lines[k]["values"][i] for k in (a, b)]
        d1 = [all_lines[k]["values"][j] for k in (a, b)]
        t = 0.5
        if None not in (*d0, *d1):
            gap0, gap1 = _log(d0[0]) - _log(d0[1]), _log(d1[0]) - _log(d1[1])
            if gap0 != gap1:
                t = min(max(gap0 / (gap0 - gap1), 0.0), 1.0)
        value = None if None in d0 else _between(d0[0], d1[0], t)
        change = (_between(xs[i], xs[j], t), a, b, value, j)
    last = all_lines[ranked[have[-1]][0][1]]["label"]
    if change is None:
        return f"{first} {names.cap(_the(last))} first at every value."
    x, a, b, at_change, j = change
    old, new = all_lines[a], all_lines[b]
    end = low[have[-1]]
    start = f"From {amount(x, unit)}"
    elsewhere = old["where"] != new["where"] and old["where"] != "drive"
    if elsewhere:
        gone = names.cap(names.plain(re.sub(r"\[\d+\]$", "", old["where"])))
        start += f" the {gone[:1].lower()}{gone[1:]} is no longer the weakest"
    else:
        start += f" {_the(new['label'])} first"
    if at_change and end is not None and end < at_change * 0.95:
        return f"{first} {start} and more only lowers the reserve, to {times(end)}."
    if at_change and end is not None and end < at_change * 1.05:
        named = f": {_the(new['label'])}" if elsewhere else ","
        return f"{first} {start} and more gains nothing{named} at {times(end)}."
    if elsewhere:
        start += f" and {_the(new['label'])} first"
    return f"{first} {start}."


# The value that meets a goal


def step_for(low: float, high: float) -> float:
    """The fineness of a search between two limits: 1, 2 or 5 times a power of ten, at most
    a hundredth of the range."""
    most = (high - low) / 100
    ten = 10 ** math.floor(math.log10(most))
    return next(ten * m for m in (5, 2, 1) if ten * m <= most * 1.0000001)


def _judged(
    points: list[dict], key: str, only: str | None
) -> list[tuple[float, float | None, str]]:
    """(value, reserve, label of what sets it) in the order of the values."""
    all_lines = lines(points)
    if only:
        all_lines = [x for x in all_lines if any(only in (i, i.split(".")[0]) for i in x["ids"])]
    out = []
    for i, p in enumerate(points):
        ranked = [] if p.get("gap") else _lowest(all_lines, i)
        reserve, k = ranked[0] if ranked else (None, None)
        out.append((p["at"][key], reserve, all_lines[k]["label"] if ranked else ""))
    return sorted(out, key=lambda x: x[0])


def nearer(
    points: list[dict],
    key: str,
    low: float,
    high: float,
    goal: float = GOAL,
    want: str = "smallest",
    only: str | None = None,
) -> float | None:
    """The value worth testing next in the search, or None once it is found."""
    tried = {p["at"][key] for p in points}
    for x in spaced(low, high, 7):
        if not any(abs(x - y) < 1e-9 for y in tried):
            return x
    found = _judged(points, key, only)
    if want == "largest":
        found = found[::-1]
    step = step_for(low, high)
    passing = next((i for i, (_, r, _) in enumerate(found) if r is not None and r >= goal), None)
    if passing is None:
        # Nothing reaches it. Look closer round the best, to say how near it comes.
        best = max(
            (i for i, x in enumerate(found) if x[1] is not None),
            key=lambda i: found[i][1],
            default=None,
        )
        if best is None or len(points) >= 12:
            return None
        sides = [found[i][0] for i in (best - 1, best + 1) if 0 <= i < len(found)]
        far = max(sides, key=lambda x: abs(x - found[best][0]))
        if abs(far - found[best][0]) <= (high - low) / 12:
            return None
        return _on_step((far + found[best][0]) / 2, step, tried)
    if passing == 0:
        return None
    a, b = found[passing - 1][0], found[passing][0]
    if abs(b - a) <= step * 1.5:
        return None
    return _on_step((a + b) / 2, step, tried)


def _on_step(x: float, step: float, tried: set) -> float | None:
    x = _tidy(round(x / step) * step)
    return None if any(abs(x - y) < step / 2 for y in tried) else x


def best(
    points: list[dict],
    variable: dict,
    low: float,
    high: float,
    goal: float = GOAL,
    want: str = "smallest",
    only: str | None = None,
) -> dict:
    """The answer of the search: {found: value or None, headline, sides: [text]}."""
    key, unit = variable["key"], variable["unit"]
    judged = _judged(points, key, only)
    order = judged if want == "smallest" else judged[::-1]
    passing = next((i for i, (_, r, _) in enumerate(order) if r is not None and r >= goal), None)
    label = variable["label"][:1].lower() + variable["label"][1:].replace(", ", " ")
    of = f" for {_the(names.plain(only))}" if only else ""
    wanted = f"a reserve of at least {goal:g}{of}"
    if passing is None:
        known = [x for x in judged if x[1] is not None]
        if not known:
            return {"found": None, "headline": "No value could be tested.", "sides": []}
        x, r, by = max(known, key=lambda k: k[1])
        head = f"No {label} from {amount(low, unit)} to {amount(high, unit)} gives {wanted}."
        said = f"The best found is at {amount(x, unit)}: {_the(by)}, at {r:.3g}×."
        return {"found": None, "headline": head, "sides": [said]}
    x, r, by = order[passing]
    head = f"{names.cap(want)} {label} with {wanted}: {amount(x, unit)}."
    sides = [f"At {amount(x, unit)}: {_the(by)}, at {r:.3g}×."]
    if passing == 0:
        sides.append("It is the end of the range, so a value beyond it may do as well.")
    else:
        y, s, bad = order[passing - 1]
        if s is None:
            sides.append(f"At {amount(y, unit)} it cannot be made or worked out.")
        else:
            sides.append(f"At {amount(y, unit)}: {_the(bad)}, at {s:.3g}×.")
    return {"found": x, "headline": head, "sides": sides}


# Two values at once


def map_sentence(points: list[dict], across: dict, up: dict) -> str:
    """What the map says at the present value of each side."""
    out = []
    for fixed, moving in ((up, across), (across, up)):
        row = [p for p in points if abs(p["at"][fixed["key"]] - fixed["now"]) < 1e-9]
        row.sort(key=lambda p: p["at"][moving["key"]])
        if len(row) < 2:
            continue
        all_lines = lines(row)
        xs = _xs(row, moving["key"])
        ranked = [_lowest(all_lines, i) for i in range(len(row))]
        low = [r[0][0] if r else None for r in ranked]
        found = crossings(xs, all_lines)
        at = f"At {amount(fixed['now'], fixed['unit'])}"
        known = [v for v in low if v is not None]
        span = f"{amount(xs[0], moving['unit'])} to {amount(xs[-1], moving['unit'])}"
        if known and min(known) >= 1:
            out.append(f"{at} {HOLDS} from {span}.")
        elif known and max(known) < 1:
            out.append(f"{at} something fails everywhere from {span}.")
        elif found:
            x, rising = found[0]["x"], not found[0]["up"]
            i = next(i for i, v in enumerate(low) if v is not None and v < 1 and
                     (xs[i] > x if rising else xs[i] < x))  # fmt: skip
            first = _the(all_lines[ranked[i][0][1]]["label"])
            if rising:
                out.append(f"{at} it takes {amount(x, moving['unit'])}, then {first}.")
            else:
                out.append(f"{at}, from {amount(x, moving['unit'])} {HOLDS}; below, {first}.")
    return " ".join(out)


def recommended(points: list[dict], variable: dict) -> float | None:
    """The value that the sentence names as where every checked failure begins, or stops, to
    stay above 1×: to three figures, as it is said. None where the sentence names none."""
    all_lines = lines(points)
    low = [r[0][0] for i in range(len(points)) if (r := _lowest(all_lines, i))]
    if not low or not min(low) < 1 <= max(low):
        return None
    found = crossings(_xs(points, variable["key"]), all_lines)
    return float(f"{found[0]['x']:.3g}") if found else None


def summary(points: list[dict], variable: dict) -> dict:
    """All that is drawn and said about one value swept."""
    points = sorted(points, key=lambda p: p["at"][variable["key"]])
    all_lines = lines(points)
    shown = chosen(all_lines, len(points))
    seen = [set(p["missed"]) for p in points if "missed" in p]
    return {
        "x": _xs(points, variable["key"]),
        "lines": [all_lines[k] for k in shown],
        "low": [r[0][0] if (r := _lowest(all_lines, i)) else None for i in range(len(points))],
        "gaps": [p.get("gap") for p in points],
        "sentence": sentence(points, variable) if points else "",
        "recommend": recommended(points, variable),
        "missed": sorted(set.intersection(*seen)) if seen else [],
        "missed_some": sorted(set.union(*seen) - set.intersection(*seen)) if seen else [],
    }


def compare(points: list[dict], part: str) -> dict:
    """One part in each of several materials: a row for each, the best first, and what they say.

    `points` are those of `point` with "material" and "now" added. A material for which more
    could not be assessed than for the others is never named as the best: what was not looked
    at does not count as holding.
    """
    everywhere = [set(p["missed"]) for p in points if "missed" in p]
    common = set.intersection(*everywhere) if everywhere else set()
    rows = []
    for p in points:
        found = sorted(
            (r["reserve"], _unnumbered(r["title"])) for r in p.get("results", {}).values()
        )
        whole = found and not p.get("gap")
        missed = sorted(set(p.get("missed", [])) - common)
        rows.append(
            {
                "material": p["material"],
                "now": bool(p.get("now")),
                "reserve": found[0][0] if whole else None,
                "by": found[0][1] if whole else "",
                "more": len(missed),
                "missed": missed,
                "note": "" if whole else p.get("gap", "nothing could be assessed"),
            }
        )
    rows.sort(key=lambda r: (r["reserve"] is None, -(r["reserve"] or 0), r["material"]))
    table = [["Material", "Lowest reserve (×)", "Set by", "Also not assessed", "Note"]]
    for r in rows:
        low = "" if r["reserve"] is None else f"{r['reserve']:.3g}"
        table.append([r["material"], low, r["by"], "; ".join(r["missed"]), r["note"]])
    fair = [r for r in rows if r["reserve"] is not None and not r["more"]]
    said = [f"No material could be tested for the {part}."]
    alike = {(times(r["reserve"]), r["by"]) for r in fair}
    if len(fair) > 1 and len(alike) == 1:
        low, by = alike.pop()
        said = [f"The {part}'s material changes nothing here: {_the(by)}, at {low} with each."]
    elif fair and fair[0]["reserve"] < 1:
        said = [f"No material tried for the {part} keeps every failure that was checked above 1×."]
    elif fair:
        best = fair[0]
        tied = [r["material"] for r in fair if times(r["reserve"]) == times(best["reserve"])]
        if len(tied) > 2:
            low = times(best["reserve"])
            said = [f"For the {part}, {len(tied)} materials come out the same, at {low}."]
        else:
            who = " and ".join(tied)
            said = [f"For the {part}, {who} keeps the most: {times(best['reserve'])}."]
    partly = sum(1 for r in rows if r["reserve"] is not None and r["more"])
    if partly:
        one = "1 material has" if partly == 1 else f"{partly} materials have"
        said.append(f"{one} more that could not be assessed, and is not counted as best.")
    said.append("Materials named for a joint or a gear pair stay as they are.")
    return {
        "rows": rows,
        "sentence": " ".join(said),
        "table": table,
        "csv": to_csv(table),
        "missed": sorted(common),
    }


def table(points: list[dict], variable: dict) -> list[list[str]]:
    """The sweep as rows of text, the first of them the heads."""
    points = sorted(points, key=lambda p: p["at"][variable["key"]])
    all_lines = lines(points)
    shown = chosen(all_lines, len(points))
    unit = {"degC": "°C", "N*m": "N·m"}.get(variable["unit"], variable["unit"])
    head = [f"{variable['label']} ({unit})", "Lowest reserve (×)", "Set by"]
    head += [f"{all_lines[k]['label']} (×)" for k in shown] + ["Note"]
    rows = [head]
    for i, p in enumerate(points):
        ranked = _lowest(all_lines, i)
        row = [f"{p['at'][variable['key']]:g}"]
        row += [f"{ranked[0][0]:.3g}", all_lines[ranked[0][1]]["label"]] if ranked else ["", ""]
        row += [
            "" if all_lines[k]["values"][i] is None else f"{all_lines[k]['values'][i]:.3g}"
            for k in shown
        ]
        rows.append([*row, p.get("gap", "")])
    return rows


def to_csv(rows: list[list[str]]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()
