"""Worm and wheel: shafts square to each other that pass by. Gear a is the worm.

teeth_a is the number of starts, teeth_b the teeth of the wheel, `module` the axial module of
the worm (the wheel's own), `worm_diameter` its pitch diameter and `pressure_angle` the normal
one. The sliding between the teeth is large, so its friction is part of the tooth force that
the solver works with, and so of the torque the motor must give. Shigley ch. 13 and 15.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np

from ..results import MissingInput, Mode, NotAssessed, Suggestion
from . import bevel, meshframe
from .base import Context, default, heating, overload_cycles, peak_rise
from .gear import form_factor


def lead_angle(starts, module, worm_diameter):
    return np.arctan(starts * module / worm_diameter)


def efficiency(mu, alpha, lead):
    """With the worm driving."""
    t = np.tan(lead)
    return (np.cos(alpha) - mu * t) / (np.cos(alpha) + mu / t)


def self_locking(mu, alpha, lead):
    """Whether the wheel cannot turn the worm."""
    return mu >= np.cos(alpha) * np.tan(lead)


def contact(link, x, gear):
    """Pitch point, the worm's axis, and the way from the worm into the wheel."""
    a, b = (link._frames(x, gear[s]) for s in "ab")
    za = a[0][:, 2]
    on_a, on_b, _ = meshframe.between_axes(a[3], za, b[3], b[0][:, 2])
    n = on_b - on_a
    n = n / np.linalg.norm(n)
    point = on_a + gear["worm_radius"] * n
    # What the row acts along: the worm's axis, leant by the lead angle.
    way = np.cross(za, n)
    return point, za - gear["hand"] * math.tan(gear["lead"]) * way, n


def angles(link, x, gear):
    point, along, n = contact(link, x, gear)
    za = link._frames(x, gear["a"])[0][:, 2]
    return meshframe.turns(link, x, gear, meshframe.frame(n, za))


def column(gear, sigma, along, radial, shaft):
    """What the force between the teeth does, friction included.

    `along`, `radial` and `shaft` are the same for unit forces along the kinematic row, from
    the worm into the wheel and along the worm's axis. The multiplier is the force along the
    worm's axis, which is the wheel's tangential force.
    """
    lead, alpha, hand = gear["lead"], gear["alpha"], gear["hand"]
    across = (shaft - along) * hand / math.tan(lead)
    rub = sigma * gear["mu"] * gear.get("slide", 0.0)
    cos, sin = math.cos(lead), math.sin(lead)
    total = (
        math.cos(alpha) * (cos * shaft - hand * sin * across)
        + sigma * math.sin(alpha) * radial
        + rub * (cos * across + hand * sin * shaft)
    )
    return total / (math.cos(alpha) * cos + rub * hand * sin)


def coupling(link, mesh, a, b, starts, teeth, module, alpha, hand) -> dict:
    diameter = mesh.dims["worm_diameter"].nominal
    part_a = mesh.part_a or link.joints[a].child
    part_b = mesh.part_b or link.joints[b].child
    gear = dict(
        kind="worm", name=mesh.name, a=a, b=b, part_a=part_a, part_b=part_b,
        ga=link.group[part_a], gb=link.group[part_b], alpha=alpha, lean=0.0, push=-1.0,
        way=1.0, level=0.0, worm_radius=diameter / 2, hand=hand,
        lead=float(lead_angle(starts, module, diameter)), mu=0.0,
        contact=contact, angles=angles,
    )  # fmt: skip
    _, _, n = contact(link, link.start, gear)
    za = link._frames(link.start, a)[0][:, 2]
    return meshframe.finish(link, gear, meshframe.frame(n, za))


def crossed(link, mesh, a, b, teeth_a, teeth_b, module, alpha) -> dict:
    """A mesh whose shafts are not parallel: a worm if it has a worm diameter, else bevel."""
    from ..kinematics import SolveError

    def refuse(why):
        raise SolveError(f"gear mesh {mesh.name}: the two shafts are not parallel. {why}")

    if mesh.internal:
        refuse("A ring gear needs parallel shafts")
    ends, centres = [], []
    for side, i in (("a", a), ("b", b)):
        _, _, _, at = link._frames(link.start, i)
        part = getattr(mesh, f"part_{side}")
        if part and part != link.joints[i].child:
            g, held = link.group[part], link.within[part]
            at = link.start[0][g] + link.start[1][g] @ held.origin
        centres.append(at)
        ends.append(link._frames(link.start, i)[0][:, 2])
    on_a, on_b, sine = meshframe.between_axes(centres[0], ends[0], centres[1], ends[1])
    miss = float(np.linalg.norm(on_b - on_a))
    if "worm_diameter" in mesh.dims:
        if sine < 0.999 or miss < module:
            refuse("A worm and wheel need shafts square to each other that pass by")
        hand = -1.0 if mesh.options.get("hand") == "left" else 1.0
        made_for = (mesh.dims["worm_diameter"].nominal + module * teeth_b) / 2
        if abs(miss - made_for) > 0.05 * module:
            link.notes.append(
                f"gear mesh {mesh.name}: the shafts pass {miss * 1000:.4g} mm apart, but this "
                f"worm and wheel are made for {made_for * 1000:.4g} mm"
            )
        return coupling(link, mesh, a, b, teeth_a, teeth_b, module, alpha, hand)
    apex = (on_a + on_b) / 2
    apex_a, apex_b = centres[0] - apex, centres[1] - apex
    if miss > 0.1 * module:
        refuse(
            "Bevel gears need axes that cross; for a worm give its pitch diameter as worm_diameter"
        )
    if abs(apex_a @ ends[0]) < module or abs(apex_b @ ends[1]) < module:
        refuse("For bevel gears, draw each joint on its own gear's side of where the axes cross")
    return bevel.coupling(link, mesh, a, b, teeth_a, teeth_b, module, alpha, apex_a, apex_b)


def set_friction(link, gear, sampler, library) -> str | None:
    """The friction the solver takes between these teeth. Returns what is missing, if it is."""
    mesh = link.mech.gears[gear["name"]]
    value = mesh.dims.get("friction")
    if value is None:
        names = [mesh.materials.get(s) for s in "ab"]
        found = library.pair(*names, "dry") if all(names) else None
        value = found.mu if found else None
    if value is None:
        gear["mu"] = 0.0
        return "no friction figure for these two materials: give friction on the gear pair"
    gear["mu"] = float(value.nominal)
    held = self_locking(gear["mu"], gear["alpha"], gear["lead"])
    if held and link.driven == gear["b"]:  # the wheel drives: there is no motion to solve
        gear["mu"] = 0.0
    return None


# Checks


def _setup(ctx: Context, mesh) -> SimpleNamespace:
    signed = ctx.motion.mesh_force.get(mesh.name)
    if signed is None:
        raise MissingInput("the tooth force could not be solved", [f"{mesh.name}.mesh_force"])
    starts = ctx.dim(mesh, "teeth_a", "the number of starts of the worm")
    teeth = ctx.dim(mesh, "teeth_b", "the number of teeth of the wheel")
    module = ctx.dim(mesh, "module", "the module")
    alpha = ctx.dim(mesh, "pressure_angle", "the pressure angle")
    d = ctx.dim(mesh, "worm_diameter", "the pitch diameter of the worm")
    worm, wheel = (ctx.material(mesh.materials.get(s), mesh.name, s) for s in "ab")
    if "friction" in mesh.dims:
        key, value = f"{mesh.name}.friction", mesh.dims["friction"]
    else:
        pair = ctx.library.pair(worm.name, wheel.name, "dry")
        if pair is None:
            raise MissingInput(
                f"no friction data for {worm.name} on {wheel.name}", [f"{mesh.name}.friction"]
            )
        key, value = f"{pair.key}.friction", pair.mu
    mu = ctx.sampler.draw(key, value)
    if ctx.motion.ends:
        signed = np.concatenate([signed, ctx.motion.ends.mesh_force[mesh.name]], axis=1)
    lead = lead_angle(starts, module, d)
    spin = np.abs(ctx.motion.spin[mesh.joint_a])
    part = mesh.part_b or ctx.mech.joints[mesh.joint_b].child
    keys = [
        f"{mesh.name}.{n}"
        for n in ("teeth_a", "teeth_b", "module", "pressure_angle", "worm_diameter")
    ]
    rubbing = spin[None, :] * (d / 2 / np.cos(lead))[:, None]  # (n, T) m/s
    # With the worm driving. It sets the force square to the teeth from the wheel's force.
    across = np.maximum(np.cos(alpha) * np.cos(lead) - mu * np.sin(lead), 1e-6)
    normal = np.abs(signed[:, : len(spin)]) / across[:, None]
    return SimpleNamespace(
        mesh=mesh, starts=starts, teeth=teeth, module=module, alpha=alpha, d=d, lead=lead,
        mu=mu, worm=worm, wheel=wheel, part=part, keys=[*keys, key], spin=spin,
        force=np.max(np.abs(signed), axis=1), speed=spin,
        rubbing=rubbing, lost=mu[:, None] * normal * rubbing,
        efficiency=efficiency(mu, alpha, lead), limits=[],
    )  # fmt: skip


def _name(g) -> str:
    return g.part.replace("_", " ")


def _made(g, ident, kind, title, reserve, cycles, method, figures, inputs=(), fixes=()) -> Mode:
    return Mode(
        f"{g.mesh.name}.{ident}",
        g.mesh.name,
        g.part,
        kind,
        title,
        reserve,
        cycles,
        method,
        figures,
        list(dict.fromkeys(g.limits)),
        list(dict.fromkeys([*g.keys, *inputs])),
        list(fixes),
    )


def _width_fix(g, width, reserve) -> list[Suggestion]:
    if not reserve[0] < 1.5 or reserve[0] <= 0:
        return []
    to = float(np.ceil(width[0] * 1.5 / reserve[0] * 2000) / 2)
    why = "A wider wheel carries the load with less stress."
    return [
        Suggestion(f"{g.mesh.name}.face_width", "increase", float(width[0] * 1000), to, "mm", why)
    ]


def wheel_bending(ctx: Context, mesh):
    """Wheel tooth breaks."""
    g = _setup(ctx, mesh)
    width = ctx.dim(mesh, "face_width", "the face width of the wheel") * mesh.covered
    if not np.all(np.isclose(g.alpha, np.radians(20), atol=1e-3)):
        why = "the tooth form factor is only known for a 20 degree pressure angle"
        raise MissingInput(why, [f"{mesh.name}.pressure_angle"])
    if np.any(g.teeth < 12):
        raise MissingInput("there is no tooth form factor below 12 teeth", [f"{mesh.name}.teeth_b"])
    normal = g.module * np.cos(g.lead)
    y = form_factor(g.teeth)
    pitch = g.spin.max() * g.starts * g.module / 2  # the wheel's pitch line speed
    kv = (6.1 + pitch) / 6.1 if g.wheel.kind == "metal" else np.ones_like(pitch)
    stress = kv * g.force / (width * normal * y)
    strength = ctx.prop(g.wheel, "yield_strength")
    inputs = [f"{g.wheel.name}.yield_strength", f"{mesh.name}.face_width"]
    if g.wheel.printed and g.wheel.kind == "polymer":
        strength = strength * ctx.prop(g.wheel, "layer_ratio")
        inputs.append(f"{g.wheel.name}.layer_ratio")
        g.limits.append("The strength across printed layers is used.")
    g.limits.append(
        "The wheel is taken as the weaker of the two; the worm's thread is not checked."
    )
    with np.errstate(divide="ignore"):
        reserve = strength / stress
    return _made(
        g,
        "wheel_tooth_bending",
        "overload",
        f"{_name(g)} tooth breaks off or bends",
        reserve,
        overload_cycles(reserve),
        "Lewis bending of the wheel tooth, normal module, against yield (Shigley ch. 15)",
        {
            "bending stress": (float(stress[0]), "MPa"),
            "strength": (float(strength[0]), "MPa"),
            "efficiency": (float(g.efficiency[0]), ""),
            "lead angle": (float(g.lead[0]), "deg"),
        },
        inputs,
        _width_fix(g, width, reserve),
    )


def wheel_flank(ctx: Context, mesh):
    """Wheel flank pitting."""
    g = _setup(ctx, mesh)
    return NotAssessed(
        mesh.name,
        f"{_name(g)} flank fatigue",
        "The pitting life of a worm wheel rests on rating factors that are not built in",
        ("the maker's surface rating for this wheel",),
    )


def wheel_wear(ctx: Context, mesh):
    """Wheel teeth wear."""
    g = _setup(ctx, mesh)
    if g.wheel.kind != "polymer" and "bronze" not in g.wheel.name.lower():
        return NotAssessed(
            mesh.name,
            f"{_name(g)} tooth wear",
            "Wear of a hard metal wheel depends on its lubrication and is not worked out",
            ("wear data for this pair",),
        )
    width = ctx.dim(mesh, "face_width", "the face width of the wheel") * mesh.covered
    rate, key = ctx.wear_rate(mesh, g.worm.name, g.wheel.name)
    along = np.abs(g.lost) / np.maximum(g.mu, 1e-9)[:, None]  # normal force times sliding, W
    work = along.mean(axis=1) * ctx.motion.period  # N m of sliding in a cycle
    # All the teeth of the wheel share it, each over its flank of 2 modules deep.
    area = g.teeth * width * 2 * g.module / np.cos(g.alpha)
    depth = rate * work / area
    usual = default(
        0.1 * g.module[0],
        "mm",
        "wear allowed: 0.1 of the module",
        0.05 * g.module[0],
        0.2 * g.module[0],
    )
    limit = ctx.optional(mesh, "wear_limit", usual)
    if "wear_rate" not in mesh.dims:
        g.limits.append("The wear rate is for dry running.")
    g.limits.append("The wear is spread evenly over the wheel's flanks; the worm's is left out.")
    with np.errstate(divide="ignore"):
        cycles = limit / depth
    return _made(
        g,
        "wheel_tooth_wear",
        "wear",
        f"{_name(g)} teeth wear thin",
        cycles / ctx.cycles_wanted,
        cycles,
        "Archard wear over the sliding of the worm on the wheel",
        {
            "wear per cycle": (float(depth[0]), "um"),
            "wear allowed": (float(limit[0]), "mm"),
            "sliding speed": (float(g.rubbing[0].max()), "m/s"),
        },
        [key, f"{mesh.name}.wear_limit", f"{mesh.name}.face_width"],
        _width_fix(g, width, cycles / ctx.cycles_wanted),
    )


def overheating(ctx: Context, mesh):
    """Worm mesh overheats."""
    g = _setup(ctx, mesh)
    width = ctx.dim(mesh, "face_width", "the face width of the wheel")
    wheel = g.teeth * g.module
    # The two faces and rim of the wheel, and the worm as a cylinder as long as 2 pi modules.
    area = np.pi * wheel**2 / 2 + np.pi * wheel * width + np.pi * g.d * 4 * np.pi * g.module
    usual = default(25.0, "W/m2K", "cooling of gears turning in open air", 10.0, 50.0)
    h = ctx.optional(mesh, "h", usual)
    ambient = ctx.sampler.draw("duty.ambient", ctx.mech.duty.ambient)
    if g.wheel.kind == "polymer":
        hot = ctx.prop(g.wheel, "max_temp")
        inputs = [f"{g.wheel.name}.max_temp"]
    else:
        oil = default(363.15, "degC", "what ordinary oil and grease stand", 343.15, 373.15)
        hot, inputs = ctx.sampler.draw(f"{mesh.name}.max_temp", oil), [f"{mesh.name}.max_temp"]
    rise = peak_rise(g.lost, ctx.motion.period) / (h * area)
    reserve, cycles = heating(ctx, np.maximum(hot - ambient, 0), rise)
    g.limits.append(
        "All of the friction loss is taken to leave through the wheel and the worm in open air. "
        "A housing with more surface runs cooler."
    )
    return _made(
        g,
        "mesh_overheating",
        "heat",
        "worm and wheel overheat",
        reserve,
        cycles,
        "friction power of the mesh / (h × surface of worm and wheel)",
        {
            "friction power": (float(g.lost[0].mean()), "W"),
            "temperature rise": (float(rise[0]), "K rise"),
            "efficiency": (float(g.efficiency[0]), ""),
        },
        [*inputs, f"{mesh.name}.h", f"{mesh.name}.face_width", "duty.ambient"],
    )


def holds(ctx: Context, mesh):
    """Worm holds the load."""
    if mesh.options.get("must_hold") != "yes":
        return None
    g = _setup(ctx, mesh)
    reserve = g.mu / (np.cos(g.alpha) * np.tan(g.lead))
    g.limits.append("Shaking and vibration can make a worm that holds at rest creep.")
    return _made(
        g,
        "holds",
        "function",
        "does not hold the load",
        reserve,
        overload_cycles(reserve),
        "a wheel cannot turn its worm where friction is at least cos(pressure angle) x tan(lead)",
        {"lead angle": (float(g.lead[0]), "deg"), "friction": (float(g.mu[0]), "")},
    )


def mesh_check(ctx: Context, mesh) -> Mode:
    """Whether worm and wheel mesh."""
    g = _setup(ctx, mesh)
    pos, rot = ctx.motion.joint_pos, ctx.motion.joint_rot
    za, zb = (rot[j][0][:, 2] for j in (mesh.joint_a, mesh.joint_b))
    on_a, on_b, _ = meshframe.between_axes(pos[mesh.joint_a][0], za, pos[mesh.joint_b][0], zb)
    apart = float(np.linalg.norm(on_b - on_a))
    made_for = (g.d + g.teeth * g.module) / 2
    # Teeth of standard depth reach each other while the shafts are within 2 modules of right.
    reserve = np.maximum(2 - np.abs(apart - made_for) / g.module, 0)
    say = f"the worm and {_name(g)} pass {apart * 1000:.4g} mm apart, for {made_for[0] * 1000:.4g}"
    limits = ["Only the distance between the two shafts is checked."]
    return Mode(
        f"{mesh.name}.mesh",
        mesh.name,
        g.part,
        "works",
        "teeth may not mesh",
        reserve,
        overload_cycles(reserve),
        "distance of the shafts against half of worm diameter plus wheel diameter",
        {"shafts apart": (apart, "mm"), "made for": (float(made_for[0]), "mm")},
        limits,
        g.keys[:5],
        say=say,
    )


WORM = [wheel_bending, wheel_flank, wheel_wear, overheating, holds]
