"""Spur gear teeth: bending, flank contact and wear, for both gears of a mesh."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from ..model import GearMesh
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from . import bevel, helical
from .base import WARM_UP, Context, default, goodman, heating, overload_cycles, peak_rise
from .contact import line_contact

# Lewis form factor Y, 20 degree full depth (Shigley table 14-2). The rack is 0.485.
TEETH = [12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 26, 28, 30, 34, 38, 43, 50, 60,
         75, 100, 150, 300, 400]  # fmt: skip
FORM = [0.245, 0.261, 0.277, 0.290, 0.296, 0.303, 0.309, 0.314, 0.322, 0.328, 0.331, 0.337,
        0.346, 0.353, 0.359, 0.371, 0.384, 0.397, 0.409, 0.422, 0.435, 0.447, 0.460, 0.472,
        0.480]  # fmt: skip
RACK = 0.485


def form_factor(teeth: np.ndarray) -> np.ndarray:
    """Y, interpolated linearly in 1/N so that it runs smoothly to the rack."""
    x = [0.0] + [1 / n for n in reversed(TEETH)]
    return np.interp(1 / teeth, x, [RACK] + FORM[::-1])


def _turn_rate(vectors: np.ndarray, axis: np.ndarray, period: float) -> np.ndarray:
    """How fast `vectors` (T, 3), one a step round a cycle, turn about `axis` (T, 3), rad/s."""
    u = vectors - axis * np.sum(vectors * axis, axis=1, keepdims=True)
    v = np.roll(u, -1, axis=0)
    step = np.arctan2(np.sum(np.cross(u, v) * axis, axis=1), np.sum(u * v, axis=1))
    # A sweep or a gear train comes back to its start. Where a cycle does not, its last
    # step is a jump, and the one before it is used instead.
    if abs(step[-1] - step[-2]) > 0.1:
        step[-1] = step[-2]
    rate = step * len(step) / period
    return np.where(np.abs(rate) > 1e-6, rate, 0.0)  # what stands still, without rounding


def _turning(ctx: Context, mesh: GearMesh, joint: str) -> np.ndarray:
    """Speed of the gear on `joint` relative to the line between the gear centres, (T,) rad/s.

    It is what moves the teeth through the mesh. On a planet carrier the line turns too.
    """
    motion = ctx.motion
    axis = motion.joint_rot[joint][:, :, 2]
    line = motion.joint_pos[mesh.joint_b] - motion.joint_pos[mesh.joint_a]
    speed = motion.spin[joint] - _turn_rate(line, axis, motion.period)
    parent = motion.rot.get(ctx.mech.joints[joint].parent)
    if parent is not None:  # the joint's own speed is measured from its parent
        across = parent[0].T @ np.cross(axis[0], np.eye(3)[np.argmin(np.abs(axis[0]))])
        speed = speed + _turn_rate(parent @ across, axis, motion.period)
    return speed


def _cones(ctx: Context, mesh: GearMesh) -> tuple | None:
    """The pitch cone angles, if the solver found this to be a bevel mesh."""
    path = ctx.motion.path
    for gear in path.link.gears if path else ():
        if gear["name"] == mesh.name and gear.get("kind") == "bevel":
            return gear["cones"]
    return None


def _setup(ctx: Context, mesh: GearMesh, side: str) -> SimpleNamespace:
    if "worm_diameter" in mesh.dims:
        raise MissingInput("a worm pair is checked by itself", [f"{mesh.name}.worm_diameter"])
    signed = ctx.motion.mesh_force.get(mesh.name)  # the sign says which flank carries it
    if signed is None:
        raise MissingInput("the tooth force could not be solved", [f"{mesh.name}.mesh_force"])
    za = ctx.dim(mesh, "teeth_a", "the number of teeth of gear a")
    zb = ctx.dim(mesh, "teeth_b", "the number of teeth of gear b")
    m = ctx.dim(mesh, "module", "the module")
    alpha = ctx.dim(mesh, "pressure_angle", "the pressure angle")
    width = ctx.dim(mesh, "face_width", "the face width")
    width = width * mesh.covered
    psi = np.full_like(m, 0.0)
    if "helix_angle" in mesh.dims:
        psi = ctx.dim(mesh, "helix_angle", "the helix angle")
    cones = _cones(ctx, mesh)
    zva, zvb = za, zb  # the teeth of the spur gears that stand for these
    if cones:
        if np.any(psi):
            raise MissingInput(
                "spiral bevel gears are not worked out", [f"{mesh.name}.helix_angle"]
            )
        outer = m * za / 2 / np.sin(cones[0])
        m = bevel.mean_module(m, za, cones[0], width)
        zva, zvb = za / np.cos(cones[0]), zb / np.cos(cones[1])
    mt, at = helical.transverse(m, alpha, psi)
    # Told apart from the spur case so that the tangential force stays `force * cos(alpha)`.
    signed = signed * (np.cos(alpha) * np.cos(psi) / np.cos(at))[:, None]
    joint = {"a": mesh.joint_a, "b": mesh.joint_b}
    other = "b" if side == "a" else "a"
    ring = None  # the side of the ring gear, which has the more teeth
    if mesh.internal:
        if np.any(za == zb):
            raise MissingInput(
                "a ring gear and its pinion cannot have the same number of teeth",
                [f"{mesh.name}.teeth_a", f"{mesh.name}.teeth_b"],
            )
        ring = "a" if za[0] > zb[0] else "b"
    z = za if side == "a" else zb
    zv = zva if side == "a" else zvb
    d = z * mt
    turning = _turning(ctx, mesh, joint[side])
    revs = float(np.abs(turning).mean() * ctx.motion.period / (2 * np.pi))
    mat = ctx.material(mesh.materials.get(side), mesh.name, side)
    mate = ctx.material(mesh.materials.get(other), mesh.name, other)
    # Pitch line speed, the same for both gears.
    first = turning if side == "a" else _turning(ctx, mesh, mesh.joint_a)
    speed = np.abs(first)[None, :] * (za * mt / 2)[:, None]
    kv = (6.1 + speed) / 6.1 if mat.kind == "metal" else np.ones_like(speed)
    keys = [
        f"{mesh.name}.{n}"
        for n in ("teeth_a", "teeth_b", "module", "pressure_angle", "face_width", "helix_angle")
    ]

    # For the largest loads. At an end of a sweep nothing moves, so there is no speed factor.
    ends = ctx.motion.ends
    driven = kv * signed
    if ends:
        still = np.cos(alpha) * np.cos(psi) / np.cos(at)
        driven = np.concatenate([driven, ends.mesh_force[mesh.name] * still[:, None]], axis=1)

    limits = []
    if mesh.covered < 1:
        limits.append(
            f"As drawn, only {mesh.drawn_overlap[0] * 1000:.3g} mm of the two sets of teeth are "
            "side by side, so that is taken as the face width."
        )
    if ring == "a":
        ratios = _contact_ratios(zvb, zva, mt, at, True, add=m)[::-1]
    else:
        ratios = _contact_ratios(zva, zvb, mt, at, mesh.internal, add=m)
    total = ratios[0][0] + ratios[1][0] + helical.overlap_ratio(width[0], m[0], psi[0])
    if total < 1.2:
        limits.append(f"The contact ratio is only {total:.2f}, so the teeth may run roughly.")
    if not 3 <= width[0] / m[0] <= 16:
        limits.append("The face width is outside 3 to 16 modules, where these formulas hold.")
    if cones:
        limits.append(
            "Bevel teeth: the size in the middle of the face, as the spur gear on the back cone."
        )
        if width[0] > outer[0] / 3:
            limits.append("The face width is over a third of the cone distance, beyond the rule.")
    if psi[0]:
        limits.append(
            "Helical teeth: the form factor of the equivalent spur gear, and no credit for the "
            "load being shared along the slanted teeth."
        )
    if np.abs(psi[0]) > np.radians(45):
        limits.append("The helix angle is over 45 degrees, beyond what these formulas are for.")
    if zv[0] / np.cos(psi[0]) ** 3 < 17:
        limits.append("Below 17 teeth the tooth roots are likely undercut and weaker than assumed.")
    return SimpleNamespace(
        zv=zv, zva=zva, zvb=zvb, dv=zv * mt, bevel=bool(cones),
        mesh=mesh, side=side, joint=joint[side], mat=mat, mate=mate, za=za, zb=zb, z=z, m=m,
        alpha=at, normal=alpha, psi=psi, mt=mt,
        width=width, d=d, turning=turning, speed=speed, revs=revs, ring=ring,
        force=np.abs(signed), signed=signed, driven=driven, ratios=ratios, keys=keys, limits=limits,
        part=getattr(mesh, f"part_{side}") or ctx.mech.joints[joint[side]].child,
    )  # fmt: skip


def _contact_ratios(za, zb, m, alpha, internal, apart=None, add=None):
    """How much of the contact ratio the tips of gear a and of gear b give.

    Standard teeth of addendum `add` (else m), on shafts `apart`, or else as far apart as the
    teeth are made for. With `internal`, gear b is the ring. Tips that reach past the other
    gear's base circle touch nothing there, so that part does not count.
    """
    inward = -1 if internal else 1
    add = m if add is None else add
    ra1, ra2 = m * za / 2 + add, m * zb / 2 + inward * add
    rb1, rb2 = m * za * np.cos(alpha) / 2, m * zb * np.cos(alpha) / 2
    if internal and np.any(ra2 < rb2):
        raise MissingInput("the ring gear tips reach inside its base circle", ["ring gear teeth"])
    if apart is None:
        apart = m * (zb + inward * za) / 2
    working = np.arccos(np.minimum((rb2 + inward * rb1) / apart, 1))
    s = apart * np.sin(working)  # between the points where the line of action leaves the circles
    u1, u2 = np.sqrt(ra1**2 - rb1**2), np.sqrt(ra2**2 - rb2**2)
    pb = np.pi * m * np.cos(alpha)
    pitch1, pitch2 = rb1 * np.tan(working), rb2 * np.tan(working)
    if internal:
        return (u1 - pitch1) / pb, (pitch2 - np.maximum(u2, s)) / pb
    return (np.minimum(u1, s) - pitch1) / pb, (np.minimum(u2, s) - pitch2) / pb


def _wheel(ctx: Context, mesh: GearMesh, side: str) -> tuple:
    """The part that carries the teeth of one side of a mesh, and their number and size."""
    joint = mesh.joint_a if side == "a" else mesh.joint_b
    part = getattr(mesh, f"part_{side}") or ctx.mech.joints[joint].child
    sizes = (mesh.dims.get(f"teeth_{side}"), mesh.dims.get("module"))
    return part, tuple(None if v is None else v.nominal for v in sizes)


def _same_way(ctx: Context, g, joint: str) -> float:
    """1, or -1 if the axis of `joint` points against that of the gear's own joint."""
    rot = ctx.motion.joint_rot
    return 1.0 if rot[joint][0][:, 2] @ rot[g.joint][0][:, 2] >= 0 else -1.0


def _place(ctx: Context, g, m) -> float:
    """Where round the gear of `g` the mesh of `m` sits at the first step, as an angle."""
    pos, rot = ctx.motion.joint_pos, ctx.motion.joint_rot[g.joint][0]
    other = m.mesh.joint_b if m.side == "a" else m.mesh.joint_a
    way = pos[other][0] - pos[m.joint][0]
    if m.ring and m.side != m.ring:
        way = -way  # a pinion meets its ring on the side away from the ring's centre
    return float(np.arctan2(way @ rot[:, 1], way @ rot[:, 0]))


def _passes(ctx: Context, g, m) -> np.ndarray:
    """Passes of 72 teeth round the gear of `g` through the mesh of `m` in one cycle."""
    turning = m.turning * _same_way(ctx, g, m.joint)
    angle = np.concatenate([[0.0], np.cumsum(turning)]) * ctx.motion.period / turning.size
    apart = 0.0 if m is g else _place(ctx, g, m) - _place(ctx, g, g)
    teeth = (np.arange(72) + 0.5) * 2 * np.pi / 72  # positions round the gear, rad
    turn = np.floor((angle[:, None] - apart - teeth) / (2 * np.pi))
    return np.abs(np.diff(turn, axis=0)).sum(axis=0)


def _all_meshes(ctx: Context, g, what: str, work) -> tuple[list, NotAssessed | None]:
    """`work(m)` for every mesh that the teeth of this gear run in, this one first.

    A mesh that cannot be worked out is left out, and then a pass means nothing.
    """
    wheel = _wheel(ctx, g.mesh, g.side)
    done, gap = [(g, work(g))], None
    for mesh in ctx.mech.gears.values():
        for side in "ab":
            part, sizes = _wheel(ctx, mesh, side)
            known = zip(sizes, wheel[1], strict=True)
            if (mesh is g.mesh and side == g.side) or part != wheel[0]:
                continue
            if any(None not in pair and pair[0] != pair[1] for pair in known):
                continue  # another row of teeth on the same part
            try:
                m = _setup(ctx, mesh, side)
                done.append((m, work(m)))
                g.keys += m.keys
            except MissingInput as e:
                gap = NotAssessed(
                    g.mesh.name,
                    f"{_named(g)} {what}",
                    f"the {_named(g)} also meshes in {mesh.name}, which could not be worked "
                    f"out ({e.reason}), so results here that pass are left out",
                    tuple(e.needs),
                )
    return done, gap


def _of_gear(ctx: Context, meshes: list, name: str, usual) -> tuple[np.ndarray, str]:
    """Samples of an input that belongs to the gear and not to one of its meshes, and its key.

    Every result for the gear takes the same draw. It is kept under the mesh that gives the
    value, the smallest where several do, or else under the first mesh of the gear.
    """
    places = list(ctx.mech.gears)
    ordered = sorted(
        (m.mesh for m, _ in meshes), key=lambda x: places.index(x.name) if x.name in places else 0
    )
    given = [mesh for mesh in ordered if name in mesh.dims]
    mesh = min(given, key=lambda x: x.dims[name].nominal) if given else ordered[0]
    return ctx.optional(mesh, name, usual), f"{mesh.name}.{name}"


def _flank_peaks(ctx: Context, g, m) -> list[np.ndarray]:
    """The largest load on each flank of the gear of `g` in the mesh of `m`, (n,) each.

    A flank is named by the sense of the torque that a force on it puts on the gear.
    """
    sense = _same_way(ctx, g, m.mesh.joint_a)
    if m.mesh.internal and m.side == "b":
        sense = -sense
    return [np.max(np.maximum(way * sense * m.driven, 0), axis=1) for way in (1, -1)]


def _named(g) -> str:
    """The gear as its designer calls it."""
    return g.part.replace("_", " ")


def _strength_factor(ctx: Context, g) -> np.ndarray:
    """1, or the layer ratio when printed layers may cross the tooth root."""
    if not (g.mat.printed and g.mat.kind == "polymer"):
        return np.ones_like(g.m)
    joint, bodies = ctx.mech.joints[g.joint], ctx.mech.bodies
    build = bodies[g.part].build_dir
    turned = bodies[g.part].placement.rot.T @ bodies[joint.child].placement.rot
    axis = turned @ joint.frame_child.rot[:, 2]
    if build is not None and abs(build @ axis) / np.linalg.norm(build) > 0.99:
        return np.ones_like(g.m)
    why = "is not known" if build is None else "is not along the gear axis"
    g.limits.append(f"The printing direction {why}, so the strength across layers is used.")
    g.keys.append(f"{g.mat.name}.layer_ratio")
    return ctx.prop(g.mat, "layer_ratio")


def _bending_stress(ctx: Context, g):
    if not np.all(np.isclose(g.normal, np.radians(20), atol=1e-3)):
        raise MissingInput(
            "the tooth form factor is only known for a 20 degree pressure angle",
            [f"{g.mesh.name}.pressure_angle"],
        )
    zv = helical.virtual_teeth(g.zv, g.psi)
    if np.any(zv < 12):
        raise MissingInput(
            "there is no tooth form factor below 12 teeth", [f"{g.mesh.name}.teeth_{g.side}"]
        )
    tangential = np.max(np.abs(g.driven), axis=1) * np.cos(g.alpha)
    y = form_factor(zv)
    if g.side == g.ring:
        g.limits.append("Ring gear teeth use the factor for an outside gear, which is cautious.")
    if g.mat.kind == "polymer" and g.revs > 0:
        g.limits.append("No speed factor is applied: none is proven for plastic gears.")
    return tangential / (g.width * g.m * y), y


def _width_fix(g, reserve, why) -> list[Suggestion]:
    """Reserve grows in proportion to the face width."""
    if not reserve[0] < 1.5:
        return []
    now = g.width[0] * 1000
    to = float(np.ceil(now * 1.5 / reserve[0] * 2) / 2)
    out = [Suggestion(f"{g.mesh.name}.face_width", "increase", float(now), to, "mm", why)]
    if to > 16 * g.m[0] * 1000 and not g.bevel:
        module = g.m[0] * 1000
        bigger = float(np.ceil(module * np.sqrt(1.5 / reserve[0]) * 4) / 4)
        out.append(
            Suggestion(
                f"{g.mesh.name}.module",
                "increase",
                float(module),
                bigger,
                "mm",
                "That width is too wide for these teeth; larger teeth are stronger.",
            )
        )
    return out


def _mode(g, name, kind, title, reserve, cycles, method, figures, why) -> Mode:
    return Mode(
        id=f"{g.mesh.name}.{g.side}_tooth_{name}",
        where=g.mesh.name,
        part=g.part,
        kind=kind,
        title=f"{_named(g)} {title}",
        reserve=reserve,
        cycles=cycles,
        method=method,
        figures=figures,
        limits=list(dict.fromkeys(g.limits)),
        inputs=list(dict.fromkeys(g.keys)),
        fixes=_width_fix(g, reserve, why),
    )


def bending_yield(ctx: Context, mesh: GearMesh, side: str):
    g = _setup(ctx, mesh, side)
    stress, y = _bending_stress(ctx, g)
    strength = ctx.prop(g.mat, "yield_strength") * _strength_factor(ctx, g)
    g.keys.append(f"{g.mat.name}.yield_strength")
    with np.errstate(divide="ignore"):
        reserve = strength / stress
    return _mode(
        g,
        "bending",
        "overload",
        "tooth breaks off or bends",
        reserve,
        overload_cycles(reserve),
        "Lewis bending, sigma = Kv Wt / (b m Y), against yield (Shigley ch. 14)",
        {
            "bending stress": (float(stress[0]), "MPa"),
            "strength": (float(strength[0]), "MPa"),
            "form factor Y": (float(y[0]), ""),
        },
        "A wider tooth carries the load with less stress.",
    )


def bending_fatigue(ctx: Context, mesh: GearMesh, side: str):
    g = _setup(ctx, mesh, side)
    if g.revs <= 1e-9:
        return None  # neither gear goes through the mesh

    def root_stress(m):
        """Peak stress at the root on each side of a tooth, from the load on that flank."""
        nominal, _ = _bending_stress(ctx, m)
        kf = ctx.optional(
            m.mesh,
            "fillet_factor",
            default(1.45, "", "stress concentration at the tooth root, for fatigue", 1.3, 1.6),
        )
        g.keys.append(f"{m.mesh.name}.fillet_factor")
        flanks = _flank_peaks(ctx, g, m)
        top = np.maximum(np.maximum(*flanks), 1e-30)
        return [kf * nominal * flank / top for flank in flanks]

    meshes, gap = _all_meshes(ctx, g, "root fatigue", root_stress)
    factor = _strength_factor(ctx, g)
    ultimate = ctx.prop(g.mat, "ultimate") * factor
    fatigue = ctx.prop(g.mat, "fatigue_1e6") * factor
    slope = ctx.prop(g.mat, "fatigue_slope")
    g.keys += [f"{g.mat.name}.{p}" for p in ("ultimate", "fatigue_1e6", "fatigue_slope")]
    passes = [_passes(ctx, g, m) for m, _ in meshes]
    _count_once(g, passes[0])

    roots = []  # per side of the tooth: reserve, life, peak, reverse and count
    for this in (0, 1):
        peak = np.max([s[this] for _, s in meshes], axis=0)
        # A load on the other flank, in this mesh or another, bends the tooth back.
        back = np.max([s[1 - this] for _, s in meshes], axis=0)

        def harm(high, back=back):
            mean = np.maximum((high - back) / 2, 0)
            return (high + back) / 2 / np.maximum(1 - mean / ultimate, 0.05)

        # One swing for each pass through a mesh that loads this flank. A smaller load
        # counts as its share of the harm of the largest.
        total = 0.0
        for (_, s), each in zip(meshes, passes, strict=True):
            share = (harm(s[this]) / np.maximum(harm(peak), 1e-30)) ** slope
            total = total + np.where(s[this] > 0, share, 0.0)[:, None] * each
        count = np.maximum(total.max(axis=1), 1.0)
        reserve, life = goodman(-back, peak, fatigue, slope, ultimate, ctx.cycles_wanted * count)
        life = np.where(peak >= ultimate, 0.0, life)
        roots.append((reserve, life / count, peak, back, count))
    second = roots[1][0] < roots[0][0]
    reserve, life, stress, back, count = (
        np.where(second, b, a) for a, b in zip(*roots, strict=True)
    )
    mode = _mode(
        g,
        "fatigue",
        "fatigue",
        "tooth cracks at the root",
        reserve,
        life,
        "Lewis stress with fillet factor, from the peak on one flank to the peak on the other "
        "(0 if the load never reverses), Goodman on a Basquin line",
        {
            "peak root stress": (float(stress[0]), "MPa"),
            "reverse root stress": (float(back[0]), "MPa"),
            "engagements per cycle": (float(count[0]), ""),
        },
        "A wider tooth carries the load with less stress.",
    )
    mode.exponent = slope
    mode.partial = gap
    return mode


def _count_once(g, passes: np.ndarray) -> None:
    if g.revs < 1 - 1e-6 and passes.max() <= 1:
        g.limits.append("The gear turns less than once per cycle; its busiest teeth count once.")


def _loss_factor(g, e1, e2):
    """Work lost to sliding over work passed on, for a friction coefficient of 1."""
    za = -g.zva if g.ring == "a" else g.zva
    zb = -g.zvb if g.ring == "b" else g.zvb
    return np.pi * np.abs(1 / za + 1 / zb) * (1 - e1 - e2 + e1**2 + e2**2)


def _cannot_go_in(ctx: Context, mesh: GearMesh) -> str | None:
    """Why the planet of this ring mesh cannot be put in beside the others, if it cannot.

    Planets of one sun and ring fit only where the angle between two of them, times the teeth
    of sun and ring together, is a whole number of turns.
    """
    if not mesh.internal:
        return None
    pos, rot = ctx.motion.joint_pos, ctx.motion.joint_rot

    def teeth(m, side):
        value = m.dims.get(f"teeth_{side}")
        return None if value is None else value.nominal

    def on_line(joint, other):
        axis, between = rot[other][0][:, 2], pos[joint][0] - pos[other][0]
        return np.linalg.norm(between - axis * (axis @ between)) < 1e-4

    def planet_and_ring(m):
        ring = "a" if (teeth(m, "a") or 0) > (teeth(m, "b") or 0) else "b"
        return "b" if ring == "a" else "a", ring

    def sun_of(planet, planet_teeth, ring_joint):
        for m in ctx.mech.gears.values():
            for side, other in ("ab", "ba"):
                if m.internal or _wheel(ctx, m, side)[0] != planet:
                    continue
                joint = getattr(m, f"joint_{other}")
                if teeth(m, side) == planet_teeth and on_line(joint, ring_joint):
                    return m, teeth(m, other)
        return None

    planet, ring = planet_and_ring(mesh)
    ring_joint, ring_teeth = getattr(mesh, f"joint_{ring}"), teeth(mesh, ring)
    found = []  # (planet, sun teeth, sun mesh, where it stands)
    for m in ctx.mech.gears.values():
        if not m.internal:
            continue
        p, r = planet_and_ring(m)
        if getattr(m, f"joint_{r}") != ring_joint or teeth(m, r) != ring_teeth:
            continue
        part = _wheel(ctx, m, p)[0]
        sun = sun_of(part, teeth(m, p), ring_joint)
        if sun and sun[1] is not None:
            at = rot[ring_joint][0].T @ (pos[getattr(m, f"joint_{p}")][0] - pos[ring_joint][0])
            found.append((part, sun[1], sun[0], float(np.arctan2(at[1], at[0]))))
    mine = [f for f in found if f[0] == _wheel(ctx, mesh, planet)[0]]
    if not mine or ring_teeth is None:
        return None
    part, sun_teeth, sun_mesh, angle = mine[0]
    first = next(f for f in found if f[1] == sun_teeth)
    between = (angle - first[3]) % (2 * np.pi)
    steps = between * (sun_teeth + ring_teeth) / (2 * np.pi)
    # Play lets a planet in that is this much of a tooth out.
    play = sum(x.dims["backlash"].nominal for x in (mesh, sun_mesh) if "backlash" in x.dims)
    module = mesh.dims.get("module")
    allowed = 0.02 + (play / (np.pi * module.nominal) if module else 0)
    if abs(steps - round(steps)) <= allowed:
        return None
    step = 360 / (sun_teeth + ring_teeth)
    return (
        f"{part.replace('_', ' ')} cannot be put in: with {sun_teeth:.0f} and {ring_teeth:.0f} "
        f"teeth on sun and ring, planets fit only at multiples of {step:.3g} deg from one "
        f"another, and it stands at {np.degrees(between):.4g} deg from "
        f"{first[0].replace('_', ' ')}"
    )


def _hands_clash(mech, mesh: GearMesh) -> str | None:
    """Why the helix of a gear that runs in this mesh and another cannot serve both.

    The angle given for a mesh is that of its gear a. Gear b has the other hand, or the same
    where one of the two is a ring.
    """

    def gears(one):
        helix = one.dims.get("helix_angle")
        helix = 0.0 if helix is None else helix.nominal
        for side in "ab":
            joint = mech.joints[getattr(one, f"joint_{side}")]
            part = getattr(one, f"part_{side}") or joint.child
            sizes = (one.dims.get(f"teeth_{side}"), one.dims.get("module"))
            key = (part, *(None if v is None else v.nominal for v in sizes))
            yield key, helix if side == "a" or one.internal else -helix

    mine = dict(gears(mesh))
    for other in mech.gears.values():
        if other is mesh:
            continue
        for key, helix in gears(other):
            if key not in mine or abs(mine[key] - helix) < 1e-3:
                continue
            part = key[0].replace("_", " ")
            hands = ["spur" if not x else "right-handed" if x > 0 else "left-handed"
                     for x in (mine[key], helix)]  # fmt: skip
            if hands[0] == hands[1]:
                hands = [f"{np.degrees(abs(x)):.3g} degrees" for x in (mine[key], helix)]
            return (
                f"{part} cannot run in both: {mesh.name} makes it {hands[0]} and "
                f"{other.name} makes it {hands[1]}; check the signs of their helix angles"
            )
    return None


def mesh_check(ctx: Context, mesh: GearMesh) -> Mode:
    """Whether the teeth mesh."""
    if _cones(ctx, mesh):
        return _bevel_mesh(ctx, mesh)
    za = ctx.dim(mesh, "teeth_a", "the number of teeth of gear a")
    zb = ctx.dim(mesh, "teeth_b", "the number of teeth of gear b")
    m = ctx.dim(mesh, "module", "the module")
    alpha = ctx.dim(mesh, "pressure_angle", "the pressure angle")
    why = "the teeth are taken at full thickness, with no play of their own"
    backlash = ctx.optional(mesh, "backlash", default(0.0, "mm", why))
    psi = np.full_like(m, 0.0)
    if "helix_angle" in mesh.dims:
        psi = ctx.dim(mesh, "helix_angle", "the helix angle")
    mn = m
    m, alpha = helical.transverse(m, alpha, psi)
    pos, rot = ctx.motion.joint_pos, ctx.motion.joint_rot[mesh.joint_a][0]
    between = pos[mesh.joint_b][0] - pos[mesh.joint_a][0]
    apart = float(np.linalg.norm(between - rot[:, 2] * (rot[:, 2] @ between)))

    z1, z2 = np.minimum(za, zb), np.maximum(za, zb)  # z2 is the ring, where there is one
    inward = -1 if mesh.internal else 1
    teeth = [f"{mesh.name}.teeth_a", f"{mesh.name}.teeth_b"]
    if mesh.internal and np.any(z2 - z1 < 10):
        raise MissingInput(
            "a ring gear with under 10 teeth more than its pinion can foul it in ways that "
            "are not worked out",
            teeth,
        )
    ra1, ra2 = m * z1 / 2 + mn, m * z2 / 2 + inward * mn
    if np.any(ra2 < m * z2 * np.cos(alpha) / 2):
        raise MissingInput("the ring gear tips reach inside its base circle", teeth)
    made_for = m * (z2 + inward * z1) / 2
    e1, e2 = _contact_ratios(z1, z2, m, alpha, mesh.internal, apart, add=mn)
    clear = apart <= ra2 - ra1 if mesh.internal else apart >= ra1 + ra2
    ratio = np.maximum(e1 + e2, 0)
    if np.any(psi) and "face_width" in mesh.dims:
        width = ctx.dim(mesh, "face_width", "the face width") * mesh.covered
        ratio = np.where(ratio > 0, ratio + helical.overlap_ratio(width, mn, psi), 0.0)
    # How far the shafts push the flanks into each other; 0.02 of a module is let pass.
    squeeze = inward * 2 * (made_for - apart) * np.tan(alpha)
    wedged = squeeze > backlash + 0.02 * m
    reserve = np.where(clear | wedged, 0.0, ratio)

    past = mesh.drawn_overlap is not None and mesh.drawn_overlap[0] <= 0
    reserve = np.where(past, 0.0, reserve)
    out_of_step = _hands_clash(ctx.mech, mesh) or _cannot_go_in(ctx, mesh)
    if out_of_step:
        reserve = np.zeros_like(reserve)

    names = " and ".join(_wheel(ctx, mesh, side)[0].replace("_", " ") for side in "ab")
    distance = f"the shafts are {apart * 1000:.4g} mm apart, for {made_for[0] * 1000:.4g}"
    if past:
        gap = mesh.drawn_overlap[1] * 1000
        say = f"the teeth of {names} do not touch: they are {gap:.3g} mm apart along the shafts"
    elif clear[0]:
        say = f"the teeth of {names} do not touch: {distance}"
    elif wedged[0]:
        say = f"the teeth of {names} wedge: {distance}"
    else:
        say = f"the teeth of {names} have a contact ratio of {ratio[0]:.2f}"

    if out_of_step and not (past or clear[0]):
        say = out_of_step

    limits, fixes = [], []
    off = abs(apart - made_for[0]) > 0.001 * m[0]
    if not off and backlash[0] == 0:
        limits.append(
            "No backlash is given. Printed teeth need about 0.1 mm of play: draw them that "
            "much thinner and give it as backlash."
        )
    if off and reserve[0] < 1.3:
        teeth_to = "differ by" if mesh.internal else "add up to"
        why = f"shafts {made_for[0] * 1000:.4g} mm apart, or teeth that {teeth_to} "
        why += f"{round(2 * apart / m[0])}"
        fixes.append(Suggestion(f"{mesh.name}.shafts", "change", None, None, "", why))
    return Mode(
        f"{mesh.name}.mesh",
        mesh.name,
        _wheel(ctx, mesh, "a")[0],
        "works",
        "teeth may not mesh",
        reserve,
        overload_cycles(reserve),
        "contact ratio of standard involute teeth at the distance of the shafts; 0 where they "
        "do not reach or wedge",
        {
            "shafts apart": (apart, "mm"),
            "made for": (float(made_for[0]), "mm"),
            "contact ratio": (float(ratio[0]), ""),
        },
        limits,
        [
            *teeth,
            *(f"{mesh.name}.{n}" for n in ("module", "pressure_angle", "helix_angle", "backlash")),
        ],
        fixes,
        say=say,
    )


def _bevel_mesh(ctx: Context, mesh: GearMesh) -> Mode:
    g = _setup(ctx, mesh, "a")
    ratio = g.ratios[0] + g.ratios[1]
    names = " and ".join(_wheel(ctx, mesh, side)[0].replace("_", " ") for side in "ab")
    return Mode(
        f"{mesh.name}.mesh",
        mesh.name,
        g.part,
        "works",
        "teeth may not mesh",
        ratio,
        overload_cycles(ratio),
        "contact ratio of the spur gears on the back cones (Tredgold)",
        {"contact ratio": (float(ratio[0]), "")},
        ["That the two cones meet at one point as drawn is not checked."],
        [f"{mesh.name}.{n}" for n in ("teeth_a", "teeth_b", "module", "pressure_angle")],
        say=f"the teeth of {names} have a contact ratio of {ratio[0]:.2f}",
    )


def tooth_friction(ctx: Context, mesh: GearMesh, signed: bool = True) -> tuple[np.ndarray, str]:
    """Power lost between the teeth at each step, (n, T) in W, and the key of the friction.

    `signed` gives what it adds to the drive's demand instead. Where the motor pushes, it has
    to make the loss up. Where the load drives the motor, the teeth take some of the load off
    it, so the figure is below zero.
    """
    g = _setup(ctx, mesh, "a")
    a, b = (g.mat, g.mate)
    if "friction" in mesh.dims:
        key, value = f"{mesh.name}.friction", mesh.dims["friction"]
    else:
        pair = ctx.library.pair(a.name, b.name, "dry")
        if pair is None:
            raise MissingInput(
                f"no friction data for {a.name} on {b.name}", [f"{mesh.name}.friction"]
            )
        key, value = f"{pair.key}.friction", pair.mu
    mu = ctx.sampler.draw(key, value)
    lost = mu * _loss_factor(g, *g.ratios)
    lost = lost[:, None] * g.force * np.cos(g.alpha)[:, None] * g.speed
    drive = ctx.mech.drive
    if not signed or drive is None:
        return lost, key
    motion = ctx.motion
    linear = ctx.mech.joints[drive.joint].kind == "prismatic"
    speed = (motion.slip if linear else motion.spin)[drive.joint]
    given = np.where(motion.jammed, 0.0, motion.effort) * speed
    # Each mesh holds back its share at most, so that holding never comes out below nothing.
    held = np.minimum(lost, -given / len(ctx.mech.gears))
    return np.where(given < 0, -held, lost), key


def flank_contact(ctx: Context, mesh: GearMesh, side: str):
    g = _setup(ctx, mesh, side)
    if g.mat.kind == "polymer":
        return NotAssessed(
            mesh.name,
            f"{_named(g)} flank fatigue",
            "No flank fatigue data for plastic teeth is built in",
            ("flank strength against cycles for this plastic, at the working temperature",),
        )
    r1 = g.zva * g.mt * np.sin(g.alpha) / 2
    r2 = g.zvb * g.mt * np.sin(g.alpha) / 2
    r1 = -r1 if g.ring == "a" else r1
    r2 = -r2 if g.ring == "b" else r2
    load = np.max(np.abs(g.driven), axis=1)
    E1, nu1 = ctx.prop(g.mat, "E"), ctx.prop(g.mat, "nu")
    E2, nu2 = ctx.prop(g.mate, "E"), ctx.prop(g.mate, "nu")
    pmax, _, tau = line_contact(load / g.width, r1, r2, E1, nu1, E2, nu2)
    strength = ctx.prop(g.mat, "yield_strength")
    g.keys += [f"{x.name}.{p}" for x in (g.mat, g.mate) for p in ("E", "nu")]
    g.keys.append(f"{g.mat.name}.yield_strength")
    g.limits.append("This is the onset of surface yield, not a pitting life.")
    with np.errstate(divide="ignore"):
        reserve = (0.5 * strength / tau) ** 2
    return _mode(
        g,
        "surface",
        "overload",
        "tooth face dents",
        reserve,
        overload_cycles(reserve),
        "Hertz at the pitch point, shear 0.30 pmax against 0.5 × yield (Tresca)",
        {"peak contact pressure": (float(pmax[0]), "MPa"), "strength": (float(strength[0]), "MPa")},
        "A wider tooth lowers the contact pressure.",
    )


def tooth_wear(ctx: Context, mesh: GearMesh, side: str):
    """Mean wear depth of a flank by Archard's law, h = k times pressure times sliding.

    With x the distance from the pitch point along the line of action, a tooth pair
    slides x (1/z1 + 1/z2) 2 pi / pb for each unit of x (pb the base pitch; minus for a
    ring gear). Take the full force F where one pair touches and F/2 where two do, and
    let e1, e2 be the addendum contact ratios. Integrating force times sliding over the
    path gives F pb Hv, with the loss factor

        Hv = pi (1/z1 + 1/z2) (1 - e1 - e2 + e1^2 + e2^2)

    So one engagement removes the volume k F pb Hv. Spread over the face width b and the
    active involute length l = (rho_end^2 - rho_start^2) / (2 rb), where rho is the
    flank's radius of curvature and rb the base radius, the mean depth is
    h = k F Hv pb / (b l).
    """
    g = _setup(ctx, mesh, side)
    if g.mat.kind != "polymer" and "bronze" not in g.mat.name.lower():
        return NotAssessed(
            mesh.name,
            f"{_named(g)} tooth wear",
            "Wear of hard metal teeth depends on their lubrication and is not worked out.",
            ("wear data for this pair",),
        )
    if g.revs <= 1e-9:
        return None

    def per_pass(m):
        """Depth worn off each flank of the gear by one pass through the mesh of `m`."""
        a, b = (m.mat, m.mate) if m.side == "a" else (m.mate, m.mat)
        k, rate = ctx.wear_rate(m.mesh, a.name, b.name)
        if "wear_rate" not in m.mesh.dims:
            g.limits.append("The wear rate is for dry running.")
        e1, e2 = m.ratios
        if not (1 <= e1[0] + e2[0] < 2 and 0 <= e1[0] <= 1 and 0 <= e2[0] <= 1):
            g.limits.append("The contact ratios are unusual, so the wear sharing formula is rough.")
        hv = _loss_factor(m, e1, e2)
        pb = np.pi * m.mt * np.cos(m.alpha)
        rho = m.dv * np.sin(m.alpha) / 2
        own, mate = (e1, e2) if m.side == "a" else (e2, e1)
        if m.ring:  # the same ends for the pinion and the ring
            pinion, outer = (e2, e1) if m.ring == "a" else (e1, e2)
            start, end = rho - outer * pb, rho + pinion * pb
        else:
            start, end = rho - mate * pb, rho + own * pb
        active = (end**2 - np.maximum(start, 0) ** 2) / (m.dv * np.cos(m.alpha))
        # A flank wears only while it carries the load. Average over the gear's travel:
        # each tooth in turn is taken to meet the whole cycle, so a flank gets its share
        # of the travel on every one of its passes.
        weight = np.abs(m.turning)
        sense = _same_way(ctx, g, m.mesh.joint_a)
        if m.mesh.internal and m.side == "b":
            sense = -sense
        loads = [np.maximum(way * sense * m.signed, 0) @ weight / weight.sum() for way in (1, -1)]
        g.keys.append(rate)
        return [k * load * hv * pb / (m.width * active) for load in loads], hv

    meshes, gap = _all_meshes(ctx, g, "tooth wear", per_pass)
    weight = np.abs(g.turning)
    if g.force[0].max() > 1.2 * (g.force[0] @ weight) / weight.sum():
        g.limits.append("The load varies; teeth that always meet the peak wear faster.")
    passes = [_passes(ctx, g, m) for m, _ in meshes]
    _count_once(g, passes[0])
    # Each flank wears by what every mesh that loads it takes off, on the busiest tooth.
    flanks = []
    for flank in (0, 1):
        depths = [found[0][flank] for _, found in meshes]
        total = sum(x[:, None] * each for x, each in zip(depths, passes, strict=True))
        flanks.append(np.maximum(total.max(axis=1), np.max(depths, axis=0)))
    worn = np.maximum(*flanks)  # per cycle
    own, hv = meshes[0][1]
    depth = np.maximum(*own)
    usual = default(
        0.1 * g.m[0], "mm", "wear allowed: 0.1 of the module", 0.05 * g.m[0], 0.2 * g.m[0]
    )
    limit, key = _of_gear(ctx, meshes, "wear_limit", usual)
    g.keys.append(key)
    g.limits.append("All the wear of the pair is counted on this gear, which is cautious.")
    with np.errstate(divide="ignore"):
        cycles = limit / worn
    mode = _mode(
        g,
        "wear",
        "wear",
        "teeth wear thin",
        cycles / ctx.cycles_wanted,
        cycles,
        "Archard wear with the spur gear loss factor Hv from the contact ratios",
        {
            "wear per engagement": (float(depth[0]), "um"),
            "wear per cycle": (float(worn[0]), "um"),
            "wear allowed": (float(limit[0]), "mm"),
            "loss factor Hv": (float(hv[0]), ""),
        },
        "A wider tooth spreads the wear.",
    )
    mode.partial = gap
    return mode


def tooth_overheating(ctx: Context, mesh: GearMesh, side: str):
    """Temperature rise of a plastic gear from the friction between the teeth."""
    g = _setup(ctx, mesh, side)
    if g.mat.kind != "polymer":
        return None
    if not np.any(g.speed):
        return None
    # Every mesh of the gear heats it, whichever flank it loads.
    meshes, gap = _all_meshes(ctx, g, "heat", lambda m: tooth_friction(ctx, m.mesh, signed=False))
    power = sum(found[0] for _, found in meshes)
    friction = [found[1] for _, found in meshes]
    loss = power.mean(axis=1)
    usual = default(25.0, "W/m2K", "cooling of a gear turning in open air", 10.0, 50.0)
    h, cooling = _of_gear(ctx, meshes, "h", usual)
    area = np.pi * g.d**2 / 2 + np.pi * g.d * g.width  # two faces and the rim
    ambient = ctx.sampler.draw("duty.ambient", ctx.mech.duty.ambient)
    hot = ctx.prop(g.mat, "max_temp")
    rise = 0.5 * peak_rise(power, ctx.motion.period) / (h * area)
    reserve, cycles = heating(ctx, np.maximum(hot - ambient, 0), rise)
    g.limits.append(
        "Half of the friction loss is taken to heat each gear, even beside a metal one, "
        "and to leave through its faces and rim into open air."
    )
    g.limits.append("The tooth flanks run hotter than the gear's average, which is used here.")
    if reserve[0] < 1:
        g.limits.append(f"It takes about {WARM_UP / 60:.0f} minutes of running to get fully hot.")

    fixes = []
    if reserve[0] < 1.5:
        wider = np.inf
        if reserve[0] > 0:
            wider = g.width[0] + area[0] * (1.5 / reserve[0] - 1) / (np.pi * g.d[0])
        if wider <= 16 * g.m[0]:
            to = float(np.ceil(wider * 2000) / 2)
            why = "More surface to cool."
            fixes = [
                Suggestion(
                    f"{mesh.name}.face_width",
                    "increase",
                    float(g.width[0] * 1000),
                    to,
                    "mm",
                    why,
                )
            ]
        else:
            why = "A wider face cannot cool it enough. Grease the teeth or use a metal gear."
            fixes = [Suggestion(f"{mesh.name}.{side}", "replace", None, None, "", why)]

    mode = Mode(
        id=f"{mesh.name}.{side}_tooth_overheating",
        where=mesh.name,
        part=g.part,
        kind="heat",
        title=f"{_named(g)} teeth overheat",
        reserve=reserve,
        cycles=cycles,
        method="Temperature rise = half the tooth friction power, followed through the cycle, "
        "/ (h × gear surface)",
        figures={
            "friction power": (float(loss[0]), "W"),
            "temperature rise": (float(rise[0]), "K rise"),
            "temperature reached": (float(ambient[0] + rise[0]), "degC"),
            "highest service temperature": (float(hot[0]), "degC"),
        },
        limits=g.limits,
        inputs=list(dict.fromkeys(g.keys + friction))
        + [f"{g.mat.name}.max_temp", cooling, "duty.ambient"],
        fixes=fixes,
    )
    mode.limits = list(dict.fromkeys(mode.limits))
    mode.partial = gap
    return mode


def _for_gear(check, side):
    def run(ctx: Context, mesh: GearMesh):
        return check(ctx, mesh, side)

    run.__name__ = f"{check.__name__}_{side}"
    return run


GEAR = [
    _for_gear(check, side)
    for side in "ab"
    for check in (bending_yield, bending_fatigue, flank_contact, tooth_wear, tooth_overheating)
]
