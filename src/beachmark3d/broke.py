"""It broke: what broke and when, and what the test has to say to that.

Three questions, each with a number. Did the test see it coming? What would each input have to
be, alone, for it to happen then? What does the test not look at there? No input is picked out
as the one to blame: with the few samples that match a break, chance would pick for us.
"""

from __future__ import annotations

import copy
import math
from dataclasses import replace

import numpy as np

from . import loadcase as loadcases
from . import names, solver, units
from .api import InputError, assess
from .checks.base import Context
from .checks.run import run_checks
from .model import Mechanism, Origin, Value
from .sampling import Sampler

HOUR = 3600.0
SAMPLES = 1000
# An input that would have to be more than this many times off is not listed.
REACH = 30.0
# A break "then" is one within this factor of the time given.
NEAR = 1.5
MOST_ROWS = 8

# how -> (the kinds of failure it can be, what the part is said to do)
HOW = {
    "worn": (("wear",), "wears out"),
    "cracked": (("fatigue", "overload"), "cracks"),
    "snapped": (("overload", "fatigue"), "snaps"),
    "bent": (("overload",), "bends"),
    "softened": (("heat",), "softens"),
    "loose": (("overload", "fatigue", "function"), "comes loose"),
    "jammed": (("works",), "jams"),
}
_ALWAYS = (
    "a knock or a drop",
    "heat, damp or dirt around it",
    "a part that was not as drawn, or put together wrongly",
)


class _Times(Sampler):
    """Typical values with one input a number of times as large."""

    def __init__(self, key: str, factor: float):
        super().__init__(0)
        self.key, self.factor = key, factor

    def draw(self, key: str, value: Value) -> np.ndarray:
        out = super().draw(key, value)
        return out * self.factor if key == self.key else out


def places(mech: Mechanism, modes: list, where: str) -> list:
    """The failures at a joint, gear pair or part."""
    return [m for m in modes if where in (m.where, m.part)]


def ask(
    mech: Mechanism,
    loadcase: dict,
    where: str,
    how: str,
    low: float,
    high: float | None = None,
    *,
    samples: int = SAMPLES,
    steps: int = 72,
    **given,
) -> dict:
    """What to say of a break at `where`, of the kind `how`, after `low` hours of running, or
    between `low` and `high`. `given` are `api.assess`'s folder, masses and shapes."""
    if how not in HOW:
        raise InputError(f"say how it failed: {', '.join(HOW)}")
    if not (low > 0 and (high is None or high >= low) and math.isfinite(high or low)):
        raise InputError("say when it broke, as hours of running above zero")
    drawn = copy.deepcopy(mech)
    ctx, modes, missed = assess(mech, loadcase, Sampler(samples, 1), steps, compare=False, **given)
    mech, motion = ctx.mech, ctx.motion
    if motion.blocked:
        raise InputError("The mechanism cannot move as drawn, so it cannot be tested.")
    when = math.sqrt(low * (high or low))
    span = (low, high) if high and high > low else (low / NEAR, low * NEAR)
    kinds, verb = HOW[how]
    there = places(mech, modes, where)
    if how == "loose":  # only what is held by a screw or a press can come loose
        held = {n for n, i in mech.interfaces.items() if i.kind in ("screw", "press_fit")}
        there = [m for m in there if m.where in held]
    # The first kind that is checked there: a crack is looked for before an overload.
    found = next((f for k in kinds if (f := [m for m in there if m.kind == k])), [])

    def lives(mode):
        return mode.cycles[1:] * motion.period / HOUR

    def counted(mode):
        life = lives(mode)
        within = int(np.sum((life >= span[0]) & (life <= span[1])))
        return within, int(np.sum(life < (high or low)))

    out = {
        "where": where,
        "how": how,
        "low": low,
        "high": high,
        "samples": samples,
        "mode": None,
        "rows": [],
        "take": None,
    }
    if not found:
        out["seen"] = False
        out["answer"] = (
            f"The test does not look at this: it has no check for how {names.plain(where)} {verb}."
        )
        out["unlooked"] = _unlooked(mech, missed, where, how)
        return out

    mode = max(found, key=lambda m: (counted(m)[1], -float(np.median(m.reserve))))
    within, before = counted(mode)
    out["mode"] = mode.id
    out["title"] = names.of_failure(mode.where, mode.title, mode.id)
    out["within"], out["before"] = within, before
    at_once = mode.kind in ("overload", "works")
    if at_once:
        # These happen on the first cycle or not at all.
        out["before"] = before = int(np.sum(mode.reserve[1:] < 1))
        out["within"] = before
    out["seen"] = before > 0 or within > 0
    out["answer"] = _answer(mode, verb, lives(mode), out, span, at_once)
    usual, checked, _ = assess(drawn, loadcase, Sampler(0), steps, compare=False, **given)
    out["rows"] = _rows(usual, mode, checked, when)
    out["unlooked"] = _unlooked(mech, missed, where, how)
    if mode.kind == "wear":
        out["take"] = _take(ctx, mode, low, high, when)
    return out


def _hours(x: float) -> str:
    return f"{float(f'{x:.2g}'):,.0f} h" if x >= 10 else f"{x:.2g} h"


def _answer(mode, verb, life, out, span, at_once) -> str:
    n = f"{out['samples']:,}"
    what = out["title"][0].lower() + out["title"][1:]
    before = out["before"]
    until = out["high"] or out["low"]
    if at_once:
        if before:
            said = f"Yes: in {before:,} of {n} samples the loads are enough for this at once"
            return f"{said}: {what}."
        return f"No. In none of {n} samples are the loads enough for this: {what}."
    if out["seen"]:
        return (
            f"Yes: it {verb} between {_hours(span[0])} and {_hours(span[1])} in "
            f"{out['within']:,} of {n} samples, and before {_hours(until)} in {before:,}."
        )
    first = float(life.min())
    said = f"No. In none of {n} samples does this happen before {_hours(until)}: {what}."
    if math.isfinite(first):
        said += f" The earliest is at {_hours(first)}."
    return said


def _group(key: str) -> int:
    """The order the rows stand in, which says nothing of how likely each is."""
    ends = ("wear_rate", "friction", "wear_limit")
    if key.startswith("load."):
        return 0
    for i, end in enumerate(ends):
        if key.endswith(end):
            return 1 + i
    return 4


def _rows(ctx: Context, mode, modes: list, when: float) -> list[dict]:
    """What each input would have to be, alone, for this to happen after `when` hours."""
    mech, records = ctx.mech, ctx.sampler.records
    # Sizes are known from the drawing, so they are not asked about.
    keys = [
        k
        for k in mode.inputs
        if k in records and not k.endswith((".d", ".length", ".width", ".thickness"))
    ]
    keys += [k for k in records if k.startswith("load.") or k.endswith(".friction")]
    keys = sorted(dict.fromkeys(keys), key=lambda k: (_group(k), k))
    duty = replace(mech.duty, life=Value(when * HOUR, "h", Origin.USER))
    machine = replace(mech, duty=duty)
    stall = next((float(m.reserve[0]) for m in modes if m.id == "drive.stall"), None)

    def margin(key: str, factor: float) -> float | None:
        """The log of the reserve at `when` hours with `key` `factor` times as large."""
        sampler = _Times(key, factor)
        motion = ctx.motion
        if key.startswith("load.") or key.endswith((".friction", ".mass")):
            path = motion.path
            try:
                motion = solver._solve(machine, sampler, ctx.library, path)
                if path.ends:
                    motion.ends = solver._solve(machine, sampler, ctx.library, path.ends)
            except solver.SolveError:
                return None
        found, _ = run_checks(Context(machine, motion, sampler, ctx.library), leave_out=False)
        for m in found:
            if m.id == mode.id:
                x = float(m.reserve[0])
                return max(-50.0, min(50.0, math.log(x))) if x > 0 else -50.0
        return None

    rows = []
    for key in keys:
        value = records[key].value
        if not value.nominal > 0 or key == "duty.ambient":
            continue
        factor = _solved(lambda f, key=key: margin(key, f))
        if factor is None:
            continue
        rows.append(_row(key, value, factor, stall))
        if len(rows) == MOST_ROWS:
            break
    return rows


def _solved(margin) -> float | None:
    """The factor between 1/REACH and REACH at which `margin` is zero, nearest to 1 by its
    end, or None. Regula falsi on the logarithm of the factor, halving a side that sticks."""
    here = margin(1.0)
    if here is None:
        return None
    if abs(here) < 0.005:
        return 1.0
    for end in (REACH, 1 / REACH):
        there = margin(end)
        if there is None or (there > 0) == (here > 0):
            continue
        a, fa, b, fb = 0.0, here, math.log(end), there
        side = 0
        for _ in range(25):
            x = a - fa * (b - a) / (fb - fa)
            if max(abs(fa), abs(fb)) >= 50:
                x = (a + b) / 2
            fx = margin(math.exp(x))
            if fx is None:
                return None
            if abs(fx) < 0.005 or abs(b - a) < 0.005:
                return math.exp(x)
            if (fx > 0) == (fa > 0):
                a, fa = x, fx
                fb = fb / 2 if side == 1 else fb
                side = 1
            else:
                b, fb = x, fx
                fa = fa / 2 if side == -1 else fa
                side = -1
        return math.exp((a + b) / 2)
    return None


def _figure(x: float, unit: str) -> str:
    # No powers of ten: the inch display reads plain numbers only.
    if abs(x) >= 1e4:
        shown = f"{float(f'{x:.3g}'):,.0f}"
    elif 0 < abs(x) < 1e-3:
        shown = np.format_float_positional(x, precision=2, fractional=False, trim="-")
    else:
        shown = f"{x:.3g}"
    unit = unit.replace("mm3", "mm\u00b3").replace("N*m", "N\u00b7m").replace("/N/m", "/(N\u00b7m)")
    return f"{shown} {unit}".strip()


def _scale(unit: str) -> float:
    try:
        return units.parse_unit(unit)[0] if unit else 1.0
    except (ValueError, KeyError):
        return 1.0


def _row(key: str, value: Value, factor: float, stall: float | None) -> dict:
    scale = _scale(value.unit)
    now = value.nominal / scale
    need = now * factor
    times = factor if factor >= 1 else 1 / factor
    said = f"{times:.3g} times" + ("" if factor >= 1 else " less")
    known = ""
    if value.low is not None and value.high is not None:
        low, high = value.low / scale, value.high / scale
        known = f"{_figure(low, '')} to {_figure(high, value.unit)}"
        note = "within what is known" if low <= need <= high else "outside what is known"
    elif value.origin in (Origin.USER, Origin.DESIGN, Origin.GEOMETRY):
        known, note = "as given", "is that what it really was?"
    else:
        known, note = "assumed", "assumed by the program"
    if key.endswith("wear_limit"):
        note = "is that how much it had worn when it was noticed?"
    if key.startswith("load.") and stall is not None and factor > stall > 0:
        note = f"a steady load above about {_figure(now * stall, value.unit)} stalls the motor"
    return {
        "key": key,
        "label": names.of_input(key),
        "need": _figure(need, value.unit),
        "times": said,
        "now": _figure(now, value.unit),
        "range": known,
        "note": note,
        "factor": factor,
    }


def _unlooked(mech: Mechanism, missed: list, where: str, how: str) -> list[str]:
    """What could have done it and the test does not look at."""
    out = []
    body = mech.bodies.get(where)
    joint = mech.joints.get(where)
    parts = [body] if body else []
    if joint:
        parts = [mech.bodies[b] for b in (joint.parent, joint.child) if b in mech.bodies]
    library = None
    if how in ("cracked", "snapped", "bent", "loose"):
        from .library import Library

        library = Library.load()
    if library and any(b.material and library.get(b.material).printed for b in parts):
        out.append("print layers that did not bond")
    out += _ALWAYS
    about = {where, *(b.name for b in parts)}
    for gap in missed:
        if about & {gap.where, *gap.names}:
            said = f"not assessed here: {gap.title}"
            if said not in out:
                out.append(said)
    duty = mech.duty
    if how == "softened" and duty and not duty.rests_for:
        out.append("runs and rests, which are not given: it is taken to run without a stop")
    return out


def _take(ctx: Context, mode, low: float, high: float | None, when: float) -> dict | None:
    """The wear rate that this break would mean, as a change to the setup."""
    key = next((k for k in mode.inputs if k.endswith("wear_rate")), None)
    life = float(mode.cycles[0]) * ctx.motion.period / HOUR
    if key is None or key not in ctx.sampler.records or not math.isfinite(life):
        return None
    value = ctx.sampler.records[key].value
    unit = value.unit or "mm3/N/m"
    rate = value.nominal / _scale(unit) * life / when
    least = min(rate * when / (high or low), rate * 0.75)
    most = max(rate * when / low, rate / 0.75)

    def written(x):
        return f"{x:.3g} {unit}"

    table = "gear" if mode.where in ctx.mech.gears else "joint"
    return {
        "path": [table, mode.where, "wear_rate"],
        "value": {"value": written(rate), "low": written(least), "high": written(most)},
        "label": "Take the wear rate from this break",
        "times": life / when,
        "warning": "This puts all of the blame on the wear rate.",
    }


def form(mech: Mechanism, loadcase: dict) -> dict:
    """The joints, gear pairs and parts that something can be said of."""
    try:
        mech = loadcases.apply(mech, loadcase)
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    found = [*mech.interfaces, *mech.gears, *(b for b in mech.bodies if b != "ground")]
    return {"places": [{"name": n, "label": names.cap(names.plain(n))} for n in found]}
