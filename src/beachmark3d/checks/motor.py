"""Whether the motor or servo can make the motion: its torque, speed, travel and heating.

A motor whose speed with no load is given loses torque in a straight line, from the torque
at standstill to nothing at that speed.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..kinematics import nut_lead, screw_nuts, thread_problem
from ..model import Origin
from ..results import MissingInput, Mode, NotAssessed, Suggestion
from ..units import parse_unit
from .base import Context, overload_cycles
from .gear import tooth_friction

WANTED = 1.5  # reserve a bigger or faster motor should give
WORTH_SAYING = 0.1  # share of the drive's work lost at one place
FLATTERS = (
    "The motor is taken to give the same torque at every speed, which flatters it. Its speed "
    "and heating are not checked, nor its start unless static_friction is given. Give "
    "motor_speed, its speed with no load."
)


def check_motor(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    drive = ctx.mech.drive
    if drive and drive.no_load:
        modes.append(_too_slow(ctx))
    if drive:
        _travel(ctx, modes, missed)
    _Torque(ctx).check(modes, missed)
    _jam(ctx, modes)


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
    return Mode(
        "drive.speed",
        "drive",
        "motor",
        "function",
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
    )


def _travel(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> None:
    drive = ctx.mech.drive
    if drive.travel is None:
        if drive.servo:
            missed.append(
                NotAssessed(
                    "drive",
                    "how far the servo can turn",
                    "the drive is a servo and its travel is not given, so it is assumed to "
                    "reach the whole motion",
                    ("drive.motor_travel",),
                )
            )
        return
    unit = _units(ctx)[0]
    forever = drive.mode == "continuous"
    asked = np.inf if forever else abs(drive.stop - drive.start)
    reserve = np.full(ctx.sampler.n, drive.travel / asked)
    figures = {"travel of the motor": (drive.travel, unit)}
    if not forever:
        figures = {"travel asked": (float(asked), unit), **figures}
    if reserve[0] < 1:
        if forever:
            fraction = drive.travel / abs(drive.speed) / ctx.motion.period
        else:
            fraction = np.arccos(1 - 2 * drive.travel / asked) / (2 * np.pi)
        design = _design_position(ctx) if forever else 0.0
        figures |= _where(ctx, _position(drive, fraction, design), fraction)
    modes.append(
        Mode(
            "drive.travel",
            "drive",
            "motor",
            "function",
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
                )
            )
            return
        if drive is None or drive.effort is None:
            why = "the torque or force the motor can give is not given"
            missed.append(NotAssessed("drive", "motor stalls", why, (limit_name,)))
            return
        self.have = ctx.sampler.draw("drive.effort", drive.effort)
        self.unit = drive.effort.unit or ("N" if self.linear else "N*m")
        self.limit_name = limit_name
        self._gear_friction()
        modes.append(self._stall())
        if ctx.motion.start:
            modes.append(self._start())
        if drive.rated and not self.linear:
            modes.append(self._heat())

    def _gear_friction(self) -> None:
        """Effort spent on friction between gear teeth, which the solver leaves out."""
        ctx, motion = self.ctx, self.ctx.motion
        rate = np.abs((motion.slip if self.linear else motion.spin)[self.drive.joint])
        self.lost, self.limits, self.rubbed, self.teeth = 0.0, [], [], {}
        for mesh in ctx.mech.gears.values():
            try:
                power, key = tooth_friction(ctx, mesh)
            except MissingInput as e:
                why = f"Friction between the teeth of {mesh.name} is left out: {e.reason}."
                self.limits.append(why)
                continue
            self.lost = self.lost + power / np.maximum(rate, 1e-9 + 1e-3 * rate.max())
            self.teeth[mesh.name] = float(np.mean(power[0]))
            self.rubbed.append(key)
        if self.rubbed:
            share = float(np.max(self.lost[0]))
            unit = "N" if self.linear else "N*m"
            self.limits.append(
                f"Includes {share:.2g} {unit} for friction between dry gear teeth, added after "
                "the loads were found."
            )
            # For each step and end of `peaks`, and for each step alone.
            self.lost, self.even = self.lost[:, motion.beside], self.lost
        else:
            self.even = 0.0

    def _demand(self, effort, jammed, lost):
        return np.where(jammed, 0.0, np.abs(np.where(jammed, 0.0, effort)) + lost)

    def _mode(self, name, title, reserve, method, figures, limits, inputs, fixes):
        if self.drive.rated or self.drive.static.origin is Origin.USER:
            fixes += self._less_friction(reserve)
        return Mode(
            f"drive.{name}",
            "drive",
            "motor",
            "function",
            title,
            reserve,
            overload_cycles(reserve),
            method,
            figures=figures,
            limits=limits,
            inputs=["drive.effort", *dict.fromkeys(inputs + self.frictions + self.rubbed)],
            fixes=fixes,
        )

    def _bigger(self, reserve, need, why) -> list[Suggestion]:
        """A motor with `WANTED` times `need`, the nominal effort that stops this one."""
        if not reserve[0] < WANTED:
            return []
        scale = parse_unit(self.unit)[0]
        now, to = float(self.have[0] / scale), _round_up(WANTED * need / scale)
        return [Suggestion(self.limit_name, "increase", now, to, self.unit, why)]

    def _less_friction(self, reserve) -> list[Suggestion]:
        """Name the joint or mesh where friction takes most of the drive's work."""
        motion = self.ctx.motion
        if not reserve[0] < WANTED or motion.jammed[0].any():
            return []
        speed = (motion.slip if self.linear else motion.spin)[self.drive.joint]
        even = self.even if np.ndim(self.even) == 0 else self.even[0]
        given = motion.effort[0] * speed
        work = np.mean(np.maximum(given + even * np.abs(speed), 0.0))
        lost = {k: float(np.mean(v)) for k, v in motion.friction_power.items()} | self.teeth
        if not lost or work <= 0:
            return []
        where = max(lost, key=lost.get)
        share = min(lost[where] / work, 1.0)
        if share < WORTH_SAYING:
            return []
        why = (
            f"friction at {where} takes {share:.0%} of the work the motor does: lubricate it, "
            "change the materials or fit a bearing"
        )
        return [Suggestion(f"{where}.friction", "decrease", None, None, "", why)]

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
        jammed = peaks.jammed.any(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            # A jam is its own failure, so it is not counted as a stall as well.
            reserve = np.where(jammed | (need == 0), np.inf, self.have / need)
        figures["peak demand"] = (float(effort[0].max()), self.unit)
        figures["available"] = (self.have[0], self.unit)
        method = "available motor effort / peak effort over one cycle (solver)"
        # A bigger motor does not free a jam, so none is suggested for one.
        why = f"gives the motor {WANTED} times the peak demand"
        fixes = [] if jammed[0] else self._bigger(reserve, need[0], why)
        if drive.no_load:
            method = "motor torque left at each speed / torque needed there, the least of them"
            t = int(np.argmax(effort[0] / derate[0]))
            figures |= {
                "demand there": (float(effort[0, t]), self.unit),
                "available there": (float(self.have[0] * derate[0, t]), self.unit),
                "speed there": (float(abs(velocity[t])), _units(self.ctx)[1]),
                **_where(self.ctx, peaks.drive[t], peaks.time[t] / motion.period % 1),
            }
            spare = 1 - WANTED * effort[0] / self.have[0]
            if fixes and spare.min() > 0:
                slow = np.where(pushing[0], np.abs(velocity) / (top[0] * spare), 0.0).max()
                if slow > 1:
                    said = "leaves the motor more of its torque"
                    fixes.append(_slower(drive, slow, self.linear, said))
        return self._mode("stall", "motor stalls", reserve, method, figures, limits, inputs, fixes)

    def _start(self) -> Mode:
        motion, drive = self.ctx.motion, self.drive
        start, peaks = motion.start, motion.peaks
        factor = self.ctx.sampler.draw("drive.static_friction", drive.static)
        lost = 0.0
        if self.rubbed:
            near = [int(np.argmin(np.abs(peaks.time - t))) for t in start.time]
            lost = self.lost[:, near] * factor[:, None]
        effort = self._demand(start.effort, start.jammed, lost)
        need = effort.max(axis=1)
        running = motion.peaks.jammed.any(axis=1)
        stuck = start.jammed.any(axis=1) & ~running
        with np.errstate(divide="ignore", invalid="ignore"):
            reserve = np.where(
                stuck, 0.0, np.where(running | (need == 0), np.inf, self.have / need)
            )
        t = int(np.argmax(start.jammed[0] if stuck[0] else effort[0]))
        figures = {"available": (self.have[0], self.unit)}
        if not start.jammed[0, t]:
            figures["demand to start"] = (float(effort[0, t]), self.unit)
        figures |= _where(self.ctx, start.drive[t], start.time[t] / start.period)
        limits = ["Friction at rest is taken as static_friction times the friction in motion."]
        if drive.mode == "continuous":
            limits.append("Taken where the design stands. It could stop in a worse place.")
        why = f"gives the motor {WANTED} times the effort to start"
        fixes = [] if stuck[0] else self._bigger(reserve, need[0], why)
        return self._mode(
            "start",
            "friction at rest locks it" if stuck[0] else "motor cannot start it",
            reserve,
            "motor effort at standstill / effort to break away, with the friction of rest",
            figures,
            limits,
            ["drive.static_friction"],
            fixes,
        )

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
        )
        # Heating goes with the torque squared, and warms up to its final value in time.
        tau = self.ctx.sampler.draw("drive.warm_up", drive.warm_up)
        with np.errstate(divide="ignore", invalid="ignore"):
            after = -tau * np.log1p(-(np.minimum(reserve, 1.0) ** 2))
        cycles = np.where(reserve < 1, after / motion.period, np.inf)
        return replace(mode, kind="heat", cycles=cycles)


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


def _jam(ctx: Context, modes: list[Mode]) -> None:
    peaks = ctx.motion.peaks
    if not peaks.jammed.any():
        return
    jammed = peaks.jammed.any(axis=1)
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
            figures={"first jammed position": (float(peaks.drive[step]), _units(ctx)[0])},
            inputs=[k for k in ctx.sampler.records if k.endswith(".friction")],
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
