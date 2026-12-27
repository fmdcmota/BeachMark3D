"""The report: one dictionary, printed as text, HTML or (by the caller) JSON.

Both renderers read only the dictionary, so the three outputs cannot disagree. Numbers
in it are in display units, and anything not finite is null with a flag beside it.
"""

from __future__ import annotations

import math
import textwrap
from html import escape

import numpy as np

from . import __version__
from .checks.base import Context
from .model import Origin, Value
from .results import Influence, Mode, Ranking, Standing
from .units import UnitError, parse_unit

LEGEND = (
    "Leads: {leads}. Fails: share of samples in which it fails within the wanted life. Reserve: "
    "how many times larger the loads could be before it does."
)
LEADS = {
    True: "share of the samples with a failure in which it comes first",
    False: "share of the samples with no failure in which it is nearest to failing",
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
        "where": m.where,
        "part": m.part,
        "kind": m.kind,
        "title": m.title,
        "lead_share": _num(s.lead_share),
        "fail_share": _num(s.fail_share),
        "reserve": _range(s.reserve, "", "unlimited"),
        "life": life,
    }


def _changes(standings: list[Standing]) -> list[dict]:
    return [
        {
            "parameter": f.parameter,
            "change": f.change,
            "from": _num(f.now),
            "to": _num(f.to),
            "unit": f.unit,
            "why": f.why,
            "result": f.result,
            "mode": m.id,
        }
        for m in [s.mode for s in standings]
        for f in m.fixes
    ]


def _input(key: str, value: Value, i: Influence | None = None) -> dict:
    nominal, unit = _display(value.nominal, value.unit)
    source = _FROM[value.origin]
    if value.source and value.origin in (Origin.TABLE, Origin.DEFAULT):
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
    for name, r in motion.reaction.items():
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
        iface = ctx.mech.interfaces.get(name)
        if iface and "d" in iface.dims:
            rubbing = _peak(np.abs(motion.spin[name])) * iface.dims["d"].nominal / 2
            row["surface_speed"] = _display(rubbing, "mm")[0]
            row["surface_speed_unit"] = "mm/s"
        row["note"] = ""
        row["unique"] = not shared
        row["spread"] = _num(det.spread) if det else None
        if shared and det.matters:
            row["note"] = (
                f"This load is not unique. It is shared with {', '.join(others) or 'the drive'}. "
                f"How stiff each joint is moves it by {det.moves}."
            )
        out.append(row)
    return out


def _sharing(ctx: Context) -> list[str]:
    """What to say about joints that hold more than they need to, where it changes little."""
    little = [n for n, d in ctx.motion.determinate.items() if not d.fixed and not d.matters]
    if not little:
        return []
    return [
        f"{', '.join(little)}: held in more ways than needed, so statics alone does not give "
        "their loads. How stiff each joint is moves them by less than 2%."
    ]


def _drive(ctx: Context) -> dict | None:
    mech, motion = ctx.mech, ctx.motion
    drive = mech.drive
    if drive is None:
        return None
    joint = mech.joints.get(drive.joint)
    linear = joint is not None and joint.kind == "prismatic"
    unit, at_unit = ("N", "mm") if linear else ("N*m", "deg")
    effort = np.abs(motion.effort[0])
    step = int(np.argmax(np.where(np.isfinite(effort), effort, -1.0)))
    return {
        "joint": drive.joint,
        "peak": _peak(effort),
        "unit": unit,
        "at_cycle_fraction": _num(step / len(motion.time)),
        "at_position": _display(float(motion.drive[step]), at_unit)[0],
        "at_position_unit": at_unit,
        "available": _display(drive.effort.nominal, unit)[0] if drive.effort else None,
        "jams": bool(motion.jammed[0].any()),
        "jam_share": _num(motion.jammed.any(axis=1).mean()),
    }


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
        "limits": list(m.limits),
        "inputs": list(m.inputs),
    }


def to_dict(ctx: Context, ranking: Ranking) -> dict:
    wanted = ctx.mech.duty.life.nominal
    return {
        "schema": 1,
        "tool": "beachmark3d",
        "version": __version__,
        "design": ctx.mech.name,
        "verdict": ranking.verdict,
        "first_after": ranking.first_after and _range(ranking.first_after, "h", "never"),
        "confidence": ranking.confidence,
        "disclaimer": DISCLAIMER,
        "survive_share": _num(ranking.survive_share),
        "legend": LEGEND.format(leads=LEADS[ranking.survive_share <= 0.5]),
        "life_wanted": {"value": _display(wanted, "h")[0], "unit": "h"},
        "units": {
            "share": "fraction of samples, 0 to 1",
            "reserve": "times the load at which it fails within the wanted life",
        },
        "ranking": [_row(i, s, wanted) for i, s in enumerate(ranking.standings, 1)],
        "not_assessed": [
            {
                "where": n.where,
                "title": _plain(n.title),
                "reason": n.reason,
                "needs": list(n.needs),
                "names": list(n.names or (n.where,)),
            }
            for n in ranking.not_assessed
        ],
        "changes": _changes(ranking.standings),
        "inputs": _inputs(ctx, ranking),
        "loads": {
            "joints": _joint_loads(ctx),
            "drive": _drive(ctx),
            "notes": _sharing(ctx) + list(ctx.motion.notes),
            "gaps": [
                {"where": g.where, "reason": g.reason, "effect": g.effect} for g in ctx.mech.gaps
            ],
        },
        "modes": [_mode(s.mode) for s in ranking.standings],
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
    return "<1%" if 0 < x < 0.005 else f"{x:.0%}"


def _bound(r: dict, key: str, flag: str, word: str) -> str:
    return word if r[flag][key] else _fmt(r[key])


def _reserve(r: dict) -> str:
    lo, mid, hi = (_bound(r, k, "unlimited", "no limit") for k in ("low", "median", "high"))
    return f"{mid} ({lo} to {hi})"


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


def _change(c: dict) -> str:
    text = f"{c['change']} {c['parameter']}"
    if c["from"] is not None:
        text += f" from {_fmt(c['from'])}"
    if c["to"] is not None:
        text += f" to {_fmt(c['to'])}"
    return f"{text} {c['unit']}".rstrip()


def _advice(c: dict) -> str:
    """One suggested change as a line of the report."""
    why = c["why"].rstrip(".")
    return f"{_change(c)}: {why[:1].lower()}{why[1:]}. {c['result']}".rstrip() + f" [{c['mode']}]"


def _value(i: dict) -> str:
    text = f"{_fmt(i['value'])} {i['unit']}".rstrip()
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


def _joint_line(j: dict) -> str:
    named = (
        ("radial", "radial", "N"),
        ("axial", "axial", "N"),
        ("tilting", "tilting", "N*m"),
        ("turning", "turning", "rpm"),
        ("sliding", "sliding", "mm/s"),
        ("rubbing", "surface_speed", "mm/s"),
    )
    # Anything smaller than this is rounding in the solver.
    parts = [f"{word} {_fmt(j[key])} {unit}" for word, key, unit in named if j.get(key, 0) > 1e-6]
    parts = parts or ["no load"]
    line = f"{j['joint']}: {', '.join(parts)}."
    return f"{line} {j['note']}".rstrip()


def _drive_line(d: dict) -> str:
    line = (
        f"Drive at {d['joint']}: peak {_fmt(d['peak'])} {d['unit']}, "
        f"{_pct(d['at_cycle_fraction'])} into the cycle "
        f"({_fmt(d['at_position'])} {d['at_position_unit']})."
    )
    if d["available"] is not None:
        line += f" Available: {_fmt(d['available'])} {d['unit']}."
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
    return "; ".join(f"{k} {_fmt(v['value'])} {v['unit']}".rstrip() for k, v in figures.items())


# Plain text.

_COLUMNS = (3, 35, 5, 5, 20, 25)


def _clean(s: str) -> str:
    """Names come from a file, so they must not be able to steer the terminal."""
    return "".join(c if c.isprintable() else " " for c in s)


def _wrap(text: str, indent: str = "  ", hang: str = "    ") -> list[str]:
    return textwrap.wrap(_clean(text), 96, initial_indent=indent, subsequent_indent=hang)


def _table(rows: list[tuple[str, ...]]) -> list[str]:
    out = []
    for row in rows:
        cells = [textwrap.wrap(_clean(c), w) for c, w in zip(row, _COLUMNS, strict=True)]
        for i in range(max(len(c) for c in cells)):
            line = " ".join(
                (c[i] if i < len(c) else "").ljust(w) for c, w in zip(cells, _COLUMNS, strict=True)
            )
            out.append(line.rstrip())
    return out


def _text_rows(rows: list[dict]) -> list[str]:
    head = ("#", "part: how it fails", "leads", "fails", "reserve (5 to 95)", "time to failure")
    body = [
        (
            str(r["rank"]),
            f"{r['part']}: {r['title']} ({r['kind']}, {r['mode']})",
            _pct(r["lead_share"]),
            _pct(r["fail_share"]),
            _reserve(r["reserve"]),
            _life(r["life"]),
        )
        for r in rows
    ]
    return _table([head, *body])


def to_text(d: dict) -> str:
    life = f"{_fmt(d['life_wanted']['value'])} {d['life_wanted']['unit']}"
    out = [*_wrap(f"{d['design']}: {d['verdict']}", "", "")]
    out += [f"Confidence: {d['confidence']}", d["disclaimer"], ""]

    out += [f"RANKING (wanted life {life})"]
    out += _wrap(d["legend"], "", "")
    out += _text_rows(d["ranking"][:SHOWN]) if d["ranking"] else ["  Nothing could be ranked."]
    if len(d["ranking"]) > SHOWN:
        out += ["", "Everything else that was checked"]
        out += _text_rows(d["ranking"][SHOWN:])

    out += ["", "COULD NOT BE ASSESSED (none of these has passed)"]
    for n in d["not_assessed"]:
        out += _wrap(f"{n['where']}: {n['title']}. {n['reason']}.")
        if n["needs"]:
            out += _wrap(f"give: {', '.join(n['needs'])}", "    ", "      ")
    if not d["not_assessed"]:
        out.append("  Nothing was reported as not assessed.")

    out += ["", "WHAT TO CHANGE"]
    for c in d["changes"]:
        out += _wrap(_advice(c))
    if not d["changes"]:
        out.append("  No change is suggested.")

    out += ["", "WHAT THIS RESTS ON"]
    matters = [i for i in d["inputs"] if i["has_effect"]]
    quiet = [i for i in d["inputs"] if i["assumed"] and not i["has_effect"]]
    for i in matters:
        out += _wrap(f"{i['key']} = {_value(i)}; {_origin(i)}. {_switch(i)}")
    if not matters:
        out.append("  No single input moves the ranking measurably.")
    if len(quiet) >= 6:
        out.append(f"  {len(quiet)} more assumptions have no measurable effect (see HTML or JSON).")
    else:
        for i in quiet:
            out += _wrap(f"{i['key']} = {_value(i)}; {_origin(i)}. No measurable effect.")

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

_CSS = """
:root{color-scheme:light dark;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;
--axis:#c2c2c2;--blue:#257de0;--red:#dc3c3d}
@media(prefers-color-scheme:dark){:root{--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--axis:#474747;--blue:#338ced;--red:#dc3c3d}}
body{margin:0 auto;max-width:60rem;padding:1rem;background:var(--surface);color:var(--ink);
font:15px/1.45 system-ui,sans-serif;overflow-wrap:anywhere}
h1{font-size:1.35rem;margin:.2rem 0}h2{font-size:1.05rem;margin:1.8rem 0 .5rem}
.quiet{color:var(--ink2);font-size:.9rem}.verdict{font-size:1.15rem;font-weight:600}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;vertical-align:top;padding:.35rem .5rem .35rem 0;
border-bottom:1px solid var(--grid)}
th{color:var(--ink2);font-weight:500;font-size:.85rem}
li,details{margin:.3rem 0}summary{cursor:pointer}
svg{display:block;font-size:12px;overflow:visible}svg text{fill:var(--ink)}
svg .tick{fill:var(--ink2)}
@media(max-width:640px){table,tbody,tr,td{display:block}thead{display:none}
tr{border-bottom:1px solid var(--axis);padding:.4rem 0}td{border:0;padding:.05rem 0}
td::before{content:attr(data-label) ": ";color:var(--ink2)}}
@media print{body{max-width:none;font-size:11pt}tr,svg{break-inside:avoid}
details::details-content{content-visibility:visible;display:block}}
"""


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(t)}</li>" for t in items) + "</ul>"


def _html_table(head: list[str], rows: list[list[str]]) -> str:
    th = "".join(f'<th scope="col">{escape(h)}</th>' for h in head)
    body = "".join(
        "<tr>"
        + "".join(
            f'<td data-label="{escape(h)}">{escape(c)}</td>' for h, c in zip(head, row, strict=True)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _html_rows(rows: list[dict]) -> str:
    head = ["#", "Part", "How it fails", "Leads", "Fails", "Reserve (5 to 95)", "Time to failure"]
    return _html_table(
        head,
        [
            [
                str(r["rank"]),
                r["part"],
                f"{r['title']} ({r['kind']}, {r['mode']})",
                _pct(r["lead_share"]),
                _pct(r["fail_share"]),
                _reserve(r["reserve"]),
                _life(r["life"]),
            ]
            for r in rows
        ],
    )


def _chart(rows: list[dict]) -> str:
    """Reserve of each failure on a log axis. Positions are percentages, so text keeps
    its size on a narrow screen."""
    found = [
        r["reserve"][k] for r in rows for k in ("low", "median", "high") if r["reserve"][k]
    ] or [1.0]
    first = max(-2, min(-1, math.floor(math.log10(min(found)))))
    last = min(2, max(1, math.ceil(math.log10(max(found)))))

    def x(r: dict, key: str) -> float:
        if r["unlimited"][key]:
            return 98.0
        v = math.log10(r[key]) if r[key] else first
        return round(2 + 96 * (min(max(v, first), last) - first) / (last - first), 2)

    step, top = 40, 34
    height = top + step * len(rows) + 20
    one = 2 + 96 * -first / (last - first)
    out = [
        f'<svg width="100%" height="{height}" role="img" aria-label="Reserve of each failure '
        'on a log scale. Left of the line at 1 it fails within the wanted life.">',
        f'<text x="{one - 1:.2f}%" y="12" text-anchor="end">fails in life &#8592;</text>',
        f'<text x="{one + 1:.2f}%" y="12">&#8594; lasts</text>',
    ]
    for e in range(first, last + 1):
        at = 2 + 96 * (e - first) / (last - first)
        colour, width = ("var(--ink2)", 1.5) if e == 0 else ("var(--grid)", 1)
        out.append(
            f'<line x1="{at:.2f}%" x2="{at:.2f}%" y1="18" y2="{height - 18}" '
            f'stroke="{colour}" stroke-width="{width}"/>'
            f'<text class="tick" x="{at:.2f}%" y="{height - 4}" text-anchor="middle">'
            f"{10.0**e:g}</text>"
        )
    for i, row in enumerate(rows):
        r, y = row["reserve"], top + step * i
        mid = _bound(r, "median", "unlimited", "no limit")
        fails = not r["unlimited"]["median"] and r["median"] is not None and r["median"] < 1
        colour = "var(--red)" if fails else "var(--blue)"
        label = f"{row['rank']}. {row['part']}: {row['title']}"
        label = label if len(label) <= 40 else label[:39] + "…"
        out.append(
            f"<g><title>{escape(row['mode'])}: reserve {escape(_reserve(r))}</title>"
            f'<text x="0" y="{y}">{escape(label)}</text>'
            f'<text x="100%" y="{y}" text-anchor="end">{escape(mid)}</text>'
            f'<line x1="{x(r, "low")}%" x2="{x(r, "high")}%" y1="{y + 12}" y2="{y + 12}" '
            f'stroke="{colour}" stroke-width="2" stroke-linecap="round"/>'
            f'<circle cx="{x(r, "median")}%" cy="{y + 12}" r="5" fill="{colour}" '
            'stroke="var(--surface)" stroke-width="2"/></g>'
        )
    out.append("</svg>")
    return "".join(out)


def to_html(d: dict) -> str:
    life = f"{_fmt(d['life_wanted']['value'])} {d['life_wanted']['unit']}"
    rows = d["ranking"]
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(d['design'])}: what breaks first</title>",
        f"<style>{_CSS}</style></head><body>",
        f"<h1>{escape(d['design'])}</h1>",
        f'<p class="verdict">{escape(d["verdict"])}</p>',
        f"<p>Confidence: <strong>{escape(d['confidence'])}</strong></p>",
        f'<p class="quiet">{escape(d["disclaimer"])}</p>',
        "<h2>Ranking</h2>",
        f'<p class="quiet">Wanted life {escape(life)}. {escape(d["legend"])}</p>',
    ]
    if rows:
        out.append(_html_rows(rows[:SHOWN]))
        if len(rows) > SHOWN:
            out.append(
                "<details><summary>Everything else that was checked</summary>"
                f"{_html_rows(rows[SHOWN:])}</details>"
            )
        out += ["<h2>Reserve, median and 5 to 95 range</h2>", _chart(rows[:SHOWN])]
    else:
        out.append("<p>Nothing could be ranked.</p>")

    out.append("<h2>Could not be assessed</h2>")
    if d["not_assessed"]:
        out.append('<p class="quiet">None of these has passed. One may fail first.</p>')
        out.append(
            _html_table(
                ["Where", "What", "Why", "What to give"],
                [
                    [n["where"], n["title"], n["reason"], ", ".join(n["needs"])]
                    for n in d["not_assessed"]
                ],
            )
        )
    else:
        out.append("<p>Nothing was reported as not assessed.</p>")

    out.append("<h2>What to change</h2>")
    if d["changes"]:
        out.append(_ul([_advice(c) for c in d["changes"]]))
    else:
        out.append("<p>No change is suggested.</p>")

    out.append("<h2>What this rests on</h2>")
    head = ["Input", "Value", "Comes from", "Effect on the ranking"]

    def inputs(items: list[dict]) -> str:
        return _html_table(
            head,
            [
                [
                    i["key"],
                    _value(i),
                    f"{i['from']}. {i['note']}".rstrip(),
                    _switch(i) or ("moves it" if i["has_effect"] else "none measurable"),
                ]
                for i in items
            ],
        )

    matters = [i for i in d["inputs"] if i["has_effect"]]
    quiet = [i for i in d["inputs"] if not i["has_effect"]]
    out.append(
        inputs(matters) if matters else "<p>No single input moves the ranking measurably.</p>"
    )
    if quiet:
        out.append(
            f"<details><summary>{len(quiet)} inputs without measurable effect</summary>"
            f"{inputs(quiet)}</details>"
        )

    out += ["<h2>Loads found</h2>", '<p class="quiet">Peaks over one cycle, nominal.</p>']
    out.append(_ul(_load_lines(d["loads"])))

    out.append("<h2>Figures, method and limits</h2>")
    for m in d["modes"]:
        out.append(
            f"<details><summary>{escape(m['mode'])}: {escape(m['title'])}</summary>"
            f"<p>{escape(_figure_line(m['figures']))}</p>"
            f"<p>Method: {escape(m['method'])}</p>{_ul(m['limits'])}</details>"
        )
    out.append(f'<p class="quiet">{escape(d["tool"])} {escape(d["version"])}</p></body></html>')
    return "\n".join(out) + "\n"
