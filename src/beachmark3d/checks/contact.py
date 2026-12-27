"""Hertz line contact, and the checks for a cam or roller whose force is given."""

from __future__ import annotations

import numpy as np

from ..model import Contact
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, default, overload_cycles

SHEAR = 0.30  # largest shear over peak pressure, line contact, nu = 0.3
HERTZ = "Hertz line contact (Shigley ch. 3)"


def line_contact(force_per_length, r1, r2, E1, nu1, E2, nu2):
    """Peak pressure, contact half width and largest shear stress of two parallel cylinders.

    A negative radius is a hollow surface and an infinite one is flat. All SI; arrays
    broadcast. The shear is 0.30 of the peak pressure, about 0.78 half widths deep.
    """
    curvature = 1 / np.asarray(r1, float) + 1 / np.asarray(r2, float)
    compliance = (1 - nu1**2) / E1 + (1 - nu2**2) / E2
    half = np.sqrt(4 * force_per_length * compliance / (np.pi * curvature))
    with np.errstate(invalid="ignore"):
        pmax = np.where(half > 0, 2 * force_per_length / (np.pi * np.maximum(half, 1e-30)), 0.0)
    return pmax, half, SHEAR * pmax


def _setup(ctx: Context, c: Contact):
    force = np.abs(ctx.dim(c, "force", "the contact force"))
    r1 = ctx.dim(c, "r1", "the radius of the first surface")
    r2 = ctx.dim(c, "r2", "the radius of the second surface")
    width = ctx.dim(c, "width", "the contact width")
    if np.any(1 / r1 + 1 / r2 <= 0):
        raise MissingInput(
            "the hollow surface must be flatter than the one in it", [f"{c.name}.r2"]
        )
    mats = [ctx.material(c.materials.get(role), c.name, role) for role in ("a", "b")]
    (E1, nu1), (E2, nu2) = [(ctx.prop(m, "E"), ctx.prop(m, "nu")) for m in mats]
    pmax, half, _ = line_contact(force / width, r1, r2, E1, nu1, E2, nu2)
    keys = [f"{c.name}.{d}" for d in ("force", "r1", "r2", "width")]
    keys += [f"{m.name}.{p}" for m in mats for p in ("E", "nu")]
    limits = []
    if half[0] > 0.1 * min(r1[0], abs(r2[0]), width[0]):
        limits.append("The contact patch is wide for these sizes, so Hertz theory is rough here.")
    if r2[0] < 0 and abs(r2[0]) < 1.2 * r1[0]:
        limits.append("The two surfaces nearly fit each other, so Hertz theory is rough here.")
    return mats, pmax, half, width, keys, limits


def _fixes(c: Contact, width, reserve):
    if not reserve[0] < 1.5:
        return []
    to = np.ceil(width[0] * 1.5 / reserve[0] * 2000) / 2  # mm, to the next 0.5
    return [
        Suggestion(
            f"{c.name}.width",
            "increase",
            float(width[0] * 1000),
            float(to),
            "mm",
            "A wider contact lowers the pressure.",
        )
    ]


def _mode(c, ident, title, strength_name, reserve, pmax, half, width, keys, limits, method):
    return Mode(
        id=f"{c.name}.{ident}",
        where=c.name,
        part=c.name,
        kind="overload",
        title=title,
        reserve=reserve,
        cycles=overload_cycles(reserve),
        method=method,
        figures={
            "peak contact pressure": (float(pmax[0]), "MPa"),
            "contact half width": (float(half[0]), "mm"),
            "strength used": (float(strength_name[0]), "MPa"),
        },
        limits=limits,
        inputs=keys,
        fixes=_fixes(c, width, reserve),
    )


def surface_yield(ctx: Context, c: Contact):
    mats, pmax, half, width, keys, limits = _setup(ctx, c)
    strength = np.minimum(*[ctx.prop(m, "yield_strength") for m in mats])
    with np.errstate(divide="ignore"):
        reserve = (0.5 * strength / (SHEAR * pmax)) ** 2
    keys = keys + [f"{m.name}.yield_strength" for m in mats]
    limits = limits + ["This is the onset of yield under the surface, without friction."]
    return _mode(
        c,
        "surface_yield",
        "contact surface yields",
        strength,
        reserve,
        pmax,
        half,
        width,
        keys,
        limits,
        f"{HERTZ}: shear 0.30 pmax against 0.5 × yield (Tresca)",
    )


def polymer_pressure(ctx: Context, c: Contact):
    mats, pmax, half, width, keys, limits = _setup(ctx, c)
    strengths = []
    for m in mats:
        if m.kind == "polymer":
            prop = "pressure_limit" if "pressure_limit" in m.props else "yield_strength"
            strengths.append(ctx.prop(m, prop))
            keys = keys + [f"{m.name}.{prop}"]
    if not strengths:
        return None
    strength = np.min(strengths, axis=0)
    with np.errstate(divide="ignore"):
        reserve = (strength / pmax) ** 2
    limits = limits + ["Plastics creep, so a load held for long can dent below this pressure."]
    return _mode(
        c,
        "pressure",
        "plastic surface is crushed",
        strength,
        reserve,
        pmax,
        half,
        width,
        keys,
        limits,
        f"{HERTZ}: peak pressure against the pressure limit, else yield",
    )


def contact_fatigue(ctx: Context, c: Contact):
    turns = ctx.optional(
        c, "cycles_per_turn", default(1.0, "", "one contact per cycle of the mechanism")
    )
    count = turns[0] * ctx.cycles_wanted
    return NotAssessed(
        c.name,
        f"{c.name}: contact fatigue life (pitting)",
        f"No surface fatigue data is built in, so {count:.3g} contacts cannot be judged.",
        ("surface strength against cycles for these materials, at the working temperature",),
    )


CONTACT = [surface_yield, polymer_pressure, contact_fatigue]
