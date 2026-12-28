"""Springs: the force they put into the mechanism, and whether the spring itself lasts.

A push or pull spring joins a point of one part to a point of another. A twist spring sits
on a turning joint. Formulas and table values are Shigley, Mechanical Engineering Design,
chapter 10. Forces are in N, lengths in m, rates in N/m or N m/rad.
"""

from __future__ import annotations

import math

import numpy as np

from .. import units
from ..model import GROUND, Origin, Spring, Value
from ..results import MissingInput, Mode, NotAssessed
from .base import Context, overload_cycles

METHOD = "Shigley ch. 10"
KINDS = ("push", "pull", "twist")
STIFFNESS = (0, 1, -2, 0, 0)
TWIST_RATE = (2, 1, -2, 0, -1)

_N, _L, _F = units.NONE, units.LENGTH, units.FORCE
SIZES = {
    "rate": (None, "+", "force per length, such as '2 N/mm'; a twist spring: '20 N*mm/deg'"),
    "free_length": (_L, "+", "length with no load, such as '40 mm'"),
    "preload": (_F, "0+", "force in the spring as drawn"),
    "initial_tension": (_F, "0+", "force that just parts the coils of a pull spring"),
    "free_angle": (units.ANGLE, "any", "joint angle at which a twist spring gives no torque"),
    "wire_d": (_L, "+", "diameter of the wire"),
    "coil_d": (_L, "+", "mean diameter of the coil: outside less one wire"),
    "coils": (_N, "+", "active coils"),
}
SHAPE = ("wire_d", "coil_d", "coils")

# Table 10-4 (strength = A / d^m, MPa with d in mm), 10-5 (moduli), 10-6 and equation 10-57
# (the share of the strength that stays elastic, in torsion and in bending).
WIRES = {
    "music": ((0.10, 6.5, 2211, 0.145),),
    "hard_drawn": ((0.7, 12.7, 1783, 0.190),),
    "oil_tempered": ((0.5, 12.7, 1855, 0.187),),
    "chrome_vanadium": ((0.8, 11.1, 2005, 0.168),),
    "stainless": ((0.3, 2.5, 1867, 0.146), (2.5, 5.0, 2065, 0.263), (5.0, 10.0, 2911, 0.478)),
}
ELASTIC = {  # E, G in Pa
    "music": (196.5e9, 80.0e9),
    "hard_drawn": (196.5e9, 78.6e9),
    "oil_tempered": (196.5e9, 77.2e9),
    "chrome_vanadium": (203.4e9, 77.2e9),
    "stainless": (193e9, 69.0e9),
}
SHARE = {  # torsion, bending
    "music": (0.45, 0.78),
    "hard_drawn": (0.45, 0.78),
    "oil_tempered": (0.50, 0.87),
    "chrome_vanadium": (0.50, 0.87),
    "stainless": (0.35, 0.61),
}
# Zimmerli: unpeened steel springs under 10 mm wire, alternating and mean parts, Pa.
ZIMMERLI = (241e6, 379e6)


def elastic(wire: str, d: float) -> tuple[float, float]:
    """E and G of the wire. Music wire and hard-drawn wire vary with their size."""
    if wire == "music":
        for most, e, g in ((0.8128e-3, 203.4, 82.7), (1.6e-3, 200, 81.7), (3.175e-3, 196.5, 81)):
            if d <= most:
                return e * 1e9, g * 1e9
        return 193e9, 80e9
    return ELASTIC[wire]


def strength(wire: str, d: float) -> float | None:
    """Tensile strength of a wire of diameter `d`, Pa, or None outside the table."""
    mm = d * 1000
    for least, most, a, m in WIRES[wire]:
        if least * 0.999 <= mm <= most * 1.001:
            return a / mm**m * 1e6
    return None


def wire_rate(kind: str, wire: str, d: float, coil: float, coils: float) -> float:
    """Equation 10-9, and 10-51 for a twist spring (with its allowance for the arbor)."""
    e, g = elastic(wire, d)
    if kind == "twist":
        return e * d**4 / (10.8 * 2 * math.pi * coil * coils)
    return g * d**4 / (8 * coil**3 * coils)


def wahl(index):
    return (4 * index - 1) / (4 * index - 4) + 0.615 / index


def buckling_deflection(free: float, coil: float, alpha: float, e: float, g: float) -> float:
    """Equation 10-10: the squeeze at which a push spring folds sideways; inf if it cannot."""
    slender = alpha * free / coil
    c2 = 2 * math.pi**2 * (e - g) / (2 * g + e)
    if slender**2 <= c2:
        return math.inf
    return free * e / (2 * (e - g)) * (1 - math.sqrt(1 - c2 / slender**2))


# ---- The load case ----


def read(reader, name: str, raw) -> Spring | None:
    """A [spring.NAME] table of a load case."""
    where = f"[spring.{name}]"
    t = reader.table(raw, where)
    words = ["kind", "a", "a_at", "b", "b_at", "joint", "wire", "ends", "support"]
    reader.keys(t, [*words, *SIZES], where)
    mech = reader.mech
    kind = reader.text(t, "kind", where) or ""
    if kind not in KINDS:
        reader.error(f"{where}.kind", f"must be one of {', '.join(KINDS)}")
        return None
    taken = {*mech.joints, *mech.bodies}
    if name in taken:
        reader.error(where, "has the name of a part or joint; give it another")
    wire = reader.text(t, "wire", where) or ""
    if wire and wire not in WIRES:
        reader.error(f"{where}.wire", f"must be one of {', '.join(WIRES)}")
        wire = ""
    ground = reader.text(t, "ends", where) or "squared"
    if ground not in ("squared", "ground"):
        reader.error(f"{where}.ends", "must be squared or ground")
    support = reader.text(t, "support", where) or "pivoted"
    if support not in ("pivoted", "flat"):
        reader.error(f"{where}.support", "must be pivoted or flat")

    dims = {}
    for key, (unit, sign, _) in SIZES.items():
        if key not in t:
            continue
        if key == "rate":
            unit = TWIST_RATE if kind == "twist" else STIFFNESS
        value = reader.value(t[key], f"{where}.{key}", unit, sign)
        if value is not None:
            dims[key] = value
    spring = Spring(name, kind, dims=dims, wire=wire, ends=ground, support=support)
    spring.source = f"load case {where}"

    if kind == "twist":
        joint = reader.text(t, "joint", where)
        if joint is None:
            reader.error(where, "joint is missing: say which turning joint it sits on")
        elif reader.known(joint, mech.joints, f"{where}.joint", "joint"):
            spring.joint = joint
            if mech.joints[joint].kind not in ("revolute", "cylindrical"):
                reader.error(f"{where}.joint", "a twist spring needs a joint that turns")
        if "free_angle" not in t:
            reader.error(where, "free_angle is missing: the joint angle with no torque in it")
    else:
        for side in "ab":
            body = reader.text(t, side, where)
            at = t.get(f"{side}_at")
            if body is None:
                reader.error(where, f"{side} is missing: the part that end is on, or 'world'")
                continue
            if body != GROUND and not reader.known(body, mech.bodies, f"{where}.{side}", "part"):
                continue
            point = np.zeros(3)
            if isinstance(at, str) and body != GROUND:
                frames = mech.bodies[body].frames
                if reader.known(at, frames, f"{where}.{side}_at", f"frame of {body}"):
                    point = frames[at].origin.copy()
            elif isinstance(at, list):
                found = reader.vector(at, f"{where}.{side}_at", _L)
                point = point if found is None else found
            elif at is None:
                reader.error(where, f"{side}_at is missing: a frame of {body}, or [x, y, z]")
            else:
                reader.error(f"{where}.{side}_at", "must be the name of a frame, or [x, y, z]")
            setattr(spring, side, body)
            setattr(spring, f"at_{side}", point)
        if ("free_length" in t) == ("preload" in t):
            reader.error(where, "give exactly one of free_length or preload")
    if "rate" not in t:
        missing = [n for n in SHAPE if n not in t] + ([] if wire else ["wire"])
        if missing:
            reader.error(where, f"give a rate, or {', '.join(missing)} to work it out")
        elif all(n in dims for n in SHAPE):
            k = wire_rate(kind, wire, *(dims[n].nominal for n in SHAPE))
            unit = "N*m/rad" if kind == "twist" else "N/mm"
            dims["rate"] = Value(k, unit, Origin.USER, f"from the wire of {where}")
    if "wire_d" in dims and "coil_d" in dims and dims["coil_d"].nominal <= dims["wire_d"].nominal:
        reader.error(f"{where}.coil_d", "must be larger than the wire")
    return spring


# ---- The force, for both solvers ----


def drawn_length(mech, spring: Spring) -> float:
    ends = []
    for body, at in ((spring.a, spring.at_a), (spring.b, spring.at_b)):
        place = mech.bodies[body].placement if body != GROUND else None
        ends.append(at if place is None else place.origin + place.rot @ at)
    return float(np.linalg.norm(ends[1] - ends[0]))


def free_length(mech, spring: Spring, k):
    """The unloaded length, given or worked back from the force it has as drawn."""
    if "free_length" in spring.dims:
        return spring.dims["free_length"].nominal
    force, drawn = spring.dims["preload"].nominal, drawn_length(mech, spring)
    if spring.kind == "push":
        return drawn + force / k
    first = spring.dims.get("initial_tension")
    return drawn - (force - (first.nominal if first else 0.0)) / k


def tension(mech, spring: Spring, k, length):
    """The pull along the spring, negative where it pushes. Nothing where it has gone loose."""
    free = free_length(mech, spring, k)
    if spring.kind == "push":
        return -k * np.maximum(free - length, 0.0)
    first = spring.dims.get("initial_tension")
    first = first.nominal if first else 0.0
    return np.where(length > free, first + k * (length - free), 0.0)


def energy(mech, spring: Spring, k: float, at: float) -> float:
    """Energy stored at a length, or at a joint angle for a twist spring."""
    if spring.kind == "twist":
        return 0.5 * k * (at - spring.dims["free_angle"].nominal) ** 2
    free = free_length(mech, spring, k)
    if spring.kind == "push":
        return 0.5 * k * max(free - at, 0.0) ** 2
    if at <= free:
        return 0.0
    first = spring.dims.get("initial_tension")
    return (first.nominal if first else 0.0) * (at - free) + 0.5 * k * (at - free) ** 2


def torque(spring: Spring, k, angle):
    """Torque of a twist spring on the child of its joint."""
    return -k * (angle - spring.dims["free_angle"].nominal)


def key(spring: Spring) -> str:
    return f"spring.{spring.name}.rate"


def check_length(spring: Spring, length) -> None:
    if np.min(length) < 1e-6:
        raise ValueError(f"spring {spring.name}: its two ends meet, so it has no direction")


# ---- The checks ----


def _over_cycle(ctx: Context, s: Spring):
    """Samples of the force (or torque) through the cycle (n, T), the length, and the rate."""
    motion = ctx.motion.peaks
    k = ctx.sampler.draw(key(s), s.dims["rate"])[:, None]
    if s.kind == "twist":
        joint = ctx.mech.joints[s.joint]
        parent = _turned(motion, joint.parent) @ joint.frame_parent.rot
        child = _turned(motion, joint.child) @ joint.frame_child.rot
        raw = np.arctan2(
            np.sum(child[..., 0] * parent[..., 1], axis=-1),
            np.sum(child[..., 0] * parent[..., 0], axis=-1),
        )
        angle = joint.turn + np.angle(np.exp(1j * (raw - joint.turn)))
        angle = np.unwrap(angle)
        return np.abs(torque(s, k, angle)), angle, k
    ends = []
    for body, at in ((s.a, s.at_a), (s.b, s.at_b)):
        if body == GROUND:
            ends.append(at)
        else:
            ends.append(motion.pos[body] + _turned(motion, body) @ at)
    length = np.linalg.norm(ends[1] - ends[0], axis=-1) * np.ones(len(motion.time))
    return np.abs(tension(ctx.mech, s, k, length)), length, k


def _turned(motion, body):
    return np.eye(3) if body == GROUND else motion.rot[body]


def _wire(ctx: Context, s: Spring):
    """Wire diameter, coil diameter, material and tensile strength, or what is missing."""
    need = [f"{s.name}.{n}" for n in ("wire_d", "coil_d") if n not in s.dims]
    need += [] if s.wire else [f"{s.name}.wire"]
    if need:
        raise MissingInput("the spring's wire and coil are not given", need)
    d, coil = s.dims["wire_d"].nominal, s.dims["coil_d"].nominal
    sut = strength(s.wire, d)
    if sut is None:
        least, most = WIRES[s.wire][0][0], WIRES[s.wire][-1][1]
        raise MissingInput(
            f"the table has no strength for this wire beyond {least:g} to {most:g} mm",
            [f"{s.name}.wire_d"],
        )
    return d, coil, sut


def _limits(s: Spring, index: float, force) -> list[str]:
    out = ["The wire strength is the catalogue figure for its size, not a tested one."]
    if not 4 <= index <= 12:
        out.append(f"The coil is {index:.1f} wires across; the formulas suit 4 to 12.")
    if s.kind != "twist" and np.min(force) == 0 < np.max(force):
        out.append("It goes loose for part of the cycle. The knock as it takes up is left out.")
    return out


def _mode(s, ident, title, kind, reserve, method, figures, limits, cycles=None):
    return Mode(
        id=f"{s.name}.{ident}",
        where=s.name,
        part=s.name,
        kind=kind,
        title=title,
        reserve=reserve,
        cycles=overload_cycles(reserve) if cycles is None else cycles,
        method=method,
        figures=figures,
        limits=limits,
        inputs=[key(s)],
    )


def _stress(s: Spring, d: float, coil: float, load):
    """Largest stress in the wire at a force (torsion) or a torque (bending)."""
    index = coil / d
    if s.kind == "twist":
        factor = (4 * index**2 - index - 1) / (4 * index * (index - 1))
        return factor * 32 * load / (math.pi * d**3)
    return wahl(index) * 8 * load * coil / (math.pi * d**3)


def spring_stress(ctx: Context, s: Spring):
    """Stress in the spring wire."""
    load = _over_cycle(ctx, s)[0]
    d, coil, sut = _wire(ctx, s)
    peak = _stress(s, d, coil, load.max(axis=1))
    limit = SHARE[s.wire][1 if s.kind == "twist" else 0] * sut
    with np.errstate(divide="ignore"):
        reserve = limit / peak
    limits = _limits(s, coil / d, load)
    if s.kind == "twist":
        how = "bending, inner fibre (eq. 10-43) against eq. 10-57"
        limits.append("Takes the load to wind the coil tighter. Unwinding it is worse.")
    else:
        how = "torsion with Wahl factor against table 10-6, set not removed"
    return _mode(
        s,
        "stress",
        "spring takes a permanent set",
        "overload",
        reserve,
        f"{METHOD}: {how}",
        {"peak stress": (float(peak[0]), "MPa"), "allowed": (float(limit), "MPa")},
        limits,
    )


def spring_fatigue(ctx: Context, s: Spring):
    """Fatigue of the spring wire."""
    load, _, _ = _over_cycle(ctx, s)
    low, high = load.min(axis=1), load.max(axis=1)
    if np.all(high - low <= 0.01 * high):
        return None
    d, coil, sut = _wire(ctx, s)
    if s.kind == "twist":
        raise MissingInput("fatigue of a twist spring is not worked out here", [])
    if s.wire == "stainless" or d >= 0.010:
        raise MissingInput("the endurance figures are for steel wire under 10 mm", [])
    mean, swing = _stress(s, d, coil, (high + low) / 2), _stress(s, d, coil, (high - low) / 2)
    ultimate = 0.67 * sut
    endurance = ZIMMERLI[0] / (1 - ZIMMERLI[1] / ultimate)
    # The force may rise and fall more than once while the mechanism goes round once.
    times = _swings(load[0])
    wanted = ctx.cycles_wanted * times
    # Shigley 6-14 to 6-16: a straight line on log scales from 0.9 Ssu at 1000 to the limit.
    a = (0.9 * ultimate) ** 2 / endurance
    b = -math.log10(0.9 * ultimate / endurance) / 3
    allowed = a * min(max(wanted, 1e3), 1e6) ** b
    reserve = 1 / (swing / allowed + mean / ultimate)
    reversed_ = swing / np.maximum(1 - mean / ultimate, 1e-9)
    with np.errstate(divide="ignore"):
        cycles = np.where(reserve < 1, (reversed_ / a) ** (1 / b) / times, np.inf)
    cycles = np.where(mean >= ultimate, 0.0, cycles)
    limits = _limits(s, coil / d, load) + ["Surge of the coils at speed is not worked out."]
    if times > 1:
        limits.append(f"Its force rises {times} times a cycle; each is counted as the largest.")
    return _mode(
        s,
        "fatigue",
        "spring breaks by fatigue",
        "fatigue",
        reserve,
        f"{METHOD}: Zimmerli's limits, Goodman line, Wahl factor, unpeened",
        {
            "alternating stress": (float(swing[0]), "MPa"),
            "mean stress": (float(mean[0]), "MPa"),
            "endurance limit": (float(endurance), "MPa"),
        },
        limits,
        cycles,
    )


def _swings(load) -> int:
    """How many times the load climbs in one cycle by more than a tenth of its range."""
    span = float(load.max() - load.min())
    start = int(np.argmin(load))
    count, low, high, rising = 0, load[start], load[start], False
    for x in np.concatenate([load[start:], load[: start + 1]]):
        if rising:
            high = max(high, x)
            if x < high - 0.1 * span:
                rising, low = False, x
        else:
            low = min(low, x)
            if x > low + 0.1 * span:
                rising, high, count = True, x, count + 1
    return max(count, 1)


def coils_touch(ctx: Context, s: Spring):
    """Whether the coils of a push spring close up."""
    if s.kind != "push":
        return None
    _, length, k = _over_cycle(ctx, s)
    if "coils" not in s.dims or "wire_d" not in s.dims:
        raise MissingInput(
            "its coils and wire are not given", [f"{s.name}.coils", f"{s.name}.wire_d"]
        )
    d, active = s.dims["wire_d"].nominal, s.dims["coils"].nominal
    total = active + 2  # one closed coil at each end
    solid = d * (total if s.ends == "ground" else total + 1)
    free = free_length(ctx.mech, s, k[:, 0]) * np.ones(len(k))
    squeeze = free - length.min()
    with np.errstate(divide="ignore"):
        reserve = np.where(squeeze > 0, np.maximum(free - solid, 0) / squeeze, np.inf)
    return _mode(
        s,
        "solid",
        "coils close up solid",
        "overload",
        reserve,
        f"{METHOD}, table 10-1: solid length with one closed coil at each end",
        {"solid length": (solid, "mm"), "shortest length": (float(length.min()), "mm")},
        ["Keep about 15% of the squeeze in hand: a reserve of 1.15."],
    )


def buckles(ctx: Context, s: Spring):
    """Whether a push spring folds sideways."""
    if s.kind != "push":
        return None
    _, length, k = _over_cycle(ctx, s)
    if "coil_d" not in s.dims or not s.wire or "wire_d" not in s.dims:
        raise MissingInput(
            "its coil and wire are not given", [f"{s.name}.coil_d", f"{s.name}.wire"]
        )
    coil = s.dims["coil_d"].nominal
    e, g = elastic(s.wire, s.dims["wire_d"].nominal)
    free = free_length(ctx.mech, s, k[:, 0]) * np.ones(len(k))
    alpha = 1.0 if s.support == "pivoted" else 0.5
    folds = np.array([buckling_deflection(f, coil, alpha, e, g) for f in free])
    squeeze = free - length.min()
    with np.errstate(divide="ignore"):
        reserve = np.where(squeeze > 0, folds / squeeze, np.inf)
    if np.all(np.isinf(folds)):
        reserve = np.full(len(free), np.inf)
    ends = "both ends free to tilt" if alpha == 1.0 else "both ends flat on parallel faces"
    return _mode(
        s,
        "buckling",
        "spring folds sideways",
        "overload",
        reserve,
        f"{METHOD}, eq. 10-10, {ends}",
        {"free length": (float(free[0]), "mm")},
        ["A rod inside it or a tube round it would hold it; neither is taken into account."],
    )


def hooks(ctx: Context, s: Spring):
    """The hooks of a pull spring."""
    if s.kind != "pull":
        return None
    return NotAssessed(
        s.name,
        "The hooks of a pull spring",
        "they often give way first, and their shape is not asked for",
        (),
    )


SPRING = [spring_stress, spring_fatigue, coils_touch, buckles, hooks]
