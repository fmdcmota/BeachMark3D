"""Belts and chains between two turning shafts: what they pull, and whether they slip or break.

A belt goes with a `follows` between two joints that turn the same way on parallel shafts.
The load solver takes the two straight runs as they are: the difference between their pulls
is the force it solves for, and the pull they share pushes the shafts together.
Shigley ch. 17.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .. import units
from ..model import Value
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from .base import Context, default, overload_cycles

KINDS = ("flat", "v", "toothed", "chain")
MARGIN = 7.0  # breaking load over the largest pull, below which fatigue may decide
# Friction of a V belt as it sits in its groove, from the maker (Gates), as in Shigley ch. 17.
# It is well under 0.3 / sin(19 degrees) = 0.92, which some rules of thumb give.
V_GRIP = 0.5123
_F = units.FORCE
_L = units.LENGTH
_N = units.NONE
SIZES = {
    "diameter_a": (_L, "+", "pitch diameter of the pulley or sprocket at joint_a"),
    "tension": (_F, "0+", "pull in each run when nothing is being driven"),
    "friction": (_N, "+", "friction between belt and pulley"),
    "groove_angle": (units.ANGLE, "+", "angle of the V groove"),
    "strength": (_F, "+", "pull at which the belt or chain breaks"),
    "tooth_force": (_F, "+", "largest driving force the teeth of the belt take on the pulley"),
}


@dataclass
class Belt:
    name: str
    joint_a: str
    joint_b: str
    kind: str
    dims: dict[str, Value] = field(default_factory=dict)
    source: str = ""
    part_a: str = ""  # the pulleys, where they are parts fixed to what the joints carry
    part_b: str = ""


def read(reader, name: str, raw) -> Belt:
    """A [belt.NAME] table of a load case."""
    where = f"[belt.{name}]"
    t = reader.table(raw, where)
    reader.keys(t, ["type", "joint_a", "joint_b", "part_a", "part_b", *SIZES], where)
    ends = {}
    for side in "ab":
        joint = reader.text(t, f"joint_{side}", where)
        if joint is None:
            reader.error(where, f"joint_{side} is missing")
        elif reader.known(joint, reader.mech.joints, f"{where}.joint_{side}", "joint"):
            ends[side] = joint
            if reader.mech.joints[joint].kind not in ("revolute", "cylindrical"):
                reader.error(f"{where}.joint_{side}", "a belt needs a joint that turns")
    kind = reader.text(t, "type", where) or ""
    if kind not in KINDS:
        reader.error(where, f"type must be one of {', '.join(KINDS)}")
    dims = reader.sizes(t, SIZES, where)
    if "diameter_a" not in dims:
        reader.error(where, "diameter_a is missing")
    parts = {}
    for side, joint in ends.items():
        part = reader.text(t, f"part_{side}", where)
        turning = reader.mech.joints[joint].child
        group = [turning, *reader.mech.fixed_to(turning)]
        if part is not None and reader.known(
            part, group, f"{where}.part_{side}", f"part that {joint} turns"
        ):
            parts[side] = part
    return Belt(
        name,
        ends.get("a", ""),
        ends.get("b", ""),
        kind,
        dims,
        f"load case {where}",
        parts.get("a", ""),
        parts.get("b", ""),
    )


def radius_b(mech, belt: Belt, along: float) -> float | None:
    """The radius of pulley b that the `follows` between the two joints calls for.

    `along` is 1 where the two joint axes point the same way, -1 where they point against each
    other. None where neither joint follows the other, or the two turn opposite ways.
    """
    a, b = mech.joints[belt.joint_a], mech.joints[belt.joint_b]
    r = belt.dims["diameter_a"].nominal / 2
    if b.follows == belt.joint_a and b.ratio * along > 0:
        return r / abs(b.ratio)
    if a.follows == belt.joint_b and a.ratio * along > 0:
        return r * abs(a.ratio)
    return None


def runs(centre_a, towards_b, across, ra: float, rb: float, apart: float):
    """The two straight runs: (point on pulley a, unit direction to pulley b) for each.

    The first is on the side of `across`, which pulley a's surface moves towards when it
    turns about the axis that `across` was made from.
    """
    sin = (ra - rb) / apart
    cos = np.sqrt(1 - sin**2)
    return [
        (
            centre_a + ra * (sin * towards_b + side * cos * across),
            cos * towards_b - side * sin * across,
        )
        for side in (1, -1)
    ]


def shared(tension, pull):
    """The pull common to both runs. A run cannot push, so it rises where one would go slack."""
    return np.maximum(tension, np.abs(pull) / 2)


def solver_tension(sampler, belt: Belt) -> np.ndarray:
    """(n,) pull in a run at rest. None given means none, as for a chain."""
    value = belt.dims.get("tension")
    if value is None:
        return np.zeros(sampler.n)
    return sampler.draw(f"{belt.name}.tension", value)


def _wheels(ctx: Context, belt: Belt):
    """Radii and the distance between the shafts, m."""
    rot = ctx.motion.joint_rot
    axis = rot[belt.joint_a][0][:, 2]
    ra = belt.dims["diameter_a"].nominal / 2
    rb = radius_b(ctx.mech, belt, float(np.sign(axis @ rot[belt.joint_b][0][:, 2])))
    between = ctx.motion.joint_pos[belt.joint_b][0] - ctx.motion.joint_pos[belt.joint_a][0]
    apart = float(np.linalg.norm(between - axis * (axis @ between)))
    return ra, rb, apart


def _pull(ctx: Context, belt: Belt) -> np.ndarray:
    """(n,) the largest difference between the pulls of the two runs."""
    signed = ctx.motion.mesh_force.get(belt.name)
    if signed is None:
        why = "the belt force could not be solved: one joint must follow the other, turning "
        why += "the same way on a parallel shaft"
        raise MissingInput(why, [f"{belt.joint_b}.follows"])
    if ctx.motion.ends:
        signed = np.concatenate([signed, ctx.motion.ends.mesh_force[belt.name]], axis=1)
    return np.max(np.abs(signed), axis=1)


def _name(belt: Belt) -> str:
    return "chain" if belt.kind == "chain" else "belt"


def _mode(belt, ident, kind, title, reserve, method, figures, limits, inputs, fixes=()) -> Mode:
    return Mode(
        f"{belt.name}.{ident}",
        belt.name,
        belt.name,
        kind,
        title,
        reserve,
        overload_cycles(reserve),
        method,
        figures,
        limits,
        [f"{belt.name}.{n}" for n in inputs],
        list(fixes),
    )


def slips(ctx: Context, belt: Belt):
    """Belt slips."""
    if belt.kind not in ("flat", "v"):
        return None
    pull = _pull(ctx, belt)
    tension = ctx.dim(belt, "tension", "the tension of the belt at rest")
    ra, rb, apart = _wheels(ctx, belt)
    wrap = np.pi - 2 * np.arcsin(abs(ra - rb) / apart)  # on the smaller pulley
    inputs = ["diameter_a", "tension", "friction"]
    if belt.kind == "v" and "friction" not in belt.dims:
        why = "a V belt in its groove, the maker's careful figure; 0.3 wedged in a 38 degree "
        why += "groove would give 0.92"
        mu = ctx.optional(belt, "friction", default(V_GRIP, "", why, 0.45, V_GRIP))
        grip = mu * wrap  # the wedging is already in the figure
    else:
        why = "rubber belt on a steel or iron pulley, dry and clean"
        mu = ctx.optional(belt, "friction", default(0.3, "", why, 0.25, 0.5))
        grip = mu * wrap
        if belt.kind == "v":
            why = "the usual groove of a V pulley"
            usual = default(np.radians(38), "deg", why)
            groove = ctx.optional(belt, "groove_angle", usual)
            grip = grip / np.sin(groove / 2)
            inputs.append("groove_angle")
    ratio = np.exp(grip)
    with np.errstate(divide="ignore"):
        reserve = 2 * tension * (ratio - 1) / ((ratio + 1) * pull)
    fixes = []
    if reserve[0] < 1.3 and tension[0] > 0:
        to = float(np.ceil(tension[0] * 1.3 / reserve[0]))
        why = "A tighter belt grips more, and loads the shafts more."
        fixes.append(
            Suggestion(f"{belt.name}.tension", "increase", float(tension[0]), to, "N", why)
        )
    return _mode(
        belt,
        "slip",
        "function",
        "belt slips",
        reserve,
        "capstan rule, T1/T2 = exp(mu wrap), over sin(half groove) for a V belt whose friction "
        "is given; the two runs keep the sum they have at rest",
        {
            "driving force": (float(pull[0]), "N"),
            "tension at rest": (float(tension[0]), "N"),
            "wrap on the smaller pulley": (float(wrap), "deg"),
            "most T1/T2": (float(ratio[0]), ""),
        },
        ["The pull of the belt's own weight at speed is left out, so a fast belt grips less."],
        inputs,
        fixes,
    )


def breaks(ctx: Context, belt: Belt):
    """Belt or chain breaks."""
    pull = _pull(ctx, belt)
    if belt.kind == "chain":
        why = "a chain is run with a slack side that pulls on nothing"
        tension = ctx.optional(belt, "tension", default(0.0, "N", why))
    else:
        tension = ctx.dim(belt, "tension", "the tension of the belt at rest")
    strength = ctx.dim(belt, "strength", f"the breaking load of the {_name(belt)}")
    tight = shared(tension, pull) + pull / 2
    with np.errstate(divide="ignore"):
        reserve = strength / tight
    limits = [
        "Fatigue and wear of the chain are not worked out."
        if belt.kind == "chain"
        else "The belt's wear and its cracking from bending round the pulleys are not worked out."
    ]
    mode = _mode(
        belt,
        "break",
        "overload",
        f"{_name(belt)} breaks",
        reserve,
        "breaking load over the pull in the tight run",
        {"pull in the tight run": (float(tight[0]), "N"), "breaking load": (strength[0], "N")},
        limits,
        ["diameter_a", "tension", "strength"],
    )
    if reserve[0] < MARGIN:
        what = _name(belt)
        mode.partial = NotAssessed(
            belt.name,
            f"{what} fatigue",
            f"the breaking load is under {MARGIN:g} times the pull, where the {what} may give "
            "way in time; that is not worked out, so choose a stronger one",
            (f"a {what} with a breaking load of {MARGIN * tight[0]:.0f} N or more",),
        )
    return mode


def teeth_jump(ctx: Context, belt: Belt):
    """Belt teeth jump."""
    if belt.kind != "toothed":
        return None
    pull = _pull(ctx, belt)
    allowed = ctx.dim(belt, "tooth_force", "the force the belt's teeth take, from its maker")
    with np.errstate(divide="ignore"):
        reserve = allowed / pull
    return _mode(
        belt,
        "teeth",
        "function",
        "belt teeth jump",
        reserve,
        "the maker's force for this belt on this pulley over the driving force",
        {"driving force": (float(pull[0]), "N"), "teeth take": (float(allowed[0]), "N")},
        [],
        ["diameter_a", "tooth_force"],
    )


BELT = [slips, breaks, teeth_jump]


def coupling(link, belt: Belt) -> dict | None:
    """What the solver needs of a belt, in the form of a gear mesh; None if it is left out."""
    a, b = link.index.get(belt.joint_a), link.index.get(belt.joint_b)
    if a is None or b is None or "diameter_a" not in belt.dims:
        link.notes.append(f"belt {belt.name} is left out: one of its joints or sizes is missing")
        return None
    za, zb = (link._frames(link.start, i)[0][:, 2] for i in (a, b))
    rb = radius_b(link.mech, belt, float(np.sign(za @ zb)))
    between = link._frames(link.start, b)[3] - link._frames(link.start, a)[3]
    apart = float(np.linalg.norm(between - za * (za @ between)))
    ra = belt.dims["diameter_a"].nominal / 2
    if abs(za @ zb) < 0.9998 or rb is None or apart <= abs(ra - rb):
        link.notes.append(
            f"belt {belt.name} is left out: it needs parallel shafts apart from each other, and "
            "one joint that follows the other, turning the same way"
        )
        return None
    part_a = belt.part_a or link.joints[a].child
    part_b = belt.part_b or link.joints[b].child
    gear = dict(
        kind="belt", name=belt.name, a=a, b=b, part_a=part_a, part_b=part_b,
        ga=link.group[part_a], gb=link.group[part_b], ra=ra, rb=rb, apart=apart,
        alpha=0.0, lean=0.0, sign=-1.0, way=1.0, push=1.0, level=link._level(belt, a, b),
    )  # fmt: skip
    u = between - za * (za @ between)
    gear["z"], gear["u"] = za, u / apart
    gear["rot_a"] = link.start[1][gear["ga"]].copy()
    gear["rot_b"] = link.start[1][gear["gb"]].copy()
    gear["centre"] = link._centre(link.start, gear)[1]
    gear["ref"] = np.zeros(3)
    return gear


def row(link, x, gear) -> np.ndarray:
    """The belt's row of the Jacobian: half the difference of what its two runs do."""
    centre, towards = link._centre(x, gear)
    across = np.cross(link._frames(x, gear["a"])[0][:, 2], towards)
    one, two = (
        link._between(x, gear["ga"], gear["gb"], along, point)
        for point, along in runs(centre, towards, across, gear["ra"], gear["rb"], gear["apart"])
    )
    return (two - one) / 2


def together(gear, rows, lam, tension) -> np.ndarray:
    """The load on the shafts from what the two runs share, (n, T, 6G), in the sense of b.

    `rows` (T, 6G) do what a unit force from a towards b does.
    """
    cos = np.sqrt(1 - ((gear["ra"] - gear["rb"]) / gear["apart"]) ** 2)
    pull = 2 * cos * shared(tension[:, None], lam)
    return -pull[:, :, None] * rows[None]


def forces(gear, pitch, across, towards, lam, tension):
    """(where on pulley a, force on it (n, T, 3)) for each run. The opposite acts on b."""
    centre = pitch - gear["ra"] * towards
    common = shared(tension[:, None], lam)
    found = runs(centre, towards, across, gear["ra"], gear["rb"], gear["apart"])
    return [
        (point, (common + side * lam / 2)[:, :, None] * along[None])
        for (point, along), side in zip(found, (-1, 1), strict=True)
    ]
