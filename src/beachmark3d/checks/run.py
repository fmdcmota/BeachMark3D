"""Runs every check that applies to a mechanism, and records what nobody checked."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..kinematics import LOCKED, nut_lead, screw_nuts, thread_problem, turn_tie
from ..model import GROUND
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from ..units import parse_unit
from .base import Context, overload_cycles
from .gear import tooth_friction


def _tables() -> dict:
    """Check functions by interface kind, member kind, "gear" and "contact"."""
    from .bearing import ROLLING_BEARING
    from .contact import CONTACT
    from .fastener import POWER_SCREW, PRESS_FIT, SCREW
    from .gear import GEAR
    from .member import LINK, SHAFT
    from .pin import PLAIN_PIN, SLIDER

    return {
        "plain_pin": PLAIN_PIN,
        "slider": SLIDER,
        "rolling_bearing": ROLLING_BEARING,
        "screw": SCREW,
        "power_screw": POWER_SCREW,
        "press_fit": PRESS_FIT,
        "link": LINK,
        "shaft": SHAFT,
        "gear": GEAR,
        "contact": CONTACT,
    }


# Interfaces whose checks rest on the load that the joint carries.
BEARINGS = ("plain_pin", "rolling_bearing", "slider", "press_fit")


# A force or moment below this, N or N m, is rounding.
NO_LOAD = 1e-6
# A result with something missing is still shown if it fails in more samples than this.
FAILS_ANYWAY = 0.05


def run_checks(ctx: Context, leave_out: bool = True) -> tuple[list[Mode], list[NotAssessed]]:
    """Every failure mode, and what was not assessed.

    A result that passes although something was missing from it is left out, and listed as
    not assessed. `leave_out=False` keeps it, to compare one size with another.
    """
    mech, tables = ctx.mech, _tables()
    modes: list[Mode] = []
    missed: list[NotAssessed] = []

    items = [
        (i.joint, i.kind, i)
        for i in mech.interfaces.values()
        # The solver finds no load at a cam contact; that joint is listed below instead.
        if getattr(mech.joints.get(i.joint), "kind", "") != "rides"
    ]
    items += [(g.name, "gear", g) for g in mech.gears.values()]
    items += [(c.name, "contact", c) for c in mech.contacts.values()]
    items += [(m.body, m.kind, m) for m in mech.members.values()]
    for where, kind, item in items:
        if kind not in tables:
            missed.append(NotAssessed(where, f"{kind} checks", f"there is no check for a {kind}"))
            continue
        for check in tables[kind]:
            try:
                found = check(ctx, item)
            except MissingInput as e:
                title = (check.__doc__ or check.__name__).strip().splitlines()[0].rstrip(".")
                found = NotAssessed(where, title, e.reason, tuple(e.needs))
            if isinstance(found, Mode):
                modes.append(found)
            elif found is not None:
                missed.append(found)

    _drive(ctx, modes, missed)
    _screws_held(ctx, missed)
    _chained_nuts(ctx, modes)
    _pulls(ctx, modes, missed)
    _unsure(ctx, modes, missed)
    _silent(ctx, modes, missed)
    _unchecked(mech, missed)

    for mode in modes:
        det = ctx.motion.determinate.get(mode.where)
        if det and det.matters:
            mode.limits.append(
                "The load on this joint is not fixed by equilibrium alone. It moves by "
                f"{det.moves} with how stiff the joints are, which was varied between samples."
            )
    if leave_out:
        modes = _without_false_passes(modes, missed)
    return modes, _merge(missed)


def _without_false_passes(modes: list[Mode], missed: list[NotAssessed]) -> list[Mode]:
    kept = []
    for mode in modes:
        if mode.partial is None:
            kept.append(mode)
        elif np.mean(mode.reserve < 1) <= FAILS_ANYWAY:
            missed.append(mode.partial)
        else:
            mode.limits.append(f"{mode.partial.reason}.")
            kept.append(mode)
    return kept


def _pulls(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """A belt, chain or rack pulls on the bearings at both ends, and by how much is unknown."""
    mech = ctx.mech
    bearings = {n for n, i in mech.interfaces.items() if i.kind in BEARINGS}
    stall = []
    for pull in ctx.motion.pulls:
        what = "rack or drum" if pull.rack else "belt or chain"
        for side in pull.sides:
            if any(
                load.pull_of == pull.follower and load.body in side.bodies for load in mech.loads
            ):
                continue
            gap = NotAssessed(
                side.joint,
                f"the force of the {what}",
                f"{pull.follower} follows {pull.leader}, as over a {what}, and the force that "
                "carries the drive between them is not in the loads. It cannot be worked out "
                "without the sizes, so results here that pass are left out",
                (
                    f"a [[load]] with that force on {side.bodies[0]}, "
                    f'with pull_of = "{pull.follower}"',
                ),
                loads_missing=True,
            )
            sized = [j for j in side.joints if j in bearings]
            missed.extend(replace(gap, where=j) for j in sized or [side.joint])
            stall += gap.needs if sized else ()
            for mode in modes:
                if mode.where in sized or mode.where in side.bodies and mode.where in mech.members:
                    mode.partial = replace(gap, where=mode.where)
    for mode in modes:
        if mode.id == "drive.stall" and stall:
            mode.partial = NotAssessed(
                "drive",
                "motor stalls",
                "a belt or rack force that is not in the loads also adds friction in the "
                "bearings, so the motor needs more than was found",
                tuple(dict.fromkeys(stall)),
            )


def _unsure(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """A load that statics or the steps cannot give is not one to pass a part on."""
    mech = ctx.mech
    for where, reason in ctx.motion.beyond.items():
        missed.append(NotAssessed(where, "the stop at its limit", reason, loads_missing=True))
    for where, (title, reason) in ctx.motion.unsure.items():
        gap = NotAssessed(where, title, reason, loads_missing=True)
        # A joint with nothing to check at it is listed already, if a link ends there or not.
        if where in mech.interfaces or where in mech.gears or where == "drive":
            missed.append(gap)
        for mode in modes:
            member = mech.members.get(mode.where)
            if mode.where == where:
                mode.partial = gap
            elif member and where in (member.start, member.end):
                mode.partial = replace(gap, where=mode.where)


def _merge(entries: list[NotAssessed]) -> list[NotAssessed]:
    out: dict[tuple, NotAssessed] = {}
    for e in entries:
        # Entries that need nothing are different gaps even at one place.
        key = (e.where, e.needs or (e.title, e.reason))
        old = out.get(key)
        if old is None:
            out[key] = e
        elif e.title not in old.title.split("; "):
            out[key] = replace(old, title=f"{old.title}; {e.title}")
    return list(out.values())


def _silent(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """A safety net: do not pass a joint that carries nothing although something should load it.

    Something should if a torque or drive force passes through it, or a load is typed on the
    part that moves on it. A joint with neither may well be unloaded.
    """
    mech = ctx.mech
    known = {e.where for e in missed if e.loads_missing}
    # Two nuts that push against each other do leave their screw's bearing unloaded.
    screws = {tie[0] for name in mech.joints if (tie := turn_tie(mech, name))}
    for name, item in mech.interfaces.items():
        joint, reaction = mech.joints.get(name), ctx.motion.peaks.reaction.get(name)
        if item.kind not in BEARINGS or reaction is None or name in known | screws:
            continue
        translate, rotate = LOCKED[joint.kind]
        held = [*translate, *(3 + axis for axis in rotate)]
        free = [i for i in range(6) if i not in held]
        if np.abs(reaction[0][:, held]).max(initial=0) > NO_LOAD:
            continue
        moving = joint.parent if joint.child == GROUND else joint.child
        carried = {moving, *mech.fixed_to(moving)}
        if np.abs(reaction[0][:, free]).max(initial=0) > NO_LOAD:
            why = "a torque or a drive force passes through it"
        elif any(load.body in carried and load.size.nominal for load in mech.loads):
            why = f"there is a load on {moving}"
        else:
            continue
        gap = NotAssessed(
            name,
            "a joint that carries no load",
            f"{name} carries no force at any time, although {why}, so results here that pass "
            "are left out. A force at a radius, or from a belt, gear or cord, has to be typed "
            "as a [[load]]",
            ("a [[load]] with the force that reaches this joint",),
            loads_missing=True,
        )
        missed.append(gap)
        for mode in modes:
            if mode.where == name:
                mode.partial = gap


def _chained_nuts(ctx: Context, modes: list[Mode]) -> None:
    """Say which nuts were taken as such although they follow another nut, not the screw."""
    for name, item in ctx.mech.interfaces.items():
        if item.kind != "power_screw" or name not in ctx.mech.joints:
            continue
        for nut in screw_nuts(ctx.mech, name):
            tie = turn_tie(ctx.mech, nut)
            if not tie or not tie[2]:
                continue
            note = (
                f"{nut} follows {ctx.mech.joints[nut].follows} along the screw, so it is taken "
                "as a nut on the thread too. If a bar ties the two instead, the load of both "
                "is on the one nut, and more than shown."
            )
            for mode in modes:
                if mode.where == name:
                    mode.limits.append(note)


def _screws_held(ctx: Context, missed: list[NotAssessed]) -> None:
    """Say where the thrust of a screw goes into something that is not checked."""
    mech, motion, title = ctx.mech, ctx.motion.peaks, "what holds the screw along its axis"
    for name, item in mech.interfaces.items():
        joint = mech.joints.get(name)
        if item.kind != "power_screw" or joint is None or joint.kind == "prismatic":
            continue
        reaction = motion.reaction.get(name)
        thrust = 0.0 if reaction is None else np.abs(reaction[0, :, 2]).max()
        if thrust > 0.1 and joint.lead is None:
            missed.append(
                NotAssessed(
                    name,
                    title,
                    f"up to {thrust:.3g} N of thrust is taken along the screw at this joint. "
                    f"[joint.{name}] describes the thread, so the bearing or collar that takes "
                    "the thrust is not checked",
                )
            )
    for turn, nut in motion.unheld:
        force = motion.thread_force.get(nut)
        if force is None:
            force = motion.reaction[nut][..., 2]
        thrust = np.abs(force[0]).max()
        if thrust > 0.1:
            missed.append(
                NotAssessed(
                    turn,
                    title,
                    f"no revolute joint is seen to hold the screw against the {thrust:.3g} N of "
                    f"the nut on {nut}, so this thrust is in no joint's load",
                )
            )


def _round_up(x: float) -> float:
    """Two significant figures, never rounded down."""
    step = 10 ** (np.floor(np.log10(x)) - 1)
    return float(f"{np.ceil(x / step - 1e-9) * step:.12g}")


def _tooth_friction(ctx: Context, linear: bool):
    """Drive effort spent on friction between gear teeth, which the solver leaves out."""
    motion, extra, limits, keys = ctx.motion, 0.0, [], []
    rate = np.abs((motion.slip if linear else motion.spin)[ctx.mech.drive.joint])
    for mesh in ctx.mech.gears.values():
        try:
            lost, key = tooth_friction(ctx, mesh)
        except MissingInput as e:
            limits.append(f"Friction between the teeth of {mesh.name} is left out: {e.reason}.")
            continue
        extra = extra + lost / np.maximum(rate, 1e-9 + 1e-3 * rate.max())
        keys.append(key)
    if keys:
        share = float(np.max(extra[0]))
        unit = "N" if linear else "N*m"
        limits.append(
            f"Includes {share:.2g} {unit} for friction between dry gear teeth, added after the "
            "loads were found."
        )
    return extra, limits, keys


def _threads_left_out(ctx: Context) -> list[str]:
    """Screws whose thread friction the solver could not work out, for want of their pitch."""
    out = []
    for name, item in ctx.mech.interfaces.items():
        if item.kind != "power_screw" or "d" not in item.dims:
            continue
        given = item.dims.get("pitch")
        for nut in screw_nuts(ctx.mech, name) or [name]:
            _, lead = nut_lead(ctx.mech, name, item, nut)
            sizes = (np.array([v.nominal]) if v else None for v in (item.dims["d"], lead, given))
            if lead and thread_problem(*sizes) and name not in out:
                out.append(name)
    return out


def _drive(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    mech, motion, drive = ctx.mech, ctx.motion, ctx.mech.drive
    joint = mech.joints.get(drive.joint) if drive else None
    linear = joint is not None and joint.kind == "prismatic"
    peaks = motion.peaks
    jammed = peaks.jammed.any(axis=1)
    limit_name = "drive.motor_force" if linear else "drive.motor_torque"
    frictions = [k for k in ctx.sampler.records if k.endswith(".friction")]

    loose = _threads_left_out(ctx)
    if loose and drive and drive.effort:
        missed.append(
            NotAssessed(
                "drive",
                "motor stalls",
                f"the friction in the thread of {_names(loose)} is not known without the pitch, "
                "so the motor needs more than was found",
                tuple(f"{name}.pitch" for name in loose),
            )
        )
    elif drive is None or drive.effort is None:
        missed.append(
            NotAssessed(
                "drive",
                "motor stalls",
                "the torque or force the motor can give is not given",
                (limit_name,),
            )
        )
    else:
        have = ctx.sampler.draw("drive.effort", drive.effort)
        lost, limits, rubbed = _tooth_friction(ctx, linear)
        if rubbed:
            lost = lost[:, motion.beside]
        effort = np.where(peaks.jammed, 0.0, np.abs(peaks.effort) + lost)
        peak = effort.max(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            # A jam is its own failure, so it is not counted as a stall as well.
            reserve = np.where(jammed | (peak == 0), np.inf, have / peak)
        unit = drive.effort.unit or ("N" if linear else "N*m")
        fixes = []
        # A bigger motor does not free a jam, so none is suggested for one.
        if not jammed[0] and reserve[0] < 1.5:
            scale = parse_unit(unit)[0]
            fixes.append(
                Suggestion(
                    limit_name,
                    "increase",
                    float(have[0] / scale),
                    _round_up(1.5 * peak[0] / scale),
                    unit,
                    "gives the motor 1.5 times the peak demand",
                )
            )
        modes.append(
            Mode(
                "drive.stall",
                "drive",
                "motor",
                "function",
                "motor stalls",
                reserve,
                overload_cycles(reserve),
                "available motor effort / peak effort over one cycle (solver)",
                figures={"peak demand": (float(peak[0]), unit), "available": (have[0], unit)},
                limits=limits,
                inputs=["drive.effort", *dict.fromkeys(frictions + rubbed)],
                fixes=fixes,
            )
        )

    if peaks.jammed.any():
        reserve = np.where(jammed, 0.0, np.inf)
        # The nominal case if it jams, otherwise the first sample that does.
        sample = int(np.argmax(jammed))
        step = int(np.argmax(peaks.jammed[sample]))
        modes.append(
            Mode(
                "drive.jam",
                "drive",
                "mechanism",
                "function",
                "friction locks the mechanism",
                reserve,
                overload_cycles(reserve),
                "solver: no finite drive effort balances the friction forces",
                figures={
                    "first jammed position": (float(peaks.drive[step]), "mm" if linear else "deg")
                },
                inputs=frictions,
                fixes=[
                    Suggestion(
                        "friction",
                        "decrease",
                        None,
                        None,
                        "",
                        "lubricate or change materials, or lengthen the sliding guides",
                    )
                ],
            )
        )


def _names(names: list[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _unchecked(mech, missed: list[NotAssessed]) -> None:
    fixed = []
    for name, joint in mech.joints.items():
        if joint.kind == "rides":
            missed.append(
                NotAssessed(name, "cam contact", "the load on a cam contact cannot be worked out")
            )
        elif name in mech.interfaces:
            continue
        elif joint.kind == "fixed":
            if GROUND not in (joint.parent, joint.child):  # how it is mounted is not design
                fixed.append(name)
        else:
            missed.append(
                NotAssessed(
                    name,
                    "moving joint",
                    "what the parts touch with at this joint is not given",
                    (f"[joint.{name}] with its type and sizes",),
                )
            )
    if fixed:
        missed.append(
            NotAssessed(
                "fixed joints",
                "strength of fixed joints",
                f"no screw or press fit is given for {_names(fixed)}",
                names=tuple(fixed),
            )
        )

    toothed = mech.unmeshed_gears()
    if toothed:
        missed.append(
            NotAssessed(
                "gears",
                "gear teeth",
                f"{_names(toothed)} have gear teeth, but the load case does not say which gears "
                "run together, so tooth loads are left out",
                ("[gear.NAME] with joint_a and joint_b",),
            )
        )

    held = []
    for iface in mech.interfaces.values():
        joint = mech.joints.get(iface.joint)
        if joint and iface.kind in ("screw", "press_fit"):
            held.append({joint.parent, joint.child})
    for kind, a, b in mech.fits:
        if {a, b} not in held:
            missed.append(
                NotAssessed(
                    f"{a} / {b}",
                    f"{kind} fit",
                    f"the {kind} fit between {a} and {b} has no sizes to check",
                    names=(a, b),
                )
            )

    bare = [name for name in mech.bodies if name != GROUND and name not in mech.members]
    if bare:
        missed.append(
            NotAssessed(
                "bodies",
                "strength of the parts themselves",
                f"no sizes to check are given for {_names(bare)}",
                names=tuple(bare),
            )
        )

    for gap in mech.gaps:
        if gap.where in mech.joints or gap.where in mech.bodies:
            reason = f"{gap.reason}; {gap.effect}" if gap.effect else gap.reason
            missed.append(NotAssessed(gap.where, "part of the design not used", reason))
