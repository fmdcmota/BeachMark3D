"""Plain pins in bushes, and sliders.

Loads are on the child, in the parent-side joint axes. A tilting moment is split into
forces at the two ends of the engaged length (`end_forces`).
"""

from __future__ import annotations

import numpy as np

from ..results import Mode, Suggestion
from .base import Context, default, end_forces, goodman, overload_cycles

WARM_UP = 600.0  # s of running until a bush that overheats has got hot
ROUND = np.linspace(0, 2 * np.pi, 72, endpoint=False)
_ONE_END = (
    "It is not said how the pin is held. It is taken as held at one end only, the worse case."
)


def _theta(ctx: Context, joint: str) -> np.ndarray:
    """Angle of the child about z at each step, (T,)."""
    spin = ctx.motion.spin[joint]
    dt = ctx.motion.period / spin.size
    return np.concatenate([[0.0], np.cumsum(spin[:-1]) * dt])


def _seen_from(ctx: Context, joint: str, side: str, vec: np.ndarray) -> np.ndarray:
    """A radial vector (n, T, 2) in the parent's or the child's own axes."""
    if side == "parent":
        return vec
    c, s = np.cos(_theta(ctx, joint)), np.sin(_theta(ctx, joint))
    x, y = vec[..., 0], vec[..., 1]
    return np.stack([c * x + s * y, c * y - s * x], axis=-1)


def _equivalent(top: np.ndarray, low: np.ndarray) -> np.ndarray:
    """Twice the larger end force: the radial load itself when nothing tilts."""
    bigger = np.linalg.norm(top, axis=-1) >= np.linalg.norm(low, axis=-1)
    return 2 * np.where(bigger[..., None], top, low)


def _edge(top: np.ndarray, low: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Load per unit length, times length, at the two ends for a straight-line pressure.

    w = F/L +- 6M/L^2, with F = top + low and M/L = (top - low)/2.
    """
    total, couple = top + low, 3 * (top - low)
    return total + couple, total - couple


def _mm(value: float) -> float:
    return float(np.ceil(value * 2000 - 1e-9) / 2000)  # up to the next 0.5 mm


def _bigger(joint: str, name: str, now: float, to: float, reserve: float, why: str) -> list:
    if reserve >= 1.5:
        return []
    return [Suggestion(f"{joint}.{name}", "increase", now * 1000, _mm(to) * 1000, "mm", why)]


def _side(ctx: Context, item) -> tuple[str, str, list[str]]:
    """Which side the pin is fixed to, which side is the bush, and what was assumed."""
    fixed = item.options.get("pin_fixed_to")
    notes = []
    if fixed is None:
        fixed = "child"
        notes = ["It is not said which part holds the pin. The child part is assumed to."]
    return fixed, "parent" if fixed == "child" else "child", notes


def _part(ctx: Context, joint: str, side: str) -> str:
    return getattr(ctx.mech.joints[joint], side)


def _pin(ctx: Context, item):
    """Sizes, materials and end forces shared by the pin checks."""
    d = ctx.dim(item, "d", "the pin diameter")
    length = ctx.dim(item, "length", "the engaged length")
    return d, length, end_forces(ctx.motion.reaction[item.joint], length)


def _materials(ctx: Context, item, *roles: str):
    return [ctx.material(item.materials.get(r), item.joint, r) for r in roles]


def _keys(item, *names: str) -> list[str]:
    return [f"{item.joint}.{n}" for n in names]


def _limit_pressure(ctx: Context, material) -> tuple[np.ndarray, str]:
    """The lower of the pressure limit and the yield strength."""
    names = [n for n in ("pressure_limit", "yield_strength") if n in material.props]
    names = names or ["yield_strength"]  # so that ctx.prop reports it as missing
    allowed = np.min([ctx.prop(material, n) for n in names], axis=0)
    return allowed, names


def bush_pressure(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    _, bush_side, _ = _side(ctx, item)
    (bush,) = _materials(ctx, item, "bush")
    load = np.max([np.linalg.norm(w, axis=-1) for w in _edge(top, low)], axis=0).max(axis=1)
    p = load / (d * length)
    allowed, names = _limit_pressure(ctx, bush)
    with np.errstate(divide="ignore"):
        reserve = allowed / p
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.bush_pressure",
        item.joint,
        _part(ctx, item.joint, bush_side),
        "overload",
        "bush is crushed by the pin",
        reserve,
        overload_cycles(reserve),
        "Edge pressure F/(dL) + 6M/(dL^2), straight-line pressure along the pin",
        {"edge pressure": (p[0], "MPa"), "allowed pressure": (allowed[0], "MPa")},
        [],
        _keys(item, "d", "length") + [f"{bush.name}.{n}" for n in names],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "spreads the load"),
    )


def pin_shear(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    fixed, _, _ = _side(ctx, item)
    (pin,) = _materials(ctx, item, "pin")
    force = np.linalg.norm(_equivalent(top, low), axis=-1).max(axis=1)
    support = item.options.get("support")
    notes = [] if support else [_ONE_END]
    shear = force / 2 if support == "double" else force
    tau = 4 * shear / (3 * np.pi * d**2 / 4)
    with np.errstate(divide="ignore"):
        reserve = 0.577 * ctx.prop(pin, "yield_strength") / tau
    r, d0 = reserve[0], d[0]
    return Mode(
        f"{item.joint}.pin_shear",
        item.joint,
        _part(ctx, item.joint, fixed),
        "overload",
        "pin shears",
        reserve,
        overload_cycles(reserve),
        "Peak shear 4V/(3A) of a round bar against 0.577 x yield (von Mises)",
        {"force": (force[0], "N"), "peak shear stress": (tau[0], "MPa")},
        notes + _printed(pin),
        _keys(item, "d", "length") + [f"{pin.name}.yield_strength"],
        _bigger(item.joint, "d", d0, d0 * (1.5 / r) ** 0.5, r, "shear area grows as d^2"),
    )


def _printed(material) -> list[str]:
    if not material.printed:
        return []
    return ["The pin is printed. It is weaker across its layers, which is not checked here."]


def _bending(ctx: Context, item, length: np.ndarray):
    """Lever arm of the pin's bending moment, (n,), with the keys and assumptions used."""
    clearance = item.dims.get("clearance")
    gap = ctx.optional(
        item,
        "gap",
        default(
            clearance.nominal if clearance else 0.2e-3,
            "mm",
            "gap between the bush and the pin's support, taken as the clearance or 0.2 mm",
        ),
    )
    if item.options.get("support") != "double":
        notes = [] if item.options.get("support") else [_ONE_END]
        return length / 2 + gap, _keys(item, "d", "length", "gap"), notes
    side = _held(ctx, item)
    # clevis pin: M = F/2 (side/2 + gap + length/4)
    return (side / 2 + gap + length / 4) / 2, _keys(item, "d", "length", "gap", "side"), []


def _held(ctx: Context, item) -> np.ndarray:
    """Length of pin held on each side of the bush."""
    why = "thickness of each side that holds the pin, taken as half the bush length"
    return ctx.optional(item, "side", default(item.dims["length"].nominal / 2, "mm", why))


def pin_bending(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    fixed, _, _ = _side(ctx, item)
    (pin,) = _materials(ctx, item, "pin")
    arm, keys, notes = _bending(ctx, item, length)
    moment = np.linalg.norm(_equivalent(top, low), axis=-1).max(axis=1) * arm
    stress = 32 * moment / (np.pi * d**3)
    with np.errstate(divide="ignore"):
        reserve = ctx.prop(pin, "yield_strength") / stress
    r, d0 = reserve[0], d[0]
    return Mode(
        f"{item.joint}.pin_bending",
        item.joint,
        _part(ctx, item.joint, fixed),
        "overload",
        "pin bends",
        reserve,
        overload_cycles(reserve),
        "32M/(pi d^3) against yield; M = F(L/2 + gap) held at one end, "
        "F/2 (side/2 + gap + L/4) held at both",
        {"bending moment": (moment[0], "Nm"), "bending stress": (stress[0], "MPa")},
        notes + _printed(pin),
        keys + [f"{pin.name}.yield_strength"],
        _bigger(item.joint, "d", d0, d0 * (1.5 / r) ** (1 / 3), r, "stress falls as d^3"),
    )


def pin_fatigue(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    fixed, _, assumed = _side(ctx, item)
    (pin,) = _materials(ctx, item, "pin")
    arm, keys, notes = _bending(ctx, item, length)
    force = _seen_from(ctx, item.joint, fixed, _equivalent(top, low))
    points = ROUND[::2]  # 36 points round the pin
    along = force @ np.stack([np.cos(points), np.sin(points)])  # (n, T, 36)
    scale = (32 * arm / (np.pi * d**3))[:, None]
    # one stress cycle per mechanism cycle, or per turn if the joint turns more often
    turns = max(1.0, np.abs(ctx.motion.spin[item.joint]).mean() * ctx.motion.period / (2 * np.pi))
    wanted = ctx.cycles_wanted * turns
    strength = [ctx.prop(pin, n)[:, None] for n in ("fatigue_1e6", "fatigue_slope", "ultimate")]
    reserve, life = goodman(along.min(axis=1) * scale, along.max(axis=1) * scale, *strength, wanted)
    life = np.where((reserve < 1) & (life >= wanted), 0.0, life)  # above ultimate
    reserve, life = reserve.min(axis=1), life.min(axis=1) / turns
    amplitude = (np.ptp(along[0], axis=0) / 2).max() * scale[0, 0]
    r, d0 = reserve[0], d[0]
    return Mode(
        f"{item.joint}.pin_fatigue",
        item.joint,
        _part(ctx, item.joint, fixed),
        "fatigue",
        "pin cracks from repeated bending",
        reserve,
        life,
        "Goodman on a Basquin line, bending stress at 36 points round the pin",
        {"stress amplitude": (amplitude, "MPa")},
        assumed + notes + _printed(pin),
        keys + [f"{pin.name}.{n}" for n in ("fatigue_1e6", "fatigue_slope", "ultimate")],
        _bigger(item.joint, "d", d0, d0 * (1.5 / r) ** (1 / 3), r, "stress falls as d^3"),
    )


def _wear_limit(ctx: Context, item, nominal: float, low: float, high: float, why: str):
    return ctx.optional(item, "wear_limit", default(nominal, "mm", why, low, high))


def _wear_notes(item) -> list[str]:
    if "wear_rate" in item.dims:
        return []
    return [
        "The wear rate is a table value and real wear can differ by ten times. Joints with "
        "the same two materials share that error, and differ by up to 1.5 times on their own.",
    ]


def _worn(ctx: Context, limit: np.ndarray, depth: np.ndarray):
    """Reserve and cycles from the depth worn per cycle."""
    with np.errstate(divide="ignore"):
        cycles = limit / depth
    return cycles / ctx.cycles_wanted, cycles


def bush_wear(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    _, bush_side, assumed = _side(ctx, item)
    pin, bush = _materials(ctx, item, "pin", "bush")
    k, rate = ctx.wear_rate(item, pin.name, bush.name)
    d_nom = item.dims["d"].nominal
    limit = _wear_limit(
        ctx,
        item,
        0.1 * d_nom,
        0.05 * d_nom,
        0.15 * d_nom,
        "bush counts as worn out at a depth of 0.1 x pin diameter (0.05 to 0.15)",
    )
    force = _seen_from(ctx, item.joint, bush_side, _equivalent(top, low))
    speed = np.abs(ctx.motion.spin[item.joint]) * d[:, None] / 2  # (n, T)
    dt = ctx.motion.period / speed.shape[1]
    # Archard with a cosine pressure over half the bore, peak p0 = 4F/(pi d L)
    pressed = np.maximum(force @ np.stack([np.cos(ROUND), np.sin(ROUND)]), 0)  # (n, T, 72)
    worn = np.einsum("ntp,nt->np", pressed, speed) * dt
    depth = k * 4 / (np.pi * d * length) * worn.max(axis=1)
    reserve, cycles = _worn(ctx, limit, depth)
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.bush_wear",
        item.joint,
        _part(ctx, item.joint, bush_side),
        "wear",
        "bush wears past its limit",
        reserve,
        cycles,
        "Archard depth = k x sum of p x sliding distance, p = 4F/(pi d L) cos(angle)",
        {"depth per cycle": (depth[0], "um"), "wear limit": (limit[0], "mm")},
        assumed + _wear_notes(item),
        [*_keys(item, "d", "length", "wear_limit"), rate],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def _temperature(ctx: Context, item, power: np.ndarray, area: np.ndarray, part, material):
    """Reserve, cycles and figures for friction power leaving through `area`."""
    h = ctx.optional(
        item,
        "h",
        default(10.0, "W/m2K", "cooling by still to gently moving open air", 5.0, 25.0),
    )
    ambient = ctx.sampler.draw("duty.ambient", ctx.mech.duty.ambient)
    hot = ctx.prop(material, "max_temp")
    rise = power / (h * area)
    with np.errstate(divide="ignore"):
        reserve = np.maximum(hot - ambient, 0) / rise
    warm = min(WARM_UP / ctx.motion.period, 0.99 * ctx.cycles_wanted)
    cycles = np.where(reserve < 1, warm, np.inf)
    figures = {
        "friction power": (power[0], "W"),
        "temperature rise": (rise[0], "K rise"),
        "highest service temperature": (hot[0], "degC"),
    }
    notes = [
        "Heat is taken to leave through the outside of a small housing into open air. "
        "An enclosed joint runs hotter.",
    ]
    if reserve[0] < 1:
        notes.append(f"It takes about {WARM_UP / 60:.0f} minutes of running to heat up.")
    return Mode(
        f"{item.joint}.overheating",
        item.joint,
        part,
        "heat",
        "bearing surface overheats",
        reserve,
        cycles,
        "Temperature rise = mean friction power / (h x housing area)",
        figures,
        notes,
        [f"{material.name}.max_temp", f"{item.joint}.h", "duty.ambient"],
    )


def overheating(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    _, bush_side, _ = _side(ctx, item)
    pin, bush = _materials(ctx, item, "pin", "bush")
    mu, friction = ctx.friction(item, pin.name, bush.name)
    normal = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    speed = np.abs(ctx.motion.spin[item.joint]) * d[:, None] / 2
    # The solver's friction: the force acts on the friction circle.
    power = mu / np.sqrt(1 + mu**2) * (normal * speed).mean(axis=1)
    # Housing: a cylinder of diameter 3d round the pin. Curved face 3 pi d L, plus two end
    # rings of pi/4 ((3d)^2 - d^2) = 2 pi d^2 each. A metal pin also carries heat into the
    # parts that hold it, so their length counts too.
    warm = length
    sides = []
    if pin.kind == "metal":
        warm = length + _held(ctx, item) * (2 if item.options.get("support") == "double" else 1)
        sides = _keys(item, "side")
    area = 3 * np.pi * d * warm + 4 * np.pi * d**2
    mode = _temperature(ctx, item, power, area, _part(ctx, item.joint, bush_side), bush)
    mode.inputs += [*_keys(item, "d", "length"), *sides, friction]
    r, length0 = mode.reserve[0], length[0]
    if r > 0:
        longer = length0 + area[0] * (1.5 / r - 1) / (3 * np.pi * d[0])
        mode.fixes = _bigger(item.joint, "length", length0, longer, r, "more area to cool")
    return mode


def pv(ctx: Context, item) -> Mode:
    (bush,) = _materials(ctx, item, "bush")
    d, length, (top, low) = _pin(ctx, item)
    _, bush_side, _ = _side(ctx, item)
    force = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    speed = np.abs(ctx.motion.spin[item.joint]) * d[:, None] / 2
    value = (force * speed).mean(axis=1) / (d * length)
    with np.errstate(divide="ignore"):
        reserve = ctx.prop(bush, "pv_limit") / value
    warm = min(WARM_UP / ctx.motion.period, 0.99 * ctx.cycles_wanted)
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.pv",
        item.joint,
        _part(ctx, item.joint, bush_side),
        "heat",
        "bush is past its pressure x speed rating",
        reserve,
        np.where(reserve < 1, warm, np.inf),
        "Cycle mean of F/(dL) x sliding speed against the material's PV limit",
        {"PV": (value[0], "MPa m/s")},
        [],
        _keys(item, "d", "length") + [f"{bush.name}.pv_limit"],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def _slider(ctx: Context, item):
    width = ctx.dim(item, "width", "the contact width")
    length = ctx.dim(item, "length", "the contact length")
    return width, length, end_forces(ctx.motion.reaction[item.joint], length)


def _twist(ctx: Context, item) -> list[str]:
    if np.abs(ctx.motion.reaction[item.joint][0, :, 5]).max() < 1e-3:
        return []
    return ["A twisting load about the slide direction is not included."]


def slider_pressure(ctx: Context, item) -> Mode:
    width, length, (top, low) = _slider(ctx, item)
    (runner,) = _materials(ctx, item, "runner")
    # each face carries its own component
    load = np.max([np.abs(w) for w in _edge(top, low)], axis=0).max(axis=(1, 2))
    p = load / (width * length)
    allowed, names = _limit_pressure(ctx, runner)
    with np.errstate(divide="ignore"):
        reserve = allowed / p
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.slider_pressure",
        item.joint,
        _part(ctx, item.joint, "child"),
        "overload",
        "slider face is crushed",
        reserve,
        overload_cycles(reserve),
        "Edge pressure F/(wL) + 6M/(wL^2) on each face",
        {"edge pressure": (p[0], "MPa"), "allowed pressure": (allowed[0], "MPa")},
        _twist(ctx, item),
        _keys(item, "width", "length") + [f"{runner.name}.{n}" for n in names],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "spreads the load"),
    )


def slider_wear(ctx: Context, item) -> Mode:
    width, length, (top, low) = _slider(ctx, item)
    runner, rail = _materials(ctx, item, "runner", "rail")
    k, rate = ctx.wear_rate(item, rail.name, runner.name)
    limit = _wear_limit(
        ctx, item, 0.2e-3, 0.1e-3, 0.4e-3, "slider counts as worn out at 0.2 mm (0.1 to 0.4)"
    )
    # faces +x, +y, -x, -y wear only while the load presses on them
    faces = [np.concatenate([np.maximum(e, 0), np.maximum(-e, 0)], axis=-1) for e in (top, low)]
    pressed = 2 * np.maximum(*faces)  # (n, T, 4)
    speed = np.abs(ctx.motion.slip[item.joint])
    dt = ctx.motion.period / speed.size
    depth = k / (width * length) * (np.einsum("ntf,t->nf", pressed, speed) * dt).max(axis=1)
    reserve, cycles = _worn(ctx, limit, depth)
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.slider_wear",
        item.joint,
        _part(ctx, item.joint, "child"),
        "wear",
        "slider wears past its limit",
        reserve,
        cycles,
        "Archard depth = k x sum of p x sliding distance, p = 2 x larger end force/(wL)",
        {"depth per cycle": (depth[0], "um"), "wear limit": (limit[0], "mm")},
        ["The child part is taken as the short runner, which wears fastest."]
        + _wear_notes(item)
        + _twist(ctx, item),
        [*_keys(item, "width", "length", "wear_limit"), rate],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def slider_heat(ctx: Context, item) -> Mode:
    width, length, (top, low) = _slider(ctx, item)
    runner, rail = _materials(ctx, item, "runner", "rail")
    mu, friction = ctx.friction(item, rail.name, runner.name)
    normal = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    power = mu * (normal * np.abs(ctx.motion.slip[item.joint])).mean(axis=1)
    # runner: a square sleeve of side 2w and length L round a rail of side w. Four
    # outer faces 8 w L, plus two ends of (2w)^2 - w^2 = 3 w^2 each.
    area = 8 * width * length + 6 * width**2
    mode = _temperature(ctx, item, power, area, _part(ctx, item.joint, "child"), runner)
    mode.inputs += [*_keys(item, "width", "length"), friction]
    r, length0 = mode.reserve[0], length[0]
    if r > 0:
        longer = length0 + area[0] * (1.5 / r - 1) / (8 * width[0])
        mode.fixes = _bigger(item.joint, "length", length0, longer, r, "more area to cool")
    return mode


PLAIN_PIN = [bush_pressure, pin_shear, pin_bending, pin_fatigue, bush_wear, overheating, pv]
SLIDER = [slider_pressure, slider_wear, slider_heat]
