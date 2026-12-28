"""Starts and stops: `[duty] starts`, the number in an hour of running.

At each start the load comes on and at each stop it goes off again. For a part whose stress
is steady while the machine runs, that is the only swing it has. Each start and stop is one
stress cycle from the stress at rest (none, or a screw's preload) out to the highest and
the lowest stress of the running machine, on the same Goodman and Basquin lines as the
fatigue check, and its damage is added to that of running (Miner's rule).

Weight still on a stopped machine is taken off too, which can only make this worse.
Gear teeth and bearings get nothing more: a tooth already goes from no load to full load
at every pass, and a bearing's rating life counts turns.
"""

from __future__ import annotations

import numpy as np

from .cases import join
from .checks.base import goodman

FEW = 1000  # under this many starts, the S-N line is not to be trusted


def added(ctx, reserve, life, low, high, fatigue, slope, ultimate, rest=0.0):
    """`reserve` and `life` (in mechanism cycles) of running, with the starts added.

    `low`, `high` are the stresses of the running machine and `rest` the stress when it
    stands. All arrays broadcast to the shape of `reserve`.
    """
    starts = ctx.mech.duty.starts
    if not starts:
        return reserve, life
    wanted = starts * ctx.mech.duty.life.nominal / 3600
    swing = np.minimum(low, rest), np.maximum(high, rest)
    again, count = goodman(*swing, fatigue, slope, ultimate, wanted)
    again, count = np.broadcast_to(again, reserve.shape), np.broadcast_to(count, reserve.shape)
    other = count * 3600 / starts / ctx.motion.period  # in mechanism cycles
    wanted = ctx.cycles_wanted
    return join("fatigue", [reserve, again], [life, other], [1.0, 1.0], slope, wanted)


def noted(ctx, modes) -> None:
    """Say on each fatigue result what was done with the starts."""
    duty = ctx.mech.duty
    if not duty or not duty.starts:
        return
    wanted = duty.starts * duty.life.nominal / 3600
    said = (
        f"{duty.starts:.3g} starts and stops in an hour are counted, {wanted:.3g} in all, each "
        "as the load coming on from nothing and going off again."
    )
    if duty.runs_for and abs(duty.starts * duty.runs_for / 3600 - 1) < 1e-6:
        said = said.replace("are counted", "are counted, one for each run")
    for mode in modes:
        if mode.kind == "fatigue" and not mode.id.endswith((".bearing_life",)):
            if ".tooth" in mode.id or mode.where in ctx.mech.gears:
                continue
            mode.limits.append(said)
            if wanted < FEW:
                mode.limits.append(
                    "That is few cycles for this S-N line, which starts at about a thousand."
                )
