"""Whether the motor or servo can make the motion: its torque, speed, travel and heating.

A motor whose speed with no load is given loses torque in a straight line, from the torque
at standstill to nothing at that speed.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..kinematics import nut_lead, screw_nuts, thread_problem
from ..names import plain
from ..results import Lock, MissingInput, Mode, NotAssessed, Suggestion, first_peak
from ..units import parse_unit
from .base import Context, overload_cycles, peak_share, time_to
from .gear import tooth_friction

WANTED = 1.5  # reserve a bigger or faster motor should give
FAR = 10  # times a slide's length: a push further beside it than this is taken as out of reach
WORTH_SAYING = 0.1  # share of the drive's work lost at one place
FLATTERS = (
    "The motor is taken to give the same torque at every speed, which flatters it. Its speed "
    "and heating are not checked. Give motor_speed, its speed with no load."
)


def check_motor(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    drive = ctx.mech.drive
    if drive and drive.no_load:
        modes.append(_too_slow(ctx))
    if drive:
        _travel(ctx, modes, missed)
        _not_given(ctx, missed)
    _Torque(ctx).check(modes, missed)
    _jam(ctx, modes, missed)


def _linear(ctx: Context) -> bool:
    drive = ctx.mech.drive
    joint = ctx.mech.joints.get(drive.joint) if drive else None
    return joint is not None and joint.kind == "prismatic"


def _units(ctx: Context) -> tuple[str, str]:
    """Units of the driven position and speed."""
    return ("mm", "mm/s") if _linear(ctx) else ("deg", "rpm")


def _round_up(x: float) -> float:
    """Two significant figures, never rounded down."""
    step = 10 ** (np.floor(np.log10(x)) - 1)
    return float(f"{np.ceil(x / step - 1e-9) * step:.12g}")


def _asked(drive) -> float:
    """The largest speed the motion asks of the drive."""
    if drive.mode == "continuous":
        return abs(drive.speed)
    return abs(drive.stop - drive.start) / 2 * np.pi / drive.stroke_time


def _position(drive, fraction: float, design: float) -> float:
    """Where the drive is at that share of one cycle of its own."""
    if drive.mode == "continuous":
        return design + drive.speed * fraction * drive.period
    return drive.start + (drive.stop - drive.start) / 2 * (1 - np.cos(2 * np.pi * fraction))


def _where(ctx: Context, position: float, fraction: float) -> dict:
    unit = _units(ctx)[0]
    return {"at position": (float(position), unit), "into the cycle": (float(fraction), "%")}


def _design_position(ctx: Context) -> float:
    drive, motion = ctx.mech.drive, ctx.motion
    return motion.drive[0] - drive.speed * motion.time[0]


def _said(x: float, unit: str) -> str:
    """An SI figure as the verdict says it."""
    return f"{float(f'{x / parse_unit(unit)[0]:.3g}'):g} {unit.replace('*', '·')}"


def _place(ctx: Context, position: float) -> tuple[tuple[float, str, str], str]:
    """A place in the motion, as `Mode.at` and in words."""
    drive, unit = ctx.mech.drive, _units(ctx)[0]
    turned = drive.mode == "continuous" and unit == "deg"
    shown = position % (2 * np.pi) if turned else position
    return (float(position), unit, drive.joint), f"at {_said(shown, unit)}"


def _times(x: float) -> str:
    return "more than 10" if x > 10 else f"{x:.2g}"


def _slower(drive, factor: float, linear: bool, why: str) -> Suggestion:
    """The motion `factor` times as slow."""
    if drive.mode == "continuous":
        unit = "mm/s" if linear else "rpm"
        now = abs(drive.speed) / parse_unit(unit)[0]
        to = float(f"{now / factor:.2g}")
        return Suggestion("drive.speed", "decrease", float(now), to, unit, why)
    now = drive.stroke_time
    return Suggestion("drive.stroke_time", "increase", now, _round_up(now * factor), "s", why)


def _too_slow(ctx: Context) -> Mode:
    drive, linear = ctx.mech.drive, _linear(ctx)
    top = ctx.sampler.draw("drive.motor_speed", drive.no_load)
    asked = _asked(drive)
    reserve = top / asked
    unit = _units(ctx)[1]
    # Where it first falls behind, or where it is fastest if it never does.
    if drive.mode == "continuous":
        fraction = 0.0
    else:
        fraction = np.arcsin(min(top[0] / asked, 1.0)) / (2 * np.pi)
    position = _position(drive, fraction, _design_position(ctx))
    fixes = []
    if reserve[0] < WANTED:
        scale = parse_unit(unit)[0]
        now, to = float(top[0] / scale), _round_up(WANTED * asked / scale)
        why = f"gives a motor {WANTED} times as fast as the motion asks"
        fixes = [
            Suggestion("drive.motor_speed", "increase", now, to, unit, why),
            _slower(drive, WANTED / reserve[0], linear, "asks less speed of the same motor"),
        ]
    at, there = _place(ctx, position)
    if reserve[0] < 1:
        say = (
            f"the motor is too slow: the motion asks for {_said(asked, unit)} and it turns at "
            f"{_said(top[0], unit)} at most"
        )
    else:
        say = f"the motor is {_times(reserve[0])} times as fast as the motion asks"
    return Mode(
        "drive.speed",
        "drive",
        "motor",
        "works",
        "motor too slow to follow",
        reserve,
        overload_cycles(reserve),
        "speed with no load / largest speed of the motion",
        figures={
            "speed asked": (float(asked), unit),
            "speed with no load": (float(top[0]), unit),
            **_where(ctx, position, fraction),
        },
        limits=["A motor has no torque left at its speed with no load, so it needs a margin."],
        inputs=["drive.motor_speed"],
        fixes=fixes,
        say=say,
        at=at,
    )


def _unknown(title: str, reason: str, need: str, cond: str = "") -> NotAssessed:
    """Something about the motor that was not looked at, though the rest can be said."""
    needs = (need,) if need else ()
    return NotAssessed("drive", title, reason, needs, works=True, minor=True, cond=cond)


def _not_given(ctx: Context, missed: list[NotAssessed]) -> None:
    """What the motor's speed would have said: whether it is fast enough and stays cool."""
    drive, linear = ctx.mech.drive, _linear(ctx)
    fast, cool = "whether the motor is fast enough", "whether it overheats"
    speed = "drive.motor_speed"
    why = "the speed of the motor with no load is not given"
    if not drive.no_load:
        missed.append(_unknown(fast, why, speed, "is fast enough"))
    if linear:
        why = "the heating of a linear actuator is not worked out: see its maker's duty cycle"
        missed.append(_unknown(cool, why, "", "does not overheat" if not drive.no_load else ""))
    elif drive.effort and not drive.rated:
        why += ", so its torque may be a rated or a stall torque"
        missed.append(_unknown(cool, why, speed, "does not overheat"))


def _travel(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    drive = ctx.mech.drive
    if drive.travel is None:
        # A motor that turns can go any way round; a servo and a linear actuator cannot.
        if drive.servo or (_linear(ctx) and drive.mode != "continuous"):
            what = "the travel of the servo" if drive.servo else "the stroke of the actuator"
            why = f"{what} is not given, so it is assumed to reach the whole motion"
            gap = _unknown("how far it reaches", why, "drive.motor_travel", "reaches far enough")
            missed.append(gap)
        return
    unit = _units(ctx)[0]
    forever = drive.mode == "continuous"
    asked = np.inf if forever else abs(drive.stop - drive.start)
    reserve = np.full(ctx.sampler.n, drive.travel / asked)
    figures = {"travel of the motor": (drive.travel, unit)}
    if not forever:
        figures = {"travel asked": (float(asked), unit), **figures}
    at, say = None, "the motor can go as far as the motion needs"
    if not forever and 1 <= reserve[0] < 1.3:
        has = _said(drive.travel, unit)
        say = f"the motor goes {has} and the motion needs {_said(asked, unit)}"
    if reserve[0] < 1:
        if forever:
            fraction = drive.travel / abs(drive.speed) / ctx.motion.period
        else:
            fraction = np.arccos(1 - 2 * drive.travel / asked) / (2 * np.pi)
        design = _design_position(ctx) if forever else 0.0
        position = _position(drive, fraction, design)
        figures |= _where(ctx, position, fraction)
        at, there = _place(ctx, position)
        has = _said(drive.travel, unit)
        if forever:
            say = f"a motor that goes only {has} cannot keep turning, and stops {there}"
        else:
            say = (
                f"the motor goes only {has} of the {_said(asked, unit)} the motion needs, "
                f"and stops {there}"
            )
    modes.append(
        Mode(
            "drive.travel",
            "drive",
            "motor",
            "works",
            "motor cannot turn that far",
            reserve,
            overload_cycles(reserve),
            "travel of the motor / travel of the motion",
            figures=figures,
            limits=[
                "A drive that turns on and on needs a continuous-rotation motor."
                if forever
                else "Takes the motor to be fitted so that its travel begins at one end of "
                "the sweep."
            ],
            say=say,
            at=at,
        )
    )


class _Torque:
    """The torque or force the motion needs, against what the motor gives."""

    def __init__(self, ctx: Context):
        self.ctx, self.drive, self.linear = ctx, ctx.mech.drive, _linear(ctx)
        self.frictions = [k for k in ctx.sampler.records if k.endswith(".friction")]

    def check(self, modes: list[Mode], missed: list[NotAssessed]) -> None:
        ctx, drive = self.ctx, self.drive
        limit_name = "drive.motor_force" if self.linear else "drive.motor_torque"
        loose = _threads_left_out(ctx)
        if loose and drive and drive.effort:
            missed.append(
                NotAssessed(
                    "drive",
                    "motor stalls",
                    f"the friction in the thread of {_names(loose)} is not known without the "
                    "pitch, so the motor needs more than was found",
                    tuple(f"{name}.pitch" for name in loose),
                    works=True,
                )
            )
            return
        if drive is None or drive.effort is None:
            why = "the torque or force the motor can give is not given"
            missed.append(NotAssessed("drive", "motor stalls", why, (limit_name,), works=True))
            return
        self.have = ctx.sampler.draw("drive.effort", drive.effort)
        self.unit = drive.effort.unit or ("N" if self.linear else "N*m")
        self.limit_name = limit_name
        self.noun = "force" if self.linear else "torque"
        self._gear_friction()
        modes.append(self._stall())
        if ctx.motion.start:
            modes.append(self._start())
        if drive.rated and not self.linear:
            modes.append(self._heat())
        if (drive.gearbox_steady or drive.gearbox_peak) and not self.linear:
            modes.append(self._gearbox())

    def _gear_friction(self) -> None:
        """Effort spent on friction between gear teeth, which the solver leaves out."""
        ctx, motion = self.ctx, self.ctx.motion
        rate = np.abs((motion.slip if self.linear else motion.spin)[self.drive.joint])
        self.lost, self.limits, self.rubbed, self.teeth = 0.0, [], [], {}
        for mesh in ctx.mech.gears.values():
            if "worm_diameter" in mesh.dims:  # the solver has its friction
                continue
            try:
                power, key = tooth_friction(ctx, mesh)
            except MissingInput as e:
                why = f"Friction between the teeth of {mesh.name} is left out: {e.reason}."
                self.limits.append(why)
                continue
            lost = power / np.maximum(rate, 1e-9 + 1e-3 * rate.max())
            self.lost = self.lost + lost
            self.teeth[mesh.name] = lost[0]
            self.rubbed.append(key)
        if self.rubbed:
            share = float(np.max(self.lost[0]))
            unit = "N" if self.linear else "N*m"
            # Where a load drives the motor, friction between the teeth helps to hold it.
            word, how = ("Leaves out", "taken off") if share < 0 else ("Includes", "added")
            self.limits.append(
                f"{word} {abs(share):.2g} {unit} for friction between dry gear teeth, {how} after "
                "the loads were found."
            )
            # For each step and end of `peaks`, and for each step alone.
            self.lost, self.even = self.lost[:, motion.beside], self.lost
            self.teeth = {name: lost[motion.beside] for name, lost in self.teeth.items()}
        else:
            self.even = 0.0

    def _demand(self, effort, jammed, lost):
        return np.where(jammed, 0.0, np.abs(np.where(jammed, 0.0, effort)) + lost)

    def _parts(self, motion, t: int, teeth: dict) -> dict[str, float]:
        """What makes up the effort at step `t` of `motion`, positive where the motor must work."""
        if motion.jammed[0].any():  # a locked cycle has no peak to take apart
            return {}
        way = np.sign(motion.effort[0, t])
        out = {name: float(way * v[t]) for name, v in motion.parts.items()}
        out |= {f"friction between the teeth of {name}": float(v) for name, v in teeth.items()}
        total = sum(map(abs, out.values()))
        return {name: v for name, v in out.items() if abs(v) > 1e-3 * total}

    def _part_figures(self, parts: dict) -> dict:
        return {f"from {name}": (v, self.unit) for name, v in parts.items()}

    def _mode(
        self, name, title, reserve, method, figures, limits, inputs, fixes, parts, say="", at=None
    ):
        share, less = self._less_friction(reserve, parts)
        # At a dead point less friction is no help, unless friction is what stops it.
        if self._dead() and reserve[0] > 0:
            less = []
        # A motor is the dearer cure where friction is most of the trouble.
        if share >= 0.5:
            fixes = less + fixes
            where = less[0].parameter.removesuffix(".friction")
            say += f", mostly because of friction at {plain(where)}"
        else:
            fixes = fixes + less
        return Mode(
            f"drive.{name}",
            "drive",
            "motor",
            "works",
            title,
            reserve,
            overload_cycles(reserve),
            method,
            figures=figures,
            limits=limits + _own_bearing(self.ctx),
            inputs=["drive.effort", *dict.fromkeys(inputs + self.frictions + self.rubbed)],
            fixes=fixes,
            say=say,
            at=at,
        )

    def _short(self, have: float, need: float, takes: str) -> str:
        """What the motor has against what it takes, both nominal."""
        reserve = have / need if need else np.inf
        if reserve < 1:
            has = _said(have, self.unit).split()[0]
            return f"the motor has {has} of the {_said(need, self.unit)} it {takes}"
        if not np.isfinite(reserve):
            return "the motor has nothing to push against"
        return f"the motor has {_times(reserve)} times what it {takes}"

    def _dead(self) -> bool:
        return self.ctx.motion.unsure.get("drive", ("",))[0] == "the load at a dead point"

    def _bigger(self, reserve, need, why) -> list[Suggestion]:
        """A motor with `WANTED` times `need`, the nominal effort that stops this one."""
        # At a dead point the need only shows how near a step came to it.
        if not reserve[0] < WANTED or self._dead():
            return []
        scale = parse_unit(self.unit)[0]
        now, to = float(self.have[0] / scale), _round_up(WANTED * need / scale)
        return [Suggestion(self.limit_name, "increase", now, to, self.unit, why)]

    def _less_friction(self, reserve, parts: dict) -> tuple[float, list[Suggestion]]:
        """Name the joint or mesh whose friction takes most of the effort at its peak."""
        rubbed = {
            name.removeprefix("friction at ").removeprefix("friction between the teeth of "): name
            for name in parts
            if name.startswith("friction ")
        }
        if not reserve[0] < WANTED or not rubbed:
            return 0.0, []
        where = max(rubbed, key=lambda w: parts[rubbed[w]])
        share = min(parts[rubbed[where]] / sum(parts.values()), 1.0)
        if not share >= WORTH_SAYING:
            return 0.0, []
        iface = self.ctx.mech.interfaces.get(where)
        cure = "lubricate it, change the materials or fit a bearing"
        if share >= 0.5 and iface and iface.kind == "plain_pin":
            cure = "try a ball or thrust bearing, or grease, there"
        why = f"{rubbed[where]} takes {share:.0%} of the {self.noun}: {cure}"
        return share, [Suggestion(f"{where}.friction", "decrease", None, None, "", why)]

    def _stall(self) -> Mode:
        motion, drive = self.ctx.motion, self.drive
        peaks = motion.peaks
        effort = self._demand(peaks.effort, peaks.jammed, self.lost)
        figures, limits, inputs = {}, list(self.limits), []
        derate = np.ones_like(effort)
        if drive.no_load:
            velocity = (peaks.slip if self.linear else peaks.spin)[drive.joint]
            top = self.ctx.sampler.draw("drive.motor_speed", drive.no_load)
            left = 1 - np.abs(velocity) / top[:, None]
            # The line is for a motor that pushes. One that holds a load back has no less.
            pushing = np.where(peaks.jammed, 0.0, peaks.effort) * velocity > 0
            # Past the speed with no load it is the speed that fails, as its own failure.
            derate = np.where(pushing & (left > 0), left, 1.0)
            inputs = ["drive.motor_speed"]
        else:
            limits.append(FLATTERS)
        need = (effort / derate).max(axis=1)
        steps = effort[0] / derate[0]
        # Where its speed takes over half the torque from the motor, speed is what stops it.
        slow = bool(drive.no_load) and derate[0, first_peak(steps)] < 0.5
        jammed = peaks.jammed.any(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            # A jam is its own failure, so it is not counted as a stall as well.
            reserve = np.where(jammed | (need == 0), np.inf, self.have / need)
        t = first_peak(steps)
        have, demand = self.have[0], effort[0].max()
        if drive.no_load:  # what is left at the speed there, against the need there
            have, demand = self.have[0] * derate[0, t], effort[0, t]
        at, there = _place(self.ctx, peaks.drive[t])
        say = self._short(have, demand, "needs")
        if jammed[0]:
            say = "friction locks it, so the motor was not judged"
        elif reserve[0] < 1 and slow:
            left = _said(have, self.unit).split()[0]
            say = (
                f"the motor is too slow: at the speed it turns {there} it has {left} of the "
                f"{_said(demand, self.unit)} it needs"
            )
        elif reserve[0] < 1.3:
            say += f" {there}"
        figures["peak demand"] = (float(effort[0].max()), self.unit)
        figures["available"] = (self.have[0], self.unit)
        top_t = first_peak(effort[0])
        teeth = {name: v[top_t] for name, v in self.teeth.items()}
        self.peak = self._parts(peaks, top_t, teeth)
        figures |= self._part_figures(self.peak)
        method = "available motor effort / peak effort over one cycle (solver)"
        # A bigger motor does not free a jam, so none is suggested for one.
        why = f"gives the motor {WANTED} times the peak demand"
        fixes = [] if jammed[0] else self._bigger(reserve, need[0], why)
        if slow and reserve[0] < 1:  # a torque that made up for the speed would be huge
            strong = self.have[0] >= WANTED * effort[0].max()
            fixes = [] if strong else self._bigger(reserve, effort[0].max(), why)
        if drive.no_load:
            method = "motor torque left at each speed / torque needed there, the least of them"
            figures |= {
                "demand there": (float(effort[0, t]), self.unit),
                "available there": (float(self.have[0] * derate[0, t]), self.unit),
                "speed there": (float(abs(velocity[t])), _units(self.ctx)[1]),
                **_where(self.ctx, peaks.drive[t], peaks.time[t] / motion.period % 1),
            }
            margin = WANTED if self.have[0] > WANTED * effort[0].max() else 1.1
            spare = 1 - margin * effort[0] / self.have[0]
            if reserve[0] < WANTED and not jammed[0] and spare.min() > 0 and not self._dead():
                fast = float(np.where(pushing[0], np.abs(velocity) / spare, 0.0).max())
                if fast > top[0]:
                    said = "leaves the motor more of its torque"
                    later = _slower(drive, fast / top[0], self.linear, said)
                    if slow:
                        unit = _units(self.ctx)[1]
                        scale = parse_unit(unit)[0]
                        now, to = float(top[0] / scale), _round_up(fast / scale)
                        quick = Suggestion("drive.motor_speed", "increase", now, to, unit, said)
                        fixes = [later, quick, *fixes]
                    else:
                        fixes.append(later)
        return self._mode(
            "stall",
            "motor stalls",
            reserve,
            method,
            figures,
            limits,
            inputs,
            fixes,
            self.peak,
            say,
            at,
        )

    def _start(self) -> Mode:
        motion, drive = self.ctx.motion, self.drive
        start, peaks = motion.start, motion.peaks
        factor = self.ctx.sampler.draw("drive.static_friction", drive.static)
        lost, teeth = 0.0, {}
        if self.rubbed:
            near = [int(np.argmin(np.abs(peaks.time - t))) for t in start.time]
            lost = self.lost[:, near] * factor[:, None]
            teeth = {name: v[near] * factor[0] for name, v in self.teeth.items()}
        effort = self._demand(start.effort, start.jammed, lost)
        need = effort.max(axis=1)
        running = motion.peaks.jammed.any(axis=1)
        stuck = start.jammed.any(axis=1) & ~running
        with np.errstate(divide="ignore", invalid="ignore"):
            reserve = np.where(
                stuck, 0.0, np.where(running | (need == 0), np.inf, self.have / need)
            )
        t = first_peak(start.jammed[0] if stuck[0] else effort[0])
        figures = {"available": (self.have[0], self.unit)}
        if not start.jammed[0, t]:
            figures["demand to start"] = (float(effort[0, t]), self.unit)
        parts = self._parts(start, t, {name: v[t] for name, v in teeth.items()})
        figures |= self._part_figures(parts)
        anywhere = drive.mode == "continuous"
        position = start.drive[t]
        if anywhere and not self.linear:
            position %= 2 * np.pi
        figures |= _where(self.ctx, position, start.time[t] / start.period)
        limits = ["Friction at rest is taken as static_friction times the friction in motion."]
        if anywhere:
            limits.append("It may stop anywhere, so this is the worst step to start from.")
        why = f"gives the motor {WANTED} times the effort to start"
        fixes = [] if stuck[0] else self._bigger(reserve, need[0], why)
        at, there = _place(self.ctx, start.drive[t])
        say = self._short(self.have[0], need[0], "takes to start")
        if stuck[0]:
            say = f"friction at rest locks it {there}"
        elif running[0]:
            say = "friction locks it, so starting was not judged"
        elif reserve[0] < 1.3:
            say += f" {there}"
        mode = self._mode(
            "start",
            "friction at rest locks it" if stuck[0] else "motor cannot start it",
            reserve,
            "motor effort at standstill / effort to break away, with the friction of rest",
            figures,
            limits,
            ["drive.static_friction"],
            fixes,
            parts,
            say,
            at,
        )
        # Where it will have stopped is not known either, which only matters if it could
        # start from somewhere.
        everywhere = (start.jammed[0] | (effort[0] > self.have[0])).all()
        elsewhere = anywhere and not everywhere
        doubt = ""
        if drive.static.assumed:
            doubt = "if friction at rest is as assumed"
        elif elsewhere:
            doubt = "if it stops there"
        return replace(mode, guessed=bool(doubt), doubt=doubt)

    def _heat(self) -> Mode:
        motion, drive = self.ctx.motion, self.drive
        share = self.ctx.sampler.draw("drive.continuous_share", drive.share)
        going = ~motion.jammed
        effort = self._demand(motion.effort, motion.jammed, self.even)
        mean = effort.sum(axis=1) / np.maximum(going.sum(axis=1), 1)
        hold, held_at = np.zeros_like(mean), 0.0
        if motion.holds:
            still = motion.holds
            for end in np.unique(still.drive):
                both = still.drive == end
                # Friction opposes each way of coming to rest, so it cancels in the mean.
                sound = ~still.jammed[:, both].any(axis=1)
                torque = np.where(still.jammed[:, both], 0.0, still.effort[:, both])
                torque = np.where(sound, np.abs(torque.mean(axis=1)), 0.0)
                if torque[0] > hold[0]:
                    held_at = end
                hold = np.maximum(hold, torque)
        need = np.maximum(mean, hold)
        with np.errstate(divide="ignore", invalid="ignore"):
            reserve = np.where(need == 0, np.inf, share * self.have / need)
        figures = {
            "mean demand": (float(mean[0]), self.unit),
            "allowed all the time": (float(share[0] * self.have[0]), self.unit),
        }
        limits = [
            "A rough guide, not a thermal calculation: how hot the motor gets, and how soon, "
            "depends on its size and cooling. The time is for a motor that starts cold and "
            "warms with the time constant warm_up. Ask its maker for the continuous torque."
        ]
        if motion.holds:
            figures["holding at an end"] = (float(hold[0]), self.unit)
            if hold[0] > mean[0]:
                figures["held at"] = (float(held_at), "deg")
                limits.append(
                    "Takes the motor to stay powered and holding when it stops at that end. If "
                    "it only turns back there, the mean demand is the one to compare."
                )
        why = f"lets the motor run at {WANTED} times this demand"
        fixes = self._bigger(reserve, need[0] / share[0], why)
        mode = self._mode(
            "heat",
            "motor overheats",
            reserve,
            "share of the stall torque allowed all the time / larger of mean and holding demand",
            figures,
            limits,
            ["drive.continuous_share", "drive.warm_up"],
            fixes,
            self.peak,
        )
        # Heating goes with the torque squared, and warms up to its final value in time.
        tau = self.ctx.sampler.draw("drive.warm_up", drive.warm_up)
        duty = self.ctx.mech.duty
        with np.errstate(divide="ignore", invalid="ignore"):
            after = -tau * np.log1p(-(np.minimum(reserve, 1.0) ** 2))
        if duty.rests_for and hold[0] > mean[0]:
            mode.limits.append(
                "It holds the load while it rests, so resting does not cool the motor."
            )
        elif duty.rests_for:
            share_squared = reserve**2
            reserve = reserve / np.sqrt(peak_share(duty, tau))
            after = time_to(duty, share_squared, tau)
            mode = replace(mode, reserve=reserve)
        cycles = np.where(reserve < 1, after / motion.period, np.inf)
        return replace(mode, kind="heat", cycles=cycles)

    def _gearbox(self) -> Mode:
        """The torque through the motor's own gearbox, against what its maker allows."""
        ctx, motion, drive = self.ctx, self.ctx.motion, self.drive
        peak = self._demand(motion.peaks.effort, motion.peaks.jammed, self.lost).max(axis=1)
        going = ~motion.jammed
        effort = self._demand(motion.effort, motion.jammed, self.even)
        mean = effort.sum(axis=1) / np.maximum(going.sum(axis=1), 1)
        reserve = np.full_like(peak, np.inf)
        figures, inputs = {}, []
        for limit, need, when, word in (
            (drive.gearbox_steady, mean, "steady", "all the time"),
            (drive.gearbox_peak, peak, "peak", "for a moment"),
        ):
            if limit is None:
                continue
            most = ctx.sampler.draw(f"drive.gearbox_{when}", limit)
            with np.errstate(divide="ignore", invalid="ignore"):
                here = np.where(need == 0, np.inf, most / need)
            if here[0] < reserve[0]:
                worst = f"{_said(need[0], self.unit)} {word}, of {_said(most[0], self.unit)}"
            reserve = np.minimum(reserve, here)
            figures[f"{when} demand"] = (float(need[0]), self.unit)
            figures[f"gearbox takes {word}"] = (float(most[0]), self.unit)
            inputs.append(f"drive.gearbox_{when}")
        if not np.isfinite(reserve[0]):
            say = "the motor's gearbox has nothing to push against"
        elif reserve[0] < 1:
            say = f"the motor's gearbox is asked for {worst.replace(', of', ', and takes')}"
        else:
            say = f"the motor's gearbox takes {_times(reserve[0])} times what it is asked for"
        need = float(peak[0])
        return Mode(
            "drive.gearbox",
            "drive",
            "motor",
            "works",
            "motor's gearbox is overloaded",
            reserve,
            overload_cycles(reserve),
            "limit of the gearbox / torque needed, the lesser of all the time and for a moment",
            figures=figures,
            limits=["The maker's limits are advice on wear, not a point of sudden breaking."],
            inputs=inputs,
            fixes=self._bigger_gearbox(reserve, need),
            say=say,
        )

    def _bigger_gearbox(self, reserve, need: float) -> list[Suggestion]:
        if not reserve[0] < 1:
            return []
        why = "a motor with a stronger gearbox, or less load"
        return [Suggestion("drive.gearbox_peak", "increase", None, None, "", why)]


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


def _own_bearing(ctx: Context) -> list[str]:
    """What to say where the motor's own shaft is the driven joint and nothing describes it."""
    name = ctx.mech.drive.joint
    if _linear(ctx) or name in ctx.mech.interfaces or name not in ctx.motion.frictionless:
        return []
    return [
        f"Friction at {name} is left out: it is taken to be the motor's own bearing, which its "
        "rated torque allows for already."
    ]


def _unplaced_push(ctx: Context, missed: list[NotAssessed]) -> None:
    """Where a sliding drive pushes decides whether it locks, so it is not passed without."""
    drive = ctx.mech.drive
    if not _linear(ctx) or drive.at is not None:
        return
    iface, mu = ctx.mech.interfaces.get(drive.joint), ctx.motion.mu.get(drive.joint)
    path = ctx.motion.path
    body = plain(path.link.pushed() if path else ctx.mech.joints[drive.joint].child)
    reason = f"where the motor pushes {body} is not given"
    if iface and iface.kind == "slider" and "length" in iface.dims and mu is not None:
        length = iface.dims["length"].nominal
        offset = length / (2 * mu[0])
        if offset >= FAR * length:  # nobody pushes that far beside it
            return
        beside = _said(offset, "mm")
        reason += f", and more than {beside} beside {plain(drive.joint)} it locks"
    # Ahead of the other gaps, as the verdict gives the first one as its reason.
    missed.insert(
        0, NotAssessed("drive", "where the drive pushes", reason, ("[drive] at",), works=True)
    )


def _jam(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    """How near friction is to locking the mechanism, at any force."""
    motion, peaks, drive = ctx.motion, ctx.motion.peaks, ctx.mech.drive
    if drive is None:
        return
    _unplaced_push(ctx, missed)
    own = [drive.joint] if _own_bearing(ctx) else []
    loose = [name for name in motion.frictionless if name not in own]
    if loose:
        missed.append(
            NotAssessed(
                "drive",
                "friction locks the mechanism",
                f"no friction value at {_names(loose)}, which moves under load",
                tuple(f"[joint.{name}] with its type and sizes" for name in loose),
                works=True,
            )
        )
    lock, jammed = motion.lock, peaks.jammed.any(axis=1)
    if lock is None and not jammed.any():
        return
    if lock:
        mu = motion.mu[lock.joint]
        reserve = lock.factor * mu[0] / np.maximum(mu, 1e-12)
        reserve = np.where(jammed, np.minimum(reserve, 0.99), np.maximum(reserve, 1.0))
    else:
        reserve = np.where(jammed, 0.0, np.inf)
    # Where the nominal case locks, or the first sample that does.
    first = None
    if jammed.any():
        sample = int(np.argmax(jammed))
        first = float(peaks.drive[int(np.argmax(peaks.jammed[sample]))])
    position = lock.drive if lock and not jammed[0] else first
    unit = _units(ctx)[0]
    shown = position / parse_unit(unit)[0]
    if drive.mode == "continuous" and unit == "deg":
        shown %= 360
    where = f"at {shown:.3g} {unit}"
    figures = {}
    if first is not None:
        figures["first jammed position"] = (first, unit)
    if jammed[0]:
        say = f"friction locks it {where}"
    elif lock:
        say = f"{max(lock.factor - 1, 0.01):.0%} more friction would lock it"
    else:
        say = f"friction may lock it {where}"
    if lock:
        figures["friction that locks it, times that taken"] = (lock.factor, "")
    modes.append(
        Mode(
            "drive.jam",
            "drive",
            "mechanism",
            "works",
            "friction locks the mechanism",
            reserve,
            overload_cycles(reserve),
            "solver: the factor on every friction coefficient at which no finite drive effort "
            "balances the friction forces",
            figures=figures | _offset(ctx),
            limits=_own_bearing(ctx),
            inputs=[k for k in ctx.sampler.records if k.endswith(".friction")],
            fixes=_unlock(ctx, lock, jammed[0]),
            say=say,
            at=(position, unit, drive.joint),
        )
    )


def _offset(ctx: Context) -> dict:
    """For a driven slider, how far beside it a push can be before no force moves it."""
    name = ctx.mech.drive.joint
    iface, mu = ctx.mech.interfaces.get(name), ctx.motion.mu.get(name)
    if not (iface and iface.kind == "slider" and "length" in iface.dims and mu is not None):
        return {}
    return {"largest offset of the push": (iface.dims["length"].nominal / (2 * mu[0]), "mm")}


def _unlock(ctx: Context, lock: Lock | None, jams: bool) -> list[Suggestion]:
    if lock is None:
        why = "lubricate or change materials, or lengthen the sliding guides"
        return [Suggestion("friction", "decrease", None, None, "", why)] if jams else []
    name = lock.joint
    if not lock.tilting:
        why = f"grease {name}, or change its materials"
        return [Suggestion(f"{name}.friction", "decrease", None, None, "", why)]
    now = ctx.mech.interfaces[name].dims["length"].nominal * 1000
    to = float(f"{now * WANTED / lock.factor:.2g}")
    why = f"friction at {name} comes mostly from tilting, and a longer guide tilts less"
    if name == ctx.mech.drive.joint:
        near = now / (3 * ctx.motion.mu[name][0])
        why += f"; or push within {near:.2g} mm of the rail"
    return [Suggestion(f"{name}.length", "increase", now, to, "mm", why)]


def _names(names: list[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
