"""The working behind a result: inputs, formulas, numbers and the answer.

A working is a second way of writing the same sum. The loads and everything else that hides
a sum over the cycle come from the functions that the checks themselves use; the formulas
are then evaluated here, with the values that are printed beside them. A working whose
last line is not the check's own reserve to 0.5% is left out, so the page cannot tell
another story than the program.

Values are SI throughout. Each is printed with its unit, so the sum can be redone by hand.
"""

from __future__ import annotations

import ast
import math
from dataclasses import replace

import numpy as np

from . import names, report
from .checks import base, bearing, contact, fastener, gear, member, motor, pin
from .checks.base import Context
from .results import Mode, first_peak

CLOSE = 0.005  # how near the last line has to be to the reserve
_DOC = "https://github.com/fmdcmota/BeachMark3D/blob/main/docs/CHECKS.md"

_SCALE = {
    "": 1.0,
    "mm": 1e-3,
    "µm": 1e-6,
    "mm²": 1e-6,
    "mm³": 1e-9,
    "MPa": 1e6,
    "MPa·m/s": 1e6,
    "N": 1.0,
    "N·m": 1.0,
    "W": 1.0,
    "K": 1.0,
    "K/W": 1.0,
    "W/(m·K)": 1.0,
    "W/(m²·K)": 1.0,
    "m/s": 1.0,
    "mm/s": 1e-3,
    "s": 1.0,
    "h": 3600.0,
    "mm³/(N·m)": 1e-9,
    "°": math.pi / 180,
    "rad/s": 1.0,
    "rpm": math.pi / 30,
    "°C": 1.0,
}


# The formulas. Only what is listed here can be worked out: no names but the symbols of the
# working and pi, and none of Python beyond arithmetic.

_FUNCTIONS = {
    "ln": math.log,
    "sqrt": math.sqrt,
    "exp": math.exp,
    "cos": math.cos,
    "sin": math.sin,
    "atan": math.atan,
    "max": max,
    "min": min,
    "abs": abs,
}
_OPS = {
    ast.Add: (1, lambda a, b: a + b, " + "),
    ast.Sub: (1, lambda a, b: a - b, " − "),
    ast.Mult: (2, lambda a, b: a * b, " × "),
    ast.Div: (2, lambda a, b: a / b, " / "),
    ast.Pow: (3, lambda a, b: a**b, "^"),
}


def evaluate(formula: str, values: dict[str, float]) -> float:
    """The value of `formula` with these symbols. Anything but arithmetic is refused."""

    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name):
            return math.pi if node.id == "π" else values[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)][1](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id in _FUNCTIONS:
                return _FUNCTIONS[node.func.id](*map(walk, node.args))
        raise ValueError(f"not arithmetic: {ast.dump(node)[:60]}")

    return float(walk(ast.parse(formula, mode="eval").body))


_POWERS = {2: "²", 3: "³", 4: "⁴"}


def written(formula: str, words: dict[str, str]) -> str:
    """The formula as a person writes it, each symbol replaced by `words[symbol]`."""

    def walk(node, above=0):
        if isinstance(node, ast.Constant):
            return f"{node.value:g}"
        if isinstance(node, ast.Name):
            text = words.get(node.id, node.id)
            return f"({text})" if above > 3 and " " in text else text
        if isinstance(node, ast.UnaryOp):
            return f"−{walk(node.operand, 3)}"
        if isinstance(node, ast.Call):
            inside = ", ".join(walk(a) for a in node.args)
            return f"|{inside}|" if node.func.id == "abs" else f"{node.func.id}({inside})"
        level, _, sign = _OPS[type(node.op)]
        if isinstance(node.op, ast.Pow):
            power = node.right.value if isinstance(node.right, ast.Constant) else None
            tail = _POWERS.get(power) or f"^{walk(node.right, 4)}"
            return walk(node.left, 4) + tail
        right = walk(node.right, level + isinstance(node.op, (ast.Sub, ast.Div)))
        text = walk(node.left, level) + sign + right
        return f"({text})" if level < above else text

    return walk(ast.parse(formula, mode="eval").body)


def _number(x: float) -> str:
    """Four figures, so that the sum can be checked by hand to three."""
    if x == 0:
        return "0"
    if not 1e-3 <= abs(x) < 1e7:
        mantissa, power = f"{x:.3e}".split("e")
        return f"{mantissa.rstrip('0').rstrip('.')}e{int(power)}"
    x = float(f"{x:.4g}")
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.4g}"


def _said(value: float, unit: str) -> str:
    if unit == "°C":
        return f"{_number(value - 273.15)} °C"
    text = _number(value / _SCALE[unit])
    return f"{text}{'' if unit == '°' else ' '}{unit}".rstrip()


class _Sheet:
    """One working as it is written down."""

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.values: dict[str, float] = {}
        self.units: dict[str, str] = {}
        self.inputs: list[dict] = []
        self.steps: list[dict] = []
        self.last = ""

    def _keep(self, symbol: str, value: float, unit: str) -> None:
        assert symbol not in self.values, symbol
        self.values[symbol], self.units[symbol] = float(value), unit

    def given(self, symbol: str, words: str, key: str, unit: str = "") -> str:
        """An input that was typed, drawn, taken from a table or assumed."""
        record = self.ctx.sampler.records[key]
        value = float(record.samples[0])
        self._keep(symbol, value, unit)
        told = report._input(key, record.value)
        source = told["from"] + (f", {told['note']}" if told["note"] else "")
        spread = ""
        low, high = record.value.low, record.value.high
        if low is not None or high is not None:
            low = record.value.nominal if low is None else low
            high = record.value.nominal if high is None else high
            spread = f"{_said(low, unit)} to {_said(high, unit)}"
        self.inputs.append(
            {
                "symbol": symbol,
                "words": words,
                "key": key,
                "name": names.of_input(key),
                "value": _said(value, unit),
                "range": spread,
                "from": source,
                "assumed": record.value.assumed,
            }
        )
        return symbol

    def found(self, symbol: str, words: str, value: float, unit: str = "", how="from the solver"):
        """A figure that no short formula gives: a sum or a peak over the cycle."""
        self._keep(symbol, value, unit)
        self.steps.append(
            {
                "symbol": symbol,
                "words": f"{words}, {how}" if how else words,
                "formula": "",
                "unit": unit,
                "value": float(value),
                "symbols": "",
                "numbers": "",
                "result": _said(value, unit),
            }
        )
        return symbol

    def step(self, symbol: str, words: str, formula: str, unit: str = "") -> str:
        value = evaluate(formula, self.values)
        shown = {name: _said(v, self.units[name]) for name, v in self.values.items()}
        self._keep(symbol, value, unit)
        self.steps.append(
            {
                "symbol": symbol,
                "words": words,
                "formula": formula,
                "unit": unit,
                "value": value,
                "symbols": written(formula, {}),
                "numbers": written(formula, shown),
                "result": _said(value, unit),
            }
        )
        self.last = symbol
        return symbol

    def reserve(self, formula: str) -> str:
        return self.step("n", "reserve", formula)


# Shared pieces.


def _heat(s: _Sheet, share: str) -> None:
    """Reserve against a temperature, or a rating, that is reached only after warming up."""
    duty = s.ctx.mech.duty
    s.found("t", "wanted life", duty.life.nominal, "h", "as given")
    s.found("τ", "time constant of the warm-up", base.WARM_UP / 3, "s", "assumed")
    if duty.rests_for:
        s.found(
            "f", "highest point of runs and rests", base.highest(duty, base.WARM_UP / 3), "", ""
        )
        s.reserve(f"{share} / f")
    else:
        s.reserve(f"{share} / (1 - exp(-t / τ))")


def _pin_sizes(s: _Sheet, ctx: Context, item):
    d, length, (top, low) = pin._pin(ctx, item)
    s.given("d", "pin diameter", f"{item.joint}.d", "mm")
    s.given("L", "length of the bearing", f"{item.joint}.length", "mm")
    return d, length, top, low


def _weakest(s: _Sheet, ctx: Context, keys: list[str], materials, symbol="p_a") -> str:
    """The lowest of the pressure limits and yield strengths that count."""
    found = []
    for i, key in enumerate(k for k in keys if k.rsplit(".", 1)[0] in materials):
        what = "pressure limit" if key.endswith("pressure_limit") else "yield strength"
        found.append(s.given(f"S_{i + 1}", f"{what} of {key.rsplit('.', 1)[0]}", key, "MPa"))
    if len(found) == 1:
        return found[0]
    return s.step(symbol, "allowed pressure, the lowest", f"min({', '.join(found)})", "MPa")


def _bush_pressure(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    d, length, top, low = _pin_sizes(s, ctx, item)
    edges = pin._edge(top, low)
    norms = [np.linalg.norm(w, axis=-1)[0] for w in edges]
    end = int(np.argmax([n.max() for n in norms]))
    step = first_peak(norms[end])
    a, b = top[0, step], low[0, step]
    total, couple = a + b, (a - b) * (1 if end == 0 else -1)
    s.found("F", "radial force at its peak", np.linalg.norm(total), "N")
    s.found("M", "tilting moment then", np.linalg.norm(couple) * length[0] / 2, "N·m")
    if abs(float(total @ couple)) < 0.999999 * np.linalg.norm(total) * np.linalg.norm(couple):
        s.found("w", "force and tilt added at the worse end", norms[end][step], "N")
        s.step("p", "edge pressure", "w / (d * L)", "MPa")
    else:
        s.step("p", "edge pressure", "F / (d * L) + 6 * M / (d * L**2)", "MPa")
    pin_, bush = pin._materials(ctx, item, "pin", "bush")
    allowed = _weakest(s, ctx, mode.inputs, (pin_.name, bush.name))
    s.reserve(f"{allowed} / p")
    return "Is the face of the bush, or of the pin in it, crushed by the load?"


def _pin_shear(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    _, _, top, low = _pin_sizes(s, ctx, item)
    force = np.linalg.norm(pin._equivalent(top, low), axis=-1)[0]
    s.found("F", "force on the pin at its peak (twice the larger end force)", force.max(), "N")
    double = item.options.get("support") == "double"
    s.step("V", "shear at one section", "F / 2" if double else "F", "N")
    s.step("τ", "peak shear stress of a round bar", "4 * V / (3 * π * d**2 / 4)", "MPa")
    (pin_,) = pin._materials(ctx, item, "pin")
    s.given("S_y", "yield strength of the pin", f"{pin_.name}.yield_strength", "MPa")
    s.reserve("0.577 * S_y / τ")
    return "Does the pin shear off?"


def _pin_bending(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    _, _, top, low = _pin_sizes(s, ctx, item)
    force = np.linalg.norm(pin._equivalent(top, low), axis=-1)[0]
    s.found("F", "force on the pin at its peak (twice the larger end force)", force.max(), "N")
    j = item.joint
    s.given("g", "gap between bush and support", f"{j}.gap", "mm")
    if item.options.get("support") == "double":
        s.given("s", "length of pin held on each side", f"{j}.side", "mm")
        s.step("M", "bending moment, held at both ends", "F / 2 * (s / 2 + g + L / 4)", "N·m")
    else:
        s.step("M", "bending moment, held at one end", "F * (L / 2 + g)", "N·m")
    s.step("σ", "bending stress", "32 * M / (π * d**3)", "MPa")
    (pin_,) = pin._materials(ctx, item, "pin")
    s.given("S_y", "yield strength of the pin", f"{pin_.name}.yield_strength", "MPa")
    s.reserve("S_y / σ")
    return "Does the pin bend for good?"


def _goodman(s, amp: float, mean: float, count: float, keys: str, where: str, factor: float = 1.0):
    """The Goodman rule on a Basquin line, for the stress at the worst point.

    `keys` is the material. `factor` multiplies both strengths, as layers and surface do.
    """
    s.found("σ_a", f"alternating stress {where}", amp, "MPa")
    s.found("σ_m", "mean stress there", mean, "MPa")
    s.found("c", "stress cycles in one cycle of the machine there", count, "", "counted")
    s.found("N", "cycles of the machine in the wanted life", s.ctx.cycles_wanted, "", "")
    s.given("S_f", "fatigue strength at a million cycles", f"{keys}.fatigue_1e6", "MPa")
    s.given("m", "slope of the fatigue line", f"{keys}.fatigue_slope")
    s.given("S_u", "ultimate strength", f"{keys}.ultimate", "MPa")
    s.found("N_6", "a million cycles", 1e6, "", "")


def _pin_fatigue(s, ctx, mode, item):
    d, length, (top, low) = pin._pin(ctx.at_peaks(), item)
    fixed = pin._side(ctx, item)[0]
    (pin_,) = pin._materials(ctx, item, "pin")
    arm = pin._bending(ctx, item, length)[0]
    force = pin._seen_from(ctx, item.joint, fixed, pin._equivalent(top, low), ctx.motion.beside)
    points = pin.ROUND[::2]
    along = force @ np.stack([np.cos(points), np.sin(points)])
    scale = (32 * arm / (np.pi * d**3))[:, None]
    turns = max(1.0, np.abs(ctx.motion.spin[item.joint]).mean() * ctx.motion.period / (2 * np.pi))
    strength = [ctx.prop(pin_, n)[:, None] for n in ("fatigue_1e6", "fatigue_slope", "ultimate")]
    swings = base.stress_cycles(np.moveaxis(along * scale[:, None], 1, 0), *strength[1:])
    count = np.maximum(swings, turns)
    lo, hi = along.min(axis=1) * scale, along.max(axis=1) * scale
    each = base.goodman(lo, hi, *strength, ctx.cycles_wanted * count)[0][0]
    at = int(np.argmin(each))
    s.given("d", "pin diameter", f"{item.joint}.d", "mm")
    _goodman(
        s,
        max(abs(hi[0, at] - lo[0, at]) / 2, 1e-9),
        max((hi[0, at] + lo[0, at]) / 2, 0.0),
        count[0, at],
        pin_.name,
        "at the worst of 36 points round the pin",
    )
    s.step("S", "allowed alternating stress", "min(S_f * (N * c / N_6)**(-1 / m), S_u)", "MPa")
    s.reserve("1 / (σ_a / S + σ_m / S_u)")
    return "Does the pin crack from being bent again and again?"


def _wear(s, ctx, mode, item):
    worn_name = "bush" if mode.id.endswith(".bush_wear") else "pin"
    pin_, bush = pin._materials(ctx, item, "pin", "bush")
    d, length, top, low = _pin_sizes(s, ctx, item)
    fixed, bush_side, _ = pin._side(ctx, item)
    side = bush_side if worn_name == "bush" else fixed
    k, rate = ctx.wear_rate(item, pin_.name, bush.name)
    force = pin._seen_from(ctx, item.joint, side, pin._equivalent(top, low))
    speed = pin._rubbing(ctx, item.joint, d, top, low)[1]
    dt = ctx.motion.period / speed.shape[1]
    pressed = np.maximum(force @ np.stack([np.cos(pin.ROUND), np.sin(pin.ROUND)]), 0)
    worn = (np.einsum("ntp,nt->np", pressed, speed) * dt).max(axis=1)
    s.given("k", "wear rate", rate, "mm³/(N·m)")
    s.found("W", "pressing times rubbing over a cycle at the worst spot", worn[0], "N·m")
    s.step("h", "depth worn in one cycle", "k * 4 * W / (π * d * L)", "µm")
    s.given("h_a", "depth at which it counts as worn out", f"{item.joint}.wear_limit", "mm")
    s.step("N_w", "cycles until it is worn out", "h_a / h")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    s.reserve("N_w / N")
    return f"Does the {worn_name} wear too deep within the wanted life?"


def _temperature(s, ctx, item, power_mean: float) -> None:
    """From the resistance R to the reserve, for friction heat that leaves through R."""
    s.step("ΔT", "temperature rise", "P * R", "K")
    ambient = s.given("T_air", "temperature of the air", "duty.ambient", "°C")
    hot = []
    for key in [k for k in s.mode.inputs if k.endswith(".max_temp")]:
        name = key.rsplit(".", 1)[0]
        symbol = f"T_{len(hot) + 1}"
        hot.append(s.given(symbol, f"highest service temperature of {name}", key, "°C"))
    low = f"min({', '.join(hot)})" if len(hot) > 1 else hot[0]
    s.step("ΔT_a", "rise that is allowed", f"max({low} - {ambient}, 0)", "K")
    s.step("share", "share of the final rise that is allowed", "ΔT_a / ΔT")
    _heat(s, "share")


def _overheating_pin(s, ctx, mode, item):
    d, length, top, low = _pin_sizes(s, ctx, item)
    fixed, bush_side, _ = pin._side(ctx, item)
    pin_, bush = pin._materials(ctx, item, "pin", "bush")
    mu, friction = ctx.friction(item, pin_.name, bush.name)
    force, speed, share = pin._rubbing(ctx, item.joint, d, top, low)
    power = mu[:, None] * (force / np.sqrt(1 + (mu[:, None] * share) ** 2) * speed)
    s.given("μ", "friction coefficient", friction)
    s.found(
        "P",
        "friction heat, at its highest in a repeating cycle",
        base.peak_rise(power, ctx.motion.period)[0],
        "W",
        "from the solver",
    )
    j = item.joint
    s.given("h", "cooling to the air", f"{j}.h", "W/(m²·K)")
    s.given("k_b", f"conductivity of {bush.name}", f"{bush.name}.conductivity", "W/(m·K)")
    metal = pin_.kind == "metal"
    s.step(
        "A_b", "area that cools the bush", f"3 * π * d * L + {2 if metal else 4} * π * d**2", "mm²"
    )
    s.step(
        "R_b",
        "resistance of the path through the bush",
        "ln(3) / (2 * π * k_b * L) + 1 / (h * A_b)",
        "K/W",
    )
    if not metal:
        s.step("R", "resistance to heat leaving", "R_b", "K/W")
    else:
        holder = pin._holder(ctx, item, fixed, bush)[0]
        double = item.options.get("support") == "double"
        s.given("s", "length of pin held on a side", f"{j}.side", "mm")
        s.step("H", "length of pin held", "2 * s" if double else "s", "mm")
        key = f"{holder.name}.conductivity"
        k_held = "k_b" if holder.name == bush.name else "k_h"
        if k_held == "k_h":
            s.given("k_h", f"conductivity of {holder.name}", key, "W/(m·K)")
        s.step("A_p", "area that cools the pin's holder", "3 * π * d * H + 2 * π * d**2", "mm²")
        s.step(
            "R_p",
            "resistance of the path through the pin",
            f"ln(3) / (2 * π * {k_held} * H) + 1 / (h * A_p)",
            "K/W",
        )
        s.step("R", "resistance of both paths together", "1 / (1 / R_b + 1 / R_p)", "K/W")
    _temperature(s, ctx, item, 0)
    return "Does the joint get too hot?"


def _slider_sizes(s, ctx, item):
    width, length, (top, low) = pin._slider(ctx, item)
    s.given("w", "width of the sliding faces", f"{item.joint}.width", "mm")
    s.given("L", "length guided", f"{item.joint}.length", "mm")
    return width, length, top, low


def _overheating_slider(s, ctx, mode, item):
    _, _, top, low = _slider_sizes(s, ctx, item)
    runner, rail = pin._materials(ctx, item, "runner", "rail")
    mu, friction = ctx.friction(item, rail.name, runner.name)
    normal = np.linalg.norm(top, axis=-1) + np.linalg.norm(low, axis=-1)
    power = mu[:, None] * (normal * np.abs(ctx.motion.slip[item.joint]))
    s.given("μ", "friction coefficient", friction)
    s.found(
        "P",
        "friction heat, at its highest in a repeating cycle",
        base.peak_rise(power, ctx.motion.period)[0],
        "W",
        "from the solver",
    )
    s.given("h", "cooling to the air", f"{item.joint}.h", "W/(m²·K)")
    s.given("k", f"conductivity of {runner.name}", f"{runner.name}.conductivity", "W/(m·K)")
    s.step("A", "area that cools", "8 * w * L + 6 * w**2", "mm²")
    s.step("R", "resistance to heat leaving", "1 / (12 * k * L) + 1 / (h * A)", "K/W")
    _temperature(s, ctx, item, 0)
    return "Does the slide get too hot?"


def _slider_pressure(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    _, length, top, low = _slider_sizes(s, ctx, item)
    ends = pin._edge(top, low)
    found = np.max([np.abs(w) for w in ends], axis=0)[0]
    step, face = np.unravel_index(int(np.argmax(found)), found.shape)
    total = abs(top[0, step, face] + low[0, step, face])
    moment = abs(top[0, step, face] - low[0, step, face]) * length[0] / 2
    s.found("F", "force on the worse face", total, "N")
    s.found("M", "tilting moment on it then", moment, "N·m")
    s.step("p", "edge pressure", "F / (w * L) + 6 * M / (w * L**2)", "MPa")
    runner, rail = pin._materials(ctx, item, "runner", "rail")
    allowed = _weakest(s, ctx, mode.inputs, (runner.name, rail.name))
    s.reserve(f"{allowed} / p")
    return "Is a sliding face crushed by the load?"


def _slider_wear(s, ctx, mode, item):
    width, length, top, low = _slider_sizes(s, ctx, item)
    runner, rail = pin._materials(ctx, item, "runner", "rail")
    k, rate = ctx.wear_rate(item, rail.name, runner.name)
    faces = [np.concatenate([np.maximum(e, 0), np.maximum(-e, 0)], axis=-1) for e in (top, low)]
    pressed = 2 * np.maximum(*faces)
    speed = np.abs(ctx.motion.slip[item.joint])
    dt = ctx.motion.period / speed.size
    worn = (np.einsum("ntf,t->nf", pressed, speed) * dt).max(axis=1)
    s.given("k", "wear rate", rate, "mm³/(N·m)")
    s.found("W", "pressing times sliding over a cycle on the worst face", worn[0], "N·m")
    s.step("h", "depth worn in one cycle", "k * W / (w * L)", "µm")
    s.given("h_a", "depth at which it counts as worn out", f"{item.joint}.wear_limit", "mm")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    s.reserve("h_a / h / N")
    return "Does the slider wear too deep within the wanted life?"


def _pv(s, ctx, mode, item):
    (bush,) = pin._materials(ctx, item, "bush")
    d, _, top, low = _pin_sizes(s, ctx, item)
    force, speed, _ = pin._rubbing(ctx, item.joint, d, top, low)
    s.found(
        "Fv",
        "force times rubbing speed, at its highest in a repeating cycle",
        base.peak_rise(force * speed, ctx.motion.period)[0],
        "W",
        "from the solver",
    )
    s.step("PV", "pressure times rubbing speed", "Fv / (d * L)", "MPa·m/s")
    s.given("PV_a", f"rating of {bush.name}", f"{bush.name}.pv_limit", "MPa·m/s")
    s.step("share", "share of the final value that is allowed", "PV_a / PV")
    _heat(s, "share")
    return "Is the bush run past its pressure times speed rating?"


def _fit(s, ctx, mode, item):
    gap, lost = mode.figures["clearance"][0], mode.figures["lost in printing"][0]
    s.given("c", "clearance", f"{item.joint}.clearance", "mm")
    if lost <= 0:
        return None
    if f"{item.joint}.print_loss" in ctx.sampler.records:
        s.given("δ", "what printing takes off it", f"{item.joint}.print_loss", "mm")
    else:
        s.found("δ", "what printing takes off it", lost, "mm", "as the check has it")
    assert math.isclose(gap, s.values["c"], rel_tol=1e-6)
    s.reserve("c / δ")
    return "Is there play enough left for it to move once printed?"


def _bearing_static(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    radial, axial, roller, _ = bearing._loads(ctx, item)
    p0 = radial if roller else np.maximum(0.6 * radial + 0.5 * axial, radial)
    step = first_peak(p0[0])
    s.found("F_r", "radial load at the worst step", radial[0, step], "N")
    s.found("F_a", "axial load then", axial[0, step], "N")
    formula = "F_r" if roller else "max(0.6 * F_r + 0.5 * F_a, F_r)"
    s.step("P_0", "static equivalent load", formula, "N")
    s.given("C_0", "static load rating", f"{item.joint}.C0", "N")
    s.reserve("C_0 / P_0")
    return "Is the bearing dented by the largest load?"


def _bearing_life(s, ctx, mode, item):
    spin = ctx.motion.spin[item.joint]
    s.found(
        "P",
        "equivalent load, mean over the turns",
        mode.figures["equivalent load"][0],
        "N",
        "from the solver with ISO 281's factors",
    )
    s.given("C", "dynamic load rating", f"{item.joint}.C", "N")
    roller = bearing._loads(ctx, item)[2]
    s.found("p", "exponent of the life", 10 / 3 if roller else 3, "", "")
    s.found("r", "turns in one cycle", np.abs(spin).mean() * ctx.motion.period / (2 * np.pi), "")
    u = 0.5
    scatter = (np.log(1 / (1 - u)) / np.log(1 / 0.9)) ** (1 / 1.5)
    s.found("a", "median life over the life 9 in 10 reach", scatter, "", "")
    s.found("N_6", "a million turns", 1e6, "", "")
    s.step("L", "median life in cycles of the machine", "(C / P)**p * N_6 * a / r")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    s.reserve("(L / N)**(1 / p)")
    return "Do the bearing's raceways pit within the wanted life?"


# Gears.


def _gear_setup(s, ctx, mode):
    side = mode.id.rsplit(".", 1)[-1][0]
    mesh = ctx.mech.gears[mode.where]
    g = gear._setup(ctx, mesh, side)
    s.given("m_n", "module", f"{mesh.name}.module", "mm")
    width = f"{mesh.name}.face_width"
    if mesh.covered < 1:
        s.found("b", "width of tooth that is side by side", g.width[0], "mm", "as drawn")
    else:
        s.given("b", "face width", width, "mm")
    return mesh, side, g


def _tooth_stress(s, ctx, g, mesh):
    stress, y = gear._bending_stress(ctx, g)
    driven = np.abs(g.driven)[0]
    step = first_peak(driven)
    signed = np.abs(ctx.motion.mesh_force[mesh.name][0])
    if step < signed.size:
        w, v = signed[step], g.speed[0, step]
    else:  # an end of a sweep, where nothing moves
        w, v = driven[step], 0.0
    s.found("W", "tooth force where it is worst", w, "N")
    s.step("W_t", "part of it along the pitch circle", f"W * cos({g.alpha[0]:.7f})", "N")
    if g.mat.kind == "metal":
        s.found("v", "pitch line speed then", v, "m/s")
        s.found("v_0", "constant of the speed factor", 6.1, "m/s", "")
        s.step("K_v", "speed factor", "(v_0 + v) / v_0")
    else:
        s.found("K_v", "speed factor: none for a plastic gear", 1.0, "", "")
    s.found("Y", "Lewis form factor for these teeth", y[0], "", "from the table")
    s.step("σ", "stress at the tooth root", "K_v * W_t / (b * m_n * Y)", "MPa")
    return stress


def _layer_step(s, ctx, g, key: str, symbol: str, words: str) -> str:
    """A strength of a gear material, times the layer ratio where layers cross the root."""
    s.given(f"{symbol}0", words, f"{g.mat.name}.{key}", "MPa")
    factor = f"{g.mat.name}.layer_ratio"
    if gear._strength_factor(ctx, g)[0] >= 1 - 1e-9 or factor not in ctx.sampler.records:
        return f"{symbol}0"
    if "f_l" not in s.values:
        s.given("f_l", "strength across the printed layers as a share", factor)
    s.step(symbol, f"{words} across the layers", f"{symbol}0 * f_l", "MPa")
    return symbol


def _gear_bending(s, ctx, mode, item):
    mesh, side, g = _gear_setup(s, ctx, mode)
    _tooth_stress(s, ctx, g, mesh)
    strength = _layer_step(s, ctx, g, "yield_strength", "S_y", "yield strength of the gear")
    s.reserve(f"{strength} / σ")
    return "Does a tooth break off or bend for good?"


def _gear_surface(s, ctx, mode, item):
    mesh, side, g = _gear_setup(s, ctx, mode)
    load = np.max(np.abs(g.driven), axis=1)
    r1, r2 = g.za * g.m * np.sin(g.alpha) / 2, g.zb * g.m * np.sin(g.alpha) / 2
    r1 = -r1 if g.ring == "a" else r1
    r2 = -r2 if g.ring == "b" else r2
    e1, nu1 = ctx.prop(g.mat, "E"), ctx.prop(g.mat, "nu")
    e2, nu2 = ctx.prop(g.mate, "E"), ctx.prop(g.mate, "nu")
    pmax = contact.line_contact(load / g.width, r1, r2, e1, nu1, e2, nu2)[0]
    s.found("W", "tooth force at its worst, with the speed factor", load[0], "N")
    s.found("p_max", "peak contact pressure", pmax[0], "MPa", "Hertz, two cylinders")
    s.step("τ", "largest shear stress under the face", "0.30 * p_max", "MPa")
    s.given("S_y", "yield strength of the gear", f"{g.mat.name}.yield_strength", "MPa")
    s.reserve("(0.5 * S_y / τ)**2")
    return "Is the face of a tooth dented?"


def _gear_fatigue(s, ctx, mode, item):
    mesh, side, g = _gear_setup(s, ctx, mode)
    figures = mode.figures
    peak = figures["peak root stress"][0] * 1.0
    back = figures["reverse root stress"][0]
    count = figures["engagements per cycle"][0]
    s.found(
        "σ_p",
        "largest stress at the root, with the fillet's factor",
        peak,
        "MPa",
        "the Lewis stress of the tooth force times the fillet factor",
    )
    s.found("σ_r", "stress the other way, from the load on the other flank", back, "MPa")
    s.found("c", "times a tooth is loaded in one cycle of the machine", count, "", "counted")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    su = _layer_step(s, ctx, g, "ultimate", "S_u", "ultimate strength")
    sf = _layer_step(s, ctx, g, "fatigue_1e6", "S_f", "fatigue strength at a million cycles")
    s.given("e", "slope of the fatigue line", f"{g.mat.name}.fatigue_slope")
    s.found("N_6", "a million cycles", 1e6, "", "")
    s.step("σ_a", "alternating stress", "(σ_p + σ_r) / 2", "MPa")
    s.step("σ_m", "mean stress", "max((σ_p - σ_r) / 2, 0)", "MPa")
    s.step("S", "allowed alternating stress", f"min({sf} * (N * c / N_6)**(-1 / e), {su})", "MPa")
    s.reserve(f"1 / (σ_a / S + σ_m / {su})")
    return "Does a tooth crack at its root from being loaded again and again?"


def _gear_wear(s, ctx, mode, item):
    mesh, side, g = _gear_setup(s, ctx, mode)
    s.found(
        "h",
        "depth worn off a flank in one cycle",
        mode.figures["wear per cycle"][0],
        "µm",
        "Archard's law over the path of contact, from the solver's forces",
    )
    keys = [k for k in mode.inputs if k.endswith(".wear_limit")]
    s.given("h_a", "wear that is allowed", keys[0], "mm")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    s.reserve("h_a / h / N")
    return "Do the teeth wear too thin within the wanted life?"


def _gear_overheating(s, ctx, mode, item):
    mesh, side, g = _gear_setup(s, ctx, mode)
    meshes, _ = gear._all_meshes(ctx, g, "heat", lambda m: gear.tooth_friction(ctx, m.mesh, False))
    power = sum(found[0] for _, found in meshes)
    z = s.given("z", "number of teeth of this gear", f"{mesh.name}.teeth_{side}")
    s.found(
        "P",
        "friction heat between the teeth, at its highest in a repeating cycle",
        base.peak_rise(power, ctx.motion.period)[0],
        "W",
        "from the solver",
    )
    cooling = [k for k in mode.inputs if k.endswith(".h")]
    s.given("h", "cooling to the air", cooling[0], "W/(m²·K)")
    s.step("D", "pitch diameter", f"{z} * m_n", "mm")
    s.step("A", "area that cools: two faces and the rim", "π * D**2 / 2 + π * D * b", "mm²")
    s.step("ΔT", "temperature rise, half the heat to each gear", "0.5 * P / (h * A)", "K")
    s.given("T_air", "temperature of the air", "duty.ambient", "°C")
    s.given("T_max", "highest service temperature", f"{g.mat.name}.max_temp", "°C")
    s.step("ΔT_a", "rise that is allowed", "max(T_max - T_air, 0)", "K")
    s.step("share", "share of the final rise that is allowed", "ΔT_a / ΔT")
    _heat(s, "share")
    return "Do the teeth get too hot?"


# The motor.


def _unit_of(ctx) -> str:
    return "N" if motor._linear(ctx) else "N·m"


def _motor_effort(s, ctx, mode, item):
    have, unit = mode.figures["available"][0], _unit_of(ctx)
    s.given("T_m", "what the motor gives", "drive.effort", unit)
    key = "peak demand" if mode.id == "drive.stall" else "demand to start"
    if ctx.mech.drive.no_load and mode.id == "drive.stall":
        need = mode.figures["demand there"][0]
        left = mode.figures["available there"][0]
        s.given("ω_0", "speed of the motor with no load", "drive.motor_speed", "rpm")
        s.found("T_n", "demand at the worst place for the motor", need, unit)
        s.found(
            "T_a",
            "what is left of the motor's torque at the speed there",
            left,
            unit,
            "straight line from standstill to the speed with no load",
        )
        assert math.isclose(have, s.values["T_m"], rel_tol=1e-6)
        s.reserve("T_a / T_n")
    else:
        s.found(
            "T_n",
            f"{key} over the cycle",
            mode.figures[key][0],
            unit,
            "weight, inertia, loads and friction from the solver",
        )
        s.reserve("T_m / T_n")
    if mode.id == "drive.stall":
        return "Is the motor strong enough all the way round?"
    return "Can the motor start it from rest?"


def _motor_speed(s, ctx, mode, item):
    s.given("ω_0", "speed of the motor with no load", "drive.motor_speed", _speed_unit(mode))
    value, unit = mode.figures["speed asked"]
    s.found(
        "ω", "largest speed that the motion asks for", value, _speed_unit(mode), "from the motion"
    )
    s.reserve("ω_0 / ω")
    return "Is the motor fast enough?"


def _speed_unit(mode) -> str:
    return "mm/s" if mode.figures["speed asked"][1] == "mm/s" else "rpm"


def _motor_gearbox(s, ctx, mode, item):
    ratios = []
    for when, words in (("steady", "all the time"), ("peak", "for a moment")):
        if f"{when} demand" not in mode.figures:
            continue
        key = f"drive.gearbox_{when}"
        limit = s.given(f"G_{when}", f"what the gearbox takes {words}", key, _unit_of(ctx))
        need = s.found(
            f"T_{when}",
            f"demand {words}",
            mode.figures[f"{when} demand"][0],
            _unit_of(ctx),
            "mean over the cycle" if when == "steady" else "peak",
        )
        ratios.append(f"{limit} / {need}")
    s.reserve(f"min({', '.join(ratios)})" if len(ratios) > 1 else ratios[0])
    return "Does the motor's own gearbox stand the torque?"


def _motor_heat(s, ctx, mode, item):
    mean, hold = mode.figures.get("mean demand"), mode.figures.get("holding at an end")
    need = max(v[0] for v in (mean, hold) if v)
    s.given("f_c", "share of the stall torque allowed all the time", "drive.continuous_share")
    s.given("T_m", "what the motor gives", "drive.effort", _unit_of(ctx))
    s.found("T", "larger of the mean and the holding demand", need, _unit_of(ctx))
    duty = ctx.mech.duty
    if duty.rests_for and not (hold and mean and hold[0] > mean[0]):
        tau = ctx.sampler.draw("drive.warm_up", ctx.mech.drive.warm_up)
        s.found("F", "highest point of runs and rests", base.peak_share(duty, tau)[0], "", "")
        s.reserve("f_c * T_m / T / sqrt(F)")
    else:
        s.reserve("f_c * T_m / T")
    return "Does the motor get too hot?"


# Links and shafts.


def _member_strength(s, ctx, item, key: str, symbol: str, words: str, unit="MPa") -> str:
    material = member._material(ctx, item)
    return s.given(symbol, words, f"{material.name}.{key}", unit)


def _layer_given(s, ctx, item, keys: list[str]) -> float:
    material = member._material(ctx, item)
    loads = member.section_loads(ctx, item)
    factor = member._layers(ctx, item, material, loads, [])
    s.found("f_l", "strength across the printed layers as a share", factor[0], "", "")
    return float(factor[0])


def _link_yield(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    stress = mode.figures["peak stress"][0]
    s.found(
        "σ",
        "largest stress in a section (normal and shear, by von Mises)",
        stress,
        "MPa",
        "beam formulas at every section and step",
    )
    _member_strength(s, ctx, item, "yield_strength", "S_y", "yield strength")
    _layer_given(s, ctx, item, mode.inputs)
    loads = member.section_loads(ctx, item)
    sigma, _ = member._section(ctx, item, loads, [])
    # The layers weaken it in tension only, so where the worst point is pushed, not pulled,
    # its full strength counts.
    if math.isclose(mode.reserve[0], s.values["S_y"] / stress, rel_tol=CLOSE):
        s.reserve("S_y / σ")
    elif math.isclose(mode.reserve[0], s.values["S_y"] * s.values["f_l"] / stress, rel_tol=CLOSE):
        s.reserve("S_y * f_l / σ")
    else:
        return None
    return "Does the part bend for good?"


def _link_fatigue(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    loads = member.section_loads(ctx, item)
    material = member._material(ctx, item)
    sigma, _ = member._section(ctx, item, loads, [])
    slope = member._strength(ctx, material, "fatigue_slope", [])[:, None, None]
    ultimate = member._strength(ctx, material, "ultimate", [])
    fatigue = member._strength(ctx, material, "fatigue_1e6", [])
    factor = member._layers(ctx, item, material, loads, [])
    surface = member._surface(ctx, item, material, ultimate, [])[0]
    lo, hi = sigma.min(axis=1), sigma.max(axis=1)
    weak = np.where(hi > 0, factor[:, None, None], 1.0)
    count = base.stress_cycles(np.moveaxis(sigma, 1, 0), slope, ultimate[:, None, None] * weak)
    each = base.goodman(
        lo,
        hi,
        (fatigue * surface)[:, None, None] * weak,
        slope,
        ultimate[:, None, None] * weak,
        ctx.cycles_wanted * count,
    )[0][0]
    at = np.unravel_index(np.argmin(each), each.shape)
    _goodman(
        s,
        max(abs(hi[0][at] - lo[0][at]) / 2, 1e-9),
        max((hi[0][at] + lo[0][at]) / 2, 0),
        count[0][at],
        material.name,
        "at the worst point of the worst section",
    )
    f = float(weak[0][at])
    s.found("f_l", "strength across the printed layers as a share, here", f, "", "")
    s.found("k_a", "surface factor", float(np.atleast_1d(surface)[0]), "", "Marin, or 1")
    s.step(
        "S",
        "allowed alternating stress",
        "min(S_f * k_a * f_l * (N * c / N_6)**(-1 / m), S_u * f_l)",
        "MPa",
    )
    s.reserve("1 / (σ_a / S + σ_m / (S_u * f_l))")
    return "Does the part crack from being loaded again and again?"


def _link_buckling(s, ctx, mode, item):
    figures = mode.figures
    s.found("F", "largest push along the part", figures["peak compression"][0], "N")
    s.found(
        "F_c",
        "load at which a column of this size bows",
        figures["critical load"][0],
        "N",
        "Euler or Johnson column, the weaker way",
    )
    s.reserve("F_c / F")
    return "Does the part bow sideways when it is pushed?"


def _link_eye(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    if "force" not in mode.figures:
        return None  # no wider than its pin
    s.found("F", "largest pull on the worse eye", mode.figures["force"][0], "N")
    s.found(
        "σ_t", "tension beside the hole, F / ((w − d) t)", mode.figures["net tension"][0], "MPa", ""
    )
    s.found("τ", "shear beyond the hole, F / (2 e t)", mode.figures["tear-out shear"][0], "MPa", "")
    _member_strength(s, ctx, item, "yield_strength", "S_y", "yield strength")
    _layer_given(s, ctx, item, mode.inputs)
    s.reserve("S_y * f_l / max(σ_t, sqrt(3) * τ)")
    return "Does an eye tear at its pin?"


def _eye_fatigue(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    if "alternating stress" not in mode.figures:
        return None
    material = member._material(ctx, item)
    s.found(
        "σ_a",
        "alternating stress at the hole",
        mode.figures["alternating stress"][0],
        "MPa",
        "the pin's force over the net section, times the hole's factor",
    )
    s.found("σ_m", "mean stress there", max(mode.figures["mean stress"][0], 0), "MPa")
    s.given("S_f", "fatigue strength at a million cycles", f"{material.name}.fatigue_1e6", "MPa")
    s.given("m", "slope of the fatigue line", f"{material.name}.fatigue_slope")
    s.given("S_u", "ultimate strength", f"{material.name}.ultimate", "MPa")
    _layer_given(s, ctx, item, mode.inputs)
    s.found("N", "stress cycles in the wanted life", _eye_cycles(ctx, item), "", "counted")
    s.found("N_6", "a million cycles", 1e6, "", "")
    s.step(
        "S", "allowed alternating stress", "min(S_f * f_l * (N / N_6)**(-1 / m), S_u * f_l)", "MPa"
    )
    s.reserve("1 / (σ_a / S + σ_m / (S_u * f_l))")
    return "Does an eye crack from being loaded again and again?"


def _eye_cycles(ctx, item) -> float:
    """The stress cycles of the worse eye in the wanted life."""
    loads = member.section_loads(ctx, item)
    material = member._material(ctx, item)
    width = member._size(ctx, item, "eye_width", [])
    t = member._size(ctx, item, "thickness", [])
    slope = member._strength(ctx, material, "fatigue_slope", [])
    ultimate = member._strength(ctx, material, "ultimate", [])
    fatigue = member._strength(ctx, material, "fatigue_1e6", [])
    factor = member._layers(ctx, item, material, loads, [])
    kt = ctx.sampler.records[f"{item.body}.eye_stress_factor"].samples
    worst = []
    for d, history, _ in member._eye_loads(ctx, item, loads, []):
        per = kt / (np.maximum(width - d, 1e-9) * t)
        lo, hi = history.min(axis=1) * per, history.max(axis=1) * per
        count = base.stress_cycles((history * per[:, None]).T, slope, ultimate * factor)
        wanted = ctx.cycles_wanted * count
        reserve = base.goodman(lo, hi, fatigue * factor, slope, ultimate * factor, wanted)[0]
        worst.append((reserve[0], wanted[0]))
    return float(min(worst)[1])


def _shaft_yield(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    s.found(
        "σ",
        "largest stress (bending, pull and twist by von Mises, times the notch factor)",
        mode.figures["peak stress"][0],
        "MPa",
        "beam formulas at every section and step",
    )
    _member_strength(s, ctx, item, "yield_strength", "S_y", "yield strength")
    _layer_given(s, ctx, item, mode.inputs)
    s.reserve("S_y * f_l / σ")
    return "Does the shaft bend or twist for good?"


# Screws.


def _screw_overload(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    mat = ctx.material(item.materials.get("screw"), item.joint, "screw")
    s.found(
        "σ",
        "largest stress in the screw with its preload",
        mode.figures["stress"][0],
        "MPa",
        "von Mises on the tensile stress area",
    )
    s.given("S_y", "yield strength of the screw", f"{mat.name}.yield_strength", "MPa")
    if not math.isclose(mode.reserve[0], s.values["S_y"] / s.values["σ"], rel_tol=CLOSE):
        return None  # preloaded: the reserve is on the load alone, a root with no short form
    s.reserve("S_y / σ")
    return "Does a screw yield?"


def _thread_strip(s, ctx, mode, item):
    s.found("F", "preload and largest pull on one screw", mode.figures["load per screw"][0], "N")
    s.found(
        "F_s",
        "load that strips the thread",
        mode.figures["strip load"][0],
        "N",
        "π × mean diameter × length / 3 × 0.577 yield of the nut",
    )
    if "preload" in item.dims:
        key = f"{item.joint}.preload"
        s.given("F_i", "preload", key, "N")
        tight = s.values["F_i"] >= s.values["F_s"]  # tightening alone strips it
        s.reserve("F_s / F_i" if tight else "(F_s - F_i) / (F - F_i)")
    else:
        s.reserve("F_s / F")
    return "Is the thread stripped?"


def _thread_pressure(s, ctx, mode, item):
    s.found(
        "p",
        "mean pressure on the thread flanks",
        mode.figures["pressure"][0],
        "MPa",
        "2 F / (π × mean diameter × length)",
    )
    key = next(k for k in mode.inputs if k.endswith(("pressure_limit", "yield_strength")))
    s.given("p_a", "allowed pressure of the nut", key, "MPa")
    s.reserve("p_a / p")
    return "Is the nut's thread crushed?"


def _thread_wear(s, ctx, mode, item):
    s.found(
        "h",
        "depth worn off the nut in one cycle",
        mode.figures["depth per cycle"][0],
        "µm",
        "Archard's law on the flank pressure and the sliding round the helix",
    )
    s.given("h_a", "wear that is allowed", f"{item.joint}.wear_limit", "mm")
    s.found("N", "cycles of the machine in the wanted life", ctx.cycles_wanted, "", "")
    s.reserve("h_a / h / N")
    return "Does the nut's thread wear out within the wanted life?"


def _screw_column(s, ctx, mode, item):
    ctx = s.ctx = ctx.at_peaks()
    nuts = fastener._nuts(ctx, item)
    threads = [fastener._thread(ctx, item, n) for n in nuts]
    load = fastener._peak(fastener._section_force(ctx, nuts))
    core = np.min([t.core for t in threads], axis=0)
    s.found(
        "σ_c",
        "stress at which the screw bows",
        mode.figures["critical stress"][0],
        "MPa",
        "Euler or Johnson column on the core diameter",
    )
    s.found("d_c", "core diameter", core[0], "mm", "from the drawn size and pitch")
    s.found("F", "largest load along the screw", load[0], "N")
    s.reserve("σ_c * π * d_c**2 / 4 / F")
    return "Does the lead screw bow sideways?"


def _screw_core(s, ctx, mode, item):
    mat = ctx.material(item.materials.get("screw"), item.joint, "screw")
    s.found(
        "σ",
        "largest stress in the core (push and torque, by von Mises)",
        mode.figures["stress"][0],
        "MPa",
        "Shigley ch. 8",
    )
    s.given("S_y", "yield strength of the screw", f"{mat.name}.yield_strength", "MPa")
    s.reserve("S_y / σ")
    return "Does the lead screw yield in its core?"


# How each result is written out, and where its formulas are set out.

_PIN = {
    "bush_pressure": (_bush_pressure, "bush-pressure"),
    "pin_shear": (_pin_shear, "pin-shear"),
    "pin_bending": (_pin_bending, "pin-bending"),
    "pin_fatigue": (_pin_fatigue, "pin-fatigue"),
    "bush_wear": (_wear, "bush-wear-and-pin-wear"),
    "pin_wear": (_wear, "bush-wear-and-pin-wear"),
    "overheating": (_overheating_pin, "overheating"),
    "pv": (_pv, "pv"),
    "fit": (_fit, "can-it-turn-or-slide-freely-jointfit"),
}
_SLIDER = {
    "slider_pressure": (_slider_pressure, "slider-pressure"),
    "slider_wear": (_slider_wear, "slider-wear"),
    "overheating": (_overheating_slider, "slider-overheating"),
    "fit": (_fit, "can-it-turn-or-slide-freely-jointfit"),
}
_OTHER = {
    "rolling_bearing": {
        "bearing_life": (_bearing_life, "bearing-life"),
        "bearing_static": (_bearing_static, "bearing-static-load"),
    },
    "screw": {
        "screw_overload": (_screw_overload, "screw-yields"),
        "thread_strip": (_thread_strip, "thread-strips"),
    },
    "power_screw": {
        "thread_pressure": (_thread_pressure, "nut-thread-pressure"),
        "thread_wear": (_thread_wear, "nut-thread-wear"),
        "screw_buckling": (_screw_column, "screw-buckling"),
        "screw_core": (_screw_core, "screw-core"),
    },
    "link": {
        "yield": (_link_yield, "link-yield"),
        "fatigue": (_link_fatigue, "link-fatigue"),
        "buckling": (_link_buckling, "link-buckling"),
        "eye": (_link_eye, "eye-tears"),
        "eye_fatigue": (_eye_fatigue, "eye-cracks"),
    },
    "shaft": {
        "yield": (_shaft_yield, "shaft-yield"),
    },
    "gear": {
        "bending": (_gear_bending, "tooth-bending-yield"),
        "fatigue": (_gear_fatigue, "tooth-root-fatigue"),
        "surface": (_gear_surface, "tooth-face-dents-metal-gears"),
        "wear": (_gear_wear, "tooth-wear-plastic-and-bronze-gears"),
        "overheating": (_gear_overheating, "tooth-overheating-plastic-gears"),
    },
    "drive": {
        "stall": (_motor_effort, "motor-stalls"),
        "start": (_motor_effort, "motors-and-servos-drive"),
        "speed": (_motor_speed, "motors-and-servos-drive"),
        "heat": (_motor_heat, "motors-and-servos-drive"),
        "gearbox": (_motor_gearbox, "motors-and-servos-drive"),
    },
}


def _finder(ctx: Context, mode: Mode):
    """The writer of this mode's working with the thing it is about, or None."""
    end = mode.id.rsplit(".", 1)[-1]
    mech = ctx.mech
    if mode.id.startswith("drive."):
        found = _OTHER["drive"].get(end)
        return found and (*found, None)
    if mode.where in mech.gears and "_tooth_" in end:
        found = _OTHER["gear"].get(end.split("_tooth_")[1])
        return found and (*found, None)
    item = mech.interfaces.get(mode.where)
    if item is not None:
        table = {"plain_pin": _PIN, "slider": _SLIDER}.get(item.kind) or _OTHER.get(item.kind, {})
        if end in table:
            return (*table[end], item)
    item = getattr(mech, "members", {}).get(mode.where)
    if item is not None:
        found = _OTHER.get(item.kind, {}).get(end)
        return found and (*found, item)
    return None


class _Nominal:
    """The sampler cut down to the typical values. It draws nothing new and keeps nothing."""

    n = 1

    def __init__(self, sampler):
        self.records = {k: replace(r, samples=r.samples[:1]) for k, r in sampler.records.items()}

    def draw(self, key, value):
        found = self.records.get(key)
        return found.samples if found else np.array([float(value.nominal)])

    def chance(self, key):
        return np.array([0.5])


def _first(motion):
    """The motion with the loads of the typical sample alone."""
    if motion is None:
        return None
    cut = {
        n: {k: v[:1] for k, v in getattr(motion, n).items()}
        for n in ("reaction", "mesh_force", "thread_force", "mu")
    }
    applied = {
        body: [replace(a, force=a.force[:1], couple=a.couple[:1]) for a in acts]
        for body, acts in motion.applied.items()
    }
    return replace(
        motion,
        effort=motion.effort[:1],
        jammed=motion.jammed[:1],
        applied=applied,
        ends=_first(motion.ends),
        start=_first(motion.start),
        holds=_first(motion.holds),
        **cut,
    )


def nominal(ctx: Context) -> Context:
    return replace(ctx, sampler=_Nominal(ctx.sampler), motion=_first(ctx.motion))


def of(ctx: Context, mode: Mode) -> dict | None:
    """The working of one mode, in a context from `nominal`. None where it cannot be shown."""
    found = _finder(ctx, mode)
    reserve = float(mode.reserve[0])
    if not found or not math.isfinite(reserve):
        return None
    write, anchor, item = found
    sheet = _Sheet(ctx)
    sheet.mode = mode
    try:
        question = write(sheet, ctx, mode, item)
    except Exception:  # a working that cannot be written is left out, never guessed
        return None
    if not question or sheet.last != "n":
        return None
    if not math.isclose(sheet.values["n"], reserve, rel_tol=CLOSE, abs_tol=1e-9):
        return None
    name = names.of_failure(mode.where, mode.title, mode.id)
    return {
        "mode": mode.id,
        "name": name,
        "question": question,
        "inputs": sheet.inputs,
        "steps": sheet.steps,
        "reserve": sheet.values["n"],
        "method": mode.method,
        "leaves_out": list(mode.limits),
        "source": f"{_DOC}#{anchor}",
    }


def every(ctx: Context, modes: list[Mode]) -> dict[str, dict]:
    """The workings of these modes, by their ids."""
    small = nominal(ctx)
    found = ((m.id, of(small, m)) for m in modes)
    return {ident: sheet for ident, sheet in found if sheet}
