"""Quantities with units.

Everything inside the package is SI (m, kg, s, K, rad). Text is converted once, on
the way in, and results are converted back only when they are printed.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

# Exponents of (length, mass, time, temperature, angle).
Dims = tuple[int, int, int, int, int]

NONE: Dims = (0, 0, 0, 0, 0)
LENGTH: Dims = (1, 0, 0, 0, 0)
MASS: Dims = (0, 1, 0, 0, 0)
TIME: Dims = (0, 0, 1, 0, 0)
TEMPERATURE: Dims = (0, 0, 0, 1, 0)
ANGLE: Dims = (0, 0, 0, 0, 1)
FORCE: Dims = (1, 1, -2, 0, 0)
TORQUE: Dims = (2, 1, -2, 0, 0)
STRESS: Dims = (-1, 1, -2, 0, 0)
POWER: Dims = (2, 1, -3, 0, 0)
SPEED: Dims = (1, 0, -1, 0, 0)
SPIN: Dims = (0, 0, -1, 0, 1)
DENSITY: Dims = (-3, 1, 0, 0, 0)
_MASS_ARM: Dims = (1, 1, 0, 0, 0)

_G = 9.80665
_BASE: dict[str, tuple[float, Dims]] = {
    "m": (1.0, LENGTH),
    "inch": (0.0254, LENGTH),
    "in": (0.0254, LENGTH),
    "ft": (0.3048, LENGTH),
    "g": (1e-3, MASS),
    "lb": (0.45359237, MASS),
    "oz": (0.028349523125, MASS),
    "t": (1e3, MASS),
    "s": (1.0, TIME),
    "min": (60.0, TIME),
    "h": (3600.0, TIME),
    "day": (86400.0, TIME),
    "year": (365.25 * 86400.0, TIME),
    "K": (1.0, TEMPERATURE),
    "rad": (1.0, ANGLE),
    "deg": (math.pi / 180, ANGLE),
    "rev": (2 * math.pi, ANGLE),
    "rpm": (2 * math.pi / 60, SPIN),
    "Hz": (1.0, (0, 0, -1, 0, 0)),
    "N": (1.0, FORCE),
    "kgf": (_G, FORCE),
    "lbf": (4.4482216152605, FORCE),
    "Pa": (1.0, STRESS),
    "psi": (6894.757293168, STRESS),
    "ksi": (6894757.293168, STRESS),
    "bar": (1e5, STRESS),
    "J": (1.0, TORQUE),
    "W": (1.0, POWER),
    "%": (0.01, NONE),
}
_PREFIX = {"n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "c": 1e-2, "k": 1e3, "M": 1e6, "G": 1e9}
_PREFIXABLE = {"m", "g", "s", "N", "Pa", "J", "W", "Hz"}
_PLURAL = {"hours": "h", "hour": "h", "days": "day", "years": "year", "inches": "inch"}


# Common slips, and what to write instead.
_SLIPS = {
    "Nm": "N*m",
    "Nmm": "N*mm",
    "kNm": "kN*m",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "mins": "min",
    "minute": "min",
    "minutes": "min",
    "hr": "h",
    "hrs": "h",
    "C": "degC",
    "F": "degF",
    "degc": "degC",
    "degf": "degF",
    "degree": "deg",
    "degrees": "deg",
    "KN": "kN",
    "Mpa": "MPa",
    "mpa": "MPa",
    "Gpa": "GPa",
    "gpa": "GPa",
    "RPM": "rpm",
    "kgcm": "kg*cm",
    "ozin": "oz*in",
    "hz": "Hz",
}


class UnitError(ValueError):
    """A quantity could not be read, or has the wrong kind of unit."""


def _lookup(name: str) -> tuple[float, Dims]:
    name = _PLURAL.get(name, name)
    if name in _BASE:
        return _BASE[name]
    if len(name) > 1 and name[0] in _PREFIX and name[1:] in _PREFIXABLE:
        scale, dims = _BASE[name[1:]]
        return _PREFIX[name[0]] * scale, dims
    hint = f" (write {_SLIPS[name]!r})" if name in _SLIPS else ""
    raise UnitError(f"unknown unit {name!r}{hint}")


# What the program prints and nobody can easily type, or types as it is printed.
_PRINTED = (("²", "2"), ("³", "3"), ("°C", "degC"), ("°F", "degF"), ("°", "deg"))
_UNDER = r"[A-Za-zµ]+[23]?"
_BRACKET = rf"/\s*\(\s*({_UNDER}(?:(?:\s*[·*]\s*|\s+){_UNDER})*)\s*\)"


def _as_typed(unit: str) -> str:
    """A unit as it is printed, such as `mm³/(N·m)`, spelled as `mm3/N/m`."""
    for printed, typed in _PRINTED:
        unit = unit.replace(printed, typed)
    # "W/m2K" is how the program stores watts per square metre and kelvin.
    unit = unit.replace("W/m2K", "W/m2/K")
    return re.sub(_BRACKET, lambda m: "".join(f"/{p}" for p in re.split(r"[·*\s]+", m[1])), unit)


def parse_unit(text: str) -> tuple[float, Dims]:
    """Read a unit such as `mm`, `N*m`, `N·m`, `kg/m3`, `mm3/N/m` or `kgf-cm`."""
    text = _as_typed(text)
    token = r"([*/·-]?)\s*([A-Za-zµ%]+)(?:\^?(\d))?"
    # The whole text must be units, or a stray number in it would be dropped unnoticed.
    if not re.fullmatch(rf"(?:\s*{token})+", text.strip()):
        raise UnitError(f"cannot read the unit {text!r}")
    parts = re.findall(token, text.strip())
    scale, dims = 1.0, NONE
    for op, name, power in parts:
        s, d = _lookup(name)
        p = int(power or 1) * (-1 if op == "/" else 1)
        scale *= s**p
        dims = tuple(a + b * p for a, b in zip(dims, d, strict=True))
    # Servo makers write kg*cm and oz*in for the torque of that weight on that arm.
    if dims == _MASS_ARM:
        return scale * _G, TORQUE
    return scale, dims


@dataclass(frozen=True)
class Quantity:
    """A number in SI together with its dimensions."""

    si: float
    dims: Dims = NONE

    def __add__(self, other: Quantity) -> Quantity:
        self._same(other, "add")
        return Quantity(self.si + other.si, self.dims)

    def __sub__(self, other: Quantity) -> Quantity:
        self._same(other, "subtract")
        return Quantity(self.si - other.si, self.dims)

    def __mul__(self, other: Quantity) -> Quantity:
        dims = tuple(a + b for a, b in zip(self.dims, other.dims, strict=True))
        return Quantity(self.si * other.si, dims)

    def __truediv__(self, other: Quantity) -> Quantity:
        if other.si == 0:
            raise UnitError("division by zero")
        dims = tuple(a - b for a, b in zip(self.dims, other.dims, strict=True))
        return Quantity(self.si / other.si, dims)

    def __neg__(self) -> Quantity:
        return Quantity(-self.si, self.dims)

    def _same(self, other: Quantity, verb: str) -> None:
        # Zero carries no unit, as in Partdown.
        if self.dims != other.dims and self.si != 0 and other.si != 0:
            raise UnitError(f"cannot {verb} quantities with different units")

    def to(self, unit: str) -> float:
        """The number in `unit`."""
        scale, dims = parse_unit(unit)
        if dims != self.dims and self.si != 0:
            raise UnitError(f"expected a value in {unit}")
        return self.si / scale


_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"


def _number_slip(number: str, rest: str) -> str | None:
    """What to write when the number goes on into the unit, as in `1 000 N` or `1,5 N`."""
    if m := re.fullmatch(r"(\d+)\s*/\s*(\d+)\s*(.*)", rest):
        if float(m[2]) == 0:
            return None
        whole = float(number)
        total = whole + math.copysign(float(m[1]) / float(m[2]), whole)
        return f"write {total:.10g} {m[3]}".rstrip()
    if m := re.fullmatch(r",(\d+)\s*(.*)", rest):
        dotted = f"{number}.{m[1]} {m[2]}".rstrip()
        if len(m[1]) == 3:
            return f"write {f'{number}{m[1]} {m[2]}'.rstrip()} (or {dotted})"
        return f"write {dotted}"
    if m := re.fullmatch(r"_?(\d{3}(?:[ _]\d{3})*(?:\.\d+)?)(?!\d)\s*(.*)", rest):
        return f"write {number}{re.sub('[ _]', '', m[1])} {m[2]}".rstrip()
    return None


def parse(text: str, dims: Dims | None = None, what: str = "value") -> Quantity:
    """Read text such as `40 mm`, `3/4 inch` or `0.5 N*m`.

    With `dims`, the unit must be of that kind. A bare number is accepted only when a
    plain ratio or count is expected, so a forgotten unit is an error and not a guess.
    """
    m = re.fullmatch(rf"\s*({_NUMBER})(?:\s*/\s*({_NUMBER}))?\s*(.*?)\s*", str(text))
    if not m:
        if re.match(r"\s*[+-]?(nan|inf)", str(text), re.IGNORECASE):
            raise UnitError(f"{what}: {text!r} must be a finite number")
        raise UnitError(f"{what}: cannot read {text!r}")
    if m[2] and float(m[2]) == 0:
        raise UnitError(f"{what}: {text!r} divides by zero")
    number = float(m[1]) / float(m[2]) if m[2] else float(m[1])
    if m[3][:1].isdigit() or m[3][:1] in (",", "_"):
        hint = _number_slip(m[1], m[3]) or "write one number, then the unit"
        raise UnitError(f"{what}: cannot read {text!r}: {hint}")
    unit = _as_typed(m[3])
    try:
        if unit in ("degC", "degF"):
            kelvin = number + 273.15 if unit == "degC" else (number - 32) * 5 / 9 + 273.15
            q = Quantity(kelvin, TEMPERATURE)
        elif m[3]:
            scale, d = parse_unit(m[3])
            q = Quantity(number * scale, d)
        else:
            q = Quantity(number, NONE)
    except UnitError as exc:
        raise UnitError(f"{what}: {text!r}: {exc}") from exc
    if not math.isfinite(q.si):
        raise UnitError(f"{what}: {text!r} must be a finite number")
    if dims is not None and q.dims != dims:
        hint = "needs a unit" if not m[3] else f"has the wrong kind of unit ({m[3]})"
        raise UnitError(f"{what}: {text!r} {hint}")
    return q
