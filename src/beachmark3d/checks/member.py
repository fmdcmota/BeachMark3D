"""Links and shafts, treated as straight bars between two of their joints.

Member axes: 1 runs from the start joint to the end joint, 3 is the joint axis at the
start (for a link, its thickness lies along it) and 2 completes the set (the width).
They turn with the part, so a load fixed in space reverses in a turning shaft.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

import numpy as np

from ..model import Member
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, default, goodman, overload_cycles

POINTS = np.arange(36) * 2 * np.pi / 36  # round the surface of a round section
TARGET = 1.5  # the nominal reserve that suggested sizes aim for
# Marin surface factor ka = a * Sut^b, Sut in MPa (Shigley, table 6-2).
FINISH = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "hot_rolled": (57.7, -0.718)}


@dataclass
class Sections:
    """Internal loads in member axes, each (n, T, stations), in N and N m."""

    N: np.ndarray  # axial, tension positive
    V2: np.ndarray
    V3: np.ndarray
    M2: np.ndarray
    M3: np.ndarray
    T: np.ndarray  # torque
    length: float  # between the two joints, m
    ends: dict[str, np.ndarray]  # start and end joint -> (n, T, 3) force on the body
    notes: list[str]
    keys: list[str]  # sampler keys used


def _unit(v: np.ndarray) -> np.ndarray:
    size = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.divide(v, size, out=np.zeros_like(v), where=size > 1e-9)


def _spin(rot: np.ndarray, dt: float) -> np.ndarray:
    """Angular velocity (T, 3) in the world, by central difference round the cycle."""
    step = np.roll(rot, -1, 0) @ np.roll(rot, 1, 0).transpose(0, 2, 1)
    skew = np.stack([step[:, 2, 1] - step[:, 1, 2], step[:, 0, 2] - step[:, 2, 0]], -1)
    skew = np.column_stack([skew, step[:, 1, 0] - step[:, 0, 1]])
    sine = np.linalg.norm(skew, axis=1) / 2
    cosine = (np.trace(step, axis1=1, axis2=2) - 1) / 2
    return _unit(skew) * (np.arctan2(sine, cosine) / (2 * dt))[:, None]


def _rate(x: np.ndarray, dt: float) -> np.ndarray:
    return (np.roll(x, -1, 0) - np.roll(x, 1, 0)) / (2 * dt)


def _external(ctx: Context, body, keys: list[str]):
    """The given loads on `body` as (force, point, couple) in the world."""
    motion = ctx.motion
    pos, rot = motion.pos[body.name], motion.rot[body.name]
    steps = len(motion.time)
    dt = motion.period / steps
    for load in ctx.mech.loads:
        if load.body != body.name:
            continue
        key = f"load.{load.name}"
        keys.append(key)
        size = ctx.sampler.draw(key, load.size)[:, None, None]
        if load.schedule:
            at, scale = np.array(load.schedule, float).T
            size = size * np.interp(motion.time / motion.period, at, scale, period=1)[:, None]
        point = pos + rot @ load.point
        if load.direction == "with_world":
            way = np.broadcast_to(load.vector, (steps, 3))
        elif load.direction == "with_body":
            way = rot @ load.vector
        elif load.kind == "moment":
            way = -_unit(_spin(rot, dt))
        else:
            way = -_unit(_rate(point, dt))
        vector = size * way
        nothing = np.zeros_like(vector)
        if load.kind == "moment":
            yield nothing, point, vector
        else:
            yield vector, point, nothing


def _weight(ctx: Context, body, keys: list[str]):
    """Weight and inertia: one force at the centre of mass, and the inertial couple."""
    if body.com is None:
        raise MissingInput("the centre of mass is not given", [f"{body.name}.com"])
    motion = ctx.motion
    rot = motion.rot[body.name]
    dt = motion.period / len(motion.time)
    point = motion.pos[body.name] + rot @ body.com
    accel = (np.roll(point, -1, 0) - 2 * point + np.roll(point, 1, 0)) / dt**2
    key = f"{body.name}.mass"
    keys.append(key)
    mass = ctx.sampler.draw(key, body.mass)[:, None, None]
    force = mass * (ctx.mech.gravity - accel)
    couple = np.zeros_like(force)
    if body.inertia is not None:
        omega = _spin(rot, dt)
        inertia = rot @ body.inertia @ rot.transpose(0, 2, 1)
        momentum = np.einsum("tij,tj->ti", inertia, omega)
        couple = couple - (
            np.einsum("tij,tj->ti", inertia, _rate(omega, dt)) + np.cross(omega, momentum)
        )
    return force, point, couple


def _teeth(ctx: Context, name: str):
    """Meshes on body `name`: the two parts of each tooth force, without its sense.

    Returns (radial, tangential, point) per mesh. The force on the body is
    radial + s * tangential with s = +1 or -1.
    """
    motion = ctx.motion
    for mesh in ctx.mech.gears.values():
        ends = [ctx.mech.joints[j] for j in (mesh.joint_a, mesh.joint_b)]
        if name not in (ends[0].child, ends[1].child):
            continue
        side = 1.0 if ends[0].child == name else -1.0
        unknown = f"the direction of the tooth force of mesh {mesh.name} is not known"
        if mesh.name not in motion.mesh_force:
            raise MissingInput(unknown, [f"{mesh.name}.mesh_force"])
        dims = {}
        for dim in ("teeth_a", "module", "pressure_angle"):
            dims[dim] = ctx.dim(mesh, dim, f"{dim} of the mesh")[0]
        axis = motion.joint_rot[mesh.joint_a][:, :, 2]
        other = motion.joint_rot[mesh.joint_b][:, :, 2]
        if np.any(np.abs(np.sum(axis * other, 1)) < 0.999):
            raise MissingInput(f"{unknown}: the gear axes are not parallel", [f"{mesh.name}.axes"])
        centre = motion.joint_pos[mesh.joint_a]
        apart = motion.joint_pos[mesh.joint_b] - centre
        apart = _unit(apart - np.sum(apart * axis, 1)[:, None] * axis)
        if mesh.internal:
            apart = -apart
        radius = dims["module"] * dims["teeth_a"] / 2
        point = centre + radius * apart
        if side < 0:
            # Gear b takes the contact in the plane of its own joint.
            offset = motion.joint_pos[mesh.joint_b] - centre
            point = point + np.sum(offset * axis, 1)[:, None] * axis
        size = side * np.abs(motion.mesh_force[mesh.name])[:, :, None]
        angle = dims["pressure_angle"]
        yield (
            -size * np.sin(angle) * apart,
            size * np.cos(angle) * np.cross(axis, apart),
            point,
        )


def section_loads(ctx: Context, member: Member) -> Sections:
    """Axial force, shears, bending moments and torque either side of every load."""
    motion = ctx.motion
    body = ctx.mech.bodies[member.body]
    pos, rot = motion.pos[body.name], motion.rot[body.name]
    keys: list[str] = []
    notes: list[str] = []
    for joint in (member.start, member.end):
        if joint not in motion.reaction:
            raise MissingInput(f"no load is known at the joint {joint}", [f"{body.name}.{joint}"])

    # (force (n, T, 3), point (T, 3), couple (n, T, 3)), all in the world.
    loads = []
    ends = {}
    for joint in ctx.mech.joints.values():
        if joint.name not in motion.reaction or body.name not in (joint.child, joint.parent):
            continue
        sense = 1.0 if joint.child == body.name else -1.0
        axes = motion.joint_rot[joint.name]
        wrench = motion.reaction[joint.name]
        force = sense * np.einsum("tij,ntj->nti", axes, wrench[..., :3])
        couple = sense * np.einsum("tij,ntj->nti", axes, wrench[..., 3:])
        loads.append((force, motion.joint_pos[joint.name], couple))
        if joint.name in (member.start, member.end):
            ends[joint.name] = force
    loads.extend(_external(ctx, body, keys))
    if body.mass is not None:
        loads.append(_weight(ctx, body, keys))

    def in_body(point):
        return np.einsum("tji,tj->ti", rot, point - pos)

    start = in_body(motion.joint_pos[member.start])[0]
    along = in_body(motion.joint_pos[member.end])[0] - start
    length = float(np.linalg.norm(along))
    if length < 1e-9:
        raise MissingInput("the two end joints are at one point", [f"{body.name}.end"])
    e1 = along / length
    for third in (rot[0].T @ motion.joint_rot[member.start][0][:, 2], [0, 0, 1], [0, 1, 0]):
        e3 = third - np.dot(third, e1) * e1
        if np.linalg.norm(e3) > 0.1:
            break
    e3 = e3 / np.linalg.norm(e3)
    basis = np.column_stack([e1, np.cross(e3, e1), e3])
    frame = rot @ basis  # (T, 3, 3), columns are the member axes in the world

    def local(vector):
        return np.einsum("tji,ntj->nti", frame, vector)

    def place(point):
        return (in_body(point) - start) @ basis

    teeth = list(_teeth(ctx, body.name))
    if teeth:
        # The sense of each tooth force is the one that balances the body.
        origin = motion.joint_pos[member.start]
        force = sum(f for f, _, _ in loads) + sum(r for r, _, _ in teeth)
        moment = sum(np.cross(p - origin, f) + c for f, p, c in loads)
        moment = moment + sum(np.cross(p - origin, r) for r, _, p in teeth)
        misses = []
        senses = list(product((1.0, -1.0), repeat=len(teeth)))
        for signs in senses:
            f = force + sum(s * t for s, (_, t, _) in zip(signs, teeth, strict=True))
            m = moment + sum(
                s * np.cross(p - origin, t) for s, (_, t, p) in zip(signs, teeth, strict=True)
            )
            misses.append(np.sum(f**2, -1) + np.sum(m**2, -1) / length**2)
        best = np.argmin(misses, axis=0)  # (n, T)
        for i, (radial, tangent, point) in enumerate(teeth):
            sign = np.array([s[i] for s in senses])[best][:, :, None]
            loads.append((radial + sign * tangent, point, np.zeros_like(radial)))
        notes.append(
            "Tooth forces are taken in the plane of the gear's joint; where the gear sits "
            "along the axis is not known."
        )

    forces = np.stack([local(f) for f, _, _ in loads], axis=2)  # (n, T, m, 3)
    points = np.stack([place(p) for _, p, _ in loads], axis=1)  # (T, m, 3)
    couples = np.stack([local(c) for _, _, c in loads], axis=2)
    moments = np.cross(points[None], forces) + couples  # about the start joint

    eps = 1e-6 * length
    along = points[:, :, 0]
    cuts = np.concatenate([along - eps, along + eps], axis=1)  # (T, k)
    below = along[:, None, :] < cuts[:, :, None]  # (T, k, m)
    # Outside all the loads there is no section, only what is left of the balance.
    inside = (below.any(2) & ~below.all(2))[None, :, :, None]
    cut = np.zeros((*cuts.shape, 3))
    cut[:, :, 0] = cuts
    force = -np.einsum("tki,ntic->ntkc", below * 1.0, forces) * inside
    moment = -np.einsum("tki,ntic->ntkc", below * 1.0, moments) * inside
    moment = moment - np.cross(cut[None], force)

    largest = np.linalg.norm(forces, axis=-1).max(axis=(1, 2))  # (n,)
    total = forces.sum(2)
    far = moments.sum(2) - np.cross(np.array([length, 0.0, 0.0]), total)
    miss = np.maximum(
        np.linalg.norm(total, axis=-1).max(1), np.linalg.norm(far, axis=-1).max(1) / length
    )
    share = float(np.max(miss / np.maximum(largest, 1e-9) * (largest > 1e-6)))
    if share > 0.01:
        notes.append(
            f"The loads on {body.name} do not balance: they are out by {share:.0%} of the "
            "largest load, so its stresses may be wrong by about that much."
        )
    return Sections(
        N=force[..., 0],
        V2=force[..., 1],
        V3=force[..., 2],
        M2=moment[..., 1],
        M3=moment[..., 2],
        T=moment[..., 0],
        length=length,
        ends=ends,
        notes=notes,
        keys=keys,
    )


def _material(ctx: Context, member: Member):
    return ctx.material(ctx.mech.bodies[member.body].material, member.body, "part")


def _layers(ctx: Context, member: Member, material, start_end: Sections, keys: list[str]):
    """Tension strength of a printed part as a share of its in-plane strength, (n,)."""
    if not material.printed:
        return np.ones(ctx.sampler.n)
    body = ctx.mech.bodies[member.body]
    build = body.build_dir
    if build is None and "layers" in member.options:
        build = np.eye(3)["xyz".index(member.options["layers"])]
    if build is None:
        ratio = material.props.get("layer_ratio")
        if ratio is None:
            ctx.prop(material, "layer_ratio")  # raises
        low = min(ratio.nominal, 1.0)
        keys.append(f"{member.body}.layer_factor")
        why = (
            f"the print direction of {member.body} is not known, so its strength lies between "
            "the weakest and the strongest way of printing it; giving `layers` removes this"
        )
        return ctx.optional(member, "layer_factor", default(np.sqrt(low), "", why, low, 1.0))
    ratio = ctx.prop(material, "layer_ratio")
    keys.append(f"{material.name}.layer_ratio")
    rot = ctx.motion.rot[member.body]
    joint_pos = ctx.motion.joint_pos
    axis = rot[0].T @ (joint_pos[member.end][0] - joint_pos[member.start][0])
    cos2 = (np.dot(axis, build) / (np.linalg.norm(axis) * np.linalg.norm(build))) ** 2
    return np.minimum(1.0, ratio / max(cos2, 1e-12))


def _size(ctx: Context, member: Member, name: str, keys: list[str]) -> np.ndarray:
    keys.append(f"{member.body}.{name}")
    return ctx.dim(member, name, f"the {name} of the {member.kind}")


def _strength(ctx: Context, material, name: str, keys: list[str]) -> np.ndarray:
    keys.append(f"{material.name}.{name}")
    return ctx.prop(material, name)


def _column(x: np.ndarray) -> np.ndarray:
    return x[:, None, None, None]


def _section(ctx: Context, member: Member, loads: Sections, keys: list[str]):
    """Normal stress at the outer points (n, T, k, p) and the peak shear stress (n, T, k)."""
    shear = np.hypot(loads.V2, loads.V3)
    if "d" in member.dims:
        d = _size(ctx, member, "d", keys)[:, None, None]
        area = np.pi * d**2 / 4
        bend = (32 / (np.pi * d**3))[..., None] * (
            loads.M2[..., None] * np.sin(POINTS) - loads.M3[..., None] * np.cos(POINTS)
        )
        tau = 4 * shear / (3 * area) + 16 * np.abs(loads.T) / (np.pi * d**3)
    else:
        w = _size(ctx, member, "width", keys)[:, None, None]
        t = _size(ctx, member, "thickness", keys)[:, None, None]
        area = w * t
        y = np.array([1, 1, -1, -1])
        z = np.array([1, -1, 1, -1])
        bend = (6 * loads.M2 / (w * t**2))[..., None] * z
        bend = bend - (6 * loads.M3 / (t * w**2))[..., None] * y
        long, short = np.maximum(w, t), np.minimum(w, t)
        torsion = np.abs(loads.T) * (3 + 1.8 * short / long) / (long * short**2)
        tau = 1.5 * shear / area + torsion
    return (loads.N / area)[..., None] + bend, tau


def _fix(member: Member, name: str, now: float, to: float, why: str) -> Suggestion:
    to = float(np.ceil(to * 2000 - 1e-6) / 2)  # next 0.5 mm
    return Suggestion(f"{member.body}.{name}", "increase", now * 1e3, to, "mm", why)


def _layer_fix(member: Member, factor: np.ndarray) -> list[Suggestion]:
    if factor[0] > 0.99:
        return []
    why = "layers that run along the part keep its full strength"
    return [Suggestion(f"{member.body}.layers", "replace", None, None, "", why)]


def _link_notes(ctx: Context, member: Member, loads: Sections) -> list[str]:
    widest = max(member.dims[k].nominal for k in ("width", "thickness", "d") if k in member.dims)
    if loads.length < 5 * widest:
        return ["The part is short for its size, so treating it as a slender beam is rough."]
    return []


def link_yield(ctx: Context, member: Member) -> Mode:
    """Yielding of the link."""
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    sigma, tau = _section(ctx, member, loads, keys)
    strength = _strength(ctx, material, "yield_strength", keys)
    factor = _layers(ctx, member, material, loads, keys)
    stress = np.sqrt(sigma**2 + 3 * tau[..., None] ** 2)
    allowed = _column(strength) * np.where(sigma >= 0, _column(factor), 1.0)
    with np.errstate(divide="ignore"):
        reserve = (allowed / stress).min(axis=(1, 2, 3))
    fixes = []
    if reserve[0] < TARGET:
        name = "d" if "d" in member.dims else "thickness"
        now = member.dims[name].nominal
        why = "every stress in the section falls at least as fast as this size grows"
        fixes = [_fix(member, name, now, now * TARGET / reserve[0], why)]
        fixes += _layer_fix(member, factor)
    return Mode(
        f"{member.body}.yield",
        member.body,
        member.body,
        "overload",
        f"{member.body} yields",
        reserve,
        overload_cycles(reserve),
        "N/A +/- Mc/I at the outer points, shear and torsion added by von Mises, "
        "against yield (beam theory, Shigley ch. 3)",
        figures={
            "peak stress": (float(stress[0].max()), "MPa"),
            "yield strength": (float(strength[0]), "MPa"),
            "layer factor": (float(factor[0]), ""),
        },
        limits=loads.notes + _link_notes(ctx, member, loads),
        inputs=keys,
        fixes=fixes,
    )


def link_fatigue(ctx: Context, member: Member) -> Mode:
    """Fatigue of the link."""
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    sigma, tau = _section(ctx, member, loads, keys)
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)[:, None, None]
    slope = _strength(ctx, material, "fatigue_slope", keys)[:, None, None]
    ultimate = _strength(ctx, material, "ultimate", keys)[:, None, None]
    factor = _layers(ctx, member, material, loads, keys)
    low, high = sigma.min(axis=1), sigma.max(axis=1)  # (n, k, p)
    weak = np.where(high > 0, factor[:, None, None], 1.0)
    reserve, life = goodman(low, high, fatigue * weak, slope, ultimate * weak, ctx.cycles_wanted)
    worst = np.unravel_index(np.argmin(reserve[0]), reserve[0].shape)
    reserve, life = reserve.min(axis=(1, 2)), life.min(axis=(1, 2))
    notes = loads.notes + _link_notes(ctx, member, loads)
    if np.sqrt(3) * tau[0].max() > 0.3 * np.abs(sigma[0]).max():
        notes.append("Shear and torsion are not small here and the fatigue check leaves them out.")
    fixes = []
    if reserve[0] < TARGET:
        name = "d" if "d" in member.dims else "thickness"
        now = member.dims[name].nominal
        why = "every stress in the section falls at least as fast as this size grows"
        fixes = [_fix(member, name, now, now * TARGET / reserve[0], why)]
        fixes += _layer_fix(member, factor)
    return Mode(
        f"{member.body}.fatigue",
        member.body,
        member.body,
        "fatigue",
        f"{member.body} cracks from fatigue",
        reserve,
        life,
        "Goodman on the normal stress at each outer point, Basquin line through the "
        "strength at 1e6 cycles (Shigley ch. 6)",
        figures={
            "alternating stress": (float((high[0][worst] - low[0][worst]) / 2), "MPa"),
            "mean stress": (float((high[0][worst] + low[0][worst]) / 2), "MPa"),
        },
        limits=notes,
        inputs=keys,
        fixes=fixes,
    )


def link_buckling(ctx: Context, member: Member) -> Mode | None:
    """Buckling of the link."""
    loads = section_loads(ctx, member)
    push = np.maximum(-loads.N, 0).max(axis=(1, 2))  # (n,)
    if push.max() <= 1e-9:
        return None
    material = _material(ctx, member)
    keys = list(loads.keys)
    E = _strength(ctx, material, "E", keys)
    Sy = _strength(ctx, material, "yield_strength", keys)
    why = "the ends are taken as free to tilt across the plane of motion; stiff ends give 0.65"
    keys.append(f"{member.body}.k_across")
    k_across = ctx.optional(member, "k_across", default(1.0, "", why, 0.65, 1.0))
    if "d" in member.dims:
        d = _size(ctx, member, "d", keys)
        area = np.pi * d**2 / 4
        radius = np.stack([d / 4, d / 4])
    else:
        w = _size(ctx, member, "width", keys)
        t = _size(ctx, member, "thickness", keys)
        area = w * t
        radius = np.stack([w, t]) / np.sqrt(12)  # in the plane of motion, across it
    slender = np.stack([np.ones_like(k_across), k_across]) * loads.length / radius  # (2, n)
    euler = slender >= np.sqrt(2 * np.pi**2 * E / Sy)
    johnson = Sy - (Sy * slender / (2 * np.pi)) ** 2 / E
    critical = np.where(euler, np.pi**2 * E / slender**2, johnson)
    weak = int(np.argmin(critical[:, 0]))
    critical = critical.min(axis=0) * area
    with np.errstate(divide="ignore"):
        reserve = critical / push
    notes = loads.notes + ["The link is taken as straight and pushed through its joint centres."]
    if material.kind == "polymer":
        notes.append("A plastic link held under load creeps, so it can buckle sooner than this.")
    fixes = []
    if reserve[0] < TARGET:
        name = "d" if "d" in member.dims else ("width", "thickness")[weak]
        now = member.dims[name].nominal
        # Euler load goes as the cube of the size that bends; Johnson roughly as the size.
        power = (1 / 4 if name == "d" else 1 / 3) if euler[weak, 0] else 1.0
        why = "this is the size that sets how easily the link bows"
        fixes = [_fix(member, name, now, now * (TARGET / reserve[0]) ** power, why)]
    return Mode(
        f"{member.body}.buckling",
        member.body,
        member.body,
        "overload",
        f"{member.body} buckles",
        reserve,
        overload_cycles(reserve),
        ("Euler" if euler[weak, 0] else "Johnson")
        + " column, K = 1 in the plane of motion (Shigley ch. 4)",
        figures={
            "peak compression": (float(push[0]), "N"),
            "critical load": (float(critical[0]), "N"),
            "slenderness": (float(slender[weak, 0]), ""),
        },
        limits=notes,
        inputs=keys,
        fixes=fixes,
    )


def link_eye(ctx: Context, member: Member) -> Mode | NotAssessed:
    """Tearing of the eyes."""
    if "eye_width" not in member.dims or "edge" not in member.dims:
        return NotAssessed(
            member.body,
            f"the eyes of {member.body} tear",
            "the eyes were not checked; give eye_width (width across the eye) and edge "
            "(material from the hole to the end)",
            (f"{member.body}.eye_width", f"{member.body}.edge"),
        )
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    width = _size(ctx, member, "eye_width", keys)
    edge = _size(ctx, member, "edge", keys)
    t = _size(ctx, member, "thickness", keys)
    strength = _strength(ctx, material, "yield_strength", keys)
    factor = _layers(ctx, member, material, loads, keys)

    motion = ctx.motion
    rot = motion.rot[member.body]
    span = motion.joint_pos[member.end][0] - motion.joint_pos[member.start][0]
    axis = rot @ (rot[0].T @ span / np.linalg.norm(span))  # (T, 3)
    worst = []  # per end: (reserve, net stress, tear stress, force, pin d)
    for joint, outward in ((member.start, -1.0), (member.end, 1.0)):
        if ctx.mech.joints[joint].kind == "fixed":
            continue
        iface = ctx.mech.interfaces.get(joint)
        if iface is None:
            raise MissingInput(f"the pin size at {joint} is not given", [f"{joint}.d"])
        d = ctx.dim(iface, "d", "the pin diameter")
        keys.append(f"{joint}.d")
        force = loads.ends[joint]
        pull = outward * np.einsum("ntj,tj->nt", force, axis)
        side = force - (outward * pull)[..., None] * axis
        # A push into the body of the link does not load the eye's ligaments.
        load = np.hypot(np.maximum(pull, 0), np.linalg.norm(side, axis=-1)).max(axis=1)
        net = load / (np.maximum(width - d, 1e-9) * t)
        tear = load / (2 * edge * t)
        with np.errstate(divide="ignore"):
            reserve = strength * factor / np.maximum(net, np.sqrt(3) * tear)
        worst.append((reserve, net, tear, load, d))
    if not worst:
        raise MissingInput("neither end of the link has a pin", [f"{member.body}.eye_width"])
    reserve = np.min([w[0] for w in worst], axis=0)
    _, net, tear, load, d = min(worst, key=lambda w: w[0][0])
    fixes = []
    if reserve[0] < TARGET:
        need = TARGET / reserve[0]
        if net[0] >= np.sqrt(3) * tear[0]:
            now = member.dims["eye_width"].nominal
            to = d[0] + (now - d[0]) * need
            fixes = [_fix(member, "eye_width", now, to, "more material beside the hole")]
        else:
            now = member.dims["edge"].nominal
            fixes = [_fix(member, "edge", now, now * need, "more material beyond the hole")]
        fixes += _layer_fix(member, factor)
    return Mode(
        f"{member.body}.eye",
        member.body,
        member.body,
        "overload",
        f"an eye of {member.body} tears",
        reserve,
        overload_cycles(reserve),
        "net tension F/((w-d)t) against yield and tear-out F/(2et) against yield/sqrt(3) "
        "(lug analysis, mechanicalc)",
        figures={
            "force": (float(load[0]), "N"),
            "net tension": (float(net[0]), "MPa"),
            "tear-out shear": (float(tear[0]), "MPa"),
        },
        limits=loads.notes + ["The stress concentration at the hole is not included."],
        inputs=keys,
        fixes=fixes,
    )


def _shaft_factor(ctx: Context, member: Member, keys: list[str]) -> np.ndarray:
    keys.append(f"{member.body}.stress_factor")
    why = "a modest step, groove or cross hole is assumed somewhere on the shaft"
    return ctx.optional(member, "stress_factor", default(1.5, "", why, 1.0, 2.5))


def de_goodman(sigma_a, sigma_m, tau_a, tau_m, kf, kfs):
    """Alternating and mean von Mises stress of a shaft (Shigley eq. 7-7)."""
    alt = np.hypot(kf * sigma_a, np.sqrt(3) * kfs * tau_a)
    mean = np.hypot(kf * sigma_m, np.sqrt(3) * kfs * tau_m)
    return alt, mean


def _shaft_fix(member: Member, reserve: np.ndarray) -> list[Suggestion]:
    if reserve[0] >= TARGET:
        return []
    now = member.dims["d"].nominal
    why = "bending and torsion strength go as the cube of the diameter"
    return [_fix(member, "d", now, now * (TARGET / reserve[0]) ** (1 / 3), why)]


def _shaft_notes(member: Member, loads: Sections) -> list[str]:
    if loads.length < 5 * member.dims["d"].nominal:
        return loads.notes + ["The shaft is short, and shear across it is not included."]
    return loads.notes


def shaft_yield(ctx: Context, member: Member) -> Mode:
    """Yielding of the shaft."""
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    d = _size(ctx, member, "d", keys)[:, None, None]
    strength = _strength(ctx, material, "yield_strength", keys)
    factor = _layers(ctx, member, material, loads, keys)
    kf = _shaft_factor(ctx, member, keys)[:, None, None]
    bending = 32 * np.hypot(loads.M2, loads.M3) / (np.pi * d**3)
    sigma = 4 * np.abs(loads.N) / (np.pi * d**2) + bending
    tau = 16 * np.abs(loads.T) / (np.pi * d**3)
    stress = kf * np.sqrt(sigma**2 + 3 * tau**2)
    with np.errstate(divide="ignore"):
        reserve = strength * factor / stress.max(axis=(1, 2))
    return Mode(
        f"{member.body}.yield",
        member.body,
        member.body,
        "overload",
        f"{member.body} yields",
        reserve,
        overload_cycles(reserve),
        "von Mises of bending, axial and torsion stress with Kf, against yield (Shigley eq. 7-15)",
        figures={
            "peak stress": (float(stress[0].max()), "MPa"),
            "yield strength": (float(strength[0]), "MPa"),
            "layer factor": (float(factor[0]), ""),
        },
        limits=_shaft_notes(member, loads),
        inputs=keys,
        fixes=_shaft_fix(member, reserve),
    )


def _surface(ctx: Context, member: Member, ultimate: np.ndarray, keys: list[str]) -> np.ndarray:
    finish = member.options.get("finish", "machined").replace("_", " ")
    if finish not in FINISH:
        raise MissingInput(
            f"no surface factor for the finish {finish!r}", [f"{member.body}.finish"]
        )
    a, b = FINISH[finish]
    ka = np.minimum(a * (ultimate / 1e6) ** b, 1.0)
    if "finish" in member.options:
        return ka
    keys.append(f"{member.body}.surface_factor")
    why = "the shaft surface is taken as machined; set `finish` if it is ground or hot rolled"
    return ctx.optional(member, "surface_factor", default(float(ka[0]), "", why))


def shaft_fatigue(ctx: Context, member: Member) -> Mode:
    """Fatigue of the shaft."""
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    sigma, _ = _section(ctx, member, loads, keys)  # (n, T, k, p), turning with the shaft
    d = ctx.dim(member, "d", "the diameter")[:, None, None]
    tau = 16 * loads.T / (np.pi * d**3)
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)
    slope = _strength(ctx, material, "fatigue_slope", keys)[:, None, None]
    ultimate = _strength(ctx, material, "ultimate", keys)
    factor = _layers(ctx, member, material, loads, keys)
    kf = _shaft_factor(ctx, member, keys)[:, None, None]
    notes = _shaft_notes(member, loads)
    surface = 1.0
    if material.kind == "metal":
        surface = _surface(ctx, member, ultimate, keys)
        if ctx.prop(material, "E")[0] < 150e9:
            notes = notes + ["The surface factor is fitted to steels."]

    high, low = sigma.max(axis=1), sigma.min(axis=1)  # (n, k, p)
    twist_high, twist_low = tau.max(axis=1)[..., None], tau.min(axis=1)[..., None]
    alt, mean = de_goodman(
        (high - low) / 2,
        (high + low) / 2,
        (twist_high - twist_low) / 2,
        (twist_high + twist_low) / 2,
        kf,
        kf,
    )
    reserve, life = goodman(
        mean - alt,
        mean + alt,
        (fatigue * surface * factor)[:, None, None],
        slope,
        (ultimate * factor)[:, None, None],
        ctx.cycles_wanted,
    )
    worst = np.unravel_index(np.argmin(reserve[0]), reserve[0].shape)
    reserve, life = reserve.min(axis=(1, 2)), life.min(axis=(1, 2))
    fixes = _shaft_fix(member, reserve)
    if fixes:
        fixes += _layer_fix(member, factor)
    return Mode(
        f"{member.body}.fatigue",
        member.body,
        member.body,
        "fatigue",
        f"{member.body} cracks from fatigue",
        reserve,
        life,
        "DE-Goodman with rotating bending at 36 points round the shaft (Shigley eq. 7-7); "
        "Marin surface factor for metals",
        figures={
            "alternating stress": (float(alt[0][worst]), "MPa"),
            "mean stress": (float(mean[0][worst]), "MPa"),
        },
        limits=notes,
        inputs=keys,
        fixes=fixes,
    )


LINK = [link_yield, link_fatigue, link_buckling, link_eye]
SHAFT = [shaft_yield, shaft_fatigue]
