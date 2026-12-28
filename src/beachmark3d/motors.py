"""Real motors and servos, and how each would do in place of the one in the setup.

The torque a machine needs does not depend on which motor turns it, so the motion and the
loads are found once, and only the motor checks are run again for each.
"""

from __future__ import annotations

import tomllib
from dataclasses import replace
from functools import cache
from importlib import resources

import numpy as np

from . import units
from .checks.base import Context
from .checks.motor import _asked, check_motor
from .model import CONTINUOUS_SHARE, GROUND, Drive, Mechanism, Origin, Value
from .sampling import Sampler
from .solver import SolveError, solve

# The checks, by the column they fill.
COLUMNS = {
    "turns": "drive.stall",
    "starts": "drive.start",
    "cool": "drive.heat",
    "fast": "drive.speed",
    "gearbox": "drive.gearbox",
    "reaches": "drive.travel",
}
WELL = 1.3  # every reserve from here on: it will do with something to spare
# The keys of [drive] that a chosen motor writes, and that go when another takes its place.
KEYS = (
    "motor",
    "motor_source",
    "motor_torque",
    "motor_speed",
    "motor_travel",
    "continuous_share",
    "gearbox_steady",
    "gearbox_peak",
)


@cache
def table() -> list[dict]:
    """The motors as `data/motors.toml` gives them, each with the date it was read as text."""
    path = resources.files("beachmark3d") / "data" / "motors.toml"
    found = tomllib.loads(path.read_text(encoding="utf-8"))["motor"]
    return [{**m, "read": str(m["read"])} for m in found]


def setup_keys(motor: dict) -> dict:
    """What choosing this motor writes into [drive]."""
    out = {
        "motor": motor["name"],
        "motor_source": f"{motor['source']} read {motor['read']}",
        "motor_torque": motor["stall"],
        "motor_speed": motor["speed"],
    }
    for key, name in (("travel", "motor_travel"), ("share", "continuous_share")):
        if key in motor:
            out[name] = motor[key]
    return out | {k: motor[k] for k in ("gearbox_steady", "gearbox_peak") if k in motor}


def judge(mech: Mechanism, library, steps: int = 72) -> dict:
    """Every motor on this machine, at typical values, the ones that will do first.

    {"rows": [...], "why": ""}; `why` says why none could be judged.
    """
    drive = mech.drive
    rows = listed()
    joint = mech.joints.get(drive.joint)
    if joint is None or joint.kind == "prismatic":
        why = "These all turn a shaft, and this design is driven along a slide."
        return {"rows": rows, "why": why}
    # A motor with a speed, so that the ends of a sweep are solved too.
    unit = Value(1.0, "N*m", Origin.DEFAULT, "")
    fast = Value(1e6, "rpm", Origin.DEFAULT, "")
    probe = replace(mech, drive=replace(drive, effort=unit, no_load=fast, travel=None))
    try:
        motion = solve(probe, Sampler(0), library, steps)
    except SolveError as error:
        return {"rows": rows, "why": f"The motion cannot be worked out: {error}."}
    for motor, row in zip(table(), rows, strict=True):
        _judge(row, motor, mech, motion, library)
    rows.sort(key=_order)
    said = []
    if rows and _order(rows[0])[0] > 1:
        said.append(_none_does(rows, mech, motion))
    still = {GROUND}
    for joint in (j for j in mech.joints.values() if j.kind == "fixed"):
        if joint.parent in still:
            still.add(joint.child)
    if any(b.mass is None for name, b in mech.bodies.items() if name not in still):
        said.append("Some parts have no weight, so a motor may have more to do than is shown.")
    return {"rows": rows, "why": " ".join(said)}


def _none_does(rows: list[dict], mech: Mechanism, motion) -> str:
    """What to say where no motor of the table is known to do all of it."""
    lead = f"None of these {len(rows)} is known to do all of it."
    if motion.jammed.any():
        return lead
    peak = float(np.abs(motion.peaks.effort[0]).max())
    mean = float(np.abs(motion.effort[0]).mean())
    asked = _asked(mech.drive) / (2 * np.pi / 60)
    return (
        f"{lead} This machine needs up to {peak:.2g} N·m at speeds up to {asked:.3g} rpm, "
        f"and {mean:.2g} N·m on the average."
    )


def listed() -> list[dict]:
    """The rows of the table with nothing judged."""
    return [_blank(m) for m in table()]


def _blank(motor: dict) -> dict:
    stall = units.parse(motor["stall"], units.TORQUE).si
    return {
        "name": motor["name"],
        "kind": motor["kind"],
        "volts": motor["volts"],
        "stall": float(stall),
        "speed": motor["speed"],
        "given": motor["stall"],
        "source": motor["source"],
        "read": motor["read"],
        "note": motor.get("note", ""),
        "set": setup_keys(motor),
        "checks": {name: {"reserve": None, "why": "not judged"} for name in COLUMNS},
    }


def _drive(motor: dict, drive: Drive) -> Drive:
    """The drive with this motor in place of its own."""

    def value(text: str, dims) -> Value:
        return Value(float(units.parse(text, dims).si), "", Origin.USER, motor["source"])

    servo = motor["kind"] in ("servo", "smart servo")
    speed = motor["speed"]
    if "/" in speed:  # the time a servo takes to turn 60 degrees
        speed = f"{10 / float(speed.split()[0]):.10g} rpm"
    share = CONTINUOUS_SHARE
    if "share" in motor:
        share = Value(motor["share"], "", Origin.USER, motor["share_source"])
    travel = motor.get("travel")
    return replace(
        drive,
        effort=replace(value(motor["stall"], units.TORQUE), unit="N*m"),
        no_load=replace(value(speed, units.SPIN), unit="rpm"),
        travel=float(units.parse(travel, units.ANGLE).si) if travel else None,
        servo=servo,
        share=share,
        gearbox_steady=value(motor["gearbox_steady"], units.TORQUE)
        if "gearbox_steady" in motor
        else None,
        gearbox_peak=value(motor["gearbox_peak"], units.TORQUE)
        if "gearbox_peak" in motor
        else None,
    )


def _judge(row: dict, motor: dict, mech: Mechanism, motion, library) -> None:
    sampler = Sampler(0)
    fitted = replace(mech, drive=_drive(motor, mech.drive))
    modes, missed = [], []
    check_motor(Context(fitted, motion, sampler, library), modes, missed)
    found = {m.id: m for m in modes}
    checks = row["checks"]
    for name, ident in COLUMNS.items():
        mode = found.get(ident)
        if mode is None:
            continue
        reserve = float(mode.reserve[0])
        checks[name] = {"reserve": reserve if np.isfinite(reserve) else None, "why": mode.say}
        if not np.isfinite(reserve):
            checks[name] = {"reserve": None, "why": "", "free": True}
    if "drive.gearbox" not in found:
        checks["gearbox"] = {"reserve": None, "why": "the maker gives no limit for its gearbox"}
    turns_on = mech.drive.mode == "continuous"
    if turns_on:
        if motor["kind"] == "servo":
            why = "a servo of this kind cannot turn on and on"
            checks["reaches"] = {"reserve": 0.0, "why": why}
        elif motor["kind"] == "smart servo" and not motor.get("turns"):
            why = "whether it can turn on and on was not read from its maker"
            checks["reaches"] = {"reserve": None, "why": why}
        else:
            checks["reaches"] = {"reserve": None, "why": "", "free": True}
    elif motor["kind"] in ("gearmotor", "continuous servo"):
        why = "it has no sense of where it is: the ends need switches or an encoder"
        checks["reaches"] = {"reserve": None, "why": why, "free": True}
    elif "travel" not in motor:
        checks["reaches"] = {"reserve": None, "why": "its maker does not give how far it turns"}


def _order(row: dict) -> tuple:
    """Those that do, smallest first; then those not fully known; those that fail last."""
    checks = row["checks"].values()
    known = [c["reserve"] for c in checks if c["reserve"] is not None]
    unknown = sum(c["reserve"] is None and not c.get("free") for c in checks)
    worst = min(known, default=np.inf)
    if worst < 1:
        return 3, 0, -worst, row["stall"]
    if unknown:
        return 2, unknown, -worst, row["stall"]
    return (0, 0, row["stall"], 0) if worst >= WELL else (1, 0, -worst, row["stall"])
