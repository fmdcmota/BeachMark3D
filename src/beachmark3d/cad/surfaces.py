"""The surfaces of a STEP file, each with its own two coordinates.

`flat` gives the (u, v) of points on the surface, `point` goes back, `period` says after how
far u and v come round again, and `poles` lists the values of v at which every u is one
point. The surface's own normal is du x dv, as STEP has it. Lengths are in mm.
"""

from __future__ import annotations

import math

import numpy as np

from . import curves
from .curves import TURN, angle_step, basis, knot_vector
from .step import frame
from .text import File


class Surface:
    period: tuple = (None, None)
    poles: tuple = ()
    plane = False
    straight = False  # along v nothing bends
    group = ""  # surfaces of one group have their (u, v) found all at once

    def steps(self, chord):
        return 1.0, None

    def normal(self, w) -> np.ndarray:
        h = 1e-5
        du = self.point(w + [h, 0]) - self.point(w - [h, 0])
        dv = self.point(w + [0, h]) - self.point(w - [0, h])
        n = np.cross(du, dv)
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]


class Placed(Surface):
    def __init__(self, at, rot):
        self.at, self.rot = at, rot  # columns x, y, z

    def local(self, p):
        return (p - self.at) @ self.rot

    def world(self, p):
        return p @ self.rot.T + self.at


class Plane(Placed):
    plane = True
    group = "plane"

    def flat(self, p):
        return self.local(p)[:, :2]

    def point(self, w):
        return self.at + w @ self.rot[:, :2].T


class Cone(Placed):
    """A cylinder where `slope`, the growth of the radius along the axis, is 0."""

    period = (TURN, None)
    straight = True
    group = "cone"

    def __init__(self, at, rot, radius, slope=0.0):
        super().__init__(at, rot)
        self.radius, self.slope = radius, slope
        self.poles = (-radius / slope,) if slope else ()

    def flat(self, p):
        q = self.local(p)
        return np.column_stack([np.arctan2(q[:, 1], q[:, 0]), q[:, 2]])

    def point(self, w):
        u, v = w.T
        r = self.radius + self.slope * v
        return self.world(np.column_stack([r * np.cos(u), r * np.sin(u), v]))

    def steps(self, chord):
        return angle_step(self.radius, chord), None

    def widest(self, v, chord):
        """For a cone, whose radius may be larger than at its frame."""
        return angle_step(float(np.abs(self.radius + self.slope * v).max()), chord)


class Ball(Placed):
    period = (TURN, None)
    poles = (-math.pi / 2, math.pi / 2)
    group = "ball"

    def __init__(self, at, rot, radius):
        super().__init__(at, rot)
        self.radius = radius

    def clear_of(self, points) -> Ball:
        """The same ball with its axis turned away from the edges, where it can be integrated."""
        on = (points - self.at) / self.radius
        k = np.arange(48)
        z = (k + 0.5) / 48  # half a ball of directions: the axis goes both ways
        turn = k * math.pi * (3 - math.sqrt(5))
        ways = np.column_stack(
            [np.sqrt(1 - z * z) * np.cos(turn), np.sqrt(1 - z * z) * np.sin(turn), z]
        )
        near = np.concatenate(
            [np.abs(on[i : i + 4000] @ ways.T).max(0)[None] for i in range(0, len(on), 4000)]
        )
        z = ways[np.argmin(near.max(0))]
        x = np.cross(z, np.eye(3)[np.argmin(np.abs(z))])
        x /= np.linalg.norm(x)
        return Ball(self.at, np.column_stack([x, np.cross(z, x), z]), self.radius)

    def flat(self, p):
        q = self.local(p)
        return np.column_stack(
            [np.arctan2(q[:, 1], q[:, 0]), np.arctan2(q[:, 2], np.hypot(q[:, 0], q[:, 1]))]
        )

    def point(self, w):
        u, v = w.T
        round_ = self.radius * np.cos(v)
        return self.world(
            np.column_stack([round_ * np.cos(u), round_ * np.sin(u), self.radius * np.sin(v)])
        )

    def steps(self, chord):
        s = angle_step(self.radius, chord / 2)  # bent both ways: the two bows add up
        return s, s


class Ring(Placed):
    period = (TURN, TURN)
    group = "ring"

    def __init__(self, at, rot, big, small):
        super().__init__(at, rot)
        self.big, self.small = big, small

    def flat(self, p):
        q = self.local(p)
        out = np.hypot(q[:, 0], q[:, 1]) - self.big
        return np.column_stack([np.arctan2(q[:, 1], q[:, 0]), np.arctan2(q[:, 2], out)])

    def point(self, w):
        u, v = w.T
        r = self.big + self.small * np.cos(v)
        return self.world(np.column_stack([r * np.cos(u), r * np.sin(u), self.small * np.sin(v)]))

    def steps(self, chord):
        return angle_step(abs(self.big) + self.small, chord), angle_step(self.small, chord)


def _range(curve, near):
    """Where to look on a curve that the points `near` lie beside."""
    if isinstance(curve, curves.Line):
        t = curve.param(near)
        spare = max(float(np.ptp(t)), 1.0)
        return float(t.min()) - spare, float(t.max()) + spare
    return curve.low, curve.high


class Swept(Surface):
    """A curve drawn along a direction: u along the curve, v along the direction."""

    straight = True

    def __init__(self, curve, way):
        self.curve, self.way = curve, way
        self.period = (curve.period, None)

    def point(self, w):
        return self.curve.at(w[:, 0]) + w[:, 1:] * self.way

    def _across(self, p):
        return p - np.outer(p @ self.way, self.way)

    def flat(self, p):
        low, high = _range(self.curve, p)
        u = curves.nearest(
            lambda t: self._across(self.curve.at(t)),
            low,
            high,
            bool(self.curve.period),
            self._across(p),
            getattr(self.curve, "samples", 256),
        )
        return np.column_stack([u, (p - self.curve.at(u)) @ self.way])

    def steps(self, chord):
        return _curve_step(self.curve, chord), None


class Turned(Placed):
    """A curve turned about the z axis of its frame: u is the angle, v along the curve."""

    def __init__(self, curve, at, rot):
        super().__init__(at, rot)
        self.curve = curve
        self.period = (TURN, curve.period)
        if not isinstance(curve, curves.Line):
            t = np.linspace(curve.low, curve.high, 401)
            r, _ = self._meridian(t).T
            self.reach = float(r.max())
            small = r < 1e-6 * max(self.reach, 1.0)
            self.poles = tuple(float(t[i]) for i in (0, -1) if small[i])
            wide = t[r.argmax()]
            a = self.local(curve.at(np.array([wide])))[0]
            self.zero = math.atan2(a[1], a[0])
        else:
            self.reach, self.zero = 1.0, 0.0

    def _meridian(self, t):
        q = self.local(self.curve.at(t))
        return np.column_stack([np.hypot(q[:, 0], q[:, 1]), q[:, 2]])

    def point(self, w):
        u, v = w.T
        q = self.local(self.curve.at(v))
        c, s = np.cos(u), np.sin(u)
        return self.world(
            np.column_stack([c * q[:, 0] - s * q[:, 1], s * q[:, 0] + c * q[:, 1], q[:, 2]])
        )

    def flat(self, p):
        q = self.local(p)
        want = np.column_stack([np.hypot(q[:, 0], q[:, 1]), q[:, 2]])
        low, high = _range(self.curve, p)
        v = curves.nearest(
            self._meridian,
            low,
            high,
            bool(self.curve.period),
            want,
            getattr(self.curve, "samples", 256),
        )
        a = self.local(self.curve.at(v))
        u = np.arctan2(q[:, 1], q[:, 0]) - np.arctan2(a[:, 1], a[:, 0])
        return np.column_stack([(u + math.pi) % TURN - math.pi, v])

    def steps(self, chord):
        return angle_step(self.reach, chord), _curve_step(self.curve, chord)


def _curve_step(curve, chord) -> float:
    """A step in a curve's parameter that stays within `chord` of it."""
    if isinstance(curve, curves.Conic):
        return angle_step(max(curve.a, curve.b), chord)
    if isinstance(curve, curves.Line):
        return 1.0
    n = 1 + len(curve.between(curve.low, curve.high, chord))
    return (curve.high - curve.low) / max(n, 1)


class Spline(Surface):
    def __init__(self, poles, weights, ku, kv, du, dv):
        self.h = np.concatenate([poles * weights[..., None], weights[..., None]], -1)
        self.ku, self.kv, self.du, self.dv = ku, kv, du, dv
        nu, nv = weights.shape
        self.period, self.poles = (None, None), ()
        self.low = np.array([ku[du], kv[dv]])
        self.high = np.array([ku[nu], kv[nv]])
        size = self.high - self.low
        self.grid = [min(max(24, 3 * n), 90) for n in (nu, nv)]
        self.period, self.poles = (None, None), ()
        for k in (0, 1):  # whether the two sides meet, and whether a side is one point
            other = np.linspace(self.low[1 - k], self.high[1 - k], 17)
            w = np.empty((2, 17, 2))
            w[:, :, 1 - k] = other
            w[0, :, k], w[1, :, k] = self.low[k], self.high[k]
            a, b = self.point(w[0]), self.point(w[1])
            if np.linalg.norm(a - b, axis=1).max() < 1e-3:
                period = list(self.period)
                period[k] = float(size[k])
                self.period = tuple(period)
            if k == 1:
                self.poles = tuple(
                    float(end[0, 1])
                    for end, p in ((w[0], a), (w[1], b))
                    if np.ptp(p, axis=0).max() < 1e-5
                )

    def pinched_u(self) -> bool:
        """Whether a side along v is one point: then u and v are better changed round."""
        v = np.linspace(self.low[1], self.high[1], 9)
        for u in (self.low[0], self.high[0]):
            p = self.point(np.column_stack([np.full(9, u), v]))
            if np.ptp(p, axis=0).max() < 1e-5:
                return True
        return False

    def point(self, w):
        w = np.array(w, float)
        for k in (0, 1):
            if self.period[k]:
                w[:, k] = self.low[k] + (w[:, k] - self.low[k]) % self.period[k]
        nu, nv = self.h.shape[:2]
        i, a = basis(self.ku, self.du, nu, w[:, 0])
        j, b = basis(self.kv, self.dv, nv, w[:, 1])
        near = self.h[
            i[:, None, None] + np.arange(self.du + 1)[:, None],
            j[:, None, None] + np.arange(self.dv + 1),
        ]
        h = np.einsum("ni,nj,nijk->nk", a, b, near)
        return h[:, :3] / h[:, 3:]

    def flat(self, p):
        """The nearest place on the surface: from the best of a grid, then by Gauss-Newton."""
        g = np.stack(
            np.meshgrid(
                *[np.linspace(self.low[k], self.high[k], self.grid[k]) for k in (0, 1)],
                indexing="ij",
            ),
            -1,
        ).reshape(-1, 2)
        on = self.point(g)
        size = max(1, 200_000 // len(g))
        w = g[
            np.concatenate(
                [
                    ((p[i : i + size, None] - on[None]) ** 2).sum(-1).argmin(1)
                    for i in range(0, len(p), size)
                ]
            )
        ]
        w = self._close_in(w, p)
        # A surface that comes back near itself (a coil, a thread) can lead the search to the
        # wrong turn: for points left off it, start again from each of the other near places.
        off = ((self.point(w) - p) ** 2).sum(1)
        poor = np.flatnonzero(off > 1e-4)
        for i in range(0, len(poor), size):
            some = poor[i : i + size]
            d = ((p[some, None] - on[None]) ** 2).sum(-1).reshape(len(some), *self.grid)
            dip = np.ones(d.shape, bool)
            for axis in (1, 2):
                for by in (1, -1):
                    dip &= d <= np.roll(d, by, axis)
            order = np.where(dip, d, np.inf).reshape(len(some), -1).argsort(1)[:, :12]
            for k in range(order.shape[1]):
                left = np.flatnonzero(off[some] > 1e-4)
                if not len(left):
                    break
                trial = self._close_in(g[order[left, k]], p[some[left]])
                worth = ((self.point(trial) - p[some[left]]) ** 2).sum(1)
                better = worth < off[some[left]]
                w[some[left[better]]] = trial[better]
                off[some[left[better]]] = worth[better]
        return w

    def _close_in(self, w, p):
        span = self.high - self.low
        h = 1e-6 * span
        for _ in range(16):
            q = self.point(w)
            in_u = np.where(w[:, :1] + h[0] > self.high[0], -1.0, 1.0)
            in_v = np.where(w[:, 1:] + h[1] > self.high[1], -1.0, 1.0)
            su = (self.point(w + in_u * [h[0], 0]) - q) / (in_u * h[0])
            sv = (self.point(w + in_v * [0, h[1]]) - q) / (in_v * h[1])
            d = p - q
            a, b, c = (su * su).sum(1), (su * sv).sum(1), (sv * sv).sum(1)
            e, f = (su * d).sum(1), (sv * d).sum(1)
            det = a * c - b * b
            good = det > 1e-12 * np.maximum(a * c, 1e-300)
            det = np.where(good, det, 1.0)
            # Where one way leads nowhere (a pole), move the other way only.
            move_u = np.where(good, (c * e - b * f) / det, e / np.maximum(a, 1e-12))
            move_v = np.where(good, (a * f - b * e) / det, f / np.maximum(c, 1e-12))
            move = np.clip(np.column_stack([move_u, move_v]), -span / 8, span / 8)
            w = w + move
            for k in (0, 1):
                if self.period[k]:
                    w[:, k] = self.low[k] + (w[:, k] - self.low[k]) % self.period[k]
                else:
                    w[:, k] = np.clip(w[:, k], self.low[k], self.high[k])
            if np.abs(move / span).max() < 1e-9:
                break
        return w

    def steps(self, chord):
        """From how far the surface bows between points of a grid."""
        out = []
        # Looked at in every span between knots, so that no bump lies between the samples.
        spans = [max(len(np.unique(knots)) - 1, 1) for knots in (self.ku, self.kv)]
        for k in (0, 1):
            n = min(max(33, 8 * spans[k] + 1), 401)
            m = min(max(5, 4 * spans[1 - k] + 1), 101)
            line = np.linspace(self.low[k], self.high[k], n)
            w = np.empty((m, n, 2))
            w[:, :, k] = line
            w[:, :, 1 - k] = np.linspace(self.low[1 - k], self.high[1 - k], m)[:, None]
            q = self.point(w.reshape(-1, 2)).reshape(m, n, 3)
            bow = np.linalg.norm(q[:, 1:-1] - (q[:, :-2] + q[:, 2:]) / 2, axis=2).max()
            span = 2 * (line[1] - line[0])  # which bows by `bow`, and the bow goes with its square
            step = span * math.sqrt(chord / max(bow, 1e-12))
            size = self.high[k] - self.low[k]
            out.append(min(max(step, size / 400), size / 4 if bow > 1e-6 else size))
        return out


class Offset(Surface):
    """Every point of a surface moved by `by` along its normal."""

    def __init__(self, base, by):
        self.base, self.by = base, by
        self.period, self.poles = base.period, base.poles

    def point(self, w):
        return self.base.point(w) + self.by * self.base.normal(w)

    def flat(self, p):
        w = self.base.flat(p)
        for _ in range(6):
            w = self.base.flat(p - self.by * self.base.normal(w))
        return w

    def steps(self, chord):
        return self.base.steps(chord)


def offset(base, by: float):
    """The offset of a simple surface is one of its own kind."""
    if isinstance(base, Plane):
        return Plane(base.at + by * base.rot[:, 2], base.rot)
    if isinstance(base, Cone):
        k = math.hypot(1.0, base.slope)
        return Cone(base.at - by * base.slope / k * base.rot[:, 2], base.rot,
                    base.radius + by / k, base.slope)  # fmt: skip
    if isinstance(base, Ball) and base.radius + by > 0:
        return Ball(base.at, base.rot, base.radius + by)
    if isinstance(base, Ring) and base.small + by > 0:
        return Ring(base.at, base.rot, base.big, base.small + by)
    return Offset(base, by)


def _swept(curve, way):
    """A line drawn along is a plane, and a circle drawn along its axis a cylinder."""
    if isinstance(curve, curves.Line):
        z = np.cross(curve.way, way)
        z = z / np.linalg.norm(z)
        return Plane(curve.origin, np.column_stack([curve.way, np.cross(z, curve.way), z]))
    if isinstance(curve, curves.Conic) and abs(curve.a - curve.b) < 1e-9:
        if abs(abs(curve.rot[:, 2] @ way) - 1) < 1e-9:
            return Cone(curve.origin, curve.rot, curve.a)
    return Swept(curve, way)


def _turned(curve, at, rot):
    """A line turned about an axis that it meets or runs beside is a cylinder, cone or plane."""
    z = rot[:, 2]
    if isinstance(curve, curves.Line):
        off = curve.origin - at
        along = curve.way @ z
        if abs(np.linalg.det(np.column_stack([off, curve.way, z]))) < 1e-6:
            t = curve.param(at[None])[0]  # beside the axis, to set the frame by
            foot = curve.origin + (t + 1.0) * curve.way - at
            x = foot - (foot @ z) * z
            r = np.linalg.norm(x)
            if r > 1e-9:
                x = x / r
                turned = np.column_stack([x, np.cross(z, x), z])
                centre = at + ((curve.origin + (t + 1.0) * curve.way - at) @ z) * z
                if abs(along) < 1e-9:
                    return Plane(centre, turned)
                slope = (curve.way @ x) / along
                return Cone(centre, turned, float(r), float(slope) if abs(slope) > 1e-9 else 0.0)
    return Turned(curve, at, rot)


def surface(f: File, key: int, scale: float, angle: float, chord: float, depth: int = 0):
    """(surface, whether its normal is that of the STEP surface), or None for an unknown kind."""
    kind, args = f[key]
    if kind == "PLANE":
        return Plane(*frame(f, args[1], scale)), True
    if kind == "CYLINDRICAL_SURFACE":
        return Cone(*frame(f, args[1], scale), _size(args[2] * scale)), True
    if kind == "CONICAL_SURFACE":
        slope = math.tan(args[3] * angle)
        return Cone(*frame(f, args[1], scale), args[2] * scale, slope), True
    if kind == "SPHERICAL_SURFACE":
        return Ball(*frame(f, args[1], scale), _size(args[2] * scale)), True
    if kind in ("TOROIDAL_SURFACE", "DEGENERATE_TOROIDAL_SURFACE"):
        at, rot = frame(f, args[1], scale)
        return Ring(at, rot, args[2] * scale, _size(args[3] * scale)), True
    if depth > 3:
        return None
    if kind == "CURVE_BOUNDED_SURFACE":
        return surface(f, args[1], scale, angle, chord, depth + 1)
    if kind == "RECTANGULAR_TRIMMED_SURFACE":
        made = surface(f, args[1], scale, angle, chord, depth + 1)
        if made is None:
            return None
        return made[0], made[1] != ((args[6] == "F") != (args[7] == "F"))
    if kind == "OFFSET_SURFACE":
        base = surface(f, args[1], scale, angle, chord, depth + 1)
        if base is None:
            return None
        return offset(base[0], args[2] * scale * (1 if base[1] else -1)), base[1]
    if kind == "SURFACE_OF_LINEAR_EXTRUSION":
        curve = curves.curve(f, args[1], scale)
        way = np.array(f.triple(f[args[2]][1][1]))
        way = way / np.linalg.norm(way)
        made = _swept(curve, way)
        # A curve trimmed the other way round turns the surface's outside round with it.
        return made, _agrees(made, Swept(curve, way), curve) != curves.turned(f, args[1])
    if kind == "SURFACE_OF_REVOLUTION":
        curve = curves.curve(f, args[1], scale)
        at, rot = frame(f, args[2], scale)
        made = _turned(curve, at, rot)
        back = curves.turned(f, args[1])
        if isinstance(made, Turned):
            return made, not back
        return made, _agrees(made, Turned(curve, at, rot), curve) != back
    return _spline_surface(f, kind, args, scale)


def _size(value: float) -> float:
    if not 0 < value < 1e7:
        raise ValueError("a surface of no size")
    return value


def _agrees(made, written, curve) -> bool:
    """Whether a simpler surface put in the place of a written one faces the same way."""
    if isinstance(curve, curves.Line):
        t = curve.param(made.at[None]) + 1.0
    else:
        t = np.array([curve.low + 0.3 * (curve.high - curve.low)])
    w = np.array([[t[0], 0.0]]) if isinstance(written, Swept) else np.array([[0.0, t[0]]])
    n = written.normal(w)[0]
    mine = made.normal(made.flat(written.point(w)))[0]
    return bool(n @ mine > 0)


def _spline_surface(f: File, kind: str, args, scale: float):
    if kind == "" and "B_SPLINE_SURFACE" in args:
        du, dv, poles = args["B_SPLINE_SURFACE"][:3]
        given = args.get("B_SPLINE_SURFACE_WITH_KNOTS")
        form = " ".join(args)
        weights = args.get("RATIONAL_B_SPLINE_SURFACE", [None])[0]
    elif kind == "B_SPLINE_SURFACE_WITH_KNOTS":
        du, dv, poles = args[1:4]
        given, weights, form = args[8:12], None, kind
    elif kind in ("BEZIER_SURFACE", "QUASI_UNIFORM_SURFACE", "UNIFORM_SURFACE"):
        du, dv, poles = args[1:4]
        given, weights, form = None, None, kind
    else:
        return None
    nu, nv = len(poles), len(poles[0])
    if nu * nv > curves.MOST_POLES or any(len(row) != nv for row in poles):
        raise ValueError("a spline of a size that cannot be read")
    if given:
        mu, mv, ku, kv = given[:4]
    else:
        mu, ku = curves.made_knots(form, du, nu)
        mv, kv = curves.made_knots(form, dv, nv)
    ku = knot_vector(mu, ku, du, nu)
    kv = knot_vector(mv, kv, dv, nv)
    net = curves.points(f, [p for row in poles for p in row], scale).reshape(nu, nv, 3)
    weights = np.ones((nu, nv)) if weights is None else np.array(weights, float)
    if weights.shape != (nu, nv) or not (weights > 0).all():
        raise ValueError("a spline whose weights do not fit it")
    made = Spline(net, weights, ku, kv, du, dv)
    if made.pinched_u() and not made.poles:
        return Spline(net.transpose(1, 0, 2), weights.T, kv, ku, dv, du), False
    return made, True
