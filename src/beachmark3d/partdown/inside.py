"""Where a part's shape tree is solid, worked out without a geometry kernel.

Lengths are mm, in the part's own axes. A closed mesh is answered by counting how often a
line from the point crosses it. Open meshes and lofts are not evaluated, but for a plain cone
such as a countersink: a point inside the box round one is unknown, and an answer that would
depend on it is None.

Inside this module a solid is a pair of flags for each point: surely in it, and possibly in it.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from ..cad.meshfile import unpack
from .shape import _box2, _box3, _outlines

_CHUNK = 200_000  # most point-edge pairs compared at once
_SPLIT = 16  # parts each interval round an edge is cut into, three times over


def inside(tree: dict, points: np.ndarray) -> np.ndarray | None:
    """Which points (n by 3) are solid, or None if that cannot be told for all of them."""
    sure, possible = _solid(tree, np.asarray(points, float))
    return None if (sure != possible).any() else sure


def region_inside(region: dict, points: np.ndarray) -> np.ndarray | None:
    """The same for a flat region and points n by 2."""
    sure, possible = _region(region, np.asarray(points, float))
    return None if (sure != possible).any() else sure


def stretches(test, low: float, high: float, step: float, lines: int = 1) -> list | None:
    """For each line, the intervals of t in [low, high] where `test` holds.

    `test(line, t)` takes matching arrays and answers for each pair, or None if it cannot.
    Intervals and gaps narrower than `step` may be missed.
    """
    count = max(2, min(2000, math.ceil((high - low) / step) + 1)) + 2
    step = (high - low) / (count - 3)
    t = np.linspace(low - step / 2, high + step / 2, count - 1)
    held = test(np.repeat(np.arange(lines), len(t)), np.tile(t, lines))
    if held is None:
        return None
    held = held.reshape(lines, len(t))
    # A line that holds at either end of the samples is closed off there.
    held = np.pad(held, ((0, 0), (1, 1)))
    t = np.concatenate([t[:1], t, t[-1:]])
    line, at = np.nonzero(held[:, 1:] != held[:, :-1])
    a, b, before = t[at], t[at + 1], held[line, at]
    shares = np.arange(1, _SPLIT) / _SPLIT
    for _ in range(3):  # close in on every edge at once, to keep the calls few
        cuts = a[:, None] + shares * (b - a)[:, None]
        held = test(np.repeat(line, len(shares)), cuts.ravel())
        if held is None:
            return None
        changed = np.column_stack([held.reshape(cuts.shape) != before[:, None], before | True])
        first, width = changed.argmax(axis=1), (b - a) / _SPLIT
        a, b = a + first * width, a + (first + 1) * width
    edges = np.clip((a + b) / 2, low, high)
    out: list[list] = [[] for _ in range(lines)]
    for i in range(0, len(edges), 2):
        if edges[i + 1] - edges[i] > 1e-4:
            out[line[i]].append((float(edges[i]), float(edges[i + 1])))
    return out


def extent(tree: dict, origin: np.ndarray, direction: np.ndarray) -> tuple[float, float]:
    """The range of (p - origin).direction over a box that holds the part."""
    box = _box3(tree)
    corners = np.array([[x, y, z] for x in box[:, 0] for y in box[:, 1] for z in box[:, 2]])
    along = (corners - origin) @ direction
    return float(along.min()), float(along.max())


def feature_boxes(node: dict) -> list[np.ndarray]:
    """The corners (8 by 3, in the part's axes) of a box round each separate outline of every
    solid in the tree: where the features are, so that a section can be sampled there."""
    op = node["op"]
    if op == "extrude":
        out = []
        for leaf, rot, at, sign, grow in _outlines(node["region"]):
            (x0, y0), (x1, y1) = _box2(leaf) + np.array([[-1.0], [1.0]]) * sign * grow
            flat = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) @ rot.T + at
            corners = [(*p, z) for p in flat for z in (0.0, node["height"])]
            out.append(_placed(node["frame"], np.array(corners)))
        return out
    if op in ("union", "intersect", "cut"):
        return [box for n in node["of"] for box in feature_boxes(n)]
    if op == "place":
        return [_placed(node["frame"], box) for box in feature_boxes(node["of"])]
    if op == "repeat":
        boxes = feature_boxes(node["of"])
        return [_placed(f, box) for f in node["frames"] for box in boxes]
    if op == "mirror":
        normal = np.array(node["normal"], float)
        size = np.linalg.norm(normal)
        normal, offset = normal / size, node.get("offset", 0) / size
        boxes = feature_boxes(node["of"])
        return [b - 2 * np.outer(b @ normal - offset, normal) for b in boxes]
    low, high = _box3(node)
    return [np.array([(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1])
                      for z in (low[2], high[2])])]  # fmt: skip


def round_taper(node: dict):
    """(frame, height, ring, centre, growth) of a loft from one ring of points to a ring of
    another size straight above it, as a countersink is drawn; None for any other loft.

    Such a loft is a cone: at the share s of its height the ring is 1 + s * growth times the
    first one about its centre.
    """
    sections = node.get("sections", [])
    if len(sections) != 2 or node.get("closed"):
        return None
    if any(len(s["loops"]) != 1 for s in sections):
        return None
    first, last = (np.array(s["frame"], float).reshape(3, 4) for s in sections)
    a, b = (np.array(s["loops"][0], float) for s in sections)
    step = (last[:, 3] - first[:, 3]) @ first[:, :3]
    if a.shape != b.shape or not np.allclose(first[:, :3], last[:, :3], atol=1e-6):
        return None
    if np.abs(step[:2]).max() > 1e-4 or abs(step[2]) < 1e-6:
        return None
    centre = a.mean(axis=0)
    radius = np.linalg.norm(a - centre, axis=1)
    # A square's corners lie on a circle too, so a circle also needs many points.
    if len(a) < 12 or np.ptp(radius) > 1e-3 or radius.min() < 1e-6:
        return None
    scale = float(np.linalg.norm(b - b.mean(axis=0), axis=1).mean() / radius.mean())
    if not np.allclose(b - centre, scale * (a - centre), atol=1e-3):
        return None
    return sections[0]["frame"], float(step[2]), a, centre, scale - 1


def _cone(taper: tuple, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    frame, height, ring, centre, growth = taper
    p = _local(frame, points)
    share = p[:, 2] / height
    scale = 1 + growth * share
    hit = (share >= 0) & (share <= 1) & (scale > 1e-9)
    hit[hit] = _in_polygon(ring, centre + (p[hit, :2] - centre) / scale[hit, None])
    return hit, hit


def _placed(frame: list, points: np.ndarray) -> np.ndarray:
    m = np.array(frame, float).reshape(3, 4)
    return points @ m[:, :3].T + m[:, 3]


# Solids


def _solid(node: dict, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    op = node["op"]
    if op == "extrude":
        return _extrude(node, points)
    if op == "revolve":
        return _revolve(node, points)
    if op == "sphere":
        x, y, z = _local(node["frame"], points).T
        hit = x * x + y * y + z * z <= node["r"] ** 2
        return hit, hit
    if op in ("union", "intersect", "cut"):
        return _combine(op, node["of"], points, _solid)
    if op == "place":
        return _solid(node["of"], _local(node["frame"], points))
    if op == "repeat":
        copies = [{"op": "place", "of": node["of"], "frame": f} for f in node["frames"]]
        return _combine("union", copies, points, _solid)
    if op == "mirror":
        normal = np.array(node["normal"], float)
        size = np.linalg.norm(normal)
        normal, offset = normal / size, node.get("offset", 0) / size
        flipped = points - 2 * np.outer(points @ normal - offset, normal)
        return _solid(node["of"], flipped)
    if op == "loft" and (taper := round_taper(node)):
        return _cone(taper, points)
    if op == "mesh" and (mesh := _mesh(node)):
        hit = mesh.holds(points)
        return hit, hit
    none = np.zeros(len(points), bool)
    if op not in ("loft", "mesh"):
        return none, ~none
    low, high = _box3(node)
    return none, ((points >= low - 1e-6) & (points <= high + 1e-6)).all(axis=1)


# A closed mesh

# The line that is followed from a point is +z of these axes, at a slant to anything that was
# drawn square, so that it does not run along an edge or a face.
_SLANT = np.linalg.qr(
    np.array([[1.0, 0.0131, 0.0072], [0.0093, 1.0, 0.0117], [0.0151, 0.0089, 1.0]])
)[0]


class _Mesh:
    """Triangles with a grid across the slanted line, to find those a line can cross."""

    def __init__(self, points: np.ndarray, triangles: np.ndarray):
        t = (points @ _SLANT)[triangles]
        self.a, self.u, self.v = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        self.low, self.high = t[..., :2].min((0, 1)), t[..., :2].max((0, 1))
        self.n = max(1, min(256, int(math.sqrt(len(t)))))
        self.size = np.maximum((self.high - self.low) / self.n, 1e-9)
        first, last = self.cell(t[..., :2].min(1)), self.cell(t[..., :2].max(1))
        wide, tall = (last - first + 1).T
        each = wide * tall
        which = np.repeat(np.arange(len(t)), each)
        k = np.arange(each.sum()) - np.repeat(np.cumsum(each) - each, each)
        x, y = first[which, 0] + k % wide[which], first[which, 1] + k // wide[which]
        order = np.argsort(x * self.n + y, kind="stable")
        self.triangle = which[order]
        self.start = np.searchsorted((x * self.n + y)[order], np.arange(self.n**2 + 1))

    def cell(self, flat: np.ndarray) -> np.ndarray:
        return np.clip((flat - self.low) / self.size, 0, self.n - 1).astype(int)

    def holds(self, points: np.ndarray) -> np.ndarray:
        p = points @ _SLANT
        out = np.zeros(len(p), bool)
        near = np.flatnonzero(((p[:, :2] >= self.low) & (p[:, :2] <= self.high)).all(axis=1))
        key = self.cell(p[near, :2]) @ [self.n, 1]
        count = self.start[key + 1] - self.start[key]
        for chunk in np.array_split(np.arange(len(near)), int(count.sum() // _CHUNK) + 1):
            each = count[chunk]
            point = np.repeat(np.arange(len(chunk)), each)
            offset = np.arange(each.sum()) - np.repeat(np.cumsum(each) - each, each)
            t = self.triangle[np.repeat(self.start[key[chunk]], each) + offset]
            d = p[near[chunk]][point] - self.a[t]
            u, v = self.u[t], self.v[t]
            det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
            flat = np.abs(det) < 1e-12
            det[flat] = 1
            s = (d[:, 0] * v[:, 1] - d[:, 1] * v[:, 0]) / det
            r = (u[:, 0] * d[:, 1] - u[:, 1] * d[:, 0]) / det
            above = s * u[:, 2] + r * v[:, 2] > d[:, 2]
            crossed = ~flat & (s >= 0) & (r >= 0) & (s + r <= 1) & above
            out[near[chunk]] = np.bincount(point[crossed], minlength=len(chunk)) % 2 == 1
        return out


def _mesh(node: dict) -> _Mesh | None:
    """The mesh of a node, or None where it is not closed and so has no inside."""
    if "v" in node:
        return _packed_mesh(node["v"], node["t"])
    return _closed_mesh(*unpack(node))


@lru_cache(maxsize=64)
def _packed_mesh(v: str, t: str) -> _Mesh | None:
    return _closed_mesh(*unpack({"v": v, "t": t}))


def _closed_mesh(points: np.ndarray, triangles: np.ndarray) -> _Mesh | None:
    if not len(triangles):
        return None
    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    n = len(points)
    there = np.sort(edges[:, 0] * n + edges[:, 1])
    back = np.sort(edges[:, 1] * n + edges[:, 0])
    # Every edge once each way.
    if not np.array_equal(there, back) or (np.diff(there) == 0).any():
        return None
    return _Mesh(points, triangles)


def _combine(op: str, nodes: list, points: np.ndarray, of) -> tuple[np.ndarray, np.ndarray]:
    sure, possible = of(nodes[0], points)
    sure, possible = sure.copy(), possible.copy()
    for node in nodes[1:]:
        # Only the points whose answer can still change are tried on the next one.
        open_ = ~sure if op == "union" else possible
        if not open_.any():
            break
        a, b = of(node, points[open_])
        if op == "union":
            sure[open_] |= a
            possible[open_] |= b
        elif op == "intersect":
            sure[open_] &= a
            possible[open_] &= b
        else:
            sure[open_] &= ~b
            possible[open_] &= ~a
    return sure, possible


def _local(frame: list, points: np.ndarray) -> np.ndarray:
    m = np.array(frame, float).reshape(3, 4)
    return (points - m[:, 3]) @ m[:, :3]  # a frame only turns and moves


def _extrude(node: dict, points: np.ndarray):
    p = _local(node["frame"], points)
    height = node["height"]
    share = p[:, 2] / height
    scale = 1 + (node.get("scale", 1) - 1) * share
    hit = (share >= 0) & (share <= 1) & (scale > 1e-9)
    flat = p[hit, :2] / scale[hit, None]
    if node.get("twist"):
        a = -np.radians(node["twist"]) * share[hit]
        c, s = np.cos(a), np.sin(a)
        x, y = flat.T
        flat = np.column_stack([c * x - s * y, s * x + c * y])
    else:
        # Outside the box round the outline nothing is solid, and finding that is cheap.
        low, high = _box2(node["region"])
        near = ((flat >= low - 1e-6) & (flat <= high + 1e-6)).all(axis=1)
        hit[hit] = near
        flat = flat[near]
    return _filled(node["region"], flat, hit)


def _revolve(node: dict, points: np.ndarray):
    x, y, z = _local(node["frame"], points).T
    angle = node.get("angle", 360)
    hit = np.ones(len(x), bool)
    if angle < 360:
        hit = np.degrees(np.arctan2(y, x)) % 360 <= angle
    flat = np.column_stack([np.hypot(x[hit], y[hit]), z[hit]])
    return _filled(node["region"], flat, hit)


def _filled(region: dict, flat: np.ndarray, hit: np.ndarray):
    """The region's answers put back among all the points; those not in `hit` are outside."""
    sure, possible = np.zeros_like(hit), np.zeros_like(hit)
    if len(flat):
        sure[hit], possible[hit] = _region(region, flat)
    return sure, possible


# Flat regions


def places(region: dict) -> list:
    """(x, y, turn) of each copy that a place or repeat region makes."""
    if region["op"] == "repeat":
        return region["places"]
    return [[*region.get("at", [0, 0]), region.get("turn", 0)]]


def _moved(points: np.ndarray, x: float, y: float, turn: float) -> np.ndarray:
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return (points - [x, y]) @ np.array([[c, -s], [s, c]])


def _region(region: dict, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    op = region["op"]
    if op == "circle":
        hit = np.linalg.norm(points - region.get("at", [0, 0]), axis=1) <= region["r"]
        return hit, hit
    if op == "polygon":
        hit = _in_polygon(np.array(region["points"], float), points)
        return hit, hit
    if op in ("union", "intersect", "cut"):
        return _combine(op, region["of"], points, _region)
    if op in ("place", "repeat"):
        found = [_region(region["of"], _moved(points, *p)) for p in places(region)]
        return tuple(np.any(flags, axis=0) for flags in zip(*found, strict=True))
    if op == "offset":
        return _offset(region, points)
    none = np.zeros(len(points), bool)
    return none, ~none


def _offset(region: dict, points: np.ndarray):
    of, by = region["of"], region["by"]
    sure, possible = _region(of, points)
    near = _edge_distance(of, points) <= abs(by)
    if of["op"] in ("circle", "polygon"):
        hit = sure | near if by >= 0 else sure & ~near
        return hit, hit
    # Of an outline made of several, only points clear of every edge are certain.
    return sure & ~near, possible | near


def _edge_distance(region: dict, points: np.ndarray) -> np.ndarray:
    """No farther than each point is from the outline of the region."""
    op = region["op"]
    if op == "circle":
        return np.abs(np.linalg.norm(points - region.get("at", [0, 0]), axis=1) - region["r"])
    if op == "polygon":
        a = np.array(region["points"], float)
        edge = np.roll(a, -1, axis=0) - a
        size = np.maximum((edge**2).sum(axis=1), 1e-18)
        out = []
        for chunk in _chunks(points, len(a)):
            away = chunk[:, None] - a
            share = np.clip((away * edge).sum(axis=2) / size, 0, 1)
            out.append(np.linalg.norm(away - share[..., None] * edge, axis=2).min(axis=1))
        return np.concatenate(out)
    if op in ("union", "intersect", "cut"):
        return np.min([_edge_distance(r, points) for r in region["of"]], axis=0)
    if op == "offset":
        return np.maximum(_edge_distance(region["of"], points) - abs(region["by"]), 0)
    return np.min(
        [_edge_distance(region["of"], _moved(points, *p)) for p in places(region)], axis=0
    )


def _chunks(points: np.ndarray, edges: int):
    size = max(1, _CHUNK // edges)
    return (points[i : i + size] for i in range(0, max(len(points), 1), size))


def _in_polygon(a: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Even-odd rule: an odd number of edges crossed by a ray towards +x."""
    b = np.roll(a, -1, axis=0)
    # With the points in order of y, those level with an edge are a run of them, so each
    # edge is compared with those alone: far less work for an outline of many short edges.
    order = np.argsort(points[:, 1])
    y = points[order, 1]
    first = np.searchsorted(y, np.minimum(a[:, 1], b[:, 1]))
    count = np.searchsorted(y, np.maximum(a[:, 1], b[:, 1])) - first
    edge = np.repeat(np.arange(len(a)), count)
    point = order[np.arange(len(edge)) - np.repeat(np.cumsum(count) - count - first, count)]
    ax, ay = a[edge].T
    bx, by = b[edge].T
    crossed = points[point, 0] < ax + (points[point, 1] - ay) * (bx - ax) / (by - ay)
    return np.bincount(point[crossed], minlength=len(points)) % 2 == 1
