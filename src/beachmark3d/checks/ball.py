"""Ball joints: the pressure on ball and socket, wear, the angle it can tilt to, and pull-out.

The joint's parent is the socket, which opens along the z of the joint, and the child
carries the ball. Forces are in N, lengths in m.
"""

from __future__ import annotations

import math

import numpy as np

from ..model import GROUND, Interface
from ..results import Mode, NotAssessed
from .base import Context, default, overload_cycles
from .pin import _limit_pressure, _wear_notes, _worn

NO_PULL = 0.01  # N: less than this out of the socket is rounding


def peak_pressure(force, d):
    """Largest pressure of a ball seated in a socket half round it, under a force along its axis.

    With pressure p0 cos(angle from the force) over the half sphere, F = pi d^2 p0 / 6.
    """
    return 6 * force / (math.pi * d**2)


def _frames(ctx: Context, motion, joint: str):
    """The socket's and the ball's joint axes through the cycle, (T, 3, 3) each."""
    j = ctx.mech.joints[joint]
    out = []
    for body, frame in ((j.parent, j.frame_parent), (j.child, j.frame_child)):
        turned = np.eye(3) if body == GROUND else motion.rot[body]
        out.append(np.broadcast_to(turned @ frame.rot, (len(motion.time), 3, 3)))
    return out


def _force(motion, joint: str):
    return np.linalg.norm(motion.reaction[joint][:, :, :3], axis=-1)  # (n, T)


def _materials(ctx: Context, item: Interface):
    return [ctx.material(item.materials.get(r), item.joint, r) for r in ("ball", "socket")]


def _mode(ctx, item, ident, kind, title, reserve, cycles, method, figures, limits, inputs):
    side = "parent" if ident != "swing" else "child"
    part = getattr(ctx.mech.joints[item.joint], side)
    return Mode(
        f"{item.joint}.{ident}",
        item.joint,
        part,
        kind,
        title,
        reserve,
        cycles,
        method,
        figures,
        limits,
        inputs,
    )


def ball_pressure(ctx: Context, item: Interface):
    """Pressure between ball and socket."""
    ctx = ctx.at_peaks()
    d = ctx.dim(item, "d", "the ball's diameter")
    ball, socket = _materials(ctx, item)
    p = peak_pressure(_force(ctx.motion, item.joint).max(axis=1), d)
    (a, names_a), (b, names_b) = _limit_pressure(ctx, ball), _limit_pressure(ctx, socket)
    allowed = np.minimum(a, b)
    with np.errstate(divide="ignore"):
        reserve = allowed / p
    keys = [f"{item.joint}.d"]
    keys += [f"{m.name}.{n}" for m, ns in ((ball, names_a), (socket, names_b)) for n in ns]
    return _mode(
        ctx,
        item,
        "pressure",
        "overload",
        "ball or socket is crushed",
        reserve,
        overload_cycles(reserve),
        "Cosine pressure over half the ball, peak 6F/(pi d^2), against the pressure limit",
        {"peak pressure": (float(p[0]), "MPa"), "allowed pressure": (float(allowed[0]), "MPa")},
        ["Takes the socket to cup the ball wherever the force points; a lip carries less."],
        keys,
    )


def slid(ctx: Context, joint: str) -> np.ndarray:
    """How far the two surfaces turn past each other in each step, rad, (T,)."""
    socket, ball = _frames(ctx, ctx.motion, joint)
    seen = socket.transpose(0, 2, 1) @ ball
    turned = np.einsum("tij,tij->t", seen[:-1], seen[1:])
    angle = np.arccos(np.clip((turned - 1) / 2, -1, 1))
    # The step back to the start is taken as the average: a free spin need not come home.
    return np.append(angle, angle.mean())


def ball_wear(ctx: Context, item: Interface):
    """Wear of ball and socket."""
    d = ctx.dim(item, "d", "the ball's diameter")
    ball, socket = _materials(ctx, item)
    k, rate = ctx.wear_rate(item, ball.name, socket.name)
    nominal = item.dims["d"].nominal
    why = "a ball joint counts as worn out at a depth of 0.05 x ball diameter (0.02 to 0.1)"
    limit = ctx.optional(
        item, "wear_limit", default(0.05 * nominal, "mm", why, 0.02 * nominal, 0.1 * nominal)
    )
    travel = slid(ctx, item.joint)[None, :] * d[:, None] / 2
    depth = k * np.sum(peak_pressure(_force(ctx.motion, item.joint), d[:, None]) * travel, axis=1)
    reserve, cycles = _worn(ctx, limit, depth)
    softer = "ball" if ball.kind == "polymer" and socket.kind != "polymer" else "socket"
    return _mode(
        ctx,
        item,
        "wear",
        "wear",
        f"{softer} wears past its limit",
        reserve,
        cycles,
        "Archard depth = k x sum of p x sliding distance, p = 6F/(pi d^2)",
        {"depth per cycle": (float(depth[0]), "um"), "wear limit": (float(limit[0]), "mm")},
        _wear_notes(item)
        + [
            "Takes the same spot to carry the peak all the way, which is the worst case.",
            "A part free to spin between two balls is taken not to spin.",
        ],
        [f"{item.joint}.d", f"{item.joint}.wear_limit", rate],
    )


def tilt(ctx: Context, joint: str) -> np.ndarray:
    """The angle between the z of the socket and of the ball's stem, rad, (T,)."""
    socket, ball = _frames(ctx, ctx.motion.peaks, joint)
    across = np.linalg.norm(np.cross(socket[:, :, 2], ball[:, :, 2]), axis=1)
    return np.arctan2(across, np.sum(socket[:, :, 2] * ball[:, :, 2], axis=1))


def ball_swing(ctx: Context, item: Interface):
    """How far the ball's stem tilts."""
    swing = ctx.dim(item, "swing", "how far the socket lets the stem tilt")
    most = float(tilt(ctx, item.joint).max())
    with np.errstate(divide="ignore"):
        reserve = swing / most if most > 1e-6 else np.full(len(swing), np.inf)
    return _mode(
        ctx,
        item,
        "swing",
        "overload",
        "stem hits the rim of the socket",
        reserve,
        overload_cycles(reserve),
        "Angle between the z axes of the joint's two frames, against the angle given",
        {"largest tilt": (most, "deg"), "allowed tilt": (float(swing[0]), "deg")},
        [],
        [f"{item.joint}.swing"],
    )


def ball_pull_out(ctx: Context, item: Interface):
    """Whether the ball is pulled out of its socket."""
    ctx = ctx.at_peaks()
    motion = ctx.motion
    socket = _frames(ctx, motion, item.joint)[0]
    # The reaction is the socket's force on the ball, in the joint's axes; holding it in is -z.
    axes = motion.joint_rot[item.joint]
    force = np.einsum("tij,ntj->nti", axes, motion.reaction[item.joint][:, :, :3])
    pull = np.maximum(-np.sum(force * socket[:, :, 2], axis=-1), 0).max(axis=1)
    if pull.max() <= NO_PULL:
        return None
    held = ctx.dim(item, "pull_out", "the force that pulls the ball out")
    with np.errstate(divide="ignore"):
        reserve = held / pull
    return _mode(
        ctx,
        item,
        "pull_out",
        "overload",
        "ball pulls out of its socket",
        reserve,
        overload_cycles(reserve),
        "Largest force out along the socket's z, against the pull-out force given",
        {"pull": (float(pull[0]), "N"), "holds": (float(held[0]), "N")},
        ["The socket opens along the joint's z. A force across it is not counted."],
        [f"{item.joint}.pull_out"],
    )


def ball_friction(ctx: Context, item: Interface):
    """Friction in the ball joint."""
    return NotAssessed(
        item.joint,
        "Friction and heat in a ball joint",
        "they are left out, so the motor's effort and the other loads are without them",
        (),
    )


BALL = [ball_pressure, ball_wear, ball_swing, ball_pull_out, ball_friction]
