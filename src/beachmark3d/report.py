"""The report: one dictionary, printed as text, HTML or (by the caller) JSON.

Both renderers read only the dictionary, so the three outputs cannot disagree. Numbers
in it are in display units, and anything not finite is null with a flag beside it.
"""

from __future__ import annotations

import datetime
import math
import re
import textwrap
from html import escape

import numpy as np

from . import __version__, cases, experiments, names, printing, targets
from .checks.base import Context
from .library import Library
from .model import Origin, Value
from .results import (
    Check,
    Influence,
    Mode,
    NotAssessed,
    Ranking,
    Standing,
    Works,
    first_peak,
)
from .units import UnitError, parse_unit

LEGEND = (
    "First: {leads}. Fails: share of samples in which it fails within the wanted life. Reserve: "
    "how many times larger the loads could be before it does."
)
TIMES = (
    "Time to failure: the median over all samples, also those in which it never happens. The "
    "failure that the first sentence gives a time for has that time here too."
)
LEADS = {
    True: "share of samples in which it fails first",
    False: "share of samples in which nothing fails and it is nearest to failing",
}
DISCLAIMER = "Estimate for comparing designs, not a certification."
SHOWN = 8  # ranking rows before "Everything else that was checked"
EFFECT = 0.05  # smallest shift of the ranking that counts as an effect

_FROM = {
    Origin.USER: "your own load case",
    Origin.DESIGN: "the design",
    Origin.GEOMETRY: "measured from the design's solids",
    Origin.TABLE: "material table",
    Origin.DEFAULT: "assumed by this tool",
}


# What a check is called where it could not be run. A check without a docstring is listed
# under its function name.
_CHECKS = {
    "bush_pressure": "bush crushing",
    "pin_shear": "pin shearing",
    "pin_bending": "pin bending",
    "pin_fatigue": "pin fatigue",
    "bush_wear": "bush wear",
    "pin_wear": "pin wear",
    "pin_thrust": "end faces of the pin",
    "overheating": "overheating",
    "pv": "pressure times rubbing speed",
    "slider_pressure": "sliding face crushing",
    "slider_wear": "sliding face wear",
    "slider_heat": "sliding face overheating",
    "fatigue_life": "bearing fatigue life",
    "static_load": "bearing static load",
    "screw_overload": "screw yielding",
    "screw_strip": "thread stripping",
    "screw_fatigue": "screw fatigue",
    "screw_loosening": "screw loosening",
    "screw_shear_fatigue": "screw fatigue from sideways load",
    "screw_bending": "screw bending",
    "thread_pressure": "nut thread crushing",
    "thread_wear": "nut thread wear",
    "screw_buckling": "screw buckling",
    "screw_backdrive": "load driving the screw back",
    "screw_core": "screw core yielding",
    "press_slip": "press fit slipping",
    "press_split": "hub splitting",
    "press_shaft": "shaft yielding",
    "surface_yield": "surface denting",
    "polymer_pressure": "contact pressure",
    "contact_fatigue": "surface fatigue",
} | {
    f"{check}_{side}": f"{words} of gear {side}"
    for side in "ab"
    for check, words in (
        ("bending_yield", "tooth breakage"),
        ("bending_fatigue", "tooth root fatigue"),
        ("flank_contact", "tooth face denting"),
        ("tooth_wear", "tooth wear"),
        ("tooth_overheating", "tooth overheating"),
    )
}


def _plain(title: str) -> str:
    return "; ".join(_CHECKS.get(part, part) for part in title.split("; "))


def _num(x) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return float(f"{float(x):.6g}")


def _display(x, unit: str) -> tuple[float | None, str]:
    """An SI number in its display unit. Temperatures always come out in degC."""
    if x is None:
        return None, unit
    if unit == "K rise":  # a difference, not a temperature
        return _num(x), "degC"
    if unit in ("degC", "degF", "K"):
        return _num(x - 273.15), "degC"
    try:
        scale = parse_unit(unit)[0] if unit else 1.0
    except UnitError:
        scale = 1.0  # not a unit we convert, so the number is already in it
    return _num(x / scale), unit


def _range(values, unit: str, flag: str) -> dict:
    """A 5th, median, 95th percentile triple; `flag` says which of them are unbounded."""
    keys = ("low", "median", "high")
    out: dict = {k: _display(v, unit)[0] for k, v in zip(keys, values, strict=True)}
    out["unit"] = unit
    out[flag] = {k: bool(np.isposinf(v)) for k, v in zip(keys, values, strict=True)}
    return out


def _row(rank: int, s: Standing, wanted: float) -> dict:
    m = s.mode
    life = _range(s.life, "h", "never")
    life["beyond_wanted"] = bool(s.life[1] > wanted)
    life["early"] = bool(s.life[0] < wanted)  # the 5th percentile
    return {
        "rank": rank,
        "mode": m.id,
        "name": names.of_failure(m.where, m.title, m.id),
        "where": m.where,
        "part": m.part,
        "kind": m.kind,
        "title": m.title,
        "lead_share": _num(s.lead_share),
        "fail_share": _num(s.fail_share),
        "reserve": _range(s.reserve, "", "unlimited"),
        "life": life,
    }


def _rows(ranking: Ranking, wanted: float) -> list[dict]:
    """The ranking, where the failure that the verdict times has that one time in its row too."""
    rows = [_row(i, s, wanted) for i, s in enumerate(ranking.standings, 1)]
    if rows and ranking.first_after and math.isfinite(ranking.first_after[1]):
        life = rows[0]["life"]
        life["overall"] = life["median"]  # the median over all samples
        life["median"] = _display(ranking.first_after[1], "h")[0]
        life["never"]["median"] = False
        life["beyond_wanted"] = bool(ranking.first_after[1] > wanted)
    return rows


def _changes(modes: list[Mode]) -> list[dict]:
    return [
        {
            "parameter": f.parameter,
            "also": [],  # other inputs that take the same change
            "change": f.change,
            "from": _num(f.now),
            "to": _num(f.to),
            "unit": f.unit,
            "why": f.why,
            "result": f.result,
            # The reserves before and after at typical values, where the change was tried.
            "reserve": f.tried
            and {"from": _num(f.tried[0]), "to": _num(f.tried[1]), "note": f.tried[2]},
            "mode": m.id,
        }
        for m in modes
        for f in m.fixes
    ]


def _joined(changes: list[dict]) -> list[dict]:
    """One change for all the joints that need the same clearance."""
    out, groups = [], {}
    for c in changes:
        if c["parameter"].endswith(".clearance"):
            key = (c["change"], c["from"], c["to"], c["unit"])
            if key in groups:
                groups[key]["also"].append(c["parameter"])
                continue
            groups[key] = c
        out.append(c)
    return out


def _merged(changes: list[dict]) -> list[tuple[int, list[dict]]]:
    """Alike changes as one, as the app lists them (`merged` in results.js): the same input
    changed the same way to within 15%. For each, the place of the one to apply, which takes
    the larger step, and all of them."""

    def alike(a: dict, b: dict) -> bool:
        if (a["parameter"], a["change"]) != (b["parameter"], b["change"]):
            return False
        if a["to"] == b["to"]:
            return True
        both = all(isinstance(c["to"], int | float) for c in (a, b))
        return both and abs(a["to"] - b["to"]) <= 0.15 * max(abs(a["to"]), abs(b["to"]))

    def step(i: int) -> float:
        c = changes[i]
        return abs(c["to"] - (c["from"] or 0)) if isinstance(c["to"], int | float) else 0.0

    groups: list[list[int]] = []
    for i, change in enumerate(changes):
        group = next((g for g in groups if alike(changes[g[0]], change)), None)
        if group is None:
            groups.append([i])
        else:
            group.append(i)
    return [(max(g, key=step), [changes[i] for i in g]) for g in groups]


def _input(key: str, value: Value, i: Influence | None = None) -> dict:
    nominal, unit = _display(value.nominal, value.unit)
    source = _FROM[value.origin]
    if value.source.startswith("measured by you"):
        source = value.source
    elif value.source and value.origin in (Origin.TABLE, Origin.DEFAULT):
        source += f": {value.source}"
    return {
        "key": key,
        "value": nominal,
        "low": _display(value.low, value.unit)[0],
        "high": _display(value.high, value.unit)[0],
        "unit": unit,
        "origin": str(value.origin),
        "from": source,
        "note": value.note,
        "assumed": value.assumed,
        "shift": _num(i.shift) if i else 0.0,
        "has_effect": bool(i and i.shift >= EFFECT),
        "leads_if_low": i.leads_if_low if i else "",
        "leads_if_high": i.leads_if_high if i else "",
        "fails_if_low": _num(i.fails_if_low) if i else None,
        "fails_if_high": _num(i.fails_if_high) if i else None,
    }


def _inputs(ctx: Context, ranking: Ranking) -> list[dict]:
    """The ranked influences, then any other value used or assumed that they left out."""
    out = [_input(i.key, i.value, i) for i in ranking.influences]
    keys = {i.key for i in ranking.influences}
    seen = {id(i.value) for i in ranking.influences}
    mech = ctx.mech
    used = [(r.key, r.value) for r in ctx.sampler.records.values()]
    other = []
    if mech.duty:
        other += [("duty.life", mech.duty.life), ("duty.ambient", mech.duty.ambient)]
    if mech.drive and mech.drive.effort:
        other.append(("drive.effort", mech.drive.effort))
    other += [(f"load.{load.name}", load.size) for load in mech.loads]
    other += [(f"{b.name}.mass", b.mass) for b in mech.bodies.values() if b.mass]
    for key, value in used + [(k, v) for k, v in other if v.assumed]:
        if key not in keys and id(value) not in seen:
            keys.add(key)
            seen.add(id(value))
            out.append(_input(key, value))
    return out


def _peak(x: np.ndarray) -> float | None:
    x = x[np.isfinite(x)]
    return _num(x.max()) if x.size else None


def _joint_loads(ctx: Context) -> list[dict]:
    motion, out = ctx.motion, []
    for name, r in motion.peaks.reaction.items():
        radial = np.hypot(r[..., 0], r[..., 1])
        det = motion.determinate.get(name)
        shared = det is not None and not det.fixed
        others = [n for n, d in motion.determinate.items() if n != name and not d.fixed]
        row = {
            "joint": name,
            "radial": _peak(radial[0]),
            "axial": _peak(np.abs(r[0, :, 2])),
            "force_unit": "N",
            "tilting": _peak(np.hypot(r[0, :, 3], r[0, :, 4])),
            "tilting_unit": "N*m",
            "turning": _display(_peak(np.abs(motion.spin[name])), "rpm")[0],
            "turning_unit": "rpm",
            "sliding": _display(_peak(np.abs(motion.slip[name])), "mm")[0],
            "sliding_unit": "mm/s",
        }
        # A fixed or sliding joint holds the torque about its axis. On a turning joint it is
        # only friction and the drive.
        if ctx.mech.joints[name].kind in ("fixed", "prismatic"):
            torque = _peak(np.abs(r[0, :, 5])) or 0.0
            # An arm of under 0.01 mm is rounding, not a torque that the joint holds.
            force = max(row["radial"] or 0.0, row["axial"] or 0.0)
            row["torque"] = torque if torque > 1e-5 * force else 0.0
            row["torque_unit"] = "N*m"
        iface = ctx.mech.interfaces.get(name)
        if iface and "d" in iface.dims:
            rubbing = _peak(np.abs(motion.spin[name])) * iface.dims["d"].nominal / 2
            row["surface_speed"] = _display(rubbing, "mm")[0]
            row["surface_speed_unit"] = "mm/s"
        row["note"] = ""
        row["unique"] = not shared
        row["spread"] = _num(det.spread) if det else None
        if shared and det.matters:
            whom = ", ".join(map(names.plain, others)) or "the drive"
            row["note"] = (
                f"This load is not unique. It is shared with {whom}. "
                f"How stiff each joint is moves it by {det.moves}."
            )
        out.append(row)
    return out


def _sharing(ctx: Context) -> list[str]:
    """What to say about joints that hold more than they need to, where it changes little."""
    little = [n for n, d in ctx.motion.determinate.items() if not d.fixed and not d.matters]
    if not little:
        return []
    joints = names.cap(", ".join(map(names.plain, little)))
    return [
        f"{joints}: held in more ways than needed, so statics alone does not give "
        "their loads. How stiff each joint is moves them by less than 2%."
    ]


def _down(mech) -> str:
    """Which way the weight acts, which the figures all rest on."""
    size = float(np.linalg.norm(mech.gravity))
    if size == 0:
        return "weight is left out, as the load case says"
    if not mech.down_given:
        return (
            "weight acts along -z of the design, which was assumed: give [gravity] if that "
            "is not down"
        )
    way = ", ".join(f"{x:.3g}" for x in mech.gravity / size + 0.0)
    return f"weight acts along [{way}] of the design, as given"


def _drive(ctx: Context) -> dict | None:
    mech, motion = ctx.mech, ctx.motion
    drive = mech.drive
    if drive is None:
        return None
    joint = mech.joints.get(drive.joint)
    linear = joint is not None and joint.kind == "prismatic"
    unit, at_unit = ("N", "mm") if linear else ("N*m", "deg")
    peaks = motion.peaks
    effort = np.abs(peaks.effort[0])
    step = first_peak(np.where(np.isfinite(effort), effort, -1.0))
    return {
        "joint": drive.joint,
        "peak": _peak(effort),
        "unit": unit,
        "at_cycle_fraction": _num(motion.beside[step] / len(motion.time)),
        "at_position": _display(float(peaks.drive[step]), at_unit)[0],
        "at_position_unit": at_unit,
        "available": _display(drive.effort.nominal, unit)[0] if drive.effort else None,
        "jams": bool(peaks.jammed[0].any()),
        "jam_share": _num(peaks.jammed.any(axis=1).mean()),
    }


def _vector(v) -> str:
    return f"[{', '.join(f'{x:.3g}' for x in np.asarray(v) + 0.0)}]"


def _tested_load(load) -> dict:
    """One load as it was applied: how much, where, which way and when."""
    size, unit = _display(load.size.nominal, load.size.unit)
    body = names.plain(load.body)
    if load.kind == "moment":  # the same wherever it acts on the part
        where = f"on {body}"
    elif load.at:
        where = f"on {body} at {names.plain(load.at)}"
    elif np.any(load.point):
        where = f"on {body} at {_vector(load.point * 1000)} mm from its origin"
    else:
        where = f"on {body} at its origin"
    about = "about" if load.kind == "moment" else "along"
    way = "against its motion"
    if load.direction == "with_world":
        way = f"{about} {_vector(load.vector)} in world axes"
    elif load.direction == "with_body":
        way = f"{about} {_vector(load.vector)} of {body}, turning with it"
    when = "all cycle"
    if load.schedule:
        steps = ", ".join(f"{scale:g} at {100 * at:g}%" for at, scale in load.schedule)
        when = f"times {steps} of the cycle"
    said = f"{names.plain(load.name)}: {_quantity(size, unit)} {where}, {way}, {when}"
    if load.pull_of:
        said += f", as the pull that drives {names.plain(load.pull_of)}"
    return {
        "name": load.name,
        "body": load.body,
        "at": load.at or None,
        "point_mm": [_num(x * 1000) for x in load.point],
        "kind": load.kind,
        "size": size,
        "unit": unit,
        "direction": load.direction,
        "vector": None if load.vector is None else [_num(x) for x in load.vector],
        "schedule": load.schedule and [list(pair) for pair in load.schedule],
        "pull_of": load.pull_of or None,
        "said": said,
    }


def _tested_spring(spring) -> dict:
    """One spring: its rate and what it is set to."""
    rate, unit = _display(spring.dims["rate"].nominal, spring.dims["rate"].unit)
    if spring.kind == "twist":
        free = math.degrees(spring.dims["free_angle"].nominal)
        where, set_to = f"on {names.plain(spring.joint)}", f"no torque at {free:g} deg"
    else:
        a, b = ("the frame" if x == "world" else names.plain(x) for x in (spring.a, spring.b))
        name, given = ("preload", "N") if "preload" in spring.dims else ("free_length", "mm")
        value, _ = _display(spring.dims[name].nominal, given)
        where = f"from {a} to {b}"
        set_to = f"{value:g} N as drawn" if name == "preload" else f"{value:g} mm long when free"
    said = f"{names.plain(spring.name)}: {spring.kind} spring {where}, {rate:.3g} {unit}, {set_to}"
    return {"name": spring.name, "said": said}


def _tested_drive(mech) -> dict | None:
    drive = mech.drive
    if drive is None:
        return None
    joint = mech.joints.get(drive.joint)
    linear = joint is not None and joint.kind == "prismatic"
    name = names.plain(drive.joint)
    out = {"joint": drive.joint, "mode": drive.mode}
    if drive.mode == "continuous":
        unit = "mm/s" if linear else "rpm"
        out["speed"], out["speed_unit"] = _display(drive.speed, unit)
        verb = "moves" if linear else "turns"
        out["said"] = f"{name} {verb} all the time at {_quantity(out['speed'], unit)}"
        return out
    unit = "mm" if linear else "deg"
    start, stop = (_display(x, unit)[0] for x in (drive.start, drive.stop))
    out |= {"start": start, "stop": stop, "unit": unit, "stroke_time": _num(drive.stroke_time)}
    out["said"] = (
        f"{name} {'slides' if linear else 'sweeps'} from {_quantity(start, unit)} to "
        f"{_quantity(stop, unit)} and back, {_fmt(drive.stroke_time)} s each way, starting and "
        "stopping smoothly"
    )
    return out


def _mode(m: Mode) -> dict:
    figures = {}
    for name, (x, unit) in m.figures.items():
        value, shown = _display(x, unit)
        figures[name] = {"value": value, "unit": shown}
    return {
        "mode": m.id,
        "title": m.title,
        "figures": figures,
        "method": m.method,
        "said": m.said,
        "limits": list(m.limits),
        "inputs": list(m.inputs),
    }


def _names(inputs: list[dict], changes: list[dict], missing: list[NotAssessed]) -> dict[str, str]:
    """What each input that the report mentions is called, by its key."""
    keys = [i["key"] for i in inputs] + [c["parameter"] for c in changes]
    for need in (need for n in missing for need in n.needs):
        keys += re.findall(r"^(?!proposal\.)[\w-]+(?:\.[\w-]+)+$", need)
    return {key: names.of_input(key) for key in keys}


def _moment(at: tuple[float, str, str] | None) -> dict | None:
    if at is None:
        return None
    value, unit, joint = at
    return {"value": _display(value, unit)[0], "unit": unit, "joint": joint}


def _check(c: Check) -> dict:
    m = c.mode
    title = names.of_check(m.where, m.title, m.id)
    if c.also:
        many = {"fit": "Play at {} joints", "mesh": "Teeth of {} gear pairs"}
        title = many[m.id.rsplit(".", 1)[-1]].format(len(c.also) + 1)
    return {
        "id": m.id,
        "also": [other.id for other in c.also],
        "title": title,
        "state": c.state,
        "reserve": _range(c.reserve, "", "unlimited"),
        "share": _num(c.share),
        "say": c.said,
        "said": m.said,
        "where": m.where,
        "at": _moment(m.at),
        "figures": _mode(m)["figures"],
    }


def _works(works: Works) -> dict:
    return {
        "state": works.state,
        "verdict": works.verdict,
        "change": _first_change(works),
        "share": _num(works.share),
        "once": works.once,
        # Set where it says it works and nobody looked at whether parts run into each other.
        "unseen": next((g.unseen for g in works.gaps if g.unseen), "")
        if works.state in ("yes", "barely")
        else "",
        # The same for the motor: what was not given about it.
        "takes": list(dict.fromkeys(g.cond for g in works.gaps if g.cond))
        if works.state in ("yes", "barely")
        else [],
        "lead": works.lead.mode.id if works.lead else None,
        "at": _moment(works.lead.mode.at) if works.lead else None,
        "checks": [_check(c) for c in works.checks],
        "not_assessed": [_gap(n) | {"minor": n.minor} for n in works.gaps],
    }


# What to change first where no suggestion survived its trial.
_FALLBACKS = {
    "drive.stall": "a stronger motor, or less load or friction",
    "drive.gearbox": "a stronger gearbox, or less load or friction",
    "drive.start": "less friction at rest, or a stronger motor",
    "drive.jam": "less friction, or longer sliding guides",
    "drives_back": "a finer lead, or a brake",
}


def _first_change(works: Works) -> str:
    """One sentence on what to do about the verdict, empty where there is nothing to do."""
    if works.state == "unknown":
        gap = next((g for g in works.gaps if not g.minor and g.needs), None)
        if not gap:
            return ""
        if gap.undecided:
            return f"To find out, accept or refuse {gap.undecided} in the app."
        need = gap.needs[0]
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+", need):
            need = f"the {_input_words(need)}"
        return f"To find out, give {need}."
    if works.state == "yes":
        return ""
    mode = works.lead.mode
    if not mode.fixes:
        advice = _FALLBACKS.get(mode.id) or _FALLBACKS.get(mode.id.rsplit(".", 1)[-1])
        return f"Change first: {advice}." if advice else ""
    fix = mode.fixes[0]
    if fix.parameter.endswith(".clearance") and fix.to is not None:
        said = f"draw {_quantity(fix.to, fix.unit)} of play"
        if fix.now is not None:
            said += f" instead of {_quantity(fix.now, fix.unit)}"
        if works.lead.mode.reserve[0] >= 1:
            said = f"print one joint and try it, or {said}"
    elif fix.to is not None:
        said = f"{fix.change} the {_input_words(fix.parameter)}"
        if fix.now is not None:
            said += f" from {_fmt(fix.now)}"
        said += f" to {_quantity(fix.to, fix.unit)}"
    elif fix.parameter.endswith(".shafts"):
        said = f"use {fix.why}"
    elif fix.parameter.endswith(".friction"):
        where = names.plain(fix.parameter.removesuffix(".friction"))
        said = f"cut the friction at {where}, with grease, another material or a bearing"
    else:
        said = fix.why.rstrip(".")
    return f"Change first: {said[:1].lower()}{said[1:]}."


def _input_words(key: str) -> str:
    """An input within a sentence: "motor torque", "lead of turn"."""
    name = names.of_input(key)
    place, _, what = name.partition(", ")
    name = f"{what} of {place[:1].lower()}{place[1:]}" if what else name
    return name[:1].lower() + name[1:]


def _gap(n: NotAssessed) -> dict:
    return {
        "where": n.where,
        "title": _plain(n.title),
        "reason": n.reason,
        "needs": list(n.needs),
        "names": list(n.names or (n.where,)),
    }


def to_dict(ctx: Context, ranking: Ranking) -> dict:
    wanted = ctx.mech.duty.life.nominal
    works = ranking.works and _works(ranking.works)
    checks = ranking.works.checks if works else []
    failing = [m for c in checks if c.state == "fails" for m in (c.mode, *c.also)]
    rest = [m for c in checks if c.state != "fails" for m in (c.mode, *c.also)]
    ranked = [s.mode for s in ranking.standings]
    modes = [*failing, *rest, *ranked]
    # What might stop it comes after what will break, unless it does stop it.
    inputs = _inputs(ctx, ranking)
    table = Library.load()
    for i in inputs:
        found = experiments.offer(i["key"], table)
        if found:
            i["experiment"] = found
    changes = _joined(_changes([*failing, *ranked, *rest]))
    said = [works["verdict"], works["change"]] if works else []
    fails_mostly = ranking.survive_share is not None and ranking.survive_share <= 0.5
    found = getattr(ctx, "jobs", None)  # several jobs for one machine, see cases.py
    # Last, so that nothing it looks up is taken for an input of the test.
    from . import working

    worked = working.every(ctx, list({m.id: m for m in modes}.values()))
    return {
        **({"jobs": found} if found else {}),
        "working": worked,
        "why": dict(ctx.mech.why),
        "by": dict(ctx.mech.title),
        "schema": 1,
        "tool": "beachmark3d",
        "version": __version__,
        "design": ctx.mech.name,
        "samples": ctx.sampler.n - 1,
        "seed": ctx.sampler.seed,
        "verdict": " ".join(filter(None, [*said, ranking.verdict])),
        "works": works,
        "target": targets.judge(ctx, ranking),
        "ranking_note": ranking.note,
        "first_after": ranking.first_after and _range(ranking.first_after, "h", "never"),
        "confidence": ranking.confidence,
        "close": ranking.close,
        "gravity": {"note": _down(ctx.mech), "changes_answer": bool(ranking.down)},
        "disclaimer": DISCLAIMER,
        "survive_share": _num(ranking.survive_share),
        "legend": f"{LEGEND.format(leads=LEADS[fails_mostly])} {TIMES}",
        "test": {
            "drive": _tested_drive(ctx.mech),
            "loads": [_tested_load(load) for load in ctx.mech.loads]
            + [_tested_spring(s) for s in ctx.mech.springs.values()],
        },
        "life_wanted": {"value": _display(wanted, "h")[0], "unit": "h"},
        "units": {
            "share": "fraction of samples, 0 to 1",
            "reserve": "times the load at which it fails within the wanted life",
        },
        "ranking": _rows(ranking, wanted),
        "not_assessed": [_gap(n) for n in ranking.not_assessed],
        "changes": changes,
        "inputs": inputs,
        "experiments": experiments.report(ctx.mech.pairs, table),
        "names": _names(inputs, changes, ranking.not_assessed),
        "loads": {
            # Where the motion is blocked the loads are not known, and zeros would look known.
            "joints": [] if ctx.motion.blocked else _joint_loads(ctx),
            "drive": None if ctx.motion.blocked else _drive(ctx),
            "notes": [_down(ctx.mech), *_sharing(ctx), *ctx.motion.notes],
            "gaps": [
                {"where": g.where, "reason": g.reason, "effect": g.effect} for g in ctx.mech.gaps
            ],
        },
        "modes": [_mode(m) for m in modes],
        "print_ways": printing.ways(ctx),
    }


# Shared wording, so the text and HTML print the same figures.


def _fmt(x: float | None) -> str:
    """Three significant figures."""
    if x is None:
        return "-"
    if x == 0:
        return "0"
    if not 1e-3 <= abs(x) < 1e7:
        return f"{x:.2e}"
    x = float(f"{x:.3g}")
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.3g}"


def _pct(x: float | None) -> str:
    if x is None:
        return "-"
    return names.percent(x)


# Units as they are printed. The dictionary keeps the form they are typed in.
_UNITS = {
    "N*m": "N·m",
    "N*mm": "N·mm",
    "um": "µm",
    "degC": "°C",
    "deg": "°",
    "mm3/N/m": "mm³/(N·m)",
    "mm2": "mm²",
    "mm3": "mm³",
    "kg/m3": "kg/m³",
    "g/cm3": "g/cm³",
    "W/m/K": "W/(m·K)",
    "W/m2K": "W/(m²·K)",
    "MPa m/s": "MPa·m/s",
}


def _unit(unit: str) -> str:
    return _UNITS.get(unit, unit.replace("*", "·"))


def _quantity(x: float | None, unit: str) -> str:
    shown = _unit(unit)
    return f"{_fmt(x)}{'' if shown == '°' else ' '}{shown}".rstrip()


def _bound(r: dict, key: str) -> str:
    """One end or the median of a reserve, to the two figures that an estimate earns."""
    if r["unlimited"][key]:
        return "no limit"
    if not r[key]:
        return _fmt(r[key])
    return ">100" if r[key] > 100 else _fmt(float(f"{r[key]:.2g}"))


def _reserve(r: dict) -> str:
    low, mid, high = (_bound(r, k) for k in ("low", "median", "high"))
    return f"{mid} ({low} to {high})"


def _life(r: dict) -> str:
    if r["high"] == 0:
        return "on the first cycle"
    if r["beyond_wanted"]:
        if not r["early"]:
            return "beyond the wanted life"
        low = "first cycle" if r["low"] == 0 else _hours(r["low"])
        return f"beyond the wanted life ({low} at worst)"
    lo, mid, hi = ("never" if r["never"][k] else _hours(r[k]) for k in ("low", "median", "high"))
    return f"{mid} ({lo} to {hi})"


def _hours(x: float) -> str:
    return f"{_fmt(x)} h" if x >= 1 or x == 0 else f"{_fmt(60 * x)} min"


def _change(c: dict, name: str = "") -> str:
    text = f"{c['change']} {name[:1].lower() + name[1:] or c['parameter']}"
    if c.get("also"):
        text += f" and {len(c['also'])} more like it"
    if c["from"] is not None:
        text += f" from {_fmt(c['from'])}"
    if c["to"] is not None:
        text += f" to {_fmt(c['to'])}"
    return f"{text} {_unit(c['unit'])}".rstrip()


_NOT_LOOKED = "Nobody looked whether a change would make parts run into each other."


def _advice(c: dict) -> str:
    """One suggested change as a line of the report."""
    why = c["why"].rstrip(".")
    return f"{_change(c)}: {why[:1].lower()}{why[1:]}. {c['result']}".rstrip() + f" [{c['mode']}]"


def _value(i: dict) -> str:
    text = _quantity(i["value"], i["unit"])
    if i["low"] is not None or i["high"] is not None:
        low = i["value"] if i["low"] is None else i["low"]
        high = i["value"] if i["high"] is None else i["high"]
        text += f" (range {_fmt(low)} to {_fmt(high)})"
    return text


def _origin(i: dict) -> str:
    return f"{i['from']}, {i['note']}" if i["note"] else i["from"]


def _switch(i: dict) -> str:
    if not i["has_effect"]:
        return ""
    ends = []
    for end in ("low", "high"):
        leader = i[f"leads_if_{end}"] or "nothing"
        ends.append(f"If {end}, {leader} leads and {_pct(i[f'fails_if_{end}'])} fail.")
    return " ".join(ends)


def _experiment(e: dict) -> str:
    unit = f" {e['unit']}" if e["unit"] else ""
    return (
        f"{e['pair']}, {e['what'].lower()}: {e['value']}{unit} (range {e['range']}), "
        f"{e['source']}. The table said {e['table']}."
    )


def _experiments_section(d: dict) -> list[str]:
    if not d["experiments"]:
        return []
    head = ["Pair", "Found", "Table said", "Comes from", "Readings"]
    rows = [
        [
            _e(e["pair"]),
            _e(f"{e['what']} {e['value']} {e['unit']} (range {e['range']})"),
            _e(e["table"]),
            _e(names.cap(e["source"])),
            _e(names.cap(e["readings"])),
        ]
        for e in d["experiments"]
    ]
    return ["<h2>Measured by you</h2>", _html_table(head, rows, kind="rests")]


_PRINT_SAID = (
    "Each printed part checked three times on the same loads, with its own x, y or z axis "
    "pointing up from the bed. Reserve is how many times larger the loads could be. Only the "
    "strength across the layers changes here: supports, warping and surface finish are not judged. "
    "With several jobs, the loads are those of the job that runs longest."
)


def _print_line(p: dict) -> str:
    ways = ", ".join(
        f"{w['up']} up " + ("not loaded" if w["reserve"] is None else f"{w['reserve']:.3g}×")
        for w in p["ways"]
    )
    best = " or ".join(p["best"])
    return ways + (f". Print with {best} up." if best else ". The way up makes no difference.")


def _print_picture(p: dict) -> str:
    """Three bars, one for each way up, the longest of those that are best in the text colour."""
    most = max((w["reserve"] or 0 for w in p["ways"]), default=0) or 1
    rows = []
    for k, w in enumerate(p["ways"]):
        long = 120 * (w["reserve"] or most) / most
        ink = "var(--text)" if not p["best"] or w["up"] in p["best"] else "var(--line)"
        value = "not loaded" if w["reserve"] is None else f"{w['reserve']:.3g}×"
        rows.append(
            f'<text x="0" y="{13 + 16 * k}">{w["up"]} up</text>'
            f'<rect x="34" y="{4 + 16 * k}" width="{max(long, 1):.1f}" height="10" fill="{ink}"/>'
            f'<text x="{40 + max(long, 1):.1f}" y="{13 + 16 * k}">{value}</text>'
        )
    return (
        '<svg width="230" height="50" viewBox="0 0 230 50" role="img" fill="var(--text)" '
        f'font-size="11" aria-label="{_e(_print_line(p))}">{"".join(rows)}</svg>'
    )


def _print_section(d: dict) -> list[str]:
    if not d.get("print_ways"):
        return []
    rows = []
    for p in d["print_ways"]:
        best = " or ".join(p["best"]) + " up" if p["best"] else "makes no difference"
        limit = min(p["ways"], key=lambda w: w["reserve"] or float("inf"))["limit"]
        rows.append([_e(names.cap(names.plain(p["part"]))), _print_picture(p), _e(best), _e(limit)])
    head = ["Part", "Reserve each way up", "Best", "Lowest is"]
    return ["<h2>Which way up to print</h2>", _p(_PRINT_SAID), _html_table(head, rows)]


def _joint_line(j: dict) -> str:
    named = (
        ("radial", "radial", "N"),
        ("axial", "axial", "N"),
        ("tilting", "tilting", "N*m"),
        ("torque", "torque", "N*m"),
        ("turning", "turning", "rpm"),
        ("sliding", "sliding", "mm/s"),
        ("rubbing", "surface_speed", "mm/s"),
    )
    # Anything smaller than this is rounding in the solver.
    parts = [f"{word} {_quantity(j[key], u)}" for word, key, u in named if (j.get(key) or 0) > 1e-6]
    parts = parts or ["no load"]
    line = f"{j['joint']}: {', '.join(parts)}."
    return f"{line} {j['note']}".rstrip()


def _drive_line(d: dict) -> str:
    line = (
        f"Drive at {d['joint']}: peak {_quantity(d['peak'], d['unit'])}, "
        f"{_pct(d['at_cycle_fraction'])} into the cycle "
        f"({_quantity(d['at_position'], d['at_position_unit'])})."
    )
    if d["available"] is not None:
        line += f" Available: {_quantity(d['available'], d['unit'])}."
    if d["jams"]:
        line += " Friction locks the mechanism during the cycle."
    elif d["jam_share"]:
        line += f" Friction locks the mechanism in {_pct(d['jam_share'])} of samples."
    return line


def _load_lines(loads: dict) -> list[str]:
    lines = [_joint_line(j) for j in loads["joints"]]
    if loads["drive"]:
        lines.append(_drive_line(loads["drive"]))
    lines += loads["notes"]
    lines += [f"{g['where']}: {g['reason']}. {g['effect']}".rstrip() for g in loads["gaps"]]
    return lines


def _figure_line(figures: dict) -> str:
    return "; ".join(f"{k} {_quantity(v['value'], v['unit'])}" for k, v in figures.items())


# Plain text.

_COLUMNS = (3, 35, 5, 5, 20, 25)


def _clean(s: str) -> str:
    """Names come from a file, so they must not be able to steer the terminal."""
    return "".join(c if c.isprintable() else " " for c in s)


def _wrap(text: str, indent: str = "  ", hang: str = "    ") -> list[str]:
    return textwrap.wrap(_clean(text), 96, initial_indent=indent, subsequent_indent=hang)


def _table(rows: list[tuple[str, ...]], widths=_COLUMNS) -> list[str]:
    out = []
    for row in rows:
        cells = [textwrap.wrap(_clean(c), w) for c, w in zip(row, widths, strict=True)]
        for i in range(max(len(c) for c in cells)):
            line = " ".join(
                (c[i] if i < len(c) else "").ljust(w) for c, w in zip(cells, widths, strict=True)
            )
            out.append(line.rstrip())
    return out


def _text_rows(rows: list[dict]) -> list[str]:
    head = ("#", "failure", "first", "fails", "reserve (5 to 95)", "time to failure")
    body = [
        (
            str(r["rank"]),
            f"{r['name']} ({r['kind']}, {r['mode']})",
            _pct(r["lead_share"]),
            _pct(r["fail_share"]),
            _reserve(r["reserve"]),
            _life(r["life"]),
        )
        for r in rows
    ]
    return _table([head, *body])


def _answer_parts(d: dict) -> list[str]:
    """The verdict as it is set out: whether it works, what to change, then the ranking's."""
    works = d.get("works")
    if not works:
        return [d["verdict"]]
    said = " ".join(filter(None, [works["verdict"], works["change"]]))
    parts = [works["verdict"], works["change"], d["verdict"].removeprefix(said).strip()]
    return [p for p in parts if p]


_STATES = {"fails": "fails", "close": "only just", "passes": "passes"}


def _work_rows(works: dict) -> list[tuple[str, str, str, str]]:
    """State, what was checked, reserve and reason: the checks, then what was not checked."""
    rows = [
        (
            _STATES[c["state"]],
            c["title"],
            _bound(c["reserve"], "median"),
            c["said"] or names.cap(c["say"]),
        )
        for c in works["checks"]
    ]
    for n in works["not_assessed"]:
        rows.append(("not checked", names.cap(n["title"]), "-", names.cap(n["reason"])))
    return rows


def _check_names(d: dict) -> dict[str, str]:
    """What each result of whether it works is listed under, by its id."""
    checks = d["works"]["checks"] if d.get("works") else []
    return {i: c["title"] for c in checks for i in (c["id"], *c["also"])}


def _heading(d: dict) -> str:
    once = d.get("works") and d["works"]["once"]
    return "Once it moves, what fails first" if once else "Ranking"


def to_text(d: dict) -> str:
    life = f"{_fmt(d['life_wanted']['value'])} {d['life_wanted']['unit']}"
    first, *rest = _answer_parts(d)
    out = _wrap(f"{d['design']}: {first}", "", "")
    for part in rest:
        out += _wrap(part, "", "")
    if d["confidence"]:
        out.append(f"Confidence in what fails first: {d['confidence']}")
    out += [d["disclaimer"], ""]

    if d.get("works"):
        out.append("DOES IT WORK?")
        for state, title, reserve, why in _work_rows(d["works"]):
            has = "" if reserve == "-" else f", reserve {reserve}"
            out += _wrap(f"{state.upper()}: {title}{has}. {why.rstrip('.')}.")
        out.append("")

    out.append("WHAT WAS TESTED")
    drive, loads = d["test"]["drive"], d["test"]["loads"]
    for said in [*([drive["said"]] if drive else []), *(x["said"] for x in loads)]:
        out += _wrap(names.cap(said))
    if not loads:
        out.append("  No external load.")
    out.append("")

    out += [f"{_heading(d).upper()} (wanted life {life})"]
    if d["ranking"]:
        out += _wrap(d["legend"], "", "") + _text_rows(d["ranking"][:SHOWN])
    else:
        out += _wrap(d.get("ranking_note") or "Nothing could be ranked.")
    if len(d["ranking"]) > SHOWN:
        out += ["", "Everything else that was checked"]
        out += _text_rows(d["ranking"][SHOWN:])

    if d.get("jobs"):
        rows = cases.table(d["jobs"])
        widths = (35, *[9] * (len(rows[0]) - 2), 25)
        out += ["", "FAILURES AGAINST JOBS", *_wrap(cases.SAID), *_table(rows, widths)]

    out += ["", "COULD NOT BE ASSESSED (these have not passed)"]
    for n in d["not_assessed"]:
        out += _wrap(f"{n['where']}: {n['title']}. {n['reason']}.")
        if _undecided(n):
            out += _wrap("accept or refuse in the app", "    ", "      ")
        elif n["needs"]:
            out += _wrap(f"give: {', '.join(n['needs'])}", "    ", "      ")
    if not d["not_assessed"]:
        out.append("  Nothing was reported as not assessed.")

    out += ["", "WHAT TO CHANGE"]
    for n, group in _merged(d["changes"]):
        also = "".join(f" [{c['mode']}]" for c in group if c is not d["changes"][n])
        out += _wrap(_advice(d["changes"][n]) + also)
    if d["changes"]:
        out += _wrap(_NOT_LOOKED)
    if not d["changes"]:
        out.append("  No change is suggested.")

    out += ["", "WHAT THIS RESTS ON"]
    matters = [i for i in d["inputs"] if i["has_effect"]]
    quiet = [i for i in d["inputs"] if i["assumed"] and not i["has_effect"]]
    if d["gravity"]["changes_answer"]:
        out += _wrap(f"{names.cap(d['gravity']['note'])}. It changes the answer, see the top.")
    for i in matters:
        out += _wrap(f"{i['key']} = {_value(i)}; {_origin(i)}. {_switch(i)}")
    if not matters:
        out.append("  No single input moves the ranking measurably.")
    if len(quiet) >= 6:
        out.append(f"  {len(quiet)} more assumptions have no measurable effect (see HTML or JSON).")
    else:
        for i in quiet:
            out += _wrap(f"{i['key']} = {_value(i)}; {_origin(i)}. No measurable effect.")

    if d["experiments"]:
        out += ["", "MEASURED BY YOU"]
        for e in d["experiments"]:
            out += _wrap(_experiment(e))
            out += _wrap(f"readings: {e['readings']}", "    ", "      ")

    if d.get("print_ways"):
        out += ["", "WHICH WAY UP TO PRINT"]
        for p in d["print_ways"]:
            out += _wrap(f"{names.plain(p['part'])}: {_print_line(p)}")

    out += ["", "LOADS FOUND (peaks over one cycle, nominal)"]
    for line in _load_lines(d["loads"]):
        out += _wrap(line)

    out += ["", "FIGURES, METHOD AND LIMITS"]
    for m in d["modes"][:SHOWN]:
        out += _wrap(f"{m['mode']}: {_figure_line(m['figures'])}")
        out += _wrap(f"method: {m['method']}", "    ", "      ")
        for limit in m["limits"]:
            out += _wrap(f"limit: {limit}", "    ", "      ")
    if len(d["modes"]) > SHOWN:
        out.append(f"  The other {len(d['modes']) - SHOWN} are in the HTML and JSON reports.")
    return "\n".join(out) + "\n"


# HTML.

# The colours of the app (web/static/style.css). Paper is always black on white.
_CSS = """
:root{color-scheme:light dark;--panel:#f5f5f6;--line:#c4c4c8;--text:#1b1b1d;--text-2:#515157;
--bad:#a81e14;--warn:#744800}
@media screen and (prefers-color-scheme:dark){:root{--panel:#252527;--line:#444448;
--text:#e6e6e6;--text-2:#b8b8bc;--bad:#ff8f80;--warn:#e8b04a}}
body{margin:0 auto;max-width:60rem;padding:16px;background:var(--panel);color:var(--text);
font:14px/20px "Segoe UI",system-ui,sans-serif;overflow-wrap:break-word;
font-variant-numeric:tabular-nums}
h1,h2,h3{font-size:16px;line-height:22px;font-weight:600;margin:0}
h2{border-top:1px solid var(--line);padding-top:12px;margin:24px 0 8px}
h3{font-size:13px;line-height:18px;margin:16px 0 4px}
p{margin:0 0 8px;max-width:48rem}
.quiet{color:var(--text-2)}.bad{color:var(--bad);font-weight:600}
.warn{color:var(--warn);font-weight:600}
.key{font-family:Consolas,ui-monospace,Menlo,monospace;font-size:12px;overflow-wrap:anywhere}
table{border-collapse:separate;border-spacing:0;width:100%;margin:0 0 8px;
font-size:13px;line-height:18px}
th,td{text-align:left;vertical-align:top;padding:4px 12px 4px 0;border-bottom:1px solid var(--line)}
th:last-child,td:last-child{padding-right:0}
thead th{color:var(--text-2);font-size:12px;line-height:16px;font-weight:400;vertical-align:bottom}
.num{text-align:right}
.title{border-top:2px solid var(--text);border-bottom:2px solid var(--text);margin-bottom:16px}
.title th,.title td{border-right:1px solid var(--line);padding:4px 8px}
.title tr>:last-child{border-right:0;padding-right:8px}
.title tr:last-child>*{border-bottom:0}
.title th{width:7rem;color:var(--text-2);font-weight:400}
.verdict{font-size:16px;line-height:22px;font-weight:600}
.ranking td:first-child,.ranking th:first-child{width:1.5rem}
.ranking .name{width:15rem}
.ranking .time{width:9rem}
.ranking .reserve{width:6rem}
.ranking .reserve span{display:block;color:var(--text-2);font-weight:400}
.ranking .scale{width:12rem;min-width:10rem;padding:0;position:relative}
.ranking thead .scale{height:34px}
.scale svg{position:absolute;left:12px;top:0;width:calc(100% - 24px);height:100%;overflow:visible}
svg path{fill:var(--text)}svg path.bad{fill:var(--bad)}
svg line{stroke:var(--line);stroke-width:1}svg line.one{stroke:var(--text-2)}
svg line.span{stroke:var(--text);stroke-width:1.5}svg line.mid{stroke:var(--text);stroke-width:3}
svg line.span.bad,svg line.mid.bad{stroke:var(--bad)}
svg text{fill:var(--text-2);font-size:12px}
.rests th:first-child{width:9rem}.rests th:nth-child(2){width:8rem}
.rests th:nth-child(n+4){width:9rem}
.give th:last-child{width:9rem}
.figures{width:auto;min-width:22rem}.plain thead{display:none}
summary{cursor:pointer;padding:4px 0}
.failure{border-bottom:1px solid var(--line)}
.failure>p,.failure>table{margin-left:16px}
@media screen and (max-width:700px){
body{overflow-wrap:anywhere}
table,tbody,tr,td,th{display:block}thead{display:none}
.figures{min-width:0;width:auto}
.title tr{display:grid;grid-template-columns:7rem minmax(0,1fr)}
.title th,.title td{width:auto;border-right:0}
.title tr:last-child>*{border-bottom:1px solid var(--line)}
tr{border-bottom:1px solid var(--line);padding:4px 0}
td{border:0;padding:1px 0}td.num{text-align:left}
.stack td[data-label]{display:grid;grid-template-columns:7rem minmax(0,1fr);column-gap:8px}
.stack td[data-label]::before{content:attr(data-label);color:var(--text-2)}
.stack td:has(>div:empty){display:none}
.ranking td:first-child{display:none}
.ranking .name,.ranking .time,.ranking .reserve{width:auto}
.ranking .reserve span{display:inline}
.ranking thead{display:block}.ranking thead tr{border:0;padding:0}
.ranking thead th{display:none}
.ranking thead th.scale{display:block;width:auto;border:0}
.ranking td.scale{width:auto;height:16px}}
.contents{columns:2;margin:12px 0 8px;padding-left:20px;font-size:13px;line-height:18px}
@page{margin:14mm 14mm 16mm;@bottom-right{content:counter(page) " / " counter(pages);
font:8pt system-ui,sans-serif}}
@media print{:root{color-scheme:light;--panel:#fff;--line:#999;--text:#000;--text-2:#333;
--bad:#a81e14;--warn:#000}
body{max-width:none;padding:0;font-size:10pt;line-height:14pt;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
table{font-size:8.5pt;line-height:11.5pt}thead th{font-size:8pt}
th,td{padding-right:8px}
h1,h2,.verdict{font-size:12pt;line-height:16pt}h3{font-size:10pt}h2{margin-top:16px}
thead{display:table-header-group}
tr,.answer,.failure{break-inside:avoid}h2,h3,summary,.lead{break-after:avoid}
.ranking .name{width:11rem}.ranking .time{width:7.5rem}.ranking .reserve{width:5.5rem}
.ranking .scale{width:12rem;min-width:11rem}svg text{font-size:8pt}
.failure{font-size:9pt;line-height:12.5pt}
.rests th:first-child{width:7rem}.rests th:nth-child(2){width:7rem}
.rests th:nth-child(n+4){width:8rem}
summary{list-style:none}
details::details-content{content-visibility:visible;display:block}}
"""


def _words(text: str) -> str:
    """A sentence from the checks, with names and units as a person writes them."""
    text = re.sub(r"(?<=[A-Za-z0-9])_(?=[A-Za-z0-9])", " ", text)
    text = re.sub(r"\bdegC\b", "°C", text.replace("N*m", "N·m"))
    return re.sub(r"(?<=\d )um\b", "µm", text)


def _tight(text: str) -> str:
    """Keeps a number on the line of its unit."""
    return re.sub(r"(\d) (h|min)\b", "\\1\N{NO-BREAK SPACE}\\2", text)


_POWER = re.compile(r"(?<![\w.])(\d+)(\.\d+)?e([+-])0*(\d+)\b")
_RAISED = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def _raised(m: re.Match) -> str:
    """7.40e-05 as 7.4×10⁻⁵."""
    digits = m[1] + (m[2] or "").rstrip("0").rstrip(".")
    return f"{digits}×10{(m[3].strip('+') + m[4]).translate(_RAISED)}"


def _e(text) -> str:
    return escape(_POWER.sub(_raised, str(text)))


def _p(text: str, cls: str = "") -> str:
    return f'<p class="{cls}">{_e(text)}</p>' if cls else f"<p>{_e(text)}</p>"


def _html_table(
    head: list[str], rows: list[list[str]], num: tuple[int, ...] = (), kind: str = ""
) -> str:
    """Cells are HTML that is already escaped. Columns in `num` hold numbers."""

    def cls(i: int) -> str:
        return ' class="num"' if i in num else ""

    th = "".join(f'<th scope="col"{cls(i)}>{_e(h)}</th>' for i, h in enumerate(head))
    body = "".join(
        "<tr>"
        + "".join(
            f'<td data-label="{_e(head[i])}"{cls(i)}><div>{cell}</div></td>'
            for i, cell in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    name = f"stack {kind}".rstrip()
    return f'<table class="{name}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'


def dated(page: str, day: datetime.date) -> str:
    """The page of `to_html` with the day in its heading, and without the other places that the
    app fills."""
    row = f'<tr><th scope="row">Date</th><td colspan="3">{day.day} {day:%B %Y}</td></tr>'
    page = page.replace("<!--date-->", row).replace("<!--clashes-->", _p(_NOT_LOOKED))
    return re.sub(r"<!--(changed|picture|notes|clash \d+)-->", "", page)


# Who a report is by: the keys of [report] in a setup, all optional, and what each is called.
BY = (
    ("project", "Project"),
    ("author", "Author"),
    ("date", "Date of issue"),
    ("revision", "Revision"),
    ("checked_by", "Checked by"),
)


def _by(d: dict) -> str:
    rows = "".join(
        f'<tr><th scope="row">{label}</th><td colspan="3">{_e(d["by"][key])}</td></tr>'
        for key, label in BY
        if d.get("by", {}).get(key)
    )
    return f"<!--by-->{rows}<!--/by-->"


# The one page: smaller, so that a whole design fits one side of A4 or Letter.
_ONE_CSS = """
@media print{body{font-size:9pt;line-height:12pt}h2{margin:8px 0 4px;padding-top:6px}
img{max-height:60mm;object-fit:contain}p{margin:0 0 4px}ul{margin:0;padding-left:14px}}
"""


def _title_block(d: dict) -> str:
    def pair(label: str, value: str, span: int = 1) -> str:
        wide = f' colspan="{span}"' if span > 1 else ""
        return f'<th scope="row">{label}</th><td{wide}>{value}</td>'

    head = pair("Design", f"<h1>{_e(d['design'])}</h1>", 3)
    rows = [f"{head}</tr>{_by(d)}<!--date--><!--changed--><tr>"]
    drive, tested = d["loads"]["drive"], d["test"]
    if drive:
        unit = drive["unit"]
        said = tested["drive"]["said"] if tested["drive"] else names.plain(drive["joint"])
        text = f"{names.cap(said)}. Peak {_quantity(drive['peak'], unit)}"
        if drive["available"] is not None:
            text += f", {_quantity(drive['available'], unit)} available"
        rows.append(pair("Driven at", _e(text), 3))
    loads = "<br>".join(_e(names.cap(x["said"])) for x in tested["loads"])
    rows.append(pair("Loads", loads or "None given", 3))
    wanted = pair("Wanted life", _e(_quantity(d["life_wanted"]["value"], d["life_wanted"]["unit"])))
    tool = pair("Made with", _e(f"{d['tool']} {d['version']}"))
    count = f"{d['samples']:,}" if d["samples"] else "none, typical values only"
    rows += [wanted + pair("Samples", count), tool + pair("Seed", _e(d["seed"]))]
    body = "".join(f"<tr>{row}</tr>" for row in rows).replace("<tr></tr>", "")
    return f'<table class="title"><tbody>{body}</tbody></table>'


def _sureness(d: dict) -> str:
    """How far the samples agree, where the verdict does not say it."""
    if d["confidence"] == "nominal values only" and d["ranking"]:
        return "One calculation with typical values, so no spread is known."
    others = d["ranking"][1:2]
    if d["confidence"] == "leaning" and not d["close"] and others and others[0]["lead_share"]:
        return f"Next most often: {d['ranking'][1]['name']}."
    return ""


def _answer(d: dict) -> str:
    parts = [_words(p) for p in _answer_parts(d)]
    if d.get("works"):
        tone = {"no": " bad", "barely": " warn"}.get(d["works"]["state"], "")
        first, rest = parts[0], parts[1:]
    else:
        tone = ""
        first, *rest = re.split(r"(?<=\.)\s+(?=[A-Z0-9])", parts[0], maxsplit=1)
    out = ['<div class="answer">', _p(first, f"verdict{tone}")]
    out += [_p(p) for p in rest]
    sure = _sureness(d)
    out += [_p(sure)] if sure else []
    if d.get("target"):
        rows = " ".join(f"{r['what']}: {r['state']}. {r['said']}" for r in d["target"]["rows"])
        out.append(_p(_words(f"Targets {d['target']['state']}. {rows}")))
    if d["not_assessed"]:
        names = []
        for n in d["not_assessed"]:
            where, title = _words(n["where"]), _words(n["title"]).replace("; ", " and ")
            # "the eyes of rod tear" says where already.
            said = where == "bodies" or where in title
            names.append(title if said else f"{where}: {title}")
        out.append(_p(f"Not assessed: {'; '.join(names)}."))
    out.append(_p("An estimate for comparing designs, not a certification.") + "</div>")
    return "".join(out)


def _where(name: str) -> str:
    return "Parts" if name == "bodies" else names.cap(_words(name))


def _decades(rows: list[dict]) -> int:
    """Decades on each side of 1 on the reserve axis, which keeps 1 in the middle."""
    found = [r["reserve"][k] for r in rows for k in ("low", "median", "high") if r["reserve"][k]]
    far = max((abs(math.log10(v)) for v in found), default=1.0)
    return 1 if far <= 1 else 2


def _at(value: float, decades: int) -> float:
    """Where a reserve stands on the axis, in percent of its width."""
    log = math.log10(value) if value else -decades
    return round(50 + 50 * min(max(log / decades, -1), 1), 2)


def _ticks(decades: int, top: str) -> str:
    return "".join(
        f'<line class="{"one" if e == 0 else "tick"}" x1="{_at(10.0**e, decades)}%" '
        f'x2="{_at(10.0**e, decades)}%" y1="{top}" y2="100%"/>'
        for e in range(-decades, decades + 1)
    )


def _axis(decades: int) -> str:
    labels = "".join(
        f'<text x="{_at(10.0**e, decades)}%" y="28" text-anchor="middle">{10.0**e:g}</text>'
        for e in range(-decades, decades + 1)
    )
    return (
        '<svg role="img" aria-label="Reserve on a log axis. Left of 1 it fails, right of 1 it '
        'is above the load."><text x="50%" dx="-6" y="12" text-anchor="end">fails</text>'
        '<text x="50%" dx="6" y="12">above the load</text>'
        f"{labels}{_ticks(decades, '32')}</svg>"
    )


def _fails(r: dict) -> bool:
    return not r["unlimited"]["median"] and r["median"] is not None and r["median"] < 1


def _off_axis(r: dict, decades: int) -> int:
    """1 or -1 where the median is right or left of the axis, else 0."""
    if r["unlimited"]["median"]:
        return 1
    log = math.log10(r["median"]) if r["median"] else -math.inf
    return 1 if log > decades else -1 if log < -decades else 0


def _range_mark(r: dict, decades: int) -> str:
    """A thin line from the 5th to the 95th percentile, with a tick at the median."""
    low, mid, high = (
        100.0 if r["unlimited"][k] else _at(r[k], decades) for k in ("low", "median", "high")
    )
    bad = " bad" if _fails(r) else ""
    off = _off_axis(r, decades)
    if off:
        # An arrow at the end of the axis, pointing to where the median is.
        x, shape = ("100%", "M0 0l-7-5v10z") if off > 0 else ("0", "M0 0l7-5v10z")
        path = f'<path class="{bad.strip()}" d="{shape}"/>'
        median = f'<svg x="{x}" y="13" overflow="visible">{path}</svg>'
    else:
        median = f'<line class="mid{bad}" x1="{mid}%" x2="{mid}%" y1="7" y2="19"/>'
    return (
        f'<svg aria-hidden="true">{_ticks(decades, "0")}'
        f'<line class="span{bad}" x1="{low}%" x2="{high}%" y1="13" y2="13"/>{median}</svg>'
    )


def _ranking_table(d: dict, rows: list[dict], decades: int) -> str:
    first = "First in" if d["survive_share"] <= 0.5 else "Nearest in"
    body = []
    for r in rows:
        reserve = r["reserve"]
        low, mid, high = (_bound(reserve, k) for k in ("low", "median", "high"))
        bad = " bad" if _fails(reserve) else ""
        body.append(
            f'<tr><td class="num">{r["rank"]}</td>'
            f'<td class="name">{_e(r["name"])}'
            f'<br><span class="quiet">{_e(_words(r["part"]))}, {_e(r["kind"])}</span></td>'
            f'<td class="num" data-label="{first}">{_e(_pct(r["lead_share"]))}</td>'
            f'<td class="num" data-label="Fails within">{_e(_pct(r["fail_share"]))}</td>'
            f'<td class="time" data-label="Time to failure">{_e(_tight(_life(r["life"])))}</td>'
            f'<td class="num reserve{bad}" data-label="Reserve"><div>{_e(mid)}'
            f"<span> ({_e(low)} to {_e(high)})</span></div></td>"
            f'<td class="scale">{_range_mark(reserve, decades)}</td></tr>'
        )
    return (
        '<table class="ranking stack"><thead><tr><th scope="col" class="num">#</th>'
        f'<th scope="col">Failure</th><th scope="col" class="num">{first}</th>'
        '<th scope="col" class="num">Fails within</th><th scope="col">Time to failure</th>'
        '<th scope="col" class="num">Reserve (5 to 95%)</th>'
        f'<th class="scale">{_axis(decades)}</th></tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table>"
    )


def _works_section(d: dict) -> list[str]:
    if not d.get("works"):
        return []
    colours = {"fails": "bad", "only just": "warn"}
    rows = [
        [
            f'<span class="{colours.get(state, "")}">{_e(state)}</span>',
            _e(_words(title)),
            _e(reserve),
            _e(_words(why)),
        ]
        for state, title, reserve, why in _work_rows(d["works"])
    ]
    return ["<h2>Does it work?</h2>", _html_table(["State", "Check", "Reserve", "Why"], rows)]


def _ranking(d: dict) -> list[str]:
    rows = d["ranking"]
    out = [f"<h2>{_heading(d)}</h2>"]
    if not rows:
        return [*out, _p(d.get("ranking_note") or "Nothing could be ranked.")]
    wanted = _quantity(d["life_wanted"]["value"], d["life_wanted"]["unit"])
    if d["survive_share"] <= 0.5:
        order, first = (
            "how often each fails first",
            "First in: share of all samples in which it fails first.",
        )
    else:
        order, first = (
            "how often each is nearest to failing",
            "Nearest in: share of all samples in which nothing fails and it is nearest to failing.",
        )
    decades = _decades(rows)
    off = any(_off_axis(r["reserve"], decades) for r in rows)
    arrow = " An arrow in the chart points to a median off its axis." if off else ""
    out.append(
        _p(
            f"Sorted by {order}. {first} Fails within: share in which it fails "
            f"within {wanted}. Reserve: how many times larger the loads could be before it does, "
            f"as the median and the 5 to 95% range. {TIMES}{arrow}",
            "quiet lead",
        )
    )
    out.append(_ranking_table(d, rows[:SHOWN], decades))
    if len(rows) > SHOWN:
        out.append(
            f"<details><summary>{len(rows) - SHOWN} more that were checked</summary>"
            f"{_ranking_table(d, rows[SHOWN:], decades)}</details>"
        )
    return out


def _need(need: str) -> str:
    """A field of the load case is shown as it is typed, anything else as words."""
    if re.match(r"\[?[a-z][\w-]*(\.[\w-]+)+\]?($|\s)", need):
        return f'<span class="key">{_e(need)}</span>'
    return _e(names.cap(_words(need)))


def _undecided(gap: dict) -> bool:
    """Whether what is missing is a yes or no to joints of an import, which its reason names."""
    return any(need.startswith("proposal.") for need in gap["needs"])


def _missing_section(d: dict) -> list[str]:
    out = ["<h2>Could not be assessed</h2>"]
    if not d["not_assessed"]:
        return [*out, "<p>Nothing was reported as not assessed.</p>"]
    out.append(_p("These have not passed. Any of them could fail first.", "lead"))
    rows = [
        [
            _e(_where(n["where"])),
            _e(names.cap(_words(n["title"]))),
            _e(names.cap(_words(n["reason"]))),
            "Accept or refuse in the app"
            if _undecided(n)
            else "<br>".join(_need(need) for need in n["needs"]),
        ]
        for n in d["not_assessed"]
    ]
    out.append(_html_table(["Where", "What", "Why", "What to give"], rows, kind="give"))
    return out


def _change_section(d: dict, failures: dict) -> list[str]:
    out = ["<h2>What to change</h2>"]
    if not d["changes"]:
        return [*out, "<p>No change is suggested.</p>"]
    rows = [
        [
            _e(names.cap(_change(c, names.of_input(c["parameter"])))),
            _e(", ".join(dict.fromkeys(failures.get(a["mode"], "") for a in group))),
            _e(names.cap(_words(c["why"].rstrip(".")))),
            # The app writes here which parts the change would push into each other.
            f"<!--clash {n}-->" + _e(names.cap(_words(c["result"])) or "Not tried"),
        ]
        for n, group in _merged(d["changes"])
        for c in [d["changes"][n]]
    ]
    out.append(_p("Each change was tried on the whole mechanism, one at a time.", "lead"))
    out.append("<!--clashes-->")
    out.append(_html_table(["Change", "For", "Why", "Result of the trial"], rows))
    return out


def _input_cells(i: dict) -> list[str]:
    name = _e(names.of_input(i["key"]))
    if i["assumed"]:
        name += ' <span class="quiet">(assumed)</span>'
    source = f"{i['from']}. {names.cap(i['note'])}" if i["note"] else names.cap(i["from"])
    # A web address in a source keeps its underscores.
    source = " ".join(w if "://" in w else _words(w) for w in source.split(" "))
    return [name, _e(_value(i)), _e(names.cap(source))]


def _inputs_section(d: dict, failures: dict) -> list[str]:
    def outcome(i: dict, end: str) -> str:
        leader = i[f"leads_if_{end}"]
        name = failures.get(leader, leader) or "Nothing"
        return _e(f"{name} first, {_pct(i[f'fails_if_{end}'])} fail")

    head = ["Input", "Value", "Comes from"]
    matters = [i for i in d["inputs"] if i["has_effect"]]
    quiet = [i for i in d["inputs"] if not i["has_effect"]]
    out = ["<h2>What this rests on</h2>"]
    if d["gravity"]["changes_answer"]:
        note = f"{names.cap(d['gravity']['note'])}. It changes the answer, see the top."
        out.append(_p(_words(note), "lead"))
    if matters:
        out.append(
            _p(
                "These inputs change the ranking, the strongest first. Measure the assumed ones "
                "first.",
                "lead",
            )
        )
        rows = [[*_input_cells(i), outcome(i, "low"), outcome(i, "high")] for i in matters]
        out.append(_html_table([*head, "If it is low", "If it is high"], rows, kind="rests"))
    else:
        out.append("<p>No single input moves the ranking measurably.</p>")
    if quiet:
        out.append(
            f"<details><summary>{len(quiet)} inputs without a measurable effect</summary>"
            f"{_html_table(head, [_input_cells(i) for i in quiet], kind='rests')}</details>"
        )
    return out


def _loads_section(d: dict) -> list[str]:
    loads = d["loads"]
    named = (
        ("Radial, N", "radial"),
        ("Axial, N", "axial"),
        ("Tilting, N·m", "tilting"),
        ("Torque, N·m", "torque"),
        ("Turning, rpm", "turning"),
        ("Sliding, mm/s", "sliding"),
        ("Rubbing, mm/s", "surface_speed"),
    )
    out = ["<h2>Loads found</h2>", _p("Peaks over one cycle, with typical values.", "lead")]
    rows = []
    for j in loads["joints"]:
        # Anything smaller than this is rounding in the solver.
        cells = [
            _e("" if j.get(key) is None else _fmt(j[key] if j[key] > 1e-6 else 0))
            for _, key in named
        ]
        rows.append([_e(names.cap(_words(j["joint"]))), *cells])
    if rows:
        out.append(
            _html_table(["Joint", *(h for h, _ in named)], rows, tuple(range(1, len(named) + 1)))
        )
    drive = loads["drive"]
    if drive:
        out.append(_p(_words(_drive_line(drive))))
    out += [
        _p(_words(f"{names.cap(j['joint'])}: {j['note']}")) for j in loads["joints"] if j["note"]
    ]
    return out


def _limits_section(d: dict) -> list[str]:
    out = ["<h2>Assumptions and limits</h2>"]
    gaps = [
        [
            _e(_where(g["where"])),
            _e(names.cap(_words(g["reason"]))),
            _e(names.cap(_words(g["effect"]))),
        ]
        for g in d["loads"]["gaps"]
    ]
    if gaps:
        out += ["<h3>Not used from the design</h3>", _html_table(["Where", "What", "Effect"], gaps)]
    notes = [[_e(names.cap(_words(note)))] for note in d["loads"]["notes"]]
    if notes:
        out += [
            "<h3>Left out or assumed in the loads</h3>",
            _html_table(["What"], notes, kind="plain"),
        ]
    applies: dict[str, list[str]] = {}
    ranks = {r["mode"]: str(r["rank"]) for r in d["ranking"]}
    ranks |= _check_names(d)  # these have no rank, so they go by their names
    for m in d["modes"]:
        for limit in m["limits"]:
            applies.setdefault(limit, []).append(ranks[m["mode"]])
    if applies:
        rows = [[_e(_words(limit)), _e(", ".join(at))] for limit, at in applies.items()]
        out += [
            "<h3>Where a formula may not hold</h3>",
            _html_table(["Limit", "Applies to"], rows),
        ]
    return out if len(out) > 1 else []


def _method_section(d: dict, failures: dict) -> list[str]:
    inputs = {i["key"]: i for i in d["inputs"]}
    ranks = {r["mode"]: r["rank"] for r in d["ranking"]}
    out = ["<h2>Method, by check</h2>"]
    for m in d["modes"]:
        figures = [
            [_e(names.cap(_words(name))), _e(_quantity(v["value"], v["unit"]))]
            for name, v in m["figures"].items()
        ]
        used = [
            (
                f"{names.of_input(k)} {_quantity(inputs[k]['value'], inputs[k]['unit'])}"
                if k in inputs
                else names.of_input(k)
            )
            for k in m["inputs"]
        ]
        number = f"{ranks[m['mode']]}. " if m["mode"] in ranks else ""
        out.append(
            f'<details class="failure"><summary>{number}{_e(failures[m["mode"]])}'
            f"</summary>{_p(names.cap(_words(m['method'])))}"
        )
        if figures:
            out.append(_html_table(["Figure", "Value"], figures, (1,), "figures"))
        if used:
            out.append(_p(f"Inputs: {'; '.join(used)}."))
        out.append(f'<p class="quiet">Check id <span class="key">{_e(m["mode"])}</span></p>')
        out.append("</details>")
    return out if d["modes"] else []


def _jobs_section(d: dict) -> list[str]:
    if not d.get("jobs"):
        return []
    head, *rows = cases.table(d["jobs"])
    cells = "".join(f"<tr>{''.join(f'<td>{_e(c)}</td>' for c in row)}</tr>" for row in rows)
    heads = "".join(f"<th>{_e(c)}</th>" for c in head)
    return [
        "<h2>Failures against jobs</h2>",
        _p(cases.SAID),
        f"<table><thead><tr>{heads}</tr></thead><tbody>{cells}</tbody></table>",
    ]


def _sub(text: str) -> str:
    """A symbol, or a formula in symbols: what follows an underscore goes below the line."""
    return re.sub(r"([^\W\d_])_(\w+)", r"\1<sub>\2</sub>", _e(text))


def _working_section(d: dict) -> list[str]:
    """Each result written out by hand, folded away. The order is that of the report."""
    if not d.get("working"):
        return []
    out = [
        "<h2>The working</h2>",
        _p(
            "Each sum with its own numbers, typical values only. Every last line is the "
            "reserve that the program found.",
            "lead",
        ),
    ]
    for sheet in d["working"].values():
        given = [
            [
                f"{_sub(i['symbol'])}, {_e(i['words'])}",
                _e(i["value"]),
                _e(i["range"]),
                _e(names.cap(_words(i["from"]))),
            ]
            for i in sheet["inputs"]
        ]
        steps = []
        for s in sheet["steps"]:
            sum_ = (
                f"{_sub(s['symbol'])} = {_sub(s['symbols'])}<br>"
                f"{_sub(s['symbol'])} = {_e(s['numbers'])} = <b>{_e(s['result'])}</b>"
                if s["formula"]
                else f"{_sub(s['symbol'])} = <b>{_e(s['result'])}</b>"
            )
            steps.append([_e(names.cap(_words(s["words"]))), sum_])
        out.append(
            f'<details class="failure"><summary>{_e(sheet["name"])}</summary>'
            f"{_p(_words(sheet['question']))}"
        )
        if given:
            out.append(_html_table(["Goes in", "Value", "Range", "Comes from"], given))
        out.append(_html_table(["Step", "Sum"], steps))
        for limit in sheet["leaves_out"]:
            out.append(_p(_words(f"Leaves out or assumes: {limit}"), "quiet"))
        out.append(f'<p class="quiet">Formulas and sources: {_e(sheet["source"])}</p></details>')
    return out


def _numbers_section(d: dict) -> list[str]:
    """Every number, its range, where it is from and why the person thinks it is right."""
    inputs = [i for i in d["inputs"] if i["value"] is not None]
    if not inputs:
        return []
    why = d.get("why", {})
    rows = []
    for i in inputs:
        given = why.get(i["key"])
        said = _e(given) if given else '<span class="quiet">no reason given</span>'
        rows.append([*_input_cells(i), f'<span data-why="{_e(i["key"])}">{said}</span>'])
    out = ["<h2>Numbers and reasons</h2>"]
    gone = [key for key in why if key not in {i["key"] for i in inputs}]
    if gone:
        out.append(_p(f"Reasons given for values that this test did not use: {', '.join(gone)}."))
    head = ["Number", "Value", "Comes from", "Why this value"]
    out.append(_html_table(head, rows, kind="rests"))
    return out


def _contents(body: list[str]) -> str:
    """A list of the sections. No links: a saved report has none."""
    names = [found[1] for found in (re.fullmatch(r"<h2>(.*)</h2>", p) for p in body) if found]
    return f'<ol class="contents">{"".join(f"<li>{name}</li>" for name in names)}</ol>'


def one_page(d: dict) -> str:
    """One side of paper for a meeting. What was not looked at is never cut."""
    top = d["ranking"][:3]
    failures = [
        [
            _e(r["name"]),
            _e(_bound(r["reserve"], "median")),
            _e(_tight(_life(r["life"]))),
        ]
        for r in top
    ]
    assumed = [i for i in d["inputs"] if i["assumed"]]
    assumed.sort(key=lambda i: -(i["shift"] or 0))
    told = [f"{names.of_input(i['key'])} {_quantity(i['value'], i['unit'])}" for i in assumed[:6]]
    if len(assumed) > 6:
        told.append(f"and {len(assumed) - 6} more, listed in the full report")
    missed = [
        f"{_words(n['where'])}: {_words(n['title'])}. {names.cap(_words(n['reason']))}."
        for n in d["not_assessed"]
    ]
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(d['design'])}: one page</title>",
        f"<style>{_CSS}{_ONE_CSS}</style></head><body>",
        _title_block(d),
        "<!--picture--><!--notes-->",
        _answer(d),
    ]
    if failures:
        out.append("<h2>Nearest to failing</h2>")
        out.append(_html_table(["Failure", "Reserve", "Time to failure"], failures))
    out.append("<h2>Assumed</h2>")
    out.append(_p(f"{'; '.join(told)}." if told else "No input was assumed."))
    out.append("<h2>Not looked at</h2>")
    if missed:
        out.append(_p("None of these has passed."))
        out.append("<ul>" + "".join(f"<li>{_e(line)}</li>" for line in missed) + "</ul>")
    else:
        out.append(_p("Nothing was reported as not assessed."))
    out.append("</body></html>")
    return "\n".join(out) + "\n"


def to_html(d: dict) -> str:
    failures = {r["mode"]: r["name"] for r in d["ranking"]} | _check_names(d)
    body = [
        *_works_section(d),
        *_ranking(d),
        *_jobs_section(d),
        *_missing_section(d),
        *_change_section(d, failures),
        *_inputs_section(d, failures),
        *_numbers_section(d),
        *_experiments_section(d),
        *_print_section(d),
        *_loads_section(d),
        *_limits_section(d),
        *_method_section(d, failures),
        *_working_section(d),
    ]
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(d['design'])}: what breaks first</title>",
        f"<style>{_CSS}</style></head><body>",
        _title_block(d),
        "<!--picture--><!--notes-->",  # the app puts them here
        _answer(d),
        _contents(body),
        *body,
        "</body></html>",
    ]
    return "\n".join(out) + "\n"
