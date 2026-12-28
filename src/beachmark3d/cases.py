"""Several jobs for one machine: `[case.NAME]` tables over a shared setup.

Each job may change the drive, the loads and the duty, and takes a share of the running
time. Each is solved and checked by itself, for the whole of the running time wanted, with
the same samples of every input. Then each failure is joined over the jobs by its mechanism:

- wear: the depths add up by the hours of each job (Archard's law is linear);
- fatigue: Miner's sum of the damage, and for the reserve the power mean of the reserves
  with the exponent of the S-N line, or of the bearing life rule (3 for balls, 10/3 for
  rollers), which is the equivalent load of ISO 281;
- overload, heat, and whether it works: the worst job.

A job with no share of the time counts for overload alone.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import names, units
from .results import Mode, NotAssessed

MOST_JOBS = 12
_KEYS = ("share", "hours", "drive", "load", "duty")
_DUTY = ("ambient", "runs_for", "rests_for", "starts")
RULES = {
    "wear": "wear depths added up by the hours of each job",
    "fatigue": "damage added up by Miner's rule",
    "bearing": "equivalent load over the jobs, by the bearing life rule",
    "overload": "the worst job",
    "heat": "the worst job, run by itself",
    "worst": "the worst job",
}


@dataclass(frozen=True)
class Job:
    name: str
    share: float  # of the running time
    data: dict  # the whole setup of this job


def given(loadcase) -> dict | None:
    """The setup as a dict, if it has jobs."""
    if not isinstance(loadcase, dict):
        from . import loadcase as loadcases

        loadcase = loadcases.read(Path(loadcase))
    return loadcase if loadcase.get("case") not in (None, {}) else None


def _hours(raw) -> float | None:
    """A running time in s."""
    try:
        value = units.parse(raw, units.TIME) if isinstance(raw, str) else None
    except (units.UnitError, ValueError):
        return None
    return value.si if value is not None and value.si >= 0 else None


def split(data: dict) -> tuple[list[Job], list[str], str]:
    """The jobs of a setup, every mistake in them, and a note to the reader."""
    cases = data.get("case")
    errors: list[str] = []
    if not isinstance(cases, dict) or not all(isinstance(c, dict) for c in cases.values()):
        return [], ["[case]: write each job as a table such as [case.climbing]"], ""
    if len(cases) > MOST_JOBS:
        errors.append(f"[case]: at most {MOST_JOBS} jobs can be tested at once")
    shares, hours = {}, {}
    for name, case in cases.items():
        where = f"[case.{name}]"
        for key in case:
            if key not in _KEYS:
                errors.append(f"{where}.{key}: is not used. A job may give {', '.join(_KEYS)}")
        for key in ("drive", "load", "duty"):
            if not isinstance(case.get(key, {}), dict):
                errors.append(f"{where}.{key}: must be a table")
        if isinstance(case.get("duty"), dict):
            for key in case["duty"]:
                if key not in _DUTY:
                    errors.append(f"{where}.duty.{key}: a job may only change {', '.join(_DUTY)}")
        if "share" in case:
            share = case["share"]
            number = isinstance(share, int | float) and not isinstance(share, bool)
            if number and 0 <= share <= 1:
                shares[name] = float(share)
            else:
                errors.append(f"{where}.share: must be a number from 0 to 1, such as 0.3")
        if "hours" in case:
            seconds = _hours(case["hours"])
            if seconds is None:
                errors.append(f"{where}.hours: must be a time, such as '40 h'")
            else:
                hours[name] = seconds
    note, life = "", None
    if errors:
        return [], errors, note
    if shares and hours:
        errors.append("[case]: give share in every job, or hours in every job, not both")
    elif len(shares) == len(cases):
        total = math.fsum(shares.values())
        if abs(total - 1) > 1e-6:
            errors.append(f"[case]: the shares add up to {total:.6g}, not 1")
    elif len(hours) == len(cases):
        total = math.fsum(hours.values())
        if total <= 0:
            errors.append("[case]: the hours of the jobs add up to nothing")
        else:
            shares = {n: h / total for n, h in hours.items()}
            life = f"{total / 3600!r} h"
            wanted = data.get("duty", {}).get("life")
            said = _hours(wanted)
            if wanted is not None and (said is None or abs(said - total) > 1e-6 * total):
                errors.append(
                    f"[duty].life: the hours of the jobs add up to {total / 3600:.6g} h. Give "
                    "that, or leave life out"
                )
            note = f"the running time wanted is the {total / 3600:.6g} h of the jobs together"
    else:
        missing = [n for n in cases if n not in shares and n not in hours]
        errors.append(
            f"[case]: give share or hours in every job; {', '.join(missing) or 'one'} has neither "
            "like the others"
        )
    if errors:
        return [], errors, note
    jobs = []
    for name, case in cases.items():
        setup, wrong = merged(data, case, f"[case.{name}]")
        errors += wrong
        if life:
            setup.setdefault("duty", {})["life"] = life
        jobs.append(Job(name, shares[name], setup))
    return jobs, errors, note


def merged(data: dict, case: dict, where: str) -> tuple[dict, list[str]]:
    """The shared setup with what one job changes."""
    out = copy.deepcopy({k: v for k, v in data.items() if k != "case"})
    errors: list[str] = []
    drive = case.get("drive") or {}
    if drive:
        table = out.setdefault("drive", {})
        if "speed" in drive:
            table.pop("sweep", None)
            table.pop("stroke_time", None)
        if "sweep" in drive:
            table.pop("speed", None)
        table.update(copy.deepcopy(drive))
    if case.get("duty"):
        out.setdefault("duty", {}).update(case["duty"])
    changes = case.get("load") or {}
    if changes:
        loads = list(out.get("load") or [])
        named = {}
        for i, load in enumerate(loads, 1):
            named[load.get("name") or f"load {i}"] = load
        for name, change in changes.items():
            if not isinstance(change, dict):
                errors.append(f'{where}.load.{name}: write what changes, such as force = "20 N"')
                continue
            change = copy.deepcopy(change)
            off = change.pop("off", False)
            if off is True:
                if name not in named:
                    why = "there is no load of that name to leave out"
                    errors.append(f"{where}.load.{name}: {why}")
                else:
                    loads = [x for x in loads if x is not named[name]]
            elif name in named:
                if "force" in change:
                    named[name].pop("moment", None)
                if "moment" in change:
                    named[name].pop("force", None)
                named[name].update(change)
            elif "body" in change:
                loads.append({"name": name, **change})
            else:
                errors.append(
                    f"{where}.load.{name}: there is no load of that name. To add one, give its "
                    "body, its size and its direction"
                )
        out["load"] = loads
        if loads:
            out.pop("no_external_load", None)
        else:
            out.pop("load")
            out["no_external_load"] = True
    return out, errors


def _way(drive: dict) -> tuple:
    """What of a drive can change which way the parts are loaded."""
    back = str(drive.get("speed", "")).strip().startswith("-")
    return back, drive.get("joint"), drive.get("sweep"), drive.get("gear")


# Joining the results


def _weighted(values: list[np.ndarray], shares: list[float], power) -> np.ndarray:
    """(sum of share x value^-power)^(-1/power). A value of inf does no harm.

    It is worked out relative to the smallest, so that equal values come out unchanged.
    """
    stack = np.stack(values)  # (jobs, n)
    least = stack.min(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(np.isfinite(stack), least / stack, 0.0)
        ratio = np.where(stack == least, 1.0, ratio)
        total = np.tensordot(np.array(shares), ratio**power, axes=1)
        out = least / total ** (1 / np.asarray(power, float))
    return np.where((least == 0) | np.isinf(least), least, out)


def join(kind: str, reserves, lives, shares, exponent, wanted) -> tuple[np.ndarray, np.ndarray]:
    """Reserve and running time to failure over the jobs that have a share.

    `reserves` and `lives` are one array (n,) for each job, `lives` in any one unit of
    running time, which `wanted` is given in too.
    """
    if kind == "wear":
        return _weighted(reserves, shares, 1.0), _weighted(lives, shares, 1.0)
    if kind == "fatigue" and np.all(np.asarray(exponent) > 0):
        life = _weighted(lives, shares, 1.0)  # Miner: the damage rates add up
        # A job that does next to no damage, such as one with a steady stress, is left out of
        # the mean: its reserve is a limit of its own, not a share of the damage.
        r, t = np.stack(np.broadcast_arrays(*reserves)), np.stack(np.broadcast_arrays(*lives))
        per_job = np.reshape(shares, (-1,) + (1,) * (r.ndim - 1))
        with np.errstate(divide="ignore", invalid="ignore"):
            harm = np.where(t > 0, per_job / t, np.inf)
        harms = harm > 1e-6 * harm.sum(axis=0)
        least = np.where(harms, np.inf, r).min(axis=0)
        reserve = np.minimum(_weighted(np.where(harms, r, np.inf), shares, exponent), least)
        reserve = np.where(harms.any(axis=0), reserve, r.min(axis=0))
        # With a mean stress the power mean is close, not exact: it must stay on the side of 1
        # that the sum of damage is on.
        short = life < wanted * (1 - 1e-9)
        wrong = (reserve < 1) != short
        with np.errstate(divide="ignore", invalid="ignore"):
            own = (life / wanted) ** (1 / np.asarray(exponent, float))
        return np.where(wrong, own, reserve), life
    return np.min(reserves, axis=0), np.min(lives, axis=0)


def _rule(mode: Mode) -> str:
    if mode.id.endswith(".bearing_life"):
        return "bearing"
    if mode.kind == "fatigue" and not np.all(np.asarray(mode.exponent) > 0):
        return "worst"
    return mode.kind if mode.kind in ("wear", "fatigue", "overload", "heat") else "worst"


def _middle(mode: Mode) -> float:
    """The reserve as the list of failures shows it: the median of the samples."""
    spread = mode.reserve[1:] if len(mode.reserve) > 1 else mode.reserve
    return float(np.sort(spread)[round(0.5 * (len(spread) - 1))])


def combine(jobs: list[Job], results: list[tuple], ref: int):
    """One list of failures and one of gaps from the (ctx, modes, missed) of every job."""
    from .checks.run import FAILS_ANYWAY

    ctx = results[ref][0]
    period = ctx.motion.period
    wanted = ctx.mech.duty.life.nominal / period
    ids: list[str] = []
    found = [{} for _ in jobs]
    for i, (_, modes, _) in enumerate(results):
        for mode in modes:
            found[i][mode.id] = mode
            if mode.id not in ids:
                ids.append(mode.id)

    gaps: dict[tuple, tuple[NotAssessed, list[str]]] = {}
    for job, (_, _, missed) in zip(jobs, results, strict=True):
        for gap in missed:
            gaps.setdefault((gap.where, gap.title, gap.reason), (gap, []))[1].append(job.name)
    missed = [
        gap
        if len(names) == len(jobs)
        else replace(gap, reason=f"in the job {', '.join(names)}: {gap.reason}")
        for gap, names in gaps.values()
    ]

    out, rows = [], []
    run = [i for i, job in enumerate(jobs) if job.share > 0]
    for ident in ids:
        have = [i for i in range(len(jobs)) if ident in found[i]]
        first = found[have[0]][ident]
        rule = _rule(first)
        count = have if rule == "overload" else [i for i in have if i in run]
        if not count:
            continue
        reserves = [found[i][ident].reserve for i in count]
        # Cycles of each job turned into cycles of the job that is shown.
        lives = [found[i][ident].cycles * (results[i][0].motion.period / period) for i in count]
        shares = [jobs[i].share for i in count]
        summed = rule in ("wear", "fatigue", "bearing")
        if summed:
            # A job in which this cannot happen takes its hours and does no harm.
            for i in run:
                if i not in count:
                    reserves.append(np.full_like(reserves[0], np.inf))
                    lives.append(np.full_like(lives[0], np.inf))
                    shares.append(jobs[i].share)
        exponent = first.exponent
        kind = "fatigue" if rule == "bearing" else rule
        reserve, life = join(kind, reserves, lives, shares, exponent, wanted)
        if summed:
            with np.errstate(divide="ignore"):
                harm = [s / x[0] for s, x in zip(shares[: len(count)], lives, strict=False)]
            most = max(harm)
            rules_ = count[harm.index(most)]
            if most == 0:
                rules_ = min(count, key=lambda i: found[i][ident].reserve[0])
        else:
            rules_ = min(
                count, key=lambda i: (found[i][ident].reserve[0], found[i][ident].cycles[0])
            )
        lead = found[rules_][ident]
        name = jobs[rules_].name
        said = RULES[rule]
        limits = [*lead.limits, f"Several jobs: {said}. The figures are those of the job {name}."]
        mode = replace(
            lead,
            reserve=reserve,
            cycles=life,
            method=f"{lead.method}. Over the jobs: {said}",
            limits=limits,
            inputs=list(dict.fromkeys(k for i in have for k in found[i][ident].inputs)),
            fixes=[],
            say=f"{lead.say} in the job {name}" if lead.say else "",
            partial=None,
        )
        # A job that could not check this leaves it unsaid for the whole.
        blind = [
            jobs[i].name
            for i in range(len(jobs))
            if ident not in found[i] and any(g.where == mode.where for g in results[i][2])
        ]
        if blind:
            why = f"it could not be assessed in the job {', '.join(blind)}"
            if np.mean(mode.reserve < 1) <= FAILS_ANYWAY:
                gap = NotAssessed(mode.where, mode.title, why, works=mode.kind == "works")
                missed.append(gap)
                continue
            mode.limits.append(f"{why[0].upper()}{why[1:]}.")
        out.append(mode)
        cells = [_middle(found[i][ident]) if ident in found[i] else None for i in range(len(jobs))]
        if not any(x is not None and math.isfinite(x) for x in cells):
            continue  # nothing that any job has a figure for
        rows.append(
            {
                "id": ident,
                "name": names.cap(names.of_failure(mode.where, mode.title, mode.id)),
                "kind": mode.kind,
                "rule": said,
                "job": name,
                "reserves": cells,
                "reserve": _middle(mode),
            }
        )
    return out, missed, rows


def assess(one, mech, loadcase, sampler, steps: int, tell=None, **rest) -> tuple:
    """`one` (see `api.assess`) for every job, joined into one (ctx, modes, missed)."""
    from .api import InputError
    from .loadcase import LoadCaseError
    from .sampling import Sampler

    data = given(loadcase)
    jobs, errors, note = split(data)
    if errors:
        error = LoadCaseError("the load case", errors)
        raise InputError(str(error), error.errors)
    tell = tell or (lambda share, words: None)
    results = []
    for k, job in enumerate(jobs):

        def told(share, words, k=k, name=job.name):
            tell(0.57 * (k + share / 0.57) / len(jobs), f"{words}, job {name}")

        own = Sampler(sampler.n - 1, sampler.seed)
        notes = list(rest.get("notes") or [])
        again = {**rest, "notes": notes, "tell": told}
        try:
            results.append(one(copy.deepcopy(mech), job.data, own, steps, **again))
        except InputError as error:
            said = [f"job {job.name}: {why}" for why in error.problems or [str(error)]]
            raise InputError(f"job {job.name}: {error}", said) from error
        if results[-1][0].motion.blocked:  # nothing can be added up without its loads
            ctx, modes, missed = results[-1]
            ctx.motion.notes.append(f"The job {job.name} cannot run, so no jobs are added up.")
            return ctx, modes, missed

    ref = max(range(len(jobs)), key=lambda i: jobs[i].share)
    ctx = results[ref][0]
    modes, missed, rows = combine(jobs, results, ref)
    for other, _, _ in results:
        for key, record in other.sampler.records.items():
            ctx.sampler.records.setdefault(key, record)
    notes = ctx.motion.notes
    for other, _, _ in results:
        notes += [n for n in other.motion.notes if n not in notes]
    notes.append(
        f"{len(jobs)} jobs were tested. Loads and motion shown are those of the job "
        f"{jobs[ref].name}. No changes are tried, and no other way down, with several jobs"
    )
    if note:
        notes.append(note)
    ways = {
        repr((j.data.get("load"), [_way(j.data.get("drive", {}))])) for j in jobs if j.share > 0
    }
    if len(ways) > 1:
        missed.append(
            NotAssessed(
                "parts",
                "cracking from going from one job to the next",
                "the jobs load the parts differently, and how often the machine goes from one "
                "to another is not said, so the swing from one job's load to the next is not "
                "counted. It matters most where a load turns round between jobs",
            )
        )
    base = data.get("drive", {})
    moved = [
        j.name
        for j in jobs
        if any(j.data.get("drive", {}).get(k) != base.get(k) for k in ("joint", "sweep", "gear"))
    ]
    if moved:
        missed.append(
            NotAssessed(
                "parts",
                "whether parts hit in every job",
                f"parts are tried against each other in one motion only, and the job "
                f"{', '.join(moved)} moves another way",
                works=True,
                minor=True,
            )
        )
    ctx.jobs = {
        "jobs": [{"name": j.name, "share": j.share} for j in jobs],
        "shown": jobs[ref].name,
        "rows": sorted(rows, key=lambda r: r["reserve"]),
    }
    return ctx, modes, missed


# For the report as text and as a page

SAID = (
    "Reserve if a job had the whole running time, and over all of them. "
    "* does the most harm over its share."
)


def table(found: dict) -> list[tuple[str, ...]]:
    """Failures against jobs, as rows of words with their head first."""

    def times(x) -> str:
        return "-" if x is None or not math.isfinite(x) else f"{x:.2f}x" if x < 100 else ">100x"

    shares = [f"{j['name']} {j['share']:.0%}" for j in found["jobs"]]
    out = [("Failure", *shares, "All", "Rule")]
    for row in found["rows"]:
        cells = [
            times(r) + (" *" if job["name"] == row["job"] else "")
            for job, r in zip(found["jobs"], row["reserves"], strict=True)
        ]
        out.append((row["name"], *cells, times(row["reserve"]), row["rule"]))
    return out
