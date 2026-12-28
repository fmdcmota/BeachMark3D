"""Standard parts: what the parts table holds, which bearing lasts, and the printer's gauge.

The figures are in data/parts.toml with their sources. A setup records the sizes themselves, so
it gives the same answer wherever it is read, and `standard = "608"` says where they came from.
"""

from __future__ import annotations

import base64
import copy
import math
import struct
import tomllib
from dataclasses import replace
from functools import cache
from importlib import resources

import numpy as np

from .model import Origin, Value


@cache
def _data() -> dict:
    packaged = resources.files(__package__).joinpath("data/parts.toml")
    return tomllib.loads(packaged.read_text(encoding="utf-8"))


def _bearings() -> list[dict]:
    table = _data()["bearings"]
    out = []
    for name, d, big, width, c, c0, rpm in table["rows"]:
        fills = {"d": f"{d:g} mm", "C": f"{c} N", "C0": f"{c0} N", "element": "ball"}
        out.append(
            {
                "name": name,
                "kind": "bearing",
                "d": d,
                "outside": big,
                "width": width,
                "what": f"{d:g} x {big:g} x {width:g} mm, C {c} N, C0 {c0} N, {rpm} rpm greased",
                "rpm": rpm,
                "C": c,
                "C0": c0,
                "source": table["source"],
                "fits": {"rolling_bearing": fills},
            }
        )
    return out


def _screws() -> list[dict]:
    table = _data().get("screws", {})
    out = []
    for name, d, pitch, head, high, flats, nut in table.get("rows", []):
        fills = {"d": f"{d:g} mm", "pitch": f"{pitch:g} mm", "length": f"{nut:g} mm"}
        what = (
            f"pitch {pitch:g} mm; socket head {head:g} mm across, {high:g} mm high; "
            f"nut {flats:g} mm across the flats, {nut:g} mm thick"
        )
        out.append(
            {
                "name": name,
                "kind": "screw",
                "d": d,
                "what": what,
                "source": table["source"],
                "fits": {"screw": fills},
            }
        )
    return out


def _plain() -> list[dict]:
    """Dowel pins, bronze bushes and round bar."""
    data = _data()
    out = []
    table = data.get("pins", {})
    for d in table.get("d", []):
        fills = {"d": f"{d:g} mm", "pin": "hardened steel"}
        out.append(
            {
                "name": f"pin {d:g}",
                "kind": "pin",
                "d": d,
                "what": f"hardened dowel pin, {d:g} mm, {table['fit']}",
                "source": table["source"],
                "fits": {"plain_pin": fills},
            }
        )
    table = data.get("bushes", {})
    for d, big, long in table.get("rows", []):
        fills = {"d": f"{d:g} mm", "length": f"{long:g} mm", "bush": "SAE 841 bronze"}
        out.append(
            {
                "name": f"bush {d:g}x{big:g}x{long:g}",
                "kind": "bush",
                "d": d,
                "what": f"sintered bronze bush, {d:g} x {big:g} x {long:g} mm",
                "source": table["source"],
                "fits": {"plain_pin": fills},
            }
        )
    table = data.get("shafts", {})
    for d in table.get("d", []):
        fills = {"d": f"{d:g} mm"}
        out.append(
            {
                "name": f"shaft {d:g}",
                "kind": "shaft",
                "d": d,
                "what": f"round bar, {d:g} mm",
                "source": table["source"],
                "fits": {"shaft": fills, "press_fit": fills},
            }
        )
    return out


@cache
def _listed() -> tuple[dict, ...]:
    return tuple(_bearings() + _screws() + _plain())


def listed() -> list[dict]:
    """Every standard part, as the app shows them. `fits` says what it fills in, for each kind
    of joint or part that can take it."""
    return copy.deepcopy(list(_listed()))


def find(name: str) -> dict | None:
    return next((copy.deepcopy(p) for p in _listed() if p["name"] == name), None)


def source_of(part: dict, kind: str, key: str, value: Value) -> str | None:
    """What to call the source of `value`, if it is the figure the table gives for `key`."""
    text = part["fits"].get(kind, {}).get(key)
    if not text or not text.endswith((" mm", " N")):
        return None
    given = float(text.split()[0]) * (1e-3 if text.endswith(" mm") else 1.0)
    if math.isclose(given, value.nominal, rel_tol=1e-9):
        return f"parts table, {part['name']}: {part['source']}"
    return None


# Which bearing lasts


def search(
    mech,
    loadcase: dict,
    joint: str,
    hours: float,
    *,
    bore: float | None = None,
    folder=None,
    masses: dict | None = None,
) -> dict:
    """Every bearing of the table at `joint`, under the loads that the present setup gives.

    A bearing "lasts" when its L10 life, which nine in ten reach, is at least `hours` with
    every input at its typical value, its static rating holds the largest load and it is not
    turned faster than its grease allows. `mech` is changed. `bore`, in mm, keeps to the
    bearings that go on a shaft of that size.
    """
    from .api import InputError, assess
    from .checks import bearing
    from .results import MissingInput
    from .sampling import Sampler

    if joint not in mech.joints:
        raise InputError(f"there is no joint {joint}")
    if not (math.isfinite(hours) and hours > 0):
        raise InputError("give a number of hours above zero")
    rows = [p for p in _listed() if p["kind"] == "bearing"]
    if bore is not None:
        rows = [p for p in rows if abs(p["d"] - bore) < 0.05]
        if not rows:
            return {"rows": [], "why": f"No bearing in the table has a bore of {bore:g} mm."}
    case = copy.deepcopy(loadcase)
    case.setdefault("joint", {})[joint] = {
        "type": "rolling_bearing",
        **rows[0]["fits"]["rolling_bearing"],
    }
    ctx, _, _ = assess(mech, case, Sampler(100, 1), 72, folder=folder, masses=masses, compare=False)
    if ctx.motion.blocked:
        return {"rows": [], "why": "The mechanism does not move, so there are no loads to use."}
    iface = ctx.mech.interfaces[joint]
    rpm = float(np.abs(ctx.motion.spin[joint]).max()) * 30 / math.pi
    out = []
    for part in rows:
        dims = dict(iface.dims)
        for key, scale, unit in (("d", 1e-3, "mm"), ("C", 1.0, "N"), ("C0", 1.0, "N")):
            dims[key] = Value(part[key] * scale, unit, Origin.TABLE, "parts table")
        item = replace(iface, dims=dims)
        own = replace(ctx, sampler=Sampler(100, 1))
        try:
            life = bearing.fatigue_life(own, item)
            static = float(bearing.static_load(own, item).reserve[0])
        except MissingInput as missing:
            return {"rows": [], "why": f"It cannot be worked out: {missing}."}
        l10 = math.inf if life is None else float(life.figures["L10 life"][0]) / 3600
        fast = rpm > part["rpm"]
        out.append(
            {
                "name": part["name"],
                "d": part["d"],
                "outside": part["outside"],
                "width": part["width"],
                "hours": l10 if math.isfinite(l10) else None,
                "static": static if math.isfinite(static) else None,
                "fast": fast,
                "lasts": l10 >= hours and static >= 1 and not fast,
            }
        )
    # The smallest that does comes first.
    out.sort(key=lambda r: (not r["lasts"], r["outside"], r["width"]))
    return {"rows": out, "rpm": rpm, "why": ""}


# The printer's gauge: a plate with seven holes and one pin, printed flat.

PIN = 8.0  # mm
OVER = (0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5)  # how much over the pin each hole is, mm
_CELL, _THICK, _AROUND = 14.0, 5.0, 96


def _ring(radius: float, x: float, z: float) -> list[tuple]:
    turns = [2 * math.pi * k / _AROUND for k in range(_AROUND)]
    return [(x + radius * math.cos(a), radius * math.sin(a), z) for a in turns]


def gauge_triangles() -> list[tuple]:
    """The gauge as triangles, in mm, wound so that each faces outwards.

    The hole next to the point is the smallest, and they grow from there. The pin stands on
    a round foot, beside the plate.
    """
    out: list[tuple] = []

    def quad(a, b, c, d):
        out.extend([(a, b, c), (a, c, d)])

    half = _CELL / 2
    for i, over in enumerate(OVER):
        x = i * _CELL
        rim = []  # the square round the hole, at the same angles as the hole
        for k in range(_AROUND):
            a = 2 * math.pi * k / _AROUND
            c, s = math.cos(a), math.sin(a)
            far = half / max(abs(c), abs(s))
            rim.append((x + round(far * c, 6), round(far * s, 6)))
        low, high = _ring((PIN + over) / 2, x, 0.0), _ring((PIN + over) / 2, x, _THICK)
        for k in range(_AROUND):
            j = (k + 1) % _AROUND
            (ax, ay), (bx, by) = rim[k], rim[j]
            quad(high[k], (ax, ay, _THICK), (bx, by, _THICK), high[j])
            quad(low[k], low[j], (bx, by, 0.0), (ax, ay, 0.0))
            quad(low[k], high[k], high[j], low[j])
            edge = abs(ay - by) < 1e-6 and abs(abs(ay) - half) < 1e-6
            last = i == len(OVER) - 1 and abs(ax - x - half) < 1e-6 and abs(bx - x - half) < 1e-6
            if edge or last:
                quad((ax, ay, 0.0), (bx, by, 0.0), (bx, by, _THICK), (ax, ay, _THICK))
        if i == 0:  # the point, fanned onto the left side of the first cell
            tip = -half - 6.0
            side = sorted((q for q in rim if abs(q[0] + half) < 1e-6), key=lambda q: q[1])
            for (ax, ay), (bx, by) in zip(side, side[1:], strict=False):
                out.append(((tip, 0.0, _THICK), (ax, ay, _THICK), (bx, by, _THICK)))
                out.append(((tip, 0.0, 0.0), (bx, by, 0.0), (ax, ay, 0.0)))
            (ax, ay), (bx, by) = side[0], side[-1]
            quad((tip, 0.0, 0.0), (ax, ay, 0.0), (ax, ay, _THICK), (tip, 0.0, _THICK))
            quad((bx, by, 0.0), (tip, 0.0, 0.0), (tip, 0.0, _THICK), (bx, by, _THICK))
    _pin(out, quad, -half - 20.0)
    return out


def _pin(out: list, quad, x: float) -> None:
    foot, tall, long = 7.0, 3.0, 13.0
    base, step = _ring(foot, x, 0.0), _ring(foot, x, tall)
    root, end = _ring(PIN / 2, x, tall), _ring(PIN / 2, x, long)
    for k in range(_AROUND):
        j = (k + 1) % _AROUND
        out.append(((x, 0.0, 0.0), base[j], base[k]))
        out.append(((x, 0.0, long), end[k], end[j]))
        quad(base[k], base[j], step[j], step[k])
        quad(step[k], step[j], root[j], root[k])
        quad(root[k], root[j], end[j], end[k])


def gauge_stl() -> bytes:
    """The gauge as a binary STL file."""
    triangles = gauge_triangles()
    out = [b"BeachMark3D printer gauge, mm".ljust(80, b" "), struct.pack("<I", len(triangles))]
    for a, b, c in triangles:
        normal = np.cross(np.subtract(b, a), np.subtract(c, a))
        normal = normal / (np.linalg.norm(normal) or 1.0)
        out.append(struct.pack("<12fH", *normal, *a, *b, *c, 0))
    return b"".join(out)


def gauge() -> dict:
    return {
        "name": "printer-gauge.stl",
        "data": base64.b64encode(gauge_stl()).decode("ascii"),
        "pin": PIN,
        "over": list(OVER),
    }


# Materials of one's own, kept on this computer


def with_own(loadcase: dict, kept) -> dict:
    """`loadcase` with the [[material]] table of each material of this computer's that it
    names and does not define itself, so that it says the same on another computer."""
    if not isinstance(kept, list):
        return loadcase
    given = loadcase.get("material")
    given = given if isinstance(given, list) else []
    have = {t.get("name") for t in given if isinstance(t, dict)}
    named = {
        value
        for key in ("joint", "gear", "contact", "part")
        if isinstance(loadcase.get(key), dict)
        for table in loadcase[key].values()
        if isinstance(table, dict)
        for value in table.values()
        if isinstance(value, str)
    }
    more = [
        t
        for t in kept
        if isinstance(t, dict) and t.get("name") in named and t.get("name") not in have
    ]
    return {**loadcase, "material": given + more} if more else loadcase


# The columns of the materials library: property, what it is called, unit shown, its size in SI.
SHOWN = (
    ("density", "Density", "kg/m3", 1.0),
    ("E", "Stiffness E", "GPa", 1e9),
    ("yield_strength", "Yield strength", "MPa", 1e6),
    ("ultimate", "Breaking strength", "MPa", 1e6),
    ("fatigue_1e6", "Fatigue at a million cycles", "MPa", 1e6),
    ("layer_ratio", "Strength across layers", "", 1.0),
    ("max_temp", "Highest temperature", "degC", 1.0),
    ("pressure_limit", "Bearing pressure", "MPa", 1e6),
    ("speed_limit", "Rubbing speed", "m/s", 1.0),
    ("pv_limit", "PV limit", "MPa m/s", 1e6),
)


def materials(own: list | None) -> dict:
    """Every material with its figures and their sources, those of one's own last."""
    from .library import Library

    library = Library.load()
    table = library.names()
    problems = library.own(own or [])
    out = []
    for name in library.names():
        material = library.get(name)
        props = []
        for key, label, unit, scale in SHOWN:
            value = material.props.get(key)
            if value is None:
                continue
            offset = 273.15 if unit == "degC" else 0.0
            low, mid, high = ((x - offset) / scale for x in (value.low, value.nominal, value.high))
            props.append(
                {
                    "key": key,
                    "label": label,
                    "unit": unit,
                    "value": float(f"{mid:.4g}"),
                    "low": float(f"{low:.4g}"),
                    "high": float(f"{high:.4g}"),
                    "source": value.source,
                }
            )
        pairs = []
        for other in ("steel", name):
            pair = library.pair(name, other)
            if pair is None:
                continue
            for what, value in (("friction", pair.mu), ("wear", pair.wear_rate)):
                if value is None:
                    continue
                scale = 1.0 if what == "friction" else 1e-9  # mm3/N/m
                pairs.append(
                    {
                        "label": f"{what.capitalize()} on {other}, dry",
                        "unit": "" if what == "friction" else "mm3/N/m",
                        "value": float(f"{value.nominal / scale:.3g}"),
                        "low": float(f"{value.low / scale:.3g}"),
                        "high": float(f"{value.high / scale:.3g}"),
                        "source": value.source,
                    }
                )
        out.append(
            {
                "name": name,
                "kind": material.kind,
                "printed": material.printed,
                "own": name not in table,
                "props": props,
                "pairs": pairs,
            }
        )
    return {"materials": out, "problems": problems}
