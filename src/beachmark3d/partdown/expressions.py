"""Partdown expressions: a small parser and evaluator.

Numbers become `Quantity`. One without a unit stays dimensionless until something
expects a length (then it is millimetres) or an angle (then it is degrees).
"""

from __future__ import annotations

import difflib
import math

import numpy as np

from ..model import Frame
from ..units import ANGLE, LENGTH, NONE, Quantity, parse_unit

_DEFAULT = {LENGTH: 1e-3, ANGLE: math.pi / 180}


class Leftover(ValueError):
    """Text left after an expression, so that what was read is not what was meant."""


class Parser:
    """Recursive descent over `tokens`. Nodes are tuples headed by their kind."""

    def __init__(self, toks: list, pos: int = 0):
        self.toks, self.pos = toks, pos

    def peek(self) -> str | None:
        if self.pos < len(self.toks) and self.toks[self.pos][0] != "str":
            return self.toks[self.pos][1]
        return None

    def take(self, expected: str | None = None) -> tuple:
        if self.pos >= len(self.toks):
            raise ValueError("the statement ends too soon")
        token = self.toks[self.pos]
        if expected is not None and token[1] != expected:
            raise ValueError(f"expected '{expected}' but found '{token[1]}'")
        self.pos += 1
        return token

    def done(self) -> None:
        if self.pos < len(self.toks):
            raise Leftover(
                f"unexpected '{self.toks[self.pos][1]}'; write one complete expression "
                "(units read: mm, cm, m, inch, deg, rad, g, kg, MPa, GPa)"
            )

    def param_tail(self) -> None:
        """After a parameter's value come only `in low..high` and a quoted label."""
        if self.peek() == "in":
            self.take()
            self.ranged()
        if self.pos < len(self.toks) and self.toks[self.pos][0] == "str":
            self.pos += 1
        self.done()

    def expr(self) -> tuple:
        node = self.term()
        while self.peek() in ("+", "-"):
            node = ("bin", self.take()[1], node, self.term())
        return node

    def term(self) -> tuple:
        node = self.unary()
        while self.peek() in ("*", "/"):
            node = ("bin", self.take()[1], node, self.unary())
        return node

    def unary(self) -> tuple:
        if self.peek() == "-":
            self.take()
            return ("neg", self.unary())
        return self.postfix()

    def postfix(self) -> tuple:
        node = self.primary()
        while True:
            if self.peek() == ".":
                self.take()
                node = ("attr", node, self.take()[1])
            elif self.peek() == "[":
                self.take()
                node = ("index", node, self.expr())
                self.take("]")
            elif self.peek() == "(":
                self.take()
                args, options = [], {}
                while self.peek() != ")":
                    named = self.toks[self.pos + 1 : self.pos + 2]
                    if named and named[0][:2] == ("op", ":"):
                        key = self.take()[1]
                        self.take(":")
                        options[key] = self.ranged()
                    else:
                        args.append(self.ranged())
                    if self.peek() != ")":
                        self.take(",")
                self.take(")")
                node = ("call", node, args, options)
            else:
                return node

    def ranged(self) -> tuple:
        node = self.expr()
        if self.peek() != "..":
            return node
        self.take()
        return ("range", node, self.expr())

    def primary(self) -> tuple:
        kind, text, unit = self.take()
        if kind == "num":
            return ("num", float(text), unit)
        if kind == "str":
            return ("str", text)
        if kind == "name":
            return ("name", text)
        if text == "(":
            node = self.expr()
            self.take(")")
            return node
        if text == "[":
            items = []
            while self.peek() != "]":
                items.append(self.expr())
                if self.peek() != "]":
                    self.take(",")
            self.take("]")
            return ("list", items)
        raise ValueError(f"unexpected '{text}'")


def si(value, dims) -> float:
    """The SI number, reading a bare one as mm or degrees."""
    if not isinstance(value, Quantity):
        raise ValueError("expected a number")
    if value.dims == dims:
        return float(value.si)
    if value.dims == NONE:
        return float(value.si) * _DEFAULT.get(dims, 1.0)
    raise ValueError("a number has the wrong kind of unit")


def vector(value, dims=LENGTH, size: int = 3) -> np.ndarray:
    if not isinstance(value, list) or len(value) != size:
        raise ValueError(f"expected a list of {size} numbers")
    return np.array([si(v, dims) for v in value])


def make_frame(origin: np.ndarray, z: np.ndarray, x: np.ndarray | None = None) -> Frame:
    if np.linalg.norm(z) < 1e-12:
        raise ValueError("the z direction is zero")
    z = z / np.linalg.norm(z)
    if x is None:
        x = np.array([0.0, 1.0, 0.0] if abs(z[0]) >= 0.9 else [1.0, 0.0, 0.0])
    x = x - z * (x @ z)
    if np.linalg.norm(x) < 1e-9:
        raise ValueError("the x direction is parallel to z")
    x = x / np.linalg.norm(x)
    return Frame(origin, np.column_stack([x, np.cross(z, x), z]))


def place(args: list, options: dict) -> Frame:
    """`place(origin:, z:, x:)` from evaluated arguments."""
    names = ("origin", "z", "x")
    unknown = [k for k in options if k not in names]
    for key in unknown:
        close = difflib.get_close_matches(key, names, n=1, cutoff=0.4)
        if close and not args:
            raise ValueError(f"place(...) has no '{key}'. Did you mean '{close[0]}'?")
    if args or unknown:
        raise ValueError("this form of place(...) needs solid geometry")
    origin = vector(options["origin"]) if "origin" in options else np.zeros(3)
    z = vector(options["z"], NONE) if "z" in options else np.array([0.0, 0.0, 1.0])
    x = vector(options["x"], NONE) if "x" in options else None
    return make_frame(origin, z, x)


def _scalar(value) -> float:
    return si(value, NONE)


_TRIG = {"sin": math.sin, "cos": math.cos, "tan": math.tan}
_INVERSE = {"asin": math.asin, "acos": math.acos, "atan": math.atan}
_ROUND = {"floor": math.floor, "ceil": math.ceil, "round": round}


def _matched(a: Quantity, b: Quantity) -> tuple[Quantity, Quantity]:
    """Give a bare number the unit of the other side before adding or comparing."""
    if a.dims == NONE:
        a = _like(a, b.dims)
    if b.dims == NONE:
        b = _like(b, a.dims)
    return a, b


def _like(bare: Quantity, dims) -> Quantity:
    # Powers count too: in `mid * mid + waist * waist` the bare side is an area in mm2.
    for base, scale in _DEFAULT.items():
        power = max(dims, key=abs)
        if power > 0 and dims == tuple(power * d for d in base):
            return Quantity(bare.si * scale**power, dims)
    return bare


def _call(name: str, args: list) -> Quantity:
    if name in _TRIG:
        return Quantity(_TRIG[name](si(args[0], ANGLE)))
    if name in _INVERSE:
        return Quantity(_INVERSE[name](_scalar(args[0])), ANGLE)
    if name in _ROUND:
        return Quantity(float(_ROUND[name](_scalar(args[0]))))
    if name == "abs":
        return Quantity(abs(args[0].si), args[0].dims)
    if name == "sqrt":
        if any(d % 2 for d in args[0].dims):
            raise ValueError("square root of an odd power of a unit")
        return Quantity(math.sqrt(args[0].si), tuple(d // 2 for d in args[0].dims))
    a, b = _matched(args[0], args[1])
    if a.dims != b.dims:
        raise ValueError("the arguments have different units")
    if name == "atan2":
        return Quantity(math.atan2(a.si, b.si), ANGLE)
    return (min if name == "min" else max)(a, b, key=lambda q: q.si)


def evaluate(node: tuple, env: dict):
    kind = node[0]
    if kind == "num":
        if node[2] is None:
            return Quantity(node[1])
        scale, dims = parse_unit(node[2])
        return Quantity(node[1] * scale, dims)
    if kind == "str":
        return node[1]
    if kind == "name":
        name = node[1]
        if name in env:
            return env[name]
        if name == "pi":
            return Quantity(math.pi)
        if name == "gravity":
            return Quantity(9.80665e3, (1, 0, -2, 0, 0))
        if name in ("true", "false"):
            return name == "true"
        raise ValueError(f"'{name}' is not defined or could not be read")
    if kind == "list":
        return [evaluate(n, env) for n in node[1]]
    if kind == "neg":
        value = evaluate(node[1], env)
        return [-v for v in value] if isinstance(value, list) else -value
    if kind == "bin":
        a, b = evaluate(node[2], env), evaluate(node[3], env)
        if not (isinstance(a, Quantity) and isinstance(b, Quantity)):
            raise ValueError("arithmetic on something that is not a number")
        if node[1] in "+-":
            a, b = _matched(a, b)
            return a + b if node[1] == "+" else a - b
        return a * b if node[1] == "*" else a / b
    if kind == "attr":
        value = evaluate(node[1], env)
        if isinstance(value, dict) and node[2] in value:
            return value[node[2]]
        if isinstance(value, list) and node[2] in ("x", "y", "z"):
            return value["xyz".index(node[2])]
        raise ValueError(f"cannot read '.{node[2]}' here")
    if kind == "index":
        value, i = evaluate(node[1], env), int(_scalar(evaluate(node[2], env)))
        if not isinstance(value, list) or not 0 <= i < len(value):
            raise ValueError("index outside the list")
        return value[i]
    if kind == "call" and node[1][0] == "name":
        name = node[1][1]
        if name == "place":
            return place(
                [evaluate(n, env) for n in node[2]],
                {k: evaluate(n, env) for k, n in node[3].items()},
            )
        if name in (*_TRIG, *_INVERSE, *_ROUND, "abs", "sqrt", "min", "max", "atan2"):
            return _call(name, [evaluate(n, env) for n in node[2]])
        raise ValueError(f"the function '{name}' is not supported")
    raise ValueError("this expression is not supported")
