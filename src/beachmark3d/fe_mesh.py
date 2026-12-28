"""Closed triangle surfaces for the stress analysis (`fe`): what is inside them, finer
copies of them, and the forces of a joint spread over the faces that would carry them.

Any units; `fe` works in mm and N.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def weld(points, triangles, tolerance: float = 1e-5) -> tuple[np.ndarray, np.ndarray]:
    """Corners within `tolerance` made one, and triangles with no area dropped."""
    points = np.asarray(points, float).reshape(-1, 3)
    triangles = np.asarray(triangles, np.int64).reshape(-1, 3)
    keys = np.round(points / tolerance).astype(np.int64)
    _, first, one = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    t = one.reshape(-1)[triangles]
    flat = (t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 2] == t[:, 0])
    return points[first], t[~flat]


def volume(points: np.ndarray, triangles: np.ndarray) -> float:
    a, b, c = (points - points.mean(0))[triangles].transpose(1, 0, 2)
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


def open_edges(triangles: np.ndarray) -> int:
    """How many edges are not run along as often one way as the other. None in a closed mesh."""
    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    way = np.where(edges[:, 0] < edges[:, 1], 1, -1)
    key = edges.min(1) * (int(triangles.max()) + 1) + edges.max(1)
    _, one = np.unique(key, return_inverse=True)
    return int(np.count_nonzero(np.bincount(one.reshape(-1), way)))


def normals_areas(points: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a, b, c = points[triangles].transpose(1, 0, 2)
    n = np.cross(b - a, c - a)
    size = np.linalg.norm(n, axis=1)
    return n / np.maximum(size, 1e-300)[:, None], size / 2


def inside_grid(points, triangles, xs, ys, zs) -> np.ndarray:
    """Which points (xs[i], ys[j], zs[k]) lie inside the closed surface: bool (i, j, k).

    Each column along z is crossed an odd number of times below an inside point.
    """
    # A hair off, so that no column runs along an edge or through a corner.
    size = float(np.ptp(points, axis=0).max())
    xs = xs + size * 1.3e-9
    ys = ys + size * 2.9e-9
    # Each triangle as the run of columns it covers in each row of x. An edge is met at the
    # same place from both of its triangles, so no column slips between them or counts twice.
    tri = points[triangles]
    order = np.argsort(tri[:, :, 0], axis=1, kind="stable")
    tri = tri[np.arange(len(tri))[:, None], order]  # corners by x
    i0 = np.searchsorted(xs, tri[:, 0, 0])
    rows = np.searchsorted(xs, tri[:, 2, 0]) - i0
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    rows = np.where(np.abs(n[:, 2]) > 1e-12 * np.linalg.norm(n, axis=1), rows, 0)
    flips = np.zeros((len(xs), len(ys), len(zs) + 1), np.int8)  # only odd or even matters
    which = np.repeat(np.arange(len(tri)), rows)
    i = i0[which] + np.arange(len(which)) - np.repeat(np.cumsum(rows) - rows, rows)
    x = xs[i]
    t = tri[which]

    def along(a, b):
        dx = t[:, b, 0] - t[:, a, 0]
        share = (x - t[:, a, 0]) / np.where(dx > 0, dx, 1.0)
        return t[:, a, 1] + share * (t[:, b, 1] - t[:, a, 1])

    one = along(0, 2)
    two = np.where(x < t[:, 1, 0], along(0, 1), along(1, 2))
    j0 = np.searchsorted(ys, np.minimum(one, two))
    count = np.searchsorted(ys, np.maximum(one, two)) - j0
    row = np.repeat(np.arange(len(which)), count)
    j = j0[row] + np.arange(len(row)) - np.repeat(np.cumsum(count) - count, count)
    which, i = which[row], i[row]
    a, normal = tri[which, 0], n[which]
    z = (
        a[:, 2]
        - (normal[:, 0] * (xs[i] - a[:, 0]) + normal[:, 1] * (ys[j] - a[:, 1])) / normal[:, 2]
    )
    np.add.at(flips, (i, j, np.searchsorted(zs, z)), np.int8(1))
    return (np.cumsum(flips[:, :, :-1], axis=2, dtype=np.int8) & 1).astype(bool)


def refine(points, triangles, longest: float, most: int = 400_000):
    """The same surface in triangles with no edge above `longest`, halving the longest."""
    points = np.asarray(points, float)
    triangles = np.asarray(triangles, np.int64)
    done = []
    while len(triangles):
        p = points[triangles]
        length = np.linalg.norm(p - np.roll(p, -1, axis=1), axis=2)  # edges 01, 12, 20
        split = length.max(1) > longest
        done.append(triangles[~split])
        t, k = triangles[split], length[split].argmax(1)
        if not len(t) or sum(map(len, done)) + 2 * len(t) > most:
            done.append(t)
            break
        rows = np.arange(len(t))
        a, b, c = t[rows, k], t[rows, (k + 1) % 3], t[rows, (k + 2) % 3]
        key = np.minimum(a, b) * len(points) + np.maximum(a, b)
        keys, one = np.unique(key, return_inverse=True)
        edges = np.stack(np.divmod(keys, len(points)), 1)
        mid = len(points) + one.reshape(-1)
        points = np.concatenate([points, points[edges].mean(1)])
        triangles = np.concatenate([np.stack([a, mid, c], 1), np.stack([mid, b, c], 1)])
    return points, np.concatenate(done)


def _inward(points, triangles):
    """Every edge between two faces that turns inwards: its two ends, the angle it turns by,
    and the two faces' widths across it."""
    n, _ = normals_areas(points, triangles)
    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    face = np.tile(np.arange(len(triangles)), 3)
    key = edges.min(1) * len(points) + edges.max(1)
    order = np.argsort(key, kind="stable")
    same = np.flatnonzero(key[order][1:] == key[order][:-1])
    one, two = order[same], order[same + 1]
    f, g = face[one], face[two]
    turn = np.arccos(np.clip(np.einsum("ij,ij->i", n[f], n[g]), -1, 1))
    # Inwards: the far corner of the second face lies in front of the first.
    far = triangles[g].sum(1) - edges[two].sum(1)
    ahead = np.einsum("ij,ij->i", points[far] - points[edges[one, 0]], n[f]) > 0
    ends = points[edges[one[ahead]]]  # (m, 2, 3)
    long = np.maximum(np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1), 1e-12)
    area = normals_areas(points, triangles)[1]
    widths = 2 * np.stack([area[f[ahead]], area[g[ahead]]], 1) / long[:, None]
    return ends, turn[ahead], widths


def _along(points, ends):
    """Points spread along edges, and which edge each is on."""
    if not len(ends):
        return np.zeros((0, 3)), np.zeros(0, int)
    length = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1)
    step = max(float(np.ptp(points, axis=0).max()) / 200, 1e-9)
    count = np.minimum(np.ceil(length / step).astype(int) + 1, 200)
    which = np.repeat(np.arange(len(ends)), count)
    at = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    share = (at / np.maximum(count[which] - 1, 1))[:, None]
    return ends[which, 0] * (1 - share) + ends[which, 1] * share, which


def inner_corners(points, triangles, angle: float = 40.0) -> np.ndarray:
    """Points along the edges where two faces meet in a sharp corner that turns inwards."""
    ends, turn, _ = _inward(points, triangles)
    return _along(points, ends[turn > np.radians(angle)])[0]


def rounded_corners(points, triangles, angle: float = 40.0):
    """Points on inner corners that are rounded, and the radius at each, judged from the
    facets: the wider of two neighbours over the angle between them."""
    ends, turn, widths = _inward(points, triangles)
    curved = (turn > np.radians(1)) & (turn <= np.radians(angle))
    at, which = _along(points, ends[curved])
    return at, (widths[curved].max(1) / turn[curved])[which]


def near(points: np.ndarray, cloud: np.ndarray, reach: float) -> np.ndarray:
    """Which of `points` lie within about `reach` of one of `cloud`."""
    if not len(cloud):
        return np.zeros(len(points), bool)
    size = reach / 2
    low = np.minimum(points.min(0), cloud.min(0)) - 2 * reach
    step = np.array([1, 1 << 20, 1 << 40], np.int64)
    taken = np.unique(np.floor((cloud - low) / size).astype(np.int64) @ step)
    r = range(-2, 3)
    round_ = np.array([(i, j, k) for i in r for j in r for k in r if i * i + j * j + k * k <= 6])
    taken = np.unique(taken[:, None] + round_ @ step)
    return np.isin(np.floor((points - low) / size).astype(np.int64) @ step, taken)


# Joint loads on faces


@dataclass
class Faces:
    """A surface as small pieces: centre, outward normal and area of each."""

    at: np.ndarray
    normal: np.ndarray
    area: np.ndarray


def faces(points, triangles) -> Faces:
    n, area = normals_areas(points, triangles)
    return Faces(points[triangles].mean(1), n, area)


@dataclass
class Patch:
    """The faces that take one load."""

    which: np.ndarray  # indices into Faces
    radius: float | None  # of the hole or pin; None for a spot on the surface
    hole: bool = False


def cylinder(f: Faces, point, axis, diameter: float | None = None, hole: bool | None = None):
    """The hole or pin around the line through `point` along `axis`, or None.

    `diameter` picks the nearest one to it; without it the smallest, a hole before a pin.
    """
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    rel = f.at - point
    along = rel @ axis
    out = rel - along[:, None] * axis
    r = np.linalg.norm(out, axis=1)
    outward = np.einsum("ij,ij->i", f.normal, out) / np.maximum(r, 1e-300)
    side = (np.abs(f.normal @ axis) < 0.2) & (np.abs(outward) > 0.96) & (r > 1e-6)
    u = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    found = []
    for is_hole in (True, False):
        here = np.flatnonzero(side & ((outward < 0) == is_hole))
        if not len(here):
            continue
        here = here[np.argsort(r[here])]
        jump = np.diff(r[here]) > 0.02 * r[here][1:] + 0.02
        for group in np.split(here, np.flatnonzero(jump) + 1):
            angle = np.arctan2(out[group] @ v, out[group] @ u)
            sectors = len(np.unique(((angle + np.pi) / (2 * np.pi) * 16).astype(int) % 16))
            radius = float(np.average(r[group], weights=f.area[group]))
            if sectors >= 11 and np.ptp(r[group]) <= 0.1 * radius + 0.1:
                found.append(Patch(group, radius, is_hole))
    if hole is not None and any(p.hole == hole for p in found):
        found = [p for p in found if p.hole == hole]
    if diameter:
        found = [p for p in found if abs(2 * p.radius - diameter) <= 0.25 * diameter]
        found.sort(key=lambda p: abs(2 * p.radius - diameter))
    else:
        found.sort(key=lambda p: (not p.hole, p.radius))
    return found[0] if found else None


def spot(f: Faces, point, reach: float) -> Patch:
    """The faces within `reach` of the nearest face to `point`."""
    d = np.linalg.norm(f.at - point, axis=1)
    return Patch(np.flatnonzero(d <= d.min() + reach), None)


def _cross_matrix(r: np.ndarray) -> np.ndarray:
    out = np.zeros((len(r), 3, 3))
    out[:, 0, 1], out[:, 0, 2], out[:, 1, 2] = -r[:, 2], r[:, 1], -r[:, 0]
    return out - out.transpose(0, 2, 1)


def even(at: np.ndarray, size: np.ndarray, point, force, moment) -> np.ndarray:
    """Forces on the pieces at `at`, weighted by `size`, that make up `force` and `moment`
    about `point`: an even part and one that grows with the distance from their middle."""
    centre = size @ at / size.sum()
    r = at - centre
    wrench = np.concatenate([force, moment + np.cross(point - centre, force)])
    one = np.broadcast_to(np.eye(3), (len(at), 3, 3))
    # Each piece's force is size * (a + b x r); B gives its wrench from that force.
    a = np.concatenate([one, -_cross_matrix(r)], axis=2)  # (m, 3, 6)
    b = np.concatenate([one, _cross_matrix(r)], axis=1)  # (m, 6, 3)
    system = np.einsum("m,mij,mjk->ik", size, b, a)
    scale = np.sqrt(np.einsum("m,mi,mi->", size, r, r) / size.sum()) or 1.0
    unit = np.array([1, 1, 1, 1 / scale, 1 / scale, 1 / scale])
    x = np.linalg.lstsq(system * np.outer(unit, unit), wrench * unit, rcond=1e-10)[0] * unit
    return size[:, None] * np.einsum("mij,j->mi", a, x)


def spread(f: Faces, patch: Patch, point, axis, force, moment) -> np.ndarray:
    """The force on each face of the patch that together make `force` and `moment` about
    `point`.

    On a hole or pin the force across the axis is a bearing pressure: it pushes on the half
    that faces it, as the cosine of the angle. What is left (along the axis, and the
    moments) is shared evenly over the whole of it.
    """
    at, area = f.at[patch.which], f.area[patch.which]
    force, moment = np.asarray(force, float), np.asarray(moment, float)
    out = np.zeros((len(at), 3))
    if patch.radius is not None and axis is not None:
        axis = np.asarray(axis, float) / np.linalg.norm(axis)
        across = force - (force @ axis) * axis
        size = np.linalg.norm(across)
        if size > 0:
            rel = at - point
            radial = rel - (rel @ axis)[:, None] * axis
            radial /= np.linalg.norm(radial, axis=1)[:, None]
            way = 1.0 if patch.hole else -1.0  # a pin pushes a hole out, a bush a pin in
            push = np.maximum(way * (radial @ across) / size, 0) * area
            bearing = way * push[:, None] * radial
            made = bearing.sum(0) @ across / size
            if made > 0:
                out = bearing * (size / made)
    rest = force - out.sum(0)
    turning = moment - np.cross(at - point, out).sum(0)
    return out + even(at, area, point, rest, turning)
