"""One run through time, from what the app or a script asks to what it is told."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from . import dynamics as dyn
from .api import InputError, assess
from .checks.base import Context
from .checks.run import run_checks
from .kinematics import SolveError
from .sampling import Sampler

POINTS = 600  # of each curve, as sent
JOINTS = 8  # whose curves are sent
RPM = math.pi / 30


def setting_from(asked: dict, mech) -> dyn.Setting:
    """The setting from plain numbers: kg, m, m/s, s, N/mm, N s/m, kg cm2, deg or mm."""

    def number(key: str, default: float | None = None) -> float:
        given = asked.get(key)
        if given in (None, ""):
            if default is None:
                raise InputError(f"give the {key.replace('_', ' ')}")
            return default
        try:
            out = float(given)
        except (TypeError, ValueError):
            raise InputError(f"{key.replace('_', ' ')} must be a number") from None
        if not math.isfinite(out):
            raise InputError(f"{key.replace('_', ' ')} must be a number")
        return out

    kind = asked.get("kind", "runup")
    if kind not in ("runup", "impact"):
        raise InputError("choose a run-up or an impact")
    out = dyn.Setting(kind, time=number("time", 0.0), rotor=number("rotor", 0.0) * 1e-4)
    if not 0 <= out.time <= 60:
        raise InputError("the time followed is from 0 to 60 s")
    if out.rotor < 0:
        raise InputError("the rotor's inertia cannot be less than zero")
    if kind == "impact":
        out.arrival = dyn.Arrival(
            str(asked.get("body", "")),
            number("mass"),
            number("stiffness") * 1000,
            number("damping", 0.0),
            number("height", 0.0),
            number("speed", 0.0),
            str(asked.get("at", "")),
        )
    elif asked.get("stop_joint"):
        name = str(asked["stop_joint"])
        joint = mech.joints.get(name)
        slides = joint is not None and joint.kind == "prismatic"
        unit = 0.001 if slides else math.pi / 180
        # A slide's stiffness is asked in N/mm and a turning joint's in N m per degree.
        per = 1000.0 if slides else 180 / math.pi
        out.stop = dyn.Stop(
            name,
            number("stop_at") * unit,
            number("stop_stiffness") * per,
            number("stop_damping", 0.0),
        )
    return out


def run(
    mech,
    loadcase: dict | Path,
    asked: dict,
    *,
    folder: Path | None = None,
    masses: dict | None = None,
    shapes=None,
    tell=None,
) -> dict:
    """The run that `asked` describes, as a JSON-ready dict. `mech` is changed."""
    tell = tell or (lambda share, words: None)
    try:
        ctx, modes, _ = assess(
            mech,
            loadcase,
            Sampler(0),
            72,
            folder=folder,
            masses=masses,
            shapes=shapes,
            compare=False,
        )
        setting = setting_from(asked, ctx.mech)
        problems = dyn.missing(ctx.mech, setting)
        if problems:
            raise InputError("this run cannot be made", problems)
        tell(0.15, "Following it through time")
        machine = dyn.Machine(ctx.mech, ctx.library, setting)
        found, change = dyn.follow(
            machine, lambda done: tell(0.15 + 0.75 * done, "Following it through time")
        )
        tell(0.92, "Checking the peaks")
        return answer(ctx, machine, found, change, modes)
    except SolveError as error:
        raise InputError(str(error)) from error


def _edges(time: np.ndarray) -> np.ndarray:
    """Where the stretches of equal time begin and end, at most `POINTS` of them."""
    marks = np.linspace(0, time[-1], min(POINTS, len(time)) + 1)[1:-1]
    return np.unique([0, *np.searchsorted(time, marks), len(time)])


def _series(values: np.ndarray, edges: np.ndarray) -> list[float]:
    """The largest in size of each stretch, so that no peak is lost."""
    out = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        part = values[a:b]
        out.append(float(f"{part[np.abs(part).argmax()]:.5g}"))
    return out


def answer(ctx, machine: dyn.Machine, found: dict, change: float, steady: list) -> dict:
    setting, link, mech = machine.setting, machine.link, ctx.mech
    time = found["time"]
    force = np.linalg.norm(found["wrench"][..., :3], axis=-1)  # (steps, joints)
    moment = np.linalg.norm(found["wrench"][..., 3:5], axis=-1)
    still = np.linalg.norm(dyn.standing(machine)[:, :3], axis=-1)
    first = int(np.searchsorted(time, found["from"]))
    top = force[first:].max(axis=0)
    floor = 0.02 * max(still.max(initial=0), 1e-9)
    edges = _edges(time)
    joints = []
    for i in np.argsort(-top):
        if top[i] < 1e-6:
            continue
        joints.append(
            {
                "name": link.joints[i].name,
                "part": link.joints[i].child,
                "peak": float(top[i]),
                "at": float(time[first + force[first:, i].argmax()]),
                "standing": float(still[i]),
                "factor": float(top[i] / still[i])
                if setting.kind == "impact" and still[i] > floor
                else None,
                "moment": float(moment[first:, i].max()),
                "force": _series(force[:, i], edges) if len(joints) < JOINTS else None,
            }
        )

    linear = link.linear(machine.driven)
    unit, scale = ("mm/s", 1000.0) if linear else ("rpm", 1 / RPM)
    out = {
        "kind": setting.kind,
        "time": [round(float(time[a]), 6) for a in edges[:-1]],
        "duration": float(time[-1]),
        "speed_unit": unit,
        "speed": _series(found["speed"] * scale, edges),
        "torque_unit": "N" if linear else "N m",
        "torque": _series(found["torque"], edges),
        "joints": joints,
        "drive": mech.drive.joint,
        "energy": {
            "motor": float(found["motor_work"][-1]),
            "friction": float(found["lost"][-1]),
            "moving": float(found["kinetic"][-1]),
        },
    }
    lines = []
    if setting.kind == "runup" and setting.motor:
        lines += _runup(out, machine, found, scale, unit)
    if setting.kind == "impact":
        a = setting.arrival
        contact = found["contact"]
        k = int(contact.argmax())
        weight = a.mass * float(np.linalg.norm(machine.g))
        out["contact"] = _series(contact, edges)
        out["impact"] = {
            "peak": float(contact[k]),
            "at": float(time[k]),
            "weight": weight,
            "factor": float(contact[k] / weight),
            "speed": a.meets_at,
        }
        how = f"falling {a.height:g} m" if a.height else f"arriving at {a.speed:g} m/s"
        if not a.height and not a.speed:
            how = "set down all at once"
        lines.append(
            f"A {a.mass:g} kg weight {how} pushes on {a.body} with up to {contact[k]:.3g} N, "
            f"{contact[k] / weight:.2g} times its weight."
        )
        worst = next((j for j in joints if j["factor"]), None)
        if worst:
            lines.append(
                f"{worst['name']} takes {worst['factor']:.2g} times its standing load: "
                f"{worst['peak']:.3g} N against {worst['standing']:.3g} N."
            )
    if setting.stop:
        hit = found["stop"]
        k = int(hit.argmax())
        out["stop"] = _series(hit, edges)
        slides = link.linear(link.index[setting.stop.joint])
        if hit[k] > 0:
            lines.append(
                f"The stop at {setting.stop.joint} pushes back with up to {hit[k]:.3g} "
                f"{'N' if slides else 'N m'}."
            )
        else:
            lines.append(f"{setting.stop.joint} never reaches its stop.")
    out["checks"], out["unchecked"] = _checks(ctx, machine, found, steady)
    failing = [c for c in out["checks"] if c["reserve"] < 1]
    if failing:
        c = failing[0]
        said = c["name"].removeprefix(f"{c['part']} ")
        lines.append(f"At the peak {c['part']} {said}: it holds {c['reserve']:.2g} of that load.")
    pulled = {load.pull_of for load in mech.loads}
    for pull in dyn._pulls_of(link, found["lam"][None]):
        if pull.follower not in pulled:
            what = "rack or drum" if pull.rack else "belt or chain"
            lines.append(
                f"{pull.follower} follows {pull.leader} as over a {what}, whose force is not "
                "given: it is missing from the joint forces, so they are too small there."
            )
    out["says"] = lines
    out["step"] = {"seconds": found["h"], "change": None if math.isinf(change) else change}
    out["notes"] = _notes(machine, change, found["from"])
    return out


def _runup(out, machine, found, scale, unit) -> list[str]:
    time, off = found["time"], found["off"]
    speed = found["speed"] * machine.way * scale
    powered = speed[: off or len(speed)]
    tail = powered[-max(int(0.1 * len(powered)), 1) :]
    reached = float(tail.mean())
    no_load = abs(machine.drive.no_load.nominal) * scale
    stall = out["runup"] = {"reached": reached, "no_load": no_load, "takes": None, "coast": None}
    if powered.max(initial=0) < 0.002 * no_load:
        stall["state"] = "no start"
        return ["It does not start: the motor's stall torque is too small for what resists it."]
    if tail.max() < 0.002 * no_load:
        stall["state"] = "stalls"
        stopped = time[np.flatnonzero(powered > 0.002 * no_load)[-1]]
        return [f"It stalls {stopped:.2g} s after starting."]
    n = max(int(0.1 * len(powered)), 1)
    earlier = float(powered[-2 * n : -n].mean()) if len(powered) >= 2 * n else 0.0
    settled = off is not None or abs(reached - earlier) < 0.01 * max(powered.max(), 1e-9)
    if not settled:
        stall["state"] = "still speeding up"
        return [f"Still changing after {time[len(powered) - 1]:.2g} s: follow it for longer."]
    stall["state"] = "runs"
    stall["takes"] = float(time[np.flatnonzero(powered >= 0.95 * reached)[0]])
    quick = stall["takes"] < 0.02
    within = "almost at once" if quick else f"in {stall['takes']:.2g} s"
    out_lines = [
        f"It reaches {reached:.3g} {unit} {within} (the motor alone turns at {no_load:.3g} {unit})."
    ]
    if quick and not machine.setting.rotor:
        out_lines.append(
            "The motor is far stronger than what it moves: give its rotor's inertia to see "
            "the start as it would be."
        )
    if off is not None:
        after = np.abs(speed[off:])
        slow = np.flatnonzero(after < 0.01 * abs(reached))
        stall["off_at"] = float(time[off])
        if len(slow):
            stall["coast"] = float(time[off + slow[0]] - time[off])
            out_lines.append(f"Switched off, it stops in {stall['coast']:.2g} s.")
        else:
            out_lines.append(
                f"Switched off, it is still moving after {time[-1] - time[off]:.2g} s."
                if machine.friction or machine.mech.loads
                else "Switched off, nothing given here slows it down."
            )
    return out_lines


def _checks(ctx, machine, found, steady) -> tuple[list[dict], int]:
    """Every strength check again at the steps where something is at its largest."""
    first = int(np.searchsorted(found["time"], found["from"]))
    wrench = found["wrench"][first:]
    steps = set()
    for part in (slice(0, 3), slice(3, 5), slice(2, 3), slice(5, 6)):
        steps.update(np.linalg.norm(wrench[..., part], axis=-1).argmax(axis=0).tolist())
    for rows in (found["mesh"], found["contact"][:, None], found["torque"][:, None]):
        rows = rows[first:]
        if rows.shape[1]:
            steps.update(np.abs(rows).argmax(axis=0).tolist())
    steps = first + np.array(sorted(steps))
    motion = dyn.motion_at(machine, found, steps)
    motion.determinate = ctx.motion.determinate
    modes, missed = run_checks(Context(ctx.mech, motion, Sampler(0), ctx.library))
    before = {m.id: float(m.reserve[0]) for m in steady}
    if ctx.motion.blocked:
        before = {}
    out = []
    for m in modes:
        reserve = float(m.reserve[0])
        if m.kind != "overload" or m.where == "drive" or not math.isfinite(reserve):
            continue
        usual = before.get(m.id)
        out.append(
            {
                "id": m.id,
                "where": m.where,
                "part": m.part,
                "name": m.title,
                "reserve": reserve,
                "steady": usual if usual is not None and math.isfinite(usual) else None,
            }
        )
    out.sort(key=lambda c: c["reserve"])
    return out, len(missed)


def _notes(machine, change, first_jolt) -> list[str]:
    setting = machine.setting
    notes = []
    if first_jolt:
        notes.append(
            "The first instant, when the motor takes hold, is left out of the peaks: how hard "
            "that jolt is hangs on the inertia of its rotor, which is not given."
        )
    notes += [
        "Typical values only: the spread of the inputs is not followed through time.",
        "Parts and joints are taken as stiff, with no play.",
    ]
    if setting.kind == "runup":
        notes.append(
            "The motor's torque falls in a straight line from stall to nothing at its no-load "
            "speed. Its heat and the supply's current limit are not followed."
        )
        if not setting.rotor:
            notes.append(
                "The inertia of the motor's own rotor and gearbox is not given, so it is not "
                "counted: the real run-up is slower."
            )
    else:
        notes.append(
            "The landing is a spring and damper that only pushes. The drive is held still. "
            "The checks take each peak as a single overload: no fatigue or wear."
        )
    if math.isinf(change):
        notes.append("The step could not be halved, so the peaks have not been tested for it.")
    else:
        notes.append(f"Halving the step once more last moved the peaks by {100 * change:.2g}%.")
        if change > dyn.CLOSE:
            notes.append("That is more than 2%: read the peaks as rough.")
    return notes + list(dict.fromkeys(machine.notes))
