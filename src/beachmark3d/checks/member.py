"""Links and shafts, treated as straight bars between two of their joints, and imported
parts checked from their shape, by cuts square to the line between two joints.

Member axes: 1 runs from the start joint to the end joint, 3 is the joint axis at the
start (for a link, its thickness lies along it) and 2 completes the set (the width).
They turn with the part, so a load fixed in space reverses in a turning shaft.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from .. import eyes, infill, names, starts
from ..cad.cuts import Section, Solid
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
    return ctx.dim(member, name, f"the {name} of the {_word(member)}")


def _word(member: Member) -> str:
    return "part" if member.kind == "shape" else member.kind


def _strength(ctx: Context, material, name: str, keys: list[str]) -> np.ndarray:
    keys.append(f"{material.name}.{name}")
    return ctx.prop(material, name)


def _column(x: np.ndarray) -> np.ndarray:
    return x[:, None, None, None]


def _section(ctx: Context, member: Member, loads: Sections, keys: list[str]):
    """Normal stress at the outer points (n, T, k, p) and the peak shear stress (n, T, k)."""
    shear = np.hypot(loads.V2, loads.V3)
    axial, through, across, sheared, twist = 1.0, 1.0, 1.0, 1.0, 1.0
    if f := infill.bar(ctx, member, keys):
        axial, through, across, sheared, twist = (
            v[:, None, None] for v in (f.axial, f.through, f.across, f.shear, f.twist)
        )
    M2, M3 = loads.M2 * through, loads.M3 * across
    shear = shear * sheared
    T = loads.T * twist
    if "d" in member.dims:
        d = _size(ctx, member, "d", keys)[:, None, None]
        area = np.pi * d**2 / 4
        bend = (32 / (np.pi * d**3))[..., None] * (
            M2[..., None] * np.sin(POINTS) - M3[..., None] * np.cos(POINTS)
        )
        tau = 4 * shear / (3 * area) + 16 * np.abs(T) / (np.pi * d**3)
    else:
        w = _size(ctx, member, "width", keys)[:, None, None]
        t = _size(ctx, member, "thickness", keys)[:, None, None]
        area = w * t
        y = np.array([1, 1, -1, -1])
        z = np.array([1, -1, 1, -1])
        bend = (6 * M2 / (w * t**2))[..., None] * z
        bend = bend - (6 * M3 / (t * w**2))[..., None] * y
        long, short = np.maximum(w, t), np.minimum(w, t)
        torsion = np.abs(T) * (3 + 1.8 * short / long) / (long * short**2)
        tau = 1.5 * shear / area + torsion
    return (loads.N * axial / area)[..., None] + bend, tau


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
        short = ["The part is short for its size, so treating it as a slender beam is rough."]
        return short + infill.notes(member)
    return infill.notes(member)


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
        f"the {_word(member)} surface is taken as machined; set `finish` if it is ground or "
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
        fixes = infill.fixes(member, reserve, TARGET, fixes) + _layer_fix(member, factor)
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
    strong = ultimate[:, None, None] * weak
    endurance = (fatigue * surface)[:, None, None] * weak
    line = np.reshape(slope, (ctx.sampler.n, -1))[:, :1, None]
    reserve, life = starts.added(ctx, reserve, life, low, high, endurance, line, strong)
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
        fixes = infill.fixes(member, reserve, TARGET, fixes) + _layer_fix(member, factor)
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
        exponent=np.reshape(slope, (ctx.sampler.n, -1))[:, 0],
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
    if f := infill.bar(ctx, member, keys):
        area = area / f.axial
        # The radius of gyration goes as the root of second moment over area.
        radius = radius * np.sqrt(f.axial / np.stack([f.across, f.through]))
    slender = np.stack([np.ones_like(k_across), k_across]) * loads.length / radius  # (2, n)
    euler = slender >= np.sqrt(2 * np.pi**2 * E / Sy)
    johnson = Sy - (Sy * slender / (2 * np.pi)) ** 2 / E
    critical = np.where(euler, np.pi**2 * E / slender**2, johnson)
    weak = int(np.argmin(critical[:, 0]))
    critical = critical.min(axis=0) * area
    with np.errstate(divide="ignore"):
        reserve = critical / push
    notes = loads.notes + ["The link is taken as straight and pushed through its joint centres."]
    notes += infill.notes(member)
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
        fixes = infill.fixes(member, reserve, TARGET, fixes)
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


def _hole(ctx: Context, member: Member, joint: str, d: np.ndarray) -> np.ndarray:
    """(n,) The diameter of the hole in the part that the pin of diameter `d` runs in: the
    drawn one, or the pin and its clearance. The hole, not the pin, is missing material."""
    iface = ctx.mech.interfaces[joint]
    gap = iface.dims.get("clearance") or iface.drawn_clearance
    hole = d + (max(gap.nominal, 0.0) if gap else 0.0)
    body = ctx.mech.bodies[member.body]
    try:
        point, way = _joint_line(ctx, member.body, joint)
        return np.maximum(hole, 2 * eyes.hole_radius(body, point, way))
    except eyes.CannotSay:
        return hole


def _eye_loads(ctx: Context, member: Member, loads: Sections, keys: list[str]):
    """Per pinned end: hole diameter (n,), load on the eye and its sideways part, (n, T)."""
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
        hole = _hole(ctx, member, joint, d)
        ends.append((hole, np.hypot(np.maximum(pull, 0), side), side))
    if not ends:
        raise MissingInput(
            f"neither end of the {_word(member)} has a pin", [f"{member.body}.eye_width"]
        )
    return ends


NARROW = "The eye is no wider than its hole, so nothing beside the hole holds the pin."


def _wider_than_pin(need: float, d: float) -> float:
    """The eye width that leaves `need` beside the hole, and always some material."""
    return d + max(need, 0.5e-3)


def link_eye(ctx: Context, member: Member) -> Mode | NotAssessed:
    """Tearing of the eyes."""
    ctx = ctx.at_peaks()
    if not _has_eyes(member):
        thick = member.kind == "shape" and "thickness" not in member.dims
        return NotAssessed(
            member.body,
            f"the eyes of {member.body} tear or crack",
            "the eyes were not checked for tearing or for cracking from repeated load; give "
            "eye_width (width across the eye) and edge (material between the hole and the "
            "end of the part)" + (", and the thickness of the eye" if thick else ""),
            (f"{member.body}.eye_width", f"{member.body}.edge")
            + ((f"{member.body}.thickness",) if thick else ()),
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
        net = net * infill.ligament(ctx, member, (width - d) / 2, t, keys)
        tear = load / (2 * edge * t) * infill.ligament(ctx, member, edge, t, keys)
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
        fixes = infill.fixes(member, reserve, TARGET, fixes) + _layer_fix(member, factor)
    figures = {
        "force": (float(load[0]), "N"),
        "net tension": (float(net[0]), "MPa"),
        "tear-out shear": (float(tear[0]), "MPa"),
    }
    title, notes = f"an eye of {member.body} tears", []
    if narrow:
        figures = {"eye width": (float(width[0]), "mm"), "hole diameter": (float(d[0]), "mm")}
        title, notes = f"the eye of {member.body} is no wider than its hole", [NARROW]
    return Mode(
        f"{member.body}.eye",
        member.body,
        member.body,
        "overload",
        title,
        reserve,
        overload_cycles(reserve),
        "net tension F/((w-d)t), d the hole, against yield and tear-out F/(2et) against "
        "yield/sqrt(3) "
        "(lug analysis, mechanicalc)",
        figures=figures,
        limits=notes
        + loads.notes
        + ["The stress concentration at the hole is not included."]
        + infill.notes(member),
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
        per_newton = per_newton * infill.ligament(ctx, member, (width - d) / 2, t, keys)
        low, high = history.min(axis=1) * per_newton, history.max(axis=1) * per_newton
        count = stress_cycles((history * per_newton[:, None]).T, slope, ultimate * factor)
        reserve, life = goodman(
            low, high, fatigue * factor, slope, ultimate * factor, ctx.cycles_wanted * count
        )
        reserve, life = starts.added(
            ctx, reserve, life / count, low, high, fatigue * factor, slope, ultimate * factor
        )
        share = side[0].max() / max(history[0].max(), 1e-30)
        # The reserve goes as the material beside the hole.
        gap = np.maximum(width - d, 1e-9)[0]
        needs.append(_wider_than_pin(gap * TARGET / reserve[0], d[0]))
        wide = width > d
        reserve, life = np.where(wide, reserve, 0.0), np.where(wide, life, 0.0)
        worst.append((reserve, life, low, high, d, share))
    reserve = np.min([w[0] for w in worst], axis=0)
    life = np.min([w[1] for w in worst], axis=0)
    _, _, low, high, d, share = min(worst, key=lambda w: w[0][0])
    notes = list(loads.notes) + infill.notes(member)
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
        figures = {"eye width": (float(width[0]), "mm"), "hole diameter": (float(d[0]), "mm")}
        notes = [NARROW] + notes
    fixes = []
    if reserve[0] < TARGET:
        now = member.dims["eye_width"].nominal
        to = max(needs) if narrow else d[0] + (now - d[0]) * TARGET / reserve[0]
        fixes = [_fix(member, "eye_width", now, to, "more material beside the hole")]
        fixes = infill.fixes(member, reserve, TARGET, fixes) + _layer_fix(member, factor)
    return Mode(
        f"{member.body}.eye_fatigue",
        member.body,
        member.body,
        "fatigue",
        f"an eye of {member.body} cracks from repeated load",
        reserve,
        life,
        "net section stress F/((w-d)t), d the hole, × stress concentration, Goodman on "
        "a Basquin line through the strength at 1e6 cycles",
        figures=figures,
        limits=notes,
        inputs=keys,
        fixes=fixes,
        exponent=np.reshape(slope, (ctx.sampler.n, -1))[:, 0],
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
    if infill.hollow(member):
        return infill.fixes(member, reserve, TARGET, [])
    if reserve[0] >= TARGET:
        return []
    now = member.dims["d"].nominal
    why = "bending and torsion strength go as the cube of the diameter"
    return [_fix(member, "d", now, now * (TARGET / reserve[0]) ** (1 / 3), why)]


def _shaft_notes(member: Member, loads: Sections) -> list[str]:
    if loads.length < 5 * member.dims["d"].nominal:
        short = ["The shaft is short, and shear across it is not included."]
        return loads.notes + short + infill.notes(member)
    return loads.notes + infill.notes(member)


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
    axial, bent, twisted = 1.0, 1.0, 1.0
    if f := infill.bar(ctx, member, keys):
        axial, bent, twisted = (v[:, None, None] for v in (f.axial, f.through, f.twist))
    bending = 32 * np.hypot(loads.M2, loads.M3) / (np.pi * d**3) * bent
    sigma = 4 * np.abs(loads.N) / (np.pi * d**2) * axial + bending
    scale = _shear_scale(ctx, member, material, factor, keys)
    tau = 16 * np.abs(loads.T) * twisted / (np.pi * d**3) * scale[:, None, None]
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


def _turning(rot: np.ndarray, period: float) -> float:
    """The mean turning speed of a body over one cycle, from its attitude at each step."""
    trace = np.einsum("tij,tij->t", rot, np.roll(rot, -1, axis=0))
    return float(np.arccos(np.clip((trace - 1) / 2, -1, 1)).sum()) / period


def shaft_fatigue(ctx: Context, member: Member) -> Mode:
    """Fatigue of the shaft."""
    # Turns are counted over the equal steps, the stresses with the ends among them.
    ends = (member.start, member.end)
    spins = [np.abs(ctx.motion.spin[j]).mean() for j in ends if j in ctx.motion.spin]
    # A fixed joint has no turning of its own. With none at either end, the shaft's own is used.
    spins = spins or [_turning(ctx.motion.rot[member.body], ctx.motion.period)]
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
    if f := infill.bar(ctx, member, keys):
        tau = tau * f.twist[:, None, None]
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
    line = np.reshape(slope, (ctx.sampler.n, -1))[:, :1, None]
    endurance = (fatigue * surface * factor)[:, None, None]
    strong = (ultimate * factor)[:, None, None]
    reserve, life = starts.added(
        ctx, reserve, life / count, mean - alt, mean + alt, endurance, line, strong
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
        exponent=np.reshape(slope, (ctx.sampler.n, -1))[:, 0],
    )


# Parts checked from their shape

CUTS = 41
NEAR = 0.5e-3  # m past a joint's hole that is left to the eye check
LOADED = 1e-6  # N or N m; below this a joint carries nothing
# How far the direction of the centroids may turn within one depth before it is a bend.
TURN = 0.25  # rad


class _CannotSay(Exception):
    """Why the part cannot be checked from its shape."""


@dataclass
class _Shape:
    """A part cut through between two of its joints. Lengths in m, in member axes."""

    x: np.ndarray  # (k,) where the cuts are
    cuts: list[Section]
    bend: np.ndarray  # (k,) bool: at a bend or a step
    hole: np.ndarray  # (k,) bool: through a hole
    steep: bool  # somewhere it runs well across the line between the joints
    sides: list = field(default_factory=list)  # `Section.rectangle` of each cut
    internal: list = field(default_factory=list)  # `_internal` of one motion
    hollow: list = field(default_factory=list)  # `infill.cut` of each cut, where not solid


def _coaxial(point, way, other_point, other_way) -> bool:
    return (
        np.linalg.norm(np.cross(way, other_way)) < 0.01
        and np.linalg.norm(np.cross(other_point - point, way)) < 1e-4
    )


def _joint_line(ctx: Context, body: str, joint: str) -> tuple[np.ndarray, np.ndarray]:
    """A point of a joint and its axis, in the body's own axes, at the first step."""
    motion = ctx.motion
    rot, pos = motion.rot[body][0], motion.pos[body][0]
    return rot.T @ (motion.joint_pos[joint][0] - pos), rot.T @ motion.joint_rot[joint][0][:, 2]


def _other_joints(ctx: Context, member: Member) -> list[str]:
    """Joints besides the two ends that bring a load in somewhere else."""
    group = {member.body, *ctx.mech.fixed_to(member.body)}
    ends = [_joint_line(ctx, member.body, j) for j in (member.start, member.end)]
    found = []
    for joint in ctx.mech.joints.values():
        name = joint.name
        if name in (member.start, member.end) or name not in ctx.motion.reaction:
            continue
        if (joint.parent in group) == (joint.child in group):
            continue
        if np.abs(ctx.motion.reaction[name][0]).max() <= LOADED:
            continue
        line = _joint_line(ctx, member.body, name)
        if not any(_coaxial(*end, *line) for end in ends):
            found.append(name)
    return found


def _bore(ctx: Context, member: Member, joint: str) -> float:
    """The radius of the hole of a joint in the part, or else of its pin, or nothing."""
    point, way = _joint_line(ctx, member.body, joint)
    holes = [
        c.radius
        for c in ctx.mech.bodies[member.body].cylinders
        if c.hole and _coaxial(point, way, c.origin, c.axis)
    ]
    if holes:
        return float(min(holes))
    iface = ctx.mech.interfaces.get(joint)
    d = iface and iface.dims.get("d")
    return d.nominal / 2 if d else 0.0


def _holes(ctx: Context, member: Member, loads: Loads) -> list[tuple[float, float]]:
    """Along the member, from where to where each hole reaches that a cut would pass through."""
    along = loads.basis[:, 0]
    ends = [_joint_line(ctx, member.body, j) for j in (member.start, member.end)]
    out = []
    for c in ctx.mech.bodies[member.body].cylinders:
        lean = abs(float(c.axis @ along))
        # A bore that runs along the part is what makes a tube; it raises no stress.
        if not c.hole or getattr(c, "share", 1.0) < 0.75 or lean > 0.9:
            continue
        if any(_coaxial(*end, c.origin, c.axis) for end in ends):
            continue
        a, b = ((c.origin + c.axis * s - loads.origin) @ along for s in (c.start, c.end))
        half = c.radius * np.sqrt(1 - lean**2)
        out.append((min(a, b) - half, max(a, b) + half))
    return out


def _places(low: float, high: float, barred: list[tuple[float, float]]) -> list[float]:
    """`CUTS` places spread evenly over low..high, leaving out the barred stretches."""
    pieces = [(low, high)]
    for a, b in barred:
        pieces = [
            (u, v) for p, q in pieces for u, v in ((p, min(q, a)), (max(p, b), q)) if v - u > 1e-6
        ]
    total = sum(q - p for p, q in pieces)
    if not total:
        return []
    out = []
    for s in np.linspace(1e-7, total - 1e-7, CUTS):
        for p, q in pieces:
            if s <= q - p:
                out.append(float(p + s))
                break
            s -= q - p
    return out


def _bends(x: np.ndarray, cuts: list[Section]) -> tuple[np.ndarray, bool]:
    """Which cuts are at a bend or a step, and whether the part runs steeply anywhere."""
    centre = np.array([c.centre for c in cuts])
    bend = np.zeros(len(x), bool)
    steep = False
    for i in range(len(x) - 1):
        move = centre[i + 1] - centre[i]
        size = float(np.linalg.norm(move))
        if (
            size > 1e-6
            and size > min(cuts[i].depth(move / size), cuts[i + 1].depth(move / size)) / 4
        ):
            bend[i] = bend[i + 1] = True
    # A curve spread over many cuts moves little from one to the next, so the way the
    # centroids run is also compared one depth before and after each cut.
    for k, way in enumerate(np.eye(2)):
        for i, cut in enumerate(cuts):
            h = cut.depth(way)
            if x[i] - h < x[0] or x[i] + h > x[-1]:
                continue
            before, after = (np.interp(x[i] + s, x, centre[:, k]) for s in (-h, h))
            first, last = (centre[i, k] - before) / h, (after - centre[i, k]) / h
            bend[i] |= abs(np.arctan(last) - np.arctan(first)) > TURN
            steep |= not bend[i] and abs(first + last) / 2 > 0.5
    return bend, bool(steep)


def _cut_up(ctx: Context, member: Member, loads: Loads) -> _Shape:
    """The part cut through, kept for the checks that follow."""
    body = ctx.mech.bodies[member.body]
    if body.mesh is None:
        if body.drawing:
            raise _CannotSay("its drawn shape was not read")
        raise _CannotSay(
            "only an imported part can be checked from its shape. Give it as a link or a shaft"
        )
    if body.shape_gaps:
        gap = body.shape_gaps[0]
        raise _CannotSay(f"its shape has a gap: {gap.what}")

    # The cuts run over the stretch between the joints, and on to any load beyond them.
    carried = np.abs(loads.forces).max(axis=(0, 1, 3)) > LOADED  # (m,)
    carried |= np.abs(loads.moments).max(axis=(0, 1, 3)) > LOADED
    along = loads.points[0, carried, 0]
    low, high = min([0.0, *along]), max([loads.length, *along])
    radii = [_bore(ctx, member, j) for j in (member.start, member.end)]
    holes = _holes(ctx, member, loads)

    key = (member.body, member.start, member.end, low, high, *radii, id(body.mesh))
    kept = ctx.mech.__dict__.setdefault("_cut_up", {})
    if key not in kept:
        try:
            kept[key] = _cut(body.mesh, loads, low, high, radii, holes)
        except _CannotSay as said:
            kept[key] = said
    if isinstance(kept[key], _CannotSay):
        raise kept[key]
    return kept[key]


def _cut(mesh, loads: Loads, low, high, radii, holes) -> _Shape:
    points, triangles = mesh
    solid = Solid((np.asarray(points, float) * 1e-3 - loads.origin) @ loads.basis, triangles)
    if gap := solid.gap():
        raise _CannotSay(gap)
    ends = solid.points[:, 0].min(), solid.points[:, 0].max()
    low, high = max(low, ends[0]), min(high, ends[1])
    barred = [
        (at - r - NEAR, at + r + NEAR) for at, r in zip((0.0, loads.length), radii, strict=True)
    ]
    x = _places(low, high, barred)
    for a, b in holes:  # each hole is cut through its middle too
        middle = (a + b) / 2
        if low < middle < high and not any(p < middle < q for p, q in barred):
            x.append(float(middle))
    if not x:
        raise _CannotSay("there is nothing of it to cut between the holes of its two joints")
    x = np.unique(x)
    cuts = [solid.cut(at) for at in x]
    if any(c is None for c in cuts):
        at = x[[c is None for c in cuts]][0]
        raise _CannotSay(f"there is no material {at * 1e3:.3g} mm along it, so it is not one piece")
    for cut in cuts:
        least, most = np.sqrt(12 * np.maximum(np.linalg.eigvalsh(cut.second), 0) / cut.area)
        if most > loads.length and least < most / 5:
            raise _CannotSay(
                "it is a plate or a shell: a cut through it is wider than the joints are apart, "
                "and no formula here holds for that"
            )
    bend, steep = _bends(x, cuts)
    hole = np.array([any(a <= at <= b for a, b in holes) for at in x])
    return _Shape(x, cuts, bend, hole, steep, [c.rectangle() for c in cuts])


def _internal(loads: Loads, x: np.ndarray) -> list[tuple[np.ndarray, ...]]:
    """N, V2, V3, T, M2 and M3, each (n, T), about the line at each of the places `x`.

    `Loads.at` does the same for any places. Here they are many and most have the same
    loads below them, so each such set is added up once.
    """
    sums: dict[bytes, tuple] = {}
    out = []
    for at in x:
        below = loads.points[:, :, 0] < at  # (T, m)
        key = np.packbits(below).tobytes()
        if key not in sums:
            inside = (below.any(1) & ~below.all(1))[None, :, None]
            weight = below * 1.0
            sums[key] = tuple(
                -np.einsum("ti,ntic->ntc", weight, v) * inside
                for v in (loads.forces, loads.moments)
            )
        force, moment = sums[key]
        N, V2, V3 = (force[..., k] for k in range(3))
        out.append((N, V2, V3, moment[..., 0], moment[..., 1] + at * V3, moment[..., 2] - at * V2))
    return out


def _at_cut(shape: _Shape, i: int, rows=slice(None)):
    """N, V2, V3 and the moments about the centroid of cut `i`, each (n, T)."""
    N, V2, V3, T, M2, M3 = (v[rows] for v in shape.internal[i])
    cy, cz = shape.cuts[i].centre
    return N, V2, V3, M2 - cz * N, M3 + cy * N, T - (cy * V3 - cz * V2)


def _twist(ctx: Context, member: Member, loads: Loads, shape: _Shape) -> bool:
    """Whether a twist is left out, or `_CannotSay` where one that matters cannot be worked out."""
    bending, worst = 0.0, 0.0
    for i, sides in enumerate(shape.sides):
        *_, M2, M3, T = _at_cut(shape, i, slice(1))
        bending = max(bending, float(np.hypot(M2[0], M3[0]).max()))
        if sides is None:
            worst = max(worst, float(np.abs(T[0]).max()))
    if worst > max(bending / 4, LOADED):
        raise _CannotSay(
            f"it is twisted with up to {worst:.3g} N·m where its section is not near a solid "
            "rectangle, and no formula here gives the stress of that"
        )
    return worst > LOADED


def _prepared(ctx: Context, member: Member) -> tuple[Loads, _Shape, bool]:
    """The loads, the cuts and whether a twist is left out: the same for all three checks."""
    kept = ctx.motion.__dict__.setdefault("_shapes", {})
    key = (member.body, member.start, member.end)
    if key not in kept:
        try:
            loads = member_loads(ctx, member)
            others = _other_joints(ctx, member)
            if others:
                raise _CannotSay(
                    f"it carries load at three or more joints ({member.start}, {member.end}, "
                    f"{', '.join(others)}), and only two can be followed"
                )
            shape = _cut_up(ctx, member, loads)
            shape = replace(shape, internal=_internal(loads, shape.x))
            kept[key] = loads, shape, _twist(ctx, member, loads, shape)
        except _CannotSay as said:
            kept[key] = said
    if isinstance(kept[key], _CannotSay):
        raise kept[key]
    return kept[key]


def _emptied(ctx: Context, member: Member, shape: _Shape, keys: list[str]) -> _Shape:
    """`shape` with what its infill does to each cut."""
    found = infill.shell(ctx, member, keys)
    if found is None:
        return shape
    if any(s is None for s in shape.sides):
        raise _CannotSay(
            "infill is worked out only where every cut through the part is near a solid "
            "rectangle. Give it as a link or a shaft, or as solid"
        )
    cuts = zip(shape.cuts, shape.sides, strict=True)
    return replace(shape, hollow=[infill.cut(c.second, c.area, s, found) for c, s in cuts])


def _stress(shape: _Shape, i: int, rows=slice(None)):
    """Normal stress at the outer corners of cut `i` (n, T, p), and the shear stress (n, T)."""
    cut = shape.cuts[i]
    N, V2, V3, M2, M3, T = _at_cut(shape, i, rows)
    p, q = np.einsum("ab,bnt->ant", np.linalg.inv(cut.second), np.stack([-M3, M2]))
    y, z = cut.corners.T
    axial = sheared = twisted = 1.0
    if shape.hollow:
        axes, bend, axial, sheared, twisted = shape.hollow[i]
        flat = np.einsum("ab,ant->bnt", axes, np.stack([p, q])) * bend[:, rows, None]
        p, q = np.einsum("ab,bnt->ant", axes, flat)
        axial, sheared, twisted = (v[rows, None] for v in (axial, sheared, twisted))
    sigma = (N * axial / cut.area)[..., None] + p[..., None] * y + q[..., None] * z
    tau = 1.5 * np.hypot(V2, V3) * sheared / cut.area
    if sides := shape.sides[i]:
        long, short = sides
        tau = tau + np.abs(T) * twisted * (3 + 1.8 * short / long) / (long * short**2)
    return sigma, tau


def _may_lead(shape: _Shape, raised: np.ndarray, measure) -> list[int]:
    """The cuts that can be the worst in some sample, which alone are then followed in all.

    `measure(i, rows)` is how hard cut `i` works in the samples `rows`, before the factors
    `raised` (k, n). It is taken in some of the samples, among them the nominal one. A cut
    that nowhere passes those already taken by more than a fiftieth of one part in ten is
    left out, so the answer can be that much too high.
    """
    rows = np.unique(np.linspace(0, raised.shape[1] - 1, 33).astype(int))
    found = np.array([measure(i, rows) for i in range(len(shape.x))])  # (k, rows)
    # A kind of cut counts if the largest factor it may draw brings it near the worst.
    worst = (found * raised.min(axis=1)[:, None]).max(axis=0)
    near = (found * raised.max(axis=1)[:, None] >= worst).any(axis=1)
    taken: dict[tuple, np.ndarray] = {}  # per kind of cut, the most in each sample
    out = []
    for i in np.argsort(-found[:, 0], kind="stable"):
        kind = bool(shape.bend[i]), bool(shape.hole[i])
        most = taken.get(kind)
        if near[i] and (most is None or (found[i] > 1.002 * most).any()):
            taken[kind] = found[i] if most is None else np.maximum(most, found[i])
            out.append(int(i))
    return out


def _bend_factor(ctx: Context, member: Member, shape: _Shape, keys: list[str]) -> np.ndarray:
    """(k, n): what each cut's stress is raised by for a bend or step."""
    out = np.ones((len(shape.x), ctx.sampler.n))
    if shape.bend.any():
        keys.append(f"{member.body}.bend_factor")
        why = "a bend or a step, where the stress formula reads low"
        out[shape.bend] = ctx.optional(member, "bend_factor", default(1.2, "", why, 1.0, 1.5))
    return out


def _where(member: Member, loads: Loads, x: float) -> tuple[float, str]:
    """Distance along the line from the nearer joint, m, and that joint's name."""
    near = member.start if x < loads.length / 2 else member.end
    return abs(x if x < loads.length / 2 else loads.length - x), near


def _from(member: Member, loads: Loads, x: float) -> str:
    distance, joint = _where(member, loads, x)
    return f"{distance * 1e3:.3g} mm from {names.plain(joint)}"


def _drawn(member: Member, loads: Loads, shape: _Shape, i: int) -> dict:
    """Where cut `i` is, for the view: its outlines and middle in the body's own axes, m."""

    def body(flat):
        points = np.column_stack([np.full(len(flat), shape.x[i]), flat])
        return loads.origin + points @ loads.basis.T

    cut = shape.cuts[i]
    return {
        "body": member.body,
        "at": body(cut.centre[None])[0],
        "loops": [body(loop) for loop in cut.loops],
    }


def _shape_notes(ctx: Context, member: Member, loads: Loads, shape: _Shape, twist: bool):
    gap = float(np.diff(shape.x).max()) if len(shape.x) > 1 else 0.0
    notes = loads.notes + [
        f"Worked out from {len(shape.x)} cuts through the drawn shape, square to the line "
        f"between {names.plain(member.start)} and {names.plain(member.end)} and up to "
        f"{gap * 1e3:.2g} mm apart. What lies within 0.5 mm of a joint's hole is left to the "
        "check of the eyes, and a notch between two cuts is not seen.",
        "No stress concentration is counted at shoulders, grooves or inner corners.",
    ]
    if shape.bend.any():
        notes.append(
            "At bends and steps the formula reads low, so the stress there is raised 1.2 times, "
            "an assumption that may be from 1.0 to 1.5."
            if "bend_factor" not in member.dims
            else "At bends and steps the stress is raised by the factor that was given."
        )
    if shape.steep:
        notes.append(
            "Parts of it run at an angle to the line between the joints. The cuts cross those "
            "aslant, and the stress there can be well above what is shown."
        )
    if any(c.pieces > 1 for c in shape.cuts):
        notes.append("Where a cut is in separate pieces, they are taken to bend as one.")
    if twist:
        notes.append("A small twist is left out where the section is not near a rectangle.")
    notes += infill.notes(member)
    if ctx.mech.fixed_to(member.body):
        notes.append("Parts fixed to it pass loads in and are not counted into its section.")
    return notes


def _shape_fixes(member: Member, loads: Loads, shape: _Shape, i: int, factor, reserve):
    if reserve[0] >= TARGET:
        return []
    why = f"make {member.body} thicker or deeper {_from(member, loads, shape.x[i])}"
    fix = Suggestion(f"{member.body}.section", "increase", None, None, "", why)
    return [*infill.fixes(member, reserve, TARGET, [fix]), *_layer_fix(member, factor)]


def shape_yield(ctx: Context, member: Member) -> Mode | NotAssessed:
    """Strength from its shape."""
    ctx = ctx.at_peaks()
    keys: list[str] = []
    try:
        loads, shape, twist = _prepared(ctx, member)
        shape = _emptied(ctx, member, shape, keys)
    except _CannotSay as said:
        title = f"the strength of {member.body} from its shape"
        return NotAssessed(member.body, title, str(said))
    material = _material(ctx, member)
    keys += loads.keys
    strength = _strength(ctx, material, "yield_strength", keys)
    factor = _layers(ctx, member, material, loads, keys)
    bend = _bend_factor(ctx, member, shape, keys)

    def equivalent(i, rows=slice(None)):
        sigma, tau = _stress(shape, i, rows)
        return sigma, np.sqrt(sigma * sigma + (3 * tau * tau)[..., None])

    followed = _may_lead(shape, bend, lambda i, rows: equivalent(i, rows)[1].max(axis=(1, 2)))
    each, peaks = [], []
    for i in followed:
        sigma, stress = equivalent(i)
        allowed = strength[:, None, None] * np.where(sigma >= 0, factor[:, None, None], 1.0)
        with np.errstate(divide="ignore"):
            each.append((allowed / (stress * bend[i][:, None, None])).min(axis=(1, 2)))
        peaks.append(float(np.abs(sigma[0]).max()))  # without the shear, which is in `stress`
    each = np.array(each)  # (followed, n)
    reserve = each.min(axis=0)
    lead = int(each[:, 0].argmin())
    i = followed[lead]
    area, distance = shape.cuts[i].area, _where(member, loads, shape.x[i])[0]
    figures = {
        "section stress": (peaks[lead], "MPa"),
        "yield strength": (float(strength[0]), "MPa"),
        "layer factor": (float(factor[0]), ""),
        "section area": (area, "mm2"),
        "distance from the joint": (distance, "mm"),
    }
    said = ""
    if peaks[lead] > 0:
        raised = f", taken {bend[i][0]:.2g} times at the bend there" if shape.bend[i] else ""
        said = (
            f"{names.cap(names.plain(member.body))} is most loaded "
            f"{_from(member, loads, shape.x[i])}: {peaks[lead] / 1e6:.3g} MPa{raised}. "
            f"The section there is {area * 1e6:.3g} mm²."
        )
    if shape.bend[i]:
        figures["bend factor"] = (float(bend[i][0]), "")
    return Mode(
        f"{member.body}.yield",
        member.body,
        member.body,
        "overload",
        f"{member.body} bends or yields",
        reserve,
        overload_cycles(reserve),
        "cuts through the drawn shape; N/A and bending about each cut's own centroid at its "
        "outer corners, shear and twist added by von Mises, against yield (beam theory)",
        figures=figures,
        limits=_shape_notes(ctx, member, loads, shape, twist),
        inputs=keys,
        fixes=_shape_fixes(member, loads, shape, i, factor, reserve),
        said=said,
        cut=_drawn(member, loads, shape, i),
    )


def shape_fatigue(ctx: Context, member: Member) -> Mode | None:
    """Cracking from repeated load."""
    ctx = ctx.at_peaks()
    keys: list[str] = []
    try:
        loads, shape, twist = _prepared(ctx, member)
        shape = _emptied(ctx, member, shape, keys)
    except _CannotSay:
        return None  # `shape_yield` says why
    material = _material(ctx, member)
    keys += loads.keys
    fatigue = _strength(ctx, material, "fatigue_1e6", keys)
    slope = _strength(ctx, material, "fatigue_slope", keys)
    ultimate = _strength(ctx, material, "ultimate", keys)
    factor = _layers(ctx, member, material, loads, keys)
    surface, finish_notes = _surface(ctx, member, material, ultimate, keys)
    raised = _bend_factor(ctx, member, shape, keys)
    if shape.hole.any():
        keys.append(f"{member.body}.hole_factor")
        why = "stress concentration at a hole through the part, times the net section stress"
        hole = ctx.optional(member, "hole_factor", default(2.0, "", why, 1.5, 3.0))
        raised[shape.hole] *= hole
    fatigue = fatigue * surface * np.ones(ctx.sampler.n)

    def goodman_of(low, high, count):
        """(reserve, life) of swings low..high, each (n, points)."""
        weak = np.where(high > 0, factor[:, None], 1.0)
        endurance, strong = fatigue[:, None] * weak, ultimate[:, None] * weak
        reserve, life = goodman(
            low, high, endurance, slope[:, None], strong, ctx.cycles_wanted * count
        )
        reserve, life = starts.added(
            ctx, reserve, life / count, low, high, endurance, slope[:, None], strong
        )
        return reserve, life * count

    def history(i, rows=slice(None)):
        return _stress(shape, i, rows)[0] * raised[i][rows, None, None]  # (n, T, p)

    def swing(i, rows):
        # Half the swing and the mean in tension, which is how Goodman weighs them.
        sigma = _stress(shape, i, rows)[0]
        low, high = sigma.min(axis=1), sigma.max(axis=1)
        mean = np.maximum(high + low, 0) / 2
        return ((high - low) / 2 + mean * (fatigue / ultimate)[rows, None]).max(axis=1)

    # Every corner of the cuts that may lead as one cycle each time round; then those that
    # could be the worst are counted properly, which costs far more.
    followed = _may_lead(shape, raised, swing)
    rough = []
    for i in followed:
        sigma = history(i)
        rough.append(goodman_of(sigma.min(axis=1), sigma.max(axis=1), 1.0)[0])
    least = np.min([r.min(axis=1) for r in rough], axis=0)  # (n,)
    picked, seen = [], set()
    for i, r in zip(followed, rough, strict=True):
        near = np.flatnonzero((r <= 1.15 * least[:, None]).any(axis=0))
        if not len(near):
            continue
        sigma = history(i)[:, :, near]
        for k in range(len(near)):
            column = sigma[:, :, k]
            mark = np.round(np.stack([column.min(1), column.max(1), column.sum(1)]), 0).tobytes()
            if mark not in seen:  # both sides of a symmetric cut may swing alike
                seen.add(mark)
                picked.append((i, column))
    sigma = np.stack([column for _, column in picked], axis=2)  # (n, T, c)
    low, high = sigma.min(axis=1), sigma.max(axis=1)
    weak = np.where(high > 0, factor[:, None], 1.0)
    count = stress_cycles(np.moveaxis(sigma, 1, 0), slope[:, None], ultimate[:, None] * weak)
    reserve, life = goodman_of(low, high, count)
    worst = int(reserve[0].argmin())
    i = picked[worst][0]
    reserve, life = reserve.min(axis=1), (life / count).min(axis=1)
    notes = _shape_notes(ctx, member, loads, shape, twist) + finish_notes
    if shape.hole.any():
        notes.append(
            "At a hole through the part the stress is raised for cracking, "
            + (
                "2 times, an assumption that may be from 1.5 to 3."
                if "hole_factor" not in member.dims
                else "by the factor that was given."
            )
        )
    notes.append("Shear and twist are left out of this check.")
    bottom, top = float(low[0][worst] / raised[i][0]), float(high[0][worst] / raised[i][0])
    said = ""
    if top > bottom:
        said = (
            f"{names.cap(names.plain(member.body))} is nearest to cracking "
            f"{_from(member, loads, shape.x[i])}, where the stress swings from "
            f"{bottom / 1e6:.3g} to {top / 1e6:.3g} MPa"
            + (f", taken {raised[i][0]:.2g} times." if raised[i][0] != 1 else ".")
        )
    return Mode(
        f"{member.body}.fatigue",
        member.body,
        member.body,
        "fatigue",
        f"{member.body} cracks from repeated load",
        reserve,
        life,
        "cuts through the drawn shape; Goodman on the normal stress at each outer corner, "
        "Basquin line through the strength at 1e6 cycles, Marin surface factor for metals",
        figures={
            "alternating stress": ((top - bottom) / 2, "MPa"),
            "mean stress": ((top + bottom) / 2, "MPa"),
            "stress factor": (float(raised[i][0]), ""),
        },
        limits=notes,
        inputs=keys,
        fixes=_shape_fixes(member, loads, shape, i, factor, reserve),
        said=said,
        cut=_drawn(member, loads, shape, i),
        exponent=np.reshape(slope, (ctx.sampler.n, -1))[:, 0],
    )


def shape_buckling(ctx: Context, member: Member) -> Mode | None:
    """Buckling from its shape."""
    ctx = ctx.at_peaks()
    keys: list[str] = []
    try:
        loads, shape, twist = _prepared(ctx, member)
        shape = _emptied(ctx, member, shape, keys)
    except _CannotSay:
        return None
    pushes = np.array(
        [np.maximum(-shape.internal[i][0], 0).max(axis=1) for i in range(len(shape.x))]
    )
    push = pushes.max(axis=0)  # (n,)
    if push.max() <= 1e-9:
        return None
    material = _material(ctx, member)
    keys += loads.keys
    E = _strength(ctx, material, "E", keys)
    Sy = _strength(ctx, material, "yield_strength", keys)
    area = np.array([c.area for c in shape.cuts])[:, None]
    least = np.array([np.linalg.eigvalsh(c.second)[0] for c in shape.cuts])[:, None]
    if shape.hollow:
        area = area / np.array([h[2] for h in shape.hollow])
        least = least / np.array([h[1][0] for h in shape.hollow])
    slender = loads.length / np.sqrt(least / area) * np.ones_like(E)  # (k, n)
    euler = slender >= np.sqrt(2 * np.pi**2 * E / Sy)
    stress = np.where(euler, np.pi**2 * E / slender**2, Sy - (Sy * slender / (2 * np.pi)) ** 2 / E)
    critical = stress * area
    i = int(critical[:, 0].argmin())
    critical = critical.min(axis=0)
    with np.errstate(divide="ignore"):
        reserve = critical / push
    notes = _shape_notes(ctx, member, loads, shape, twist) + [
        "Taken as a straight column as thin all along as at its weakest cut, with both ends free "
        "to tilt and pushed through its joints.",
    ]
    if material.kind == "polymer":
        notes.append("A plastic part held under load creeps, so it can buckle sooner than this.")
    return Mode(
        f"{member.body}.buckling",
        member.body,
        member.body,
        "overload",
        f"{member.body} buckles",
        reserve,
        overload_cycles(reserve),
        ("Euler" if euler[i, 0] else "Johnson")
        + " column with the least second moment of any cut, K = 1 (Shigley ch. 4)",
        figures={
            "peak compression": (float(push[0]), "N"),
            "critical load": (float(critical[0]), "N"),
            "slenderness": (float(slender[i, 0]), ""),
        },
        limits=notes,
        inputs=keys,
        fixes=_shape_fixes(member, loads, shape, i, np.ones_like(reserve), reserve),
        cut=_drawn(member, loads, shape, i),
    )


LINK = [link_yield, link_fatigue, link_buckling, link_eye, eye_fatigue]
SHAFT = [shaft_yield, shaft_fatigue]
SHAPE = [shape_yield, shape_fatigue, shape_buckling, link_eye, eye_fatigue]
