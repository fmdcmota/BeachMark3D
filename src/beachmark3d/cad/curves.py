"""The curves of a STEP file: a point for each parameter, and the parameter nearest a point.

Lengths are in mm.
"""

from __future__ import annotations

import math

import numpy as np

from .step import frame
from .text import File, damaged

TURN = 2 * math.pi
MOST_POLES = 20_000
MOST_SPANS = 1000  # straight pieces for one edge


def turned(f, key: int) -> bool:
    """Whether a curve is written as a piece of another that runs the other way."""
    against = False
    for _ in range(4):
        if f.kind(key) != "TRIMMED_CURVE":
            break
        args = f[key][1]
        against ^= args[4] == "F"
        key = args[1]
    return against


def angle_step(radius: float, chord: float) -> float:
    """The turn of one straight piece that stays within `chord` of a circle."""
    s = 2 * math.acos(max(1 - chord / max(radius, 1e-9), 0.7))
    return TURN / min(max(32, math.ceil(TURN / s - 1e-9)), 360)


def nearest(at, low, high, periodic, targets, samples=256) -> np.ndarray:
    """The parameter at which the curve `at` comes closest to each target."""
    t = np.linspace(low, high, samples + 1)
    p = at(t)
    size = max(1, 200_000 // len(t))
    best = np.concatenate(
        [
            ((targets[i : i + size, None] - p[None]) ** 2).sum(-1).argmin(1)
            for i in range(0, len(targets), size)
        ]
    )
    step = t[1] - t[0]

    def closer(out, aim):
        width = step
        offsets = np.linspace(-1, 1, 9)
        for _ in range(9):
            trial = out[:, None] + width * offsets
            if not periodic:
                trial = np.clip(trial, low, high)
            q = at(trial.ravel()).reshape(len(out), 9, -1)
            found = ((q - aim[:, None]) ** 2).sum(-1).argmin(1)
            out = trial[np.arange(len(out)), found]
            width /= 4
        return out

    def miss(found, aim):
        return ((at(found) - aim) ** 2).sum(-1)

    out = closer(t[best], targets)
    off = miss(out, targets)
    # A curve that comes back near itself (a coil, a thread) can lead the search to the wrong
    # turn: for points left off it, start again from each of the other near places.
    poor = np.flatnonzero(off > 1e-4)
    for i in range(0, len(poor), size):
        some = poor[i : i + size]
        d = ((targets[some, None] - p[None]) ** 2).sum(-1)
        dip = (d <= np.roll(d, 1, 1)) & (d <= np.roll(d, -1, 1))
        order = np.where(dip, d, np.inf).argsort(1)[:, :12]
        for k in range(order.shape[1]):
            trial = closer(t[order[:, k]], targets[some])
            worth = miss(trial, targets[some])
            better = worth < off[some]
            out[some] = np.where(better, trial, out[some])
            off[some] = np.where(better, worth, off[some])
    return out


class Line:
    period = None

    def __init__(self, at, way):
        self.origin, self.way = at, way

    def at(self, t):
        return self.origin + np.asarray(t)[:, None] * self.way

    def param(self, p):
        return (p - self.origin) @ self.way

    def between(self, t0, t1, chord):
        return np.empty((0, 3))


class Conic:
    """A circle, or an ellipse of half axes a and b."""

    period = TURN
    low, high = 0.0, TURN

    def __init__(self, origin, rot, a, b):
        self.origin, self.rot, self.a, self.b = origin, rot, a, b

    def at(self, t):
        t = np.asarray(t)
        x, y = self.rot[:, 0], self.rot[:, 1]
        return self.origin + np.outer(self.a * np.cos(t), x) + np.outer(self.b * np.sin(t), y)

    def param(self, p):
        q = (p - self.origin) @ self.rot
        return np.arctan2(q[:, 1] / self.b, q[:, 0] / self.a)

    def count(self, sweep, chord) -> int:
        return math.ceil(sweep / angle_step(max(self.a, self.b), chord) - 1e-9)

    def between(self, t0, t1, chord):
        n = max(self.count(t1 - t0, chord), 3 if t1 - t0 > TURN - 1e-9 else 1)
        return self.at(np.linspace(t0, t1, n + 1)[1:-1])


def knot_vector(mults, knots, degree, count) -> np.ndarray:
    """All the knots, after checking that they fit the number of control points."""
    if not 1 <= degree <= 25 or not degree < count <= MOST_POLES:
        raise ValueError("a spline of a size that cannot be read")
    if sum(mults) != count + degree + 1 or min(mults) < 1 or len(mults) != len(knots):
        raise ValueError("a spline whose knots do not fit it")
    out = np.repeat(np.array(knots, float), mults)
    if (np.diff(out) < 0).any() or not out[count] > out[degree]:
        raise ValueError("a spline whose knots run backwards")
    return out


def made_knots(kind: str, degree: int, count: int) -> tuple[list, list]:
    """The knots that the forms without written knots stand for."""
    if "BEZIER" in kind:
        pieces = (count - 1) // degree
        mults = [degree + 1, *[degree] * (pieces - 1), degree + 1]
    elif "QUASI_UNIFORM" in kind:
        mults = [degree + 1, *[1] * (count - degree - 1), degree + 1]
    else:
        mults = [1] * (count + degree + 1)
    return mults, list(range(len(mults)))


def basis(knots, degree, count, t):
    """The first control point that matters at each t, and the weights of the degree + 1."""
    t = np.clip(t, knots[degree], knots[count])
    span = np.clip(np.searchsorted(knots, t, side="right") - 1, degree, count - 1)
    n = np.zeros((len(t), degree + 1))
    n[:, 0] = 1.0
    left, right = np.zeros_like(n), np.zeros_like(n)
    for j in range(1, degree + 1):
        left[:, j] = t - knots[span + 1 - j]
        right[:, j] = knots[span + j] - t
        carry = 0.0
        for r in range(j):
            size = right[:, r + 1] + left[:, j - r]
            part = np.divide(n[:, r], size, out=np.zeros(len(t)), where=size != 0)
            n[:, r] = carry + right[:, r + 1] * part
            carry = left[:, j - r] * part
        n[:, j] = carry
    return span - degree, n


class BSpline:
    def __init__(self, poles, weights, knots, degree):
        self.h = np.column_stack([poles * weights[:, None], weights])
        self.knots, self.degree = knots, degree
        self.low, self.high = knots[degree], knots[len(poles)]
        a, b = self.at(np.array([self.low, self.high]))
        self.size = float(np.ptp(poles, axis=0).max())
        self.period = self.high - self.low if np.linalg.norm(a - b) < 1e-4 else None
        self.samples = min(max(128, 12 * len(poles)), 4000)

    def at(self, t):
        t = np.asarray(t, float)
        if getattr(self, "period", None):
            t = self.low + (t - self.low) % self.period
        first, n = basis(self.knots, self.degree, len(self.h), t)
        h = np.einsum("ni,nik->nk", n, self.h[first[:, None] + np.arange(self.degree + 1)])
        return h[:, :3] / h[:, 3:]

    def param(self, p):
        return nearest(self.at, self.low, self.high, bool(self.period), p, self.samples)

    def between(self, t0, t1, chord):
        t = np.linspace(t0, t1, 129)
        q = self.at(t)
        bow = np.linalg.norm(q[1:-1] - (q[:-2] + q[2:]) / 2, axis=1).max()
        n = max(1, math.ceil(64 * math.sqrt(bow / chord))) if bow > 1e-9 else 1
        # A curve that turns a lot gets pieces of no more than 15 degrees, however small.
        d = np.diff(q, axis=0)
        size = np.linalg.norm(d, axis=1)
        d = d[size > 1e-12] / size[size > 1e-12, None]
        if len(d) > 1:
            bend = np.arccos(np.clip((d[1:] * d[:-1]).sum(1), -1, 1)).sum()
            n = max(n, math.ceil(bend / (TURN / 24) - 1e-6))
        return self.at(np.linspace(t0, t1, min(n, MOST_SPANS) + 1)[1:-1])


def points(f: File, keys, scale: float) -> np.ndarray:
    out = np.array([f.triple(k) for k in keys], float).reshape(-1, 3) * scale
    if not (np.abs(out) < 1e7).all():
        raise damaged("a point outside any machine")
    return out


def spline(f: File, kind: str, args, scale: float):
    """A B-spline curve in any of the ways it may be written, or None."""
    if kind == "" and "B_SPLINE_CURVE" in args:
        degree, poles = args["B_SPLINE_CURVE"][:2]
        given = args.get("B_SPLINE_CURVE_WITH_KNOTS")
        form = " ".join(args)
        mults, knots = given[:2] if given else made_knots(form, degree, len(poles))
        weights = args.get("RATIONAL_B_SPLINE_CURVE", [[1.0] * len(poles)])[0]
    elif kind == "B_SPLINE_CURVE_WITH_KNOTS":
        degree, poles, mults, knots = args[1], args[2], args[6], args[7]
        weights = [1.0] * len(poles)
    elif kind in ("BEZIER_CURVE", "QUASI_UNIFORM_CURVE", "UNIFORM_CURVE"):
        degree, poles = args[1], args[2]
        mults, knots = made_knots(kind, degree, len(poles))
        weights = [1.0] * len(poles)
    else:
        return None
    full = knot_vector(mults, knots, degree, len(poles))
    weights = np.array(weights, float)
    if len(weights) != len(poles) or not (weights > 0).all():
        raise ValueError("a spline whose weights do not fit it")
    return BSpline(points(f, poles, scale), weights, full, degree)


def curve(f: File, key: int, scale: float, depth: int = 0):
    kind, args = f[key]
    if kind == "LINE":
        way = np.array(f.triple(f[args[2]][1][1]))
        return Line(points(f, [args[1]], scale)[0], way / np.linalg.norm(way))
    if kind == "CIRCLE" or kind == "ELLIPSE":
        origin, rot = frame(f, args[1], scale)
        a, b = args[2] * scale, args[-1] * scale
        if not (0 < a < 1e7 and 0 < b < 1e7):
            raise ValueError("a circle of no size")
        return Conic(origin, rot, a, b)
    if kind in ("SURFACE_CURVE", "SEAM_CURVE", "INTERSECTION_CURVE", "TRIMMED_CURVE") and depth < 4:
        return curve(f, args[1], scale, depth + 1)
    if kind == "POLYLINE":
        p = points(f, args[1], scale)
        knots = np.r_[0, np.arange(len(p)), len(p) - 1].astype(float)
        return BSpline(p, np.ones(len(p)), knots, 1)
    found = spline(f, kind, args, scale)
    if found is None:
        raise ValueError(f"a curve of kind {(kind or ' '.join(args)).lower().replace('_', ' ')}")
    return found
