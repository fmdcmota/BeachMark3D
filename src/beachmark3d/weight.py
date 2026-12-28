"""Whether a weight that was not given could change what the motor must do.

A part whose mass or centre of mass is missing carries no weight, or the wrong one, in the
loads. Where its drawn shape says roughly what it weighs, the loads are found once more with
it, only to see whether it matters. Nothing is filled in: the answer says what to give.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np

from .model import GROUND, Body, Mechanism, Origin, Value
from .partdown.inside import extent, inside
from .results import Mode, NotAssessed
from .sampling import Sampler

SMALL = 0.1  # share of what the loads ask that a weight may add or take and stay small
SPARE = 0.05  # and of what the motor gives
_CELLS = 40  # each way, to measure a drawn shape
_MOTOR = ("drive.stall", "drive.start", "drive.heat", "drive.gearbox", "drive.jam")


def unweighed(
    ctx, modes: list[Mode], missed: list[NotAssessed], shapes: Callable[[], Mechanism] | None
) -> None:
    """Add a gap, ahead of the others, where a missing weight could decide whether it works."""
    from .solver import SolveError, solve

    mech, motion = ctx.mech, ctx.motion
    if motion.blocked or mech.drive is None:
        return
    moving = [n for n in mech.bodies if n != GROUND and _moves(motion, n)]
    bare = [n for n in moving if mech.bodies[n].mass is None]
    off = [n for n in moving if mech.bodies[n].mass is not None and mech.bodies[n].com is None]
    if not bare and not off:
        return
    drawn = shapes() if shapes else None
    bodies, found, unknown = dict(mech.bodies), {}, []
    for name in bare + off:
        body = mech.bodies[name]
        shape = drawn.bodies[name].shape if drawn and name in drawn.bodies else None
        measured = _measure(shape) if shape else None
        density = _density(ctx, body)
        if measured is None or (body.mass is None and density is None):
            unknown.append(name)
            continue
        volume, centre = measured
        mass = body.mass or Value(volume * density, "g", Origin.GEOMETRY, "the drawn shape")
        com = body.com if body.com is not None else centre
        bodies[name] = replace(body, mass=mass, com=com)
        found[name] = mass.nominal
    if found:
        try:
            trial = replace(mech, bodies=bodies)
            steps = len(motion.time)
            then = solve(trial, Sampler(0), ctx.library, steps, motion.path, compare=False)
        except SolveError:
            then = None
        if then is not None and not _differs(mech, motion, then):
            found = {}
    if not found and not unknown:
        return
    names = unknown + sorted(found, key=found.get, reverse=True)
    only_where = all(n in off for n in names)
    what = "where the weight of" if only_where else "the weight of"
    said = " and ".join(names) if len(names) < 4 else f"{len(names)} parts ({', '.join(names[:3])}"
    said += ")" if len(names) >= 4 else ""
    reason = f"{what} {said} {'acts ' if only_where else ''}is not known"
    if found:
        each = ", ".join(f"{n} {found[n] * 1000:.3g} g" for n in names if n in found)
        reason += (
            f". It would change what the motor must give: as drawn and in its material, {each}"
        )
    if unknown:
        reason += (
            f". The design gives no size or material to work it out from for {', '.join(unknown)}"
        )
    needs = tuple(f"part.{n}.{'com' if n in off else 'mass'}" for n in names)
    # Ahead of the others, but for a guide of unknown size: that one says where it locks.
    guides = {(u.joint, (f"{u.joint}.{u.key}",)) for u in motion.unsized}
    first = next((i for i, m in enumerate(missed) if (m.where, m.needs) not in guides), len(missed))
    missed.insert(
        first,
        NotAssessed(
            "weight", "the weight of the moving parts", reason, needs, tuple(names), works=True
        ),
    )
    for mode in modes:
        if mode.id in _MOTOR:
            mode.limits.append(f"The weight of {', '.join(names)} is not in this figure.")


def _moves(motion, name: str) -> bool:
    return any(np.ptp(x[name], axis=0).max() > 1e-9 for x in (motion.pos, motion.rot))


def _density(ctx, body: Body) -> float | None:
    value = body.params.get("density")
    if value is None and body.material:
        material = ctx.library.get(body.material)
        value = material.props.get("density") if material else None
    return None if value is None else value.nominal


def _measure(tree: dict) -> tuple[float, np.ndarray] | None:
    """The volume (m3) and the middle of it (m) of a drawn shape, near enough to weigh it."""
    ends = [extent(tree, np.zeros(3), axis) for axis in np.eye(3)]
    size = np.array([high - low for low, high in ends])
    if not (size > 0).all():
        return None
    along = [low + (np.arange(_CELLS) + 0.5) * (high - low) / _CELLS for low, high in ends]
    points = np.stack(np.meshgrid(*along, indexing="ij"), -1).reshape(-1, 3)
    solid = inside(tree, points)
    if solid is None or not solid.any():
        return None
    return float(size.prod() * solid.mean() * 1e-9), points[solid].mean(axis=0) * 1e-3


def _differs(mech: Mechanism, motion, then) -> bool:
    """Whether what the motor must give, or where it locks, changes by more than a little."""

    def need(m) -> float:
        most = 0.0
        for at in (m.peaks, m.start, m.holds):
            if at is not None:
                effort = np.abs(at.effort[0][~at.jammed[0]])
                most = max(most, float(effort.max(initial=0)))
        return most

    def locks(m) -> bool:
        return any(at is not None and at.jammed[0].any() for at in (m.peaks, m.start))

    was, now = need(motion), need(then)
    have = mech.drive.effort.nominal if mech.drive.effort else 0.0
    return locks(motion) != locks(then) or abs(now - was) > max(SMALL * was, SPARE * have)
