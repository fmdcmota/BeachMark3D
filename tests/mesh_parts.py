"""Parts made as the STEP reader gives them, and four small machines built from them."""

import math
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np

from beachmark3d.cad.meshfile import mass_properties
from beachmark3d.model import Frame


@dataclass
class Round:
    origin: np.ndarray
    axis: np.ndarray
    radius: float
    start: float
    end: float
    hole: bool
    share: float = 1.0


@dataclass
class Flat:
    origin: np.ndarray
    normal: np.ndarray
    corners: np.ndarray


@dataclass
class Part:
    name: str
    points: np.ndarray
    triangles: np.ndarray
    cylinders: list = field(default_factory=list)
    flats: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    color: str | None = None
    closed: bool = True
    node: dict | None = None


class _Mesh:
    def __init__(self):
        self.index, self.points, self.triangles = {}, [], []
        self.faces: dict[tuple, list] = {}

    def point(self, p) -> int:
        key = tuple(np.round(p, 5) + 0.0)
        if key not in self.index:
            self.index[key] = len(self.points)
            self.points.append(np.array(p, float))
        return self.index[key]

    def add(self, corners, normal=None):
        t = [self.point(c) for c in corners]
        if len(set(t)) < 3:
            return
        if normal is not None:
            a, b, c = (self.points[i] for i in t)
            if np.cross(b - a, c - a) @ normal < 0:
                t = t[::-1]
            n = tuple(np.round(normal, 6) + 0.0)
            self.faces.setdefault((n, round(float(a @ normal), 4)), []).append(len(self.triangles))
        self.triangles.append(t)

    def part(self, name, cylinders) -> Part:
        points, triangles = np.array(self.points), np.array(self.triangles)
        flats = [
            Flat(points[triangles[found[0]][0]], np.array(n, float), points[triangles[found]])
            for (n, _), found in self.faces.items()
        ]
        assert mass_properties(points, triangles)[0] > 0
        return Part(name, points, triangles, cylinders, flats)


def turned(name, profile, steps=48) -> Part:
    """A solid of revolution about z from a closed outline [(r, z)] that runs anticlockwise."""
    mesh = _Mesh()
    angles = np.arange(steps + 1) * 2 * math.pi / steps

    def ring(r, z, i):
        return (r * math.cos(angles[i % steps]), r * math.sin(angles[i % steps]), z)

    cylinders = []
    for (r0, z0), (r1, z1) in zip(profile, profile[1:] + profile[:1], strict=True):
        for i in range(steps):
            a, b = ring(r0, z0, i), ring(r0, z0, i + 1)
            c, d = ring(r1, z1, i + 1), ring(r1, z1, i)
            if z0 == z1:
                normal = np.array([0, 0, -1.0 if r1 > r0 else 1.0])
                mesh.add([a, b, c], normal)
                mesh.add([a, c, d], normal)
            else:
                mesh.add([a, b, c])
                mesh.add([a, c, d])
        if r0 == r1 and r0 > 0:
            cylinders.append(
                Round(np.zeros(3), np.array([0, 0, 1.0]), r0, min(z0, z1), max(z0, z1), z1 < z0)
            )
    return mesh.part(name, cylinders)


def pin(name, d, length) -> Part:
    r = d / 2
    return turned(name, [(0, 0), (r, 0), (r, length), (0, length)])


def tube(name, bore, outside, length) -> Part:
    a, b = bore / 2, outside / 2
    return turned(name, [(a, 0), (b, 0), (b, length), (a, length)])


def screw(name, d, length, head=None, thick=None) -> Part:
    """The shank from z 0 up to `length`, and the head above it."""
    r, big = d / 2, (head or 1.7 * d) / 2
    top = length + (thick or d)
    return turned(name, [(0, 0), (r, 0), (r, length), (big, length), (big, top), (0, top)])


def _inward(mesh, to_middle) -> bool:
    """Whether the last triangle faces away from the hole's axis, and so out of the hole."""
    a, b, c = (mesh.points[i] for i in mesh.triangles[-1])
    return np.cross(b - a, c - a)[:2] @ to_middle < 0


def plate(name, width, deep, thick, holes) -> Part:
    """Cells side by side along x from 0, each `width` by `deep` with a hole of diameter
    holes[i] at its middle (0: none). y from 0 to `deep`, z from 0 to `thick`."""
    mesh = _Mesh()
    corner = math.atan2(deep, width)
    angles = {a % (2 * math.pi) for c in (corner, math.pi - corner) for a in (c, -c)}
    angles |= {i * math.pi / 24 for i in range(48)}
    angles = [
        a for a, b in zip(sorted(angles), [*sorted(angles)[1:], 7], strict=True) if b - a > 1e-6
    ]
    cylinders = []
    up, down = np.array([0, 0, 1.0]), np.array([0, 0, -1.0])
    for cell, d in enumerate(holes):
        middle = np.array([(cell + 0.5) * width, deep / 2])
        out, inner = [], []
        for a in angles:
            u = np.array([math.cos(a), math.sin(a)])
            reach = min(width / 2 / max(abs(u[0]), 1e-12), deep / 2 / max(abs(u[1]), 1e-12))
            out.append(middle + reach * u)
            inner.append(middle + d / 2 * u)
        for i in range(len(angles)):
            j = (i + 1) % len(angles)
            a, b, c, e = inner[i], out[i], out[j], inner[j]
            for z, normal in ((0, down), (thick, up)):
                mesh.add([(*a, z), (*b, z), (*c, z)], normal)
                if d:
                    mesh.add([(*a, z), (*c, z), (*e, z)], normal)
            if d:
                mesh.add([(*a, 0), (*e, 0), (*e, thick)])
                mesh.add([(*a, 0), (*e, thick), (*a, thick)])
                if _inward(mesh, middle - a):
                    for k in (-1, -2):
                        mesh.triangles[k] = mesh.triangles[k][::-1]
            x = (b[0], c[0])
            inside = [0 < cell, cell < len(holes) - 1]
            shared = (inside[0] and max(x) <= cell * width + 1e-6) or (
                inside[1] and min(x) >= (cell + 1) * width - 1e-6
            )
            if not shared:
                along = c - b
                normal = np.array([along[1], -along[0], 0]) / np.linalg.norm(along)
                mesh.add([(*b, 0), (*c, 0), (*c, thick)], normal)
                mesh.add([(*b, 0), (*c, thick), (*b, thick)], normal)
        if d:
            at = np.array([*middle, 0])
            cylinders.append(Round(at, up, d / 2, 0.0, thick, True))
    return mesh.part(name, cylinders)


def twice(name, part, up) -> Part:
    """One part with two solids: `part`, and `part` again `up` mm higher."""
    step = np.array([0, 0, up], float)
    moved = [
        Round(r.origin + step, r.axis, r.radius, r.start, r.end, r.hole) for r in part.cylinders
    ]
    flats = [Flat(f.origin + step, f.normal, f.corners + step) for f in part.flats]
    return Part(
        name,
        np.vstack([part.points, part.points + step]),
        np.vstack([part.triangles, part.triangles + len(part.points)]),
        part.cylinders + moved,
        part.flats + flats,
    )


def use(name, part, at, x=(1, 0, 0), z=(0, 0, 1)):
    x, z = np.array(x, float), np.array(z, float)
    x, z = x / np.linalg.norm(x), z / np.linalg.norm(z)
    frame = Frame(np.array(at, float) / 1000, np.column_stack([x, np.cross(z, x), z]))
    return SimpleNamespace(name=name, part=part.name, frame=frame)


def machine(*uses_with_parts):
    """(uses, parts) from (name, part, at, ...) rows."""
    uses = [use(name, part, *where) for name, part, *where in uses_with_parts]
    return uses, {part.name: part for _, part, *_ in uses_with_parts}


def gripper(base_hole=8.05, lever_hole=8.2):
    base = plate("base", 40, 40, 10, [base_hole])
    lever = plate("lever", 30, 20, 6, [lever_hole, 0])
    rod = pin("pin", 8, 16)
    return machine(
        ("base", base, (0, 0, 0)), ("pin", rod, (20, 20, 0)), ("lever", lever, (5, 10, 10))
    )


def bolted(screws=2):
    bottom = plate("bottom", 30, 30, 8, [3.3, 3.3])
    top = plate("top", 30, 30, 4, [4.4, 4.4])
    bolt = screw("M4x10 screw", 4, 10)
    rows = [("bottom", bottom, (0, 0, 0)), ("top", top, (0, 0, 8))]
    rows += [(f"M4x10 screw[{i + 1}]", bolt, (15 + 30 * i, 15, 2)) for i in range(screws)]
    return machine(*rows)


def slide():
    end = plate("end plate", 30, 30, 6, [8.0, 8.0])
    carriage = plate("carriage", 30, 30, 12, [8.1, 8.1])
    rod = pin("rod", 8, 100)
    rows = [("end plate", end, (0, 0, 0)), ("carriage", carriage, (0, 0, 40))]
    rows += [(f"rod[{i + 1}]", rod, (15 + 30 * i, 15, 0)) for i in range(2)]
    return machine(*rows)


BARS = {"frame": 60, "crank": 20, "coupler": 50, "rocker": 40}


def four_bar(pin_d=3.9):
    bars = {n: plate(n, length, 12, 5, [4.0, 4.2]) for n, length in BARS.items()}
    rod, long = pin("short pin", pin_d, 10), pin("long pin", pin_d, 10)
    p, q, b = np.array([0, 0.0]), np.array([60, 0.0]), np.array([12.0, 16.0])
    d = q - b
    size = np.linalg.norm(d)
    t = (50**2 - 40**2 + size**2) / (2 * size)
    c = b + d / size * t + np.array([-d[1], d[0]]) / size * (50**2 - t**2) ** 0.5

    def bar(name, first, second, z):  # its first hole at `first`, its second towards `second`
        way = (second - first) / np.linalg.norm(second - first)
        side = np.array([-way[1], way[0]])
        at = first - way * BARS[name] / 2 - side * 6
        return (name, bars[name], (*at, z), (*way, 0))

    rows = [bar("frame", p, q, 0), bar("crank", p, b, 5), bar("coupler", b, c, 10),
            bar("rocker", q, c, 5)]  # fmt: skip
    rows += [("pin p", rod, (*p, 0)), ("pin q", rod, (*q, 0))]
    rows += [("pin b", long, (*b, 5)), ("pin c", long, (*c, 5))]
    return machine(*rows)
