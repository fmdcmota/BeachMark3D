"""Flat cuts through a part drawn as triangles, and what each cut has to carry a load with.

The triangles are given in axes (x, y, z) of which x runs along the part, and are cut by
planes x = constant. Every edge of a cut has the material at its left, seen from +x, so
that areas and moments of area follow from the edges alone, and a hole counts against them.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

_SAME = 1e-7  # m: corners this close are one corner


class Solid:
    def __init__(self, points: np.ndarray, triangles: np.ndarray):
        points = np.asarray(points, float)
        _, first, one = np.unique(
            np.round(points / _SAME).astype(np.int64),
            axis=0,
            return_index=True,
            return_inverse=True,
        )
        t = one.reshape(-1)[np.asarray(triangles, int)]
        flat = (t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 2] == t[:, 0])
        self.points, self.triangles = points[first], t[~flat]

    def gap(self) -> str | None:
        """What keeps this from being one closed solid, or None."""
        t, n = self.triangles, len(self.points)
        if not len(t):
            return "it has no triangles"
        edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        way = np.where(edges[:, 0] < edges[:, 1], 1, -1)
        key = edges.min(axis=1) * n + edges.max(axis=1)
        _, one = np.unique(key, return_inverse=True)
        # Each edge is run along as often one way as the other.
        unmatched = int(np.count_nonzero(np.bincount(one.reshape(-1), way)))
        if unmatched:
            return f"its mesh is not closed ({unmatched} open edges)"
        label = np.arange(n)
        while True:
            low = label[t].min(axis=1)
            found = label.copy()
            np.minimum.at(found, t.ravel(), np.repeat(low, 3))
            found = found[found]
            if np.array_equal(found, label):
                break
            label = found
        a, b, c = (self.points - self.points.mean(axis=0))[t].transpose(1, 0, 2)
        volume = np.bincount(label[t[:, 0]], np.einsum("ij,ij->i", a, np.cross(b, c)))
        count = int((volume > 1e-12 * np.abs(volume).max()).sum())
        return f"it is {count} separate solids" if count > 1 else None

    def cut(self, x: float) -> Section | None:
        """The cut at `x`, or None where there is no material."""
        t = self.triangles
        above = self.points[:, 0] > x  # a corner on the plane counts as below it
        side = above[t]
        crossed = np.flatnonzero(side.any(axis=1) & ~side.all(axis=1))
        if not len(crossed):
            return None
        t, side = t[crossed], side[crossed]
        # The corner that is alone on its side of the plane, and the two others after it.
        alone = np.argmax(side != (side.sum(axis=1) >= 2)[:, None], axis=1)
        rows = np.arange(len(t))
        a, b, c = (t[rows, (alone + k) % 3] for k in range(3))
        up = above[a]
        # Going round a triangle that faces out, the material is at the left of the edge from
        # the side that rises through the plane to the side that falls through it.
        start = np.where(up[:, None], np.stack([a, b], 1), np.stack([c, a], 1))
        end = np.where(up[:, None], np.stack([c, a], 1), np.stack([a, b], 1))
        p, q = self._on(start, x), self._on(end, x)
        return _section(p, q, _loops(start, end, p))

    def _on(self, edge: np.ndarray, x: float) -> np.ndarray:
        """(y, z) where each edge (pair of corners) passes through the plane."""
        edge = np.sort(edge, axis=1)  # so that both triangles of an edge find the same point
        u, v = self.points[edge[:, 0]], self.points[edge[:, 1]]
        share = (x - u[:, 0]) / (v[:, 0] - u[:, 0])
        return u[:, 1:] + share[:, None] * (v[:, 1:] - u[:, 1:])


@dataclass
class Section:
    area: float
    centre: np.ndarray  # (y, z) of the centroid
    second: np.ndarray  # [[Syy, Syz], [Syz, Szz]] about the centroid: the integrals of y y, ...
    corners: np.ndarray  # (p, 2) the outermost points, from the centroid
    loops: list  # [(k, 2)] every closed outline, in (y, z)
    pieces: int  # outlines round material
    holes: int  # outlines round a void

    def depth(self, way: np.ndarray) -> float:
        """How far the cut reaches along the unit vector `way` of (y, z)."""
        return float(np.ptp(self.corners @ way))

    def rectangle(self) -> tuple[float, float] | None:
        """(long side, short side) of the rectangle it can be taken as in twist, or None.

        A solid cut in one piece, at most 3 to 1, that fills most of the rectangle with the
        same moments of area.
        """
        low, high = np.linalg.eigvalsh(self.second)
        short, long = np.sqrt(12 * low / self.area), np.sqrt(12 * high / self.area)
        if self.pieces != 1 or self.holes or long > 3 * short or self.area < 0.8 * long * short:
            return None
        return float(long), float(short)


def _section(p: np.ndarray, q: np.ndarray, loops: list) -> Section | None:
    """A cut from its edges p -> q, both (e, 2)."""
    middle = p.mean(axis=0)
    a, b = p - middle, q - middle
    w = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    area = w.sum() / 2
    if area <= 1e-12:  # m2, under a square micrometre
        return None
    centre = ((a + b) * w[:, None]).sum(axis=0) / (6 * area)
    a, b = a - centre, b - centre
    w = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    syy, szz = (w @ (a**2 + a * b + b**2)) / 12
    syz = w @ (a[:, 0] * b[:, 1] + 2 * a[:, 0] * a[:, 1] + 2 * b[:, 0] * b[:, 1]
               + b[:, 0] * a[:, 1]) / 24  # fmt: skip
    areas = [_area(loop - middle) for loop in loops]
    return Section(
        float(area),
        centre + middle,
        np.array([[syy, syz], [syz, szz]]),
        _hull(a),
        loops,
        sum(x > 1e-12 for x in areas),
        sum(x < -1e-12 for x in areas),
    )


def _area(loop: np.ndarray) -> float:
    next_ = np.roll(loop, -1, axis=0)
    return float(np.sum(loop[:, 0] * next_[:, 1] - loop[:, 1] * next_[:, 0]) / 2)


def _loops(start: np.ndarray, end: np.ndarray, p: np.ndarray) -> list:
    """The edges joined up end to end. The mesh is closed, so every one leads on."""
    begin = [tuple(sorted(e)) for e in start.tolist()]
    finish = [tuple(sorted(e)) for e in end.tolist()]
    at: dict[tuple, list[int]] = {}
    for i, key in enumerate(begin):
        at.setdefault(key, []).append(i)
    used = [False] * len(begin)
    loops = []
    for first in range(len(begin)):
        i, loop = first, []
        while i is not None and not used[i]:
            used[i] = True
            loop.append(i)
            waiting = at.get(finish[i], [])
            i = next((j for j in waiting if not used[j]), None)
        if len(loop) > 2:
            loops.append(_straightened(p[loop]))
    return loops


def _straightened(loop: np.ndarray) -> np.ndarray:
    """Without the points in the middle of a straight side."""
    before, after = loop - np.roll(loop, 1, axis=0), np.roll(loop, -1, axis=0) - loop
    turn = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
    size = np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1)
    keep = np.abs(turn) > 1e-6 * size
    return loop[keep] if keep.sum() > 2 else loop


def _hull(points: np.ndarray) -> np.ndarray:
    """The corners of the smallest outline round the points with no hollows."""
    pts = np.unique(np.round(points, 9), axis=0).tolist()  # sorted by y, then z

    def half(run):
        out: list = []
        for c in run:
            while len(out) > 1:
                a, b = out[-2], out[-1]
                cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
                if cross > 1e-9 * (abs(c[0] - a[0]) + abs(c[1] - a[1])) ** 2:
                    break
                out.pop()
            out.append(c)
        return out[:-1]

    return np.array(half(pts) + half(pts[::-1]) or pts)


def chords(loops: list, at: np.ndarray) -> np.ndarray:
    """For each y in `at`, the length of the line of that y which lies inside the outlines."""
    p = np.concatenate(loops)
    q = np.concatenate([np.roll(loop, -1, axis=0) for loop in loops])
    out = np.zeros(len(at))
    for i, y in enumerate(at):
        cross = (p[:, 0] > y) != (q[:, 0] > y)
        a, b = p[cross], q[cross]
        z = np.sort(a[:, 1] + (y - a[:, 0]) / (b[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))
        out[i] = np.sum(z[1::2] - z[: len(z) // 2 * 2 : 2])
    return out
