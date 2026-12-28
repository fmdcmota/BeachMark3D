"""The solids in a Partdown part, described as a tree of simple shapes.

No booleans are computed here: the tree says what to join and what to remove, and the
browser does it. Lengths in the tree are mm. Cylinders are SI. A step that cannot be
described is skipped and reported as a gap, so the rest of the part is still drawn.
"""

from __future__ import annotations

import math
import re
import struct
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..units import ANGLE, LENGTH, NONE, Quantity
from .expressions import Parser, evaluate, make_frame, place, si
from .part import _PLANES, Budget, face_x, part_file, read_part
from .tokens import load, tokens

CHORD = 0.02  # mm, largest gap between a curve and the straight pieces drawn for it
MAX_TURN = 96  # straight pieces in a full turn
MOST_CIRCLES = 5000
MOST_COPIES = 2000  # solids that one copy or combination of steps may unroll to
MOST_OUTLINES = 20000  # outlines that a whole solid may unroll to
MOST_POINTS = 500_000  # polygon corners that an outline or a solid may unroll to
OVERSHOOT = 0.002  # mm a cut starts outside the face, so that no skin is left
RING_WALL = 2.5  # modules of a ring gear beyond its teeth, where no outer size is given
# Tapping drill for each coarse metric thread.
PILOT = {
    "M2": 1.6,
    "M2.5": 2.05,
    "M3": 2.5,
    "M4": 3.3,
    "M5": 4.2,
    "M6": 5.0,
    "M8": 6.8,
    "M10": 8.5,
    "M12": 10.2,
    "M16": 14.0,
    "M20": 17.5,
}
ROLES = ("top", "bottom", "start", "end", "left", "right", "front", "back", "floor")
OUTWARD = {
    "top": (0, 0, 1),
    "bottom": (0, 0, -1),
    "left": (-1, 0, 0),
    "right": (1, 0, 0),
    "front": (0, -1, 0),
    "back": (0, 1, 0),
}
# Lines that describe the part but never change its solid.
QUIET = (
    "param material mass com bought made or color colour frame sketch use let "
    "check designation track"
).split()


@dataclass
class ShapeGap:
    what: str
    line: int
    effect: str


@dataclass
class Cylinder:
    origin: np.ndarray
    axis: np.ndarray
    radius: float
    start: float
    end: float
    hole: bool
    feature: str


@dataclass
class Shape:
    tree: dict | None = None
    gaps: list[ShapeGap] = field(default_factory=list)
    cylinders: list[Cylinder] = field(default_factory=list)
    complete: bool = True
    color: str | None = None
    volume: float | None = None  # measured by the browser


class Unsupported(ValueError):
    """A step that is understood to be there but cannot be described.

    With `effect`, the message names the missing thing; without, it says why the step failed.
    """

    def __init__(self, message: str, effect: str = ""):
        super().__init__(message)
        self.effect = effect


@dataclass
class Frame3:
    """A placement in mm: columns of `rot` are the local x, y and z."""

    rot: np.ndarray
    at: np.ndarray

    def point(self, p) -> np.ndarray:
        return self.at + self.rot @ np.asarray(p, float)

    def flat(self) -> list[float]:
        return _clean(np.column_stack([self.rot, self.at]).ravel())


@dataclass
class Feature:
    action: str  # add, cut or keep
    nodes: list
    cylinders: list
    box: np.ndarray | None = None
    caps: dict = field(default_factory=dict)  # role -> (outward normal, point, sketch x)
    edges: bool = False  # a fillet or chamfer: stands for the body and adds nothing of its own


@dataclass
class Sketch:
    frame: Frame3 | None = None
    region: dict | None = None
    why: str = ""
    lost: str = ""  # something in the sketch that was left out


def _clean(values) -> list[float]:
    out = []
    for v in values:
        v = float(v)
        if not math.isfinite(v):
            raise ValueError("a size is not a finite number")
        out.append(round(v, 5) + 0.0)
    return out


def _unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    size = np.linalg.norm(v)
    if size < 1e-9:
        raise ValueError("a direction has no length")
    return v / size


def _mm(value) -> float:
    out = si(value, LENGTH) * 1000
    if not math.isfinite(out) or abs(out) > 1e8:
        raise ValueError("a length is not a usable number")
    return out


def _deg(value) -> float:
    return math.degrees(si(value, ANGLE))


def _number(value) -> float:
    return si(value, NONE)


def _count(value, most: int = 1000) -> int:
    # `long / 40` is a length in Partdown's units; as a count it is its number of millimetres.
    n = _mm(value) if getattr(value, "dims", None) == LENGTH else _number(value)
    if not (math.isfinite(n) and 0 <= n <= most and abs(n - round(n)) < 1e-6):
        raise ValueError(f"a count must be a whole number up to {most}")
    return int(round(n))


class _Parser(Parser):
    """Sketches also combine regions with `&`, which binds like `*`."""

    def term(self) -> tuple:
        node = self.unary()
        while self.peek() in ("*", "/", "&"):
            node = ("bin", self.take()[1], node, self.unary())
        return node


# --------------------------------------------------------------------------- curves (mm)


def _segments(radius: float, sweep: float = 2 * math.pi) -> int:
    """Straight pieces for an arc, to the chord error and at most MAX_TURN a turn."""
    step = 2 * math.acos(max(1 - CHORD / max(abs(radius), 1e-6), 0.0))
    step = min(max(step, 2 * math.pi / MAX_TURN), math.pi / 6)
    return max(2, math.ceil(abs(sweep) / step - 1e-9))


def _arc(centre, radius: float, start: float, sweep: float) -> np.ndarray:
    a = start + np.linspace(0, sweep, _segments(radius, sweep) + 1)
    return np.asarray(centre, float) + radius * np.column_stack([np.cos(a), np.sin(a)])


def _arc_through(a, m, b) -> np.ndarray:
    d = 2 * ((m[0] - a[0]) * (b[1] - a[1]) - (m[1] - a[1]) * (b[0] - a[0]))
    if abs(d) < 1e-9:
        return np.array([a, m, b])
    u, v = m - a, b - a
    centre = a + np.array([v[1] * (u @ u) - u[1] * (v @ v), u[0] * (v @ v) - v[0] * (u @ u)]) / d
    angle = [math.atan2(*(p - centre)[::-1]) for p in (a, m, b)]
    turn = 2 * math.pi
    sweep, via = (angle[2] - angle[0]) % turn, (angle[1] - angle[0]) % turn
    if via > sweep:
        sweep -= turn
    return _arc(centre, float(np.linalg.norm(a - centre)), angle[0], sweep)


def _arc_to(a, b, centre, ccw: bool) -> np.ndarray:
    r = float(np.linalg.norm(a - centre))
    if r < 1e-9 or abs(np.linalg.norm(b - centre) - r) > 1e-3 * max(r, 1):
        raise ValueError("the arc ends are not the same distance from its centre")
    start = math.atan2(*(a - centre)[::-1])
    sweep = (math.atan2(*(b - centre)[::-1]) - start) % (2 * math.pi)
    if sweep < 1e-9:
        sweep = 2 * math.pi
    return _arc(centre, r, start, sweep if ccw else sweep - 2 * math.pi)


def _arc_radius(a, b, radius: float, ccw: bool) -> np.ndarray:
    chord = b - a
    half = np.linalg.norm(chord) / 2
    if half < 1e-9 or radius < half * (1 - 1e-6):
        raise ValueError("the arc radius is smaller than half the distance between its ends")
    left = np.array([-chord[1], chord[0]]) / (2 * half)
    rise = math.sqrt(max(radius**2 - half**2, 0))
    return _arc_to(a, b, (a + b) / 2 + left * (rise if ccw else -rise), ccw)


def _spline(points: np.ndarray, start=None, end=None) -> np.ndarray:
    """A centripetal cubic through the points, sampled. Closed if the ends meet."""
    keep = [points[0]]
    for p in points[1:]:
        if np.linalg.norm(p - keep[-1]) > 1e-9:
            keep.append(p)
    p = np.array(keep)
    n = len(p) - 1
    if n < 1 or n > 2000:
        raise ValueError("a spline needs two or more separate points")
    closed = n > 2 and np.linalg.norm(p[0] - p[-1]) < 1e-6
    if n == 1 and start is None and end is None:
        return p
    h = np.sqrt(np.linalg.norm(np.diff(p, axis=0), axis=1))
    d = np.diff(p, axis=0) / h[:, None]
    a, b = np.zeros((n + 1, n + 1)), np.zeros((n + 1, p.shape[1]))
    for i in range(1, n):
        a[i, i - 1 : i + 2] = h[i], 2 * (h[i - 1] + h[i]), h[i - 1]
        b[i] = 3 * (h[i] * d[i - 1] + h[i - 1] * d[i])
    if closed:
        a[0, 0], a[0, n], b[0] = 1, -1, 0
        a[n, n - 1], a[n, 0], a[n, 1] = h[0], 2 * (h[n - 1] + h[0]), h[n - 1]
        a[n, n - 1] = h[0]
        b[n] = 3 * (h[0] * d[n - 1] + h[n - 1] * d[0])
    else:
        for row, tangent, slope in ((0, start, d[0]), (n, end, d[-1])):
            if tangent is not None:
                a[row, row] = 1
                b[row] = _unit(tangent) * np.linalg.norm(slope)
                continue
            i, j, k = (0, 1, 2) if row == 0 else (n, n - 1, n - 2)
            s0, s1 = (0, 1) if row == 0 else (n - 1, n - 2)
            if n == 1:
                a[row, i], a[row, j], b[row] = 2, 1, 3 * d[0]
            elif n == 2:
                a[row, i], a[row, j], b[row] = 1, 1, 2 * d[s0]
            else:
                h0, h1 = h[s0], h[s1]
                a[row, i], a[row, j] = h1, h0 + h1
                b[row] = ((h0 + 2 * (h0 + h1)) * h1 * d[s0] + h0**2 * d[s1]) / (h0 + h1)
    m = np.linalg.solve(a, b) if closed else _tridiagonal(a, b)
    out = [p[0]]
    for i in range(n):
        step = h[i]
        c2 = (3 * d[i] - 2 * m[i] - m[i + 1]) / step
        c3 = (m[i] + m[i + 1] - 2 * d[i]) / step**2
        bend = max(np.linalg.norm(2 * c2), np.linalg.norm(2 * c2 + 6 * c3 * step))
        chord = d[i] * step
        swing = max(_between(m[i], chord), _between(m[i + 1], chord))
        pieces = max(math.sqrt(bend * step**2 / (8 * CHORD)), swing / math.radians(8))
        pieces = min(max(math.ceil(pieces), 1), 48)
        for t in np.linspace(0, step, pieces + 1)[1:]:
            out.append(p[i] + m[i] * t + c2 * t**2 + c3 * t**3)
    return np.array(out)


def _tridiagonal(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Solve a tridiagonal system; a dense solver is far slower on a long spline."""
    low, diag, up = np.append(0, np.diag(a, -1)), np.diag(a).copy(), np.append(np.diag(a, 1), 0)
    out = b.copy()
    for i in range(1, len(diag)):
        factor = low[i] / diag[i - 1]
        diag[i] -= factor * up[i - 1]
        out[i] -= factor * out[i - 1]
    out[-1] /= diag[-1]
    for i in range(len(diag) - 2, -1, -1):
        out[i] = (out[i] - up[i] * out[i + 1]) / diag[i]
    return out


def _between(u: np.ndarray, v: np.ndarray) -> float:
    size = math.sqrt((u @ u) * (v @ v))
    return math.acos(min(max(float(u @ v) / size, -1.0), 1.0)) if size > 1e-18 else 0.0


def _rounded(points: np.ndarray, radii: list[float], clear=None) -> tuple[np.ndarray, bool]:
    """A closed outline with each corner replaced by a tangent arc, and whether one stayed sharp.

    Where two arcs want more of an edge than it has, they share it. With `clear(point, reach)`
    given, a corner is instead left sharp unless its whole arc fits and nothing is within reach.
    """
    n = len(points)
    edges = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)
    want, angles = np.zeros(n), np.zeros(n)
    for i, p in enumerate(points):
        r = radii[i % len(radii)] if radii else 0.0
        before, after = points[i - 1] - p, points[(i + 1) % n] - p
        if r <= 0 or min(edges[i - 1], edges[i]) < 1e-9:
            continue
        cos = before @ after / (edges[i - 1] * edges[i])
        angle = math.acos(float(np.clip(cos, -1, 1)))
        if 0.02 <= angle <= math.pi - 0.02:
            angles[i], want[i] = angle, r / math.tan(angle / 2)
    share = np.ones(n)
    for i in range(n):
        ends = [i, (i + 1) % n]
        total = want[ends].sum()
        if total > edges[i] + 1e-9:
            share[ends] = np.minimum(share[ends], edges[i] / total)
    out, sharp = [], False
    for i, p in enumerate(points):
        reach = want[i] * share[i]
        if reach and clear is not None and (share[i] < 1 or not clear(p, reach)):
            # Where the outline hardly turns there is no corner to speak of.
            sharp |= angles[i] < math.pi - 0.2
            reach = 0.0
        if not reach:
            out.append(p)
            continue
        u = _unit(points[i - 1] - p)
        v = _unit(points[(i + 1) % n] - p)
        r = reach * math.tan(angles[i] / 2)
        centre = p + _unit(u + v) * r / math.sin(angles[i] / 2)
        first, last = p + u * reach - centre, p + v * reach - centre
        start = math.atan2(first[1], first[0])
        sweep = (math.atan2(last[1], last[0]) - start + math.pi) % (2 * math.pi) - math.pi
        out.extend(_arc(centre, r, start, sweep))
    return np.array(out), sharp


def _turned(points: np.ndarray, degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return points @ np.array([[c, s], [-s, c]])


def _polygon(points) -> dict:
    out = []
    for p in points:
        q = _clean(p)
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    if len(out) < 3:
        raise ValueError("an outline needs three or more separate points")
    return {"op": "polygon", "points": out}


def _slot(a: np.ndarray, b: np.ndarray, width: float, end: float) -> dict:
    r1, r2 = width / 2, end / 2
    if min(r1, r2) <= 0:
        raise ValueError("a slot needs a width above zero")
    length = float(np.linalg.norm(b - a))
    if length <= abs(r1 - r2) + 1e-9:
        return _circle(max(r1, r2), a if r1 >= r2 else b)
    along = math.atan2(*(b - a)[::-1])
    side = math.acos((r1 - r2) / length)
    return _polygon(
        np.vstack(
            [_arc(a, r1, along + side, 2 * math.pi - 2 * side), _arc(b, r2, along - side, 2 * side)]
        )
    )


def _apart(points: np.ndarray) -> np.ndarray:
    """The points without those that repeat the one before."""
    keep = [points[0]]
    for p in points[1:]:
        if np.linalg.norm(p - keep[-1]) > 1e-6:
            keep.append(p)
    return np.array(keep)


def _mitred(points: np.ndarray, width: float) -> dict | None:
    """A line with a width, with square ends and each corner carried to a point.

    None where that would fold over: a turn sharper than 150 degrees, or a piece shorter than
    its mitres.
    """
    closed = len(points) > 3 and np.linalg.norm(points[0] - points[-1]) < 1e-6
    if closed:
        points = points[:-1]
    n = len(points)
    pieces = n if closed else n - 1
    along = np.roll(points, -1, axis=0)[:pieces] - points[:pieces]
    along /= np.linalg.norm(along, axis=1)[:, None]
    normal = np.column_stack([-along[:, 1], along[:, 0]])
    into = np.arange(n) - 1
    onward = np.arange(n)
    if not closed:
        into[0], onward[-1] = 0, pieces - 1
    before, after = normal[into], normal[onward]
    lean = 1 + (before * after).sum(1)
    if lean.min() < 1 + math.cos(math.radians(150)):
        return None
    offset = width / 2 * (before + after) / lean[:, None]
    left, right = points + offset, points - offset
    quads = []
    for i in range(pieces):
        j = (i + 1) % n
        if min((left[j] - left[i]) @ along[i], (right[j] - right[i]) @ along[i]) < -1e-6:
            return None
        quads.append(_polygon([right[i], right[j], left[j], left[i]]))
    return quads[0] if len(quads) == 1 else {"op": "union", "of": quads}


def _circle(radius: float, at=(0, 0)) -> dict:
    if not radius > 0:
        raise ValueError("a circle needs a size above zero")
    return {"op": "circle", "r": _clean([radius])[0], "at": _clean(at)}


def _gear(
    teeth: int, module: float, pressure: float, backlash: float, turn: float, inside: bool = False
) -> dict:
    """An involute spur gear with a tooth on the +x axis before `turn`.

    With `inside`, the opening of a ring gear: the outline to take out of a disc. Its teeth
    reach one module inside the pitch circle, and the gaps between them a quarter module of
    clearance beyond what the tips of a mating gear reach.
    """
    if teeth < 4 or teeth > 400 or module <= 0 or not 0.05 < pressure < 1.2:
        raise ValueError("a gear needs 4 to 400 teeth and a module above zero")
    pitch = module * teeth / 2
    base = pitch * math.cos(pressure)
    if inside:  # what is cut away is shaped as a gear, whose teeth are the gaps of the ring
        tip, root, backlash = pitch + 1.25 * module, pitch - module, -backlash
    else:
        tip, root = pitch + module, pitch - 1.25 * module

    def half(t):  # half the angle a tooth covers at roll parameter t
        return (
            math.pi / (2 * teeth)
            + math.tan(pressure)
            - pressure
            - (t - math.atan(t))
            - backlash / (2 * pitch)
        )

    low = math.sqrt(max((root / base) ** 2 - 1, 0))
    high = math.sqrt(max((tip / base) ** 2 - 1, 0))
    flank = [(base * math.hypot(1, t), max(half(t), 0.0)) for t in np.linspace(low, high, 9)]
    if flank[0][0] > root + 1e-9:
        flank.insert(0, (root, flank[0][1]))
    polar = [(r, -a) for r, a in flank] + [(r, a) for r, a in reversed(flank)]
    gap = 2 * math.pi / teeth
    for a in np.linspace(flank[0][1], gap - flank[0][1], 5)[1:-1]:
        polar.append((root, a))
    points = []
    for k in range(teeth):
        for r, a in polar:
            angle = k * gap + a + turn
            points.append((r * math.cos(angle), r * math.sin(angle)))
    return _polygon(points)


# ------------------------------------------------------------------------------- regions


def _unrolled(node: dict, leaf, seen: dict) -> int:
    """The sum of `leaf` over an outline or a solid with every copy written out.

    One piece may be used in many places, so each is added up once and remembered.
    """
    key = id(node)
    if key not in seen:
        of = node.get("of")
        if "region" in node:
            seen[key] = _unrolled(node["region"], leaf, seen)
        elif isinstance(of, list):
            seen[key] = sum(_unrolled(n, leaf, seen) for n in of)
        elif of:
            times = len(node.get("places") or node.get("frames") or [None])
            seen[key] = times * _unrolled(of, leaf, seen)
        else:
            seen[key] = leaf(node)
    return seen[key]


def _copies(node: dict) -> int:
    """How many outlines an outline or a solid unrolls to."""
    return _unrolled(node, lambda _: 1, {})


def _too_large(nodes: list, outlines: int, times: int = 1) -> bool:
    """Whether `times` copies of all the nodes together are more than is drawn."""
    if times * sum(map(_copies, nodes)) > outlines:
        return True
    seen: dict = {}
    return times * sum(_unrolled(n, _corner_count, seen) for n in nodes) > MOST_POINTS


def _corner_count(leaf: dict) -> int:
    return len(leaf.get("points", ()))


def _combined(op: str, of: list) -> dict:
    """One outline made of several, unless that is more than is drawn."""
    if _too_large(of, MOST_CIRCLES):
        raise ValueError("there are too many copies in one outline")
    return {"op": op, "of": of}


def _repeated(of: dict, places: list) -> dict:
    if _too_large([of], MOST_CIRCLES, len(places)):
        raise ValueError("there are too many copies in one outline")
    return {"op": "repeat", "of": of, "places": places}


def _flip(region: dict, axis: str) -> dict:
    """Mirror a region across the sketch's x or y axis."""
    s = np.array([1, -1] if axis == "x" else [-1, 1], float)
    op = region["op"]
    if op == "circle":
        return {**region, "at": _clean(np.array(region["at"]) * s)}
    if op == "polygon":
        return {**region, "points": [_clean(np.array(p) * s) for p in region["points"]]}
    if op in ("union", "cut", "intersect"):
        return {**region, "of": [_flip(r, axis) for r in region["of"]]}
    # The turn of a placed or repeated copy is measured the other way round in a mirror.
    mirror = lambda a: -a  # noqa: E731
    if op == "place":
        return {
            "op": "place",
            "of": _flip(region["of"], axis),
            "at": _clean(np.array(region["at"]) * s),
            "turn": mirror(region["turn"]),
        }
    if op == "repeat":
        places = [[*_clean(np.array(p[:2]) * s), mirror(p[2])] for p in region["places"]]
        return {"op": "repeat", "of": _flip(region["of"], axis), "places": places}
    return {**region, "of": _flip(region["of"], axis)}


def _turn2(degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, -s], [s, c]])


def _outlines(region: dict, rot=None, at=None, sign: int = 1, grow: float = 0.0):
    """Every circle and polygon with where it lands: (leaf, rot, at, sign, grow)."""
    rot = np.eye(2) if rot is None else rot
    at = np.zeros(2) if at is None else at
    op = region["op"]
    if op in ("circle", "polygon"):
        yield region, rot, at, sign, grow
    elif op in ("union", "intersect", "cut"):
        for i, child in enumerate(region["of"]):
            flip = -1 if op == "cut" and i else 1
            yield from _outlines(child, rot, at, sign * flip, grow)
    elif op == "offset":
        yield from _outlines(region["of"], rot, at, sign, grow + region["by"])
    else:
        places = region["places"] if op == "repeat" else [[*region["at"], region["turn"]]]
        for x, y, turn in places:
            yield from _outlines(
                region["of"], rot @ _turn2(turn), at + rot @ np.array([x, y]), sign, grow
            )


def _circles(region: dict):
    """(centre, radius, sign) for each circle; sign -1 where it is taken away."""
    for leaf, rot, at, sign, grow in _outlines(region):
        if leaf["op"] == "circle" and leaf["r"] + sign * grow > 0:
            yield at + rot @ np.array(leaf["at"]), leaf["r"] + sign * grow, sign


def _box2(region: dict) -> np.ndarray:
    op = region["op"]
    if op == "circle":
        c, r = np.array(region["at"]), region["r"]
        return np.array([c - r, c + r])
    if op == "polygon":
        p = np.array(region["points"])
        return np.array([p.min(0), p.max(0)])
    if op == "cut":
        return _box2(region["of"][0])
    if op in ("union", "intersect"):
        boxes = np.array([_box2(r) for r in region["of"]])
        low, high = boxes[:, 0], boxes[:, 1]
        if op == "union":
            return np.array([low.min(0), high.max(0)])
        return np.array([low.max(0), np.maximum(high.min(0), low.max(0))])
    if op == "offset":
        return _box2(region["of"]) + np.array([[-1.0], [1.0]]) * region["by"]
    box = _box2(region["of"])
    corners = np.array([[x, y] for x in box[:, 0] for y in box[:, 1]])
    places = region["places"] if op == "repeat" else [[*region["at"], region["turn"]]]
    moved = np.vstack([corners @ _turn2(t).T + [x, y] for x, y, t in places])
    return np.array([moved.min(0), moved.max(0)])


def _loops(region: dict) -> list[np.ndarray]:
    """Outline first, then holes, for the simple regions a sweep or loft can carry."""
    op = region["op"]
    if op == "circle":
        return [_arc(region["at"], region["r"], 0, 2 * math.pi)[:-1]]
    if op == "polygon":
        p = np.array(region["points"])
        area = float(p[:, 0] @ np.roll(p[:, 1], -1) - p[:, 1] @ np.roll(p[:, 0], -1))
        return [p if area > 0 else p[::-1]]
    if op == "cut":
        loops = _loops(region["of"][0])
        for tool in region["of"][1:]:
            loops += _loops(tool)
        return loops
    if op == "union" and len(region["of"]) == 1:
        return _loops(region["of"][0])
    if op in ("place", "repeat"):
        places = region["places"] if op == "repeat" else [[*region["at"], region["turn"]]]
        if len(places) == 1:
            x, y, t = places[0]
            return [p @ _turn2(t).T + [x, y] for p in _loops(region["of"])]
    raise Unsupported("this outline is made of several pieces")


def _flat(region: dict, rot=None, at=None) -> dict:
    """The outline with every place and repeat written out: only shapes and how they combine."""
    rot = np.eye(2) if rot is None else rot
    at = np.zeros(2) if at is None else at
    op = region["op"]
    if op == "circle":
        return {**region, "at": _clean(at + rot @ np.array(region["at"]))}
    if op == "polygon":
        return {**region, "points": [_clean(p) for p in np.array(region["points"]) @ rot.T + at]}
    if op in ("union", "intersect", "cut"):
        return {**region, "of": [_flat(r, rot, at) for r in region["of"]]}
    if op == "offset":
        return {**region, "of": _flat(region["of"], rot, at)}
    places = region["places"] if op == "repeat" else [[*region["at"], region["turn"]]]
    copies = [
        _flat(region["of"], rot @ _turn2(turn), at + rot @ np.array([x, y]))
        for x, y, turn in places
    ]
    return copies[0] if len(copies) == 1 else {"op": "union", "of": copies}


def _shapes(region: dict) -> list:
    """Each circle and polygon of an outline as (loop, circle or None, sign, grow)."""
    out = []
    for leaf, rot, at, sign, grow in _outlines(region):
        if leaf["op"] == "polygon":
            out.append((np.array(leaf["points"]) @ rot.T + at, None, sign, grow))
        elif leaf["r"] + sign * grow > 0:
            centre, r = at + rot @ np.array(leaf["at"]), leaf["r"] + sign * grow
            out.append((_arc(centre, r, 0, 2 * math.pi)[:-1], (centre, r), sign, grow))
    return out


def _side(a: np.ndarray, b: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Which side of the line from a to b each p is on, as -1, 0 or 1."""
    d, e = b - a, p - a
    cross = d[..., 0] * e[..., 1] - d[..., 1] * e[..., 0]
    return np.where(np.abs(cross) < 1e-6 * np.linalg.norm(d, axis=-1), 0.0, np.sign(cross))


def _meet(p: np.ndarray, q: np.ndarray) -> bool:
    """Whether the edges of two loops cross or touch."""
    if np.any(p.max(0) < q.min(0) - 1e-6) or np.any(q.max(0) < p.min(0) - 1e-6):
        return False
    if len(p) * len(q) > 4_000_000:
        return True  # too long to compare: the cautious answer
    a, b = p[:, None], np.roll(p, -1, axis=0)[:, None]
    c, d = q[None], np.roll(q, -1, axis=0)[None]
    # Boxes of the two segments overlap, and neither has both ends on one side of the other.
    near = np.all(np.maximum(a, b) >= np.minimum(c, d) - 1e-6, axis=-1)
    near &= np.all(np.maximum(c, d) >= np.minimum(a, b) - 1e-6, axis=-1)
    near &= _side(a, b, c) * _side(a, b, d) <= 0
    near &= _side(c, d, a) * _side(c, d, b) <= 0
    return bool(near.any())


def _boxes(loops: list) -> tuple[np.ndarray, np.ndarray]:
    """The low and high corners of each loop, to pass over far ones quickly."""
    low = np.array([loop.min(0) for loop in loops]).reshape(-1, 2)
    return low, np.array([loop.max(0) for loop in loops]).reshape(-1, 2)


def _any_meet(groups: list) -> bool:
    """Whether a loop of one group crosses or touches a loop of another."""
    loops = [loop for group in groups for loop in group]
    owner = np.repeat(np.arange(len(groups)), [len(group) for group in groups])
    low, high = _boxes(loops)
    for i, loop in enumerate(loops):
        near = (owner > owner[i]) & np.all(
            (low <= high[i] + 1e-6) & (high >= low[i] - 1e-6), axis=1
        )
        if any(_meet(loop, loops[j]) for j in np.flatnonzero(near)):
            return True
    return False


def _clearance(p: np.ndarray, shape: tuple, solid: bool) -> float:
    """How far a point is from the material of a shape, or else from its edge."""
    loop, circle, sign, grow = shape
    if circle:
        distance = math.dist(p, circle[0]) - circle[1]
    else:
        d = np.roll(loop, -1, axis=0) - loop
        t = np.clip(((p - loop) * d).sum(1) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
        distance = float(np.linalg.norm(p - loop - t[:, None] * d, axis=1).min())
        # Inside where a ray to the right crosses the edges an odd number of times.
        cross = (loop[:, 1] > p[1]) != (loop[:, 1] + d[:, 1] > p[1])
        x = loop[cross, 0] + d[cross, 0] * (p[1] - loop[cross, 1]) / d[cross, 1]
        distance = (-distance if np.sum(p[0] < x) % 2 else distance) - sign * grow
    return max(distance, 0.0) if solid else abs(distance)


def _round_corners(region: dict, radius: float, others=()) -> tuple[dict, bool]:
    """A flat outline with the corners rounded that the radius fits, and whether any stayed sharp.

    `others` are (shape, solid) that this outline is combined with: a corner within reach of
    one is left alone, so that no notch or gap opens where they join.
    """
    op = region["op"]
    if op == "circle":
        return region, False
    if op == "polygon":
        low, high = _boxes([shape[0] for shape, _ in others])

        def clear(p, reach):
            near = np.all((low <= p + reach) & (high >= p - reach), axis=1)
            return all(_clearance(p, *others[j]) >= reach - 1e-6 for j in np.flatnonzero(near))

        points, sharp = _rounded(np.array(region["points"]), [radius], clear)
        return _polygon(points), sharp
    if op == "offset":
        return region, any(leaf["op"] == "polygon" for leaf, *_ in _outlines(region))
    shapes = [_shapes(child) for child in region["of"]]
    out, sharp = [], _any_meet([[s[0] for s in group] for group in shapes])
    for i, child in enumerate(region["of"]):
        beside = []
        for j, group in enumerate(shapes):
            # A tool of a cut has to stay clear of the base's edges, not of its inside.
            solid = op == "union" or op == "cut" and not (i and j == 0)
            if j != i:
                beside += [(s, solid) for s in group if not (solid and s[2] < 0)]
        made, left = _round_corners(child, radius, [*others, *beside])
        out.append(made)
        sharp |= left
    return {**region, "of": out}, sharp


def _resample(loop: np.ndarray, n: int) -> np.ndarray:
    """`n` points evenly along a closed loop, counter-clockwise from its +x side."""
    centre = (loop.max(0) + loop.min(0)) / 2
    closed = np.vstack([loop, loop[:1]])
    run = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))])
    fine = np.linspace(0, run[-1], 720, endpoint=False)
    dense = np.column_stack([np.interp(fine, run, closed[:, i]) for i in (0, 1)])
    angle = np.arctan2(dense[:, 1] - centre[1], dense[:, 0] - centre[0])
    first = fine[int(np.argmin(np.abs(angle)))]
    wanted = (first + np.arange(n) * run[-1] / n) % run[-1]
    return np.column_stack([np.interp(wanted, run, closed[:, i]) for i in (0, 1)])


# -------------------------------------------------------------------------------- solids


def _box3(node: dict) -> np.ndarray:
    """A box that holds the node, as two corners in mm."""
    op = node["op"]
    if op == "extrude":
        box = _box2(node["region"])
        ends = [box, box * node.get("scale", 1.0)]
        pts = [
            (x, y, z)
            for z, b in zip((0, node["height"]), ends, strict=True)
            for x in b[:, 0]
            for y in b[:, 1]
        ]
        return _bounds(_apply(node["frame"], pts))
    if op == "revolve":
        box = _box2(node["region"])
        r = max(box[1][0], 0)
        pts = [(x, y, z) for x in (-r, r) for y in (-r, r) for z in box[:, 1]]
        return _bounds(_apply(node["frame"], pts))
    if op == "loft":
        pts = [_apply(s["frame"], [(x, y, 0) for x, y in s["loops"][0]]) for s in node["sections"]]
        return _bounds(np.vstack(pts))
    if op == "mesh":
        if "v" not in node:
            return _bounds(np.array(node["vertices"]))
        from ..cad.meshfile import unpack

        return _bounds(unpack(node)[0])
    if op == "sphere":
        centre = np.array(node["frame"])[[3, 7, 11]]
        return np.array([centre - node["r"], centre + node["r"]])
    if op == "union":
        return _join([_box3(n) for n in node["of"]])
    if op == "cut":
        return _box3(node["of"][0])
    if op == "intersect":
        boxes = np.array([_box3(n) for n in node["of"]])
        low = boxes[:, 0].max(0)
        return np.array([low, np.maximum(boxes[:, 1].min(0), low)])
    corners = _corners(_box3(node["of"]))
    if op == "place":
        return _bounds(_apply(node["frame"], corners))
    if op == "repeat":
        return _bounds(np.vstack([_apply(f, corners) for f in node["frames"]]))
    n = np.array(node["normal"])
    return _bounds(corners - 2 * np.outer(corners @ n - node["offset"], n))


def _apply(frame: list, points) -> np.ndarray:
    m = np.array(frame).reshape(3, 4)
    return np.asarray(points, float) @ m[:, :3].T + m[:, 3]


def _bounds(points: np.ndarray) -> np.ndarray:
    return np.array([points.min(0), points.max(0)])


def _join(boxes: list) -> np.ndarray:
    boxes = np.array(boxes)
    return np.array([boxes[:, 0].min(0), boxes[:, 1].max(0)])


def _corners(box: np.ndarray) -> np.ndarray:
    return np.array([[x, y, z] for x in box[:, 0] for y in box[:, 1] for z in box[:, 2]])


def _size(node: dict, seen: dict | None = None) -> int:
    """How many solids a tree unrolls to."""
    seen = {} if seen is None else seen
    key = id(node)
    if key not in seen:
        if node["op"] in ("union", "cut", "intersect"):
            seen[key] = sum(_size(n, seen) for n in node["of"])
        elif "of" in node:
            seen[key] = len(node.get("frames", [None])) * _size(node["of"], seen)
        else:
            seen[key] = 1
    return seen[key]


def _union(nodes: list) -> dict:
    return nodes[0] if len(nodes) == 1 else {"op": "union", "of": nodes}


def _extrusion(region: dict, frame: Frame3, z0: float, z1: float) -> dict:
    if z1 - z0 < 1e-6:
        raise ValueError("the depth must be above zero")
    return {
        "op": "extrude",
        "region": region,
        "height": _clean([z1 - z0])[0],
        "frame": Frame3(frame.rot, frame.point((0, 0, z0))).flat(),
    }


def _eased(node: dict, size: float, rounded: bool) -> dict | None:
    """An extruded rectangle or circle with all its edges rounded to `size` mm, or bevelled by
    it, as the surface through outlines at rising heights. None for any other extrusion."""
    region, height = node["region"], node["height"]
    if node.get("twist") or node.get("scale", 1) != 1:
        return None
    if region["op"] == "circle":
        centre, radius = np.array(region["at"]), region["r"]
        room = min(radius, height / 2)
    elif region["op"] == "polygon" and len(region["points"]) == 4:
        points = np.array(region["points"], float)
        sides = np.roll(points, -1, axis=0) - points
        long = np.linalg.norm(sides, axis=1)
        if long.min() <= 0 or np.abs(np.sum(sides * np.roll(sides, -1, axis=0), axis=1)).max() > (
            1e-6 * long.max() ** 2
        ):
            return None
        centre, half = points.mean(axis=0), long[:2] / 2
        axes = sides[:2] / long[:2, None]
        room = min(half.min(), height / 2)
    else:
        return None
    if not 0 < size < 0.98 * room:
        return None

    def outline(inset: float) -> list:
        if region["op"] == "circle":
            a = np.linspace(0, 2 * math.pi, _segments(radius), endpoint=False)
            ring = centre + (radius - inset) * np.column_stack([np.cos(a), np.sin(a)])
            return [_clean(q) for q in ring]
        # The corners in plan shrink with the inset, to a point on the end faces.
        corner = max(size - inset, size / 500)
        steps = 7 if rounded else 2
        out = []
        for k, (i, j) in enumerate([(1, 1), (-1, 1), (-1, -1), (1, -1)]):
            middle = np.array([i, j]) * (half - inset - corner)
            for a in np.linspace(0, math.pi / 2, steps) + k * math.pi / 2:
                at = middle + corner * np.array([math.cos(a), math.sin(a)])
                out.append(_clean(centre + at @ axes))
        return out

    turns = np.linspace(0, math.pi / 2, 7 if rounded else 2)
    rise = 1 - np.cos(turns) if rounded else turns / (math.pi / 2)
    inset = 1 - np.sin(turns) if rounded else 1 - turns / (math.pi / 2)
    low = [(size * z, size * d) for z, d in zip(rise, inset, strict=True)]
    frame = np.array(node["frame"]).reshape(3, 4)
    sections = [
        {
            "loops": [outline(d)],
            "frame": Frame3(frame[:, :3], frame[:, 3] + frame[:, 2] * z).flat(),
        }
        for z, d in low + [(height - z, d) for z, d in reversed(low)]
    ]
    return {"op": "loft", "sections": sections, "id": node["id"], "line": node["line"]}


def _pieces(region: dict) -> list | None:
    """The pieces of a flat outline as [outline, hole, ...], or None where they join or overlap."""
    op = region["op"]
    if op in ("circle", "polygon"):
        return [[region]]
    if op not in ("union", "cut"):
        return None
    made = [_pieces(r) for r in region["of"]]
    if any(m is None for m in made):
        return None
    if op == "union":
        return [piece for m in made for piece in m]
    pieces, tools = made[0], [piece for m in made[1:] for piece in m]
    for tool in tools:
        if len(tool) > 1:
            return None
        point = _shapes(tool[0])[0][0][0]
        for piece in pieces:
            if _covers(piece[0], point) and not any(_covers(hole, point) for hole in piece[1:]):
                # A tool that takes a whole hole with it would change the hole's outline.
                if any(_covers(tool[0], _shapes(h)[0][0][0]) for h in piece[1:]):
                    return None
                piece.append(tool[0])
                break
    return pieces


def _inset(leaf: dict, inset: float, pieces: int) -> np.ndarray | None:
    """A circle or polygon with every side moved `inset` inwards, anticlockwise.

    None where a side would vanish and turn round.
    """
    if leaf["op"] == "circle":
        r = leaf["r"] - inset
        if r < -1e-6:
            return None
        a = np.linspace(0, 2 * math.pi, pieces, endpoint=False)
        return np.array(leaf["at"]) + max(r, 0.0) * np.column_stack([np.cos(a), np.sin(a)])
    points = _loops(leaf)[0]
    side = np.roll(points, -1, axis=0) - points
    along = side / np.linalg.norm(side, axis=1)[:, None]
    normal = np.column_stack([-along[:, 1], along[:, 0]])
    before = np.roll(normal, 1, axis=0)
    lean = 1 + (before * normal).sum(1)
    if lean.min() < 1e-3:
        return None
    moved = points + inset * (before + normal) / lean[:, None]
    kept = ((np.roll(moved, -1, axis=0) - moved) * along).sum(1)
    return moved if kept.min() >= -1e-6 else None


def _crosses_itself(loop: np.ndarray) -> bool:
    """Whether two edges of a loop that are not neighbours pass through each other."""
    n = len(loop)
    if n < 4:
        return False
    if n > 2000:
        return True  # too long to compare: the cautious answer
    a, b = loop[:, None], np.roll(loop, -1, axis=0)[:, None]
    c, d = loop[None], np.roll(loop, -1, axis=0)[None]
    hit = (_side(a, b, c) * _side(a, b, d) < 0) & (_side(c, d, a) * _side(c, d, b) < 0)
    return bool(hit.any())


def _drafted(region: dict, frame: Frame3, stations: list) -> dict | None:
    """An outline swept through (height, inset) stations with its sides slanting.

    None where that cannot be said: outlines that join, or a side that runs out on the way.
    """
    if _copies(region) > 200:
        return None
    flat = _flat(region)
    pieces = _pieces(flat)
    leaves = [leaf for piece in pieces or [] for leaf in piece]
    if not leaves or _any_meet([[s[0] for s in _shapes(leaf)] for leaf in leaves]):
        return None
    nodes = []
    for piece in pieces:
        sections = [[] for _ in stations]
        for i, leaf in enumerate(piece):
            widest = max(abs(inset) for _, inset in stations)
            count = _segments(leaf["r"] + widest) if leaf["op"] == "circle" else 0
            for loops, (_, inset) in zip(sections, stations, strict=True):
                # Material narrows, so a hole grows.
                loop = _inset(leaf, -inset if i else inset, count)
                if loop is None or _crosses_itself(loop):
                    return None
                loops.append(loop)
        if any(_any_meet([[loop] for loop in loops]) for loops in sections):
            return None
        nodes.append(
            {
                "op": "loft",
                "sections": [
                    {
                        "loops": [[_clean(p) for p in loop] for loop in loops],
                        "frame": Frame3(frame.rot, frame.point((0, 0, z))).flat(),
                    }
                    for loops, (z, _) in zip(sections, stations, strict=True)
                ],
            }
        )
    return _union(nodes)


def _circle_cylinders(region, frame: Frame3, z0, z1, removing: bool, name: str) -> list:
    return [
        Cylinder(
            frame.point((c[0], c[1], 0)) / 1000,
            frame.rot[:, 2].copy(),
            r / 1000,
            z0 / 1000,
            z1 / 1000,
            (sign < 0) != removing,
            name,
        )
        for c, r, sign in _circles(region)
    ]


def _moved(c: Cylinder, rot: np.ndarray, at: np.ndarray) -> Cylinder:
    return Cylinder(
        rot @ c.origin + at / 1000, rot @ c.axis, c.radius, c.start, c.end, c.hole, c.feature
    )


def _sweep_along(path: np.ndarray, loops: list, closed: bool) -> list:
    """Carry world-space section loops along a polyline, mitred at every corner."""
    steps = [_unit(b - a) for a, b in zip(path[:-1], path[1:], strict=True)]
    normals = [steps[0]]
    for a, b in zip(steps[:-1], steps[1:], strict=True):
        normals.append(_unit(a + b) if np.linalg.norm(a + b) > 1e-6 else a)
    normals.append(steps[-1])
    if closed:
        normals[0] = normals[-1] = _unit(steps[0] + steps[-1])
    side = make_frame(np.zeros(3), normals[0]).rot[:, 0]
    sections = []
    for i, (point, normal) in enumerate(zip(path, normals, strict=True)):
        if i:
            along = steps[i - 1]
            lean = float(along @ normal)
            if lean < 0.2:
                raise Unsupported("the path turns back too sharply")
            loops = [loop + np.outer(((point - loop) @ normal) / lean, along) for loop in loops]
        x = _unit(side - normal * (side @ normal))
        side = x
        frame = Frame3(np.column_stack([x, np.cross(normal, x), normal]), point)
        flat = [
            [_clean(((q - point) @ x, (q - point) @ frame.rot[:, 1])) for q in loop]
            for loop in loops
        ]
        sections.append({"loops": flat, "frame": frame.flat()})
    return sections[:-1] if closed else sections


def _bend(points: list, radius: float) -> np.ndarray:
    """A 3D polyline with its corners turned on an arc of `radius`."""
    out = [points[0]]
    for i in range(1, len(points) - 1):
        a, p, b = points[i - 1], points[i], points[i + 1]
        u, v = _unit(p - a), _unit(b - p)
        turn = math.acos(float(np.clip(u @ v, -1, 1)))
        if radius <= 0 or turn < 0.02 or turn > 3.0:
            out.append(p)
            continue
        reach = min(
            radius * math.tan(turn / 2), float(np.linalg.norm(p - a)), np.linalg.norm(b - p)
        )
        r = reach / math.tan(turn / 2)
        inward = _unit(v - u * (u @ v))
        centre = p - u * reach + inward * r
        for t in np.linspace(0, turn, min(_segments(r, turn), 24) + 1):
            out.append(centre - inward * r * math.cos(t) + u * r * math.sin(t))
    out.append(points[-1])
    keep = [out[0]]
    for q in out[1:]:
        if np.linalg.norm(q - keep[-1]) > 1e-6:
            keep.append(q)
    return np.array(keep)


def _stl(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) > 20_000_000:
        raise Unsupported("the mesh file is too large")
    count = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else 0
    if len(data) == 84 + 50 * count and count:
        raw = np.frombuffer(data[84:], np.dtype([("v", "<f4", 12), ("a", "<u2")]))
        points = raw["v"][:, 3:].reshape(-1, 3).astype(float)
    else:
        words = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        points = np.array(words, float).reshape(-1, 3)
    if not len(points) or len(points) % 3 or not np.isfinite(points).all():
        raise Unsupported("the mesh file could not be read")
    vertices, index = np.unique(np.round(points, 4), axis=0, return_inverse=True)
    return {
        "op": "mesh",
        "vertices": vertices.tolist(),
        "triangles": index.reshape(-1, 3).tolist(),
    }


# ----------------------------------------------------------------------------- the reader


class _Reader:
    def __init__(self, path: Path, env: dict, depth: int, seen: dict):
        self.path, self.env, self.depth = path, dict(env), depth
        self.seen = seen  # as in `part.Budget`
        self.shape = Shape()
        self.sketches: dict[str, Sketch] = {}
        self.profiles: dict[str, dict] = {}
        self.openings: dict[int, tuple[float, dict]] = {}  # of ring gears
        self.features: dict[str, Feature] = {}
        self.frames: dict[str, object] = {}  # name -> Frame3 or list of them
        self.formulas: dict[str, tuple] = {}
        self.uses: dict[str, str] = {}  # alias -> file name
        self.body: dict | None = None
        self.added: list = []  # the box of every piece of material, to measure through holes
        self.box: np.ndarray | None = None
        self.calls = 0
        self.level = 0
        self.line = 0  # of the statement being read

    # ---- values

    def value(self, node: tuple, scope: dict):
        """Like `evaluate`, but with the file's formulas and point patterns."""
        kind = node[0]
        if kind == "name":
            return scope[node[1]] if node[1] in scope else evaluate(node, self.env)
        if kind in ("num", "str"):
            return evaluate(node, {})
        if kind == "list":
            return [self.value(n, scope) for n in node[1]]
        if kind == "call" and node[1][0] == "name":
            name = node[1][1]
            if name in self.formulas:
                return self.formula(name, node[2], scope, self.value)
            if name == "plot":
                return self.plot(node, scope)
            if name in ("row", "grid", "ring", "mirrored"):
                return self.pattern(name, node[2], node[3], scope)
        held: dict = {}

        def lit(n):
            key = f"#{len(held)}"
            held[key] = self.value(n, scope)
            return ("name", key)

        if kind == "neg":
            return evaluate(("neg", lit(node[1])), held)
        if kind == "bin":
            return evaluate(("bin", node[1], lit(node[2]), lit(node[3])), held)
        if kind == "attr":
            return evaluate(("attr", lit(node[1]), node[2]), held)
        if kind == "index":
            return evaluate(("index", lit(node[1]), lit(node[2])), held)
        if kind == "call" and node[1][0] == "name":
            args = [lit(n) for n in node[2]]
            options = {k: lit(n) for k, n in node[3].items()}
            return evaluate(("call", node[1], args, options), held)
        raise ValueError("this expression is not supported")

    def formula(self, name: str, args: list, scope: dict, result):
        params, body = self.formulas[name]
        self.calls += 1
        if len(args) != len(params) or self.calls > 20000 or self.level > 24:
            raise ValueError(f"the formula '{name}' could not be worked out")
        inner = {}
        for param, arg in zip(params, args, strict=True):
            try:
                inner[param] = self.value(arg, scope)
            except ValueError:
                inner[param] = self.region(arg, {}, scope)
        self.level += 1
        try:
            return result(body, inner)
        finally:
            self.level -= 1

    def plot(self, node: tuple, scope: dict) -> list:
        _, _, args, options = node
        name = args[0][1]
        low = self.value(options["from"], scope)
        high = self.value(options["to"], scope)
        n = _count(self.value(options["count"], scope), 2000)
        out = []
        for k in range(n):
            t = Quantity(low.si + (high.si - low.si) * (k / max(n - 1, 1)), low.dims)
            self.calls += 1
            if self.calls > 20000:
                raise ValueError("the plot has too many points")
            out.append(self.value(options["at"], {**scope, name: t}))
        return out

    def pattern(self, name: str, args: list, options: dict, scope: dict) -> list:
        """The positions a row, grid, ring or mirrored list names."""
        get = lambda key: self.value(options[key], scope)  # noqa: E731
        q = lambda x: Quantity(x / 1000, LENGTH)  # noqa: E731
        if name == "row":
            a, b = self.pair(get("from")), self.pair(get("to"))
            n = _count(get("count"))
            points = [a + (b - a) * (k / max(n - 1, 1)) for k in range(n)]
        elif name == "grid":
            centre = self.pair(get("center")) if "center" in options else np.zeros(2)
            nx, ny = (_count(v) for v in get("count"))
            step = self.pair(get("step"))
            if nx * ny > 2000:
                raise ValueError("the grid has too many places")
            points = [
                centre + step * [i - (nx - 1) / 2, j - (ny - 1) / 2]
                for j in range(ny)
                for i in range(nx)
            ]
        elif name == "ring":
            centre = self.pair(get("center")) if "center" in options else np.zeros(2)
            n = _count(get("count"))
            first = _deg(get("start")) if "start" in options else 0.0
            step = _deg(get("step")) if "step" in options else 360 / max(n, 1)
            r = _mm(get("d")) / 2
            angles = [math.radians(first + step * k) for k in range(n)]
            points = [centre + r * np.array([math.cos(a), math.sin(a)]) for a in angles]
        else:
            seeds = [self.pair(p) for p in self.value(args[0], scope)]
            axis = options["across"][1]
            signs = {"x": [(1, -1)], "y": [(-1, 1)], "both": [(-1, 1), (1, -1), (-1, -1)]}[axis]
            if len(seeds) * (len(signs) + 1) > 2000:
                raise ValueError("the mirrored list has too many places")
            points = seeds + [p * s for s in signs for p in seeds]
        return [[q(p[0]), q(p[1])] for p in points]

    def pair(self, value) -> np.ndarray:
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("expected a point [x, y]")
        return np.array([_mm(v) for v in value])

    def triple(self, value) -> np.ndarray:
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError("expected a point [x, y, z]")
        return np.array([_mm(v) for v in value])

    def places(self, node: tuple, scope: dict, names: dict) -> list:
        """The offsets after `at:` in a sketch repeat, including a filled field."""
        if node[0] == "call" and node[1] == ("name", "spread"):
            return self.spread(node, scope, names)
        value = self.value(node, scope)
        if not isinstance(value, list) or len(value) > 2000:
            raise ValueError("expected a list of places")
        return [self.pair(p[:2]) for p in value]

    def spread(self, node: tuple, scope: dict, names: dict) -> list:
        _, _, args, options = node
        field_ = self.region(args[0], names, scope)
        step = _mm(self.value(options["step"], scope))
        margin = _mm(self.value(options["margin"], scope))
        low, high = _box2(field_)
        low, high = low + margin, high - margin
        if step <= 0 or np.prod((high - low) / step + 1) > 4000:
            raise ValueError("the field cannot be filled with this step")
        out = []
        if "center" in options:
            anchor = self.pair(self.value(options["center"], scope))
            edges = _loops(field_)[0]
            for j in range(math.ceil((low[1] - anchor[1]) / step), 4000):
                y = anchor[1] + j * step
                if y > high[1] + 1e-9:
                    break
                for i in range(math.ceil((low[0] - anchor[0]) / step), 4000):
                    p = np.array([anchor[0] + i * step, y])
                    if p[0] > high[0] + 1e-9:
                        break
                    if _inside_outline(p, edges, margin):
                        out.append(p)
            return out
        stagger = self.value(options["stagger"], scope) if "stagger" in options else False
        rise = step * math.sqrt(3) / 2 if stagger else step
        rows = int((high[1] - low[1]) / rise + 1e-9) + 1
        columns = int((high[0] - low[0]) / step + 1e-9) + 1
        if stagger and rows % 2 == 0:
            rows -= 1  # staggered rows start and end on a full one
        middle = (low + high) / 2
        try:
            edge = _loops(field_)[0]
        except Unsupported:  # several pieces: their whole box is filled
            edge = None
        for j in range(rows):
            short = bool(stagger and j % 2)
            for i in range(columns - short):
                x = (i - (columns - 1 - short) / 2) * step
                p = middle + [x, (j - (rows - 1) / 2) * rise]
                # Rounded corners and curved sides cut into the box.
                if edge is None or _inside_outline(p, edge, max(margin - CHORD, 0.0)):
                    out.append(p)
        return out

    # ---- regions

    def region(self, node: tuple, names: dict, scope: dict, sketch: Sketch | None = None):
        if node[0] == "name":
            if node[1] in scope and isinstance(scope[node[1]], dict):
                return scope[node[1]]
            if node[1] in names:
                return names[node[1]]
            raise ValueError(f"the outline '{node[1]}' is not defined")
        if node[0] == "index" and node[1][0] == "list":
            return self.region(node[1][1][_count(self.value(node[2], scope))], names, scope, sketch)
        if node[0] == "bin" and node[1] in ("+", "-", "*", "&"):
            a = self.region(node[2], names, scope, sketch)
            b = self.region(node[3], names, scope, sketch)
            if a is None or b is None:
                return a if node[1] == "-" or b is None else b
            op = {"+": "union", "-": "cut", "*": "intersect", "&": "intersect"}[node[1]]
            of = a["of"] + [b] if a["op"] == op and op != "intersect" else [a, b]
            return _combined(op, of)
        if node[0] != "call" or node[1][0] != "name":
            raise ValueError("this outline is not supported")
        _, (_, name), args, options = node
        if name in self.formulas:
            return self.formula(
                name, args, scope, lambda body, inner: self.region(body, {}, inner, sketch)
            )
        if not args and not options and name in self.profiles:
            return self.profiles[name]  # an outline from an earlier sketch
        arg = lambda i: self.value(args[i], scope)  # noqa: E731
        has = lambda key: self.value(options[key], scope) if key in options else None  # noqa: E731
        sub = lambda i: self.region(args[i], names, scope, sketch)  # noqa: E731
        centre = self.pair(has("center")) if "center" in options and name != "arc" else np.zeros(2)
        turn = _deg(has("turn")) if "turn" in options else 0.0
        if name == "circle":
            r = _mm(has("r")) if "r" in options else _mm(has("d") if "d" in options else arg(0)) / 2
            return _circle(r, centre)
        if name == "rect":
            w, h = _mm(arg(0)) / 2, _mm(arg(1)) / 2
            if w <= 0 or h <= 0:
                raise ValueError("a rectangle needs a width and height above zero")
            points = np.array([(-w, -h), (w, -h), (w, h), (-w, h)])
            return self.outline(points, has("corner"), turn, centre)
        if name == "ngon":
            n = _count(arg(0), 200)
            if n < 3:
                raise ValueError("a polygon needs three or more sides")
            r = _mm(has("across")) / 2 / math.cos(math.pi / n)
            a = 2 * math.pi * np.arange(n) / n
            points = r * np.column_stack([np.cos(a), np.sin(a)])
            return self.outline(points, has("corner"), turn, centre)
        if name == "polygon":
            points = np.array([self.pair(p) for p in arg(0)])
            return self.outline(points, has("corner"), turn, centre)
        if name == "ellipse":
            w, h = _mm(arg(0)) / 2, _mm(arg(1)) / 2
            a = np.linspace(0, 2 * math.pi, _segments(max(w, h)), endpoint=False)
            return _polygon(np.column_stack([w * np.cos(a), h * np.sin(a)]) + centre)
        if name == "slot":
            width = _mm(has("width"))
            end = _mm(has("end_width")) if "end_width" in options else width
            return _slot(self.pair(has("from")), self.pair(has("to")), width, end)
        if name == "gear":
            teeth = _count(arg(0) if args else has("teeth"), 400)
            module = _mm(has("module"))
            made = _gear(
                teeth,
                module,
                si(has("pressure_angle"), ANGLE)
                if "pressure_angle" in options
                else math.radians(20),
                _mm(has("backlash")) if "backlash" in options else 0.0,
                math.radians(turn),
                bool(has("inside")),
            )
            if has("inside"):  # remembered, in case nothing says how wide the ring is
                self.openings[id(made)] = (module * teeth / 2 + (1.25 + RING_WALL) * module, made)
            return made
        if name in ("path", "stroke"):
            return self.path_region(name, args, options, scope)
        if name == "spline":
            points = np.array([self.pair(p) for p in arg(0)])
            return _polygon(_spline(points))
        if name == "text":
            if sketch is not None:
                sketch.lost = "lettering"
            return None
        if name in ("move", "turn", "rotate", "mirror", "spin", "repeat", "round", "offset"):
            of = sub(0)
            if of is None:
                return None
        if name == "move":
            by = self.pair(has("by") if "by" in options else arg(1))
            return {"op": "place", "of": of, "at": _clean(by), "turn": 0}
        if name in ("turn", "rotate"):
            angle = _deg(has("angle") if "angle" in options else arg(1))
            return {"op": "place", "of": of, "at": [0, 0], "turn": _clean([angle])[0]}
        if name == "mirror":
            return _flip(of, options["across"][1])
        if name == "spin":
            n = _count(has("count"), 500)
            step = _deg(has("step")) if "step" in options else 360 / max(n, 1)
            places = [[0, 0, *_clean([step * k])] for k in range(n)]
            return _repeated(of, places)
        if name == "repeat":
            where = self.places(options["at"], scope, names)
            places = [[*_clean(p), 0] for p in where]
            return _repeated(of, places) if places else None
        if name in ("round", "offset"):
            if "within" in options:
                raise Unsupported("an offset on one side")
            d = _mm(arg(1))
            if name == "offset":
                if of["op"] == "circle":
                    return _circle(of["r"] + d, of["at"])
                return {"op": "offset", "of": of, "by": _clean([d])[0]}
            return self.rounding(of, abs(d))
        raise Unsupported(f"the outline '{name}'")

    def rounding(self, of: dict, radius: float) -> dict:
        """round() of an outline. No booleans are computed, so corners where outlines join
        stay sharp."""
        if _copies(of) > 200:
            made, sharp = of, True
        else:
            flat = _flat(of)
            made, sharp = _round_corners(flat, radius)
            made = of if made == flat else made
        if sharp:
            what = "corners of round() that do not fit, or where outlines join"
            self.gap(what, self.line, "left sharp", material=False)
        return made

    def outline(self, points: np.ndarray, corner, turn: float, centre) -> dict:
        if len(points) > 5000:
            raise ValueError("the outline has too many points")
        if corner is not None:
            radii = corner if isinstance(corner, list) else [corner]
            points, _ = _rounded(points, [_mm(r) for r in radii])
        return _polygon(_turned(points, turn) + centre)

    def path_region(self, name: str, args: list, options: dict, scope: dict):
        def point(node):
            return self.pair(self.value(node, scope))

        def smooth(i):
            step = args[i]
            return step[0] == "call" and step[1] == ("name", "spline") and step[3].get("smooth")

        first = self.value(args[0], scope)
        if first and isinstance(first[0], list):  # stroke through a plain point list
            line = np.array([self.pair(p) for p in first])
        else:
            line = np.array([self.pair(first)])
        steps = args[1:]
        for i, step in enumerate(steps, 1):
            if step[0] != "call":
                raise ValueError("a path is made of line, arc and spline steps")
            _, (_, kind), a, o = step
            here = line[-1]
            if kind == "line":
                piece = np.array([here, point(a[0])])
            elif kind == "arc":
                end = point(a[0])
                ccw = o.get("way", ("name", "ccw"))[1] == "ccw"
                if "through" in o:
                    piece = _arc_through(here, point(o["through"]), end)
                elif "center" in o:
                    piece = _arc_to(here, end, point(o["center"]), ccw)
                else:
                    piece = _arc_radius(here, end, _mm(self.value(o["radius"], scope)), ccw)
                piece[0], piece[-1] = here, end
            elif kind == "spline":
                through = [self.pair(p) for p in self.value(a[0], scope)]
                how = smooth(i)
                before = after = None
                if how and how[1] in ("start", "both") and len(line) > 1:
                    before = here - line[-2]
                if how and how[1] in ("end", "both") and i + 1 < len(args):
                    following = args[i + 1]
                    if following[1] == ("name", "line"):
                        after = point(following[2][0]) - through[-1]
                piece = _spline(np.array([here, *through]), before, after)
            else:
                raise Unsupported(f"the path step '{kind}'")
            line = np.vstack([line, piece[1:]])
            if len(line) > 5000:
                raise ValueError("the path has too many points")
        if name == "path":
            return _polygon(line)
        width = _mm(self.value(options["width"], scope))
        # From Partdown 3 a stroke of several pieces has square ends and pointed corners.
        points = _apart(line)
        if self.version >= 3 and len(points) > 2 and width > 0:
            made = _mitred(points, width)
            if made:
                return made
            what = "a stroke that bends too tightly for its width"
            self.gap(what, self.line, "drawn with round ends and corners")
        parts = [
            _slot(a, b, width, width)
            for a, b in zip(line[:-1], line[1:], strict=True)
            if np.linalg.norm(b - a) > 1e-6
        ]
        if not parts:
            raise ValueError("the stroke has no length")
        return parts[0] if len(parts) == 1 else {"op": "union", "of": parts}

    # ---- planes and faces

    def support(self, node: tuple) -> Frame3:
        """The plane a sketch or hole sits on."""
        if node[0] == "name" and node[1] in _PLANES:
            return Frame3(_PLANES[node[1]].T, np.zeros(3))
        if node[0] == "call" and node[1][0] == "name":
            name = node[1][1]
            if name in _PLANES:
                rows = _PLANES[name]
                return Frame3(rows.T, rows[2] * _mm(self.value(node[2][0], {})))
            if name == "place":
                return self.placed(node)
        if node[0] == "name" and node[1] in self.frames:
            found = self.frames[node[1]]
            return found[0] if isinstance(found, list) else found
        if node[0] == "index" and node[1][0] == "name" and node[1][1] in self.frames:
            return self.frames[node[1][1]][_count(self.value(node[2], {}))]
        near = None
        if node[0] == "call" and node[1][0] == "attr" and node[1][2] == "near":
            near = self.triple(self.value(node[2][0], {}))
            node = node[1][1]
        if node[0] == "attr" and node[1][0] == "name" and node[2] in ROLES:
            return self.face(node[1][1], node[2], near)
        if near is not None and node[0] == "name":
            return self.face(node[1], None, near)
        if node[0] == "name":
            raise ValueError(f"the plane '{node[1]}' could not be read")
        raise Unsupported("a face picked in a way that is not read")

    def placed(self, node: tuple) -> Frame3:
        """`place(origin:, z:, x:)`, or a frame on a named face."""
        _, _, args, options = node
        if not args:
            values = {k: self.value(n, {}) for k, n in options.items()}
            made = place([], values)
            return Frame3(made.rot, made.origin * 1000)
        on = self.support(args[0])
        at = self.value(options["at"], {}) if "at" in options else None
        point = on.at if at is None else self.on_face(on, at)
        rot = on.rot
        if "x" in options:
            x = np.array([_number(v) for v in self.value(options["x"], {})])
            made = make_frame(np.zeros(3), rot[:, 2], x)
            rot = made.rot
        return Frame3(rot, point)

    def on_face(self, frame: Frame3, value) -> np.ndarray:
        """A local pair, or a world point dropped onto the plane."""
        if len(value) == 2:
            return frame.point((*self.pair(value), 0))
        p = self.triple(value)
        n = frame.rot[:, 2]
        return p - n * ((p - frame.at) @ n)

    def face(self, name: str, role: str | None, near) -> Frame3:
        feature = self.features.get(name)
        if feature is None or feature.box is None:
            raise ValueError(f"the face is on '{name}', which could not be drawn")
        box = feature.box
        x = None
        if role in feature.caps:
            normal, point, x = feature.caps[role]
        elif role == "floor":
            raise ValueError(f"'{name}' has no floor")
        else:
            if role in OUTWARD:
                normal = np.array(OUTWARD[role], float)
            elif role in ("start", "end"):
                raise ValueError(f"'{name}' has no {role} face")
            else:  # only a point: take the side of the box that it lies on
                gaps = [(abs(near[i] - box[k][i]), i, k) for i in range(3) for k in (0, 1)]
                _, i, k = min(gaps)
                normal = np.zeros(3)
                normal[i] = 2 * k - 1
            point = _corners(box)[np.argmax(_corners(box) @ normal)]
        if near is not None:
            point = near
        x = face_x(normal, x)
        rot = np.column_stack([x, np.cross(normal, x), normal])
        return Frame3(rot, normal * (point @ normal))

    # ---- the body

    def ringed(self, region: dict) -> dict:
        """The opening of a ring gear used as it is stands for the ring round it."""
        outer, made = self.openings.get(id(region), (0.0, None))
        if made is not region:
            return region
        what = "the outer size of an internal ring gear"
        self.gap(what, self.line, f"drawn {RING_WALL} modules thick beyond its teeth")
        return _combined("cut", [_circle(outer), region])

    def gap(self, what: str, line: int, effect: str, material: bool = True) -> None:
        self.shape.gaps.append(ShapeGap(what, line, effect))
        if material:
            self.shape.complete = False

    def room(self, node: dict) -> None:
        """Refuse what would take the solid past the most that is drawn, before the work."""
        if _too_large([n for n in (self.body, node) if n], MOST_OUTLINES):
            raise ValueError("there are too many copies")

    def apply(self, action: str, node: dict) -> None:
        self.room(node)
        box = _box3(node)
        if action == "add":
            self.added.append(box)
            if self.body is None:
                self.body, self.box = node, box
                return
            if self.body["op"] == "union" and "id" not in self.body:
                self.body = {"op": "union", "of": [*self.body["of"], node]}
            else:
                self.body = {"op": "union", "of": [self.body, node]}
            self.box = _join([self.box, box])
        elif self.body is None:
            return  # a cut before there is anything to cut changes nothing
        elif action == "cut":
            if self.body["op"] == "cut" and "id" not in self.body:
                self.body = {"op": "cut", "of": [*self.body["of"], node]}
            else:
                self.body = {"op": "cut", "of": [self.body, node]}
        else:
            self.body = {"op": "intersect", "of": [self.body, node]}
            low = np.maximum(self.box[0], box[0])
            self.box = np.array([low, np.maximum(np.minimum(self.box[1], box[1]), low)])

    def record(self, name: str, action: str, node: dict, cylinders: list, line: int, caps=None):
        node = {**node, "id": name, "line": line}
        self.features[name] = Feature(action, [node], cylinders, _box3(node), caps or {})
        if action != "add" and self.body is None:
            return  # there was nothing to cut, so there is no surface either
        self.apply(action, node)
        self.add_cylinders(cylinders)

    def within_material(self, cylinders: list) -> list:
        """Shorten the surfaces of a through cut to the pieces that its axis meets."""
        for c in cylinders:
            origin, spans = c.origin * 1000, []
            for low, high in self.added:
                with np.errstate(divide="ignore", invalid="ignore"):
                    a = (low - 1e-6 - origin) / c.axis
                    b = (high + 1e-6 - origin) / c.axis
                flat = np.abs(c.axis) < 1e-9
                if np.any(flat & ((origin < low - 1e-6) | (origin > high + 1e-6))):
                    continue
                enter = np.max(np.minimum(a, b)[~flat])
                leave = np.min(np.maximum(a, b)[~flat])
                if leave > enter:
                    spans.append((enter / 1000, leave / 1000))
            if spans:
                first, last = min(s[0] for s in spans), max(s[1] for s in spans)
                c.start, c.end = max(c.start, first), min(c.end, last)
        return cylinders

    def add_cylinders(self, cylinders: list) -> None:
        if len(self.shape.cylinders) + len(cylinders) > MOST_CIRCLES:
            raise ValueError("there are too many round surfaces")
        self.shape.cylinders += [c for c in cylinders if c.end > c.start]

    def sketch(self, args: list) -> Sketch:
        if not args or args[0][0] != "name" or args[0][1] not in self.sketches:
            raise Unsupported("the outline it uses was not found")
        sketch = self.sketches[args[0][1]]
        if sketch.region is None:
            raise Unsupported(sketch.why or "the outline could not be read")
        self.room(sketch.region)
        return sketch

    def span(self, frame: Frame3) -> tuple[float, float]:
        """How far the body reaches either side of a sketch plane, along its normal."""
        if self.box is None:
            raise Unsupported("there is nothing to cut yet")
        along = (_corners(self.box) - frame.at) @ frame.rot[:, 2]
        return float(along.min()), float(along.max())

    def extrude(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        sketch = self.sketch(args)
        get = lambda key: self.value(options[key], {}) if key in options else None  # noqa: E731
        removing = word == "cut"
        action = "add"
        if removing:
            action = "keep" if get("outside") else "cut"
        frame, region = sketch.frame, sketch.region
        key = "depth" if removing else "height"
        size = get(key) if key in options else (self.value(args[1], {}) if len(args) > 1 else None)
        start = _mm(get("from")) if "from" in options else 0.0
        down, both = bool(get("down")), bool(get("both"))
        draft = _deg(get("draft")) if "draft" in options else 0.0
        through = size is None
        if through and not removing:
            raise ValueError("the height is missing")
        floor, node, straight = None, None, False
        if removing and down and not through:
            what = f"'down' on the cut '{name}'"
            effect = "not used: the cut goes into the sketch plane as usual"
            self.gap(what, line, effect, material=False)
        if through:
            low, high = self.span(frame)
            z0, z1 = low - 1, high + 1
            if not both and ("from" in options or down):
                z1 = -start
            clip = (max(low, z0), min(high, z1))
            node = _extrusion(region, frame, z0, z1)
            straight = bool(draft)
        else:
            h = _mm(size)
            if h < 0 and not removing:
                h, down = -h, not down
            if h <= 0:
                raise ValueError(f"the {key} must be above zero")
            sign = -1 if removing or down else 1
            if both:
                z0, z1 = -h / 2, h / 2
            else:
                z0, z1 = sorted((sign * start, sign * (start + h)))
                if removing:
                    floor = z0
            clip = (z0, z1)
            lead = OVERSHOOT if removing and not both else 0.0
            if draft:
                slope = math.tan(math.radians(draft))
                if both:
                    stations = [(z0, h / 2 * slope), (0.0, 0.0), (z1, h / 2 * slope)]
                else:
                    entry = sign * start
                    stations = [(entry - sign * lead, -lead * slope), (entry + sign * h, h * slope)]
                node = _drafted(region, frame, sorted(stations))
            if node is None:
                node = _extrusion(region, frame, z0, z1 + lead)
                if draft:
                    straight = True
        if straight:
            self.gap(f"tilted faces (draft) on '{name}'", line, "drawn with straight sides")
        cylinders = []
        if not draft:
            cylinders = _circle_cylinders(region, frame, *clip, action == "cut", name)
            if through:
                self.within_material(cylinders)
        caps = self.caps(frame, clip, down if not removing else True, floor)
        self.record(name, action, node, cylinders, line, caps)
        if sketch.lost:
            self.gap(sketch.lost, line, "left off the drawing")

    def caps(self, frame: Frame3, clip, down: bool, floor) -> dict:
        n, x = frame.rot[:, 2], frame.rot[:, 0]
        low = (-n, frame.point((0, 0, clip[0])), x)
        high = (n, frame.point((0, 0, clip[1])), x)
        first, last = (high, low) if down else (low, high)
        caps = {"start": first, "end": last}
        if np.max(np.abs(n)) < 0.999:  # a tilted plane has no world side names
            caps.update(top=high, bottom=low)
        if floor is not None:
            caps["floor"] = (n, frame.point((0, 0, floor)), x)
        return caps

    def revolve(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        sketch = self.sketch(args)
        get = lambda key: self.value(options[key], {}) if key in options else None  # noqa: E731
        action = "add" if word == "revolve" else ("keep" if get("outside") else "cut")
        axis = options.get("axis")
        if axis is None:
            raise ValueError("the axis is missing")
        if axis[0] == "name" and axis[1] in ("x", "y"):
            a = np.array([1.0, 0] if axis[1] == "x" else [0, 1.0])
            out = np.array([0, 1.0] if axis[1] == "x" else [1.0, 0])
        else:
            a = _unit([_number(v) for v in self.value(axis, {})])
            out = np.array([-a[1], a[0]])
        origin = out * (_mm(get("at")) if "at" in options else 0.0)
        angle = _deg(get("angle")) if "angle" in options else 360.0
        if not 0 < abs(angle) <= 360.0001:
            raise ValueError("the angle must be above 0 and at most 360 degrees")
        frame = sketch.frame
        u, v, n = frame.rot.T
        radial = u * out[0] + v * out[1]
        along = np.cross(radial, n)  # turning about this carries `radial` towards the normal
        if angle < 0:
            along, angle = -along, -angle
        # The height direction in sketch coordinates.
        rise = np.array([along @ u, along @ v])
        low, high = np.array(_reach(sketch.region, out)) - origin @ out
        sides = [s for s, there in ((1, high > 1e-4), (-1, low < -1e-4)) if there] or [1]
        full = angle >= 359.9999
        hinge = len(sides) == 2 and not full
        at = frame.point((origin[0], origin[1], 0))
        halves = []
        for side in sides:
            # A part turn carries a one-sided outline towards the sketch normal. With material on
            # both sides the sketch turns as one, like a hinge: the positive side goes away.
            turn = 1 if full else -1 if hinge else side
            matrix = np.array([out * side, rise * turn])
            region = _transform(sketch.region, matrix, -matrix @ origin)
            r = radial * side
            rot = np.column_stack([r, np.cross(along * turn, r), along * turn])
            halves.append((region, Frame3(rot, at)))
        groups = [([region], turned) for region, turned in halves]
        if full and len(sides) == 2:
            # Both halves sweep the same whole turn, so one solid holds them, folded on to one side.
            matrix = np.array([-out, rise])
            mirrored = _transform(sketch.region, matrix, -matrix @ origin)
            groups = [([halves[0][0], mirrored], halves[0][1])]
        nodes, cylinders = [], []
        for regions, turned in groups:
            clipped = [_right_of_axis(r) for r in regions]
            region = clipped[0] if len(clipped) == 1 else {"op": "union", "of": clipped}
            nodes.append(
                {
                    "op": "revolve",
                    "region": region,
                    "angle": _clean([min(angle, 360)])[0],
                    "frame": turned.flat(),
                }
            )
            cylinders += _turned_cylinders(regions, turned, action == "cut", name)
        node = _union(nodes)
        self.record(name, action, node, cylinders, line)
        if sketch.lost:
            self.gap(sketch.lost, line, "left off the drawing")

    def route(self, node: tuple):
        """A tube or sweep path: (points, helix or None)."""
        if node[0] == "call" and node[1] == ("name", "helix"):
            return None, node[3]
        if node[0] == "call" and node[1] == ("name", "spline"):
            points = np.array([self.triple(p) for p in self.value(node[2][0], {})])
            return _spline(points), None
        return [self.triple(p) for p in self.value(node, {})], None

    def helix(self, options: dict):
        get = lambda key: self.value(options[key], {})  # noqa: E731
        about = options.get("about", ("name", "z"))
        if about[0] == "name" and about[1] in ("x", "y", "z"):
            axis = np.eye(3)["xyz".index(about[1])]
            frame = Frame3(make_frame(np.zeros(3), axis).rot, np.zeros(3))
        else:
            frame = self.support(about)
        pitch, turns = _mm(get("pitch")), _number(get("turns"))
        if not 0 < turns <= 500 or not abs(pitch) > 0:
            raise ValueError("a helix needs a pitch and a number of turns above zero")
        steps = min(max(math.ceil(turns * 32), 8), 800)
        hand = -1 if options.get("hand", ("name", "right"))[1] == "left" else 1
        angles = np.linspace(0, 2 * math.pi * turns, steps + 1)
        return frame, pitch, hand, angles

    def swept(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        """tube(), sweep() and cuts along a path."""
        get = lambda key: self.value(options[key], {}) if key in options else None  # noqa: E731
        action = "cut" if word == "cut" else "add"
        along = options.get("along") or (args[-1] if args else None)
        if along is None:
            raise ValueError("the path is missing")
        points, helix = self.route(along)
        section = self.sketch(args) if word == "sweep" or (word == "cut" and args) else None
        cylinders = []
        if section is None:
            r = _mm(get("d")) / 2
            wall = _mm(get("wall")) if "wall" in options else 0.0
            if r <= 0 or not 0 <= wall < r:
                raise ValueError("a tube needs a diameter above zero and a wall under its radius")
            n = min(max(_segments(r), 16), 48)
            a = np.linspace(0, 2 * math.pi, n, endpoint=False)
            ring = np.column_stack([np.cos(a), np.sin(a)])
            flats = [ring * r] + ([ring * (r - wall)] if wall else [])
        else:
            loops = _loops(section.region)
        if helix is not None and section is None:
            frame, pitch, hand, angles = self.helix(helix)
            centre = _mm(self.value(helix["d"], {})) / 2
            sections = []
            for t in angles:
                radial = np.array([math.cos(t * hand), math.sin(t * hand), 0])
                tangent = _unit(
                    [*(hand * centre * np.array([-radial[1], radial[0]])), pitch / (2 * math.pi)]
                )
                z = frame.rot @ tangent
                x = frame.rot @ radial
                here = frame.point(radial * centre + [0, 0, pitch * t / (2 * math.pi)])
                turned = Frame3(np.column_stack([x, np.cross(z, x), z]), here)
                sections.append(
                    {"loops": [[_clean(p) for p in f] for f in flats], "frame": turned.flat()}
                )
        elif helix is not None:
            frame, pitch, hand, angles = self.helix(helix)
            axis = frame.rot[:, 2]
            sections = []
            for t in angles:
                c, s = math.cos(t * hand), math.sin(t * hand)
                k = np.array(
                    [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]]
                )
                turn = np.eye(3) + s * k + (1 - c) * (k @ k)
                start = section.frame
                at = frame.at + turn @ (start.at - frame.at) + axis * pitch * t / (2 * math.pi)
                sections.append(
                    {
                        "loops": [[_clean(p) for p in f] for f in loops],
                        "frame": Frame3(turn @ start.rot, at).flat(),
                    }
                )
        else:
            bend = _mm(get("bend")) if "bend" in options else 0.0
            line3 = _bend(list(points), bend)
            if not 2 <= len(line3) <= 600:
                raise Unsupported("the path has too few or too many points")
            closed = len(line3) > 3 and np.linalg.norm(line3[0] - line3[-1]) < 1e-6
            if section is None:
                rot = make_frame(np.zeros(3), line3[1] - line3[0]).rot
                world = [line3[0] + f @ rot[:, :2].T for f in flats]
                if len(line3) == 2:
                    start, end = line3
                    length = float(np.linalg.norm(end - start)) / 1000
                    cylinders = [
                        Cylinder(
                            start / 1000,
                            _unit(end - start),
                            float(np.abs(f[0]).max()) / 1000,
                            0.0,
                            length,
                            (i > 0) != (action == "cut"),
                            name,
                        )
                        for i, f in enumerate(flats)
                    ]
            else:
                world = [p @ section.frame.rot[:, :2].T + section.frame.at for p in loops]
            sections = _sweep_along(line3, world, closed)
        node = {"op": "loft", "sections": sections}
        if helix is None and closed:
            node["closed"] = True
        self.record(name, action, node, cylinders, line)

    def loft(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        action = "add"
        if word == "cut":
            action = "keep" if "outside" in options else "cut"
        which = options.get("loft") if word == "cut" else args[0]
        if which is None or which[0] != "list":
            raise ValueError("a loft needs a list of outlines")
        sketches = [self.sketch([n]) for n in which[1]]
        loops = [_loops(s.region) for s in sketches]
        frames = [s.frame for s in sketches]
        if "to" in options and len(loops) == 1:
            apex = self.triple(self.value(options["to"], {}))
            base = frames[0]
            frames.append(Frame3(base.rot, apex))
            loops.append([loop * 1e-4 for loop in loops[0]])
        if len(loops) < 2 or len({len(x) for x in loops}) != 1:
            raise Unsupported("the outlines do not match each other")
        for i in range(len(loops[0])):
            sizes = {len(x[i]) for x in loops}
            circles = [s.region["op"] == "circle" for s in sketches]
            if len(sizes) > 1 or (any(circles) and not all(circles)):
                n = min(max(max(sizes), 64), 128)
                for x in loops:
                    x[i] = _resample(x[i], n)
        sections = [
            {"loops": [[_clean(p) for p in loop] for loop in x], "frame": f.flat()}
            for x, f in zip(loops, frames, strict=True)
        ]
        n = frames[0].rot[:, 2]
        heights = [f.at @ n for f in frames]
        caps = self.caps(
            frames[0],
            (min(heights) - heights[0], max(heights) - heights[0]),
            heights[-1] < heights[0],
            None,
        )
        self.record(name, action, {"op": "loft", "sections": sections}, [], line, caps)

    def hole(self, name: str, args: list, options: dict, line: int) -> None:
        get = lambda key: self.value(options[key], {}) if key in options else None  # noqa: E731
        frame = self.support(args[0])
        where = self.value(options["at"], {})
        if not where:
            raise ValueError("no places are given")
        points = where if isinstance(where[0], list) else [where]
        if len(points) > 1000:
            raise ValueError("too many holes")
        if "d" in options:
            d = _mm(get("d"))
        else:
            size = str(get("thread")).split("x")[0]
            if size not in PILOT:
                raise ValueError("give the hole a diameter, for example d: 4.2 mm")
            d = PILOT[size]
        if d <= 0:
            raise ValueError("the hole needs a diameter above zero")
        low, high = self.span(frame)
        # A named frame may lie below the surface, so the tool clears outward from it as well.
        on = args[0][1] if args[0][0] == "index" else args[0]
        top = max(high, 0.0) if on[0] == "name" and on[1] in self.frames else 0.0
        blind = "depth" in options
        depth = _mm(get("depth")) if blind else max(-low, 0) + 1
        if depth <= 0:
            raise ValueError("the hole depth must be above zero")
        spots = [self.on_face(frame, p) for p in points]
        rel = [(p - frame.at) @ frame.rot[:, :2] for p in spots]
        places = [[*_clean(p), 0] for p in rel]
        region = lambda dia: {"op": "repeat", "of": _circle(dia / 2), "places": places}  # noqa: E731
        if len(places) == 1:
            region = lambda dia: _circle(dia / 2, rel[0])  # noqa: E731
        parts = [_extrusion(region(d), frame, -depth, top + OVERSHOOT)]
        far = depth if blind else min(depth, -low)
        cylinders = _circle_cylinders(region(d), frame, -far, top, True, name)
        if "counterbore_d" in options:
            wide, deep = _mm(get("counterbore_d")), _mm(get("counterbore_depth"))
            parts.append(_extrusion(region(wide), frame, -deep, top + OVERSHOOT))
            cylinders += _circle_cylinders(region(wide), frame, -deep, top, True, name)
        if "countersink_d" in options:
            wide = _mm(get("countersink_d"))
            angle = _deg(get("countersink_angle")) if "countersink_angle" in options else 90.0
            deep = (wide - d) / 2 / math.tan(math.radians(angle / 2))
            if deep <= 0:
                raise ValueError("the countersink must be wider than the hole")
            n = min(max(_segments(wide / 2), 24), 64)
            a = np.linspace(0, 2 * math.pi, n, endpoint=False)
            ring = np.column_stack([np.cos(a), np.sin(a)])
            for p in spots:
                sections = [
                    {
                        "loops": [[_clean(q) for q in ring * r]],
                        "frame": Frame3(frame.rot, p + frame.rot[:, 2] * z).flat(),
                    }
                    for r, z in ((d / 2, -deep), (wide / 2 + OVERSHOOT, OVERSHOOT))
                ]
                parts.append({"op": "loft", "sections": sections})
            if top:
                parts.append(_extrusion(region(wide), frame, 0.0, top + OVERSHOOT))
        if top or not blind:
            self.within_material(cylinders)
        n = frame.rot[:, 2]
        caps = {"floor": (n, frame.point((0, 0, -far)), frame.rot[:, 0])}
        self.record(name, "cut", _union(parts), cylinders, line, caps)

    def copies(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        """repeat, spin, mirror and move of earlier features."""
        get = lambda key: self.value(options[key], {}) if key in options else None  # noqa: E731
        names = []

        def walk(node):
            if node[0] == "bin" and node[1] == "+":
                walk(node[2])
                walk(node[3])
            elif node[0] == "list":
                for item in node[1]:
                    walk(item)
            elif node[0] == "name" and node[1] in self.features:
                names.append(node[1])
            else:
                raise Unsupported("it copies a step that could not be drawn")

        walk(args[0])
        kept = [n for n in names if not self.features[n].edges]
        if len(kept) < len(names):
            what = "copies of rounded or bevelled edges"
            self.gap(what, line, "drawn with sharp edges", material=False)
            if not kept:
                self.features[name] = Feature("add", [self.body], [], self.box, edges=True)
                return
            names = kept
        transforms, mirror = [], None
        if word == "repeat" and "at" in options:
            for p in get("at"):
                p = self.triple(p) if len(p) == 3 else np.array([*self.pair(p), 0])
                if np.linalg.norm(p) > 1e-9:
                    transforms.append((np.eye(3), p))
        elif word == "repeat":
            step = self.triple(get("by"))
            count = _count(get("count"), 500)
            transforms = [(np.eye(3), step * k) for k in range(1, count)]
        elif word == "spin":
            count = _count(get("count"), 500)
            axis = np.eye(3)["xyz".index(options.get("about", ("name", "z"))[1])]
            step = math.radians(_deg(get("step"))) if "step" in options else 2 * math.pi / count
            k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
            for i in range(1, count):
                c, s = math.cos(step * i), math.sin(step * i)
                transforms.append((np.eye(3) + s * k + (1 - c) * (k @ k), np.zeros(3)))
        elif word == "mirror":
            plane = self.support(options["across"])
            normal = plane.rot[:, 2]
            mirror = (normal, float(normal @ plane.at))
        else:
            transforms = [(np.eye(3), self.triple(get("by")))]
        groups = []
        for action in ("add", "cut", "keep"):
            chosen = [self.features[n] for n in names if self.features[n].action == action]
            if chosen and (transforms or mirror):
                groups.append((action, chosen, _union([node for f in chosen for node in f.nodes])))
        times = 2 if mirror else len(transforms) + (word != "move")
        seeds = [seed for _, _, seed in groups]
        surfaces = sum(len(f.cylinders) for _, chosen, _ in groups for f in chosen)
        if (
            sum(map(_size, seeds)) * times > MOST_COPIES
            or _too_large([*seeds, *([self.body] if self.body else [])], MOST_OUTLINES)
            or _too_large(seeds, MOST_OUTLINES, times)
        ):
            raise ValueError("there are too many copies")
        if surfaces * times > MOST_CIRCLES:
            raise ValueError("there are too many round surfaces")
        # With nothing to move, the copies are the steps themselves, named as often as written.
        if not groups and sum(len(self.features[n].nodes) for n in names) > MOST_COPIES:
            raise ValueError("there are too many copies")
        nodes, cylinders = [], []
        record = Feature("add", [], [])
        for action, chosen, seed in groups:
            own = [c for f in chosen for c in f.cylinders]
            if mirror:
                normal, offset = mirror
                node = {"op": "mirror", "of": seed, "normal": _clean(normal), "offset": offset}
                flip = np.eye(3) - 2 * np.outer(normal, normal)
                moved = [_moved(c, flip, 2 * offset * normal) for c in own]
            else:
                frames = [Frame3(r, t).flat() for r, t in transforms]
                node = {"op": "repeat", "of": seed, "frames": frames}
                moved = [_moved(c, r, t) for r, t in transforms for c in own]
            node = {**node, "id": name, "line": line}
            self.apply(action, node)
            nodes += [seed, node] if word != "move" else [node]
            cylinders += moved
            record.action = action
            record.cylinders += own + moved
        if not nodes and (transforms or mirror):
            raise Unsupported("it copies a step that could not be drawn")
        record.nodes = nodes or [n for f in names for n in self.features[f].nodes]
        record.box = _join([_box3(n) for n in record.nodes])
        self.add_cylinders(cylinders)
        self.features[name] = record

    def boolean(self, name: str, word: str, args: list, line: int) -> None:
        a, b = (self.features.get(x[1]) if x[0] == "name" else None for x in args)
        if a is None or b is None:
            raise Unsupported("it combines a step that could not be drawn")
        first, second = _union(a.nodes), _union(b.nodes)
        if _size(first) + _size(second) > MOST_COPIES or _too_large([first, second], MOST_OUTLINES):
            raise ValueError("there are too many copies")
        op = {"union": "union", "difference": "cut", "intersection": "intersect"}[word]
        node = {"op": op, "of": [first, second], "id": name, "line": line}
        if word == "difference":
            for c in b.cylinders:
                c.hole = not c.hole
        self.body, self.box = node, _box3(node)
        self.features[name] = Feature("add", [node], a.cylinders + b.cylinders, self.box)

    def clip(self, name: str, word: str, options: dict, line: int) -> None:
        """split() and cut(above:/below:): remove everything on one side of a plane."""
        if self.body is None:
            raise Unsupported("there is nothing to cut yet")
        if word == "split":
            plane = self.support(options["by"])
            keep = 1 if _count(self.value(options["half"], {})) == 1 else -1
        else:
            side = "above" if "above" in options else "below"
            plane = self.support(options[side])
            keep = -1 if side == "above" else 1
        rel = (_corners(self.box) - plane.at) @ plane.rot
        low, high = rel.min(0) - 1, rel.max(0) + 1
        z0, z1 = (0.0, high[2]) if keep < 0 else (low[2], 0.0)
        n = plane.rot[:, 2]
        if z1 - z0 > 1e-6:
            flat = [[low[0], low[1]], [high[0], low[1]], [high[0], high[1]], [low[0], high[1]]]
            tool = _extrusion(_polygon(flat), plane, z0, z1)
            self.apply("cut", {**tool, "id": name, "line": line})
        offset = float(n @ plane.at) / 1000
        kept = []
        for c in self.shape.cylinders:
            ends = [keep * (n @ (c.origin + c.axis * t) - offset) for t in (c.start, c.end)]
            # A surface whose axis lies beside the plane still shows on the kept side.
            reach = c.radius * math.sqrt(max(1 - (n @ c.axis) ** 2, 0))
            reach = max(reach, c.radius if abs(n @ c.axis) < 0.5 else 0.0)
            if max(ends) + reach > 1e-9:
                if min(ends) < -1e-9 and abs(n @ c.axis) > 0.999:
                    t = (offset - n @ c.origin) / (n @ c.axis)
                    if ends[0] < 0:
                        c.start = t
                    else:
                        c.end = t
                kept.append(c)
        self.shape.cylinders = kept
        on_side = _corners(self.box)
        on_side = on_side - np.outer(np.minimum(keep * (on_side @ n - offset * 1000), 0), keep * n)
        self.box = _bounds(on_side)
        self.features[name] = Feature("add", [self.body], [], self.box)

    def imported(self, name: str, word: str, args: list, options: dict, line: int) -> None:
        source = options["import"] if word == "cut" else args[0]
        action = "cut" if word == "cut" else "add"
        env = None
        if source[0] == "name" and source[1] in self.uses:
            file, env = self.uses[source[1]], self.env.get(source[1])
        elif source[0] == "str":
            file = source[1]
        else:
            raise Unsupported("it imports something that was not found")
        if "scale" in options:
            raise Unsupported("a scaled import")
        at = Frame3(np.eye(3), np.zeros(3))
        if "origin" in options:
            where = options["origin"]
            if where[0] == "call" or where[0] == "name" and where[1] in self.frames:
                at = self.support(where)
            else:
                at = Frame3(np.eye(3), self.triple(self.value(where, {})))
        suffix = file.lower().removesuffix(".txt").rsplit(".", 1)[-1]
        if suffix == "stl":
            tree, cylinders = _stl(part_file(self.path.parent, file)), []
        elif suffix == "part":
            if self.depth >= 4:
                raise Unsupported("parts are imported inside each other too deeply")
            found = part_file(self.path.parent, file)
            if env is None:
                env = read_part(found, {}, budget=Budget(seen=self.seen)).env
            sub = _read(found, env, self.depth + 1, self.seen)
            for g in sub.gaps:
                self.shape.gaps.append(ShapeGap(g.what, line, f"in {file}: {g.effect}"))
            self.shape.complete &= sub.complete
            tree, cylinders = sub.tree, sub.cylinders
            if tree is None:
                raise Unsupported(f"nothing in {file} could be drawn")
        else:
            raise Unsupported(f"an imported .{suffix} file")
        node = {"op": "place", "of": tree, "frame": at.flat()}
        moved = [_moved(c, at.rot, at.at) for c in cylinders]
        for c in moved:
            c.feature = name
            c.hole = c.hole != (action == "cut")
        self.record(name, action, node, moved, line)

    def step(self, name: str, node: tuple, line: int) -> None:
        _, (_, word), args, options = node
        if word == "extrude":
            if "wrap" in options:
                raise Unsupported("an outline wrapped on to a curved face")
            self.extrude(name, word, args, options, line)
        elif word == "cut":
            if "above" in options or "below" in options:
                self.clip(name, word, options, line)
            elif "import" in options:
                self.imported(name, word, args, options, line)
            elif "loft" in options:
                self.loft(name, word, args, options, line)
            elif "along" in options:
                self.swept(name, word, args, options, line)
            elif "axis" in options:
                self.revolve(name, word, args, options, line)
            elif "wrap" in options or "sew" in options or "surface" in options or "skin" in options:
                raise Unsupported("a surface cut")
            else:
                self.extrude(name, word, args, options, line)
        elif word == "revolve":
            self.revolve(name, word, args, options, line)
        elif word == "loft":
            self.loft(name, word, args, options, line)
        elif word in ("tube", "sweep"):
            self.swept(name, word, args, options, line)
        elif word == "hole":
            self.hole(name, args, options, line)
        elif word in ("repeat", "spin", "mirror", "move"):
            self.copies(name, word, args, options, line)
        elif word in ("union", "difference", "intersection"):
            self.boolean(name, word, args, line)
        elif word == "split":
            self.clip(name, word, options, line)
        elif word == "import":
            self.imported(name, word, args, options, line)
        elif word in ("fillet", "chamfer"):
            if not self.eased(word, args, options):
                what = "rounded edges (fillet)" if word == "fillet" else "bevelled edges (chamfer)"
                self.gap(what, line, "drawn with sharp edges", material=False)
            if self.body is not None:
                self.features[name] = Feature("add", [self.body], [], self.box, edges=True)
        else:
            known = {
                "shell": ("hollowed walls (shell)", "drawn solid, without the hollow"),
                "sculpt": ("a sculpted shape", "left out of the drawing"),
                "draft": ("tilted faces (draft)", "drawn with straight faces"),
            }
            raise Unsupported(*known.get(word, (f"{word}()", "left out of the drawing")))

    def eased(self, word: str, args: list, options: dict) -> bool:
        """Round or bevel every edge of a part that is one plain block or disc so far. Anything
        else is left to be listed: telling which edges are meant needs a CAD kernel."""
        match args:
            case [("attr", ("name", of), "edges"), *rest]:
                pass
            case [("call", ("name", "edges"), [("name", of)], more), *rest] if not more:
                pass
            case _:
                return False
        key = "r" if word == "fillet" else "d"
        size = options.get(key, rest[0] if len(rest) == 1 else None)
        feature = self.features.get(of)
        if size is None or set(options) - {key} or feature is None or self.body is None:
            return False
        node = feature.nodes[0]
        if node is not self.body or node["op"] != "extrude":
            return False
        made = _eased(node, _mm(self.value(size, {})), word == "fillet")
        if made is None:
            return False
        self.body = feature.nodes[0] = made
        return True

    # ---- statements

    def statement(self, line: int, toks: list) -> None:
        self.line = line
        word = toks[0][1]
        assigns = len(toks) > 2 and toks[1][1] == "="
        if assigns:
            name = word
            if toks[2][0] != "name" or len(toks) < 4 or toks[3][1] != "(":
                return
            parser = _Parser(toks, 2)
            node = parser.expr()
            parser.done()
            try:
                self.step(name, node, line)
            except Exception as error:  # one bad step must not stop the drawing
                self.features.pop(name, None)
                if getattr(error, "effect", ""):
                    self.gap(str(error), line, error.effect)
                else:
                    self.gap(
                        f"{node[1][1]} '{name}'", line, f"left out of the drawing: {_why(error)}"
                    )
        elif word == "color" and toks[1][0] == "str":
            found = re.fullmatch(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", toks[1][1])
            if found:
                digits = found[1] if len(found[1]) == 6 else "".join(c * 2 for c in found[1])
                self.shape.color = "#" + digits.lower()
        elif word == "sketch":
            self.read_sketch(toks)
        elif word == "let":
            self.let(toks)
        elif word == "use":
            parser = Parser(toks, 3)
            _, _, args, _ = parser.expr()
            self.uses[toks[1][1]] = evaluate(args[0], self.env)
        elif word == "frame":
            self.frame(toks)
        elif word not in QUIET:
            self.gap(f"the step '{word}'", line, "left out of the drawing")

    def let(self, toks: list) -> None:
        name = toks[1][1]
        parser = _Parser(toks, 3)
        if toks[3][1] == "formula":
            parser.take()
            parser.take("(")
            params = []
            while parser.toks[parser.pos][1] != "is":
                params.append(parser.take()[1])
                parser.take(",")
            parser.take("is")
            parser.take(":")
            self.formulas[name] = (params, parser.ranged())
        elif name not in self.env:
            self.env[name] = self.value(parser.expr(), {})

    def frame(self, toks: list) -> None:
        name = toks[1][1]
        node = _Parser(toks, 3).expr()
        if node[0] != "call" or node[1][0] != "name":
            return
        function = node[1][1]
        if function == "place":
            at = node[3].get("at")
            if node[2] and at is not None:
                value = self.value(at, {})
                if value and isinstance(value[0], list):
                    on = self.support(node[2][0])
                    self.frames[name] = [Frame3(on.rot, self.on_face(on, p)) for p in value]
                    return
            self.frames[name] = self.placed(node)
        elif function == "spin":
            base = self.support(node[2][0])
            count = _count(self.value(node[3]["count"], {}))
            i = "xyz".index(node[3].get("about", ("name", "z"))[1])
            out = []
            for k in range(count):
                angle = 2 * math.pi * k / count
                turn = np.eye(3)
                a, b = (i + 1) % 3, (i + 2) % 3
                turn[a, a] = turn[b, b] = math.cos(angle)
                turn[b, a], turn[a, b] = math.sin(angle), -math.sin(angle)
                out.append(Frame3(turn @ base.rot, turn @ base.at))
            self.frames[name] = out

    def read_sketch(self, toks: list) -> None:
        name = toks[1][1]
        sketch = self.sketches[name] = Sketch()
        try:
            brace = next(i for i, t in enumerate(toks) if t[1] == "{")
            parser = _Parser(toks[:brace], 3)
            support = parser.expr()
            parser.done()
            sketch.frame = self.support(support)
            names, used, pos = {}, set(), brace + 1
            while pos < len(toks) - 1:
                parser = _Parser(toks, pos + 2)
                node = parser.expr()
                # An outline named like a parameter is not a use of itself.
                mentioned: set = set()
                _used(node, mentioned)
                used |= mentioned & names.keys()
                made = self.region(node, names, {}, sketch)
                if made is not None:
                    names[toks[pos][1]] = self.profiles[toks[pos][1]] = made
                pos = parser.pos
            loose = [self.ringed(r) for n, r in names.items() if n not in used]
            if loose:
                sketch.region = loose[0] if len(loose) == 1 else _combined("union", loose)
                _box2(sketch.region)
            else:
                sketch.why = sketch.lost or "the outline is empty"
        except Unsupported as error:
            sketch.why = str(error)
        except Exception as error:  # reported where the sketch is used
            sketch.why = f"the outline '{name}' could not be read: {_why(error)}"

    def read(self) -> Shape:
        self.version, kind, _, statements = load(self.path)
        if kind != "part":
            self.gap("not a part file", 1, "nothing to draw")
            return self.shape
        for line, text in statements:
            try:
                toks = tokens(text)
                if toks:
                    self.statement(line, toks)
            except Exception as error:  # as above; a later step reports what it cannot find
                word = text.split()[0] if text.split() else ""
                if word not in QUIET:
                    self.gap(f"the step '{word}'", line, f"left out of the drawing: {_why(error)}")
        self.shape.tree = self.body
        if self.body is None:
            self.shape.complete = False
            if not self.shape.gaps:
                self.gap("no solid", 1, "the file has no step that makes a solid")
        unique = {}
        for c in self.shape.cylinders:
            key = (*np.round(c.origin, 7), *np.round(c.axis, 5), round(c.radius, 7))
            unique[(*key, round(c.start, 7), round(c.end, 7), c.hole)] = c
        self.shape.cylinders = list(unique.values())
        return self.shape


def _why(error: Exception) -> str:
    if isinstance(error, RecursionError):
        return "it is nested too deeply"
    if isinstance(error, KeyError):
        return f"{error} is missing"
    if isinstance(error, ValueError):
        return str(error)
    return "it is written in a way that is not read"


def _used(node, used: set) -> None:
    """Names of outlines that another outline builds on."""
    if isinstance(node, tuple):
        if node and node[0] == "name":
            used.add(node[1])
        for child in node[1:]:
            _used(child, used)
    elif isinstance(node, list):
        for child in node:
            _used(child, used)
    elif isinstance(node, dict):
        for child in node.values():
            _used(child, used)


def _inside_outline(p: np.ndarray, loop: np.ndarray, margin: float) -> bool:
    inside = False
    for a, b in zip(loop, np.roll(loop, -1, axis=0), strict=True):
        d = b - a
        t = np.clip((p - a) @ d / max(d @ d, 1e-12), 0, 1)
        gap = np.linalg.norm(p - a - t * d)
        if gap < margin - 1e-9:
            return False
        if gap < 1e-9 and margin <= 0:
            return True  # on the edge itself
        if (a[1] > p[1]) != (b[1] > p[1]):
            inside ^= bool(p[0] < a[0] + d[0] * (p[1] - a[1]) / d[1])
    return inside


def _transform(region: dict, m: np.ndarray, t: np.ndarray) -> dict:
    """A region under p -> m p + t, where m turns and may mirror."""
    mirrored = np.linalg.det(m) < 0
    if mirrored:
        region, m = _flip(region, "x"), m @ np.diag([1.0, -1.0])
    turn = math.degrees(math.atan2(m[1, 0], m[0, 0]))
    if abs(turn) < 1e-9 and np.linalg.norm(t) < 1e-9:
        return region
    if abs(turn) < 1e-9 and region["op"] == "polygon":
        return {**region, "points": [_clean(np.array(p) + t) for p in region["points"]]}
    if abs(turn) < 1e-9 and region["op"] == "circle":
        return {**region, "at": _clean(np.array(region["at"]) + t)}
    return {"op": "place", "of": region, "at": _clean(t), "turn": _clean([turn])[0]}


def _reach(region: dict, direction: np.ndarray) -> tuple[float, float]:
    """How far the material of an outline goes along a direction, both ways."""
    ends = []
    for leaf, rot, at, sign, grow in _outlines(region):
        if sign < 0:
            continue
        if leaf["op"] == "circle":
            middle = float((at + rot @ np.array(leaf["at"])) @ direction)
            ends += [middle - leaf["r"] - grow, middle + leaf["r"] + grow]
        else:
            along = (np.array(leaf["points"]) @ rot.T + at) @ direction
            ends += [along.min() - grow, along.max() + grow]
    return (min(ends), max(ends)) if ends else (0.0, 0.0)


def _right_of_axis(region: dict) -> dict:
    """The part of a revolved outline at positive radius."""
    low, high = _box2(region)
    if low[0] >= -1e-6:
        return region
    right = [[0, low[1] - 1], [max(high[0], 0) + 1, low[1] - 1]]
    right += [[max(high[0], 0) + 1, high[1] + 1], [0, high[1] + 1]]
    return {"op": "intersect", "of": [region, _polygon(right)]}


def _covers(region: dict, p: np.ndarray) -> bool:
    """Whether a point is in the material of an outline."""
    op = region["op"]
    if op == "circle":
        return bool(np.linalg.norm(p - region["at"]) <= region["r"])
    if op == "polygon":
        return _inside_outline(p, np.array(region["points"]), 0.0)
    if op == "union":
        return any(_covers(r, p) for r in region["of"])
    if op == "intersect":
        return all(_covers(r, p) for r in region["of"])
    if op == "cut":
        first, *tools = region["of"]
        return _covers(first, p) and not any(_covers(r, p) for r in tools)
    if op == "offset":
        return _covers(region["of"], p)
    places = region["places"] if op == "repeat" else [[*region["at"], region["turn"]]]
    return any(_covers(region["of"], _turn2(-t) @ (p - [x, y])) for x, y, t in places)


def _turned_cylinders(regions: list, frame: Frame3, removing: bool, name: str) -> list:
    """Surfaces swept by the edges of revolved outlines that run along the axis.

    `regions` are the outlines before they are clipped at the axis: one, or the two halves of
    a whole turn, where an edge inside the other half is not a surface.
    """
    out = []
    for region in regions:
        for leaf, rot, at, sign, _ in _outlines(region):
            if leaf["op"] != "polygon":
                continue
            p = np.array(leaf["points"]) @ rot.T + at
            following = np.roll(p, -1, axis=0)
            anticlockwise = np.sum(p[:, 0] * following[:, 1] - following[:, 0] * p[:, 1]) > 0
            for a, b in zip(p, following, strict=True):
                if abs(a[0] - b[0]) > 1e-4 or abs(a[1] - b[1]) < 1e-3 or a[0] < 1e-3:
                    continue
                middle, step = (a + b) / 2, np.array([1e-3, 0])
                if len(regions) > 1 and all(
                    any(_covers(r, q) for r in regions) for q in (middle - step, middle + step)
                ):
                    continue
                # Material is left of an anticlockwise edge: going up, that is towards the axis.
                inside_axis = (b[1] > a[1]) == anticlockwise
                hole = (not inside_axis) != ((sign < 0) != removing)
                low, high = sorted((a[1], b[1]))
                out.append(
                    Cylinder(
                        frame.at / 1000,
                        frame.rot[:, 2].copy(),
                        float(a[0]) / 1000,
                        float(low) / 1000,
                        float(high) / 1000,
                        bool(hole),
                        name,
                    )
                )
    return out


def _read(path: Path, env: dict, depth: int, seen: dict) -> Shape:
    key = ("shape", path.resolve(), depth, repr(env))
    if key not in seen:
        seen[key] = _draw(path, env, depth, seen)
    return deepcopy(seen[key])


def _draw(path: Path, env: dict, depth: int, seen: dict) -> Shape:
    reader = _Reader(path, env, depth, seen)
    try:
        return reader.read()
    except Exception as error:  # a file that cannot be read at all
        shape = Shape(complete=False)
        shape.gaps.append(ShapeGap("the part file", 0, f"nothing to draw: {error}"))
        return shape


def part_shape(
    path: Path, env: dict, material: str | None = None, seen: dict | None = None
) -> Shape:
    """The solid of one part, with `env` as `read_part` leaves it."""
    return _read(Path(path), env, 0, {} if seen is None else seen)


def read_shape(path: Path, overrides: dict | None = None) -> Shape:
    try:
        env = read_part(Path(path), overrides or {}).env
    except Exception as error:  # reported as a gap
        shape = Shape(complete=False)
        shape.gaps.append(ShapeGap("the part file", 0, f"nothing to draw: {error}"))
        return shape
    return part_shape(path, env)
