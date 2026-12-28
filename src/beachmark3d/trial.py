"""Tries each suggested change on the whole mechanism before the report gives it.

The formula behind a suggestion looks at one failure alone. A wider bar can buckle the
other way, and a thicker pin rubs harder and can stall the motor. So the new size is put
in, the loads are solved again and every check is run again, all at nominal values.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from .checks import helical
from .checks.base import Context
from .checks.fastener import COARSE
from .checks.gear import _wheel
from .checks.run import run_checks
from .kinematics import own_nuts, screw_hub, screw_lead
from .model import Mechanism, Origin, Value
from .results import Mode, Standing, Suggestion
from .sampling import NameClash, Sampler
from .solver import SolveError, solve
from .units import parse_unit

LOOKED_AT = 8  # places in the ranking
HELPED = 3  # failures to give changes for
GOAL = 1.5  # reserve a change should reach
NEAR = 0.97 * GOAL  # sizes are rounded, so a little less will do
# Gear sizes and drive settings that change the motion.
MOVES = ("teeth_a", "teeth_b", "module", "pressure_angle", "speed", "stroke_time")
DRIVE_SETTINGS = tuple(
    f"drive.{key}" for key in ("motor_torque", "motor_force", "motor_speed", "speed", "stroke_time")
)
FURTHEST = 4  # times a size may grow or shrink, or a length may be of its diameter
TOO_FAR = "no size alone is enough"


def _changed(mech: Mechanism, parameter: str, unit: str, size: float) -> Mechanism | None:
    """The mechanism with one size changed, or None if the size is not one it has."""
    where, _, name = parameter.rpartition(".")
    value = Value(size * parse_unit(unit)[0] if unit else size, unit, Origin.USER)
    if parameter in DRIVE_SETTINGS and mech.drive:
        if name == "speed":  # it keeps its direction
            new = {"speed": float(np.copysign(value.nominal, mech.drive.speed))}
        elif name == "stroke_time":
            new = {"stroke_time": value.nominal}
        else:
            new = {"no_load" if name == "motor_speed" else "effort": value}
        return replace(mech, drive=replace(mech.drive, **new))
    for group in ("interfaces", "gears", "contacts", "members"):
        items = getattr(mech, group)
        if where in items:
            item = replace(items[where], dims={**items[where].dims, name: value})
            return replace(mech, **{group: {**items, where: item}})
    return None


def _limit(mech: Mechanism, fix: Suggestion) -> float:
    """The furthest size, in the unit of the suggestion, that is still worth offering."""
    where, _, name = fix.parameter.rpartition(".")
    if where == "drive" or fix.now == 0:
        return np.inf if fix.to > fix.now else 0.0  # a motor may well be far stronger
    if fix.to < fix.now:
        return fix.now / FURTHEST

    def size(item, key):  # in mm, as suggested lengths are
        return item.dims[key].nominal * 1000 if item and key in item.dims else None

    joint = mech.interfaces.get(where)
    member = mech.members.get(where)
    if name == "length" and size(joint, "d"):
        return max(fix.now, FURTHEST * size(joint, "d"))
    if name == "face_width" and size(mech.gears.get(where), "module"):
        return 16 * size(mech.gears[where], "module")  # where the tooth formulas stop
    if name == "d" and joint:  # a pin stays inside the eyes that are around it
        eyes = [size(m, "eye_width") for m in mech.members.values() if where in (m.start, m.end)]
        return min([FURTHEST * fix.now, *(e for e in eyes if e)])
    if name in ("eye_width", "edge") and member:
        pins = [size(mech.interfaces.get(end), "d") for end in (member.start, member.end)]
        return FURTHEST * max([fix.now, *(d for d in pins if d)])
    return FURTHEST * fix.now


def _too_far(fix: Suggestion, limit: float) -> Suggestion:
    """What is said instead of a size that nobody would make."""
    unit = f" {fix.unit}" if fix.unit else ""
    side = "more" if fix.to > fix.now else "less"
    why = (
        f"{TOO_FAR} (about {fix.to:.3g}{unit} would be needed, {side} than the {limit:.3g}{unit} "
        "that is sensible here). Change the material or the design, or ask for less load or life"
    )
    return replace(fix, now=None, to=None, unit="", why=why)


def with_lead(mech: Mechanism, where: str, factor: float) -> tuple[Mechanism, float]:
    """The travel of the thread at joint `where` scaled by `factor`, and its travel before.

    The travel is in m per turn. It is 0 where no motion of the mechanism follows the thread.
    """
    joints, travel = dict(mech.joints), 0.0
    # The screw's turn and the nuts that this thread stands for.
    claimed = {n for n, i in mech.interfaces.items() if getattr(i, "kind", "") == "power_screw"}
    family = {where, screw_hub(mech, where), *own_nuts(mech, where, claimed)}
    for name, joint in mech.joints.items():
        if name in family and joint.lead:
            travel = abs(joint.lead) * 2 * np.pi
            joints[name] = replace(joint, lead=joint.lead * factor)
        leader = mech.joints.get(joint.follows)
        if leader is None or not {name, joint.follows} <= family:
            continue
        slides, leads = joint.kind == "prismatic", leader.kind == "prismatic"
        if slides != leads:  # one turns and the other slides, as a screw and its nut do
            travel = abs(joint.ratio if slides else 1 / joint.ratio) * 2 * np.pi
            joints[name] = replace(joint, ratio=joint.ratio * (factor if slides else 1 / factor))
    return replace(mech, joints=joints), travel


def _same_width(ctx: Context, first: str) -> list[str]:
    """Mesh `first` and every mesh tied to it by a row of teeth, which shares its width."""
    found, rows = [first], {_wheel(ctx, ctx.mech.gears[first], side) for side in "ab"}
    while True:
        more = {
            name: ends
            for name, mesh in ctx.mech.gears.items()
            if name not in found and (ends := {_wheel(ctx, mesh, side) for side in "ab"}) & rows
        }
        if not more:
            return found
        found += more
        rows = rows.union(*more.values())


def _meshes_with(mech: Mechanism, first: str) -> list[str]:
    """Mesh `first` and every mesh tied to it by a shared wheel, which needs the same teeth."""

    def wheels(mesh):
        ends = ((mesh.joint_a, mesh.part_a), (mesh.joint_b, mesh.part_b))
        return {part or mech.joints[joint].child for joint, part in ends}

    found, seen = [first], wheels(mech.gears[first])
    while True:
        more = [n for n, g in mech.gears.items() if n not in found and wheels(g) & seen]
        if not more:
            return found
        found += more
        seen = seen.union(*(wheels(mech.gears[n]) for n in more))


def _same_shafts(mech: Mechanism, changed: list[str]) -> list[str]:
    """A sentence for every other mesh that runs between the shafts of a changed one."""
    shafts = [{mech.gears[n].joint_a, mech.gears[n].joint_b} for n in changed]
    return [
        f"{name} is on the same shafts, so its gears need the same distance."
        for name, mesh in mech.gears.items()
        if name not in changed and {mesh.joint_a, mesh.joint_b} in shafts
    ]


def _away(size: float, now: float) -> float:
    """`size` to two figures, rounded away from `now`."""
    step = 10.0 ** (np.floor(np.log10(size)) - 1)
    turn = np.ceil if size > now else np.floor
    return float(f"{turn(round(size / step, 6)) * step:.6g}")


def _fmt(x: float) -> str:
    return "over 100" if x > 100 else f"{x:.2g}"


class _Trials:
    """Nominal reserves of the mechanism as it is, and with sizes changed."""

    def __init__(self, ctx: Context, modes: list[Mode], steps: int, tell=lambda done: None):
        self.ctx, self.steps = ctx, steps
        self.tell, self.done = tell, 0.0  # how far through the trials
        self.before = {m.id: float(m.reserve[0]) for m in modes}
        # Whether it works is not ranked, so what it was before has to be worked out.
        now = self._checked(ctx.mech, ctx.motion, ctx.sampler)
        self.worked = {m.id: float(m.reserve[0]) for m in now.values() if m.kind == "works"}
        self.seen: dict[tuple[str, float], dict[str, Mode] | None] = {}
        self.also: dict[tuple[str, float], str] = {}  # what else the reader has to know

    def with_size(self, fix: Suggestion, size: float) -> dict[str, Mode] | None:
        """Every failure mode with that size, or None if the change cannot be made."""
        key = (fix.parameter, size)
        if key not in self.seen:
            self.tell(self.done)
            mech = _changed(self.ctx.mech, fix.parameter, fix.unit, size)
            try:
                self.seen[key], self.also[key] = self._modes(mech, fix) if mech else (None, "")
            except (SolveError, NameClash):  # a shared name lets only one of two sizes change
                self.seen[key] = None
        return self.seen[key]

    def _modes(self, mech: Mechanism, fix: Suggestion) -> tuple[dict[str, Mode], str]:
        where, _, name = fix.parameter.rpartition(".")
        if where in mech.gears and name == "module":
            return self._other_module(mech, where)
        path = None if name in MOVES else self.ctx.motion.path
        said = []
        if where in mech.gears and name == "face_width":
            names = _same_width(self.ctx, where)
            width = mech.gears[where].dims[name]
            for other in names[1:]:
                item = mech.gears[other]
                item = replace(item, dims={**item.dims, name: width})
                mech = replace(mech, gears={**mech.gears, other: item})
            if names[1:]:
                said = [f"{', '.join(names[1:])} were given the same width."]
        if name == "lead":
            mech, travel, said = self._other_lead(mech, where)
            if travel:
                path = None
        sampler = Sampler(0)
        motion = self._solve(mech, sampler, path)
        said += [f"Note: {n}." for n in motion.notes if n not in self.ctx.motion.notes]
        return self._checked(mech, motion, sampler), " ".join(said)

    def _solve(self, mech: Mechanism, sampler: Sampler, path=None):
        def tell(_):
            self.tell(self.done)

        return solve(mech, sampler, self.ctx.library, self.steps, path, compare=False, tell=tell)

    def _checked(self, mech: Mechanism, motion, sampler) -> dict[str, Mode]:
        ctx = Context(mech, motion, sampler, self.ctx.library)
        found, _ = run_checks(ctx, leave_out=False, tell=lambda _: self.tell(self.done))
        return {m.id: m for m in found}

    def _other_lead(self, mech: Mechanism, where: str) -> tuple[Mechanism, float, list[str]]:
        """`mech` with the travel that goes with its new lead at `where`."""
        new = mech.interfaces[where].dims["lead"].nominal
        thread = self.ctx.mech.interfaces[where]
        given = thread.dims
        # As the checks know it: from the load case, the joint's pitch or the nut's tie.
        old = screw_lead(self.ctx.mech, where, thread).nominal
        mech, travel = with_lead(mech, where, new / old)
        said = []
        if travel:
            said.append(
                f"The nut then travels {travel * new / old * 1000:.3g} mm a turn, not "
                f"{travel * 1000:.3g} mm, "
                f"so the same travel takes {old / new:.2g} times as many turns."
            )
        # A thread cannot advance less in a turn than from one crest to the next.
        if "pitch" in given and given["pitch"].nominal > new:
            item = mech.interfaces[where]
            item = replace(item, dims={**item.dims, "pitch": item.dims["lead"]})
            mech = replace(mech, interfaces={**mech.interfaces, where: item})
            said.append("It was tried as a single-start thread, with the pitch equal to the lead.")
        return mech, travel, said

    def _other_module(self, mech: Mechanism, where: str) -> tuple[dict[str, Mode], str]:
        """Larger teeth make larger wheels, so the shafts move apart and the teeth push less.

        The shafts cannot be moved in the design, so the loads are those of the design with
        the tooth force of each changed mesh scaled to the new base circle.
        """
        module = mech.gears[where].dims["module"]
        names = _meshes_with(mech, where)
        sampler = Sampler(0)
        motion = self._solve(self.ctx.mech, sampler, self.ctx.motion.path)
        solved = [motion, motion.ends] if motion.ends else [motion]
        forces = [dict(m.mesh_force) for m in solved]
        gears, apart = dict(mech.gears), []
        for gear in motion.path.link.gears:
            name = gear["name"]
            if name not in names:
                continue
            mesh = gears[name]
            za, zb = (mesh.dims[k].nominal for k in ("teeth_a", "teeth_b"))
            count = abs(zb - za) if mesh.internal else za + zb
            mt, at = helical.transverse(
                module.nominal, mesh.dims["pressure_angle"].nominal, helical.nominal(mesh)
            )
            base = mt * za / 2 * np.cos(at)
            for force in forces:
                force[name] = force[name] * (gear["ra"] * np.cos(gear["alpha"]) / base)
            gears[name] = replace(mesh, dims={**mesh.dims, "module": module})
            now = gear["ra"] * count / za * 1000
            apart.append(
                f"The shafts of {name} must then be {mt * count * 500:.4g} mm "
                f"apart, not {now:.4g} mm."
            )
        said = [
            *apart,
            *_same_shafts(mech, names),
            "This was tried with the smaller tooth force of the larger wheels. The loads on "
            "shafts and bearings were left as they are now, which is on the safe side; the "
            "added weight of the wheels is not counted.",
        ]
        mech = replace(mech, gears=gears)
        if motion.ends:
            motion = replace(motion, ends=replace(motion.ends, mesh_force=forces[1]))
        motion = replace(motion, mesh_force=forces[0])
        found = self._checked(mech, motion, sampler)
        for name in names:  # their shafts move to suit, which this motion does not show
            found.pop(f"{name}.mesh", None)
        return found, " ".join(said)

    def of(self, mode: Mode, fix: Suggestion) -> Suggestion | None:
        """The suggestion with what came of it, or None if it does not help."""
        if not all(x is None or 0 <= x < np.inf for x in (fix.now, fix.to)) or fix.to == 0:
            return None  # a formula taken outside what it holds for
        if fix.now is None or fix.to is None:
            return fix  # advice without a size, such as grease
        where, _, name = fix.parameter.rpartition(".")
        item = self.ctx.mech.interfaces.get(where)
        standard = item and item.kind == "screw" and name == "d"
        limit = _limit(self.ctx.mech, fix)
        up = fix.to > fix.now
        beyond = fix.to > limit if up else fix.to < limit
        if standard:
            sizes = [s for s in COARSE if fix.to - 1e-9 <= s <= limit][:3]
            if beyond:
                sizes = [s for s in COARSE if fix.now < s <= limit][-1:]
        else:  # what was suggested, then further the same way
            sizes = [fix.to]
            if fix.now > 0:
                sizes += [_away(fix.now * (fix.to / fix.now) ** p, fix.now) for p in (1.4, 2.2)]
        if not standard:
            clip = min if up else max
            sizes = list(dict.fromkeys(clip(s, limit) for s in sizes))
        best = None
        for size in sizes:
            best = self._better(best, mode, fix, size)
            if best and best[0] >= NEAR:
                break
        # The formula ignores what else the size changes, so it can go too far.
        # So can the limit, where the formula asked for more than that.
        far_off = best and (best[0] > 1.2 * GOAL or (beyond and best[0] >= NEAR))
        if far_off and not standard and fix.now > 0:
            near, far = fix.now, best[1]
            for _ in range(3):
                size = _away((near * far) ** 0.5, fix.now)
                tried = self._better(None, mode, fix, size)
                if tried and tried[0] >= NEAR:
                    best, far = tried, size
                else:
                    near = size
        if beyond and (best is None or best[0] < NEAR):
            return _too_far(fix, limit)
        if best is None:
            return None
        got, size, after = best
        old = self.before[mode.id]
        weakest = min(
            float(m.reserve[0]) for m in after.values() if m.kind != "works" or self._spoilt(m)
        )
        floor = min((v for k, v in self.before.items() if k not in self.worked), default=0.0)
        if got < 1.1 * old or weakest < 0.99 * floor:
            return None
        short = ", not enough on its own" if got < NEAR else ""
        also = self.also[fix.parameter, size]
        also = f"{also} {self._kept(fix.parameter)}".strip()
        more = f"{short}{self._harm(mode, after)}. {also}".rstrip()
        result = f"With typical values the reserve goes from {_fmt(old)} to {_fmt(got)}{more}"
        return replace(fix, to=size, result=result, tried=(old, got, more.lstrip(",. ")))

    def _kept(self, parameter: str) -> str:
        """That a part which the change makes over keeps the mass the design gives it."""
        mech = self.ctx.mech
        where, _, name = parameter.rpartition(".")
        parts = [where] if where in mech.bodies else []
        if where in mech.gears and name in ("face_width", "module"):
            mesh = mech.gears[where]
            parts = [
                getattr(mesh, f"part_{side}") or mech.joints[getattr(mesh, f"joint_{side}")].child
                for side in "ab"
            ]
        said = []
        for part in parts:
            mass = mech.bodies[part].mass
            if mass is not None and mass.origin == Origin.DESIGN:
                said.append(
                    f"The {mass.nominal * 1000:.4g} g that the design gives {part} was kept."
                )
        return " ".join(said)

    def _better(self, best, mode: Mode, fix: Suggestion, size: float):
        """The better of `best` and this size, each as (reserve, size, every mode)."""
        after = self.with_size(fix, size)
        if not after or mode.id not in after:
            return best
        got = float(after[mode.id].reserve[0])
        return (got, size, after) if best is None or got > 1.1 * best[0] else best

    def _spoilt(self, m: Mode) -> bool:
        """Whether a change stops it working, or takes it clearly nearer to that."""
        now, was = float(m.reserve[0]), self.worked.get(m.id, np.inf)
        return now < 1 <= was or now < min(1.1, 0.9 * was)

    def _harm(self, mode: Mode, after: dict[str, Mode]) -> str:
        """The failure brought closest by the change, if it is now worth worrying about."""
        worse = [
            m
            for m in after.values()
            if m.id != mode.id
            and (
                self._spoilt(m)
                if m.kind == "works"
                else m.reserve[0] < min(GOAL, 0.9 * self.before.get(m.id, np.inf))
            )
        ]
        if not worse:
            return ""
        m = min(worse, key=lambda m: m.reserve[0])
        before = self.before | self.worked
        was = f" from {_fmt(before[m.id])}" if m.id in before else ""
        return f", but '{m.title}' ({m.where}) falls{was} to {_fmt(float(m.reserve[0]))}"


def try_changes(
    ctx: Context,
    standings: list[Standing],
    steps: int,
    first: list[Mode] | None = None,
    tell=lambda done: None,
) -> None:
    """Keep the suggestions that work, for the first few failures that have any.

    `first` are those that stop the machine, which come before any in the ranking.
    """
    tell(0)
    first = first or []
    trials, helped = _Trials(ctx, [*first, *(s.mode for s in standings)], steps, tell), 0
    for mode in first:  # they take no place from those in the ranking
        mode.fixes = [fix for fix in (trials.of(mode, fix) for fix in mode.fixes) if fix]
    for place, standing in enumerate(standings):
        mode = standing.mode
        if place >= LOOKED_AT or helped == HELPED:
            mode.fixes = []
        if mode.fixes:
            trials.done = max(place / LOOKED_AT, helped / HELPED)
            tell(trials.done)
        tried = [trials.of(mode, fix) for fix in mode.fixes]
        mode.fixes = [fix for fix in tried if fix]
        if any(fix.to is not None for fix in mode.fixes):  # another size does it
            mode.fixes = [fix for fix in mode.fixes if not fix.why.startswith(TOO_FAR)]
        helped += bool(mode.fixes)
