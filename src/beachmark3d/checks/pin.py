"""Plain pins in bushes, and sliders.

Loads are on the child, in the parent-side joint axes. A tilting moment is split into
forces at the two ends of the engaged length (`end_forces`).
"""

from __future__ import annotations

import numpy as np

from .. import starts
from ..results import Mode, NotAssessed, Suggestion
from .base import (
    SLIDING,
    WARM_UP,
    Context,
    default,
    drawn_face,
    end_forces,
    goodman,
    heating,
    overload_cycles,
    peak_rise,
    stress_cycles,
)

ROUND = np.linspace(0, 2 * np.pi, 72, endpoint=False)
_ONE_END = (
    "It is not said how the pin is held. It is taken as held at one end only, the worse case."
)


# What one printed side and two take off the drawn clearance, m: nominal, low, high.
_PRINT_LOSS = {1: (0.15e-3, 0.05e-3, 0.35e-3), 2: (0.25e-3, 0.1e-3, 0.5e-3)}


def fit(ctx: Context, item) -> Mode:
    """Whether it can turn or slide freely."""
    name, slides = item.joint, item.kind == "slider"
    drawn = "clearance" not in item.dims and item.drawn_clearance is not None
    if drawn:
        gap = ctx.sampler.draw(f"{name}.clearance", item.drawn_clearance)
    else:
        gap = ctx.dim(item, "clearance", "the clearance")
    keys, guessed = [f"{name}.clearance"], False
    measured = item.options.get("clearance_of") == "parts"
    if measured:
        loss = np.zeros_like(gap)
    else:
        key, value = f"{name}.print_loss", item.dims.get("print_loss")
        if value is None:
            roles = ("runner", "rail") if slides else ("pin", "bush")
            printed = sum(m.printed for m in _materials(ctx, item, *roles))
            sides = ("no printed side", "one printed side", "both sides printed")[printed]
            nominal, low, high = _PRINT_LOSS.get(printed, (0.0, None, None))
            why = f"what printing usually takes off, with {sides}"
            value = default(nominal, "mm", why, low, high)
            side = ("", "one_side", "both_sides")[printed]
            if side in ctx.mech.printer:  # measured with the gauge
                own = ctx.mech.printer[side]
                why = f"what your printer's gauge showed, with {sides}"
                value = default(own.nominal, "mm", why, own.low, own.high)
            guessed = printed > 0
            # One printer makes every part, so joints alike are tight or free together.
            key = f"printing.{('none', 'one_side', 'both_sides')[printed]}"
        loss = ctx.sampler.draw(key, value)
        keys.append(key)
    with np.errstate(divide="ignore", invalid="ignore"):
        reserve = np.where(loss > 0, gap / loss, np.where(gap > 0, np.inf, 0.0))

    part = ctx.mech.joints[name].child
    how = "slide on its guide" if slides else "turn on its pin"
    # The words of a failure are only for one.
    can = "may not" if reserve[0] < 1 else "can"
    say = f"{part.replace('_', ' ')} {can} {how}: {gap[0] * 1000:.3g} mm of play is "
    say += "measured" if measured else "drawn"
    if loss[0] > 0:
        say += f", and printing takes about {loss[0] * 1000:.3g} mm"
    balance = ctx.motion.determinate.get(name)
    if balance and not balance.radial:
        say += "; its holes must line up within that play"
    limits = []
    if drawn:
        limits.append("No clearance is given, so the one in the drawing is used.")
    fixes = []
    if reserve[0] < 1.5:
        to = float(np.ceil(loss[0] * 1.5e5 - 1e-6) / 100) if loss[0] > 0 else None
        now = float(gap[0] * 1000)
        why = "leaves room for what printing takes off; or drill the hole out"
        fixes.append(Suggestion(f"{name}.clearance", "increase", now, to, "mm", why))
    return Mode(
        f"{name}.fit",
        name,
        part,
        "works",
        "may be too tight to move",
        reserve,
        overload_cycles(reserve),
        "clearance / what printing takes off it",
        {"clearance": (float(gap[0]), "mm"), "lost in printing": (float(loss[0]), "mm")},
        limits,
        keys,
        fixes,
        say=say,
        guessed=guessed,
    )


def _theta(ctx: Context, joint: str) -> np.ndarray:
    """Angle of the child about z at each step, (T,)."""
    spin = ctx.motion.spin[joint]
    dt = ctx.motion.period / spin.size
    return np.concatenate([[0.0], np.cumsum(spin[:-1]) * dt])


def _seen_from(ctx: Context, joint: str, side: str, vec: np.ndarray, at=slice(None)) -> np.ndarray:
    """A radial vector (n, T, 2) in the parent's or the child's own axes."""
    if side == "parent":
        return vec
    theta = _theta(ctx, joint)[at]  # `at` is the step for each entry of `vec`
    c, s = np.cos(theta), np.sin(theta)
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
        notes = ["It is not said which part holds the pin. The moving part is assumed to."]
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
    ctx = ctx.at_peaks()
    d, length, (top, low) = _pin(ctx, item)
    fixed, bush_side, _ = _side(ctx, item)
    pin, bush = _materials(ctx, item, "pin", "bush")
    load = np.max([np.linalg.norm(w, axis=-1) for w in _edge(top, low)], axis=0).max(axis=1)
    p = load / (d * length)
    allowed, names = _limit_pressure(ctx, bush)
    keys = [f"{bush.name}.{n}" for n in names]
    side, title = bush_side, "bush is crushed by the pin"
    # the two faces carry the same pressure, so the weaker one gives way
    if {"pressure_limit", "yield_strength"} & pin.props.keys():
        other, names = _limit_pressure(ctx, pin)
        if other[0] < allowed[0]:
            side, title = fixed, "pin is crushed by the bush"
        allowed = np.minimum(allowed, other)
        keys += [f"{pin.name}.{n}" for n in names if f"{pin.name}.{n}" not in keys]
    with np.errstate(divide="ignore"):
        reserve = allowed / p
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.bush_pressure",
        item.joint,
        _part(ctx, item.joint, side),
        "overload",
        title,
        reserve,
        overload_cycles(reserve),
        "Edge pressure F/(dL) + 6M/(dL^2), straight-line pressure along the pin",
        {"edge pressure": (p[0], "MPa"), "allowed pressure": (allowed[0], "MPa")},
        [],
        _keys(item, "d", "length") + keys,
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "spreads the load"),
    )


def _slides(ctx: Context, joint: str) -> bool:
    return bool(np.abs(ctx.motion.slip[joint]).max() > SLIDING)


def _rubbing(ctx: Context, joint: str, d, top, low):
    """Load on a pin's surface (n, T), its rubbing speed (n, T), and the share of that
    speed which goes round the pin.
    """
    spin = ctx.motion.spin[joint]
    around = np.abs(spin) * d[:, None] / 2
    force = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    if not _slides(ctx, joint):
        return force, around, 1.0
    slip = ctx.motion.slip[joint]
    if ctx.mech.joints[joint].kind == "pin_slot":
        # The pin touches one wall of the slot, along x, so its surface there moves with
        # the slide or against it. Only the force across the slot presses on the wall.
        wall = np.sign(ctx.motion.reaction[joint][..., 1])
        speed = np.abs(slip + wall * spin * d[:, None] / 2)
        return np.abs(top[..., 1]) + np.abs(low[..., 1]), speed, 0.0
    speed = np.hypot(around, slip)  # round the pin and along it, at right angles
    return force, speed, around / np.maximum(speed, 1e-30)


def pin_thrust(ctx: Context, item) -> NotAssessed | None:
    joint = ctx.mech.joints[item.joint]
    if joint.kind == "cylindrical" and joint.lead is None and _slides(ctx, item.joint):
        return None  # free to slide, so no faces take a thrust
    reaction = ctx.motion.reaction[item.joint][0]
    thrust = np.abs(reaction[:, 2]).max()
    if thrust <= max(0.05 * np.linalg.norm(reaction[:, :2], axis=-1).max(), 0.1):
        return None
    return NotAssessed(
        item.joint,
        "the faces that take the thrust",
        f"Up to {thrust:.3g} N of thrust acts along the pin. {_thrust_taken(item, reaction)}. "
        "The pressure, wear and heat on those faces are not worked out",
    )


def _thrust_taken(item, reaction) -> str:
    """Where the friction of a thrust is taken to act, to be said with it."""
    if "thrust_od" in item.dims:
        return "Its friction is taken on the face given as Thrust face"
    if "d" not in item.dims:
        return "Its friction is not worked out without the pin's diameter"
    d = item.dims["d"].nominal
    way = 1 if reaction[np.argmax(np.abs(reaction[:, 2])), 2] > 0 else -1
    face = drawn_face(item, d, way)
    if face:
        return (
            f"Its friction is taken on the drawn face, from {face[0] * 1000:.3g} to "
            f"{face[1] * 1000:.3g} mm across"
        )
    return (
        f"Its friction is taken at the pin's radius, {d * 500:.3g} mm; fill in Thrust face if a "
        "wider face takes it, as that rubs harder"
    )


def pin_shear(ctx: Context, item) -> Mode:
    ctx = ctx.at_peaks()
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
        "Peak shear 4V/(3A) of a round bar against 0.577 × yield (von Mises)",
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
    ctx = ctx.at_peaks()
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
    d, length, (top, low) = _pin(ctx.at_peaks(), item)
    fixed, _, assumed = _side(ctx, item)
    (pin,) = _materials(ctx, item, "pin")
    arm, keys, notes = _bending(ctx, item, length)
    force = _seen_from(ctx, item.joint, fixed, _equivalent(top, low), ctx.motion.beside)
    points = ROUND[::2]  # 36 points round the pin
    along = force @ np.stack([np.cos(points), np.sin(points)])  # (n, T, 36)
    scale = (32 * arm / (np.pi * d**3))[:, None]
    # a point sees as many stress cycles as its stress swings, and at least one per turn
    turns = max(1.0, np.abs(ctx.motion.spin[item.joint]).mean() * ctx.motion.period / (2 * np.pi))
    strength = [ctx.prop(pin, n)[:, None] for n in ("fatigue_1e6", "fatigue_slope", "ultimate")]
    swings = stress_cycles(np.moveaxis(along * scale[:, None], 1, 0), *strength[1:])
    count = np.maximum(swings, turns)  # (n, 36)
    wanted = ctx.cycles_wanted * count
    low, high = along.min(axis=1) * scale, along.max(axis=1) * scale
    reserve, life = goodman(low, high, *strength, wanted)
    reserve, life = starts.added(ctx, reserve, life / count, low, high, *strength)
    reserve, life = reserve.min(axis=1), life.min(axis=1)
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
        exponent=strength[1][:, 0],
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


def _wear(ctx: Context, item, worn_name: str) -> Mode | None:
    """Wear of the bush or of the pin, whichever `worn_name` says."""
    pin, bush = _materials(ctx, item, "pin", "bush")
    surface, mate = (bush, pin) if worn_name == "bush" else (pin, bush)
    # The wear rate of a pair belongs to the softer side: the plastic, if only one is.
    if mate.kind == "polymer" and surface.kind != "polymer":
        return None
    d, length, (top, low) = _pin(ctx, item)
    fixed, bush_side, assumed = _side(ctx, item)
    side = bush_side if worn_name == "bush" else fixed
    k, rate = ctx.wear_rate(item, pin.name, bush.name)
    d_nom = item.dims["d"].nominal
    limit = _wear_limit(
        ctx,
        item,
        0.1 * d_nom,
        0.05 * d_nom,
        0.15 * d_nom,
        "a pin joint counts as worn out at a depth of 0.1 × pin diameter (0.05 to 0.15)",
    )
    # in the worn part's own axes: a load that is still there wears one spot
    force = _seen_from(ctx, item.joint, side, _equivalent(top, low))
    speed = _rubbing(ctx, item.joint, d, top, low)[1]  # (n, T)
    dt = ctx.motion.period / speed.shape[1]
    # Archard with a cosine pressure over half the circle, peak p0 = 4F/(pi d L)
    pressed = np.maximum(force @ np.stack([np.cos(ROUND), np.sin(ROUND)]), 0)  # (n, T, 72)
    worn = np.einsum("ntp,nt->np", pressed, speed) * dt
    depth = k * 4 / (np.pi * d * length) * worn.max(axis=1)
    reserve, cycles = _worn(ctx, limit, depth)
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.{worn_name}_wear",
        item.joint,
        _part(ctx, item.joint, side),
        "wear",
        f"{worn_name} wears past its limit",
        reserve,
        cycles,
        "Archard depth = k × sum of p × sliding distance, p = 4F/(pi d L) cos(angle)",
        {"depth per cycle": (depth[0], "um"), "wear limit": (limit[0], "mm")},
        assumed + _wear_notes(item),
        [*_keys(item, "d", "length", "wear_limit"), rate],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def bush_wear(ctx: Context, item) -> Mode | None:
    return _wear(ctx, item, "bush")


def pin_wear(ctx: Context, item) -> Mode | None:
    return _wear(ctx, item, "pin")


def _temperature(ctx: Context, item, power: np.ndarray, resistance, part, materials):
    """Reserve, cycles and figures for friction power leaving through a thermal resistance.

    `power` is (n, T) over one cycle and `resistance(h)` is in K/W, (n,). The lowest service
    temperature of `materials` counts.
    """
    h = ctx.optional(
        item,
        "h",
        default(10.0, "W/m2K", "cooling by still to gently moving open air", 5.0, 25.0),
    )
    ambient = ctx.sampler.draw("duty.ambient", ctx.mech.duty.ambient)
    # materials without a limit are left out; if none has one, the first is reported
    rated = {m.name: m for m in materials if "max_temp" in m.props} or {
        materials[0].name: materials[0]
    }
    hot = np.min([ctx.prop(m, "max_temp") for m in rated.values()], axis=0)
    rise = peak_rise(power, ctx.motion.period) * resistance(h)
    reserve, cycles = heating(ctx, np.maximum(hot - ambient, 0), rise)
    figures = {
        "friction power": (power[0].mean(), "W"),
        "temperature rise": (rise[0], "K rise"),
        "temperature reached": (ambient[0] + rise[0], "degC"),
        "highest service temperature": (hot[0], "degC"),
    }
    notes = [
        "Heat is taken to leave through the outside of a small housing into open air. "
        "An enclosed joint runs hotter.",
    ]
    if ambient[0] >= hot[0]:
        notes.append("The air around it is already as hot as the highest service temperature.")
    elif reserve[0] < 1:
        notes.append(f"It takes about {WARM_UP / 60:.0f} minutes of running to get fully hot.")
    return Mode(
        f"{item.joint}.overheating",
        item.joint,
        part,
        "heat",
        "bearing surface overheats",
        reserve,
        cycles,
        "Temperature rise = friction power × thermal resistance, at the highest point of a "
        "repeating cycle; conduction through the plastic or bush wall and then convection",
        figures,
        notes,
        [*(f"{name}.max_temp" for name in rated), f"{item.joint}.h", "duty.ambient"],
    )


def _longer(joint: str, role: str, now: float, conductance, needed, reserve: float) -> list:
    """A longer bearing that reaches `needed` W/K, found by bisection up to 5 times `now`."""
    if reserve >= 1.5:
        return []
    low, high = now, 5 * now
    if conductance(high) < needed:
        why = "A longer one is not enough: use a material that conducts heat better, or grease."
        return [Suggestion(f"{joint}.{role}", "replace", None, None, "", why)]
    for _ in range(40):
        mid = (low + high) / 2
        low, high = (mid, high) if conductance(mid) < needed else (low, mid)
    return _bigger(joint, "length", now, high, reserve, "more area to cool")


def _holder(ctx: Context, item, side: str, bush):
    """The material that conducts the pin's heat away, and what was assumed."""
    body = ctx.mech.bodies.get(_part(ctx, item.joint, side))
    found = ctx.library.get(body.material) if body and body.material else None
    if found:
        return found, []
    note = (
        "The material of the part that holds the pin is not known. "
        "It is taken to conduct heat like the bush."
    )
    return bush, [note]


def overheating(ctx: Context, item) -> Mode:
    d, length, (top, low) = _pin(ctx, item)
    fixed, bush_side, _ = _side(ctx, item)
    pin, bush = _materials(ctx, item, "pin", "bush")
    mu, friction = ctx.friction(item, pin.name, bush.name)
    force, speed, share = _rubbing(ctx, item.joint, d, top, low)
    # The solver's friction: the force acts on the friction circle, as far as it goes round.
    power = mu[:, None] * (force / np.sqrt(1 + (mu[:, None] * share) ** 2) * speed)
    # Housing: a cylinder of diameter 3d. Each path is conduction through its wall,
    # ln(3)/(2 pi k L), then convection from the curved face 3 pi d L and from end
    # rings of pi/4 ((3d)^2 - d^2) = 2 pi d^2 each.
    k = ctx.prop(bush, "conductivity")
    inputs = [*_keys(item, "d", "length"), friction, f"{bush.name}.conductivity"]
    metal = pin.kind == "metal"
    ends = (2 if metal else 4) * np.pi * d**2
    notes, pin_side = [], None
    if metal:
        # A metal pin also takes heat to the parts that hold it. The drop along the
        # pin itself is neglected. No heat is taken to leave through a plastic pin.
        holder, notes = _holder(ctx, item, fixed, bush)
        k_held = ctx.prop(holder, "conductivity")
        held = _held(ctx, item) * (2 if item.options.get("support") == "double" else 1)
        inputs += [*_keys(item, "side"), f"{holder.name}.conductivity"]

        def pin_side(h):
            area = 3 * np.pi * d * held + 2 * np.pi * d**2
            return np.log(3) / (2 * np.pi * k_held * held) + 1 / (h * area)

    def bush_path(h, span):
        area = 3 * np.pi * d * span + ends
        return np.log(3) / (2 * np.pi * k * span) + 1 / (h * area)

    def resistance(h):
        through = 1 / bush_path(h, length)
        return 1 / (through + 1 / pin_side(h) if pin_side else through)

    part = _part(ctx, item.joint, bush_side)
    mode = _temperature(ctx, item, power, resistance, part, (bush, pin))
    mode.inputs += list(dict.fromkeys(inputs))
    mode.limits += notes
    r = mode.reserve[0]
    if r > 0:
        h = ctx.sampler.records[f"{item.joint}.h"].samples
        other = 1 / pin_side(h)[0] if pin_side else 0.0
        mode.fixes = _longer(
            item.joint,
            "bush",
            length[0],
            lambda span: 1 / bush_path(h, span)[0] + other,
            1.5 / (r * resistance(h)[0]),
            r,
        )
    return mode


def pv(ctx: Context, item) -> Mode:
    (bush,) = _materials(ctx, item, "bush")
    d, length, (top, low) = _pin(ctx, item)
    _, bush_side, _ = _side(ctx, item)
    force, speed, _ = _rubbing(ctx, item.joint, d, top, low)
    value = peak_rise(force * speed, ctx.motion.period) / (d * length)
    notes = []
    rated, peak = bush.props.get("speed_limit"), speed[0].max()
    if rated and peak > rated.nominal:
        notes = [
            f"The rubbing speed reaches {peak:.3g} m/s, above the {rated.nominal:.3g} m/s "
            f"limit for {bush.name}."
        ]
    reserve, cycles = heating(ctx, ctx.prop(bush, "pv_limit"), value)
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.pv",
        item.joint,
        _part(ctx, item.joint, bush_side),
        "heat",
        "bush is past its pressure × speed rating",
        reserve,
        cycles,
        "F/(dL) × sliding speed, followed as heat over a repeating cycle, against the "
        "material's PV limit",
        {"PV": (value[0], "MPa m/s")},
        notes,
        _keys(item, "d", "length") + [f"{bush.name}.pv_limit"],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def _slider(ctx: Context, item):
    width = ctx.dim(item, "width", "the contact width")
    length = ctx.dim(item, "length", "the contact length")
    reaction = ctx.motion.reaction[item.joint]
    if ctx.mech.joints[item.joint].kind == "pin_slot":
        # A slot runs along x, so the force there is friction and presses on no face.
        reaction = reaction * [0.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    return width, length, end_forces(reaction, length)


def _twist(ctx: Context, item) -> list[str]:
    if np.abs(ctx.motion.reaction[item.joint][0, :, 5]).max() < 1e-3:
        return []
    return ["A twisting load about the slide direction is not in the pressure on the faces."]


def _turning(ctx: Context, item) -> list[str]:
    if np.abs(ctx.motion.spin[item.joint]).max() <= 1e-6:
        return []
    return [
        "The joint also turns. A slider has no diameter, so rubbing from turning is not "
        "counted; type plain_pin counts it."
    ]


def slider_pressure(ctx: Context, item) -> Mode:
    ctx = ctx.at_peaks()
    width, length, (top, low) = _slider(ctx, item)
    runner, rail = _materials(ctx, item, "runner", "rail")
    # each face carries its own component
    load = np.max([np.abs(w) for w in _edge(top, low)], axis=0).max(axis=(1, 2))
    p = load / (width * length)
    allowed, names = _limit_pressure(ctx, runner)
    keys = [f"{runner.name}.{n}" for n in names]
    side, title = "child", "slider face is crushed"
    # as for a bush: the two faces carry the same pressure, so the weaker one gives way
    if {"pressure_limit", "yield_strength"} & rail.props.keys():
        other, names = _limit_pressure(ctx, rail)
        if other[0] < allowed[0]:
            side, title = "parent", "rail is crushed by the slider"
        allowed = np.minimum(allowed, other)
        keys += [f"{rail.name}.{n}" for n in names if f"{rail.name}.{n}" not in keys]
    with np.errstate(divide="ignore"):
        reserve = allowed / p
    r, length0 = reserve[0], length[0]
    return Mode(
        f"{item.joint}.slider_pressure",
        item.joint,
        _part(ctx, item.joint, side),
        "overload",
        title,
        reserve,
        overload_cycles(reserve),
        "Edge pressure F/(wL) + 6M/(wL^2) on each face",
        {"edge pressure": (p[0], "MPa"), "allowed pressure": (allowed[0], "MPa")},
        _twist(ctx, item),
        _keys(item, "width", "length") + keys,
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
        "Archard depth = k × sum of p × sliding distance, p = 2 × larger end force/(wL)",
        {"depth per cycle": (depth[0], "um"), "wear limit": (limit[0], "mm")},
        ["The moving part is taken as the short runner, which wears fastest."]
        + _wear_notes(item)
        + _twist(ctx, item)
        + _turning(ctx, item),
        [*_keys(item, "width", "length", "wear_limit"), rate],
        _bigger(item.joint, "length", length0, length0 * 1.5 / r, r, "lowers the pressure"),
    )


def slider_heat(ctx: Context, item) -> Mode:
    width, length, (top, low) = _slider(ctx, item)
    runner, rail = _materials(ctx, item, "runner", "rail")
    mu, friction = ctx.friction(item, rail.name, runner.name)
    normal = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    power = mu[:, None] * (normal * np.abs(ctx.motion.slip[item.joint]))
    # runner: a square sleeve of side 2w and length L round a rail of side w. Four
    # outer faces 8 w L, plus two ends of (2w)^2 - w^2 = 3 w^2 each.
    # The wall is w/2 thick and its mid-line is a square of side 1.5 w, 6 w round:
    # R = (w/2) / (k 6 w L) = 1 / (12 k L), then convection from the outside.
    k = ctx.prop(runner, "conductivity")

    def path(h, span):
        area = 8 * width * span + 6 * width**2
        return 1 / (12 * k * span) + 1 / (h * area)

    part = _part(ctx, item.joint, "child")
    mode = _temperature(ctx, item, power, lambda h: path(h, length), part, (runner, rail))
    mode.inputs += [*_keys(item, "width", "length"), friction, f"{runner.name}.conductivity"]
    mode.limits += _turning(ctx, item)
    r = mode.reserve[0]
    if r > 0:
        h = ctx.sampler.records[f"{item.joint}.h"].samples
        mode.fixes = _longer(
            item.joint,
            "runner",
            length[0],
            lambda span: 1 / path(h, span)[0],
            1.5 / (r * path(h, length)[0]),
            r,
        )
    return mode


PLAIN_PIN = [
    bush_pressure,
    pin_shear,
    pin_bending,
    pin_fatigue,
    bush_wear,
    pin_wear,
    pin_thrust,
    overheating,
    pv,
]
SLIDER = [slider_pressure, slider_wear, slider_heat]
