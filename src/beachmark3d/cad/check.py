"""A second opinion on every face, worked out without its triangles.

The area of a face, and what it adds to the volume, are integrals over its surface inside its
edges. By Green's theorem they are integrals along those edges in (u, v), taken here straight
from the surface. The triangles laid on the face must say the same within what the chord
allows; if not, the part is read, but not surely.
"""

from __future__ import annotations

import math

import numpy as np

from .surfaces import Ball, Cone, Plane, Spline

_GAUSS = {n: np.polynomial.legendre.leggauss(n) for n in (2, 3, 4)}
MOST_SAMPLES = 1_500_000  # for one face


def _gauss(n, pieces):
    """Places and weights in [0, 1] of n-point Gauss rules on `pieces` equal parts."""
    x, w = _GAUSS[n]
    at = (np.arange(pieces)[:, None] + (x + 1) / 2) / pieces
    return at.ravel(), np.tile(w / 2 / pieces, pieces)


def _steps(s) -> tuple[float, float]:
    """How far in u and in v the surface may be trusted to be one smooth piece."""
    base = getattr(s, "base", None)
    if base is not None:
        return _steps(base)
    if isinstance(s, Spline):
        out = []
        for knots, degree in ((s.ku, s.du), (s.kv, s.dv)):
            spans = np.diff(np.unique(knots[degree : len(knots) - degree]))
            size = float(spans.sum())
            out.append(max(float(spans.min()), size / 300) / 2 if len(spans) else 1.0)
        return tuple(out)
    curve = getattr(s, "curve", None)
    if curve is not None:
        if hasattr(curve, "knots"):
            h = (curve.high - curve.low) / max(len(curve.h) - curve.degree, 1) / 2
        else:
            h = 0.5 if curve.period else math.inf
        return (h, math.inf) if hasattr(s, "way") else (0.5, h)
    if isinstance(s, Cone):
        return 0.5, math.inf
    return 0.5, 0.5


def _speeds(s, u, v):
    """The point and the two derivatives of a surface at (u, v)."""
    w = np.column_stack([u, v])
    out = [s.point(w)]
    for k in (0, 1):
        h = 1e-6 * (float(s.high[k] - s.low[k]) if isinstance(s, Spline) else 1.0)
        at = w.copy()
        if isinstance(s, Spline) and not s.period[k]:  # inside its own sides
            at[:, k] = np.clip(at[:, k], s.low[k] + h, s.high[k] - h)
        step = np.zeros(2)
        step[k] = h
        out.append((s.point(at + step) - s.point(at - step)) / (2 * h))
    return out


def _along(loop, turns, period, hu, hv):
    """Places on the sides of a loop in (u, v), with how far u and v go at each."""
    a = np.array(loop, float)
    end = a[0] + [turns[k] * (period[k] or 0.0) for k in (0, 1)]
    d = np.diff(np.vstack([a, end]), axis=0)
    pieces = (
        np.ceil(np.maximum(np.abs(d[:, 0]) / hu, np.abs(d[:, 1]) / hv) - 1e-9)
        .clip(1, 4000)
        .astype(int)
    )
    out = []
    for n in sorted(set(pieces.tolist())):
        chosen = pieces == n
        t, w = _gauss(3, int(n))
        at = a[chosen, None] + t[:, None] * d[chosen, None]
        out.append((at.reshape(-1, 2), (w[:, None] * d[chosen, None]).reshape(-1, 2)))
    return np.vstack([p for p, _ in out]), np.vstack([q for _, q in out])


def integrals(s, loops, origin, along_v: bool, start: float):
    """(area, flux about `origin`) over the inside of `loops`, each (uv, turns), signed as the
    loops run: positive for a loop that goes anticlockwise in (u, v). `start` is where the
    integration across begins: a pole, if the surface has one the loops go round.

    None where that would need more places than can be looked at."""
    hu, hv = _steps(s)
    places, moves = [], []
    for uv, turns in loops:
        p, d = _along(uv, turns, s.period, hu, hv)
        places.append(p)
        moves.append(d)
    p, d = np.vstack(places), np.vstack(moves)
    k = 0 if along_v else 1  # the direction integrated along the loops
    other = 1 - k
    reach = p[:, other] - start
    h = (hu, hv)[other]
    round_ = isinstance(s, Cone) and not s.slope and other == 1
    if round_:  # a cylinder: nothing changes along it, so the integral across is a product
        x, y = s.rot[:, 0], s.rot[:, 1]
        c = s.at - origin
        area = s.radius * reach
        flux = s.radius * (s.radius + np.cos(p[:, 0]) * (c @ x) + np.sin(p[:, 0]) * (c @ y))
        flux = flux * reach / 3
    else:
        pieces = np.ceil(np.abs(reach) / h - 1e-9).clip(1, 600).astype(int)
        if 4 * pieces.sum() > MOST_SAMPLES:
            return None
        area, flux = np.zeros(len(p)), np.zeros(len(p))
        for n in sorted(set(pieces.tolist())):
            chosen = np.flatnonzero(pieces == n)
            t, w = _gauss(4, int(n))
            for part in range(0, len(chosen), max(1, 40_000 // len(t))):
                i = chosen[part : part + max(1, 40_000 // len(t))]
                across = start + reach[i, None] * t
                along = np.repeat(p[i, k], len(t))
                u, v = (along, across.ravel()) if k == 0 else (across.ravel(), along)
                q, su, sv = _speeds(s, u, v)
                normal = np.cross(su, sv)
                size = np.linalg.norm(normal, axis=1).reshape(len(i), -1)
                out = ((q - origin) * normal).sum(1).reshape(len(i), -1) / 3
                area[i] = (size @ w) * reach[i]
                flux[i] = (out @ w) * reach[i]
    sign = -1.0 if along_v else 1.0
    return sign * float(area @ d[:, k]), sign * float(flux @ d[:, k])


def face(mesher, f, curved, points, tris, chord: float):
    """(whether the triangles of a face, their normals as the file has them, agree with it,
    what the surface itself adds to the volume about the origin).

    `curved` unrolls the loops of a face that bends: the same way the mesh does, but nothing
    else is shared with it.
    """
    s = f.surface
    corner = points[tris[f.start : f.end]]
    if not len(corner):
        return False, 0.0
    origin = corner.reshape(-1, 3).mean(0)
    a, b, c = (corner - origin).transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    size = np.sqrt((normal * normal).sum(1))
    mesh_area = float(size.sum()) / 2
    mesh_flux = float((a * normal).sum()) / 6
    sign = 1.0 if f.same else -1.0
    edge = sum(
        float(np.linalg.norm(np.diff(points[loop + loop[:1]], axis=0), axis=1).sum())
        for loop in f.loops
        if len(loop) > 1
    )
    loops = [(loop, uv) for loop, uv in zip(f.loops, f.uv or [], strict=False) if len(loop) > 1]
    if isinstance(s, Plane):
        area = flux = 0.0
        for _, uv in loops:
            x, y = np.array(uv, float).T
            area += float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2
        flux = area * float((s.at - origin) @ s.rot[:, 2]) / 3
        winding = False
    else:
        found = _bent(mesher, s, f.same, curved, loops, origin)
        if found is None:
            return False, 0.0
        area, flux, winding = found
    if not winding and area * sign < 0:
        # Edges written the wrong way round: which side of them is the face is still clear.
        area, flux = -area, -flux
    wide = max(float(np.ptp(corner.reshape(-1, 3), axis=0).max()), 1e-3)
    agrees = (
        abs(sign * mesh_area - area) <= 0.012 * mesh_area + 2 * chord * edge + 0.02
        and abs(mesh_flux - flux) <= 2.5 * chord * mesh_area + 0.3 * chord * edge * wide + 0.02
    )
    # Moved from the middle of the face to the origin, over which all faces can be added up.
    return agrees, flux + float(origin @ normal.sum(0)) / 6


def _bent(mesher, s, same, curved, loops, origin):
    if isinstance(s, Ball) and loops:
        p = mesher.points()
        s = s.clear_of(p[np.concatenate([loop for loop, _ in loops])])
        curved = type(curved)(mesher, s, same)
        loops = [(loop, s.flat(p[loop]).tolist()) for loop, _ in loops]
    unrolled = [curved.unroll(loop, uv)[1:] for loop, uv in loops]
    period = s.period
    winding = [n for n, (_, turns) in enumerate(unrolled) if turns[0] or turns[1]]
    along_v, start = True, None
    if winding:
        along_v = bool(unrolled[winding[0]][1][0])
        k = 0 if along_v else 1
        other = 1 - k
        if len(winding) == 1 and s.poles and k == 0:
            up = (unrolled[winding[0]][1][0] > 0) == same
            v = unrolled[winding[0]][0][0][1]
            side = [p for p in s.poles if (p > v) == up]
            if not side:
                return None
            start = side[0]
        elif len(winding) == 2 and period[other]:
            # Which way round the other direction the face lies.
            one, two = sorted(winding, key=lambda n: -unrolled[n][1][k])
            a, b = unrolled[one][0], unrolled[two][0]
            left = (1 if same else -1) * (1 if k == 0 else -1)
            gap = (b[0][other] - a[0][other]) * left % period[other]
            shift = a[0][other] + left * gap - b[0][other]
            moved = [[p[0] + shift * (other == 0), p[1] + shift * (other == 1)] for p in b]
            unrolled[two] = (moved, unrolled[two][1])
        elif len(winding) != 2:
            return None
    if start is None:
        start = (
            s.poles[0] if s.poles else (unrolled[0][0][0][1 if along_v else 0] if unrolled else 0.0)
        )
    closed = (period[0] and len(s.poles) == 2) or (period[0] and period[1])
    sign = 1 if same else -1
    if closed and not winding:
        x = [np.array(uv, float).T for uv, _ in unrolled]
        if all(sign * float(u @ np.roll(v, -1) - v @ np.roll(u, -1)) < 1e-7 for u, v in x):
            low, high = (min(s.poles), max(s.poles)) if s.poles else (0.0, period[1])
            box = [(0.0, low), (period[0], low), (period[0], high), (0.0, high)]
            unrolled.append((box[::sign], (0, 0)))
    if not unrolled:
        return None
    found = integrals(s, unrolled, origin, along_v, start)
    return None if found is None else (*found, bool(winding))
