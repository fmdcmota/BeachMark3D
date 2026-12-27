"""Turns the failure modes of every sample into one answer to "what fails first?"."""

from __future__ import annotations

import numpy as np

from .checks.base import Context
from .results import Influence, Mode, NotAssessed, Ranking, Standing

SHUFFLES = 20


def rank(ctx: Context, modes: list[Mode], not_assessed: list[NotAssessed]) -> Ranking:
    n = ctx.sampler.n
    # Sample 0 is the nominal case, so it is left out of the shares when there are others.
    use = slice(1, None) if n > 1 else slice(None)
    if not modes:
        verdict = "Nothing could be assessed."
        if not_assessed:
            verdict = f"Nothing could be assessed. {_missing(len(not_assessed))}"
        influences = _influences(ctx, modes, use, None)
        return Ranking(verdict, "too close to call", 0.0, [], influences, list(not_assessed))

    reserve = np.stack([m.reserve for m in modes])[:, use]
    cycles = np.stack([m.cycles for m in modes])[:, use]
    fails = reserve < 1

    # First to fail: fewest cycles, then lowest reserve, as the load builds up.
    when = np.where(fails, cycles, np.inf)
    tied = fails & (when == when.min(axis=0))
    survives = ~fails.any(axis=0)
    first = np.where(survives, -1, np.where(tied, reserve, np.inf).argmin(axis=0))
    nearest = np.where(np.isinf(reserve.min(axis=0)), -1, reserve.argmin(axis=0))

    period = ctx.motion.period
    standings = [
        Standing(
            mode,
            first_share=float(np.mean(first == i)),
            nearest_share=float(np.mean(nearest == i)),
            fail_share=float(np.mean(fails[i])),
            reserve=_range(reserve[i]),
            life=_range(cycles[i] * period),
        )
        for i, mode in enumerate(modes)
    ]
    standings.sort(key=lambda s: (-s.first_share, -s.nearest_share, s.reserve[1]))
    survive = float(np.mean(survives))

    failing = survive <= 0.5
    basis = "first_share" if failing else "nearest_share"
    order = sorted(standings, key=lambda s: -getattr(s, basis))
    total = sum(getattr(s, basis) for s in order)
    part = getattr(order[0], basis) / total if total else 0.0
    confidence = "clear" if part >= 0.7 else "leaning" if part >= 0.45 else "too close to call"

    if n == 1:
        confidence = "nominal values only"

    leader = order[0]
    close = confidence == "too close to call" and len(order) > 1
    label = _label(leader.mode)
    if failing:
        i = modes.index(leader.mode)
        time = _duration(_range(cycles[i][first == i] * period)[1])
        share = _share(leader.first_share, n)
        if close:
            other = order[1]
            verdict = (
                f"Too close to call which fails first: {label} ({share}, {time}) "
                f"or {_label(other.mode)} ({_share(other.first_share, n)})."
            )
        else:
            verdict = f"Most likely to fail first: {label}, {share}, {time}."
    else:
        life = _length(ctx.mech.duty.life.nominal)
        lead = f"Nothing assessed is likely to fail within the wanted {life}"
        lead += f" ({_share(survive, n, 'survives ')})"
        if total == 0:
            verdict = f"{lead}."
        else:
            names = f"{label}, which {_margin(leader.reserve[1])}"
            if close:
                other = order[1]
                names += f", or {_label(other.mode)}, which {_margin(other.reserve[1])}"
            verdict = f"{lead}; nearest its limit is {names}."
    if not_assessed:
        verdict += f" {_missing(len(not_assessed))}"

    outcome = np.where(survives, len(modes) + nearest + 1, first)
    influences = _influences(ctx, modes, use, outcome)
    return Ranking(verdict, confidence, survive, standings, influences, list(not_assessed))


def _range(x: np.ndarray) -> tuple[float, float, float]:
    """5th, 50th and 95th percentiles without interpolating, so that inf is safe."""
    s = np.sort(x)
    low, mid, high = (float(s[int(round(q * (len(s) - 1)))]) for q in (0.05, 0.5, 0.95))
    return low, mid, high


def _influences(ctx, modes, use, outcome) -> list[Influence]:
    """How far the outcome moves between the low and high thirds of each input.

    `outcome` codes each sample: a mode's index if it fails first, else M for "nothing
    is near" or M + 1 + index for "survives, this mode is nearest".
    """
    m = len(modes)
    out = []
    for key, record in ctx.sampler.records.items():
        influence = Influence(key, record.value, 0.0)
        out.append(influence)
        x = record.samples[use]
        third = len(x) // 3
        if outcome is None or third == 0 or np.ptp(x) == 0:
            continue
        order = np.argsort(x, kind="stable")
        low, high = outcome[order[:third]], outcome[order[-third:]]

        both = np.concatenate([low, high])
        rng = np.random.default_rng(0)
        noise = []
        for _ in range(SHUFFLES):
            mixed = rng.permutation(both)
            noise.append(_distance(mixed[:third], mixed[third:], 2 * m + 1))
        influence.shift = float(max(_distance(low, high, 2 * m + 1) - np.mean(noise), 0.0))

        def top(codes):
            code = int(np.bincount(codes).argmax())
            if code == m:
                return ""
            return modes[code if code < m else code - m - 1].id

        influence.first_if_low, influence.first_if_high = top(low), top(high)
    out.sort(key=lambda i: (-i.shift, not i.value.assumed, i.key))
    return out


def _distance(a: np.ndarray, b: np.ndarray, codes: int) -> float:
    """Total variation distance between the outcomes of two groups of equal size."""
    diff = np.bincount(a, minlength=codes) - np.bincount(b, minlength=codes)
    return 0.5 * np.abs(diff).sum() / len(a)


def _label(mode: Mode) -> str:
    return f"{mode.title} ({mode.where})"


def _share(share: float, n: int, verb: str = "") -> str:
    if n == 1:
        return f"{verb}with nominal values only"
    percent = "more than 99%" if 0.99 < share < 1 else f"{share:.0%}"
    return f"{verb}in {percent} of samples"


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
