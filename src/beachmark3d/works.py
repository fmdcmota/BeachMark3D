"""Whether the machine works at all, from the results of kind "works".

It comes before what fails first: a machine that does not move has no use for a long life.
"""

from __future__ import annotations

import re
from dataclasses import replace

import numpy as np

from . import names
from .checks.base import Context
from .checks.motor import _times
from .results import Check, Mode, NotAssessed, Works

CLOSE = 1.3  # a nominal reserve below this is "only just"
SOME = 0.05  # share of samples in which a failure is more than bad luck
MOST = 0.5  # from here on it does not work
SURE = 0.9  # and from here on not even "probably"
STATES = ("fails", "close", "passes")
# The order in which checks are named where they fail equally often.
ORDER = (
    "motion.range",
    "motion.output",
    "clash",
    "mesh",
    "drive.jam",
    "drive.speed",
    "drive.stall",
    "drive.start",
    "drive.gearbox",
    "fit",
)
# Failures after which "it won't move" is the word, rather than "it won't work".
STILL = ("drive.jam", "drive.stall", "drive.start", "mesh", "fit")
# Failures that leave it moving, so that the ranking says what breaks once they are cured.
CURABLE = (
    "drive.stall",
    "drive.start",
    "drive.speed",
    "drive.travel",
    "drive.gearbox",
    "motion.output",
    "clash",
    "fit",
)
# What happens in the samples where a check fails that passes at typical values.
_HAPPENS = {
    "drive.stall": "the motor stalls",
    "drive.start": "the motor cannot start it",
    "drive.speed": "the motor is too slow to follow",
    "drive.travel": "the motor cannot go that far",
    "drive.gearbox": "the motor's gearbox is overloaded",
    "motion.range": "it cannot make the whole motion",
    "motion.output": "{} does not move far enough",
    "mesh": "the teeth of {} do not mesh",
    "fit": "{} binds",
    "drives_back": "the load turns {} backwards",
}
# For the results that say nothing when all is well: their title names the failure.
_PASSES = {
    "motion.range": "it can make its whole motion",
    "motion.output": "its output moves",
}


def _kind(mode: Mode) -> str:
    """The id of a drive or motion result, else what stands after the joint or mesh."""
    return mode.id if mode.where in ("drive", "motion") else mode.id.rsplit(".", 1)[-1]


def judge(ctx: Context, modes: list[Mode], missed: list[NotAssessed]) -> Works:
    """The verdict on whether it works. The first state that fits: no, barely, unknown, yes."""
    # Sample 0 is the nominal case, as in the ranking.
    use = slice(1, None) if ctx.sampler.n > 1 else slice(None)
    found = [m for m in modes if m.kind == "works"]
    jammed = any(m.id == "drive.jam" and m.reserve[0] < 1 for m in found)
    checks = [
        _check(m, use)
        for m in found
        # Where friction locks it, a motor check that never fails was not one.
        if not (jammed and m.id in ("drive.stall", "drive.start") and (m.reserve >= 1).all())
    ]
    checks.sort(key=_first)
    checks = _together(checks)
    gaps = sorted((g for g in missed if g.works), key=lambda g: (not g.undecided, g.minor))
    known = [m for m in found if not m.guessed]
    share = _share(known, use)
    # With something that matters not looked at, "it works, but only just" cannot be said either.
    blind = any(not g.minor for g in gaps)
    # With a joint left out, the machine tested is not the one drawn. What was found, for it or
    # against it, may be there only because that joint is not.
    if any(g.undecided for g in gaps):
        state = "unknown"
    elif share >= MOST:
        state = "no"
    # A default nobody confirmed can only speak where it fails at its typical value. Short of
    # that it is one thing to try, not the answer.
    elif any(m.reserve[0] < 1 for m in found) or (share >= SOME and not blind):
        state = "barely"
    elif blind:
        state = "unknown"
    elif any(m.reserve[0] < CLOSE for m in known):
        state = "barely"
    else:
        state = "yes" if checks else "unknown"

    hot = _hot(ctx, modes)
    lead = checks[0] if checks else None
    if state == "no":
        lead = max((c for c in checks if not c.mode.guessed), key=lambda c: c.share)
    elif state == "barely":
        # Friction that locks it at rest is said first, though how much there is is assumed.
        locked = [c for c in checks if c.mode.id == "drive.start" and c.mode.reserve[0] == 0]
        would = (c for c in checks if not c.mode.guessed or c.mode.reserve[0] < 1)
        lead = locked[0] if locked else next(would)
    elif state == "yes":  # what the motor has to spare says the most
        motor = [c for c in checks if c.mode.where == "drive" and c.state == "passes"]
        finite = [c for c in motor if np.isfinite(c.mode.reserve[0])]
        lead = min(finite, key=lambda c: c.mode.reserve[0], default=None)
    elif state == "unknown":
        lead = None
    if hot and state in ("yes", "barely"):
        mode, after = hot
        check = replace(_check(mode, use), state="close", said=after)
        checks = [*checks, check]
        if state == "yes" or lead.mode.reserve[0] >= 1:
            state, lead = "barely", check
    once = state in ("no", "barely") and lead.state == "fails" and _kind(lead.mode) in CURABLE
    return Works(
        state, _sentence(state, share, lead, checks, gaps), share, checks, lead, gaps, once
    )


def _hot(ctx: Context, modes: list[Mode]) -> tuple[Mode, str] | None:
    """The motor's heat, where it gives out before the wanted life at typical values."""
    from .ranking import _length

    mode = next((m for m in modes if m.id == "drive.heat"), None)
    if mode is None or mode.reserve[0] >= 1:
        return None
    after = float(mode.cycles[0]) * ctx.motion.period
    life = ctx.mech.duty.life.nominal
    if not after < life:
        return None
    wanted = _length(life)
    soon = "less than a minute" if after < 60 else f"about {_length(after)}"
    return mode, f"the motor overheats after {soon}, of the {wanted} wanted"


def _share(modes: list[Mode], use: slice) -> float:
    """Share of samples in which any of these fails."""
    if not modes:
        return 0.0
    return float(np.mean(np.any([m.reserve[use] < 1 for m in modes], axis=0)))


def _check(mode: Mode, use: slice) -> Check:
    s = np.sort(mode.reserve[use])
    reserve = tuple(float(s[int(round(q * (len(s) - 1)))]) for q in (0.05, 0.5, 0.95))
    share = float(np.mean(mode.reserve[use] < 1))
    nominal = mode.reserve[0]
    fails = nominal < 1 or share >= MOST
    if fails and not mode.guessed:
        state = "fails"
    elif fails or share >= SOME or nominal < CLOSE:
        state = "close"
    else:
        state = "passes"
    said = names.plain(mode.say or mode.title)
    if nominal >= 1 and not mode.say:
        said = _PASSES.get(mode.id, said)
    if _kind(mode) == "fit" and mode.figures["lost in printing"][0] > 0:
        said = _play(mode, 1)
    # A clause about the typical case would hide the samples that fail.
    elif nominal >= 1 and share >= SOME:
        happens = _HAPPENS.get(_kind(mode))
        if happens:
            said = happens.format(names.plain(mode.where))
        elif mode.id != "drive.jam":  # whose clause already says what happens
            said = mode.title
        said += f" in {names.percent(share)} of samples"
    # The reserve that stands beside it is the median of the samples, so the words give that one
    # too, not the figure of the typical values, which is a little off it. What only just works
    # keeps its own where the median would sound like plenty.
    elif nominal >= 1 and reserve[1] >= 1 and (state == "passes" or reserve[1] < 1.5):
        said = said.replace(f"{_times(nominal)} times", f"{_times(reserve[1])} times", 1)
    return Check(mode, state, share, reserve, said)


def _play(mode: Mode, joints: int) -> str:
    """The play of a printed joint against what printing takes off, for one or many alike."""
    drawn = f"{mode.figures['clearance'][0] * 1000:.3g} mm"
    lost = f"{mode.figures['lost in printing'][0] * 1000:.3g} mm"
    where = names.plain(mode.where) if joints == 1 else f"{joints} joints"
    spare = mode.reserve[0]
    near = "less than" if spare < 1 else "close to" if spare < 1.5 else "more than"
    return f"the {drawn} of play at {where} is {near} the {lost} that printing usually takes off"


def _together(checks: list[Check]) -> list[Check]:
    """Joints that may be tight, and gears that mesh, each as one line, so that a
    machine full of them does not hide the rest."""
    out: list[Check] = []
    groups: dict[tuple, int] = {}
    for check in checks:
        kind = _kind(check.mode)
        if kind not in ("fit", "mesh") or check.state == "fails":
            out.append(check)
            continue
        key = (kind, check.state)
        if key not in groups:
            groups[key] = len(out)
            out.append(check)
            continue
        first = out[groups[key]]
        also = (*first.also, check.mode)
        count = len(also) + 1
        if kind == "mesh":
            said = f"the teeth of all {count} pairs mesh"
            said = said if check.state == "passes" else first.said
        elif first.mode.figures["lost in printing"][0] > 0:
            said = _play(first.mode, count)
        else:
            said = first.said
        out[groups[key]] = replace(first, also=also, said=said)
    return out


def _first(check: Check) -> tuple:
    mode, kind = check.mode, _kind(check.mode)
    place = ORDER.index(kind) if kind in ORDER else len(ORDER)
    return STATES.index(check.state), mode.guessed, -check.share, place, mode.reserve[0]


def _sentence(state: str, share: float, lead: Check | None, checks: list[Check], gaps: list) -> str:
    """Whether it works and why, what to try first, and how much was not looked at."""
    open_ = len(gaps)
    takes = []  # what a verdict that says it works takes for granted
    if state in ("yes", "barely"):
        given = list(dict.fromkeys(g.cond for g in gaps if g.cond))
        if given:
            open_ -= sum(bool(g.cond) for g in gaps)
            said = " and ".join(filter(None, [", ".join(given[:-1]), given[-1]]))
            takes.append(f"if the motor {said}, which was not checked")
    # Parts that nobody tried against each other can stop anything, so a verdict that says it
    # works, or only just, says so in its first sentence and not in the count at the end.
    unseen = next((g.unseen for g in gaps if g.unseen), "") if state in ("yes", "barely") else ""
    # A part that is not there is said in the first sentence of any verdict.
    partly = ", with a part missing" if any(g.lacks for g in gaps) else ""
    if not partly and state == "no" and any(g.unseen and not g.minor for g in gaps):
        partly = ", with clashes not checked"
    if unseen:
        open_ -= 1
        takes.append(f"if no parts run into each other, which {unseen}")
    takes = ", and ".join(takes)
    if state == "unknown":
        major = [g for g in gaps if not g.minor]
        if not major:
            return "Can't say whether it works: nothing that could stop it was checked."
        text = f"Can't say whether it works: {_why(major[0])}."
        open_ -= 1
        if major[0].undecided and checks and checks[0].state == "fails":
            text += f" Without {major[0].undecided}, {checks[0].said}."
    elif state == "yes":
        text = "It works, by this estimate"
        if takes:
            text += f", {takes}." + (f" {names.cap(lead.said)}." if lead else "")
        else:
            text += f": {lead.said}." if lead else "."
    elif state == "barely" and (lead.mode.reserve[0] >= 1 or lead.mode.id == "drive.heat"):
        text = "It works, by this estimate, but only just"
        if lead.mode.id == "drive.heat":
            text = "It works, by this estimate, but not for long"
            text += f", {takes}. {names.cap(lead.said)}." if takes else f": {lead.said}."
        else:
            text += f", {takes}. {names.cap(lead.said)}." if takes else f": {lead.said}."
    else:
        # A motor that is only too slow moves it, more slowly than asked.
        slow = lead.said.startswith("the motor is too slow")
        verb = "move" if _kind(lead.mode) in STILL and not slow else "work"
        sure = {"barely": "It may not"}.get(state) or (
            "It won't" if share >= SURE else "It probably won't"
        )
        even = f", even if no parts run into each other, which {unseen}" if unseen else ""
        text = f"{sure} {verb}{partly}{even}: {lead.said}"
        if state == "barely" and lead.mode.guessed and lead.mode.doubt:
            text += f", {lead.mode.doubt}"
        text += "."
    if state in ("yes", "barely"):
        text += "".join(f" {c.mode.note}" for c in checks if c.mode.note and c is not lead)
    for gap in gaps:
        if gap.note:
            text += f" {gap.note}"
            open_ -= 1
    tries = [c for c in checks if c.state == "close" and c.mode.guessed and c is not lead]
    if state in ("yes", "barely") and tries:
        text += f" To try first: {tries[0].said}."
    if open_:
        other = "other " if state == "unknown" or takes else ""
        things = f"{open_} {other}thing{'s' if open_ > 1 else ''}"
        text += f" {things} about whether it works {'were' if open_ > 1 else 'was'} not checked."
    return text


def _why(gap: NotAssessed) -> str:
    """The reason of a gap, without the advice or the detail that may follow it."""
    return names.plain(re.split(r"; |(?<=[a-z0-9])\. ", gap.reason)[0])
