"""Turns the failure modes of every sample into one answer to "what fails first?"."""

from __future__ import annotations

import numpy as np

from .checks.base import Context
from .results import Influence, Mode, NotAssessed, Ranking, Standing

SHUFFLES = 200
CLEAR, LEANING = 0.7, 0.45  # share of samples in which the first failure has to lead
LEVELS = ("clear", "leaning", "too close to call")


def rank(ctx: Context, modes: list[Mode], not_assessed: list[NotAssessed]) -> Ranking:
    n = ctx.sampler.n
    # Sample 0 is the nominal case, so it is left out of the shares when there are others.
    use = slice(1, None) if n > 1 else slice(None)
    if not modes:
        verdict = "Nothing could be assessed."
        if not_assessed:
            verdict = f"Nothing could be assessed. {_missing(len(not_assessed))}"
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
            lead_share=float(np.mean(leads[among] == i)),
            fail_share=float(np.mean(fails[i])),
            reserve=_range(reserve[i]),
            life=_range(cycles[i] * period),
        )
        for i, mode in enumerate(modes)
    ]
    standings.sort(key=lambda s: (-s.lead_share, -s.fail_share, s.reserve[1]))

    leader = standings[0]
    share, sure = leader.lead_share, max(survive, 1 - survive)
    wanted = ctx.mech.duty.life.nominal
    label = _label(leader.mode)
    close = len(standings) > 1 and share < LEANING
    other = f"{_label(standings[1].mode)}" if close else ""
    # How sure the claim in the verdict is, as a place in LEVELS.
    level = 0 if sure >= 0.9 else 1 if sure >= 0.65 else 2
    if survive <= 0.5:
        level = max(level, 0 if share >= CLEAR else 1 if share >= LEANING else 2)
    confidence = "nominal values only" if n == 1 else LEVELS[level]

    if survive <= 0.5 or (sure < 0.65 and n > 1):
        failing = f"something fails within the wanted {_length(wanted)}"
        if n > 1:
            failing += f" in {_percent(1 - survive)} of samples"
        if survive > 0.5:
            verdict = f"It could go either way: {failing}. Nearest its limit is {label}"
            verdict += f", or {other}." if close else "."
        else:
            time = leader.life[1]
            if time > wanted:  # it lasts in most samples, so take those where it comes first
                time = _range(
                    cycles[modes.index(leader.mode)][(leads == modes.index(leader.mode)) & among]
                    * period
                )[1]
            if sure < 0.65 and n > 1:
                verdict = f"It could go either way: {failing}. First to fail is then most likely "
            elif close:
                verdict = "Too close to call which fails first: "
            else:
                verdict = "Most likely to fail first: "
            verdict += f"{label}, {_duration(time)}"
            if n > 1:
                verdict += f" (first in {_percent(share)} of the samples where something fails)"
            if close:
                verdict += f", or {other} ({_percent(standings[1].lead_share)})"
            verdict += "."
            if sure >= 0.65 and n > 1:
                verdict += f" {failing[0].upper()}{failing[1:]}."
    else:
        with_values = "with nominal values only" if n == 1 else f"in {_percent(survive)} of samples"
        verdict = f"Nothing assessed is likely to fail within the wanted {_length(wanted)}"
        verdict += f" (survives {with_values})"
        if share:
            verdict += f"; nearest its limit is {label}, which {_margin(leader.reserve[1])}"
        if share and close:
            verdict += f", or {other}, which {_margin(standings[1].reserve[1])}"
        verdict += "."
    if not_assessed:
        verdict += f" {_missing(len(not_assessed))}"

    influences = _influences(ctx, modes, use, leads, survives)
    return Ranking(verdict, confidence, survive, standings, influences, list(not_assessed))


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


def _label(mode: Mode) -> str:
    return f"{mode.title} ({mode.where})"


def _percent(share: float) -> str:
    return "more than 99%" if 0.99 < share < 1 else f"{share:.0%}"


def _length(seconds: float) -> str:
    value, unit = (seconds / 3600, "hour") if seconds >= 3600 else (seconds / 60, "minute")
    text = f"{value:.0f}" if value >= 10 else f"{value:.2g}"
    return f"{text} {unit}{'' if text == '1' else 's'}"


def _duration(seconds: float) -> str:
    if seconds == 0:
        return "on the first cycle"
    if seconds < 60:
        return "after less than a minute of running"
    return f"after about {_length(seconds)} of running"


def _margin(reserve: float) -> str:
    if reserve > 10:
        return "could take more than 10 times the load"
    return f"could take about {reserve:.1f} times the load"


def _missing(count: int) -> str:
    if count == 1:
        return "1 thing could not be assessed, and it could fail earlier."
    return f"{count} things could not be assessed, and one of those could fail earlier."
