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

_G = 9.80665
_BASE: dict[str, tuple[float, Dims]] = {
    "m": (1.0, LENGTH),
    "inch": (0.0254, LENGTH),
    "in": (0.0254, LENGTH),
    "ft": (0.3048, LENGTH),
    "g": (1e-3, MASS),
    "lb": (0.45359237, MASS),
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


class UnitError(ValueError):
    """A quantity could not be read, or has the wrong kind of unit."""


def _lookup(name: str) -> tuple[float, Dims]:
    name = _PLURAL.get(name, name)
    if name in _BASE:
        return _BASE[name]
    if len(name) > 1 and name[0] in _PREFIX and name[1:] in _PREFIXABLE:
        scale, dims = _BASE[name[1:]]
        return _PREFIX[name[0]] * scale, dims
    raise UnitError(f"unknown unit {name!r}")


def parse_unit(text: str) -> tuple[float, Dims]:
    """Read a unit such as `mm`, `N*m`, `N·m`, `kg/m3`, `mm3/N/m` or `kgf-cm`."""
    parts = re.findall(r"([*/·-]?)\s*([A-Za-zµ%]+)(?:\^?(\d))?", text.strip())
    if not parts or re.sub(r"[*/·\-\s^\dA-Za-zµ%]", "", text):
        raise UnitError(f"cannot read the unit {text!r}")
    scale, dims = 1.0, NONE
    for op, name, power in parts:
        s, d = _lookup(name)
        p = int(power or 1) * (-1 if op == "/" else 1)
        scale *= s**p
        dims = tuple(a + b * p for a, b in zip(dims, d, strict=True))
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


def parse(text: str, dims: Dims | None = None, what: str = "value") -> Quantity:
    """Read text such as `40 mm`, `3/4 inch` or `0.5 N*m`.

    With `dims`, the unit must be of that kind. A bare number is accepted only when a
    plain ratio or count is expected, so a forgotten unit is an error and not a guess.
    """
    m = re.fullmatch(rf"\s*({_NUMBER})(?:\s*/\s*({_NUMBER}))?\s*(.*?)\s*", str(text))
    if not m:
        raise UnitError(f"{what}: cannot read {text!r}")
    number = float(m[1]) / float(m[2]) if m[2] else float(m[1])
    if m[3] in ("degC", "degF"):
        kelvin = number + 273.15 if m[3] == "degC" else (number - 32) * 5 / 9 + 273.15
        q = Quantity(kelvin, TEMPERATURE)
    elif m[3]:
        scale, d = parse_unit(m[3])
        q = Quantity(number * scale, d)
    else:
        q = Quantity(number, NONE)
    if dims is not None and q.dims != dims:
        hint = "needs a unit" if not m[3] else f"has the wrong kind of unit ({m[3]})"
        raise UnitError(f"{what}: {text!r} {hint}")
    return q
