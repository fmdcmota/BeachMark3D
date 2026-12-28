"""Runs every check that applies to a mechanism, and records what nobody checked."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from .. import starts
from ..kinematics import LOCKED, screw_nuts, turn_tie
from ..model import GROUND
from ..results import MissingInput, Mode, NotAssessed
from .base import WARM_UP, Context, highest, peak_share
from .motion import check_motion
from .motor import check_motor


def _tables() -> dict:
    """Check functions by interface kind, member kind, "gear" and "contact"."""
    from .ball import BALL
    from .bearing import ROLLING_BEARING
    from .belt import BELT
    from .clutch import CLUTCH
    from .contact import CONTACT
    from .fastener import POWER_SCREW, PRESS_FIT, SCREW
    from .gear import GEAR
    from .member import LINK, SHAFT, SHAPE
    from .pin import PLAIN_PIN, SLIDER
    from .spring import SPRING
    from .worm import WORM

    return {
        "plain_pin": PLAIN_PIN,
        "slider": SLIDER,
        "ball_joint": BALL,
        "rolling_bearing": ROLLING_BEARING,
        "screw": SCREW,
        "power_screw": POWER_SCREW,
        "press_fit": PRESS_FIT,
        "link": LINK,
        "shaft": SHAFT,
        "shape": SHAPE,
        "gear": GEAR,
        "worm": WORM,
        "belt": BELT,
        "contact": CONTACT,
        "spring": SPRING,
        "clutch": CLUTCH,
    }


# Interfaces whose checks rest on the load that the joint carries.
BEARINGS = ("plain_pin", "rolling_bearing", "slider", "press_fit", "ball_joint")


TORQUE_MODES = ("drive.stall", "drive.start", "drive.heat")
# A force or moment below this, N or N m, is rounding.
NO_LOAD = 1e-6
# A result with something missing is still shown if it fails in more samples than this.
FAILS_ANYWAY = 0.05


def run_checks(
    ctx: Context, leave_out: bool = True, tell=lambda done: None
) -> tuple[list[Mode], list[NotAssessed]]:
    """Every failure mode, and what was not assessed.

    A result that passes although something was missing from it is left out, and listed as
    not assessed. `leave_out=False` keeps it, to compare one size with another.
    """
    mech, tables = ctx.mech, _tables()
    modes: list[Mode] = []
    missed: list[NotAssessed] = []
    check_motion(ctx, modes, missed)
    if ctx.motion.blocked:  # there are no loads to check anything with
        return modes, missed

    items = [
        (i.joint, i.kind, i)
        for i in mech.interfaces.values()
        # The solver finds no load at a cam contact; that joint is listed below instead.
        if getattr(mech.joints.get(i.joint), "kind", "") != "rides"
    ]
    items += [
        (g.name, "worm" if "worm_diameter" in g.dims else "gear", g) for g in mech.gears.values()
    ]
    items += [(b.name, "belt", b) for b in mech.belts.values()]
    items += [(c.name, "contact", c) for c in mech.contacts.values()]
    items += [(s.name, "spring", s) for s in mech.springs.values()]
    items += [(n, "clutch", c) for n, c in mech.clutches.items() if n in mech.joints]
    items += [(m.body, m.kind, m) for m in mech.members.values()]
    for i, (where, kind, item) in enumerate(items):
        tell(i / len(items))
        if kind not in tables:
            missed.append(NotAssessed(where, f"{kind} checks", f"there is no check for a {kind}"))
            continue
        for check in tables[kind]:
            try:
                found = check(ctx, item)
            except MissingInput as e:
                title = (check.__doc__ or check.__name__).strip().splitlines()[0].rstrip(".")
                holds = check.__name__ == "screw_backdrive"
                found = NotAssessed(where, title, e.reason, tuple(e.needs), works=holds)
            if isinstance(found, Mode):
                modes.append(found)
            elif found is not None:
                missed.append(found)

    check_motor(ctx, modes, missed)
    _screws_held(ctx, missed)
    _unsized(ctx, missed)
    _chained_nuts(ctx, modes)
    _pulls(ctx, modes, missed)
    _unsure(ctx, modes, missed)
    _silent(ctx, modes, missed)
    _unchecked(mech, missed)
    # After the doubts about loads, which geometry does not rest on.
    _geometry(ctx, modes, missed)

    _cooling(ctx, modes)
    starts.noted(ctx, modes)
    for mode in modes:
        det = ctx.motion.determinate.get(mode.where)
        if det and det.matters and mode.kind != "works":
            mode.limits.append(
                "The load on this joint is not fixed by equilibrium alone. It moves by "
                f"{det.moves} with how stiff the joints are, which was varied between samples."
            )
    if leave_out:
        modes = _without_false_passes(modes, missed)
    return modes, _merge(missed)


def _cooling(ctx: Context, modes: list[Mode]) -> None:
    """Where it rests between runs, say what each heat result takes for granted."""
    duty = ctx.mech.duty
    if not duty or not duty.rests_for:
        return
    for mode in modes:
        if mode.kind != "heat":
            continue
        mode.limits.append(
            "Takes it to cool as fast as it warms. A joint or motor that cools more slowly, as "
            "in a closed housing, gets hotter than this."
        )
        motor = mode.where == "drive"
        # The motor's reserve goes with its current, so it is the root of the share of the rise.
        tau = ctx.mech.drive.warm_up.nominal if motor else WARM_UP / 3
        f = peak_share if motor else highest
        share = float(mode.reserve[0]) ** (2 if motor else 1) * f(duty, tau)
        if len({bool(share < f(duty, tau * times)) for times in (0.5, 1, 2)}) > 1:
            mode.limits.append("This rests on how fast the joint cools.")


def _geometry(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """Whether the teeth mesh and the joints can move, which needs no loads."""
    from .gear import mesh_check
    from .pin import fit
    from .worm import mesh_check as worm_mesh

    items = [
        (g.name, worm_mesh if "worm_diameter" in g.dims else mesh_check, g)
        for g in ctx.mech.gears.values()
    ]
    items += [
        (i.joint, fit, i)
        for i in ctx.mech.interfaces.values()
        if i.kind in ("plain_pin", "slider")
        and i.joint in ctx.mech.joints
        and ctx.mech.joints[i.joint].kind != "rides"
    ]
    loose = []  # joints with no clearance to go by
    for where, check, item in items:
        try:
            modes.append(check(ctx, item))
        except MissingInput as e:
            if check is fit and e.needs == [f"{where}.clearance"]:
                loose.append(where)
                continue
            title = check.__doc__.strip().rstrip(".")
            missed.append(NotAssessed(where, title, e.reason, tuple(e.needs), works=True))
    if loose:
        missed.append(
            NotAssessed(
                "moving joints",
                "whether they can turn or slide freely",
                f"no clearance is given for {_names(loose)}. Give it to have this looked at",
                tuple(f"{name}.clearance" for name in loose),
                names=tuple(loose),
                works=True,
                minor=True,
            )
        )


def _without_false_passes(modes: list[Mode], missed: list[NotAssessed]) -> list[Mode]:
    kept = []
    for mode in modes:
        if mode.partial is None:
            kept.append(mode)
        elif np.mean(mode.reserve < 1) <= FAILS_ANYWAY:
            missed.append(replace(mode.partial, works=mode.kind == "works"))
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
                "without the sizes, so results here that pass are left out. A [belt.NAME] "
                "table gives them for a belt or chain",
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
        if mode.id in TORQUE_MODES and stall:
            mode.partial = NotAssessed(
                "drive",
                mode.title,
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
        gap = NotAssessed(where, title, reason, loads_missing=True, works=where == "drive")
        # A joint with nothing to check at it is listed already, if a link ends there or not.
        if (
            where in mech.interfaces
            or where in mech.gears
            or where in mech.belts
            or where == "drive"
        ):
            missed.append(gap)
        for mode in modes:
            member = mech.members.get(mode.where)
            # Speed and travel are known from the motion alone.
            if mode.where == where and mode.id not in ("drive.speed", "drive.travel"):
                mode.partial = gap
            elif member and where in (member.start, member.end):
                mode.partial = replace(gap, where=mode.where)


def _merge(entries: list[NotAssessed]) -> list[NotAssessed]:
    out: dict[tuple, NotAssessed] = {}
    for e in entries:
        # Entries that need nothing are different gaps even at one place.
        key = (e.where, e.needs or (e.title, e.reason), e.cond)
        old = out.get(key)
        if old is None:
            out[key] = e
        else:
            title = old.title
            if e.title not in title.split("; "):
                title = f"{title}; {e.title}"
            works, minor = old.works or e.works, old.minor and e.minor
            out[key] = replace(old, title=title, works=works, minor=minor)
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


def _unsized(ctx: Context, missed: list[NotAssessed]) -> None:
    """A guide without a size that decides whether it moves is not passed."""
    for u in ctx.motion.unsized:
        said = []
        if u.locks:
            said.append(f"under {u.locks * 1000:.3g} mm it locks")
        if u.stalls and (not u.locks or u.stalls > 1.02 * u.locks):
            said.append(f"under {u.stalls * 1000:.3g} mm the motor cannot drive it")
        key, why = f"{u.joint}.{u.key}", " and ".join(said)
        if u.key == "length":
            title = "friction from the tilt of the guide"
        else:
            title = "friction from the twist about the slide"
            why = f"with up to {u.twist:.3g} N m of twist about the slide, {why}"
        reason = f"give {key}, as {why}"
        # Ahead of the other gaps, as the verdict gives the first one as its reason.
        missed.insert(0, NotAssessed(u.joint, title, reason, (key,), works=True))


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


def _names(names: list[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _unchecked(mech, missed: list[NotAssessed]) -> None:
    fixed = []
    for name, joint in mech.joints.items():
        if joint.kind == "rides":
            why = "cam contact is not worked out, so neither is any load it puts on the parts"
            missed.append(NotAssessed(name, "cam contact", why, works=True))
        elif name in mech.interfaces or joint.kind == "clutch":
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
            found = NotAssessed(gap.where, "part of the design not used", reason)
            if gap.reason.startswith("the option 'limit'"):
                # A limit that was not read cannot be passed.
                said = gap.reason.partition(": ")[2]
                reason = (
                    f"the limit at {gap.where} could not be read, so whether the motion goes past "
                    f"it is not known. Give it as low..high: {said}"
                )
                found = NotAssessed(gap.where, "the stop at its limit", reason, works=True)
            missed.append(found)
