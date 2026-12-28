"""If it jams: how hard the motor pushes when something blocks the output, and what that does.

A what-if, never part of the verdict. The obstacle takes the place of the largest load that
works against the motion on the output. At each step of the cycle the loads are solved with
that load as given and doubled; the motor's effort goes straight with it, so the two say at
what force the effort reaches the stall torque. The loads are then solved once more with that
force at each step, and the checks of strength are run on them.
"""

from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np

from .. import names, solver
from ..api import InputError, assess
from ..model import GROUND, Load, Mechanism, Origin, Value
from ..sampling import Sampler
from .base import Context
from .motor import _Torque
from .run import run_checks

# The most that is printed, as a multiple of the given load. Beyond it the force rests on
# the friction and the flex, which nobody knows.
MOST = 20.0
# A step where a newton of obstacle asks under this share of the most from the motor.
SLACK = 1e-3
# The force is taken as found once the motor's effort is this near its stall torque.
CLOSE = 0.002
# The machine stands still when blocked, so it is moved this much slower: no inertia is left.
STILL = 1e-3


class _Oiled(Sampler):
    """Typical values, but friction at its low end: the less there is, the harder it jams."""

    def draw(self, key: str, value: Value) -> np.ndarray:
        if key.endswith("friction") and value.low:
            value = replace(value, nominal=value.low, low=None, high=None)
        return super().draw(key, value)


def look(mech: Mechanism, loadcase: dict, *, steps: int = 72, **given) -> dict:
    """What happens if the output is blocked. `given` are `api.assess`'s folder, masses and
    shapes. `mech` is changed."""
    drive = loadcase.get("drive", {})
    if not {"motor_torque", "motor_force"} & set(drive):
        servo_or_motor = "force" if _slides(mech, drive.get("joint")) else "torque"
        raise InputError(f"Give the motor's stall {servo_or_motor}.")
    ctx, modes, _ = assess(mech, loadcase, Sampler(0), steps, compare=False, **given)
    mech, motion = ctx.mech, ctx.motion
    if motion.blocked:
        raise InputError("The mechanism cannot move as drawn, so there is nothing to jam.")
    if mech.drive.effort is None:
        raise InputError("Give the motor's stall torque.")
    carrier, joint, put = _obstacle(mech)
    usual = {m.id: float(m.reserve[0]) for m in modes if _strength(m)}

    tried = [_jammed(ctx, carrier, Sampler, steps, put)]
    low = _jammed(ctx, carrier, _Oiled, steps, put)
    if low is not None and tried[0] is not None and _differs(low, tried[0]):
        tried.append(low)
    if tried[0] is None:
        raise InputError("Friction locks this machine, so the motor cannot push its output at all.")
    worst = min(tried, key=lambda t: (t["least"], -t["force"].max()))
    unit = carrier.size.unit or ("N*m" if carrier.kind == "moment" else "N")
    step = int(np.argmin(worst["force"]))
    rows = []
    for mode in sorted(worst["modes"], key=lambda m: float(m.reserve[0])):
        at = _when(mech, worst, mode)
        rows.append(
            {
                "id": mode.id,
                "where": mode.where,
                "part": mode.part,
                "title": mode.title,
                "reserve": _finite(mode.reserve[0]),
                "usual": _finite(usual.get(mode.id, np.inf)),
                "at": float(worst["time"][at] / worst["period"]),
                "capped": bool(worst["capped"][at]),
                "limits": mode.limits,
            }
        )
    shares = [float(t / worst["period"]) for t in worst["time"]]
    out = {
        "unit": unit,
        "load": carrier.name,
        "body": carrier.body,
        "output": joint,
        "given": None if put else float(carrier.size.nominal),
        "at": shares,
        "drive": [float(q) for q in worst["drive"]],
        "force": [float(f) for f in worst["force"]],
        "capped": [bool(c) for c in worst["capped"]],
        # Where the force is cut the machine is pushed harder than was checked.
        "cut": bool(worst["capped"].any()),
        "most": float(worst["most"]),
        "least_at": shares[step],
        "rows": rows,
        "friction": "low" if worst is not tried[0] else "typical",
        "typical_least": float(tried[0]["force"].min()),
        "energy": _energy(mech, motion),
        "unlooked": sorted(worst["unlooked"]),
        "stall": float(mech.drive.effort.nominal),
        "stall_unit": mech.drive.effort.unit,
    }
    out["sentence"] = sentence(out)
    return out


def _slides(mech: Mechanism, name) -> bool:
    joint = mech.joints.get(name)
    return joint is not None and joint.kind == "prismatic"


def _moved(mech: Mechanism, name: str) -> str:
    joint = mech.joints[name]
    return joint.parent if joint.child == GROUND else joint.child


def _obstacle(mech: Mechanism) -> tuple[Load, str, bool]:
    """(the load that stands for the obstacle, the output joint, whether it was put there)."""
    against = [x for x in mech.loads if x.direction == "against_motion"]
    if mech.output:
        joint = mech.output.joint
        moved = _moved(mech, joint)
        bodies = {moved, *mech.fixed_to(moved)}
        against = [x for x in against if x.body in bodies]
    elif against:
        body = max(against, key=lambda x: x.size.nominal).body
        joint = next(
            (n for n, j in mech.joints.items() if j.child == body and j.kind != "fixed"), ""
        )
        against = [x for x in against if x.body == body]
    else:
        raise InputError("Say which joint the machine is for, as the output in the setup.")
    if against:
        return max(against, key=lambda x: x.size.nominal), joint, False
    turns = not _slides(mech, joint)
    size = Value(1.0, "N*m" if turns else "N", Origin.DEFAULT)
    kind = "moment" if turns else "force"
    return Load("obstacle", _moved(mech, joint), size, kind=kind), joint, True


def _solved(ctx: Context, mech: Mechanism, path, sampler) -> tuple[Context, np.ndarray]:
    """The loads along `path`, and what the motor then has to give at each step, signed."""
    motion = solver._solve(mech, sampler, ctx.library, path)
    if path.ends:
        motion.ends = solver._solve(mech, sampler, ctx.library, path.ends)
    here = Context(mech, motion, sampler, ctx.library)
    teeth = _Torque(here)
    teeth._gear_friction()
    peaks = motion.peaks
    lost = teeth.lost[0] if teeth.rubbed else 0.0
    return here, (peaks.effort[0], np.broadcast_to(lost, peaks.effort[0].shape), peaks.jammed[0])


def _jammed(ctx: Context, carrier: Load, kind: type[Sampler], steps: int, put: bool) -> dict | None:
    """The blocked machine at each step, or None where friction locks all of it."""
    mech = copy.copy(ctx.mech)
    drive = mech.drive
    slow = {"speed": drive.speed * STILL, "effort": drive.effort}
    if drive.mode == "sweep":
        slow = {"stroke_time": drive.stroke_time / STILL}
    mech.drive = replace(drive, **slow)
    path = solver.trace(mech, steps)
    stall = float(drive.effort.nominal)
    base = float(carrier.size.nominal) or 1.0

    def fraction(p):
        return np.asarray(p.cycle["fraction"], float)

    own = fraction(path)
    every = own if not path.ends else np.concatenate([own, fraction(path.ends)])
    time = path.cycle["time"]
    drives = path.cycle["q"]
    if path.ends:
        time = np.concatenate([time, path.ends.cycle["time"]])
        drives = np.concatenate([drives, path.ends.cycle["q"]])
    order = np.argsort(time, kind="stable")  # the order of `Motion.peaks`
    every, time, drives = every[order], time[order], drives[order]
    at, keep = np.unique(every, return_index=True)

    def solve(force):
        """With `force`, one per step of `every`, on the obstacle."""
        top = float(force.max()) or base
        schedule = tuple(zip(at.tolist(), (force[keep] / top).tolist(), strict=True))
        size = replace(carrier.size, nominal=top, low=None, high=None)
        load = replace(carrier, size=size, schedule=schedule)
        mech.loads = [x for x in ctx.mech.loads if x.name != carrier.name] + [load]
        return _solved(ctx, mech, path, kind(0))

    ones = np.ones(len(every))
    _, (e1, lost1, j1) = solve(base * ones)
    _, (e2, lost2, j2) = solve(2 * base * ones)
    locked = j1 | j2
    if locked.all():
        return None
    e1, e2 = np.where(locked, 0.0, e1), np.where(locked, 0.0, e2)
    b = (e2 - e1) / base
    way = np.where(b < 0, -1.0, 1.0)
    # What the motor gives at force F is a + slope F.
    slope = np.abs(b) + (lost2 - lost1) / base
    a = way * e1 + lost1 - slope * base
    flat = locked | (np.abs(b) <= SLACK * np.abs(b).max()) | (slope <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        force = (stall - a) / np.where(flat, 1.0, slope)
    # An obstacle that was put there has no size of its own to count the limit in.
    usual = float(np.median(force[~flat])) if put and not flat.all() else 0.0
    most = MOST * max(base, usual)
    force = np.clip(np.where(flat, most, force), 0.0, most)
    # Friction is not quite straight in the loads, so go again from where this came out.
    for _ in range(3):
        here, (e, lost, j) = solve(force)
        short = stall - (way * np.where(j, 0.0, e) + lost)
        if np.abs(np.where(flat | j, 0.0, short)).max() <= CLOSE * stall:
            break
        force = np.where(
            flat | j, force, np.clip(force + short / np.where(flat, 1.0, slope), 0, most)
        )
    else:
        here, (e, lost, j) = solve(force)
    given = way * np.where(j, 0.0, e) + lost
    capped = (force >= most * (1 - 1e-9)) | flat
    modes, missed = run_checks(here)
    kept = [m for m in modes if _strength(m)]
    least = min((float(m.reserve[0]) for m in kept), default=np.inf)
    return {
        "force": force,
        "capped": capped,
        "most": most,
        "given": given,
        "time": time,
        "period": path.cycle["period"],
        "drive": drives,
        "motion": here.motion.peaks,
        "modes": kept,
        "least": least,
        "unlooked": {x.where for x in missed if x.where in mech.joints or x.where in mech.bodies},
    }


def _strength(mode) -> bool:
    """Whether it can happen in a few seconds of pushing: no wear, heat or cracking."""
    return mode.kind == "overload" or mode.id == "drive.gearbox"


def _differs(a: dict, b: dict) -> bool:
    return bool(np.abs(a["force"] - b["force"]).max() > 1e-6 * b["force"].max())


def _when(mech: Mechanism, found: dict, mode) -> int:
    """The step at which what this failure is at carries the most."""
    motion = found["motion"]
    where = [mode.where]
    member = mech.members.get(mode.where)
    if member:
        where = [member.start, member.end]
    loads = [
        np.linalg.norm(motion.reaction[n][0, :, :3], axis=-1) for n in where if n in motion.reaction
    ]
    if mode.where in motion.mesh_force:
        loads.append(np.abs(motion.mesh_force[mode.where][0]))
    return int(np.argmax(np.max(loads, axis=0) if loads else found["force"]))


def _energy(mech: Mechanism, motion) -> float | None:
    """The most energy the moving parts carry at speed, J, or None where a mass is missing."""
    dt = motion.period / len(motion.time)
    total = np.zeros(len(motion.time))
    for name, body in mech.bodies.items():
        if name == GROUND:
            continue
        rot, pos = motion.rot[name], motion.pos[name]
        com = np.zeros(3) if body.com is None else body.com
        centre = pos + rot @ com
        moves = np.ptp(centre, axis=0).max() > 1e-9 or np.ptp(rot, axis=0).max() > 1e-9
        if not moves:
            continue
        if body.mass is None:
            return None
        speed = (np.roll(centre, -1, 0) - np.roll(centre, 1, 0)) / (2 * dt)
        total += 0.5 * body.mass.nominal * (speed**2).sum(axis=1)
        if body.inertia is not None:
            turn = (np.roll(rot, -1, 0) - np.roll(rot, 1, 0)) / (2 * dt) @ rot.transpose(0, 2, 1)
            w = np.stack([turn[:, 2, 1], turn[:, 0, 2], turn[:, 1, 0]], axis=1)
            world = rot @ body.inertia @ rot.transpose(0, 2, 1)
            total += 0.5 * np.einsum("ti,tij,tj->t", w, world, w)
    return float(total.max())


def _finite(x) -> float | None:
    return float(x) if np.isfinite(x) else None


def _said(x: float, unit: str) -> str:
    unit = unit.replace("N*m", "N\u00b7m")
    digits = f"{x:.3g}" if x < 1000 else f"{x:.0f}"
    return f"{digits} {unit}"


def sentence(found: dict) -> str:
    """The answer in two or three plain sentences."""
    unit, force, capped = found["unit"], found["force"], found["capped"]
    free = [f for f, c in zip(force, capped, strict=True) if not c]
    beyond = _said(found["most"], unit)
    if found["given"] is not None:
        beyond += f", {MOST:g} times the given load"
    if not free:
        out = f"Blocked anywhere in the cycle, the motor pushes with more than {beyond}."
    elif min(free) <= 0:
        out = "At some places in the cycle the motor cannot push against anything more."
    else:
        out = f"Blocked at its easiest place, the motor pushes with {_said(min(free), unit)}."
        if found["cut"]:
            out += f" Near the worst place, with more than {beyond}."
        else:
            out += f" At the worst place, with {_said(max(free), unit)}."
    if found["cut"]:
        out += " A harder push than that was not checked."
    rows = [r for r in found["rows"] if r["reserve"] is not None]
    if not rows:
        return out + " Nothing that this test can check for strength is described."
    broken = [r for r in rows if r["reserve"] < 1]
    first = (broken or rows)[0]
    said = first["title"]
    if first["where"] != "drive" and not said.startswith(names.plain(first["where"]) + " "):
        said += f" at the {names.plain(first['where'])}"
    said += f", {first['reserve']:.2f}\u00d7"
    if broken:
        more = f", and {len(broken) - 1} more give way too" if len(broken) > 1 else ""
        return f"{out} First to give: {said}{more}."
    if found["cut"]:
        return (
            f"{out} So it is not settled that nothing breaks. Up to that force, the nearest: "
            f"{said} at most."
        )
    return f"{out} Nothing that was checked breaks. The nearest: {said}."
