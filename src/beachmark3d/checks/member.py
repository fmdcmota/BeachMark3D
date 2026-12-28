"""Links and shafts, treated as straight bars between two of their joints.

Member axes: 1 runs from the start joint to the end joint, 3 is the joint axis at the
start (for a link, its thickness lies along it) and 2 completes the set (the width).
They turn with the part, so a load fixed in space reverses in a turning shaft.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..model import Member
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, default, goodman, overload_cycles, stress_cycles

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


def _level_unknown(ctx: Context, mesh, shaft: str) -> bool:
    """Whether the design gives no part that shows where along `shaft` this gear sits."""
    turning = [ctx.mech.joints[j].child for j in (mesh.joint_a, mesh.joint_b)]
    return shaft in turning and all(p in ("", *turning) for p in (mesh.part_a, mesh.part_b))


@dataclass
class Loads:
    """Every load on a member, as forces at points, in member axes and N and m."""

    forces: np.ndarray  # (n, T, m, 3)
    points: np.ndarray  # (T, m, 3), from the start joint
    moments: np.ndarray  # (n, T, m, 3), each load's moment about the start joint
    length: float  # between the two joints
    basis: np.ndarray  # (3, 3), columns are the member axes in the body's own
    origin: np.ndarray  # the start joint in the body's axes
    ends: dict[str, np.ndarray]
    notes: list[str]
    keys: list[str]

    def at(self, cuts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Internal force and moment (n, T, k, 3) at `cuts` (T, k) along the member.

        They are those on the face that looks towards the end joint, and the moment is
        about the point of the line between the joints.
        """
        below = self.points[:, None, :, 0] < cuts[:, :, None]  # (T, k, m)
        # Outside all the loads there is no section, only what is left of the balance.
        inside = (below.any(2) & ~below.all(2))[None, :, :, None]
        cut = np.zeros((*cuts.shape, 3))
        cut[:, :, 0] = cuts
        force = -np.einsum("tki,ntic->ntkc", below * 1.0, self.forces) * inside
        moment = -np.einsum("tki,ntic->ntkc", below * 1.0, self.moments) * inside
        return force, moment - np.cross(cut[None], force)


def member_loads(ctx: Context, member: Member) -> Loads:
    """The loads on a member and on the parts fixed to it."""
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
    ends_at = (member.start, member.end)
    # Parts fixed to this one, such as the wheels on a shaft, pass on their loads where
    # they are joined to it.
    fixed = ctx.mech.fixed_to(body.name)
    for name in (body.name, *fixed):
        hub = None
        if name in fixed:
            on = fixed[name]
            frame = on.frame_parent if on.parent == body.name else on.frame_child
            hub = pos + rot @ frame.origin

        def add(force, point, couple, hub=hub, here=False):
            if hub is not None and not here:
                point, couple = hub, couple + np.cross(point - hub, force)
            loads.append((force, point, couple))

        for joint in ctx.mech.joints.values():
            if joint.name not in motion.reaction or name not in (joint.child, joint.parent):
                continue
            sense = 1.0 if joint.child == name else -1.0
            axes = motion.joint_rot[joint.name]
            wrench = motion.reaction[joint.name]
            force = sense * np.einsum("tij,ntj->nti", axes, wrench[..., :3])
            couple = sense * np.einsum("tij,ntj->nti", axes, wrench[..., 3:])
            # The load of an end joint on a part fixed here enters where that joint is.
            add(force, motion.joint_pos[joint.name], couple, here=joint.name in ends_at)
            if joint.name in (member.start, member.end):
                ends[joint.name] = force
        for act in motion.applied.get(name, []):
            add(act.force, act.point, act.couple)
            keys += act.keys
    if any(_level_unknown(ctx, mesh, body.name) for mesh in ctx.mech.gears.values()):
        notes.append(
            "Tooth forces are taken in the plane of the gear's joint; where the gear sits "
            "along the axis is not known."
        )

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

    forces = np.stack([local(f) for f, _, _ in loads], axis=2)  # (n, T, m, 3)
    points = np.stack([place(p) for _, p, _ in loads], axis=1)  # (T, m, 3)
    couples = np.stack([local(c) for _, _, c in loads], axis=2)
    moments = np.cross(points[None], forces) + couples  # about the start joint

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
    return Loads(forces, points, moments, length, basis, start, ends, notes, keys)


def section_loads(ctx: Context, member: Member) -> Sections:
    """Axial force, shears, bending moments and torque either side of every load."""
    loads = member_loads(ctx, member)
    eps = 1e-6 * loads.length
    along = loads.points[:, :, 0]
    force, moment = loads.at(np.concatenate([along - eps, along + eps], axis=1))
    return Sections(
        N=force[..., 0],
        V2=force[..., 1],
        V3=force[..., 2],
        M2=moment[..., 1],
        M3=moment[..., 2],
        T=moment[..., 0],
        length=loads.length,
        ends=loads.ends,
        notes=loads.notes,
        keys=loads.keys,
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
    if "layer_factor" in member.dims:  # tested on this printer, so it replaces the table's
        keys.append(f"{member.body}.layer_factor")
        ratio = ctx.dim(member, "layer_factor", "")
    else:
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


def _surface(
    ctx: Context, member: Member, material, ultimate: np.ndarray, keys: list[str]
) -> tuple[np.ndarray | float, list[str]]:
    """Marin surface factor of a metal part, (n,), and what to say about it."""
    if material.kind != "metal":
        return 1.0, []
    notes = []
    if ctx.prop(material, "E")[0] < 150e9:
        notes.append("The surface factor is fitted to steels.")
    a, b = FINISH[member.options.get("finish", "machined")]
    ka = np.minimum(a * (ultimate / 1e6) ** b, 1.0)
    if "finish" in member.options and "surface_factor" not in member.dims:
        return ka, notes
    keys.append(f"{member.body}.surface_factor")
    why = (
        f"the {member.kind} surface is taken as machined; set `finish` if it is ground or "
        "hot rolled"
    )
    return ctx.optional(member, "surface_factor", default(float(ka[0]), "", why)), notes


def link_yield(ctx: Context, member: Member) -> Mode:
    """Yielding of the link."""
    ctx = ctx.at_peaks()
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
    ctx = ctx.at_peaks()
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    sigma, tau = _section(ctx, member, loads, keys)
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)
    slope = _strength(ctx, material, "fatigue_slope", keys)[:, None, None]
    ultimate = _strength(ctx, material, "ultimate", keys)
    factor = _layers(ctx, member, material, loads, keys)
    surface, finish_notes = _surface(ctx, member, material, ultimate, keys)
    low, high = sigma.min(axis=1), sigma.max(axis=1)  # (n, k, p)
    weak = np.where(high > 0, factor[:, None, None], 1.0)
    history = np.moveaxis(sigma, 1, 0)  # (T, n, k, p)
    count = stress_cycles(history, slope, ultimate[:, None, None] * weak)  # (n, k, p)
    reserve, life = goodman(
        low,
        high,
        (fatigue * surface)[:, None, None] * weak,
        slope,
        ultimate[:, None, None] * weak,
        ctx.cycles_wanted * count,
    )
    life = life / count
    worst = np.unravel_index(np.argmin(reserve[0]), reserve[0].shape)
    reserve, life = reserve.min(axis=(1, 2)), life.min(axis=(1, 2))
    notes = loads.notes + _link_notes(ctx, member, loads) + finish_notes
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
        "strength at 1e6 cycles, Marin surface factor for metals (Shigley ch. 6)",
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
    ctx = ctx.at_peaks()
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


def _has_eyes(member: Member) -> bool:
    return "eye_width" in member.dims and "edge" in member.dims


def _eye_loads(ctx: Context, member: Member, loads: Sections, keys: list[str]):
    """Per pinned end: pin diameter (n,), load on the eye and its sideways part, (n, T)."""
    motion = ctx.motion
    rot = motion.rot[member.body]
    span = motion.joint_pos[member.end][0] - motion.joint_pos[member.start][0]
    axis = rot @ (rot[0].T @ span / np.linalg.norm(span))  # (T, 3)
    ends = []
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
        side = np.linalg.norm(force - (outward * pull)[..., None] * axis, axis=-1)
        # A push into the body of the link does not load the eye's ligaments.
        ends.append((d, np.hypot(np.maximum(pull, 0), side), side))
    if not ends:
        raise MissingInput("neither end of the link has a pin", [f"{member.body}.eye_width"])
    return ends


NARROW = "The eye is no wider than its pin, so nothing beside the hole holds the pin."


def _wider_than_pin(need: float, d: float) -> float:
    """The eye width that leaves `need` beside the hole, and always some material."""
    return d + max(need, 0.5e-3)


def link_eye(ctx: Context, member: Member) -> Mode | NotAssessed:
    """Tearing of the eyes."""
    ctx = ctx.at_peaks()
    if not _has_eyes(member):
        return NotAssessed(
            member.body,
            f"the eyes of {member.body} tear or crack",
            "the eyes were not checked for tearing or for cracking from repeated load; give "
            "eye_width (width across the eye) and edge (material between the hole and the "
            "end of the part)",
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

    worst = []  # per end: (reserve, net stress, tear stress, force, pin d)
    for d, history, _ in _eye_loads(ctx, member, loads, keys):
        load = history.max(axis=1)
        net = load / (np.maximum(width - d, 1e-9) * t)
        tear = load / (2 * edge * t)
        with np.errstate(divide="ignore", invalid="ignore"):
            reserve = strength * factor / np.maximum(net, np.sqrt(3) * tear)
        worst.append((np.where(width > d, reserve, 0.0), net, tear, load, d))
    reserve = np.min([w[0] for w in worst], axis=0)
    _, net, tear, load, d = min(worst, key=lambda w: w[0][0])
    narrow = any(width[0] <= w[4][0] for w in worst)
    fixes = []
    if narrow:
        now = member.dims["eye_width"].nominal
        allowed = strength[0] * factor[0] * t[0]
        to = max(_wider_than_pin(TARGET * w[3][0] / allowed, w[4][0]) for w in worst)
        fixes = [_fix(member, "eye_width", now, to, "there has to be material beside the hole")]
    elif reserve[0] < TARGET:
        need = TARGET / reserve[0]
        if net[0] >= np.sqrt(3) * tear[0]:
            now = member.dims["eye_width"].nominal
            to = d[0] + (now - d[0]) * need
            fixes = [_fix(member, "eye_width", now, to, "more material beside the hole")]
        else:
            now = member.dims["edge"].nominal
            fixes = [_fix(member, "edge", now, now * need, "more material beyond the hole")]
        fixes += _layer_fix(member, factor)
    figures = {
        "force": (float(load[0]), "N"),
        "net tension": (float(net[0]), "MPa"),
        "tear-out shear": (float(tear[0]), "MPa"),
    }
    title, notes = f"an eye of {member.body} tears", []
    if narrow:
        figures = {"eye width": (float(width[0]), "mm"), "pin diameter": (float(d[0]), "mm")}
        title, notes = f"the eye of {member.body} is no wider than its pin", [NARROW]
    return Mode(
        f"{member.body}.eye",
        member.body,
        member.body,
        "overload",
        title,
        reserve,
        overload_cycles(reserve),
        "net tension F/((w-d)t) against yield and tear-out F/(2et) against yield/sqrt(3) "
        "(lug analysis, mechanicalc)",
        figures=figures,
        limits=notes + loads.notes + ["The stress concentration at the hole is not included."],
        inputs=keys,
        fixes=fixes,
    )


def eye_fatigue(ctx: Context, member: Member) -> Mode | None:
    """Cracking of the eyes."""
    ctx = ctx.at_peaks()
    if not _has_eyes(member):
        return None  # link_eye lists the gap
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    width = _size(ctx, member, "eye_width", keys)
    t = _size(ctx, member, "thickness", keys)
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)
    slope = _strength(ctx, material, "fatigue_slope", keys)
    ultimate = _strength(ctx, material, "ultimate", keys)
    factor = _layers(ctx, member, material, loads, keys)
    keys.append(f"{member.body}.eye_stress_factor")
    why = "stress concentration at a pin-loaded hole, times the net section stress"
    kt = ctx.optional(member, "eye_stress_factor", default(3.5, "", why, 2.5, 5.0))

    worst = []  # per end: (reserve, life, lowest stress, highest stress, pin d, sideways share)
    needs = []  # per end: the eye width that would reach the target
    for d, history, side in _eye_loads(ctx, member, loads, keys):
        per_newton = kt / (np.maximum(width - d, 1e-9) * t)
        low, high = history.min(axis=1) * per_newton, history.max(axis=1) * per_newton
        count = stress_cycles((history * per_newton[:, None]).T, slope, ultimate * factor)
        reserve, life = goodman(
            low, high, fatigue * factor, slope, ultimate * factor, ctx.cycles_wanted * count
        )
        share = side[0].max() / max(history[0].max(), 1e-30)
        # The reserve goes as the material beside the hole.
        gap = np.maximum(width - d, 1e-9)[0]
        needs.append(_wider_than_pin(gap * TARGET / reserve[0], d[0]))
        wide = width > d
        reserve, life = np.where(wide, reserve, 0.0), np.where(wide, life / count, 0.0)
        worst.append((reserve, life, low, high, d, share))
    reserve = np.min([w[0] for w in worst], axis=0)
    life = np.min([w[1] for w in worst], axis=0)
    _, _, low, high, d, share = min(worst, key=lambda w: w[0][0])
    notes = list(loads.notes)
    if share > 0.3:
        notes.append(
            "The load on the eye is partly sideways. Only its size is followed, so a "
            "sideways load that reverses is not counted as a swing."
        )
    narrow = any(width[0] <= w[4][0] for w in worst)
    figures = {
        "alternating stress": (float((high[0] - low[0]) / 2), "MPa"),
        "mean stress": (float((high[0] + low[0]) / 2), "MPa"),
    }
    if narrow:
        figures = {"eye width": (float(width[0]), "mm"), "pin diameter": (float(d[0]), "mm")}
        notes = [NARROW] + notes
    fixes = []
    if reserve[0] < TARGET:
        now = member.dims["eye_width"].nominal
        to = max(needs) if narrow else d[0] + (now - d[0]) * TARGET / reserve[0]
        fixes = [_fix(member, "eye_width", now, to, "more material beside the hole")]
        fixes += _layer_fix(member, factor)
    return Mode(
        f"{member.body}.eye_fatigue",
        member.body,
        member.body,
        "fatigue",
        f"an eye of {member.body} cracks from repeated load",
        reserve,
        life,
        "net section stress F/((w-d)t) × stress concentration, Goodman on a Basquin line "
        "through the strength at 1e6 cycles",
        figures=figures,
        limits=notes,
        inputs=keys,
        fixes=fixes,
    )


def _shaft_factor(ctx: Context, member: Member, keys: list[str]) -> np.ndarray:
    keys.append(f"{member.body}.stress_factor")
    why = "a modest step, groove or cross hole is assumed somewhere on the shaft"
    return ctx.optional(member, "stress_factor", default(1.5, "", why, 1.0, 2.5))


def _shear_scale(
    ctx: Context, member: Member, material, factor: np.ndarray, keys: list[str]
) -> np.ndarray:
    """What to multiply a shaft's torsion stress by, when its strength is scaled by `factor`.

    Torsion shears planes along and across the axis alike, so a printed shaft has its
    layers in full shear whichever way it was printed.
    """
    if not material.printed:
        return np.ones_like(factor)
    if "layer_factor" in member.dims:
        ratio = _size(ctx, member, "layer_factor", keys)
    else:
        ratio = _strength(ctx, material, "layer_ratio", keys)
    ratio = np.minimum(ratio, 1.0)
    return np.maximum(factor / ratio, 1.0)


def _shear_notes(scale: np.ndarray, tau: np.ndarray) -> list[str]:
    if scale[0] <= 1.001 or not np.any(tau[0]):
        return []
    return [
        "Torsion shears the layers however the shaft is printed, so the torsion stress is "
        "raised to allow for the weaker bond between them."
    ]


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
    ctx = ctx.at_peaks()
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    d = _size(ctx, member, "d", keys)[:, None, None]
    strength = _strength(ctx, material, "yield_strength", keys)
    factor = _layers(ctx, member, material, loads, keys)
    kf = _shaft_factor(ctx, member, keys)[:, None, None]
    bending = 32 * np.hypot(loads.M2, loads.M3) / (np.pi * d**3)
    sigma = 4 * np.abs(loads.N) / (np.pi * d**2) + bending
    scale = _shear_scale(ctx, member, material, factor, keys)
    tau = 16 * np.abs(loads.T) / (np.pi * d**3) * scale[:, None, None]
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
        limits=_shaft_notes(member, loads) + _shear_notes(scale, loads.T),
        inputs=keys,
        fixes=_shaft_fix(member, reserve),
    )


def shaft_fatigue(ctx: Context, member: Member) -> Mode:
    """Fatigue of the shaft."""
    # Turns are counted over the equal steps, the stresses with the ends among them.
    spins = [np.abs(ctx.motion.spin[j]).mean() for j in (member.start, member.end)]
    ctx = ctx.at_peaks()
    loads = section_loads(ctx, member)
    material = _material(ctx, member)
    keys = list(loads.keys)
    sigma, _ = _section(ctx, member, loads, keys)  # (n, T, k, p), turning with the shaft
    d = ctx.dim(member, "d", "the diameter")[:, None, None]
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)
    slope = _strength(ctx, material, "fatigue_slope", keys)[:, None, None]
    ultimate = _strength(ctx, material, "ultimate", keys)
    factor = _layers(ctx, member, material, loads, keys)
    scale = _shear_scale(ctx, member, material, factor, keys)
    tau = 16 * loads.T / (np.pi * d**3) * scale[:, None, None]
    kf = _shaft_factor(ctx, member, keys)[:, None, None]
    surface, finish_notes = _surface(ctx, member, material, ultimate, keys)
    notes = _shaft_notes(member, loads) + _shear_notes(scale, loads.T) + finish_notes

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
    # One stress cycle for each turn, or for each swing of the stress at a point on the
    # shaft if that is more, as in a rocking shaft. A swing that is small beside that of
    # the other stress is not counted.
    turns = max(spins) * ctx.motion.period / (2 * np.pi)
    bend = np.moveaxis(sigma, 1, 0)  # (T, n, k, p)
    twist = np.moveaxis(tau, 1, 0)[..., None]
    swing_bend, swing_twist = np.ptp(bend, axis=0), np.sqrt(3) * np.ptp(twist, axis=0)
    strong = (ultimate * factor)[:, None, None]
    count = np.maximum(
        np.where(swing_bend >= swing_twist / 2, stress_cycles(bend, slope, strong), 1),
        np.where(
            swing_twist >= swing_bend / 2,
            stress_cycles(twist, slope, strong / np.sqrt(3)),
            1,
        ),
    )
    count = np.maximum(count, turns)  # (n, k, p)
    reserve, life = goodman(
        mean - alt,
        mean + alt,
        (fatigue * surface * factor)[:, None, None],
        slope,
        (ultimate * factor)[:, None, None],
        ctx.cycles_wanted * count,
    )
    life = life / count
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


LINK = [link_yield, link_fatigue, link_buckling, link_eye, eye_fatigue]
SHAFT = [shaft_yield, shaft_fatigue]
