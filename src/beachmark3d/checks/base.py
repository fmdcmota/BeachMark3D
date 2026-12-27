"""What every check is given, and the helpers they share.

A check is a function `(ctx, item) -> Mode | NotAssessed | None` that looks at one
failure mode. `None` means the mode cannot happen there. A check that lacks an input
raises `MissingInput`, which becomes a "can't assess" entry and never a pass.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

from ..materials import Material
from ..model import Interface, Mechanism, Origin, Value
from ..results import MissingInput, Motion
from ..sampling import Z95, Sampler

# Running time until a rubbing joint is 95% of the way to its final temperature, s.
WARM_UP = 600.0
# Wear of two joints with the same materials still differs by up to about this much.
WEAR_SCATTER = 1.5
# A joint that moves along its slide faster than this slides, m/s. Below it is rounding.
SLIDING = 1e-6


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
        out = self.sampler.draw(f"{material.name}.{name}", value)
        if name == "ultimate" and "yield_strength" in material.props:
            # The two are drawn apart, but nothing breaks below the stress it yields at.
            out = np.maximum(out, self.prop(material, "yield_strength"))
        return out

    def friction(self, iface: Interface, a: str, b: str) -> tuple[np.ndarray, str]:
        """Samples of the friction coefficient at an interface, and their key."""
        return friction(self.sampler, self.library, iface, a, b)

    def wear_rate(self, item, a: str, b: str) -> tuple[np.ndarray, str]:
        """Samples of the wear rate at a joint or gear mesh, and their key.

        A table value is uncertain mostly because of the materials, so all joints with
        the same pair share one draw. Each joint then has a smaller scatter of its own.
        """
        where = getattr(item, "joint", None) or item.name
        if "wear_rate" in item.dims:
            key = f"{where}.wear_rate"
            return self.sampler.draw(key, item.dims["wear_rate"]), key
        options = getattr(item, "options", {})
        found = self.library.pair(a, b, options.get("lubrication", "dry"))
        if found is None or found.wear_rate is None:
            raise MissingInput(f"no wear rate for {a} on {b}", [f"{where}.wear_rate"])
        key = f"{found.key}.wear_rate"
        u = self.sampler.chance(f"{where}.wear_rate")
        z = np.array([NormalDist().inv_cdf(x) for x in u])
        return self.sampler.draw(key, found.wear_rate) * WEAR_SCATTER ** (z / Z95), key


def friction(sampler: Sampler, library, iface: Interface, a: str, b: str):
    """The solver and the checks both come here, so that they use the same friction."""
    if "friction" in iface.dims:
        key = f"{iface.joint}.friction"
        return sampler.draw(key, iface.dims["friction"]), key
    lubrication = iface.options.get("lubrication", "dry")
    found = library.pair(a, b, lubrication) if a and b else None
    if found is None:
        pair = f"{a} on {b}, {lubrication}" if a and b else "materials that are not given"
        raise MissingInput(f"no friction data for {pair}", [f"{iface.joint}.friction"])
    return sampler.draw(f"{found.key}.friction", found.mu), f"{found.key}.friction"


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


def peak_rise(final: np.ndarray, period: float) -> np.ndarray:
    """The highest point reached, (n,), where heat input over one cycle is `final` (n, T).

    It is followed with the time constant of the warm-up, in a cycle that has come to
    repeat. A short cycle gives the mean; a long one can cool between its loads.
    """
    tau = WARM_UP / 3
    keep = math.exp(-period / final.shape[1] / tau)

    def follow(x):
        for q in final.T:
            x = keep * x + (1 - keep) * q
            yield x

    end = list(follow(np.zeros(len(final))))[-1]  # one cycle from cold
    start = end / -math.expm1(-period / tau)  # of a cycle that repeats
    return np.max(list(follow(start)), axis=0)


def heating(ctx: Context, allowed, final) -> tuple[np.ndarray, np.ndarray]:
    """Reserve and cycles for something that warms up towards `final`, against `allowed`.

    It climbs as 1 - exp(-3 t / WARM_UP), so a short run can end before it gets hot.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(final > 0, allowed / final, np.inf)
        share = np.where(allowed > 0, share, 0.0)  # already at its limit, with no heat added
        reserve = share / -np.expm1(-3 * ctx.mech.duty.life.nominal / WARM_UP)
        time = np.where(share < 1, -WARM_UP / 3 * np.log1p(-np.minimum(share, 1)), np.inf)
    return reserve, time / ctx.motion.period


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
    # Past the ultimate strength it breaks at once, whatever the Basquin line says.
    return reserve, np.where(amp + mean >= ultimate, 0.0, life)


def stress_cycles(history: np.ndarray) -> np.ndarray:
    """Stress cycles in one cycle of the mechanism, at least 1. Time runs along axis 0.

    A mechanism's cycle can hold many turns of a fast shaft, and so many stress cycles.
    Each swing from the bottom quarter of the range to the top quarter counts as one full
    cycle, which is cautious. Swings that miss either are left out. They can be up to three
    quarters of the range, but at that size a cycle does under a third of the harm.
    """
    low, high = history.min(axis=0), history.max(axis=0)
    place = (2 * history - low - high) / np.maximum(high - low, 1e-30)
    side = np.where(place > 0.5, 1, np.where(place < -0.5, -1, 0))
    # Carry the last side reached through the middle, twice round because time is a loop.
    side = np.concatenate([side, side])
    last = np.maximum.accumulate(
        np.where(side != 0, np.arange(len(side)).reshape(-1, *[1] * (side.ndim - 1)), 0), axis=0
    )
    side = np.take_along_axis(side, last, axis=0)[len(history) - 1 :]
    return np.maximum((np.diff(side, axis=0) > 0).sum(axis=0), 1)
