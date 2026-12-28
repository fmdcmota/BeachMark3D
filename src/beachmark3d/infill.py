"""Printed parts that are not solid: a shell of walls round a core of infill.

A section is taken as a box whose wall, `walls` x `line_width`, is solid all round, round a
core that carries `infill` x `infill_share_counted` of what solid material would. Each factor
here is what a stress of the solid section is multiplied by. The top and bottom layers are
taken to be as thick as the walls, and the direction of printing does not change that.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .model import Member, Origin, Value
from .results import Suggestion

WALLS, LINE, COUNTED = 2.0, 0.4e-3, 0.5


def hollow(member: Member) -> bool:
    value = member.dims.get("infill")
    return value is not None and value.nominal < 1


def rectangle(w, t, wall, core):
    """(area, I for bending through t, I for bending across w, shear stress over that of the
    solid section) of a box w by t whose core counts as the share `core`."""
    w, t = np.asarray(w, float), np.asarray(t, float)
    wi, ti = np.maximum(w - 2 * wall, 0), np.maximum(t - 2 * wall, 0)
    void = 1 - core
    area = w * t - void * wi * ti
    through = (w * t**3 - void * wi * ti**3) / 12
    across = (t * w**3 - void * ti * wi**3) / 12
    shear = []
    for depth, breadth, di, bi, second in ((w, t, wi, ti, across), (t, w, ti, wi, through)):
        first = (breadth * depth**2 - void * bi * di**2) / 8
        most = first / (second * (breadth - void * bi))  # per newton, at the neutral axis
        shear.append(most / (1.5 / (w * t)))
    return area, through, across, np.maximum(*shear)


def circle(d, wall, core):
    """(area, I, shear stress over that of the solid section) of a round one."""
    d = np.asarray(d, float)
    di = np.maximum(d - 2 * wall, 0)
    void = 1 - core
    area = np.pi * (d**2 - void * di**2) / 4
    second = np.pi * (d**4 - void * di**4) / 64
    first = (d**3 - void * di**3) / 12
    shear = first / (second * (d - void * di)) / (16 / (3 * np.pi * d**2))
    return area, second, shear


def shell(ctx, member: Member, keys: list[str]):
    """(thickness of the walls, share the core counts for), each (n,), or None where solid."""
    if not hollow(member):
        return None
    infill = ctx.dim(member, "infill", "the infill")
    walls = ctx.optional(member, "walls", _assumed(WALLS, "", "two walls, as slicers start with"))
    line = ctx.optional(
        member, "line_width", _assumed(LINE, "mm", "the usual line of a 0.4 mm nozzle")
    )
    counted = ctx.optional(
        member,
        "infill_share_counted",
        _assumed(
            COUNTED, "", "how much of its share the infill carries, from nothing to all", 0.0, 1.0
        ),
    )
    keys += [f"{member.body}.{k}" for k in ("infill", "walls", "line_width")]
    keys.append(f"{member.body}.infill_share_counted")
    return walls * line, np.minimum(infill, 1.0) * counted


def _assumed(nominal, unit, why, low=None, high=None) -> Value:
    return Value(nominal, unit, Origin.DEFAULT, why, low, high)


@dataclass
class Factors:
    """What the stresses of the solid section are multiplied by, each (n,)."""

    axial: np.ndarray
    through: np.ndarray  # bending moment M2
    across: np.ndarray  # bending moment M3
    shear: np.ndarray
    twist: np.ndarray


def bar(ctx, member: Member, keys: list[str]) -> Factors | None:
    """For a bar of rectangular (width, thickness) or round (d) section."""
    found = shell(ctx, member, keys)
    if found is None:
        return None
    if "d" in member.dims:
        d = ctx.dim(member, "d", "the diameter")
        area, second, shear = circle(d, *found)
        bend = (np.pi * d**4 / 64) / second
        return Factors(np.pi * d**2 / 4 / area, bend, bend, shear, bend)
    w = ctx.dim(member, "width", "the width")
    t = ctx.dim(member, "thickness", "the thickness")
    area, through, across, shear = rectangle(w, t, *found)
    # Twist is taken to fall as the second moment about the centre, which is rough.
    twist = (w * t**3 + t * w**3) / 12 / (through + across)
    return Factors(w * t / area, w * t**3 / 12 / through, t * w**3 / 12 / across, shear, twist)


def ligament(ctx, member: Member, breadth, thick, keys: list[str]) -> np.ndarray | float:
    """What the stress of a solid strip `breadth` by `thick` of an eye is multiplied by."""
    found = shell(ctx, member, keys)
    if found is None:
        return 1.0
    breadth = np.maximum(breadth, 1e-9)
    return breadth * thick / rectangle(breadth, thick, *found)[0]


def cut(second: np.ndarray, area: float, sides: tuple[float, float], found):
    """For one cut through a part that is near a rectangle of `sides` (long, short): its
    principal axes, the two bending factors (2, n), and those of axial load, shear and twist."""
    _, axes = np.linalg.eigh(second)  # the direction of the least moment first
    long, short = sides
    net, through, across, shear = rectangle(long, short, *found)
    bend = np.stack([long * short**3 / 12 / through, short * long**3 / 12 / across])
    twist = (long * short**3 + short * long**3) / 12 / (through + across)
    return axes, bend, long * short / net, shear, twist


def fixes(member: Member, reserve, target: float, usual: list) -> list:
    """`usual` suggestions, but for a hollow part its walls or infill in their place."""
    if not hollow(member) or reserve[0] >= target:
        return usual
    why = "more walls or infill make the section carry more, and so does a larger size"
    return [Suggestion(f"{member.body}.walls", "increase", None, None, "", why)]


def notes(member: Member) -> list[str]:
    if not hollow(member):
        return []
    walls = member.dims["walls"].nominal if "walls" in member.dims else WALLS
    line = member.dims["line_width"].nominal if "line_width" in member.dims else LINE
    return [
        f"It is not solid: each section is taken as {walls:g} walls of {line * 1e3:g} mm all "
        "round (top and bottom the same) round infill that counts for part of its share. The "
        "bond between infill and walls, and local crushing, are not checked."
    ]


def weigh(mech, library) -> list[str]:
    """Take the voids off the weight of each hollow part that was weighed from its shape."""
    said = []
    for member in mech.members.values():
        body = mech.bodies[member.body]
        if not hollow(member) or body.mass is None:
            continue
        if body.mass.origin != Origin.GEOMETRY:
            said.append(
                f"the mass of {body.name} is taken as given, with nothing taken off for its infill"
            )
            continue
        share = _filled_share(member, body)
        if share is None:
            said.append(f"{body.name} is weighed as solid: its share of voids could not be told")
            continue
        old = body.mass
        body.mass = Value(
            old.nominal * share,
            old.unit,
            old.origin,
            f"{old.source}, less the voids of its infill",
            None if old.low is None else old.low * share,
            None if old.high is None else old.high * share,
            old.note,
        )
        if body.inertia is not None:
            body.inertia = body.inertia * share
    return said


def _filled_share(member: Member, body) -> float | None:
    """The mass of the part over that of it printed solid."""
    value = member.dims
    wall = (value["walls"].nominal if "walls" in value else WALLS) * (
        value["line_width"].nominal if "line_width" in value else LINE
    )
    infill = value["infill"].nominal
    if body.mesh is not None:
        points, triangles = body.mesh
        a, b, c = (np.asarray(points, float) * 1e-3)[np.asarray(triangles, int)].transpose(1, 0, 2)
        volume = abs(np.einsum("ij,ij->i", a - a[0], np.cross(b - a[0], c - a[0])).sum()) / 6
        skin = np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2 * wall
        if volume <= 0:
            return None
        return float(min(1.0, (skin + infill * max(volume - skin, 0)) / volume))
    if "d" in value:
        d = value["d"].nominal
        return float(circle(d, wall, infill)[0] / (np.pi * d**2 / 4))
    if "width" in value and "thickness" in value:
        w, t = value["width"].nominal, value["thickness"].nominal
        return float(rectangle(w, t, wall, infill)[0] / (w * t))
    return None
