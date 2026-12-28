"""Every solid of a STEP file as a closed mesh of triangles, with its exact rounds and flats.

Each edge is cut into points once and both of its faces use those points, so faces meet
without gaps. Each face is laid flat in its surface's own two coordinates, triangulated
there, and made to follow the surface. A face that cannot be read is closed with a flat
cover from its own edges and named: nothing is left out in silence. Lengths are in mm.
"""

from __future__ import annotations

import gc
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from ..api import InputError
from . import check, curves, flat, plain
from .curves import TURN
from .route import route
from .step import Tree
from .surfaces import Ball, Cone, Plane, surface
from .text import File, damaged

CHORD = 0.01  # mm between a curve and the straight pieces put for it
MOST_POINTS = 1_500_000  # in all the parts together
MOST_SECONDS = 60.0  # for one part
OFF_SURFACE = 0.1
AT_POLE = 0.01  # mm; exporters round to a thousandth  # mm that an edge may miss its face by
_NAMES = {
    "OFFSET_SURFACE": "offset surface",
    "SURFACE_OF_REVOLUTION": "surface of revolution",
    "SURFACE_OF_LINEAR_EXTRUSION": "extruded surface",
    "B_SPLINE_SURFACE_WITH_KNOTS": "free-form surface",
    "": "free-form surface",
}


@dataclass
class Round:
    """All of one cylinder that a part has, whatever faces it was written as."""

    origin: np.ndarray
    axis: np.ndarray
    radius: float
    start: float
    end: float
    hole: bool
    share: float  # of a full turn that is there


@dataclass
class Flat:
    """One plane face: `count` triangles of the part from number `first` on."""

    origin: np.ndarray
    normal: np.ndarray  # out of the solid
    corners: np.ndarray  # (count, 3, 3)
    first: int
    count: int


@dataclass
class Part:
    name: str
    points: np.ndarray
    triangles: np.ndarray
    cylinders: list[Round] = field(default_factory=list)
    flats: list[Flat] = field(default_factory=list)
    gaps: list[tuple[str, str]] = field(default_factory=list)  # (what, effect)
    color: str | None = None
    closed: bool = True
    node: dict | None = None  # the part as one plain extrusion, where it is one


def volume(points, triangles) -> float:
    a, b, c = points[triangles].transpose(1, 0, 2)
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


def open_edges(triangles, count: int) -> int:
    """Edges that are not used once each way."""
    if not len(triangles):
        return 0
    a = triangles.ravel()
    b = triangles[:, [1, 2, 0]].ravel()
    there = np.sort(a * count + b)  # (np.unique is many times slower here)
    back = np.sort(b * count + a)
    twice = int((there[1:] == there[:-1]).sum())
    at = np.minimum(np.searchsorted(back, there), len(back) - 1)
    return twice + int((back[at] != there).sum())


class _Clock:
    """The time one part may take. While it runs, `tell` is called a few times a second, so
    that a press of Stop is heard."""

    def __init__(self, tell, share: float, words: str):
        self.tell, self.share, self.words = tell, share, words
        self.deadline = time.monotonic() + MOST_SECONDS
        self.next = 0.0
        self.stopped = False

    def late(self):
        now = time.monotonic()
        if now > self.next:
            self.next = now + 0.3
            try:
                self.tell(self.share, self.words)
            except BaseException:
                self.stopped = True
                raise
        if now > self.deadline:
            raise _Late


class _Late(Exception):
    pass


class _Face:
    __slots__ = ("key", "bounds", "where", "same", "loops", "surface", "kind", "why",
                 "hollow", "shell", "sense", "start", "end", "uv", "world")  # fmt: skip

    def __init__(self, key, hollow, shell=0, sense=1):
        self.key, self.hollow, self.shell, self.sense = key, hollow, shell, sense
        self.loops, self.surface, self.why = [], None, ""
        self.uv = None
        self.start = self.end = 0


class _Mesher:
    """One solid."""

    def __init__(self, f: File, body, chord: float, surfaces: dict, clock: _Clock):
        self.f, self.scale, self.angle = f, body.scale, body.angle
        self.chord, self.surfaces, self.clock = chord, surfaces, clock
        self.blocks: list[np.ndarray] = []
        self.count = 0
        self.corner: dict[int, int] = {}
        self.edges: dict[int, list[int]] = {}
        self.bad_edges: dict[int, str] = {}
        self.all = None

    def late(self):
        self.clock.late()

    def add(self, block: np.ndarray) -> list[int]:
        start = self.count
        self.blocks.append(block)
        self.count += len(block)
        if self.count > MOST_POINTS:
            raise InputError(
                "The shapes are too large to hold in memory. Leave out bought parts with real "
                "threads or lettering, and open the file again."
            )
        return list(range(start, self.count))

    def points(self) -> np.ndarray:
        if len(self.blocks) != 1:
            self.blocks = [np.concatenate(self.blocks) if self.blocks else np.empty((0, 3))]
        return self.blocks[0]

    def rewind(self, count: int):
        """Forget the points made after the first `count`."""
        if self.count != count:
            self.blocks = [self.points()[:count]]
            self.count = count

    # edges

    def gather(self, faces: list[_Face]):
        """Read every face's loops, then cut their edges into points, circles all at once."""
        f = self.f
        loops = []  # (face, forward, [(edge, along)] or a vertex or points)
        wanted: dict[int, tuple] = {}
        corners: dict[int, int] = {}  # vertex -> its point
        for n, face in enumerate(faces):
            if not n % 64:
                self.late()
            _, face.bounds, face.where, same = f[face.key][1]
            face.same = same == "T"
            for bound in face.bounds:
                _, loop, forward = f[bound][1]
                kind, args = f[loop]
                if kind == "EDGE_LOOP":
                    run = []
                    for oriented in args[1]:
                        edge, along = f.link(oriented)
                        run.append((edge, along))
                        if edge not in wanted:
                            _, a, b, curve, same_way = f[edge][1]
                            wanted[edge] = (
                                a,
                                b,
                                curve,
                                (same_way == "T") != curves.turned(f, curve),
                            )
                            corners[a] = corners[b] = 0
                    loops.append((face, forward == "T", "edges", run))
                elif kind == "VERTEX_LOOP":
                    corners[args[1]] = 0
                    loops.append((face, True, "vertex", args[1]))
                elif kind == "POLY_LOOP":
                    loops.append((face, forward == "T", "points", args[1]))
                else:
                    raise damaged("a face with no loop")
        at = curves.points(f, [f[v][1][1] for v in corners], self.scale)
        for v, i in zip(corners, self.add(at), strict=True):
            corners[v] = i
        self.corner = corners
        # A straight edge beside a free-form face is cut up too, or the skin along it would be
        # held to a chord across the whole side.
        beside = set()
        for face, _, what, run in loops:
            if what == "edges" and f.kind(face.where) in ("", "B_SPLINE_SURFACE_WITH_KNOTS"):
                beside.update(edge for edge, _ in run)
        self._cut(wanted, at, beside)
        poly: dict[int, int] = {}
        self.late()
        for face, forward, what, run in loops:
            if what == "vertex":
                ids = [corners[run]]
            elif what == "points":
                new = [p for p in run if p not in poly]
                if new:
                    ids_ = self.add(curves.points(f, new, self.scale))
                    poly.update(zip(new, ids_, strict=True))
                ids = [poly[p] for p in run]
            else:
                ids = []
                for edge, along in run:
                    cut = self.edges[edge]
                    ids += cut[:-1] if along else cut[:0:-1]
                    if edge in self.bad_edges:
                        face.why = self.bad_edges[edge]
            face.loops.append(ids if forward else ids[::-1])

    def _straight(self, corner_at, index_of, between) -> bool:
        """Whether a curve between two corners is the straight line between them."""
        a, b = corner_at[list(index_of)]
        way = b - a
        length = np.linalg.norm(way)
        if length < 1e-9:
            return False
        off = np.cross(np.asarray(between).reshape(-1, 3) - a, way / length)
        return not len(off) or bool(np.linalg.norm(off, axis=1).max() < 1e-4)

    def _along(self, corner_at, a: int, b: int) -> list[int]:
        """Points on the straight way between two corners, ends left out."""
        way = corner_at[b] - corner_at[a]
        many = min(max(int(np.linalg.norm(way) / 0.5), 1), 32)
        t = np.arange(1, many)[:, None] / many
        return self.add(corner_at[a] + t * way) if many > 1 else []

    def _cut(self, wanted: dict, corner_at: np.ndarray, beside: set):
        f = self.f
        index = {v: n for n, v in enumerate(self.corner)}
        cache: dict[int, object] = {}
        circles = []  # (edge, i, j, curve, same way)
        others = []
        for n, (edge, (a, b, key, same)) in enumerate(wanted.items()):
            if not n % 256:
                self.late()
            i, j = self.corner[a], self.corner[b]
            if f.kind(key) == "LINE":
                self.edges[edge] = [i, j]
                if edge in beside:
                    self.edges[edge] = [i, *self._along(corner_at, index[a], index[b]), j]
                continue
            try:
                found = cache.get(key)
                if found is None:
                    found = cache[key] = curves.curve(f, key, self.scale)
            except ValueError as error:
                self.edges[edge], self.bad_edges[edge] = [i, j], str(error)
                continue
            if isinstance(found, curves.Line):
                self.edges[edge] = [i, j]
                if edge in beside:
                    self.edges[edge] = [i, *self._along(corner_at, index[a], index[b]), j]
            elif isinstance(found, curves.Conic):
                circles.append((edge, i, j, found, same, index[a], index[b]))
            else:
                others.append((edge, i, j, found, same, index[a], index[b]))
        if circles:
            origin = np.array([c[3].origin for c in circles])
            rot = np.array([c[3].rot for c in circles])
            half = np.array([(c[3].a, c[3].b) for c in circles])
            same = np.array([c[4] for c in circles])
            ends = []
            for column in (5, 6):
                q = corner_at[[c[column] for c in circles]] - origin
                q = np.einsum("ij,ijk->ik", q, rot)
                ends.append(np.arctan2(q[:, 1] / half[:, 1], q[:, 0] / half[:, 0]))
            # An edge against its circle's direction runs from its second end to its first.
            t0 = np.where(same, ends[0], ends[1])
            t1 = np.where(same, ends[1], ends[0])
            sweep = (t1 - t0) % TURN
            for n, (edge, i, j, conic, forward, *_) in enumerate(circles):
                if not n % 256:
                    self.late()
                turn = TURN if i == j or (wanted[edge][0] == wanted[edge][1]) else float(sweep[n])
                between = conic.between(float(t0[n]), float(t0[n]) + turn, self.chord)
                ids = self.add(between if forward else between[::-1]) if len(between) else []
                self.edges[edge] = [i, *ids, j]
        for edge, i, j, found, same, a, b in others:
            self.late()
            start, end = (a, b) if same else (b, a)
            if i == j:
                t0 = float(found.param(corner_at[start][None])[0]) if found.period else found.low
                t1 = t0 + (found.period or found.high - found.low)
            else:
                t0, t1 = (float(t) for t in found.param(corner_at[[start, end]]))
                if t1 <= t0:
                    if found.period:
                        t1 += found.period
                    else:  # written against the curve after all
                        t0, t1, same = t1, t0, not same
            gap = np.linalg.norm(found.at(np.array([t0, t1])) - corner_at[[start, end]], axis=1)
            if gap.max() > OFF_SURFACE + self.chord:
                self.bad_edges[edge] = "an edge that misses its curve"
                self.edges[edge] = [i, j]
                continue
            between = found.between(t0, t1, self.chord)
            ids = self.add(between if same else between[::-1]) if len(between) else []
            if edge in beside and self._straight(corner_at, index_of=(a, b), between=between):
                ids = self._along(corner_at, *((a, b) if same else (b, a)))
            self.edges[edge] = [i, *ids, j]

    # surfaces

    def place(self, faces: list[_Face]):
        """Each face's surface, and the (u, v) of its loops: the simple ones all at once."""
        for face in faces:
            made = self.surfaces.get(face.where)
            if made is None:
                kind = self.f.kind(face.where)
                face.kind = _NAMES.get(kind, kind.lower().replace("_", " "))
                try:
                    self.late()
                    made = surface(self.f, face.where, self.scale, self.angle, self.chord)
                except ValueError as error:
                    face.why = face.why or str(error)
                    continue
                if made is None:
                    if kind == "":
                        kind = " ".join(self.f[face.where][1])
                    face.why = face.why or kind.lower().replace("_", " ")
                    continue
                self.surfaces[face.where] = made
            face.surface, keeps = made
            face.same = face.same == keeps
        p = self.points()
        groups: dict[str, list] = {}
        for face in faces:
            if face.surface is not None and not face.why:
                if face.surface.group:
                    groups.setdefault(face.surface.group, []).append(face)
        for group, members in groups.items():
            sizes = [sum(map(len, face.loops)) for face in members]
            if not sum(sizes):
                continue
            ids = np.concatenate([np.array(run, int) for face in members for run in face.loops])
            which = np.repeat(np.arange(len(members)), sizes)
            at = np.array([face.surface.at for face in members])[which]
            rot = np.array([face.surface.rot for face in members])[which]
            x, y, z = np.einsum("ij,ijk->ik", p[ids] - at, rot).T
            if group == "plane":
                uv = np.column_stack([x, y])
                miss = np.abs(z)
            else:
                u = np.arctan2(y, x)
                round_ = np.hypot(x, y)
                if group == "cone":
                    uv = np.column_stack([u, z])
                    radius = np.array([face.surface.radius for face in members])[which]
                    slope = np.array([face.surface.slope for face in members])[which]
                    miss = np.abs(round_ - np.abs(radius + slope * z)) / np.hypot(1, slope)
                elif group == "ball":
                    uv = np.column_stack([u, np.arctan2(z, round_)])
                    radius = np.array([face.surface.radius for face in members])[which]
                    miss = np.abs(np.hypot(round_, z) - radius)
                else:
                    big = np.array([face.surface.big for face in members])[which]
                    small = np.array([face.surface.small for face in members])[which]
                    uv = np.column_stack([u, np.arctan2(z, round_ - big)])
                    miss = np.abs(np.hypot(round_ - big, z) - small)
            worst = np.zeros(len(members))
            np.maximum.at(worst, which, miss)
            listed = uv.tolist()
            start = 0
            for n, face in enumerate(members):
                if worst[n] > OFF_SURFACE + 2 * self.chord:
                    face.why = "edges that could not be placed on their surface"
                face.uv = []
                for loop in face.loops:
                    face.uv.append(listed[start : start + len(loop)])
                    start += len(loop)
        for face in faces:
            s = face.surface
            if s is None or s.group or face.why or not face.loops:
                continue
            self.late()
            ids = [i for loop in face.loops for i in loop]
            uv = s.flat(p[ids])
            if np.linalg.norm(s.point(uv) - p[ids], axis=1).max() > OFF_SURFACE + 2 * self.chord:
                face.why = "edges that could not be placed on their surface"
                continue
            listed, start = uv.tolist(), 0
            face.uv = []
            for loop in face.loops:
                face.uv.append(listed[start : start + len(loop)])
                start += len(loop)

    # covers

    def cover(self, loops) -> list:
        """Close the hole that an unread face leaves with flat pieces from its own edges."""
        loops = [run for run in loops if len(run) > 2]
        if not loops:
            return []
        p = self.points()
        ring = p[loops[0]]
        normal = np.cross(ring, np.roll(ring, -1, axis=0)).sum(0)
        size = np.linalg.norm(normal)
        if size > 1e-9:
            z = normal / size
            every = p[[i for run in loops for i in run]] - ring.mean(0)
            if np.abs(every @ z).max() <= 0.02 * max(np.ptp(ring, axis=0).max(), 1.0):
                x = np.cross(np.eye(3)[np.argmin(np.abs(z))], z)
                x /= np.linalg.norm(x)
                ids = [i for run in loops for i in run]
                on = dict(
                    zip(
                        ids,
                        map(tuple, (p[ids] @ np.column_stack([x, np.cross(z, x)])).tolist()),
                        strict=True,
                    )  # fmt: skip
                )
                try:
                    return flat.triangles(on, loops, self.late)
                except (ValueError, KeyError):
                    pass
        out = []
        for loop in loops:  # a tent from the middle of each loop closes it whatever its shape
            [middle] = self.add(self.points()[loop].mean(0)[None])
            out += [(middle, a, b) for a, b in zip(loop, loop[1:] + loop[:1], strict=True)]
        return out

    # one face

    def lay(self, face: _Face) -> list:
        """Triangles of a face, their normals along the surface's if `face.same`."""
        s = face.surface
        loops = [(a, w) for a, w in zip(face.loops, face.uv or [], strict=False) if len(a) > 1]
        if s.plane:
            # Corners are numbered in order, so that two loops may meet in one point.
            ids, points, rings = [], [], []
            for loop, uv in loops:
                rings.append(list(range(len(ids), len(ids) + len(loop))))
                ids += loop
                points += [(round(u, 7), round(v, 7)) for u, v in uv]
            if not rings:
                raise ValueError("a flat face with no edges")
            outer = max(range(len(rings)), key=lambda n: abs(flat.area(points, rings[n])))
            rings.insert(0, rings.pop(outer))
            return [
                (ids[a], ids[b], ids[c]) for a, b, c in flat.triangles(points, rings, self.late)
            ]
        if not isinstance(s, Ball):
            return _Curved(self, s, face.same).lay(loops)
        # A ball is the same whichever way its axis points. Where the written axis is in the
        # way of the face, it is put somewhere better.
        problem = None
        every = [i for loop, _ in loops for i in loop]
        clear = [s.clear_of(self.points()[every]).rot] if every else []
        for rot in [*clear, None, *self.axes(s, [loop for loop, _ in loops])]:
            added = self.count
            turned, mine = s, loops
            if rot is not None:
                turned = Ball(s.at, rot, s.radius)
                p = self.points()
                mine = [(loop, turned.flat(p[loop]).tolist()) for loop, _ in loops]
            try:
                return _Curved(self, turned, face.same).lay(mine)
            except ValueError as error:
                problem = error
                self.rewind(added)
        raise problem

    def axes(self, s, loops):
        """Frames for a face of a ball: its equator through the middle of the face, or along
        its edge where the face is half the ball or more."""
        if not loops:
            return
        p = self.points()
        on = [(p[loop] - s.at) / s.radius for loop in loops]
        every = np.concatenate(on)
        middle = every.mean(0)
        size = np.linalg.norm(middle)
        if size > 0.3 and (every @ middle / size > 0.15).all():
            x = middle / size
            z = np.cross(x, np.eye(3)[np.argmin(np.abs(x))])
        else:
            z = np.cross(on[0], np.roll(on[0], -1, axis=0)).sum(0)
            if not np.linalg.norm(z) > 1e-6:
                return
            x = np.cross(z, np.eye(3)[np.argmin(np.abs(z))])
        z = z / np.linalg.norm(z)
        x = x / np.linalg.norm(x)
        yield np.column_stack([x, np.cross(z, x), z])


class _Curved:
    """A face on a surface that bends, laid out in (u, v).

    `ids` and `uv` run beside each other; a point on a seam or at a pole appears twice.
    """

    def __init__(self, mesher: _Mesher, s, same: bool):
        self.m, self.s, self.same = mesher, s, same
        self.du, self.dv = s.steps(mesher.chord)

    def lay(self, loops):
        s = self.s
        unrolled = [self.unroll(loop, uv) for loop, uv in loops]
        winding = [n for n, (_, _, turns) in enumerate(unrolled) if turns[0] or turns[1]]
        rest = [n for n in range(len(unrolled)) if n not in winding]
        if not winding:
            areas = [_area(uv) for _, uv, _ in unrolled]
            sign = 1 if self.same else -1
            closed = (s.period[0] and len(s.poles) == 2) or (s.period[0] and s.period[1])
            if closed and all(a * sign < 1e-7 for a in areas):
                return self.whole([unrolled[n][:2] for n in rest])
            if not rest:
                raise ValueError("a face with no edges")
            first = max(rest, key=lambda n: abs(areas[n]))
            rest.remove(first)
            return self.fill([unrolled[first][:2]] + [unrolled[n][:2] for n in rest])
        k = 0 if unrolled[winding[0]][2][0] else 1
        if any(unrolled[n][2][1 - k] or abs(unrolled[n][2][k]) != 1 for n in winding):
            raise ValueError("edges that wind round it in a way that is not followed")
        holes = [unrolled[n][:2] for n in rest]
        if len(winding) == 2:
            return self.band(unrolled[winding[0]], unrolled[winding[1]], holes, k)
        if len(winding) == 1 and k == 0 and s.poles:
            return self.cap(unrolled[winding[0]], holes)
        raise ValueError("its edges do not close round it")

    def unroll(self, loop, uv):
        """The loop with no jumps of a whole period, a run along each pole that it passes
        through, and the number of times it goes round in u and in v."""
        s = self.s
        pu, pv = s.period
        at_pole = []
        if s.poles:  # a point within 0.01 mm of a tip or a pole is at it
            at_pole = [None] * len(loop)
            here = self.m.points()[loop]
            for pole in s.poles:
                tip = s.point(np.array([[0.0, pole]]))[0]
                for i in np.flatnonzero(np.linalg.norm(here - tip, axis=1) < AT_POLE):
                    at_pole[i] = pole
        if any(p is not None for p in at_pole):
            start = next((i for i, p in enumerate(at_pole) if p is None), None)
            if start is None:
                raise ValueError("a face that is one point")
            loop = loop[start:] + loop[:start]
            uv = uv[start:] + uv[:start]
            at_pole = at_pole[start:] + at_pole[:start]
        else:
            at_pole = [None] * len(loop)
        ids, out = [loop[0]], [list(uv[0])]
        n, i = len(loop), 1
        while i <= n:
            u, v = uv[i % n]
            last_u, last_v = out[-1]
            if i < n and at_pole[i] is not None:
                pole = at_pole[i]
                j = i + 1
                while j < n and at_pole[j] is not None:
                    j += 1
                next_u = uv[j % n][0]
                if pu:
                    # The inside stays on the left, which says which way round the pole.
                    back = (pole > last_v) == self.same
                    step = (last_u - next_u if back else next_u - last_u) % pu
                    step = step if step > 1e-7 else pu
                    step = -step if back else step
                else:
                    step = next_u - last_u
                many = max(1, math.ceil(abs(step) / self.du - 1e-9))
                for m in range(many + 1):
                    ids.append(loop[i])
                    out.append([last_u + step * m / many, pole])
                v2 = uv[j % n][1]
                if pv:
                    v2 = pole + (v2 - pole + pv / 2) % pv - pv / 2
                ids.append(loop[j % n])
                out.append([last_u + step, v2])
                i = j + 1
                continue
            if pu:
                u = last_u + (u - last_u + pu / 2) % pu - pu / 2
            if pv:
                v = last_v + (v - last_v + pv / 2) % pv - pv / 2
            ids.append(loop[i % n])
            out.append([u, v])
            i += 1
        # The last entry is the first point again, however many turns on.
        ids.pop()
        end = out.pop()
        turns = tuple(
            round((end[k] - out[0][k]) / s.period[k]) if s.period[k] else 0 for k in (0, 1)
        )
        return ids, out, turns

    def seam(self, a, b) -> tuple[list, list]:
        """New points from a to b in (u, v), ends left out: a cut used from both sides."""
        s = self.s
        step = (self.du, self.dv)
        many = 1
        for k in (0, 1):
            if step[k]:
                many = max(many, math.ceil(abs(b[k] - a[k]) / step[k] - 1e-9))
        if s.straight:
            many = 1
        w = np.linspace(a, b, many + 1)[1:-1].reshape(-1, 2)
        ids = self.m.add(s.point(w)) if len(w) else []
        return ids, w.tolist()

    def band(self, one, two, holes, k):
        """Between two loops that each go once round: cut across and lay it flat."""
        s = self.s
        period = s.period[k]
        if one[2][k] == two[2][k]:
            raise ValueError("its two edges run the same way round")
        a, b = (one, two) if one[2][k] > 0 else (two, one)
        ids_a, w, _ = a
        ids_b, x, _ = b
        other = 1 - k
        taken = [
            (min(p[k] for p in uv), max(p[k] for p in uv)) for _, uv in holes
        ]  # where a cut would run into a hole

        def free(at):
            return all((at - low) % period > high - low for low, high in taken)

        starts = [i for i in range(len(ids_a)) if free(w[i][k])]
        tries = starts[:: max(1, len(starts) // 6)][:8]
        problem = None
        for i in tries:
            line_a = ids_a[i:] + ids_a[:i]
            uv_a = w[i:] + [_on(p, k, period) for p in w[:i]]
            end = _on(uv_a[0], k, period)
            # The second loop goes back, so it starts beside the end of the first.
            j = min(
                range(len(ids_b)),
                key=lambda j: (
                    abs((x[j][k] - end[k] + period / 2) % period - period / 2),
                    abs(x[j][other] - end[other]),
                ),
            )
            line_b = ids_b[j:] + ids_b[:j]
            uv_b = x[j:] + [_on(p, k, -period) for p in x[:j]]
            shift = [0.0, 0.0]
            shift[k] = period * round((end[k] - uv_b[0][k]) / period)
            if s.period[other]:  # which way round the other direction the face lies
                left = (1 if self.same else -1) * (1 if k == 0 else -1)
                gap = (uv_b[0][other] - uv_a[0][other]) * left % s.period[other]
                shift[other] = uv_a[0][other] + left * gap - uv_b[0][other]
            uv_b = [[p[0] + shift[0], p[1] + shift[1]] for p in uv_b]
            last = _on(uv_b[0], k, -period)
            cut_ids, cut = self.seam(uv_a[0], last)
            line = [*line_a, line_a[0], *cut_ids, *line_b, line_b[0], *cut_ids[::-1]]
            over = [_on(p, k, period) for p in cut]
            uv = [*uv_a, end, *over, *uv_b, last, *cut[::-1]]
            try:
                return self.fill([(line, uv), *holes])
            except ValueError as error:
                problem = error
                self.m.late()
        # No straight cut will do: lead one between the holes.
        flip = [1, 0] if k else [0, 1]
        if s.period[other]:
            left = (1 if self.same else -1) * (1 if k == 0 else -1)
            gap = (x[0][other] - w[0][other]) * left % s.period[other]
            move = w[0][other] + left * gap - x[0][other]
            x = [_on(p, other, move) for p in x]
        found = route(
            [[[p[n] for n in flip] for p in uv] for uv in (w, x, *[uv for _, uv in holes])],
            period,
            [[p[n] for n in flip] for p in w],
            [[p[n] for n in flip] for p in x],
        )
        if found is None:
            raise problem or ValueError("no way round its holes was found")
        i, j, corners = found
        cut_ids, cut, last = self.path([[c[n] for n in flip] for c in corners])
        line_a, line_b = ids_a[i:] + ids_a[:i], ids_b[j:] + ids_b[:j]
        uv_a = w[i:] + [_on(p, k, period) for p in w[:i]]
        uv_b = x[j:] + [_on(p, k, -period) for p in x[:j]]
        shift = [last[0] + (k == 0) * period - uv_b[0][0], last[1] + (k == 1) * period - uv_b[0][1]]
        if not s.period[other]:
            shift[other] = 0.0
        uv_b = [[p[0] + shift[0], p[1] + shift[1]] for p in uv_b]
        line = [*line_a, line_a[0], *cut_ids, *line_b, line_b[0], *cut_ids[::-1]]
        over = [_on(p, k, period) for p in cut]
        uv = [*uv_a, _on(uv_a[0], k, period), *over, *uv_b, last, *cut[::-1]]
        return self.fill([(line, uv), *holes])

    def path(self, corners):
        """The points of a cut through `corners`, ends left out, and where it ends."""
        ids, out = [], []
        for n, (a, b) in enumerate(zip(corners, corners[1:], strict=False)):
            if n:
                ids += self.m.add(self.s.point(np.array([a])))
                out.append(list(a))
            more, between = self.seam(a, b)
            ids += more
            out += between
        return ids, out, list(corners[-1])

    def cap(self, one, holes):
        """Between one loop that goes round and the pole on its inner side."""
        s = self.s
        ids, w, turns = one
        forward = turns[0] > 0
        up = forward == self.same
        side = [p for p in s.poles if (p > w[0][1]) == up]
        if not side:
            raise ValueError("its edges do not close round it")
        pole = side[0]
        period = s.period[0]
        taken = [(min(p[0] for p in uv), max(p[0] for p in uv)) for _, uv in holes]
        starts = [
            i
            for i in range(len(ids))
            if all((w[i][0] - low) % period > high - low for low, high in taken)
        ]
        step = period if forward else -period
        if not starts:  # no straight cut will do: lead one between the holes
            found = route([w, *[uv for _, uv in holes]], period, w, None, pole)
            if found is None:
                raise ValueError("no way round its holes was found")
            i, _, corners = found
            cut_ids, cut, last = self.path(corners)
        else:
            i = starts[0]
            cut_ids = None
        ids = ids[i:] + ids[:i]
        w = w[i:] + [_on(p, 0, period if forward else -period) for p in w[:i]]
        end = _on(w[0], 0, step)
        if cut_ids is None:
            cut_ids, cut = self.seam(w[0], [w[0][0], pole])
            last = [w[0][0], pole]
        else:  # the route was measured from the loop as it was before it was turned
            move = period * round((corners[0][0] - w[0][0]) / period)
            cut = [_on(p, 0, -move) for p in cut]
            last = [last[0] - move, pole]
        [tip] = self.m.add(s.point(np.array([last])))
        many = max(8, math.ceil(period / self.du - 1e-9))
        row = [[last[0] + step - step * m / many, pole] for m in range(many + 1)]
        line = [*ids, ids[0], *cut_ids, *[tip] * len(row), *cut_ids[::-1]]
        uv = [*w, end, *[_on(p, 0, step) for p in cut], *row, *cut[::-1]]
        return self.fill([(line, uv), *holes])

    def whole(self, holes):
        """All of a ball or a ring, less the holes."""
        s = self.s
        pu, pv = s.period
        low = min(s.poles) if s.poles else 0.0
        high = max(s.poles) if s.poles else pv
        start = 0.0
        if holes:  # put the cut where no hole is
            taken = [(min(p[0] for p in uv), max(p[0] for p in uv)) for _, uv in holes]
            for n in range(72):
                start = n * pu / 72
                if all((start - a) % pu > b - a for a, b in taken):
                    break
        # Sides: along v at u = start, and along u at v = low; the others are the same points.
        many_u = max(8, math.ceil(pu / self.du - 1e-9))
        many_v = max(4, math.ceil((high - low) / self.dv - 1e-9))
        us = [start + pu * i / many_u for i in range(many_u + 1)]
        vs = [low + (high - low) * j / many_v for j in range(many_v + 1)]
        side = self.m.add(s.point(np.array([[start, v] for v in vs[1:-1]])))
        if s.poles:
            [south], [north] = (self.m.add(s.point(np.array([[start, v]]))) for v in (low, high))
            bottom, top = [south] * (many_u + 1), [north] * (many_u + 1)
        else:
            [corner] = self.m.add(s.point(np.array([[start, low]])))
            row = self.m.add(s.point(np.array([[u, low] for u in us[1:-1]])))
            bottom = top = [corner, *row, corner]
        right = [bottom[-1], *side, top[-1]]
        left = [bottom[0], *side, top[0]]
        line = [*bottom[:-1], *right[:-1], *top[:0:-1], *left[:0:-1]]
        uv = [
            *[[u, low] for u in us[:-1]],
            *[[us[-1], v] for v in vs[:-1]],
            *[[u, high] for u in us[:0:-1]],
            *[[start, v] for v in vs[:0:-1]],
        ]
        return self.fill([(line, uv), *holes])

    def fill(self, loops):
        """Triangles of the outline loops[0] less the others, following the surface."""
        s, m = self.s, self.m
        outline = loops[0][1]
        for k in (0, 1):  # a hole may have been measured from another turn
            if s.period[k] and len(loops) > 1:
                middle = (min(p[k] for p in outline) + max(p[k] for p in outline)) / 2
                ax, ay = np.array(outline, float).T
                bx, by = np.roll(ax, -1), np.roll(ay, -1)
                for n in range(1, len(loops)):
                    ids, uv = loops[n]
                    mine = (min(p[k] for p in uv) + max(p[k] for p in uv)) / 2
                    near = round((middle - mine) / s.period[k])
                    shift = near * s.period[k]
                    for turns in (near, near - 1, near + 1, near - 2, near + 2):
                        x, y = _on(uv[0], k, turns * s.period[k])
                        over = (ay > y) != (by > y)
                        cross = ax[over] + (y - ay[over]) / (by[over] - ay[over]) * (bx - ax)[over]
                        if np.count_nonzero(cross > x) % 2:
                            shift = turns * s.period[k]
                            break
                    if shift:
                        loops[n] = ids, [_on(p, k, shift) for p in uv]
        du, dv = self.du, self.dv
        if isinstance(s, Cone) and s.slope:
            du = s.widest(np.array([p[1] for _, uv in loops for p in uv]), m.chord)
        if dv is None:  # along v nothing bends, so only u is to count
            every = [p[1] for _, uv in loops for p in uv]
            dv = 4 * max(max(every) - min(every), 1e-9)
        ids, w, rings = [], [], []
        for line, uv in loops:
            rings.append(list(range(len(ids), len(ids) + len(line))))
            ids += line
            w += uv
        scaled = [(round(u / du, 7), round(v / dv, 7)) for u, v in w]  # no noise of the last digit
        extra: list = []
        tris = None
        if len(rings) == 1:
            if s.straight:
                tris = flat.zipped(scaled, rings[0])
            else:
                tris, extra = flat.rectangle(scaled, rings[0]) or (None, [])
        if tris is None:
            tris, extra = self.general(scaled, rings)
        if extra:
            new = np.array(extra) * [du, dv]
            ids += m.add(s.point(new))
            w += new.tolist()
        out = [(ids[a], ids[b], ids[c]) for a, b, c in tris]
        keep = [n for n, t in enumerate(out) if t[0] != t[1] and t[1] != t[2] and t[2] != t[0]]
        if not s.straight and keep:
            tris = list(tris)
            self.check([out[n] for n in keep], np.array(w), [tris[n] for n in keep])
        return [out[n] for n in keep]

    def general(self, scaled, rings):
        """(triangles, points made) of any outline with any holes."""
        s = self.s
        tris = flat.triangles(scaled, rings, self.m.late)
        wide = any(
            abs(scaled[a][0] - scaled[b][0]) > 1.6
            or (not s.straight and abs(scaled[a][1] - scaled[b][1]) > 1.6)
            for t in tris
            for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))
        )
        if not wide and s.straight:
            return tris, []
        net = flat.Net(scaled, tris, rings, self.m.late)
        net.settle()
        if wide:
            self.grid(net, scaled)
        return net.tris.values(), net.p[len(scaled) :]

    def grid(self, net, scaled):
        """Points inside, one step apart."""
        low = [min(p[k] for p in scaled) for k in (0, 1)]
        high = [max(p[k] for p in scaled) for k in (0, 1)]
        counts = [max(2, math.ceil(high[k] - low[k]) + 1) for k in (0, 1)]
        if self.s.straight:
            counts[1] = 3
        if counts[0] * counts[1] > 20000:
            shrink = math.sqrt(20000 / (counts[0] * counts[1]))
            counts = [max(2, int(c * shrink)) for c in counts]
        xs, ys = (np.linspace(low[k], high[k], counts[k])[1:-1].tolist() for k in (0, 1))
        last = 0
        for n, x in enumerate(xs):
            self.m.late()
            for y in ys if n % 2 == 0 else ys[::-1]:
                last = net.insert((x, y), last)

    def check(self, tris, w, corners):
        """A mesh that strays from its surface is wrong however well it closes."""
        p = self.m.points()
        middle = w[np.array(corners)].mean(1)
        off = np.linalg.norm(self.s.point(middle) - p[np.array(tris)].mean(1), axis=1)
        sides = np.linalg.norm(p[np.array(tris)] - p[np.array(tris)[:, [1, 2, 0]]], axis=2)
        # Triangles that touch a pole have no true middle in (u, v), so only short sides count.
        allowed = max(0.25, 25 * self.m.chord)
        if ((off > allowed) & (sides.max(1) > 4 * allowed)).mean() > 0.02:
            raise ValueError("its triangles could not be made to follow it")


def _on(p, k, by):
    return [p[0] + by, p[1]] if k == 0 else [p[0], p[1] + by]


def _area(uv) -> float:
    total, (px, py) = 0.0, uv[-1]
    for x, y in uv:
        total += px * y - x * py
        px, py = x, y
    return total / 2


def _faces(f: File, body) -> list[_Face]:
    out = []
    for n, (shell, hollow) in enumerate(body.shells):
        kind, args = f[shell]
        sense = 1
        if kind == "ORIENTED_CLOSED_SHELL":
            sense = -1 if args[3] == "F" else 1
            args = f[args[2]][1]
        out += [_Face(key, hollow, n, sense) for key in args[1]]
    return out


def _solid(f: File, body, chord: float, surfaces: dict, clock: _Clock):
    """(points, triangles, faces, faces that could not be read) of one solid."""
    m = _Mesher(f, body, chord, surfaces, clock)
    faces = _faces(f, body)
    m.gather(faces)
    m.place(faces)
    tris: list = []
    bad: list[_Face] = []
    for n, face in enumerate(faces):
        if not n % 8:
            m.late()
        found = None
        if not face.why:
            added = m.count
            try:
                found = m.lay(face)
                if not face.same:
                    found = [t[::-1] for t in found]
            except (ValueError, ArithmeticError, KeyError, IndexError, StopIteration) as error:
                face.why = str(error) if isinstance(error, ValueError) else "its shape"
                m.rewind(added)
        if found is None:
            bad.append(face)
            found = m.cover(face.loops)
        face.start = len(tris)
        tris += found
        face.end = len(tris)
    points, laid = m.points(), np.array(tris, int).reshape(-1, 3)
    doubted = []
    volume_ = 0.0  # from the surfaces themselves
    for face in faces:
        if face.why or face.surface is None:
            continue
        m.late()
        curved = None if face.surface.plane else _Curved(m, face.surface, face.same)
        try:
            agrees, flux = check.face(m, face, curved, points, laid, chord)
            volume_ += flux * face.sense
        except (ValueError, ArithmeticError, KeyError, IndexError):
            agrees = False
        if not agrees:
            doubted.append(face)
    return m.points(), laid, faces, bad, doubted, volume_


def _oriented(points, triangles, faces) -> tuple[np.ndarray, bool]:
    """Make each shell face out of the material; also whether the outer one was inside out."""
    counts = [f.end - f.start for f in faces]
    shells = np.repeat([f.shell for f in faces], counts)
    hollow = np.repeat([f.hollow for f in faces], counts).astype(bool)
    out, turned = triangles.copy(), False
    for shell in np.unique(shells):
        chosen = shells == shell
        wall = bool(hollow[chosen][0])
        if (volume(points, out[chosen]) > 0) == wall:
            out[chosen] = out[chosen][:, ::-1]  # the wall of a void looks inward, the rest out
            turned = turned or not wall
    return out, turned


def _rounds(points, triangles, faces, clock) -> list[Round]:
    """The cylinders of one solid, with the faces that are pieces of one put together."""
    round_ = [
        face
        for face in faces
        if not face.why
        and isinstance(face.surface, Cone)
        and not face.surface.slope
        and face.end > face.start
    ]
    if not round_:
        return []
    sizes = np.array([face.end - face.start for face in round_])
    first = np.r_[0, np.cumsum(sizes)[:-1]]
    which = np.repeat(np.arange(len(round_)), sizes)
    at = np.array([face.surface.at for face in round_])
    axes = np.array([face.surface.rot[:, 2] for face in round_])
    a, b, c = (
        points[triangles[np.concatenate([np.arange(f.start, f.end) for f in round_])]]
        - at[which, None]
    ).transpose(1, 0, 2)
    axis = axes[which]
    along = np.stack([(p * axis).sum(1) for p in (a, b, c)])
    u, v = b - a, c - a
    normal = u[:, [1, 2, 0]] * v[:, [2, 0, 1]] - u[:, [2, 0, 1]] * v[:, [1, 2, 0]]
    area = np.sqrt((normal * normal).sum(1)) / 2
    out = (a + b + c) / 3
    out -= (out * axis).sum(1)[:, None] * axis
    outward = (normal * out).sum(1)
    low = np.minimum.reduceat(along.min(0), first)
    high = np.maximum.reduceat(along.max(0), first)
    size = np.add.reduceat(area, first)
    hole = np.add.reduceat(outward, first) < 0
    found = [
        [
            face.surface.at,
            axes[n],
            face.surface.radius,
            float(low[n]),
            float(high[n]),
            bool(hole[n]),
            float(size[n]),
        ]  # fmt: skip
        for n, face in enumerate(round_)
    ]
    # Faces of one cylinder that overlap or touch along it are one.
    lines: list = []
    alike: dict = {}  # the lines by size, direction and where they cross
    for n, (at, axis, radius, low, high, hole, size) in enumerate(found):
        if not n % 256:
            clock.late()
        way = axis * (1 if tuple(np.round(axis, 6)) > (0, 0, 0) else -1)
        foot = at - (at @ way) * way
        key = (
            hole,
            round(float(radius), 3),
            *np.round(way, 5).tolist(),
            *np.round(foot, 2).tolist(),
        )
        near = alike.setdefault(key, [])
        for line in near:
            o, z, r, h = line[:4]
            if h != hole or abs(r - radius) > 1e-4 or abs(z @ axis) < 1 - 1e-9:
                continue
            off = at - o
            if np.linalg.norm(off - (off @ z) * z) > 1e-3:
                continue
            ends = sorted(float((at + t * axis - o) @ z) for t in (low, high))
            line[4].append((ends[0], ends[1], size))
            break
        else:
            lines.append([at, axis, radius, hole, [(low, high, size)]])
            near.append(lines[-1])
    out = []
    for at, axis, radius, hole, spans in lines:
        spans.sort()
        runs = [list(spans[0])]
        for low, high, size in spans[1:]:
            if low <= runs[-1][1] + 1e-3:
                runs[-1][1] = max(runs[-1][1], high)
                runs[-1][2] += size
            else:
                runs.append([low, high, size])
        for low, high, size in runs:
            share = min(size / (TURN * radius * max(high - low, 1e-9)), 1.0)
            out.append(Round(at, axis, radius, low, high, hole, share))
    return out


def _part(tree: Tree, name: str, chord: float, clock: _Clock) -> Part:
    f = tree.file
    color = tree.colors.get(name)
    points, triangles, cylinders, flats, gaps = [], [], [], [], []
    count = sides = 0
    unread: dict[str, int] = {}
    closed, unsure = True, 0
    bodies = tree.bodies.get(name, [])
    if not bodies:
        gaps.append(("no solid was found for this part", "it is not drawn and not weighed"))
    for kind in tree.unread.get(name, []):
        gaps.append((f"a solid that cannot be read ({kind})", "the part is not weighed"))
    surfaces: dict = {}
    outlines = []
    boxes: set = set()
    for body in bodies:
        local, tris, faces, bad, doubted, true = _solid(f, body, chord, surfaces, clock)
        unsure += len(doubted)
        clock.late()
        tris, turned = _oriented(local, tris, faces)
        for face in bad:
            why = face.why
            kind = getattr(face, "kind", "")
            if face.surface is None and kind:
                why = kind if why in ("", kind) else why
            elif kind and kind not in why and kind != "plane":
                why = f"{kind}: {why}"
            unread[why] = unread.get(why, 0) + 1
        clock.late()
        if open_edges(tris, len(local)):
            closed = False
        elif not bad and not doubted:
            # The whole solid once more: what its surfaces enclose, as the file turns them,
            # against what the finished triangles do.
            mesh = volume(local, tris)
            a, b, c = local[tris].transpose(1, 0, 2)
            skin = float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()) / 2
            if abs(abs(true) - mesh) > 2.5 * chord * skin + 0.001 * abs(mesh) + 0.02:
                gaps.append(("its faces enclose another volume than its triangles", "not weighed"))
        world = local @ body.rot.T + body.at
        clock.late()
        for r in _rounds(local, tris, faces, clock):
            r.origin, r.axis = body.rot @ r.origin + body.at, body.rot @ r.axis
            cylinders.append(r)
        for face in faces:
            s = face.surface
            if face.why or not isinstance(s, Plane) or face.end == face.start:
                continue
            normal = body.rot @ (s.rot[:, 2] * (1 if face.same != turned else -1))
            corners = world[tris[face.start : face.end]]
            first, many = sides + face.start, face.end - face.start
            flats.append(Flat(body.rot @ s.at + body.at, normal, corners, first, many))
        outlines.append((faces, body.rot, world, tris, turned))
        if len(world):
            box = np.r_[world.min(0), world.max(0), volume(local, tris)]
            boxes.add(tuple(np.round(box, 3).tolist()))
        points.append(world)
        triangles.append(tris + count)
        count += len(world)
        sides += len(tris)
    if points:
        points, triangles = np.concatenate(points), np.concatenate(triangles)
    else:
        points, triangles = np.empty((0, 3)), np.empty((0, 3), int)
    # Points that no triangle uses (the ends of cuts in faces not laid) are dropped.
    used = np.zeros(len(points), bool)
    used[triangles] = True
    number = np.cumsum(used) - 1
    points, triangles = points[used], number[triangles]
    closed = closed and bool(len(triangles))
    for why, n in unread.items():
        what = f"{n} face{'s' if n > 1 else ''} ({why}) could not be read"
        effect = (
            "closed with flat covers, so it is not weighed" if closed else "the part is left open"
        )
        gaps.append((what, effect))
    if bodies and not closed and not unread:
        gaps.append(("its faces do not meet all round", "it is not weighed"))
    if len(boxes) < len(outlines):
        gaps.append(("two of its solids lie in the same place", "not weighed"))
    if unsure:
        what = f"{unsure} face{'s' if unsure > 1 else ''} read, but not surely"
        gaps.append((what, "drawn, but not weighed"))
    part = Part(name, points, triangles, cylinders, flats, gaps, color, closed)
    if closed and not gaps and len(bodies) == 1:
        faces, rot, world, tris, turned = outlines[0]
        for face in faces:
            face.world = world
        part.node = plain.extrusion(faces, rot, world, tris, turned, volume(points, triangles))
    return part


def solids(
    tree: Tree,
    leave_out=(),
    chord: float = CHORD,
    tell: Callable[[float, str], None] = lambda share, words: None,
) -> dict[str, Part]:
    """The shape of every part of a tree but those in `leave_out` (names of parts or uses)."""
    out_uses = set(leave_out)
    wanted = [
        name
        for name in tree.faces
        if name not in out_uses
        and any(u.part == name and u.name not in out_uses for u in tree.uses)
    ]
    total = sum(max(tree.faces[name], 1) for name in wanted) or 1
    done = count = 0
    parts: dict[str, Part] = {}
    collect = gc.isenabled()
    gc.disable()  # it stops everything for most of a second at a time, and nothing here loops back
    try:
        for n, name in enumerate(wanted, 1):
            clock = _Clock(tell, done / total, f"Reading {name}, {n} of {len(wanted)}")
            clock.late()  # says which part, and may stop here
            try:
                part = _part(tree, name, chord, clock)
            except InputError:
                raise
            except _Late:
                part = _none(tree, name, f"it took over {MOST_SECONDS:.0f} s to read")
            except MemoryError:
                raise InputError("The shapes need more memory than there is.") from None
            except Exception as error:  # a file can be wrong in more ways than can be named
                if clock.stopped:
                    raise
                part = _none(tree, name, f"its data is damaged ({type(error).__name__})")
            parts[name] = part
            done += max(tree.faces[name], 1)
            count += len(part.points)
            if count > MOST_POINTS:
                raise InputError(
                    "The shapes are too large to hold in memory. Leave out bought parts with real "
                    "threads or lettering, and open the file again."
                )
    finally:
        if collect:
            gc.enable()
    placed: set = set()
    for use in tree.uses:
        if use.part not in parts or use.name in out_uses:
            continue
        where = np.r_[use.frame.origin, np.ravel(use.frame.rot)]
        key = (use.part, *np.round(where, 6).tolist())
        what = ("two copies of it lie in the same place", "not weighed")
        if key in placed and what not in parts[use.part].gaps:
            parts[use.part].gaps.append(what)
        placed.add(key)
    tell(1.0, "Read")
    return parts


def _none(tree: Tree, name: str, why: str) -> Part:
    return Part(
        name,
        np.empty((0, 3)),
        np.empty((0, 3), int),
        gaps=[(why, "it is not drawn and not weighed")],
        color=tree.colors.get(name),
        closed=False,
    )
