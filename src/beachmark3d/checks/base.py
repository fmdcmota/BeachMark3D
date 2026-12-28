"""What every check is given, and the helpers they share.

A check is a function `(ctx, item) -> Mode | NotAssessed | None` that looks at one
failure mode. `None` means the mode cannot happen there. A check that lacks an input
raises `MissingInput`, which becomes a "can't assess" entry and never a pass.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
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

    def at_peaks(self) -> Context:
        """For a check of the largest loads alone: the ends of a sweep are among them."""
        return replace(self, motion=self.motion.peaks)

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


def face_radius(inside, outside):
    """The radius at which friction on a flat ring acts, under even pressure."""
    r, big = np.asarray(inside, float) / 2, np.asarray(outside, float) / 2
    # 2/3 (R^3 - r^3) / (R^2 - r^2), which holds for a ring of no width too.
    return 2 / 3 * (big**2 + big * r + r**2) / (big + r)


def drawn_face(iface: Interface, d: float, way: int) -> tuple[float, float] | None:
    """(inside, outside) diameter of the drawn face that takes a thrust `way` on the pin of
    diameter `d`, where the drawing settles it.

    It is a ring that acts further out than the pin, or else the whole end of the pin,
    where the other part rests on it with no bore.
    """
    faces = [(inside, outside) for side, inside, outside in iface.drawn_faces if side == way]
    wide = [(max(a, d), b) for a, b in faces if b > 1.01 * max(a, d)]
    ends = [(a, b) for a, b in faces if a == 0 and b >= 0.99 * d]
    return max(wide or ends, key=lambda f: face_radius(*f), default=None)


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
    duty = ctx.mech.duty
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(final > 0, allowed / final, np.inf)
        share = np.where(allowed > 0, share, 0.0)  # already at its limit, with no heat added
    if not duty.rests_for:
        with np.errstate(divide="ignore", invalid="ignore"):
            reserve = share / -np.expm1(-3 * duty.life.nominal / WARM_UP)
            time = np.where(share < 1, -WARM_UP / 3 * np.log1p(-np.minimum(share, 1)), np.inf)
    else:
        reserve = share / highest(duty, WARM_UP / 3)
        time = time_to(duty, share, WARM_UP / 3)
    return reserve, time / ctx.motion.period


def peak_share(duty, tau):
    """The highest point runs and rests reach, as a share of what running all the time would."""
    on, off = duty.runs_for, duty.rests_for
    return np.expm1(-on / tau) / np.expm1(-(on + off) / tau)


def highest(duty, tau):
    """The same within the wanted life, in which there are only so many runs."""
    runs = duty.life.nominal / duty.runs_for
    return peak_share(duty, tau) * -np.expm1(-runs * (duty.runs_for + duty.rests_for) / tau)


def time_to(duty, share, tau):
    """Running time in s until the rise reaches `share` of its final value, inf if never."""
    on, off = duty.runs_for, duty.rests_for
    period, f = on + off, peak_share(duty, tau)
    reached = np.minimum(share, f * (1 - 1e-12))
    n = np.maximum(np.ceil(-tau / period * np.log1p(-reached / f)), 1)  # the run it gets there in
    left = np.expm1(-on / tau) * -np.exp(-off / tau)
    x0 = left * np.expm1(-(n - 1) * period / tau) / np.expm1(-period / tau)
    time = (n - 1) * on - tau * np.log((1 - reached) / (1 - x0))
    return np.where(share < f, time, np.inf)


def column_stress(slender, E, Sy, alpha) -> np.ndarray:
    """Stress at which a column that is not quite straight gives way: the buckling curve of
    Eurocode 3 (EN 1993-1-1, 6.3.1) with the imperfection factor `alpha`."""
    lam = slender / (np.pi * np.sqrt(E / Sy))
    phi = 0.5 * (1 + alpha * (lam - 0.2) + lam**2)
    chi = 1 / (phi + np.sqrt(np.maximum(phi**2 - lam**2, 0)))
    return Sy * np.minimum(chi, 1)


def imperfection(ctx: Context, item, material) -> np.ndarray:
    """The imperfection factor of a column: the one given, or a curve for a solid section."""
    if material.kind == "polymer":
        value = default(0.76, "", "a printed column, taken on the most careful curve, d")
    else:
        value = default(0.49, "", "a solid section, curve c of Eurocode 3")
    return ctx.optional(item, "imperfection", value)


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


def stress_cycles(history: np.ndarray, slope, ultimate=np.inf, offset=0.0) -> np.ndarray:
    """Stress cycles in one cycle of the mechanism, as a number of full ones, at least 1.

    Time runs along axis 0 of `history`, and the history repeats. The other arguments
    broadcast to the rest of its shape. The cycles are those of rainflow counting. A full
    one swings over the whole range; a smaller one counts as the share of its harm, on a
    Basquin line of this `slope` with the Goodman mean-stress correction, where the mean
    is that of `history` plus `offset`.
    """
    shape = history.shape[1:]
    x = np.reshape(history, (len(history), -1))
    slope, ultimate, offset = (np.broadcast_to(a, shape).ravel() for a in (slope, ultimate, offset))
    low, high = x.min(axis=0), x.max(axis=0)

    def size(a, b, at):
        """Amplitude of a swing from `a` to `b` that does the harm with no mean stress."""
        mean = np.maximum(offset[at] + (a + b) / 2, 0.0)
        return np.abs(a - b) / np.maximum(1 - mean / ultimate[at], 0.05)

    # Each history is read from its highest point round to it again, so that all cycles close.
    order = (x.argmax(axis=0) + np.arange(len(x) + 1)[:, None]) % len(x)
    x = np.take_along_axis(x, order, axis=0)
    # Most fall to their lowest point and rise again, which is one cycle and needs no
    # counting. A turn back of under a tenth of the range does no harm that would show.
    falling = np.arange(len(x))[:, None] <= x.argmin(axis=0)
    back = np.where(
        falling,
        x - np.minimum.accumulate(x, axis=0),
        np.maximum.accumulate(np.where(falling, -np.inf, x), axis=0) - x,
    )
    several = back.max(axis=0) > 0.1 * (high - low)
    out = np.ones(x.shape[1])
    if not several.any():
        return out.reshape(shape)
    x, low, high = x[:, several], low[several], high[several]
    slope, ultimate, offset = slope[several], ultimate[several], offset[several]
    every = np.arange(x.shape[1])
    full = np.maximum(size(high, low, every), 1e-30)
    count = np.zeros(x.shape[1])
    x = _turning_points(x)
    stack = np.zeros_like(x)  # the turning points not yet paired off
    held = np.zeros(x.shape[1], int)
    tie = 1e-9 * (high - low)
    for value in x:
        # A point that carries on the same way replaces the last one.
        last = stack[np.maximum(held - 1, 0), every]
        before = stack[np.maximum(held - 2, 0), every]
        onward = (held >= 2) & ((last - before) * (value - last) >= 0)
        held = np.where(onward | ((held == 1) & (value == last)), held, held + 1)
        stack[held - 1, every] = value
        at = every[held >= 4]
        while len(at):
            a, b, c, d = (stack[held[at] - k, at] for k in (4, 3, 2, 1))
            inner = np.abs(c - b) - tie[at]
            closed = (inner <= np.abs(d - c)) & (inner <= np.abs(b - a))
            at, b, c, d = at[closed], b[closed], c[closed], d[closed]
            count[at] += (size(b, c, at) / full[at]) ** slope[at]
            stack[held[at] - 3, at] = d
            held[at] -= 2
            at = at[held[at] >= 4]
    for i in range(int(held.max()) - 1):  # what is left counts as half cycles
        at = every[held > i + 1]
        count[at] += (size(stack[i, at], stack[i + 1, at], at) / full[at]) ** slope[at] / 2
    out[several] = np.maximum(count, 1.0)
    return out.reshape(shape)


def _turning_points(x: np.ndarray) -> np.ndarray:
    """Each column of `x` cut down to its ends and the points where it turns back.

    Shorter columns are filled out with their last value. The count needs only these, and
    there are far fewer of them than steps.
    """
    step = np.sign(np.diff(x, axis=0))
    rows = np.arange(len(step))[:, None]
    # The way it was last going, through any level stretches.
    moved = np.maximum.accumulate(np.where(step != 0, rows, 0), axis=0)
    going = np.take_along_axis(step, moved, axis=0)
    keep = np.ones(x.shape, bool)
    keep[1:-1] = (step[1:] != 0) & (step[1:] != going[:-1])
    kept = keep.sum(axis=0)
    order = np.argsort(~keep, axis=0, kind="stable")[: kept.max()]
    short = np.arange(len(order))[:, None] >= kept
    return np.where(short, x[-1], np.take_along_axis(x, order, axis=0))
