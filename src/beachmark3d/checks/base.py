"""What every check is given, and the helpers they share.

A check is a function `(ctx, item) -> Mode | NotAssessed | None` that looks at one
failure mode. `None` means the mode cannot happen there. A check that lacks an input
raises `MissingInput`, which becomes a "can't assess" entry and never a pass.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..materials import Material, Pair
from ..model import Interface, Mechanism, Origin, Value
from ..results import MissingInput, Motion
from ..sampling import Sampler


@dataclass
class Context:
    mech: Mechanism
    motion: Motion
    sampler: Sampler
    library: object  # materials library: .get(name), .pair(a, b, lubrication)

    @property
    def cycles_wanted(self) -> float:
        return self.mech.duty.life.nominal / self.motion.period

    def dim(self, item, name: str, what: str) -> np.ndarray:
        """Samples of a size that has to be given, shape (n,)."""
        value = item.dims.get(name)
        where = getattr(item, "joint", None) or getattr(item, "name", None) or item.body
        if value is None:
            raise MissingInput(f"{what} is not given", [f"{where}.{name}"])
        return self.sampler.draw(f"{where}.{name}", value)

    def optional(self, item, name: str, default: Value) -> np.ndarray:
        """Samples of a size that has a default. The default is listed as an assumption."""
        where = getattr(item, "joint", None) or getattr(item, "name", None) or item.body
        return self.sampler.draw(f"{where}.{name}", item.dims.get(name) or default)

    def material(self, name: str | None, where: str, role: str) -> Material:
        if not name:
            raise MissingInput(f"the material of the {role} is not given", [f"{where}.{role}"])
        found = self.library.get(name)
        if found is None:
            raise MissingInput(f"no data for the material {name!r}", [f"material {name!r}"])
        return found

    def prop(self, material: Material, name: str) -> np.ndarray:
        """Samples of a material property. Two parts of one material share the draw."""
        value = material.props.get(name)
        if value is None:
            raise MissingInput(
                f"no {name.replace('_', ' ')} for {material.name}", [f"{material.name}.{name}"]
            )
        return self.sampler.draw(f"{material.name}.{name}", value)

    def pair(self, iface: Interface, a: str, b: str) -> tuple[Pair, np.ndarray]:
        """The sliding pair at an interface, and samples of its friction coefficient."""
        lubrication = iface.options.get("lubrication", "dry")
        found = self.library.pair(a, b, lubrication)
        given = iface.dims.get("friction")
        if found is None and given is None:
            raise MissingInput(
                f"no friction data for {a} on {b}, {lubrication}", [f"{iface.joint}.friction"]
            )
        mu = given or found.mu
        return found, self.sampler.draw(f"{iface.joint}.friction", mu)

    def wear_rate(self, iface: Interface, a: str, b: str) -> np.ndarray:
        given = iface.dims.get("wear_rate")
        if given is None:
            found = self.library.pair(a, b, iface.options.get("lubrication", "dry"))
            given = found.wear_rate if found else None
        if given is None:
            raise MissingInput(f"no wear rate for {a} on {b}", [f"{iface.joint}.wear_rate"])
        return self.sampler.draw(f"{iface.joint}.wear_rate", given)


def default(nominal, unit, why, low=None, high=None) -> Value:
    """A value this tool assumes. `why` is shown to the user."""
    return Value(nominal, unit, Origin.DEFAULT, why, low, high)


def end_forces(reaction: np.ndarray, length: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Split a joint's radial force and tilting moment into forces at the two ends.

    `reaction` is (n, T, 6), `length` the engaged length (n,). Returns two (n, T, 2)
    arrays, for the ends at +length/2 and -length/2 along z.
    """
    ell = np.asarray(length, float).reshape(-1, 1)
    fx, fy, mx, my = (reaction[..., i] for i in (0, 1, 3, 4))
    top = np.stack([fx / 2 + my / ell, fy / 2 - mx / ell], axis=-1)
    low = np.stack([fx / 2 - my / ell, fy / 2 + mx / ell], axis=-1)
    return top, low


def overload_cycles(reserve: np.ndarray) -> np.ndarray:
    """Overload happens on the first cycle or not at all."""
    return np.where(reserve < 1, 0.0, np.inf)


def goodman(
    low: np.ndarray, high: np.ndarray, fatigue_1e6, slope, ultimate, cycles_wanted: float
) -> tuple[np.ndarray, np.ndarray]:
    """Reserve and life for a stress that cycles between `low` and `high`, all (n,).

    Goodman mean-stress correction on a Basquin line through the strength at 1e6
    cycles. The line is held level above the ultimate strength. Compressive mean stress
    is given no credit.
    """
    amp = np.maximum(np.abs(high - low) / 2, 1e-9)
    mean = np.maximum((high + low) / 2, 0.0)
    allowed = np.minimum(fatigue_1e6 * (cycles_wanted / 1e6) ** (-1 / slope), ultimate)
    reserve = 1 / (amp / allowed + mean / ultimate)
    room = 1 - mean / ultimate
    with np.errstate(over="ignore", divide="ignore"):
        life = 1e6 * (fatigue_1e6 * np.maximum(room, 0) / amp) ** slope
    return reserve, np.where(room <= 0, 0.0, life)
