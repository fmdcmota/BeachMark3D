"""Meshes of shafts that are not parallel: what the solver needs that bevel and worm gears share.

Each gear's turn is measured in a frame that goes with the contact, so the same rule holds for
shafts in a housing and for pinions carried round with a differential.
"""

from __future__ import annotations

import math

import numpy as np


def between_axes(ca, za, cb, zb):
    """The closest points of the two shaft lines, and the sine of the angle between them."""
    d = ca - cb
    c = za @ zb
    s2 = 1 - c * c
    along_a = (c * (zb @ d) - za @ d) / s2
    along_b = (zb @ d - c * (za @ d)) / s2
    return ca + along_a * za, cb + along_b * zb, math.sqrt(s2)


def frame(first, second):
    """A right-handed frame from two directions, the first kept."""
    x = first / np.linalg.norm(first)
    y = second - x * (x @ second)
    y = y / np.linalg.norm(y)
    return np.column_stack([x, y, np.cross(x, y)])


def turns(link, x, gear, f) -> np.ndarray:
    """(turn of a, turn of b, 0) in the frame `f` of the contact, kept continuous."""
    out = []
    for side in "ab":
        g = gear["g" + side]
        moved = f.T @ x[1][g] @ gear["rot_" + side].T @ gear["start"]
        axis = f.T @ link._frames(x, gear[side])[0][:, 2]
        skew = (moved[2, 1] - moved[1, 2], moved[0, 2] - moved[2, 0], moved[1, 0] - moved[0, 1])
        out.append(math.atan2(0.5 * axis @ skew, (np.trace(moved) - 1) / 2))
    step = np.array([*out, 0.0]) - gear["ref"]
    return gear["ref"] + (step + np.pi) % (2 * np.pi) - np.pi


def finish(link, gear, contact_frame) -> dict:
    """Fill in where the mesh starts and how far each gear moves it for each turn."""
    x = link.start
    point, along, _ = gear["contact"](link, x, gear)
    gear["start"] = contact_frame
    gear["rot_a"] = x[1][gear["ga"]].copy()
    gear["rot_b"] = x[1][gear["gb"]].copy()
    gear["ref"] = np.zeros(3)
    moved = []
    for side in "ab":
        frames = link._frames(x, gear[side])
        moved.append(along @ np.cross(frames[0][:, 2], point - frames[3]))
    # The residual is ra a + sign rb b, and its rate is what the row of the Jacobian gives.
    gear["ra"], gear["rb"], gear["sign"] = moved[0], abs(moved[1]), -float(np.sign(moved[1]))
    return gear
