"""What "good" means for a design, kept in the setup as [target], and whether it is met.

    [target]
    reserve = 1.5          # every failure that was checked has at least this reserve ...
    share = 90             # ... in this per cent of the samples
    printed_mass = "150 g" # the printed parts weigh at most this together
    mass = "400 g"         # all parts weigh at most this together

The answer is "met", "not met" or "can't say". Something that was not assessed could fail, so
with it a reserve target is never met. It can still be not met: what was not looked at cannot
raise the reserve of what was. Masses are the typical ones; their spread is not judged.
"""

from __future__ import annotations

import numpy as np

from . import units
from .model import GROUND

MET, NOT, UNSURE = "met", "not met", "can't say"
_KEYS = ("reserve", "share", "printed_mass", "mass")
_MASSES = {"printed_mass": "Printed parts", "mass": "All parts"}


def read(reader, raw) -> dict | None:
    """The [target] table, or None; mistakes go to the load case's `reader`."""
    if raw is None:
        return None
    table = reader.table(raw, "[target]")
    reader.keys(table, _KEYS, "[target]")
    out: dict = {}
    for key in ("reserve", "share"):
        if key not in table:
            continue
        value = table[key]
        ok = isinstance(value, int | float) and not isinstance(value, bool) and value > 0
        if not ok or (key == "share" and value > 100):
            most = " and at most 100" if key == "share" else ""
            reader.error(f"[target].{key}", f"must be a number above zero{most}")
        else:
            out[key] = float(value)
    if ("reserve" in table) != ("share" in table):
        said = "give both reserve and share, such as reserve = 1.5 and share = 90"
        reader.error("[target]", said)
    for key in _MASSES:
        if key not in table:
            continue
        try:
            value = units.parse(str(table[key]), units.MASS, f"[target].{key}").si
        except units.UnitError as error:
            reader.errors.append(str(error))
            continue
        if value > 0:
            out[key] = value
        else:
            reader.error(f"[target].{key}", "must be above zero")
    if not table:
        reader.error("[target]", "is empty: give a reserve and a share, or a mass")
    return out


def shares(ctx, ranking) -> tuple[list, list]:
    """(modes that rest on given values, modes that rest on an unconfirmed guess)."""
    works = ranking.works
    modes = [s.mode for s in ranking.standings]
    modes += [m for c in (works.checks if works else []) for m in (c.mode, *c.also)]
    found = list({m.id: m for m in modes}.values())
    return [m for m in found if not m.guessed], [m for m in found if m.guessed]


def _below(modes: list, goal: float, n: int) -> np.ndarray:
    """In which samples some mode has less than `goal` in reserve. The first of a mode's
    values is the typical one and is not a sample."""
    out = np.zeros(n, bool)
    for mode in modes:
        out |= ~(mode.reserve[1:] >= goal * (1 - 1e-9))
    return out


def _reserve_row(ctx, ranking, goal: float, share: float) -> dict:
    from . import names  # it reads the load case, which reads this

    n = ctx.sampler.n - 1
    works = ranking.works
    what = f"Reserve at least {goal:g}× in {share:g}% of samples"
    firm, guessed = shares(ctx, ranking)
    gaps = [*ranking.not_assessed, *(works.gaps if works else [])]
    gaps = list({(g.where, g.title): g for g in gaps}.values())
    gaps_said = [f"{names.cap(names.plain(g.where))}: {g.title}" for g in gaps]
    row = {"key": "reserve", "what": what, "share": None, "gaps": gaps_said}

    def say(state: str, said: str) -> dict:
        return {**row, "state": state, "said": said}

    if works and works.state == "no":
        return say(NOT, "The machine does not work as it is set up.")
    if ctx.motion.blocked or n < 1 or not (firm or guessed):
        return say(UNSURE, "The loads could not be worked out, so nothing was checked.")
    holds = 100 * float(np.mean(~_below(firm, goal, n)))
    row["share"] = round(holds, 1)
    reached = f"It holds in {int(holds * 10) / 10:g}% of samples"
    if holds < share - 1e-9:
        if any(g.loads_missing for g in gaps):
            return say(UNSURE, f"{reached}, but a load is left out, so this may be wrong.")
        return say(NOT, f"{reached}.")
    also = 100 * float(np.mean(~_below([*firm, *guessed], goal, n)))
    if also < share - 1e-9:
        return say(UNSURE, f"{reached}, but not if a guess about the design is right.")
    if gaps or any(m.partial for m in firm):
        count = len(gaps) or 1
        things = "1 thing was" if count == 1 else f"{count} things were"
        return say(UNSURE, f"{reached} of what was checked, but {things} not assessed.")
    return say(MET, f"{reached}.")


def masses(ctx) -> dict:
    """{"mass": kg of all parts, "printed_mass": kg of the printed ones}; None where a part
    that counts has no mass, or for the printed ones no material. With the parts missing."""
    total, printed = 0.0, 0.0
    unweighed: list[str] = []
    unknown: list[str] = []
    for name, body in ctx.mech.bodies.items():
        if name == GROUND:
            continue
        material = ctx.library.get(body.material) if body.material else None
        if body.mass is None:
            unweighed.append(name)
            if material is None or material.printed:
                unknown.append(name)
            continue
        total += body.mass.nominal
        if material is None:
            unknown.append(name)
        elif material.printed:
            printed += body.mass.nominal
    return {
        "mass": None if unweighed else total,
        "printed_mass": None if unknown else printed,
        "lacking": {"mass": unweighed, "printed_mass": unknown},
    }


def judge(ctx, ranking) -> dict | None:
    """{"state", "rows": [{"key", "what", "state", "said", ...}]}, or None without targets."""
    target = getattr(ctx.mech, "target", None)
    if not target:
        return None
    rows = []
    if "reserve" in target:
        rows.append(_reserve_row(ctx, ranking, target["reserve"], target["share"]))
    from . import names

    found = masses(ctx)
    for key, who in _MASSES.items():
        if key not in target:
            continue
        limit, have = target[key], found[key]
        what = f"{who} at most {grams(limit)}"
        if have is None:
            parts = ", ".join(names.plain(p) for p in found["lacking"][key][:4])
            said = f"Not every part has a mass and a material: {parts}."
            rows.append({"key": key, "what": what, "state": UNSURE, "said": said})
            continue
        state = MET if have <= limit * (1 + 1e-9) else NOT
        said = f"They weigh {grams(have)}."
        rows.append({"key": key, "what": what, "state": state, "said": said})
    states = {r["state"] for r in rows}
    state = NOT if NOT in states else UNSURE if UNSURE in states else MET
    return {"state": state, "rows": rows}


def grams(kg: float) -> str:
    g = kg * 1000
    return f"{g:,.0f} g" if g >= 100 else f"{g:.3g} g"
