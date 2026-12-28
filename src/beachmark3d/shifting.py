"""Clutches, brakes, one-way clutches and the gears that a box is shifted into.

A load case names the clutches of a machine ([clutch.NAME]), what each gear engages ([shift])
and the gear a test runs in ([drive] gear). An engaged clutch is a joint that holds the turn
of `b` to that of `a` and nothing else, so it carries a torque. A free one is not there.
"""

from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np

from . import units
from .model import GROUND, Clutch, Frame, Joint, Mechanism

KINDS = ("friction", "one_way")
WAYS = ("with_input", "against_input")
_NUMBER, _LENGTH = units.NONE, units.LENGTH
_PRESSURE = units.parse_unit("Pa")[1]
SIZES = {
    "friction": {
        "surfaces": (_NUMBER, "+", "pairs of faces that rub"),
        "od": (_LENGTH, "+", "outside diameter of the lining"),
        "id": (_LENGTH, "+", "inside diameter of the lining"),
        "friction": (_NUMBER, "+", "friction of the lining at rest"),
        "force": (units.FORCE, "+", "force that clamps the plates"),
        "pressure_limit": (_PRESSURE, "+", "largest pressure the lining takes"),
    },
    "one_way": {"rating": (units.TORQUE, "+", "torque the one-way clutch is rated for")},
}


def read(r, data: dict) -> tuple[dict[str, Clutch], dict[str, list[str]], str]:
    """The clutches and gears of a load case, and the gear it is to be tested in."""
    mech = r.mech
    clutches = {}
    for name, raw in r.table(data.get("clutch", {}), "[clutch]").items():
        where = f"[clutch.{name}]"
        t = r.table(raw, where)
        kind = t.get("type", "friction")
        if kind not in KINDS:
            r.error(f"{where}.type", 'write "friction" or "one_way"')
            continue
        r.keys(
            t, ("a", "b", "type", *SIZES[kind], *(["stops"] if kind == "one_way" else [])), where
        )
        ends = []
        for side in ("a", "b"):
            body = r.text(t, side, where)
            if body is None:
                r.error(where, f"{side} is missing: which part is on that side?")
            elif body == GROUND or r.known(body, mech.bodies, f"{where}.{side}", "part"):
                ends.append(body)
        dims = {}
        for key, (dim, sign, _) in SIZES[kind].items():
            if key in t:
                value = r.value(t[key], f"{where}.{key}", dim, sign)
                if value:
                    dims[key] = value
        if "od" in dims and "id" in dims and dims["id"].nominal >= dims["od"].nominal:
            r.error(f"{where}.id", "must be smaller than od")
        stops = t.get("stops", "")
        if kind == "one_way" and stops not in WAYS:
            r.error(
                f"{where}.stops",
                'say which way b cannot turn: "with_input" or "against_input"',
            )
        if name in mech.joints:
            r.error(where, "a joint has this name already: give the clutch its own")
        if len(ends) == 2:
            a, b = ends
            if a == b or b in mech.fixed_to(a):
                r.error(where, f"{a} and {b} are one piece, so there is nothing to engage")
            elif _axis(mech, a, b) is None:
                r.error(where, f"{a} and {b} do not turn about one axis")
            else:
                clutches[name] = Clutch(name, a, b, kind, dims, stops, f"load case {where}")

    shifts = {}
    table = r.table(data.get("shift", {}), "[shift]")
    names = data.get("clutch") if isinstance(data.get("clutch"), dict) else {}
    for gear, held in table.items():
        where = f"[shift].{gear}"
        if not isinstance(held, list) or not all(isinstance(x, str) for x in held):
            r.error(where, 'list what is engaged, such as ["forward", "low"]')
        elif not held:
            r.error(where, "nothing is engaged, so nothing would drive the output")
        elif all(r.known(x, names, where, "clutch") for x in held):
            shifts[gear] = list(dict.fromkeys(held))
    drive = data.get("drive") if isinstance(data.get("drive"), dict) else {}
    engaged = drive.get("gear", "")
    if names and not table:
        r.error("[shift]", "is missing: say what is engaged in each gear")
    elif table and not engaged:
        r.error("[drive]", f'say which gear the test runs in, such as gear = "{next(iter(table))}"')
    elif engaged and not table:
        r.error("[drive].gear", "there is no [shift] table that says what a gear engages")
    elif engaged:
        r.known(engaged, table, "[drive].gear", "gear")
    return clutches, shifts, engaged if engaged in shifts else ""


def loads_in_gear(r, data: dict):
    """The [[load]] entries that act in the gear under test. A load may name one gear or a
    list of them; without that it acts in every gear."""
    loads = data.get("load", [])
    if not isinstance(loads, list):
        return loads
    drive = data.get("drive") if isinstance(data.get("drive"), dict) else {}
    shift = data.get("shift") if isinstance(data.get("shift"), dict) else {}
    out = []
    for entry in loads:
        if isinstance(entry, dict) and "gear" in entry:
            gears = entry["gear"] if isinstance(entry["gear"], list) else [entry["gear"]]
            if not all(r.known(g, shift, "[[load]].gear", "gear") for g in gears):
                continue
            if drive.get("gear") not in gears:
                continue
            entry = {k: v for k, v in entry.items() if k != "gear"}
        out.append(entry)
    return out


def _bearings(mech: Mechanism, body: str):
    """(joint, point, direction) in the world for each joint that `body` turns at."""
    group = {body, *mech.fixed_to(body, through_fits=True)}
    for j in mech.joints.values():
        if j.kind not in ("revolute", "cylindrical") or (j.parent in group) == (j.child in group):
            continue
        base = Frame() if j.parent == GROUND else mech.bodies[j.parent].placement
        frame = base @ j.frame_parent
        yield j, frame.origin, frame.rot[:, 2]


def _axis(mech: Mechanism, a: str, b: str) -> Frame | None:
    """The line that both turn about, as a frame in the world with z along it."""
    ones = list(_bearings(mech, b))
    others = ones if a == GROUND else list(_bearings(mech, a))
    for joint, p, z in ones:
        for _, q, w in others:
            if abs(z @ w) > 0.9999 and np.linalg.norm(np.cross(q - p, z)) < 1e-4:
                base = Frame() if joint.parent == GROUND else mech.bodies[joint.parent].placement
                return base @ joint.frame_parent
    return None


def engage(mech: Mechanism) -> None:
    """Put a joint into `mech` for each clutch that its gear engages."""
    for name in mech.shifts.get(mech.gear_engaged, ()):
        clutch = mech.clutches.get(name)
        if clutch is None:
            continue
        axis = _axis(mech, clutch.a, clutch.b)
        frames = []
        for body in (clutch.a, clutch.b):
            base = Frame() if body == GROUND else mech.bodies[body].placement
            frames.append(base.inverse() @ axis)
        mech.joints[name] = Joint(
            name, "clutch", clutch.a, clutch.b, *frames, closure=True, source=clutch.source
        )


def engage_from(mech: Mechanism, data, drive) -> None:
    """`engage` for a preview: from the [clutch] and [shift] tables of a load case that may be
    half filled in, in the gear that `drive` names. What cannot be read is left free."""
    if not isinstance(data, dict) or not isinstance(data.get("shift"), dict):
        return
    gear = drive.get("gear") if isinstance(drive, dict) else None
    clutches = data.get("clutch") if isinstance(data.get("clutch"), dict) else {}
    held = data["shift"].get(gear)
    mech.gear_engaged = gear if isinstance(held, list) else ""
    mech.shifts = {mech.gear_engaged: held} if mech.gear_engaged else {}
    for name, t in clutches.items():
        if not isinstance(t, dict) or name in mech.joints:
            continue
        a, b = t.get("a"), t.get("b")
        if {a, b} <= {GROUND, *mech.bodies} and a != b and _axis(mech, a, b) is not None:
            mech.clutches[name] = Clutch(name, a, b, t.get("type", "friction"))
    engage(mech)


def said(mech: Mechanism) -> list[str]:
    """Which clutches hold and which are free, for the notes of a test."""
    if not mech.gear_engaged:
        return []
    held = mech.shifts[mech.gear_engaged]
    free = [n for n in mech.clutches if n not in held]
    text = (
        f"in {mech.gear_engaged} gear, {_names(held)} {'is' if len(held) == 1 else 'are'} engaged"
    )
    if free:
        text += f"; {_names(free)} {'is' if len(free) == 1 else 'are'} free and carry no torque"
    return [text]


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _titled(gear: str) -> str:
    return gear[:1].upper() + gear[1:]


def problem(mech: Mechanism) -> str | None:
    """Why the gear under test cannot work: it holds so much that the input cannot turn, or
    so little that nothing drives the output."""
    if not mech.gear_engaged:
        return None
    from .kinematics import Linkage, SolveError

    try:
        link = Linkage(replace(mech, slack=False))
        x = link.assemble()
    except SolveError:
        return None  # said by the test itself
    jac = link.evaluate(x)[1]
    c = np.zeros(len(link.rows))
    c[-1] = 1.0
    v = np.linalg.lstsq(jac, c, rcond=1e-9)[0]
    held = mech.shifts[mech.gear_engaged]
    if np.abs(jac @ v - c).max() > 1e-6:
        return (
            f"{_titled(mech.gear_engaged)} gear engages too much: with {_names(held)} all "
            "holding, the input cannot turn. Let one of them go"
        )
    if name := _locking_one_way(mech, link, x, jac, v, held):
        return (
            f"{_titled(mech.gear_engaged)} gear cannot run: the one-way clutch {name} is not "
            "engaged in it, but it is still there, and this gear turns it the way it locks. "
            "Change which way it stops or what the gear engages"
        )
    out = mech.output and link.index.get(mech.output.joint)
    if out is not None:
        _, s, vt = np.linalg.svd(jac)
        free = vt[int((s > 1e-9 * s[0]).sum()) :]
        if len(free) and np.abs(free @ link.coordinate_row(x, out)[: jac.shape[1]]).max() > 1e-6:
            return (
                f"nothing drives the output in {mech.gear_engaged} gear: {_names(held)} "
                "alone leaves it free. Engage one more"
            )
    return None


def _locking_one_way(mech, link, x, jac, v, held) -> str | None:
    """A one-way clutch that the gear does not list, and that would be turned the way it
    locks: it would hold as well, so the gear would not move as it was tested."""
    drive = mech.drive
    listed = [n for n, c in mech.clutches.items() if c.kind == "one_way" and n not in held]
    if not listed or (drive.mode == "continuous" and not drive.speed):
        return None
    _, s, vt = np.linalg.svd(jac)
    free = vt[int((s > 1e-9 * s[0]).sum()) :]
    shaft = link._frames(x, link.driven)[0][:, 2]
    for name in listed:
        clutch = mech.clutches[name]
        axis = _axis(mech, clutch.a, clutch.b).rot[:, 2]
        row = np.zeros(6 * link.n + 6)
        for body, sign in ((clutch.b, 1.0), (clutch.a, -1.0)):
            g = link.group[body]
            row[6 * g + 3 : 6 * g + 6] += sign * axis
        if len(free) and np.abs(free @ row[: len(v)]).max() > 1e-6:
            continue  # how it turns is not settled by the input
        # more than 0: b turns against a the same way round as the input does
        turns = float(row[: len(v)] @ v) * np.sign(axis @ shaft)
        if drive.mode == "continuous":
            turns *= np.sign(drive.speed)
            turns = turns if clutch.stops == "with_input" else -turns
        else:
            turns = abs(turns)  # a motor that swings turns it both ways
        if turns > 1e-6:
            return name
    return None


def every_gear(mech: Mechanism, loadcase: dict, *, samples=200, steps=72, tell=None, **given):
    """A row for each gear of [shift]: its ratio, the torque each clutch carries, and what
    fails first in it. `mech` is the design as read; `given` is as for `api.assess`. A gear
    that cannot work has a row that says why, and never counts as a pass."""
    from .api import InputError, assess
    from .ranking import answer, named
    from .sampling import Sampler
    from .solver import SolveError

    gears = loadcase.get("shift")
    if not isinstance(gears, dict) or not gears:
        raise InputError("there is no [shift] table, so there are no gears to test")
    tell = tell or (lambda share, words: None)
    rows = []
    for i, (gear, held) in enumerate(gears.items()):
        words = f"Testing {gear} gear, {i + 1} of {len(gears)}"
        tell(i / len(gears), words)

        def within(share, _, i=i, words=words):
            tell((i + share) / len(gears), words)

        case = {k: v for k, v in loadcase.items() if k != "case"}  # each gear on its own
        case["drive"] = {**loadcase.get("drive", {}), "gear": gear}
        row = {"gear": gear, "engaged": held, "ratio": None, "torques": {}, "first": None}
        row |= {"where": None, "reserve": None, "fails": False, "unassessed": 0, "why": ""}
        rows.append(row)
        try:
            ctx, modes, missed = assess(
                copy.deepcopy(mech),
                case,
                Sampler(samples),
                steps,
                compare=False,
                tell=within,
                **given,
            )
            ranking = answer(ctx, modes, missed)
        except (InputError, SolveError) as error:
            problems = getattr(error, "problems", None)
            row["why"] = "; ".join(problems) if problems else str(error)
            continue
        motion = ctx.motion
        row["unassessed"] = len(missed)
        works = [m for m in modes if m.kind == "works" and m.reserve[0] < 1]
        if motion.blocked:
            row["why"] = str(motion.blocked)
        out = ctx.mech.output
        if out and not motion.blocked:
            into = float(np.mean(motion.spin[ctx.mech.drive.joint]))
            turned = float(np.mean(motion.spin[out.joint]))
            if abs(turned) > 1e-9:
                row["ratio"] = into / turned
        if not motion.blocked:
            row["torques"] = {
                n: float(np.abs(motion.reaction[n][0, :, 5]).max())
                for n in held
                if n in motion.reaction
            }
        worst = works[0] if works else None
        if worst is None and ranking.standings:
            top = ranking.standings[0]
            worst = top.mode
            row["fails"] = bool(np.median(worst.reserve) < 1)
        else:
            row["fails"] = worst is not None
        if worst:
            reserve = float(np.median(worst.reserve))
            row["first"], row["where"] = named(worst), worst.where
            row["reserve"] = reserve if np.isfinite(reserve) else None
    return rows
