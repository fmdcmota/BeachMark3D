"""Tries each suggested change on the whole mechanism before the report gives it.

The formula behind a suggestion looks at one failure alone. A wider bar can buckle the
other way, and a thicker pin rubs harder and can stall the motor. So the new size is put
in, the loads are solved again and every check is run again, all at nominal values.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from .checks.base import Context
from .checks.fastener import COARSE
from .checks.run import run_checks
from .model import Mechanism, Origin, Value
from .results import Mode, Standing, Suggestion
from .sampling import Sampler
from .solver import SolveError, solve
from .units import parse_unit

LOOKED_AT = 8  # places in the ranking
HELPED = 3  # failures to give changes for
GOAL = 1.5  # reserve a change should reach
NEAR = 0.97 * GOAL  # sizes are rounded, so a little less will do
MOVES = ("teeth_a", "teeth_b", "module", "pressure_angle")  # gear sizes that change the motion


def _changed(mech: Mechanism, parameter: str, unit: str, size: float) -> Mechanism | None:
    """The mechanism with one size changed, or None if the size is not one it has."""
    where, _, name = parameter.rpartition(".")
    value = Value(size * parse_unit(unit)[0] if unit else size, unit, Origin.USER)
    if parameter in ("drive.motor_torque", "drive.motor_force") and mech.drive:
        return replace(mech, drive=replace(mech.drive, effort=value))
    for group in ("interfaces", "gears", "contacts", "members"):
        items = getattr(mech, group)
        if where in items:
            item = replace(items[where], dims={**items[where].dims, name: value})
            return replace(mech, **{group: {**items, where: item}})
    return None


def _away(size: float, now: float) -> float:
    """`size` to two figures, rounded away from `now`."""
    step = 10.0 ** (np.floor(np.log10(size)) - 1)
    turn = np.ceil if size > now else np.floor
    return float(f"{turn(round(size / step, 6)) * step:.6g}")


def _fmt(x: float) -> str:
    return "over 100" if x > 100 else f"{x:.2g}"


class _Trials:
    """Nominal reserves of the mechanism as it is, and with sizes changed."""

    def __init__(self, ctx: Context, standings: list[Standing], steps: int):
        self.ctx, self.steps = ctx, steps
        self.before = {s.mode.id: float(s.mode.reserve[0]) for s in standings}
        self.seen: dict[tuple[str, float], dict[str, Mode] | None] = {}

    def with_size(self, fix: Suggestion, size: float) -> dict[str, Mode] | None:
        """Every failure mode with that size, or None if the change cannot be made."""
        key = (fix.parameter, size)
        if key not in self.seen:
            mech = _changed(self.ctx.mech, fix.parameter, fix.unit, size)
            path = None if fix.parameter.endswith(MOVES) else self.ctx.motion.path
            try:
                self.seen[key] = mech and self._modes(mech, path)
            except SolveError:
                self.seen[key] = None
        return self.seen[key]

    def _modes(self, mech: Mechanism, path) -> dict[str, Mode]:
        sampler = Sampler(0)
        motion = solve(mech, sampler, self.ctx.library, self.steps, path)
        found, _ = run_checks(Context(mech, motion, sampler, self.ctx.library))
        return {m.id: m for m in found}

    def of(self, mode: Mode, fix: Suggestion) -> Suggestion | None:
        """The suggestion with what came of it, or None if it does not help."""
        if fix.now is None or fix.to is None:
            return fix  # advice without a size, such as grease
        where, _, name = fix.parameter.rpartition(".")
        item = self.ctx.mech.interfaces.get(where)
        standard = item and item.kind == "screw" and name == "d"
        if standard:
            sizes = [s for s in COARSE if s >= fix.to - 1e-9][:3]
        else:  # what was suggested, then further the same way
            sizes = [fix.to]
            sizes += [_away(fix.now * (fix.to / fix.now) ** p, fix.now) for p in (1.4, 2.2)]
        best = None
        for size in sizes:
            best = self._better(best, mode, fix, size)
            if best and best[0] >= NEAR:
                break
        # The formula ignores what else the size changes, so it can go too far.
        if best and best[0] > 1.2 * GOAL and not standard:
            near, far = fix.now, best[1]
            for _ in range(3):
                size = _away((near * far) ** 0.5, fix.now)
                tried = self._better(None, mode, fix, size)
                if tried and tried[0] >= NEAR:
                    best, far = tried, size
                else:
                    near = size
        if best is None:
            return None
        got, size, after = best
        old = self.before[mode.id]
        weakest = min(float(m.reserve[0]) for m in after.values())
        if got < 1.1 * old or weakest < 0.99 * min(self.before.values()):
            return None
        result = f"Tried: the reserve goes from {_fmt(old)} to {_fmt(got)}"
        if got < NEAR:
            result += ", not enough on its own"
        return replace(fix, to=size, result=f"{result}{self._harm(mode, after)}.")

    def _better(self, best, mode: Mode, fix: Suggestion, size: float):
        """The better of `best` and this size, each as (reserve, size, every mode)."""
        after = self.with_size(fix, size)
        if not after or mode.id not in after:
            return best
        got = float(after[mode.id].reserve[0])
        return (got, size, after) if best is None or got > 1.1 * best[0] else best

    def _harm(self, mode: Mode, after: dict[str, Mode]) -> str:
        """The failure brought closest by the change, if it is now worth worrying about."""
        worse = [
            m
            for m in after.values()
            if m.id != mode.id and m.reserve[0] < min(GOAL, 0.9 * self.before.get(m.id, np.inf))
        ]
        if not worse:
            return ""
        m = min(worse, key=lambda m: m.reserve[0])
        was = f" from {_fmt(self.before[m.id])}" if m.id in self.before else ""
        return f", but '{m.title}' ({m.where}) falls{was} to {_fmt(float(m.reserve[0]))}"


def try_changes(ctx: Context, standings: list[Standing], steps: int) -> None:
    """Keep the suggestions that work, for the first few failures that have any."""
    trials, helped = _Trials(ctx, standings, steps), 0
    for place, standing in enumerate(standings):
        mode = standing.mode
        if place >= LOOKED_AT or helped == HELPED:
            mode.fixes = []
        tried = [trials.of(mode, fix) for fix in mode.fixes]
        mode.fixes = [fix for fix in tried if fix]
        helped += bool(mode.fixes)
