"""Turns the failure modes of every sample into one answer to "what fails first?"."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from . import names
from .checks.base import Context
from .results import Influence, Mode, NotAssessed, Ranking, Standing
from .works import judge

SHUFFLES = 200
CLEAR, LEANING = 0.7, 0.45  # share of samples in which the first failure has to lead
LEVELS = ("clear", "leaning", "too close to call")
MOVING = 100  # samples in which it moves that are enough to rank
NOT_RANKED = "Not ranked: the parts carry no known load until it moves."
# For failures whose reserve is not a factor on the load, by the end of the mode's id.
MARGINS = {
    "drives_back": "has {} times the friction it needs to hold",
    "hub_split": "has a strength {} times the stress from pressing it on",
    "shaft_yield": "has a strength {} times the stress from pressing it on",
}


def answer(ctx: Context, modes: list[Mode], not_assessed: list[NotAssessed]) -> Ranking:
    """Whether it works, then what fails first in the samples in which it moves at all."""
    works = judge(ctx, modes, not_assessed)
    parts = [m for m in modes if m.kind != "works"]
    jam = next((m.reserve < 1 for m in modes if m.id == "drive.jam"), None)
    moving = None
    if jam is not None and ctx.sampler.n > 1:
        moving = np.flatnonzero(~jam[1:]) + 1
    few = moving is not None and len(moving) < min(MOVING, ctx.sampler.n - 1)
    if few or ctx.motion.blocked or any(map(_no_loads, modes)):
        influences = [] if ctx.motion.blocked else _influences(ctx, [], slice(None), None, None)
        unsure = "too close to call"
        ranking = Ranking(NOT_RANKED, unsure, None, [], influences, list(not_assessed))
        ranking.note = NOT_RANKED
    else:
        ranking = rank(ctx, parts, not_assessed, moving)
        if works.once and ranking.standings:
            ranking.verdict = f"Once it moves: {ranking.verdict[0].lower()}{ranking.verdict[1:]}"
        if any(s.reserve[1] < 1 for s in ranking.standings):
            # What fails within the wanted life moves at first, and that is all it does.
            said = works.verdict.replace("It works, by", "It runs at first, by", 1)
            works = replace(works, verdict=said)
    ranking.works = works
    return ranking


def _no_loads(mode: Mode) -> bool:
    """Whether this failure leaves the loads on the parts unknown."""
    if mode.id == "motion.output":  # one that only travels short still moves
        return mode.reserve[0] == 0
    stops = mode.id in ("drive.jam", "motion.range") or mode.id.endswith(".mesh")
    return stops and mode.reserve[0] < 1


def rank(
    ctx: Context,
    modes: list[Mode],
    not_assessed: list[NotAssessed],
    use: np.ndarray | None = None,
) -> Ranking:
    """`use` picks the samples to count; all of them if it is None."""
    n = ctx.sampler.n
    # Sample 0 is the nominal case, so it is left out of the shares when there are others.
    if use is None:
        use = slice(1, None) if n > 1 else slice(None)
    if not modes:
        verdict = "No part could be checked for strength or wear."
        if not_assessed:
            verdict += f" {_missing(len(not_assessed))}"
        influences = _influences(ctx, modes, use, None, None)
        return Ranking(verdict, "too close to call", 0.0, [], influences, list(not_assessed))

    reserve = np.stack([m.reserve for m in modes])[:, use]
    cycles = np.stack([m.cycles for m in modes])[:, use]
    fails = reserve < 1

    # First to fail: fewest cycles, then lowest reserve, as the load builds up.
    when = np.where(fails, cycles, np.inf)
    tied = fails & (when == when.min(axis=0))
    survives = ~fails.any(axis=0)
    first = np.where(tied, reserve, np.inf).argmin(axis=0)
    # Where nothing fails, the one nearest to failing takes its place in the ranking.
    nearest = np.where(np.isinf(reserve.min(axis=0)), len(modes), reserve.argmin(axis=0))
    leads = np.where(survives, nearest, first)

    # Who leads is judged among the samples on the likelier side: those where something
    # fails, or those where nothing does. Mixing them would let a failure that is often near,
    # but seldom happens, pass for the one that happens first.
    period = ctx.motion.period
    survive = float(np.mean(survives))
    among = survives if survive > 0.5 else ~survives
    standings = [
        Standing(
            mode,
            lead_share=float(np.mean((leads == i) & among)),
            fail_share=float(np.mean(fails[i])),
            reserve=_range(reserve[i]),
            life=_range(cycles[i] * period),
        )
        for i, mode in enumerate(modes)
    ]
    standings.sort(key=lambda s: (-s.lead_share, -s.fail_share, s.reserve[1]))

    leader = standings[0]
    sure = max(survive, 1 - survive)
    share = leader.lead_share / sure  # among the samples on the likelier side
    wanted = ctx.mech.duty.life.nominal
    label = named(leader.mode)
    close = len(standings) > 1 and share < LEANING
    other = named(standings[1].mode) if close else ""
    # How sure the claim in the verdict is, as a place in LEVELS.
    level = 0 if sure >= 0.9 else 1 if sure >= 0.65 else 2
    if survive <= 0.5:
        level = max(level, 0 if share >= CLEAR else 1 if share >= LEANING else 2)
    lacking = any(e.loads_missing for e in not_assessed)
    if lacking:
        level = max(level, 1)  # never "clear" with a load left out
    confidence = "nominal values only" if n == 1 else LEVELS[level]

    first_after = None
    if survive <= 0.5 or (sure < 0.65 and n > 1):
        failing = f"something fails within the wanted {_length(wanted)}"
        if n > 1:
            failing += f" in {_percent(1 - survive)} of samples"
        if survive > 0.5:
            verdict = f"It could go either way: {failing}. Nearest its limit: {label}"
            verdict += f", or {other}." if close else "."
        else:
            # The time is that of the samples where this failure comes first.
            place = next(i for i, mode in enumerate(modes) if mode is leader.mode)
            first_after = _range(cycles[place][(leads == place) & among] * period)
            if sure < 0.65 and n > 1:
                verdict = f"It could go either way: {failing}. Most often first: "
            elif close:
                verdict = "Too close to call which fails first: "
            else:
                verdict = "Most likely to fail first: "
            verdict += f"{label}, {_duration(first_after, n > 1)}"
            if n > 1:
                verdict += f" (first in {_percent(leader.lead_share)} of samples)"
            if close:
                verdict += f", or {other} ({_percent(standings[1].lead_share)})"
            verdict += "."
            if sure >= 0.65 and n > 1:
                verdict += f" {failing[0].upper()}{failing[1:]}."
    else:
        with_values = "with nominal values only" if n == 1 else f"in {_percent(survive)} of samples"
        verdict = f"No failure is likely within the wanted {_length(wanted)}"
        verdict += f" (survives {with_values})"
        if share:
            verdict += (
                f"; nearest its limit: {label}, which {_margin(leader.mode, leader.reserve[1])}"
            )
        if share and close:
            verdict += f", or {other}, which {_margin(standings[1].mode, standings[1].reserve[1])}"
        verdict += "."
    if not_assessed:
        verdict += f" {_missing(len(not_assessed))}"
    if lacking:
        verdict += " Some loads are missing from these results, so they may be worse than shown."

    influences = _influences(ctx, modes, use, leads, survives)
    return Ranking(
        verdict, confidence, survive, standings, influences, list(not_assessed), first_after, close
    )


def _range(x: np.ndarray) -> tuple[float, float, float]:
    """5th, 50th and 95th percentiles without interpolating, so that inf is safe."""
    s = np.sort(x)
    low, mid, high = (float(s[int(round(q * (len(s) - 1)))]) for q in (0.05, 0.5, 0.95))
    return low, mid, high


def _influences(ctx, modes, use, leads, survives) -> list[Influence]:
    """How far the outcome moves between the low and high thirds of each input.

    The outcome of a sample is which mode leads, and whether anything fails.
    """
    codes = 2 * (len(modes) + 1)
    out = []
    for key, record in ctx.sampler.records.items():
        influence = Influence(key, record.value, 0.0)
        out.append(influence)
        x = record.samples[use]
        third = len(x) // 3
        if leads is None or third == 0 or np.ptp(x) == 0:
            continue
        order = np.argsort(x, kind="stable")
        low, high = order[:third], order[-third:]

        outcome = 2 * leads + survives
        both = np.concatenate([outcome[low], outcome[high]])
        rng = np.random.default_rng(0)
        noise = []
        for _ in range(SHUFFLES):
            mixed = rng.permutation(both)
            noise.append(_distance(mixed[:third], mixed[third:], codes))
        # Two random halves differ a little as well. Only a larger difference counts.
        moved = _distance(outcome[low], outcome[high], codes)
        influence.shift = float(moved - np.mean(noise)) if moved > max(noise) else 0.0

        def leader(some):
            i = int(np.bincount(leads[some]).argmax())
            return modes[i].id if i < len(modes) else ""

        influence.leads_if_low, influence.leads_if_high = leader(low), leader(high)
        influence.fails_if_low = float(1 - np.mean(survives[low]))
        influence.fails_if_high = float(1 - np.mean(survives[high]))
    out.sort(key=lambda i: (-i.shift, not i.value.assumed, i.key))
    return out


def _distance(a: np.ndarray, b: np.ndarray, codes: int) -> float:
    """Total variation distance between the outcomes of two groups of equal size."""
    diff = np.bincount(a, minlength=codes) - np.bincount(b, minlength=codes)
    return 0.5 * np.abs(diff).sum() / len(a)


def named(mode: Mode) -> str:
    name = names.of_failure(mode.where, mode.title, mode.id)
    return name[:1].lower() + name[1:]


def _percent(share: float) -> str:
    words = {"<1%": "less than 1%", ">99%": "more than 99%"}
    text = names.percent(share)
    return words.get(text, text)


def _length(seconds: float) -> str:
    value, unit = (seconds / 3600, "hour") if seconds >= 3600 else (seconds / 60, "minute")
    text = f"{value:.0f}" if value >= 10 else f"{value:.2g}"
    return f"{text} {unit}{'' if text == '1' else 's'}"


def _duration(times: tuple[float, float, float], several: bool) -> str:
    """When it happens, from the 5th, 50th and 95th percentile times in s."""
    _, seconds, latest = times
    typically = "typically " if several and latest > 0 else ""
    if seconds == 0:
        return f"{typically}on the first cycle"
    if seconds < 60:
        return f"{typically}after less than a minute"
    return f"{typically}after about {_length(seconds)}"


def _margin(mode: Mode, reserve: float) -> str:
    how = "more than 10" if reserve > 10 else f"about {reserve:.1f}"
    return MARGINS.get(mode.id.rsplit(".", 1)[-1], "could take {} times the load").format(how)


def _missing(count: int) -> str:
    if count == 1:
        return "1 thing could not be assessed, and it could fail earlier."
    which = "either" if count == 2 else "any of them"
    return f"{count} things could not be assessed, and {which} could fail earlier."
