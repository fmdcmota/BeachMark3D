"""Play at the output: how loose it is, from the clearance of its joints and their wear.

With the drive held, each joint is moved by its play in each direction across it in turn, and
the output's movement is read from the constraint rows of the mechanism. Play is small against
the parts, so the movements add: all at once in the worst case, and root sum of squares as a
likely figure. Near a dead point the movement does not go straight with the play, and nothing is
said there.
"""

from __future__ import annotations

import math

import numpy as np

from . import names, solver
from .api import InputError, assess
from .checks.pin import fit
from .kinematics import LOCKED
from .model import Mechanism
from .results import MissingInput
from .sampling import Sampler

HOUR = 3600.0
# The mechanism is too near a dead point where its weakest hold falls to this share of usual.
NEAR_DEAD = 0.05
_WEAR = ("bush_wear", "pin_wear", "slider_wear")


def _played(ctx, modes, hours: float) -> tuple[list[dict], list[str]]:
    """The joints with play, and those for which it is not known."""
    mech, motion = ctx.mech, ctx.motion
    found, unknown = [], []
    for name, item in mech.interfaces.items():
        joint = mech.joints.get(name)
        if joint is None or item.kind not in ("plain_pin", "slider") or joint.kind == "rides":
            continue
        try:
            figures = fit(ctx, item).figures
            play = max(figures["clearance"][0] - figures["lost in printing"][0], 0.0)
        except MissingInput:
            unknown.append(name)
            play = None
        ids = {f"{name}.{kind}" for kind in _WEAR}
        cycles = hours * HOUR / motion.period
        worn = sum(float(m.figures["depth per cycle"][0]) for m in modes if m.id in ids) * cycles
        checked = any(m.id in ids for m in modes)
        if play is None and not worn > 0:
            continue
        length = item.dims.get("length")
        found.append(
            {
                "joint": name,
                "slides": item.kind == "slider",
                "play": float(play or 0.0),
                "fits": play is not None,
                "worn": float(worn),
                "checked": checked,
                "length": float(length.nominal) if length else None,
            }
        )
    return found, unknown


def _rows_at(link, joint: str) -> tuple[list[int], list[int]]:
    """The rows that hold a joint across its axis, and those that stop it tipping."""
    i = next((i for i, j in enumerate(link.joints) if j.name == joint), None)
    if i is None:
        return [], []
    translate, rotate = LOCKED[link.joints[i].kind]
    across = [k for k, r in enumerate(link.rows) if r[0] == "T" and r[1] == i and r[2] in (0, 1)]
    tipping = [k for k, r in enumerate(link.rows) if r[0] == "R" and r[1] == i and r[2] in (0, 1)]
    return across, tipping


def look(
    mech: Mechanism, loadcase: dict, hours: float | None = None, *, steps: int = 72, **given
) -> dict:
    """The play at the output after `hours` of running. `given` are `api.assess`'s."""
    ctx, modes, _ = assess(mech, loadcase, Sampler(0), steps, compare=False, **given)
    mech, motion = ctx.mech, ctx.motion
    if motion.blocked:
        raise InputError("The mechanism cannot move as drawn, so its play cannot be found.")
    if not mech.output:
        raise InputError("Say which joint the machine is for, as the output in the setup.")
    hours = mech.duty.life.nominal / HOUR if hours is None else float(hours)
    if not (hours >= 0 and math.isfinite(hours)):
        raise InputError("Give the hours of running, nought or more.")
    joints, unknown = _played(ctx, modes, hours)
    if not any(j["play"] + j["worn"] > 0 for j in joints):
        raise InputError("No joint has a clearance to go by. Give the clearance of the joints.")

    path = motion.path
    link, cycle = path.link, path.cycle
    out_i = next((i for i, j in enumerate(link.joints) if j.name == mech.output.joint), None)
    if out_i is None:
        raise InputError("The output joint does not move by itself, so it has no play to show.")
    slides = mech.joints[mech.output.joint].kind == "prismatic"
    rows = cycle["slip" if slides else "spin"][:, out_i]  # (T, 6G): output speed per speed
    jac = solver._tilted(link, cycle, np.ones(len(link.gears)))  # (T, rows, 6G)
    size = 6 * link.n
    u, sing, vt = np.linalg.svd(jac, full_matrices=False)
    weakest = sing[:, size - 1] if sing.shape[1] >= size else np.zeros(len(jac))
    usual = float(np.median(weakest))
    good = weakest > NEAR_DEAD * usual
    inverse = np.divide(1.0, sing, out=np.zeros_like(sing), where=sing > 1e-9 * sing[:, :1])
    # o . pinv(J): how far the output moves for each row being out by one.
    gain = np.einsum("tj,tkj,tk,trk->tr", rows, vt, inverse, u)

    times = cycle["time"]
    steps_done = len(times)
    worst, squares = np.zeros(steps_done), np.zeros(steps_done)
    table = []
    for j in joints:
        across, tipping = _rows_at(link, j["joint"])
        if not across:
            continue
        shift = np.linalg.norm(gain[:, across], axis=1)
        tip = np.zeros(steps_done)
        if j["slides"] and j["length"] and tipping:
            # Its two ends can each go to either side, so it tips play / length both ways.
            tip = 2 * np.linalg.norm(gain[:, tipping], axis=1) / j["length"]
        each = np.maximum(shift, tip)  # it shifts across by its play or tips by it, not both
        new, later = each * j["play"], each * (j["play"] + j["worn"])
        worst += later
        squares += later**2
        table.append(
            {
                "joint": j["joint"],
                "play": j["play"],
                "fits": j["fits"],
                "worn": j["worn"],
                "wear_checked": j["checked"],
                "new": new,
                "later": later,
            }
        )
    if not good.any():
        raise InputError("It is at or near a dead point all the way, so its play cannot be found.")
    new_worst = sum((row["new"] for row in table), np.zeros(steps_done))
    scale, unit = (1000.0, "mm") if slides else (180 / math.pi, "deg")
    most = int(np.argmax(np.where(good, worst, -1)))
    out = {
        "output": mech.output.joint,
        "unit": unit,
        "hours": hours,
        "at": [float(t / cycle["period"]) for t in times],
        "worst": [float(x * scale) if g else None for x, g in zip(worst, good, strict=True)],
        "new": float(new_worst[good].max() * scale),
        "most": float(worst[most] * scale),
        "likely": float(math.sqrt(squares[most]) * scale),
        "most_at": float(times[most] / cycle["period"]),
        "rows": sorted(
            (
                {
                    "joint": row["joint"],
                    "play": row["play"] * 1000 if row["fits"] else None,
                    "worn": row["worn"] * 1000,
                    "wear_checked": row["wear_checked"],
                    "share": float(row["later"][most] / worst[most]) if worst[most] > 0 else 0.0,
                    "gives": float(row["later"][most] * scale),
                }
                for row in table
            ),
            key=lambda r: -r["gives"],
        ),
        "unknown": unknown,
        "refused": int((~good).sum()),
        "gears": sorted(mech.gears),
        "screws": sorted(n for n, i in mech.interfaces.items() if i.kind == "power_screw"),
        "bearings": sorted(n for n, i in mech.interfaces.items() if i.kind == "rolling_bearing"),
    }
    out["sentence"] = sentence(out)
    return out


def sentence(found: dict) -> str:
    unit = "mm" if found["unit"] == "mm" else "degrees"
    what = names.plain(found["output"])
    hours = f"{found['hours']:,.0f} hours" if found["hours"] >= 1 else "no running"
    more = "at least " if found["unknown"] or found["gears"] or found["screws"] else ""
    most, likely, new = (f"{found[key]:.2g}" for key in ("most", "likely", "new"))
    said = f"After {hours} there is {more}{most} {unit} of play at the {what} at its loosest"
    said += "." if likely == most else f", and {likely} {unit} is more likely."
    if new not in (most, likely):
        said += f" New, it has up to {new} {unit}."
    return said
