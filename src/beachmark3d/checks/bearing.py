"""Rolling bearings: basic rating life and static load, after ISO 281 and ISO 76."""

from __future__ import annotations

import numpy as np

from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, default, overload_cycles

# Deep-groove ball bearing, normal clearance (SKF catalogue table).
F0FA_C0 = [0.172, 0.345, 0.689, 1.03, 1.38, 2.07, 3.45, 5.17, 6.89]
E = [0.19, 0.22, 0.26, 0.28, 0.30, 0.34, 0.38, 0.42, 0.44]
Y = [2.30, 1.99, 1.71, 1.55, 1.45, 1.31, 1.15, 1.04, 1.00]
X = 0.56


def _loads(ctx: Context, item):
    """Radial and axial load, (n, T), whether it is a roller bearing, and notes."""
    reaction = ctx.motion.reaction[item.joint]
    radial = np.hypot(reaction[..., 0], reaction[..., 1])
    axial = np.abs(reaction[..., 2])
    kind = item.options.get("type")
    notes = [] if kind else ["The bearing type is not given. A ball bearing is assumed."]
    roller = kind == "roller"
    if roller and axial.max() > 0.01 * radial.max() + 1e-9:
        raise MissingInput(
            "the joint has an axial load, which a cylindrical roller bearing is not rated for",
            [f"{item.joint}.element"],
        )
    tilt = np.hypot(reaction[0, :, 3], reaction[0, :, 4]).max()
    if tilt > 1e-3:
        notes.append("A tilting load on the bearing is not included. Two spaced bearings take it.")
    return radial, axial, roller, notes


def _tilted(ctx: Context, item) -> NotAssessed | None:
    """The gap where a thrust tilts the bearing hard enough to matter.

    A push along the shaft that acts off the axis, as of a helical gear, tilts it. One
    bearing is not rated for that, and no spacing of two is known here. Judged: it matters
    where the moment is more than the radial load at 5 mm.
    """
    reaction = ctx.motion.reaction[item.joint][0]
    radial = np.hypot(reaction[:, 0], reaction[:, 1]).max()
    tilt = np.hypot(reaction[:, 3], reaction[:, 4]).max()
    if np.abs(reaction[:, 2]).max() <= 0.01 * radial + 0.1 or tilt <= 0.005 * radial + 1e-3:
        return None
    return NotAssessed(
        item.joint,
        "bearing under a tilting load",
        f"the thrust tilts this bearing with {tilt:.2g} N m, which its rating does not cover",
        ("two bearings a known distance apart",),
    )


def _part(ctx: Context, item) -> str:
    return ctx.mech.joints[item.joint].child


def _rating(item, r: float, name: str, now: float, power: float) -> list[Suggestion]:
    if r >= 1.5:
        return []
    to = float(np.ceil(now * (1.5 / r) ** power / 10) * 10)
    why = "choose a bearing with a higher load rating"
    return [Suggestion(f"{item.joint}.{name}", "replace", now, to, "N", why)]


def fatigue_life(ctx: Context, item) -> Mode | None:
    radial, axial, roller, notes = _loads(ctx, item)
    spin = ctx.motion.spin[item.joint]
    revs = np.abs(spin).mean() * ctx.motion.period / (2 * np.pi)  # per cycle
    if revs == 0:
        return None  # a bearing that never turns is covered by the static check
    c = ctx.dim(item, "C", "the dynamic load rating")
    keys = [f"{item.joint}.C"]
    p, exponent = radial, 10 / 3
    if not roller:
        c0 = ctx.dim(item, "C0", "the static load rating")
        f0 = ctx.optional(
            item,
            "f0",
            default(14.0, "", "bearing geometry factor f0, typical of small ball bearings", 13, 15),
        )
        ratio = f0[:, None] * axial / c0[:, None]
        combined = X * radial + np.interp(ratio, F0FA_C0, Y) * axial
        p = np.where(axial <= np.interp(ratio, F0FA_C0, E) * radial, radial, combined)
        exponent = 3
        keys += [f"{item.joint}.C0", f"{item.joint}.f0"]
    # mean over revolutions, not over time
    weight = np.abs(spin) / np.abs(spin).sum()
    mean = ((p**exponent) @ weight) ** (1 / exponent)
    # Weibull scatter with slope 1.5; L10 is the life that 10% do not reach
    u = ctx.sampler.chance(f"{item.joint}.life")
    scatter = (np.log(1 / (1 - u)) / np.log(1 / 0.9)) ** (1 / 1.5)
    with np.errstate(divide="ignore"):
        l10 = (c / mean) ** exponent * 1e6  # revolutions
    cycles = l10 * scatter / revs
    reserve = (cycles / ctx.cycles_wanted) ** (1 / exponent)
    swing = np.ptp(np.cumsum(spin) * ctx.motion.period / spin.size)
    if swing < np.radians(30):
        notes.append(
            "The bearing only rocks through a small angle. It is likely to fail by fretting "
            "(false brinelling), which this life figure does not cover."
        )
    if mean[0] < 0.01 * c[0]:
        notes.append("The load is very light for this bearing, so the balls may skid.")
    notes.append("Rating life assumes clean, greased, well aligned steel bearings.")
    hours = l10[0] / revs * ctx.motion.period / 3600
    mode = Mode(
        f"{item.joint}.bearing_life",
        item.joint,
        _part(ctx, item),
        "fatigue",
        "bearing raceway pits",
        reserve,
        cycles,
        "ISO 281 basic rating life L10 = (C/P)^p million revolutions, Weibull scatter",
        {"equivalent load": (mean[0], "N"), "L10 life": (hours * 3600, "h")},
        notes,
        keys,
        _rating(item, reserve[0], "C", float(c[0]), 1.0),
        exponent=exponent,
    )
    mode.partial = _tilted(ctx, item)
    return mode


def static_load(ctx: Context, item) -> Mode:
    ctx = ctx.at_peaks()
    radial, axial, roller, notes = _loads(ctx, item)
    c0 = ctx.dim(item, "C0", "the static load rating")
    p0 = radial if roller else np.maximum(0.6 * radial + 0.5 * axial, radial)  # ISO 76
    peak = p0.max(axis=1)
    with np.errstate(divide="ignore"):
        reserve = c0 / peak
    mode = Mode(
        f"{item.joint}.bearing_static",
        item.joint,
        _part(ctx, item),
        "overload",
        "bearing is dented by the peak load",
        reserve,
        overload_cycles(reserve),
        "ISO 76 static load: C0/P0, P0 = max(0.6 Fr + 0.5 Fa, Fr)",
        {"static equivalent load": (peak[0], "N")},
        notes,
        [f"{item.joint}.C0"],
        _rating(item, reserve[0], "C0", float(c0[0]), 1.0),
    )
    mode.partial = _tilted(ctx, item)
    return mode


ROLLING_BEARING = [fatigue_life, static_load]
