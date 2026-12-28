"""Two experiments to do at home, and what their readings say.

Friction by tilting and wear by running one pin. The functions are pure: readings go in,
a value with its range comes out, or a `Refused` that says why no number can be taken.
The result is kept in the setup as a `[[pair]]` table, readings and all, and replaces the
built-in value of that pair for every joint made of it.

Ranges are 5 to 95%, as everywhere else. They are never narrower than the readings allow:
the scatter of repeated readings (Student's t, for the next reading and not only the mean),
never taken as less than the step of the instrument allows, joined with a fixed allowance
for how a test on a table differs from the joint in the machine.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import replace

from . import units
from .model import Origin, Value

# One-sided 95% Student t by degrees of freedom. Between rows the lower row is used.
_T = {1: 6.314, 2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895, 8: 1.860}
_T |= {9: 1.833, 14: 1.761, 19: 1.729, 29: 1.699, 59: 1.671}

LEAST_READINGS = 3
ANGLES = (1.0, 60.0)  # degrees
ANGLE_STEP = 1.0  # degrees: a protractor, the coarsest thing likely to be used
RULER_STEP = 1.0  # mm
CARRY_FRICTION = 0.15  # a flat strip is not a round pin (judgement)
LOWEST_MU = 0.02
CALLIPER = 0.03  # mm, the error of a difference of two calliper readings (judgement)
CARRY_WEAR = 0.4  # running-in, and one bush only (judgement)
LEAST_DEPTH = 0.06  # mm
G = 9.81

_WEAR = units.parse_unit("mm3/N/m")[1]
_PV = units.parse_unit("MPa m/s")[1]


class Refused(ValueError):
    """The readings do not give a number; the message says why and what to do."""


def student(df: int) -> float:
    return _T[max(k for k in _T if k <= df)]


def shown(x: float, kind: str) -> str:
    """A value as the page says it. Wear rates are small, so they are written as 3.1e-4."""
    if kind == "friction":
        return f"{x:.2f}"
    mantissa, _, power = f"{x:.1e}".partition("e")
    return f"{mantissa.removesuffix('.0')}e{int(power)}"


# Readings


def _number(raw, what: str) -> float:
    try:
        x = float(str(raw).strip().replace(",", "."))
    except (TypeError, ValueError):
        raise Refused(f"{what}: '{raw}' is not a number.") from None
    if not math.isfinite(x):
        raise Refused(f"{what}: '{raw}' is not a number.")
    return x


def _list(raw, what: str) -> list[float]:
    """Readings as a list, or as text with spaces or semicolons between them."""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = raw.replace(";", " ").replace(", ", " ").split()
    elif not isinstance(raw, list | tuple):
        raw = [raw]
    return [_number(x, what) for x in raw if str(x).strip()]


def _positive(data: dict, key: str, what: str) -> float:
    if str(data.get(key, "")).strip() == "":
        raise Refused(f"Give {what}.")
    x = _number(data[key], what[:1].upper() + what[1:])
    if x <= 0:
        raise Refused(f"{what[:1].upper() + what[1:]} must be above zero.")
    return x


def _date(raw) -> str:
    if not raw:
        return dt.date.today().isoformat()
    try:
        return dt.date.fromisoformat(str(raw)).isoformat()
    except ValueError:
        raise Refused(f"The date '{raw}' must look like 2026-12-28.") from None


def _when(data: dict) -> dict:
    """The date and the room temperature, which are kept with the readings."""
    out = {"date": _date(data.get("date"))}
    if str(data.get("temperature", "")).strip():
        temperature = _number(data["temperature"], "Room temperature")
        if not -30 <= temperature <= 80:
            raise Refused("Give the room temperature in degrees Celsius, such as 21.")
        out["temperature"] = temperature
    return out


def source(how: str, when: dict) -> str:
    day = dt.date.fromisoformat(when["date"])
    text = f"measured by you {how}, {day.day} {day:%B %Y}"
    if "temperature" in when:
        return f"{text}, at {when['temperature']:g} °C"
    return f"{text}, temperature not noted"


# Friction


def _slopes(raw, what: str, read: str, length: float) -> list[tuple[float, float]]:
    """(mu, what one step of the instrument moves mu by) for each reading."""
    out = []
    for x in _list(raw, what):
        if read == "height":
            if not 0 < x < length:
                raise Refused(
                    f"{what}: a height of {x:g} mm cannot be reached on a strip {length:g} mm long."
                )
            angle = math.asin(x / length)
            step = RULER_STEP / (length * math.cos(angle))
        else:
            angle, step = math.radians(x), math.radians(ANGLE_STEP)
        degrees = math.degrees(angle)
        if not ANGLES[0] <= degrees <= ANGLES[1]:
            why = (
                "so shallow that dust or a burr decides it"
                if degrees < ANGLES[0]
                else "so steep that the print tips or catches rather than slides"
            )
            raise Refused(
                f"{what}: {degrees:.3g}° is {why}. Readings from {ANGLES[0]:g} to "
                f"{ANGLES[1]:g}° can be used."
            )
        mu = math.tan(angle)
        out.append((mu, (1 + mu**2) * step))
    return out


def _spread(slopes: list[tuple[float, float]]) -> tuple[float, float]:
    """Mean and standard deviation, the latter never below what the instrument's step allows."""
    values = [mu for mu, _ in slopes]
    mean = statistics.fmean(values)
    step = statistics.fmean(s for _, s in slopes) / math.sqrt(12)
    return mean, max(statistics.stdev(values), step)


def friction(data: dict) -> dict:
    """What tilting says. `data` holds `keeps` (readings that keep sliding after a tap),
    optionally `starts` (starts by itself), `read` ("angle" in degrees, or "height" of the
    raised end in mm with `length`), `date` and `temperature`."""
    read = "height" if data.get("read") == "height" else "angle"
    length = 0.0
    if read == "height":
        length = _positive(data, "length", "the length of the strip, pivot to where you measure")
    keeps = _slopes(data.get("keeps"), "Keeps sliding", read, length)
    starts = _slopes(data.get("starts"), "Starts by itself", read, length)
    if len(keeps) < LEAST_READINGS:
        raise Refused("Give at least three readings of 'keeps sliding after a light tap'.")
    when = _when(data)
    n = len(keeps)
    mean, s = _spread(keeps)
    scatter = student(n - 1) * s * math.sqrt(1 + 1 / n)
    half = math.hypot(scatter, CARRY_FRICTION * mean)
    out = {
        "n": n,
        "scatter": scatter,
        "mu": (max(LOWEST_MU, min(mean, mean - half)), mean, mean + half),
        "static": None,
        "remarks": [],
    }
    if starts and len(starts) < LEAST_READINGS:
        out["remarks"].append(
            "Friction at rest needs three readings of 'starts by itself'. It is left as it was."
        )
    elif starts:
        m, k = len(starts), n
        first, s_first = _spread(starts)
        ratio = first / mean
        relative = math.hypot(s_first / math.sqrt(m) / first, s / math.sqrt(k) / mean)
        margin = student(min(m, k) - 1) * ratio * relative
        nominal = max(1.0, ratio)
        out["static"] = (max(1.0, ratio - margin), nominal, max(nominal, ratio + margin))
        if ratio < 1:
            out["remarks"].append(
                "It took less to start than to keep sliding, which friction does not do. "
                "Friction at rest is taken as no less than the moving one; check the readings."
            )
    kept = {"read": read, **when, "keeps": _list(data.get("keeps"), "")}
    if starts:
        kept["starts"] = _list(data.get("starts"), "")
    if read == "height":
        kept["length"] = length
    out["kept"] = kept
    out["source"] = source(f"by tilting, {n} readings", when)
    return out


# Wear


def pv_of(data: dict) -> tuple[float, float]:
    """(pressure in MPa, rubbing speed in m/s) of the wear test as set up."""
    d = _positive(data, "d", "the diameter of the pin")
    length = _positive(data, "length", "the length of the bush")
    mass = _positive(data, "mass", "the weight hung on it")
    rpm = _positive(data, "rpm", "the speed it turns at")
    return G * mass / (d * length), math.pi * d / 1000 * rpm / 60


def wear(data: dict, pv_limit: float) -> dict:
    """What running one pin says. `pv_limit` is the material's, in MPa m/s. `before` and
    `after` are the play in mm, one reading or several."""
    pressure, speed = pv_of(data)
    pv = pressure * speed
    if pv > pv_limit:
        raise Refused(
            f"Run it slower or lighter, or it will melt before it wears: PV would be "
            f"{pv:.3g} MPa·m/s, above the {pv_limit:.3g} this material stands."
        )
    hours = _positive(data, "hours", "the hours it ran")
    before = _list(data.get("before"), "Play before")
    after = _list(data.get("after"), "Play after")
    if not before or not after:
        raise Refused("Give the play before and after, in mm.")
    if min(before + after) < 0:
        raise Refused("Play cannot be below zero.")
    depth = statistics.fmean(after) - statistics.fmean(before)
    if depth < LEAST_DEPTH:
        raise Refused(
            f"Too little wear to read: the play grew by {depth:.3g} mm, and under "
            f"{LEAST_DEPTH:g} mm a calliper cannot tell. Run it longer."
        )
    when = _when(data)
    d, length = float(_number(data["d"], "")) / 1000, _number(data["length"], "") / 1000
    force = G * _number(data["mass"], "")
    rubbed = speed * 3600 * hours
    k = depth / 1000 * math.pi * d * length / (4 * force * rubbed)  # m2/N
    # Repeated readings of the play can show more scatter than one calliper is good for.
    error = CALLIPER
    repeated = [r for r in (before, after) if len(r) > 1]
    if repeated:
        variance = sum(statistics.variance(r) / len(r) for r in repeated)
        t = student(min(len(r) for r in repeated) - 1)
        error = max(error, t * math.sqrt(variance))
    factor = 1 + math.hypot(error / depth, CARRY_WEAR)
    count = len(before) + len(after)
    kept = {key: _number(data[key], "") for key in ("d", "length", "mass", "rpm", "hours")}
    kept |= {**when, "before": before, "after": after}
    return {
        "n": count,
        "depth": depth,
        "distance": rubbed,
        "pv": pv,
        "factor": factor,
        "wear_rate": (k / factor, k, k * factor),
        "static": None,
        "remarks": [],
        "kept": kept,
        "source": source(f"by running one pin for {hours:g} h", when),
    }


# The values as they are written, and compared with the table


def _down(x: float) -> str:
    return _sig(x, math.floor)


def _up(x: float) -> str:
    return _sig(x, math.ceil)


def _sig(x: float, to=round, figures: int = 3) -> str:
    """`x` to three figures; a range is rounded outwards, so that it is never narrowed."""
    if x == 0:
        return "0"
    step = 10.0 ** (math.floor(math.log10(abs(x))) - figures + 1)
    steps = x / step
    # A number that is three figures already must not be moved by the last bit of a float.
    steps = round(steps) if math.isclose(steps, round(steps), rel_tol=1e-9) else to(steps)
    return f"{steps * step:.{figures}g}"


def written(three: tuple[float, float, float], text: str, unit: str = "") -> dict:
    """(low, nominal, high) as a `[[pair]]` table holds it."""
    low, nominal, high = three
    end = f" {unit}" if unit else ""
    return {
        "low": _down(low) + end,
        "nominal": _sig(nominal) + end,
        "high": _up(high) + end,
        "source": text,
    }


def offer(key: str, library) -> dict | None:
    """Which experiment can find the input called `key`, if one can.

    Only for a dry pair of two known materials, with the pair's built-in value."""
    name, _, what = key.rpartition(".")
    a, _, b = name.partition(" on ")
    kind = {"friction": "friction", "wear_rate": "wear"}.get(what)
    if not kind or not b or "," in b:
        return None
    pair = library.pair(a, b)
    if pair is None or pair.key != name:
        return None
    value = pair.mu if kind == "friction" else pair.wear_rate
    if value is None:
        return None
    scale = 1 if kind == "friction" else _WEAR_PER_SI
    out = {
        "kind": kind,
        "a": pair.a,
        "b": pair.b,
        "table": {
            "low": value.low * scale if value.low is not None else None,
            "nominal": value.nominal * scale,
            "high": value.high * scale if value.high is not None else None,
        },
    }
    if kind == "wear":
        material = library.get(pair.a) or library.get(pair.b)
        limit = material and material.props.get("pv_limit")
        if not limit:
            return None
        out["pv_limit"] = limit.nominal / units.parse("1 MPa m/s", _PV, "pv").si
    return out


_WEAR_PER_SI = 1 / units.parse("1 mm3/N/m", _WEAR, "wear").si


def evaluate(kind: str, a: str, b: str, data: dict, library) -> dict:
    """One experiment's answer for the page: the numbers, the sentences, and the `[[pair]]`
    values that Use it would put into the setup."""
    found = offer(f"{a} on {b}.{'friction' if kind == 'friction' else 'wear_rate'}", library)
    if found is None:
        raise Refused(f"There is no experiment for {a} on {b}.")
    table = found["table"]
    if kind == "friction":
        result = friction(data)
        low, nominal, high = result["mu"]
        values = {"mu": written(result["mu"], result["source"])}
        values["friction_readings"] = result["kept"]
        if result["static"]:
            values["static_friction"] = written(result["static"], result["source"])
        said, unit = "Friction {}, between {} and {}.", ""
    else:
        result = wear(data, found["pv_limit"])
        low, nominal, high = (x * _WEAR_PER_SI for x in result["wear_rate"])
        values = {"wear_rate": written((low, nominal, high), result["source"], "mm3/N/m")}
        values["wear_readings"] = result["kept"]
        said, unit = "Wear rate {}, between {} and {} mm³/(N·m).", " mm³/(N·m)"

    def show(x: float) -> str:
        return shown(x, kind)

    said = said.format(show(nominal), show(low), show(high))
    if table["low"] is not None and table["high"] is not None:
        was = f"The table said {show(table['low'])} to {show(table['high'])}{unit}."
    else:
        was = f"The table said {show(table['nominal'])}{unit}."
    outside = None
    if not (table["low"] or table["nominal"]) <= nominal <= (table["high"] or table["nominal"]):
        outside = (
            "This lies outside what the table allows for. Check the readings and the units. "
            "If they are right, use it: your parts are what is being tested."
        )
    static = result["static"]
    return {
        "low": low,
        "nominal": nominal,
        "high": high,
        "n": result["n"],
        "said": said,
        "was": was,
        "table": table,
        "outside": outside,
        "remarks": result["remarks"],
        "static": static
        and f"Friction at rest is {static[1]:.2f} times the moving one, "
        f"between {static[0]:.2f} and {static[2]:.2f}.",
        "values": values,
    }


# The setup


def _value(raw, dims, where: str) -> Value:
    if not isinstance(raw, dict) or not {"low", "nominal", "high", "source"} <= raw.keys():
        raise ValueError(f"{where}: needs low, nominal, high and source")
    low, nominal, high = (units.parse(raw[k], dims, where).si for k in ("low", "nominal", "high"))
    if not 0 < low <= nominal <= high:
        raise ValueError(f"{where}: needs 0 < low <= nominal <= high")
    unit = str(raw["nominal"]).strip().partition(" ")[2]
    return Value(nominal, unit, Origin.USER, str(raw["source"]), low, high)


_KEYS = frozenset(
    "a b lubrication mu wear_rate static_friction friction_readings wear_readings".split()
)


def read_pairs(raw, library) -> tuple[list[dict], list[str]]:
    """The `[[pair]]` tables of a setup, checked, and what is wrong with them.

    Each comes out as {pair (the table's pair), mu, wear_rate, static, readings}."""
    out, errors = [], []
    if not isinstance(raw, list):
        return [], ["[[pair]]: write each pair as [[pair]] with double brackets"]
    for i, entry in enumerate(raw):
        where = f"[[pair]] {i + 1}"
        try:
            if not isinstance(entry, dict):
                raise ValueError(f"{where}: must be a table")
            unknown = sorted(set(entry) - _KEYS)
            if unknown:
                raise ValueError(f"{where}: unknown key {', '.join(unknown)}")
            a, b = entry.get("a"), entry.get("b")
            if not isinstance(a, str) or not isinstance(b, str):
                raise ValueError(f"{where}: needs a and b, the two materials in quotes")
            lubrication = str(entry.get("lubrication", "dry"))
            pair = library.pair(a, b, lubrication)
            if pair is None:
                raise ValueError(f"{where}: the table has no pair {a} on {b}, {lubrication}")
            found = {"pair": pair, "mu": None, "wear_rate": None, "static": None}
            if "mu" in entry:
                found["mu"] = _value(entry["mu"], units.NONE, f"{where}.mu")
            if "wear_rate" in entry:
                found["wear_rate"] = _value(entry["wear_rate"], _WEAR, f"{where}.wear_rate")
            if "static_friction" in entry:
                static = _value(entry["static_friction"], units.NONE, f"{where}.static_friction")
                if static.low < 1:
                    raise ValueError(f"{where}.static_friction: must be 1 or more")
                found["static"] = static
            found["readings"] = {
                k: entry[k] for k in ("friction_readings", "wear_readings") if k in entry
            }
            out.append(found)
        except ValueError as error:
            errors.append(str(error))
    return out, errors


def static_of(pairs: list[dict]) -> Value | None:
    """Friction at rest is one factor for the whole machine: the largest that was found."""
    found = [p["static"] for p in pairs if p["static"]]
    return max(found, key=lambda v: v.nominal) if found else None


def use(mech, library) -> list[str]:
    """Put what was found into the table, and say which joints keep a value typed for them."""
    notes = []
    for found in mech.pairs:
        old = found["pair"]
        library.replace(
            replace(
                old,
                mu=found["mu"] or old.mu,
                wear_rate=found["wear_rate"] or old.wear_rate,
            )
        )
    for what, dim in (("mu", "friction"), ("wear_rate", "wear_rate")):
        if not any(p[what] for p in mech.pairs):
            continue
        kept = [n for n, i in mech.interfaces.items() if dim in i.dims]
        if kept:
            word = "friction" if dim == "friction" else "wear rate"
            notes.append(
                f"{', '.join(kept)}: the {word} typed for the joint is used there, "
                "not the one you measured."
            )
    return notes


# The report


_ROWS = {"friction": ("Friction", 0), "wear": ("Wear rate", 2)}


def _row(pair, kind, value, found, unit="", scale=1, span="1.25, assumed", readings=None) -> dict:
    name, order = _ROWS.get(kind, (kind, 1))
    how = "wear" if kind == "wear" else "friction"
    if readings is None:
        readings = found["readings"].get(f"{how}_readings")
    return {
        "order": order,
        "pair": pair,
        "what": name,
        "value": shown(value.nominal * scale, how),
        "range": " to ".join(shown(x * scale, how) for x in (value.low, value.high)),
        "unit": unit,
        "table": span,
        "source": value.source,
        "readings": told(how, readings),
    }


def report(pairs: list[dict], library) -> list[dict]:
    """What was found by experiment, for the report: value, table's value and readings."""
    out = []
    rest = static_of(pairs)
    for found in pairs:
        pair = found["pair"]
        if found["static"] and found["static"] is rest:
            out.append(_row(pair.key, "Friction at rest, times moving", found["static"], found))
        for what, kind, unit, scale in (
            ("mu", "friction", "", 1),
            ("wear_rate", "wear", "mm3/N/m", _WEAR_PER_SI),
        ):
            value = found[what]
            readings = found["readings"].get(f"{'friction' if what == 'mu' else 'wear'}_readings")
            if value is None:
                continue
            table = getattr(library.pair(pair.a, pair.b, pair.lubrication), what)
            span = (
                f"{shown(table.low * scale, kind)} to {shown(table.high * scale, kind)}"
                if table and table.low is not None and table.high is not None
                else (table and shown(table.nominal * scale, kind)) or "nothing"
            )
            out.append(_row(pair.key, kind, value, found, unit, scale, span, readings))
    out.sort(key=lambda r: r.pop("order"))
    return out


def told(kind: str, readings) -> str:
    """The readings in one line."""
    if not isinstance(readings, dict):
        return "not kept"

    def many(key: str) -> str:
        values = readings.get(key)
        return ", ".join(f"{x:g}" for x in values) if isinstance(values, list) else "none"

    try:
        if kind == "friction":
            unit = "mm high" if readings.get("read") == "height" else "degrees"
            strip = f" on a strip {readings['length']:g} mm long" if unit == "mm high" else ""
            text = f"keeps sliding at {many('keeps')} {unit}{strip}"
            if readings.get("starts"):
                text += f"; starts by itself at {many('starts')} {unit}"
            return text
        return (
            f"pin {readings['d']:g} mm, bush {readings['length']:g} mm, "
            f"{readings['mass']:g} kg, {readings['rpm']:g} rpm, {readings['hours']:g} h; play "
            f"{many('before')} mm before, {many('after')} mm after"
        )
    except (KeyError, TypeError, ValueError):
        return "not readable"
