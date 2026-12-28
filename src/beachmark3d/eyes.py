"""The eyes of an imported part, measured on its triangles.

An eye is the material round the hole of a joint. It is looked along rays from the joint's
axis: across the line to the part's other joint and 30 degrees either way, on both sides,
and away from that joint and 30 degrees either way. Each ray is a cut through the drawn
solid along the axis, and the least found on any of them is taken.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import names
from .cad.cuts import Solid, chords

ACROSS = (90, -90, 60, -60, 120, -120)  # degrees from the direction of the other joint
BEYOND = (180, 150, -150)
_PLAY = 0.5e-3  # m: a hole this far off the joint's axis is not its hole
_LOOSE = 1.0e-3  # m: most that a hole may be larger than its pin


class CannotSay(Exception):
    """Why an eye cannot be measured."""


@dataclass
class Eye:
    radius: float  # of the hole, m
    beside: float  # least material beside the hole
    edge: float  # least material beyond it, away from the other joint
    thickness: float  # least along the axis, within both


def solid_of(body) -> Solid:
    """The drawn part, in its own axes and in m."""
    points, triangles = body.mesh
    solid = Solid(np.asarray(points, float) * 1e-3, triangles)
    if gap := solid.gap():
        raise CannotSay(gap)
    return solid


def hole_radius(body, origin: np.ndarray, axis: np.ndarray) -> float:
    """The radius of the part's hole on the line through `origin` along `axis`, its own axes."""
    found = [
        c.radius
        for c in body.cylinders
        if c.hole
        and abs(float(c.axis @ axis)) > 0.999
        and np.linalg.norm(np.cross(c.origin - origin, axis)) <= _PLAY
    ]
    if not found:
        raise CannotSay("the part has no hole on the joint's axis")
    return float(min(found))


def _ray(solid: Solid, origin, axis, way):
    """(places along the ray where the outline has corners, the loops of the cut)."""
    basis = np.column_stack([np.cross(way, axis), way, axis])
    turned = Solid.__new__(Solid)
    turned.points, turned.triangles = (solid.points - origin) @ basis, solid.triangles
    cut = turned.cut(1.3e-8)  # a hair off the axis, clear of corners that lie on it
    if cut is None:
        raise CannotSay("there is no material on one side of the hole")
    marks = np.unique(np.round(np.concatenate(cut.loops)[:, 0], 9))
    return marks[marks > 0], cut.loops


def _reach(marks, loops, radius: float) -> float:
    """How far the material that starts at the hole runs along the ray."""
    solid = chords(loops, (marks[:-1] + marks[1:]) / 2) > 1e-9
    if not solid.any():
        raise CannotSay("there is no material on one side of the hole")
    first = int(np.argmax(solid))
    if not 0.9 * radius <= marks[first] <= 1.03 * radius + 5e-5:
        raise CannotSay("there is no material on one side of the hole")
    void = np.flatnonzero(~solid[first:])
    return float(marks[first + void[0]] if len(void) else marks[-1])


def _least(marks, loops, low: float, high: float) -> float:
    """The least thickness along the axis between `low` and `high` along the ray."""
    ends = np.unique(np.concatenate([[low, high], marks[(marks > low) & (marks < high)]]))
    # Straight between corners, so just inside each stretch is where the least can be.
    step = np.diff(ends) * 1e-4
    return float(chords(loops, np.concatenate([ends[:-1] + step, ends[1:] - step])).min())


def measure(solid: Solid, origin, axis, toward, radius: float) -> Eye:
    """The eye round the hole of `radius` at `origin` along `axis`; `toward` the other joint."""
    axis = axis / np.linalg.norm(axis)
    ahead = toward - origin
    ahead = ahead - (ahead @ axis) * axis
    if np.linalg.norm(ahead) < 1e-6:
        raise CannotSay("its two joints are on one line")
    ahead /= np.linalg.norm(ahead)
    side = np.cross(axis, ahead)
    sizes, rays = [], []
    for angles in (ACROSS, BEYOND):
        found = []
        for angle in angles:
            a = math.radians(angle)
            found.append(_ray(solid, origin, axis, math.cos(a) * ahead + math.sin(a) * side))
        size = min(_reach(*ray, radius) for ray in found) - radius
        if size <= 1e-5:
            raise CannotSay("there is no material on one side of the hole")
        sizes.append(size)
        rays += [(ray, size) for ray in found]
    thick = min(_least(*ray, radius + 0.05 * size, radius + 0.9 * size) for ray, size in rays)
    return Eye(radius, sizes[0], sizes[1], thick)


def reach_round(body, origin, axis) -> float:
    """The least distance from the hole's axis to the outside of its flat face, looked for
    every 45 degrees, or 0 where that cannot be said."""
    axis = axis / np.linalg.norm(axis)
    one = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    one /= np.linalg.norm(one)
    two = np.cross(axis, one)
    try:
        radius = hole_radius(body, origin, axis)
        solid = solid_of(body)
        rays = (math.cos(a) * one + math.sin(a) * two for a in np.arange(8) * math.pi / 4)
        return min(_reach(*_ray(solid, origin, axis, way), radius) for way in rays)
    except CannotSay:
        return 0.0


def put(draft, body, ends: list) -> None:
    """Add the three eye sizes of a part to the draft. `ends` is [(joint name, a point of
    its axis, the axis)] of the two joints, in the part's own axes and in m."""
    name = body.name
    table = draft.loadcase["part"][name]
    found = []
    for (joint, origin, axis), (_, toward, _) in zip(ends, ends[::-1], strict=True):
        try:
            radius = hole_radius(body, origin, axis)
            pin = draft.loadcase.get("joint", {}).get(joint, {}).get("d")
            if isinstance(pin, str) and pin.endswith(" mm"):
                if 2 * radius > float(pin[:-3]) * 1e-3 + _LOOSE:
                    raise CannotSay("its hole is far larger than the pin, as for a bearing")
            found.append((joint, measure(solid_of(body), origin, axis, toward, radius)))
        except CannotSay as said:
            question = (
                f"The eye of {name} at {names.plain(joint)} was not measured from the shape, "
                f"because {said}. How wide is it across, and how much material is beyond its hole?"
            )
            draft.ask(f"part.{name}.eye_width", question)
            return
    sizes = {
        "thickness": lambda e: e.thickness,
        "eye_width": lambda e: 2 * (e.beside + e.radius),
        "edge": lambda e: e.edge,
    }
    for key, size in sizes.items():
        if key not in table:
            joint, eye = min(found, key=lambda f: size(f[1]))
            why = f"at the hole for {names.plain(joint)}"
            draft.put(("part", name, key), f"{size(eye) * 1e3:.4g} mm", "design", why)
