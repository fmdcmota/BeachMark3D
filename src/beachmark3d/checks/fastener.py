"""Screws, power screws and press fits."""

from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple

import numpy as np

from .. import starts
from ..kinematics import CORE_PITCHES, nut_lead, own_nuts, screw_nuts, thread_problem
from ..model import Interface
from ..names import plain
from ..results import MissingInput, Mode, NotAssessed, Suggestion, first_peak
from .base import Context, default, goodman, overload_cycles, stress_cycles

# ISO 261 coarse series: nominal diameter and pitch, mm.
COARSE = {
    1.6: 0.35,
    2: 0.4,
    2.5: 0.45,
    3: 0.5,
    4: 0.7,
    5: 0.8,
    6: 1.0,
    8: 1.25,
    10: 1.5,
    12: 1.75,
    16: 2.0,
    20: 2.5,
    24: 3.0,
}
_COS_FLANK = np.cos(np.radians(15))  # half the flank angle of a trapezoidal thread
_TARGET = 1.5


def _peak(x: np.ndarray) -> np.ndarray:
    return np.max(np.abs(x), axis=-1)


def _ratio(capacity, demand) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(demand > 0, capacity / demand, np.inf)


def _fix(reserve, parameter, now, to, why, change="increase", unit="mm") -> list[Suggestion]:
    if reserve[0] >= _TARGET or not 0 < to < np.inf:
        return []
    scale = 1000 if unit == "mm" else 1
    # Three figures, rounded the way of the change so that it is never undone.
    size = float(to) * scale
    step = 10.0 ** (np.floor(np.log10(size)) - 2)
    round_to = np.ceil if change == "increase" else np.floor
    nudge = -1e-9 if change == "increase" else 1e-9
    size = float(f"{round_to(size / step + nudge) * step:.3g}")
    return [Suggestion(parameter, change, now * scale, size, unit, why)]


def _layers(ctx: Context, joint: str, material) -> tuple[np.ndarray | float, list[str], list[str]]:
    """Strength factor of a printed part round a joint axis, with its inputs and limits.

    Full strength only if every such part is known to have its layers across the axis,
    so that neither the stripped surface nor the hoop stress can follow a layer.
    """
    if not material.printed:
        return 1.0, [], []
    j = ctx.mech.joints[joint]
    axis = ctx.motion.joint_rot[joint][0][:, 2]
    parts = [b for b in (j.parent, j.child) if ctx.mech.bodies[b].material == material.name]
    across = bool(parts) and all(
        ctx.mech.bodies[b].build_dir is not None
        and abs(axis @ ctx.motion.rot[b][0] @ ctx.mech.bodies[b].build_dir) > 0.9
        for b in parts
    )
    if across:
        return 1.0, [], []
    note = (
        f"The printed {material.name} part is taken at its across-layer strength, because its "
        "layers are not known to lie across the axis."
    )
    return ctx.prop(material, "layer_ratio"), [f"{material.name}.layer_ratio"], [note]


def _screw(ctx: Context, item: Interface):
    """Sizes and per-screw loads shared by the screw checks."""
    j = item.joint
    d = ctx.dim(item, "d", "the screw diameter")
    if "pitch" in item.dims:
        p = ctx.dim(item, "pitch", "the thread pitch")
    else:
        mm = next((s for s in COARSE if abs(s * 1e-3 - d[0]) < 1e-6), None)
        if mm is None:
            raise MissingInput(
                f"{d[0] * 1000:g} mm is not a standard metric size, so the pitch is not known",
                [f"{j}.pitch"],
            )
        why = f"ISO coarse pitch assumed for M{mm:g}"
        p = ctx.optional(item, "pitch", default(COARSE[mm] * 1e-3, "mm", why))
    count = ctx.optional(item, "count", default(1.0, "", "one screw assumed"))
    fz = ctx.motion.reaction[j][..., 2]  # what the parent puts on the child
    pull = item.options.get("pull")
    if pull:
        # The parent holds back a child that is pulled off it, so the signs are opposite.
        tension = np.maximum(-fz if pull == "positive" else fz, 0)
    else:
        tension = np.abs(fz)
    preload = ctx.dim(item, "preload", "the preload") if "preload" in item.dims else None
    at = np.pi / 4 * (d - 0.938194 * p) ** 2
    keys = [f"{j}.{k}" for k in ("d", "pitch", "count")]
    if preload is not None:
        keys.append(f"{j}.preload")
    held = np.zeros_like(d) if preload is None else preload
    return d, p, count, tension / count[:, None], held, at, keys


def _sense(ctx: Context, item: Interface, tension: np.ndarray) -> list[str]:
    """Which load was taken to stretch the screws, where only one sense does."""
    pull = item.options.get("pull")
    if not pull:
        return []
    joint = ctx.mech.joints[item.joint]
    way = 1 if pull == "positive" else -1
    axis = way * ctx.motion.joint_rot[item.joint][0, :, 2]
    said = (
        f'pull = "{pull}": the screws are stretched while {joint.child} is pulled from '
        f"{joint.parent} along [{', '.join(f'{round(x, 3) + 0:g}' for x in axis)}] (as at the "
        "start). A load the other way presses the two together."
    )
    at = first_peak(tension[0])
    if tension[0, at] > 0:
        share = ctx.motion.time[at] / ctx.motion.period
        said += f" Most tension: {tension[0, at]:.3g} N a screw, {share:.0%} into the cycle."
    else:
        said += " The load never pulls that way here: check the sense."
    return [said]


def _tightening(ctx: Context, item: Interface, d, p, preload):
    """Shear stress left in the screw by the tightening torque (VDI 2230), and its key."""
    if not np.any(preload > 0):
        return np.zeros_like(d), []
    mu = ctx.optional(
        item,
        "thread_friction",
        default(
            0.14, "", "friction in the threads while tightening, dry or lightly oiled", 0.1, 0.2
        ),
    )
    torque = preload * (0.16 * p + 0.58 * mu * (d - 0.649519 * p))
    return 16 * torque / (np.pi * (d - 0.938194 * p) ** 3), [f"{item.joint}.thread_friction"]


def _untightened(item: Interface, title: str) -> NotAssessed | None:
    """What a result worked out without a preload has to say. Such a pass means nothing."""
    if "preload" in item.dims:
        return None
    reason = (
        "needs the preload of the screw: taken as not tightened, it would seem stronger than it is"
    )
    return NotAssessed(item.joint, title, reason, (f"{item.joint}.preload",))


def screw_overload(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    j = item.joint
    d, p, count, tension, preload, at, keys = _screw(ctx, item)
    mat = ctx.material(item.materials.get("screw"), j, "screw")
    factor, lkeys, limits = _layers(ctx, j, mat)
    strength = ctx.prop(mat, "yield_strength") * factor
    react = ctx.motion.reaction[j]
    shear = np.hypot(react[..., 0], react[..., 1]) / count[:, None]
    tau, tkeys = _tightening(ctx, item, d, p, preload)
    tight = np.hypot(preload / at, np.sqrt(3) * tau)
    # In service half of the tightening torsion is taken to remain (VDI 2230). Load multiple
    # k with (preload + k T)^2 + 3 (k V)^2 + 3 (tau At/2)^2 = (Sy At)^2.
    cap, held = (strength * at)[:, None], preload[:, None]
    twist = (tau * at / 2)[:, None]
    a = tension**2 + 3 * shear**2
    b = 2 * held * tension
    c = held**2 + 3 * twist**2 - cap**2
    with np.errstate(divide="ignore", invalid="ignore"):
        k = (-b + np.sqrt(np.maximum(b**2 - 4 * a * c, 0))) / (2 * a)
        k = np.where(a > 0, k, np.inf)
        # A screw that yields while being tightened fails whatever the working load.
        reserve = np.where(tight >= strength, strength / tight, k.min(axis=-1))
    stress = np.sqrt((held + tension) ** 2 + 3 * shear**2 + 3 * twist**2).max(axis=-1) / at
    limits.append(
        "The stiffness of the clamped parts is ignored: the screw takes the whole load on top "
        "of its preload, which errs on the safe side."
    )
    limits += _sense(ctx, item, tension)
    if np.any(_peak(react[..., 5]) > 0.05 * _peak(react[..., 2]) * d):
        limits.append("The twisting moment about the screw axis is not included.")
    need = d[0] * np.sqrt(_TARGET / max(reserve[0], 1e-9))
    bigger = next((s * 1e-3 for s in COARSE if s * 1e-3 >= need), np.inf)
    fixes = _fix(reserve, f"{j}.d", d[0], bigger, "a larger screw has more stress area")
    figures = {"stress": (stress[0], "MPa"), "stress area": (at[0], "mm2")}
    if tkeys:
        figures["tightening stress"] = (tight[0], "MPa")
        if tight[0] > 0.75 * strength[0]:
            fixes += _fix(
                reserve,
                f"{j}.preload",
                preload[0],
                preload[0] * 0.75 * strength[0] / tight[0],
                "tightening then reaches 75% of yield",
                "decrease",
                "N",
            )
    return Mode(
        f"{j}.screw_overload",
        j,
        "screw",
        "overload",
        "screw yields",
        reserve,
        overload_cycles(reserve),
        "von Mises on the ISO 898 tensile stress area against yield: preload with the full "
        "tightening torsion, then working tension and shear with half of it (VDI 2230)",
        figures,
        limits,
        keys + tkeys + lkeys + [f"{mat.name}.yield_strength"],
        fixes,
        _untightened(item, "screw yields"),
    )


def screw_strip(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    j = item.joint
    d, p, _, tension, preload, _, keys = _screw(ctx, item)
    length = ctx.dim(item, "length", "the engaged thread length")
    nut = ctx.material(item.materials.get("nut"), j, "nut")
    factor, lkeys, limits = _layers(ctx, j, nut)
    strength = ctx.prop(nut, "yield_strength")
    dm = d - 0.649519 * p
    capacity = np.pi * dm * length / 3 * 0.577 * strength * factor
    peak = tension.max(axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        reserve = np.where(
            preload >= capacity, capacity / preload, _ratio(capacity - preload, peak)
        )
    screw = ctx.library.get(item.materials.get("screw"))
    other = screw and screw.props.get("yield_strength")
    if other and other.nominal < nut.props["yield_strength"].nominal:
        limits.append("The screw is weaker than the nut, and its own threads are not checked.")
    limits += _sense(ctx, item, tension)
    need = length[0] * (preload[0] + _TARGET * peak[0]) / capacity[0]
    return Mode(
        f"{j}.thread_strip",
        j,
        "nut",
        "overload",
        "thread strips",
        reserve,
        overload_cycles(reserve),
        "NASA RP-1228 pull-out, pi dm L Fs/3 with Fs = 0.577 yield of the nut",
        {"load per screw": (preload[0] + peak[0], "N"), "strip load": (capacity[0], "N")},
        limits,
        keys + lkeys + [f"{j}.length", f"{nut.name}.yield_strength"],
        _fix(reserve, f"{j}.length", length[0], need, "strip load rises with engaged length"),
        _untightened(item, "thread strips"),
    )


def screw_fatigue(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    j = item.joint
    if "preload" not in item.dims:
        return _untightened(item, "screw fatigue")
    d, _, count, tension, preload, at, keys = _screw(ctx, item)
    mat = ctx.material(item.materials.get("screw"), j, "screw")
    factor, lkeys, limits = _layers(ctx, j, mat)
    fatigue = ctx.prop(mat, "fatigue_1e6") * factor
    slope = ctx.prop(mat, "fatigue_slope")
    ultimate = ctx.prop(mat, "ultimate") * factor
    kf = ctx.optional(
        item,
        "thread_factor",
        default(3.0, "", "fatigue stress factor of a thread", 2.2, 3.8),
    )
    steady = preload / at

    def fatigued(tension):
        """Reserve, life in mechanism cycles and alternating stress, for this tension."""
        # One mechanism cycle can hold many load peaks.
        per_cycle = stress_cycles((tension / at[:, None]).T, slope, ultimate, steady)
        wanted = ctx.cycles_wanted * per_cycle
        mean = (tension.max(axis=-1) + tension.min(axis=-1)) / 2 / at
        amp = (tension.max(axis=-1) - tension.min(axis=-1)) / 2 / at * kf
        # The factor acts on the alternating part only, as in Shigley's bolted joints.
        low, high = steady + mean - amp, steady + mean + amp
        _, life = goodman(low, high, fatigue, slope, ultimate, wanted)
        allowed = np.minimum(fatigue * (wanted / 1e6) ** (-1 / slope), ultimate)
        reserve = np.where(
            steady >= ultimate,
            ultimate / np.maximum(steady, 1e-9),
            _ratio(1 - steady / ultimate, amp / allowed + mean / ultimate),
        )
        life = life / per_cycle
        # A start swings from the preload out to the running tension, and the factor of the
        # thread acts on that swing as it does on any other.
        least, most = np.minimum(tension.min(axis=-1), 0), np.maximum(tension.max(axis=-1), 0)
        middle = steady + (most + least) / 2 / at
        swing = (most - least) / 2 / at * kf
        reserve, life = starts.added(
            ctx, reserve, life, middle - swing, middle + swing, fatigue, slope, ultimate, middle
        )
        return reserve, life, amp

    if item.options.get("pull"):
        reserve, life, amp = fatigued(tension)
    else:
        # Either sense may stretch the screw, so each is followed and the worse one counts.
        # The size of the force alone would hide its passage through zero in a reversal.
        fz = ctx.motion.reaction[j][..., 2] / count[:, None]
        both = [fatigued(np.maximum(sense * fz, 0)) for sense in (1, -1)]
        second = both[1][0] < both[0][0]
        reserve, life, amp = (np.where(second, b, a) for a, b in zip(*both, strict=True))
    cycles = np.where(
        reserve < 1,
        np.minimum(life, 0.999 * ctx.cycles_wanted),
        np.maximum(life, ctx.cycles_wanted),
    )
    limits += _sense(ctx, item, tension)
    need = d[0] / np.sqrt(max(reserve[0], 1e-9) / _TARGET)
    bigger = next((s * 1e-3 for s in COARSE if s * 1e-3 >= need), np.inf)
    return Mode(
        f"{j}.screw_fatigue",
        j,
        "screw",
        "fatigue",
        "screw cracks in the thread",
        reserve,
        cycles,
        "Goodman on the tensile stress area, thread factor on the alternating stress (Shigley)",
        {"alternating stress": (amp[0], "MPa"), "preload stress": (steady[0], "MPa")},
        limits,
        keys
        + lkeys
        + [f"{j}.thread_factor"]
        + [f"{mat.name}.{k}" for k in ("fatigue_1e6", "fatigue_slope", "ultimate")],
        _fix(reserve, f"{j}.d", d[0], bigger, "a larger screw lowers the stress"),
        exponent=slope,
    )


def screw_loosening(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    react = ctx.motion.reaction[item.joint][0]
    tol = max(0.01 * _peak(np.hypot(react[:, 0], react[:, 1])), 1e-6)
    if not any(react[:, i].min() < -tol and react[:, i].max() > tol for i in (0, 1)):
        return None
    reason = "the shear on the joint reverses, which can unscrew it; no formula covers this"
    needs = () if "preload" in item.dims else (f"{item.joint}.preload",)
    return NotAssessed(item.joint, "screw works loose", reason, needs)


def screw_shear_fatigue(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    j = item.joint
    force = ctx.motion.reaction[j][0, :, :3]
    swing = np.ptp(force[:, :2], axis=0).max()
    if swing <= max(0.05 * np.linalg.norm(force, axis=-1).max(), 1e-6):
        return None
    title = "screws crack from repeated sideways load"
    if "preload" not in item.dims:
        reason = (
            "without the preload the clamp cannot be shown to stop the joint slipping, and "
            "if it slips the screws carry the repeated load"
        )
        return NotAssessed(j, title, reason, (f"{j}.preload",))
    _, _, count, tension, preload, _, _ = _screw(ctx, item)
    mu = ctx.optional(
        item,
        "clamp_friction",
        default(0.2, "", "friction between the clamped faces, dry", 0.1, 0.35),
    )
    react = ctx.motion.reaction[j]
    shear = np.hypot(react[..., 0], react[..., 1]) / count[:, None]
    grip = mu[:, None] * np.maximum(preload[:, None] - tension, 0)
    if np.mean(np.any(shear > grip, axis=-1)) <= 0.05:
        return None
    reason = (
        "the joint slips, so the screws carry the repeated sideways load; this is not worked out"
    )
    return NotAssessed(j, title, reason)


def screw_bending(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    d = ctx.dim(item, "d", "the screw diameter")
    react = ctx.motion.reaction[item.joint]
    tilt = np.maximum(_peak(react[..., 3]), _peak(react[..., 4]))
    if not np.any((tilt > 0.05 * _peak(react[..., 2]) * d) & (tilt > 1e-9)):
        return None
    return NotAssessed(
        item.joint,
        "screw bending",
        "the screw is also bent by a tilting moment, which needs the bolt pattern",
        (f"{item.joint}.bolt_pattern",),
    )


class _Thread(NamedTuple):
    """The thread at one nut of a power screw. All sizes are samples, (n,)."""

    nut: str
    lead: np.ndarray
    pitch: np.ndarray
    dm: np.ndarray  # mean diameter
    core: np.ndarray  # core diameter
    keys: list[str]


def _nuts(ctx: Context, item: Interface) -> list[str]:
    """Every nut on the screw, by the joint it slides on."""
    nuts = screw_nuts(ctx.mech, item.joint)
    if not nuts:
        raise MissingInput(
            "the axial force on the screw is not known, because no sliding joint along its "
            "axis is tied to this turning one. Tie the nut's travel to it in the design "
            "(follows), or put the power screw on the nut's sliding joint",
            [f"{item.joint}.follows"],
        )
    return nuts


def _checked_here(ctx: Context, item: Interface) -> list[str]:
    """The nuts whose own threads this power screw stands for."""
    _nuts(ctx, item)
    claimed = {n for n, i in ctx.mech.interfaces.items() if i.kind == "power_screw"}
    return own_nuts(ctx.mech, item.joint, claimed)


def _thread(ctx: Context, item: Interface, nut: str) -> _Thread:
    j = item.joint
    d = ctx.dim(item, "d", "the screw diameter")
    key, value = nut_lead(ctx.mech, j, item, nut)
    if value is None:
        raise MissingInput("the lead of the screw is not given", [f"{j}.lead"])
    lead = ctx.sampler.draw(key, value)
    where = f"{j}.pitch"
    pitch = ctx.sampler.draw(where, item.dims["pitch"]) if "pitch" in item.dims else None
    problem = thread_problem(d, lead, pitch)
    if problem:
        raise MissingInput(problem, [where])
    if pitch is None:
        if key != f"{j}.lead":  # a nut with a lead of its own has a pitch of its own
            where = f"{where}.{nut}"
        single = default(lead[0], "mm", "single-start thread assumed, so pitch equals lead")
        pitch = ctx.sampler.draw(where, single)
    keys = [f"{j}.d", key, where]
    return _Thread(nut, lead, pitch, d - pitch / 2, d - CORE_PITCHES * pitch, keys)


def _force(ctx: Context, nut: str) -> np.ndarray:
    """Axial force through the thread at one nut, (n, T)."""
    found = ctx.motion.thread_force.get(nut)
    # A motion put together by hand has only the joint reactions.
    return ctx.motion.reaction[nut][..., 2] if found is None else found


def _section_force(ctx: Context, nuts: list[str]) -> np.ndarray:
    """The largest axial force that any length of the screw can carry, (n, T).

    Where the screw is held along its axis is not known. A length of it then carries at
    most all the nut forces that point one way, so two equal and opposite nuts give one
    nut's force, and two that pull the same way give both. Nuts whose joint axes cannot
    be compared are all added.
    """
    forces = [_force(ctx, n) for n in nuts]
    if len(nuts) == 1:
        return np.abs(forces[0])
    joints = [ctx.mech.joints[n] for n in nuts]
    # The signs compare only if the nuts are all at the same end of their joints.
    if len({j.parent for j in joints}) > 1 and len({j.child for j in joints}) > 1:
        return sum(np.abs(f) for f in forces)
    axes = [ctx.motion.joint_rot[n][:, :, 2] for n in nuts]
    forces = [f * np.sign((a * axes[0]).sum(axis=1)) for f, a in zip(forces, axes, strict=True)]
    one_way = sum(np.maximum(f, 0) for f in forces)
    other_way = sum(np.maximum(-f, 0) for f in forces)
    return np.maximum(one_way, other_way)


def _worst(found: list[tuple[str, Mode]]) -> Mode | None:
    """One failure for a screw with several nuts: in every sample, the worst of them."""
    if not found:
        return None
    nut, mode = min(found, key=lambda f: f[1].reserve[0])
    if len(found) == 1:
        return mode
    note = (
        f"The screw has nuts on {', '.join(n for n, _ in found)}. The reserve is that of the "
        f"worst one, and the figures are for {nut}."
    )
    return replace(
        mode,
        reserve=np.min([m.reserve for _, m in found], axis=0),
        cycles=np.min([m.cycles for _, m in found], axis=0),
        inputs=list(dict.fromkeys(k for _, m in found for k in m.inputs)),
        limits=[*mode.limits, note],
    )


def thread_pressure(ctx: Context, item: Interface):
    """Nut thread crushes."""
    ctx = ctx.at_peaks()
    j = item.joint
    nuts = _checked_here(ctx, item)
    threads = [_thread(ctx, item, n) for n in nuts]
    length = ctx.dim(item, "length", "the engaged length of the nut")
    nut = ctx.material(item.materials.get("nut"), j, "nut")
    name = "pressure_limit" if "pressure_limit" in nut.props else "yield_strength"
    limit = ctx.prop(nut, name)
    found = []
    for t in threads:
        pressure = _peak(_force(ctx, t.nut)) / (np.pi * t.dm * length / 2)
        reserve = _ratio(limit, pressure)
        mode = Mode(
            f"{j}.thread_pressure",
            j,
            "nut",
            "overload",
            "nut thread crushes",
            reserve,
            overload_cycles(reserve),
            f"mean flank pressure 2F/(pi dm L), thread depth half the pitch, against {name}",
            {"pressure": (pressure[0], "MPa")},
            ["The load is taken as shared evenly by all turns; the first turn carries more."],
            t.keys + [f"{j}.length", f"{nut.name}.{name}"],
            _fix(
                reserve,
                f"{j}.length",
                length[0],
                length[0] * _TARGET / max(reserve[0], 1e-9),
                "pressure falls with engaged length",
            ),
        )
        found.append((t.nut, mode))
    return _worst(found)


def thread_wear(ctx: Context, item: Interface):
    """Nut thread wears out."""
    j = item.joint
    nuts = _checked_here(ctx, item)
    threads = [_thread(ctx, item, n) for n in nuts]
    length = ctx.dim(item, "length", "the engaged length of the nut")
    screw = ctx.material(item.materials.get("screw"), j, "screw")
    nut = ctx.material(item.materials.get("nut"), j, "nut")
    k, rate = ctx.wear_rate(item, screw.name, nut.name)
    finest = min(t.pitch[0] for t in threads)  # the smallest tooth of any nut
    allow = ctx.optional(
        item,
        "wear_limit",
        default(
            finest / 8,
            "mm",
            "nut worn out when a quarter of the thread tooth is gone",
            finest / 16,
            finest / 4,
        ),
    )
    found = []
    for t in threads:
        force = np.abs(_force(ctx, t.nut))
        # The screw may sit on the sliding joint of the pair, where only the travel is seen.
        travelled = np.abs(ctx.motion.slip[t.nut]) * 2 * np.pi / t.lead[:, None]
        spin = np.maximum(np.abs(ctx.motion.spin[j]), travelled)
        turned = spin * ctx.motion.period / len(ctx.motion.time)  # rad
        helix = np.cos(np.arctan(t.lead / (np.pi * t.dm)))
        work = (force * turned).sum(axis=-1) * t.dm / 2 / helix  # N m per cycle
        depth = k * work / (np.pi * t.dm * length / 2)  # m per cycle
        cycles = _ratio(allow, depth)
        reserve = cycles / ctx.cycles_wanted
        mode = Mode(
            f"{j}.thread_wear",
            j,
            "nut",
            "wear",
            "nut thread wears out",
            reserve,
            cycles,
            "Archard wear on the mean flank pressure and helix sliding distance",
            {"depth per cycle": (depth[0], "um"), "wear limit": (allow[0], "mm")},
            ["All the wear is put on the nut, and wear rates from tables can be wrong tenfold."],
            t.keys + [f"{j}.length", rate, f"{j}.wear_limit"],
            _fix(
                reserve,
                f"{j}.length",
                length[0],
                length[0] * _TARGET / max(reserve[0], 1e-9),
                "wear depth falls with engaged length",
            ),
        )
        found.append((t.nut, mode))
    return _worst(found)


def screw_buckling(ctx: Context, item: Interface):
    """Screw buckles."""
    ctx = ctx.at_peaks()
    j = item.joint
    if "free_length" not in item.dims:
        reason = "the unsupported length of the screw is not given"
        return NotAssessed(j, "screw buckles", reason, (f"{j}.free_length",))
    nuts = _nuts(ctx, item)
    threads = [_thread(ctx, item, n) for n in nuts]
    d = ctx.dim(item, "d", "the screw diameter")
    free = ctx.dim(item, "free_length", "the unsupported length")
    k = ctx.optional(item, "end_factor", default(1.0, "", "both screw ends pinned"))
    mat = ctx.material(item.materials.get("screw"), j, "screw")
    e = ctx.prop(mat, "E")
    sy = ctx.prop(mat, "yield_strength")
    core = np.min([t.core for t in threads], axis=0)
    slender = k * free / (core / 4)
    euler = np.pi**2 * e / slender**2
    johnson = sy - (sy * slender / (2 * np.pi)) ** 2 / e
    critical = np.where(slender >= np.sqrt(2 * np.pi**2 * e / sy), euler, johnson)
    load = _peak(_section_force(ctx, nuts))
    reserve = _ratio(critical * np.pi / 4 * core**2, load)
    return Mode(
        f"{j}.screw_buckling",
        j,
        "screw",
        "overload",
        "screw buckles",
        reserve,
        overload_cycles(reserve),
        "Euler or Johnson column on the core diameter",
        {"critical stress": (critical[0], "MPa")},
        ["The whole axial load is treated as compression, whichever way it acts."],
        list(dict.fromkeys(k for t in threads for k in t.keys))
        + [f"{j}.free_length", f"{j}.end_factor", f"{mat.name}.E"]
        + [f"{mat.name}.yield_strength"],
        _fix(
            reserve,
            f"{j}.d",
            d[0],
            d[0] * (_TARGET / max(reserve[0], 1e-9)) ** 0.25,
            "a thicker screw is stiffer",
        ),
    )


def screw_core(ctx: Context, item: Interface):
    """Screw yields in its core."""
    ctx = ctx.at_peaks()
    j = item.joint
    nuts = _nuts(ctx, item)
    threads = [_thread(ctx, item, n) for n in nuts]
    d = ctx.dim(item, "d", "the screw diameter")
    screw = ctx.material(item.materials.get("screw"), j, "screw")
    nut = ctx.material(item.materials.get("nut"), j, "nut")
    mu, friction = ctx.friction(item, screw.name, nut.name)
    sy = ctx.prop(screw, "yield_strength")
    core = np.min([t.core for t in threads], axis=0)
    flank = mu / _COS_FLANK
    # Between the drive and the first nut the screw carries the torque of all of them.
    torque = 0.0
    for t in threads:
        load = np.abs(_force(ctx, t.nut))
        room = np.pi * t.dm - flank * t.lead
        # A thread this steep and rough cannot be turned at all.
        with np.errstate(divide="ignore", invalid="ignore"):
            arm = t.dm / 2 * (t.lead + np.pi * flank * t.dm) / room
            torque = torque + np.where((room > 0)[:, None], load * arm[:, None], np.inf)
    sigma = _section_force(ctx, nuts) / (np.pi / 4 * core**2)[:, None]
    tau = 16 * torque / (np.pi * core**3)[:, None]
    stress = np.hypot(sigma, np.sqrt(3) * tau).max(axis=-1)
    reserve = _ratio(sy, stress)
    return Mode(
        f"{j}.screw_core",
        j,
        "screw",
        "overload",
        "screw yields in its core",
        reserve,
        overload_cycles(reserve),
        "von Mises of compression and raising torque on the core diameter (Shigley ch.8)",
        {"stress": (stress[0], "MPa"), "torque": (torque[0].max(), "N m")},
        ["Collar friction is not counted in the torque."],
        list(dict.fromkeys(k for t in threads for k in t.keys))
        + [friction, f"{screw.name}.yield_strength"],
        _fix(
            reserve,
            f"{j}.d",
            d[0],
            d[0] * np.sqrt(_TARGET / max(reserve[0], 1e-9)),
            "a thicker screw has a larger core",
        ),
    )


def screw_backdrive(ctx: Context, item: Interface):
    """Screw is driven back by the load."""
    ctx = ctx.at_peaks()
    j = item.joint
    wanted = item.options.get("must_hold")
    if wanted not in ("yes", None):
        return None
    # A thread with no force in it, such as one beside the actuator, has nothing to hold.
    loaded = [n for n in _checked_here(ctx, item) if _peak(_force(ctx, n)[0]) > 1e-6]
    if not loaded:
        return None
    try:
        threads = [_thread(ctx, item, n) for n in loaded]
        screw = ctx.material(item.materials.get("screw"), j, "screw")
        nut = ctx.material(item.materials.get("nut"), j, "nut")
        mu, friction = ctx.friction(item, screw.name, nut.name)
    except MissingInput:
        if wanted is None:
            return None  # nobody asked for it to hold
        raise
    if wanted is None:
        if all(mu[0] / _COS_FLANK >= t.lead[0] / (np.pi * t.dm[0]) for t in threads):
            return None
        note = (
            f"The load can drive {plain(j)} backwards once the motor is off, as its thread does "
            "not hold it."
        )
        return NotAssessed(
            j,
            "whether the screw has to hold with the motor off",
            'the thread does not hold the load. Give must_hold = "yes" if it has to',
            (f"{j}.must_hold",),
            works=True,
            minor=True,
            note=note,
        )
    one_lead = len({float(t.lead[0]) for t in threads}) == 1
    found = []
    for t in threads:
        lead, dm = t.lead, t.dm
        reserve = mu / _COS_FLANK / (lead / (np.pi * dm))
        fix = _fix(
            reserve,
            f"{j}.lead",
            lead[0],
            lead[0] * reserve[0] / _TARGET,
            "a finer lead holds better",
            "decrease",
        )
        mode = Mode(
            f"{j}.drives_back",
            j,
            "screw",
            "works",
            "screw is driven back by the load",
            reserve,
            overload_cycles(reserve),
            "self-locking when mu/cos(15 deg) exceeds lead/(pi dm); thread friction only",
            {
                "thread friction": (mu[0] / _COS_FLANK, ""),
                "lead slope": (lead[0] / np.pi / dm[0], ""),
            },
            [
                "Collar friction is not counted, and vibration can turn a screw that holds at "
                "rest. The reserve is a ratio of friction, not of load."
            ],
            t.keys + [friction],
            # One new lead in the load case cannot stand for two different threads.
            fix if one_lead else [],
        )
        mode.say = _held(plain(j), reserve[0])
        found.append((t.nut, mode))
    return _worst(found)


def _held(joint: str, reserve: float) -> str:
    if reserve < 1:
        return f"the load can drive {joint} backwards, as its thread does not hold it"
    return f"friction in the thread holds {joint} against the load"


def _press(ctx: Context, item: Interface):
    """Interface pressure as assembled (Shigley eq 7-39, solid shaft)."""
    j = item.joint
    d = ctx.dim(item, "d", "the fit diameter")
    od = ctx.dim(item, "hub_od", "the outside diameter of the hub")
    delta = ctx.dim(item, "interference", "the interference")
    if np.any(od <= d):
        raise MissingInput("the hub is not larger than the shaft", [f"{j}.hub_od"])
    shaft = ctx.material(item.materials.get("shaft"), j, "shaft")
    hub = ctx.material(item.materials.get("hub"), j, "hub")
    spread = (od**2 + d**2) / (od**2 - d**2)
    compliance = (spread + ctx.prop(hub, "nu")) / ctx.prop(hub, "E")
    compliance += (1 - ctx.prop(shaft, "nu")) / ctx.prop(shaft, "E")
    pressure = delta / (d * compliance)
    keys = [f"{j}.d", f"{j}.hub_od", f"{j}.interference"]
    keys += [f"{m.name}.{k}" for m in (shaft, hub) for k in ("E", "nu")]
    return d, od, delta, spread, pressure, shaft, hub, list(dict.fromkeys(keys))


def _roughness(ctx: Context, item: Interface, side: str, material) -> np.ndarray:
    """Roughness depth Rz of one side of a press fit, assumed where it is not given."""
    if material.kind == "polymer":
        why = "roughness depth Rz taken for a printed surface, not measured"
        value = default(40e-6, "um", why, 20e-6, 100e-6)
    else:
        why = "roughness depth Rz taken for a turned or ground metal surface"
        value = default(6.3e-6, "um", why, 1.6e-6, 16e-6)
    return ctx.optional(item, f"roughness_{side}", value)


def press_slip(ctx: Context, item: Interface):
    ctx = ctx.at_peaks()
    j = item.joint
    d, _, delta, _, pressure, shaft, hub, keys = _press(ctx, item)
    length = ctx.dim(item, "length", "the length of the fit")
    mu, friction = ctx.friction(item, shaft.name, hub.name)
    limits = ["Radial and tilting loads, which can also work the fit loose, are not included."]
    # DIN 7190: pressing flattens the peaks of the roughness, and that much is lost.
    loss = 0.8 * (_roughness(ctx, item, "shaft", shaft) + _roughness(ctx, item, "hub", hub))
    left = np.maximum(delta - loss, 0)
    pressure = pressure * np.divide(left, delta, out=np.zeros_like(left), where=delta > 0)
    keys += [f"{j}.roughness_shaft", f"{j}.roughness_hub"]
    said = f"{loss[0] * 1e6:.3g} um of the {delta[0] * 1e6:.3g} um of interference"
    if left[0] > 0:
        limits.append(f"Flattening the roughness takes {said}; the grip is worked out on the rest.")
    else:
        limits.append(
            f"Flattening the roughness takes all of the interference ({loss[0] * 1e6:.3g} um "
            f"against {delta[0] * 1e6:.3g} um): there is no grip."
        )
    if hub.kind == "polymer":
        relax = ctx.optional(
            item,
            "relaxation",
            default(0.5, "", "share of the press-fit pressure left in a plastic hub", 0.25, 0.8),
        )
        pressure = pressure * relax
        keys.append(f"{j}.relaxation")
        if shaft.kind == "metal":
            # Typical handbook thermal expansion, per K: plastics 100e-6, steel 12e-6.
            growth = (100e-6 - 12e-6) * d[0] * 30
            lost = "all" if growth >= delta[0] else f"{100 * growth / delta[0]:.0f}%"
            limits.append(
                f"Warming by 30 K would take away {lost} of the interference, because the "
                "plastic hub expands more than the metal shaft."
            )
    elif shaft.kind == "polymer":
        limits.append("Creep of the plastic shaft, which loosens the fit, is not included.")
    react = ctx.motion.reaction[j]
    demand = np.hypot(2 * react[..., 5] / d[:, None], react[..., 2]).max(axis=-1)
    capacity = mu * pressure * np.pi * d * length
    reserve = np.where(pressure > 0, _ratio(capacity, demand), 0.0)
    if pressure[0] > 0:
        to = length[0] * _TARGET / max(reserve[0], 1e-9)
        fixes = _fix(reserve, f"{j}.length", length[0], to, "grip rises with length")
    else:
        why = "the roughness takes all of the present interference"
        fixes = _fix(reserve, f"{j}.interference", delta[0], 2 * loss[0], why)
    return Mode(
        f"{j}.press_slip",
        j,
        "hub",
        "function",
        "press fit slips",
        reserve,
        overload_cycles(reserve),
        "Lame pressure, grip mu p pi d L against torque and axial force together (Shigley ch.7)",
        {"pressure": (pressure[0], "MPa"), "grip": (capacity[0], "N")},
        limits,
        keys + [f"{j}.length", friction],
        fixes,
    )


def press_shaft(ctx: Context, item: Interface):
    j = item.joint
    d, _, delta, _, pressure, shaft, _, keys = _press(ctx, item)
    # A solid shaft is squeezed by p from all sides, so its von Mises stress is p too. Nothing
    # is in tension, so a printed one needs no factor for strength across its layers.
    reserve = _ratio(ctx.prop(shaft, "yield_strength"), pressure)
    limits = [
        "The shaft is taken as solid. Once it yields, the pressure and so the grip are less than "
        "worked out."
    ]
    return Mode(
        f"{j}.shaft_yield",
        j,
        "shaft",
        "overload",
        "shaft yields under the fit",
        reserve,
        overload_cycles(reserve),
        "Lame pressure on a solid shaft, von Mises against yield",
        {"pressure": (pressure[0], "MPa")},
        limits,
        keys + [f"{shaft.name}.yield_strength"],
        _fix(
            reserve,
            f"{j}.interference",
            delta[0],
            delta[0] * reserve[0] / _TARGET,
            "less interference squeezes the shaft less",
            "decrease",
        ),
    )


def press_split(ctx: Context, item: Interface):
    j = item.joint
    d, _, delta, spread, pressure, _, hub, keys = _press(ctx, item)
    factor, lkeys, limits = _layers(ctx, j, hub)
    hoop = pressure * spread
    stress = np.sqrt(hoop**2 + hoop * pressure + pressure**2)  # radial stress is -pressure
    reserve = _ratio(ctx.prop(hub, "yield_strength") * factor, stress)
    limits.append(
        "This happens as the parts are pressed together, so the reserve is on the fit's own "
        "stress and does not change with the working load."
    )
    return Mode(
        f"{j}.hub_split",
        j,
        "hub",
        "overload",
        "hub splits",
        reserve,
        overload_cycles(reserve),
        "Lame hoop and radial stress at the bore, von Mises against yield",
        {"hoop stress": (hoop[0], "MPa"), "bore stress": (stress[0], "MPa")},
        limits,
        keys + lkeys + [f"{hub.name}.yield_strength"],
        _fix(
            reserve,
            f"{j}.interference",
            delta[0],
            delta[0] * reserve[0] / _TARGET,
            "less interference stresses the hub less",
            "decrease",
        ),
    )


SCREW = [
    screw_overload,
    screw_strip,
    screw_fatigue,
    screw_loosening,
    screw_shear_fatigue,
    screw_bending,
]
POWER_SCREW = [thread_pressure, thread_wear, screw_buckling, screw_backdrive, screw_core]
PRESS_FIT = [press_slip, press_split, press_shaft]
