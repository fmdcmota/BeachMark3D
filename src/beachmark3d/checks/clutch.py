"""Friction clutches, brakes and one-way clutches that are engaged in the gear under test.

The lining is taken as worn in, so that it wears evenly: the torque then acts at the mean
radius and the pressure is highest at the inside (Shigley, Mechanical Engineering Design,
chapter 16). Only holding is looked at, not the shift into the gear.
"""

from __future__ import annotations

import numpy as np

from ..model import GROUND, Clutch
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, overload_cycles

_NONE = 1e-9  # N m: below it a one-way clutch carries nothing


def capacity(surfaces, friction, force, od, inner):
    """Torque a disc clutch holds under even wear, N m: n mu F (D + d) / 4."""
    return surfaces * friction * force * (od + inner) / 4


def peak_pressure(force, od, inner):
    """Largest pressure on a lining that wears evenly, at its inside, Pa: 2F / (pi d (D - d))."""
    return 2 * force / (np.pi * inner * (od - inner))


def _need(ctx: Context, clutch: Clutch, key: str, what: str):
    value = clutch.dims.get(key)
    if value is None:
        raise MissingInput(f"{what} is not given", [f"{clutch.name}.{key}"])
    return ctx.sampler.draw(f"{clutch.name}.{key}", value)


def _torque(ctx: Context, clutch: Clutch) -> np.ndarray:
    """Torque on `b` about the axis of the clutch, (n, T), N m."""
    return ctx.motion.peaks.reaction[clutch.name][:, :, 5]


def _part(clutch: Clutch) -> str:
    return clutch.a if clutch.b == GROUND else clutch.b


def _mode(clutch, name, title, reserve, method, **more) -> Mode:
    return Mode(
        f"{clutch.name}.{name}",
        clutch.name,
        _part(clutch),
        "function",
        title,
        reserve,
        overload_cycles(reserve),
        method,
        **more,
    )


def slip(ctx: Context, clutch: Clutch):
    """Clutch slips."""
    if clutch.kind != "friction":
        return None
    n = _need(ctx, clutch, "surfaces", "the number of rubbing faces")
    mu = _need(ctx, clutch, "friction", "the friction of the lining")
    force = _need(ctx, clutch, "force", "the clamping force")
    od = _need(ctx, clutch, "od", "the outside diameter of the lining")
    inner = _need(ctx, clutch, "id", "the inside diameter of the lining")
    torque = np.abs(_torque(ctx, clutch)).max(axis=1)
    holds = capacity(n, mu, force, od, inner)
    reserve = holds / np.maximum(torque, _NONE)
    fixes = []
    if np.median(reserve) < 1.25:
        enough = np.median(force) * 1.25 / np.median(reserve)
        why = f"clamp it with at least {enough:.0f} N, or give it more rubbing faces"
        fixes = [Suggestion(f"{clutch.name}.force", "replace", None, None, "N", why)]
    return _mode(
        clutch,
        "slip",
        f"{clutch.name} slips",
        reserve,
        "torque it holds, n mu F (D + d) / 4 for a lining that wears evenly, over the torque",
        figures={
            "torque": (float(torque[0]), "N*m"),
            "it holds": (float(holds[0]), "N*m"),
        },
        limits=["The loads are worked out as if it holds. Once it slips they are not these."]
        if np.median(reserve) < 1
        else [],
        fixes=fixes,
    )


def pressure(ctx: Context, clutch: Clutch):
    """Pressure on the clutch lining."""
    if clutch.kind != "friction":
        return None
    force = _need(ctx, clutch, "force", "the clamping force")
    od = _need(ctx, clutch, "od", "the outside diameter of the lining")
    inner = _need(ctx, clutch, "id", "the inside diameter of the lining")
    limit = _need(ctx, clutch, "pressure_limit", "the largest pressure the lining takes")
    most = peak_pressure(force, od, inner)
    return _mode(
        clutch,
        "pressure",
        "lining is pressed past its limit",
        limit / most,
        "pressure it takes over 2 F / (pi d (D - d)), the most on a lining that wears evenly",
        figures={"pressure": (float(most[0]), "Pa"), "it takes": (float(limit[0]), "Pa")},
    )


def one_way(ctx: Context, clutch: Clutch):
    """One-way clutch holds."""
    if clutch.kind != "one_way":
        return None
    drive = ctx.mech.drive
    if drive.mode != "continuous":
        why = "which way it holds is told from a motor that turns one way, and this one swings"
        return NotAssessed(clutch.name, "one-way clutch holds", why, works=True)
    # The way `b` must not turn, seen along the axis of the clutch.
    motion = ctx.motion
    shaft = motion.joint_rot[drive.joint][0, :, 2]
    way = np.sign(drive.speed) * np.sign(motion.joint_rot[clutch.name][0, :, 2] @ shaft)
    forbidden = way if clutch.stops == "with_input" else -way
    torque = _torque(ctx, clutch)
    # To hold, it pushes b against the forbidden way.
    wrong = (torque * forbidden > _NONE).any(axis=1)
    most = np.abs(torque).max(axis=1)
    if wrong.any():
        reserve = np.where(wrong, 0.0, np.inf)
        return _mode(
            clutch,
            "freewheels",
            f"{clutch.name} is loaded the way it runs free, so it holds nothing",
            reserve,
            "the way the torque turns it, against the way it locks",
            limits=["The loads are worked out as if it holds, which it does not."],
        )
    if "rating" not in clutch.dims:
        why = "its torque rating is not given"
        need = (f"{clutch.name}.rating",)
        return NotAssessed(clutch.name, "one-way clutch torque", why, need)
    rating = ctx.sampler.draw(f"{clutch.name}.rating", clutch.dims["rating"])
    return _mode(
        clutch,
        "overload",
        f"{clutch.name} is loaded past its rating",
        rating / np.maximum(most, _NONE),
        "rated torque over the torque it holds",
        figures={"torque": (float(most[0]), "N*m"), "rating": (float(rating[0]), "N*m")},
    )


CLUTCH = (slip, pressure, one_way)
