"""Whether the mechanism can make its motion, and whether its output moves.

Both follow from the motion alone, so every sample gets the same answer.
"""

from __future__ import annotations

import math

import numpy as np

from ..results import Mode, NotAssessed, Suggestion
from ..solver import loose_joints, loose_parts, reach_asked
from .base import Context, overload_cycles

ARRIVED = 0.98  # of the travel wanted: nearer than that is what was asked for
SCARCELY = 0.05  # of the travel asked: less, and it only fits as drawn
AT_END = 0.005  # of the travel: a dead point found this near an end is at it


def check_motion(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    if ctx.motion.path is None and not ctx.motion.blocked:
        return  # loads made up by hand, with no motion behind them
    if ctx.motion.reach:
        _stuck(ctx, modes)
        return
    if not ctx.motion.blocked:
        _range(ctx, modes, missed)
    _output(ctx, modes, missed)


def _unit(joint) -> str:
    return "mm" if joint.kind == "prismatic" else "deg"


def _shown(joint, q: float) -> str:
    x = q * 1000 if joint.kind == "prismatic" else math.degrees(q)
    return f"{x:.4g} {_unit(joint)}"


def _mode(ctx, name, title, reserve, method, say="", **more) -> Mode:
    reserve = np.full(ctx.sampler.n, reserve)
    return Mode(
        f"motion.{name}",
        "motion",
        "mechanism",
        "works",
        title,
        reserve,
        overload_cycles(reserve),
        method,
        say=say,
        **more,
    )


def _range_mode(ctx, reserve, low, high, first, last, say="", at=None, fix="", limits=()):
    drive = ctx.mech.drive
    joint = ctx.mech.joints[drive.joint]
    unit = _unit(joint)
    ends = {"from": first, "to": last, "low": low, "high": high}
    return _mode(
        ctx,
        "range",
        "cannot make its motion",
        reserve,
        "travel the drive can be followed through / travel asked of it",
        say,
        figures={k: (float(v), unit) for k, v in ends.items()},
        at=None if at is None else (float(at), unit, joint.name),
        fixes=[Suggestion("drive.sweep", "replace", None, None, unit, fix)] if fix else [],
        limits=list(limits),
    )


def _stuck(ctx: Context, modes: list[Mode]) -> None:
    low, high, first, last = ctx.motion.reach
    joint = ctx.mech.joints[ctx.mech.drive.joint]
    reached = max(0.0, min(high, last) - max(low, first)) / (last - first)
    if reached < SCARCELY:
        at = (low + high) / 2
        say = f"as drawn it fits together only near {_shown(joint, at)}"
        fix = "change the lengths"
    else:
        at = high if high < last - 1e-6 else low
        say = f"the parts lock at {_shown(joint, at)}"
        fix = f"sweep within {_shown(joint, low)} to {_shown(joint, high)}, or change the lengths"
    modes.append(_range_mode(ctx, reached, low, high, first, last, say, at, fix))


def _range(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """The drive can be followed all the way. A limit or a dead point can still stop it."""
    motion, drive = ctx.motion, ctx.mech.drive
    joint = ctx.mech.joints[drive.joint]
    drawn = motion.drive[0] - drive.speed * motion.time[0]
    first, last = reach_asked(drive, drawn, round(motion.period / drive.period))
    ends = () if drive.mode == "continuous" else (first, last)
    stopped = [q for q in motion.dead if any(abs(q - e) <= AT_END * (last - first) for e in ends)]
    all_of_it = first, last, first, last
    if motion.beyond:
        name = next(iter(motion.beyond))
        say = f"{name} goes past its limit"
        fix = "sweep less far, or change the limit or the lengths"
        modes.append(_range_mode(ctx, 0.0, *all_of_it, say, fix=fix, limits=motion.beyond.values()))
    elif stopped:
        say = f"the parts lock at {_shown(joint, stopped[0])}"
        fix = "end the sweep short of it, or add a second crank a quarter turn on"
        modes.append(_range_mode(ctx, 0.0, *all_of_it, say, stopped[0], fix))
    elif motion.dead:
        past = " and ".join(dict.fromkeys(_shown(joint, q) for q in motion.dead))
        missed.append(
            NotAssessed(
                "motion",
                "can it make its motion",
                f"only its own speed carries it past {past}; whether that is enough is not "
                "worked out",
                works=True,
            )
        )
    else:
        modes.append(_within_play(ctx, _range_mode(ctx, np.inf, *all_of_it)))


def _within_play(ctx: Context, mode: Mode) -> Mode:
    """What to say where the motion only goes through by taking up play."""
    used = ctx.motion.path.link.used if ctx.motion.path else {}
    if not used:
        return mode
    size, play, joints = max(used.values(), key=lambda u: u[0] / u[1])
    names = ", ".join(joints)
    took = f"{float(f'{size * 1000:.2g}'):g} of the {float(f'{play * 1000:.2g}'):g} mm of play"
    mode.reserve = np.full(ctx.sampler.n, play / size)
    mode.say = f"the parts fit only by taking up {took} at {names}"
    mode.note = f"The parts do not quite fit: they take up {took} at {names}."
    mode.figures["play taken up"] = (float(size), "mm")
    mode.figures["play at the loop"] = (float(play), "mm")
    return mode


def _output(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    mech, motion, out = ctx.mech, ctx.motion, ctx.mech.output
    loose = loose_joints(motion.path)
    undriven = out is not None and out.joint in loose
    if motion.blocked or undriven:
        parts = getattr(motion.blocked, "parts", "")
        say = f"nothing drives {out.joint}" if undriven else f"nothing drives or holds {parts}"
        # A cam, or teeth that the load case does not mesh, would drive or hold them.
        cam = any(j.kind == "rides" for j in mech.joints.values())
        left_out = (
            cam
            or mech.unmeshed_gears()
            or any(n.startswith("gear mesh") and "left out" in n for n in motion.notes)
        )
        if left_out:
            why = str(motion.blocked) if motion.blocked else f"{say}, with gears left out"
            if cam:
                why = "cam contact is not worked out, so it is not known what drives or holds it"
            missed.append(
                NotAssessed(
                    "motion",
                    "does the output move",
                    why,
                    () if cam else ("[gear.NAME] with joint_a and joint_b",),
                    works=True,
                )
            )
        else:
            if not undriven:
                say += ", and loads act on it"
            modes.append(_output_mode(ctx, 0.0, say, "join it to a part that moves"))
        return
    if out is None:
        _no_output(ctx, modes, missed)
        return

    joint = mech.joints[out.joint]
    i = motion.path.link.index[out.joint]
    paths = [p for p in (motion.path, motion.path.ends) if p]
    moved = float(np.ptp(np.concatenate([p.cycle["coordinate"][:, i] for p in paths])))
    figures = {"travel": (moved, _unit(joint))}
    say, fix, reserve = "", "", np.inf
    if out.travel is None:
        if moved < 1e-6:
            say, fix, reserve = f"{out.joint} does not move", "join it to a part that moves", 0.0
    else:
        figures["wanted"] = (out.travel, _unit(joint))
        if moved / out.travel < ARRIVED:
            reserve = moved / out.travel
            unit = _unit(joint)
            got, wanted = (_shown(joint, q).removesuffix(f" {unit}") for q in (moved, out.travel))
            say = f"{out.joint} moves {float(got):.3g} of the {wanted} {unit} wanted"
            fix = "a longer crank or shorter rocker"
    modes.append(_output_mode(ctx, reserve, say, fix, figures))


def _output_mode(ctx, reserve, say="", fix="", figures=None) -> Mode:
    return _mode(
        ctx,
        "output",
        "output does not move",
        reserve,
        "travel of the output joint over one cycle / travel wanted",
        say,
        figures=figures or {},
        fixes=[Suggestion("output.joint", "replace", None, None, "", fix)] if fix else [],
    )


def _no_output(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """Without [output] it is only sure to move where every joint moves with the drive."""
    motion = ctx.motion
    free = loose_parts(motion.path)
    still = [
        name
        for name, spin in motion.spin.items()
        if ctx.mech.joints[name].kind not in ("fixed", "ball", "rides")
        and max(np.abs(spin).max(), np.abs(motion.slip[name]).max()) < 1e-9
    ]
    if free:
        why = f"nothing drives {', '.join(free)}"
    elif still:
        why = f"{', '.join(still)} never moves"
    else:
        # Which of them matters nobody said, so it is not called the output.
        modes.append(_output_mode(ctx, np.inf, "every joint moves; no output is named"))
        return
    missed.append(
        NotAssessed(
            "motion",
            "does the output move",
            f"say which joint is the output: {why}",
            ("[output] joint",),
            works=True,
        )
    )
