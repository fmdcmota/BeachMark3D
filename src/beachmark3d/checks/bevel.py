"""Straight bevel gears: two shafts whose axes cross.

The tooth force acts in the middle of the face width, on the pitch cones. For strength, wear
and heat the teeth are those of the spur gear on the back cone there (Tredgold), with
z / cos(cone angle) teeth of the module at that place. Shigley ch. 13 and 15.
"""

from __future__ import annotations

import math

import numpy as np

from . import meshframe


def cones(teeth_a, teeth_b, shaft_angle):
    """The pitch cone angles of the two gears."""
    a = np.arctan2(np.sin(shaft_angle), teeth_b / teeth_a + np.cos(shaft_angle))
    return a, shaft_angle - a


def mean_module(module, teeth_a, cone_a, width):
    """The module in the middle of the face width; `module` is that at the large end."""
    return module - width * np.sin(cone_a) / teeth_a


def contact(link, x, gear):
    """Pitch point, the way gear a's teeth go there, and the way from a into b."""
    a, b = (link._frames(x, gear[s]) for s in "ab")
    za, zb = a[0][:, 2], b[0][:, 2]
    apex, _, _ = meshframe.between_axes(a[3], za, b[3], zb)
    ka, kb = gear["toward_a"] * za, gear["toward_b"] * zb
    ga, gb = gear["cones"]
    g = math.sin(gb) * ka + math.sin(ga) * kb  # the line the two cones share
    g = g / np.linalg.norm(g)
    into_a = ka - (ka @ g) * g
    into_a = into_a / np.linalg.norm(into_a)
    way = np.cross(za, g)
    return apex + gear["cone_distance"] * g, way / np.linalg.norm(way), -into_a


def angles(link, x, gear):
    point, along, u = contact(link, x, gear)
    return meshframe.turns(link, x, gear, meshframe.frame(u, along))


def coupling(link, mesh, a, b, teeth_a, teeth_b, module, alpha, apex_a, apex_b) -> dict:
    """What the solver needs of a bevel mesh. `apex_a` is from the crossing to gear a."""
    za, zb = (link._frames(link.start, i)[0][:, 2] for i in (a, b))
    toward_a, toward_b = float(np.sign(apex_a @ za)), float(np.sign(apex_b @ zb))
    angle = math.acos(np.clip(toward_a * toward_b * (za @ zb), -1, 1))
    ga, gb = cones(teeth_a, teeth_b, angle)
    outer = module * teeth_a / 2 / math.sin(ga)
    width = mesh.dims.get("face_width")
    if width is None:
        link.notes.append(
            f"gear mesh {mesh.name}: without a face width, the tooth force is taken at the "
            "large end of the bevel teeth"
        )
    distance = outer - (width.nominal / 2 if width else 0.0)
    part_a = mesh.part_a or link.joints[a].child
    part_b = mesh.part_b or link.joints[b].child
    gear = dict(
        kind="bevel", name=mesh.name, a=a, b=b, part_a=part_a, part_b=part_b,
        ga=link.group[part_a], gb=link.group[part_b], alpha=alpha, lean=0.0, push=-1.0,
        way=1.0, level=0.0, cones=(ga, gb), cone_distance=distance,
        toward_a=toward_a, toward_b=toward_b, contact=contact, angles=angles,
    )  # fmt: skip
    _, along, u = contact(link, link.start, gear)
    return meshframe.finish(link, gear, meshframe.frame(u, along))
