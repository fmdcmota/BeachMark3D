"""Fills in as much of a load case as the design itself settles.

`suggest` reads the cylinders, shape trees and parameters of the parts and returns the
values they give, a note on where each came from, and questions for what is left. A value
the design does not settle is left out, or put in with its note marked "guess".

Lengths are taken from the finished solid, so that later cuts count. A shape that cannot
be worked out here leaves a size a guess.

Lengths are SI inside this module. Shape trees are in mm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from . import eyes
from .library import Library
from .model import GROUND, Body, Frame, Joint, Mechanism
from .partdown.inside import (
    extent,
    feature_boxes,
    inside,
    places,
    region_inside,
    round_taper,
    stretches,
)

_MM = 1e-3
_ON_AXIS = 0.1 * _MM
_PARALLEL = math.cos(math.radians(0.5))
_TOUCH = 1.0 * _MM  # spans this far apart still share one pin
_LOOSE = 1.0 * _MM  # most that a hole may be larger than the shaft in it
_SAME_HOLE = 0.5 * _MM
_EQUAL = 0.1 * _MM  # fits this close cannot be told apart
_SKIN = 0.01  # mm either side of a surface that is sampled
_MESH_SKIN = 0.03  # mm: the flat facets of a mesh stand this much off the true surface
_STEP = 0.5  # mm between samples along a part
# A bore or shaft counts where it goes this far round: past a keyway or an oil hole, but
# not where it is half open.
_ROUND = 0.75
_ANGLES = np.radians(np.arange(24) * 15 + 7.5)

# Deep groove ball bearings: bore, outside, width in mm.
BEARINGS = {
    "623": (3, 10, 4),
    "624": (4, 13, 5),
    "625": (5, 16, 5),
    "626": (6, 19, 6),
    "688": (8, 16, 5),
    "608": (8, 22, 7),
    "6000": (10, 26, 8),
    "6001": (12, 28, 8),
    "6002": (15, 32, 9),
    "6200": (10, 30, 9),
    "6201": (12, 32, 10),
}

_EYE_SIZES = ("thickness", "eye_width", "edge")
_TURNS = ("revolute", "cylindrical")
_MOVES = (*_TURNS, "prismatic")


@dataclass
class Draft:
    loadcase: dict = field(default_factory=dict)  # nested as the TOML file
    notes: list[dict] = field(default_factory=list)  # path, from, why
    asks: list[dict] = field(default_factory=list)  # path, question

    def put(self, path: tuple[str, ...], value, source: str, why: str) -> None:
        table = self.loadcase
        for key in path[:-1]:
            table = table.setdefault(key, {})
        table[path[-1]] = value
        self.notes.append({"path": ".".join(path), "from": source, "why": why})

    def ask(self, path: str, question: str) -> None:
        self.asks.append({"path": path, "question": question})


_FACE_GAP = 0.6e-3  # m: faces further apart than this along a pin do not rest on each other


def _mm(value: float) -> str:
    return f"{value / _MM:.4g} mm"


# Surfaces on a joint axis


@dataclass
class _Surface:
    """The cylinders of one radius that one body has on a joint's axis."""

    body: str
    side: str  # parent or child
    hole: bool
    radius: float
    spans: list[tuple[float, float]]  # along the joint axis, where the solid has it
    reach: list[tuple[float, float]]  # as far as the features that made it go
    unsure: bool = False  # the solid could not be worked out, so spans is only the reach

    @property
    def d(self) -> float:
        return 2 * self.radius

    @property
    def low(self) -> float:
        return self.spans[0][0]

    @property
    def high(self) -> float:
        return self.spans[-1][1]

    @property
    def length(self) -> float:
        return sum(b - a for a, b in self.spans)


@dataclass
class _Pair:
    holder: _Surface  # the side the pin is fixed to
    bush: _Surface
    drawn: bool  # the pin is drawn, as a shaft of the holder
    length: float

    @property
    def d(self) -> float:
        return self.holder.d if self.drawn else min(self.holder.d, self.bush.d)


def _placement(mech: Mechanism, body: str) -> Frame:
    return mech.bodies[body].placement if body in mech.bodies else Frame()


def _axis(mech: Mechanism, joint: Joint) -> Frame:
    """The joint in world axes as designed; z is its axis."""
    return _placement(mech, joint.parent) @ joint.frame_parent


def _in_body(body: Body, axis: Frame) -> tuple[np.ndarray, np.ndarray]:
    """A point of a joint's axis and its direction, in the part's own axes."""
    back = body.placement.rot.T
    return back @ (axis.origin - body.placement.origin), back @ axis.rot[:, 2]


def _group(mech: Mechanism, body: str) -> list[str]:
    return [b for b in (body, *mech.fixed_to(body)) if b in mech.bodies]


def _merge(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for low, high in sorted(spans):
        if out and low <= out[-1][1] + 1e-6:
            out[-1] = (out[-1][0], max(high, out[-1][1]))
        else:
            out.append((low, high))
    return out


def _on_axis(body: Body, axis: Frame):
    """(hole, radius, span, cylinder) of each cylinder of `body` on the joint's axis."""
    z = axis.rot[:, 2]
    for c in getattr(body, "cylinders", None) or []:
        direction = body.placement.rot @ c.axis
        if abs(direction @ z) < _PARALLEL:
            continue
        start = body.placement.origin + body.placement.rot @ c.origin
        ends = [start + t * direction - axis.origin for t in (c.start, c.end)]
        if any(np.linalg.norm(p - (p @ z) * z) > _ON_AXIS for p in ends):
            continue
        yield bool(c.hole), float(c.radius), tuple(sorted(float(p @ z) for p in ends)), c


def _to_body(body: Body, origin: np.ndarray, direction: np.ndarray):
    """A line in the world as one in the body's axes, in mm."""
    back = body.placement.rot.T
    return back @ (origin - body.placement.origin) / _MM, back @ direction


def _ring(direction: np.ndarray, radius: float, angles: np.ndarray) -> np.ndarray:
    u = np.cross(direction, np.eye(3)[np.argmin(np.abs(direction))])
    u /= np.linalg.norm(u)
    v = np.cross(direction, u)
    return radius * (np.outer(np.cos(angles), u) + np.outer(np.sin(angles), v))


def _wall(body: Body, axis: Frame, c) -> list | None:
    """The stretches of the joint axis along which the solid has this cylinder's surface."""
    z = axis.rot[:, 2]
    start = body.placement.origin + body.placement.rot @ c.origin
    way = body.placement.rot @ c.axis
    ends = [float((start + t * way - axis.origin) @ z) / _MM for t in (c.start, c.end)]
    way = way if way @ z > 0 else -way
    # t is measured along the cylinder's own line, level with the joint axis.
    start = start - way * float((start - axis.origin) @ z) / float(way @ z)
    origin, direction = _to_body(body, start, way)
    radius = c.radius / _MM
    skin = _MESH_SKIN if body.shape["op"] == "mesh" else _SKIN
    rings = [_ring(direction, radius + side * skin, _ANGLES) for side in (-1, 1)]
    if not c.hole:
        rings.reverse()
    empty, full = rings

    def test(_, t):
        at = origin + t[:, None, None] * direction
        found = inside(body.shape, np.concatenate([at + empty, at + full], 1).reshape(-1, 3))
        if found is None:
            return None
        found = found.reshape(len(t), 2, len(_ANGLES))
        return (~found[:, 0] & found[:, 1]).mean(axis=1) >= _ROUND

    runs = stretches(test, min(ends), max(ends), _STEP)
    if runs is None:
        return None
    return [(round(a, 2) * _MM, round(b, 2) * _MM) for a, b in runs[0]]


def _welded(mech: Mechanism) -> dict[str, str]:
    """Body -> one name for all that moves with it, as `_group` has it but found at once."""
    up: dict[str, str] = {}

    def top(body: str) -> str:
        while body in up:
            body = up[body] = up.get(up[body], up[body])
            if up[body] == body:
                del up[body]
        return body

    for j in mech.joints.values():
        if j.kind == "fixed" and not j.closure and j.name not in mech.interfaces:
            if GROUND not in (j.parent, j.child) and top(j.parent) != top(j.child):
                up[top(j.parent)] = top(j.child)
    return {body: top(body) for body in mech.bodies}


def _others(mech: Mechanism, joint: Joint) -> list[float]:
    """Where along the axis the other joints between the same parts on this line are."""
    axis = _axis(mech, joint)
    z = axis.rot[:, 2]
    welded = _welded(mech)

    def parts(j: Joint) -> set:
        return {welded.get(j.parent, j.parent), welded.get(j.child, j.child)}

    mine = parts(joint)
    frames = [
        _axis(mech, other)
        for other in mech.joints.values()
        if other is not joint and other.kind in _TURNS and parts(other) == mine
    ]
    if not frames:
        return []
    offsets = np.array([f.origin for f in frames]) - axis.origin
    along = offsets @ z
    same = np.abs(np.array([f.rot[:, 2] for f in frames]) @ z) >= _PARALLEL
    same &= np.linalg.norm(offsets - np.outer(along, z), axis=1) <= _ON_AXIS
    return along[same].tolist()


def _surfaces(mech: Mechanism, joint: Joint) -> list[_Surface]:
    axis = _axis(mech, joint)
    others = _others(mech, joint)
    found: dict[tuple, _Surface] = {}
    for side, root in (("parent", joint.parent), ("child", joint.child)):
        for name in _group(mech, root):
            body = mech.bodies[name]
            for hole, radius, span, c in _on_axis(body, axis):
                # A bore belongs to the nearest joint: two hinges on one line each have theirs.
                middle = (span[0] + span[1]) / 2
                if hole and any(abs(middle - t) < abs(middle) - 1e-6 for t in others):
                    continue
                key = (name, hole, round(radius * 1e6))
                surface = found.setdefault(key, _Surface(name, side, hole, radius, [], []))
                surface.reach.append(span)
                solid = _wall(body, axis, c) if body.shape else [span]
                surface.unsure |= solid is None
                surface.spans += [span] if solid is None else solid
    for surface in found.values():
        surface.spans, surface.reach = _merge(surface.spans), _merge(surface.reach)
    return [s for s in found.values() if s.spans]


def _overlap(a: _Surface, b: _Surface) -> float:
    return sum(
        max(0.0, min(a1, b1) - max(a0, b0)) for a0, a1 in a.spans for b0, b1 in b.spans
    )  # fmt: skip


def _apart(a: _Surface, b: _Surface) -> float:
    """By the reach: a slot between the ears of a fork does not part its hole from a bore."""
    return min(max(b0 - a1, a0 - b1) for a0, a1 in a.reach for b0, b1 in b.reach)


def _clip(span, taken):
    """What is left of `span` outside the `taken` spans."""
    left = [span]
    for low, high in taken:
        left = [
            part
            for a, b in left
            for part in ((a, min(b, low)), (max(a, high), b))
            if part[1] - part[0] > 1e-6
        ]
    return left


def _supports(holder: _Surface, bush: _Surface, surfaces: list[_Surface], drawn: bool):
    """(whether the pin is held on both sides, the two support lengths if they are plain).

    Both sides means holder material beyond each end of the bore or between the two
    halves of a split bore, or a drawn pin that runs into both halves and is not bare
    all the way between them.
    """
    near = []
    for s in surfaces:
        if s.side != holder.side or (drawn and not _carries(s, holder)):
            continue
        for span in s.spans:
            # A hole through the holder says nothing about where the bush sits in it.
            near += _clip(span, bush.spans) if s.hole else [span]
    below = [s for s in near if s[1] <= bush.low + 1e-6]
    above = [s for s in near if s[0] >= bush.high - 1e-6]
    if below and above:
        first, last = max(below, key=lambda s: s[1]), min(above, key=lambda s: s[0])
        return True, (first[1] - first[0], last[1] - last[0])
    halves = list(zip(bush.spans, bush.spans[1:], strict=False))
    gaps = [(x[1], y[0]) for x, y in halves]
    held = [any(a >= low - 1e-6 and b <= high + 1e-6 for a, b in near) for low, high in gaps]
    if drawn and halves:
        reached = all(any(min(b, d) > max(a, c) for c, d in holder.spans) for a, b in bush.spans)
        bare = [any(c <= low + 1e-6 and d >= high - 1e-6 for c, d in holder.spans)
                for low, high in gaps]  # fmt: skip
        return reached and all(h or not b for h, b in zip(held, bare, strict=True)), None
    return any(held), None


def _carries(s: _Surface, pin: _Surface) -> bool:
    """Whether a surface on the side of a drawn pin can hold that pin up."""
    if s.hole:
        return -_EQUAL <= s.d - pin.d <= _LOOSE
    return s is not pin and s.radius > pin.radius


def _bore_pair(a: _Surface, b: _Surface, surfaces: list[_Surface]) -> _Pair:
    """Two holes with a separate pin through both: which of them holds it?"""
    if abs(a.d - b.d) > 0.02 * _MM:
        holder, bush = sorted((a, b), key=lambda s: s.d)
    elif _supports(b, a, surfaces, False)[0]:
        holder, bush = b, a
    else:
        holder, bush = a, b  # the parent, unless only the child straddles the other
    return _Pair(holder, bush, False, bush.length)


def _pairs(surfaces: list[_Surface]) -> tuple[list[_Pair], list[_Pair]]:
    drawn, bores = [], []
    for a in (s for s in surfaces if s.side == "parent"):
        for b in (s for s in surfaces if s.side == "child"):
            if a.hole and b.hole:
                if abs(a.d - b.d) <= _SAME_HOLE and _apart(a, b) <= _TOUCH:
                    bores.append(_bore_pair(a, b, surfaces))
            elif a.hole or b.hole:
                hole, shaft = (a, b) if a.hole else (b, a)
                length = _overlap(hole, shaft)
                if -0.1 * _MM <= hole.d - shaft.d <= _LOOSE and length > 1e-6:
                    drawn.append(_Pair(shaft, hole, True, length))
    return drawn, bores


def _best(surfaces: list[_Surface]) -> list[_Pair]:
    """The pairs that are equally good and differ in size: one, unless it cannot be told."""
    drawn, bores = _pairs(surfaces)
    found = drawn or bores
    if not found:
        return []

    def slack(p: _Pair) -> float:
        return abs(p.bush.d - p.holder.d)

    tightest = min(map(slack, found))
    out: list[_Pair] = []
    for pair in sorted(found, key=lambda p: -p.length):
        if slack(pair) > tightest + _EQUAL:
            continue
        if not any(
            abs(pair.d - o.d) <= _EQUAL and abs(pair.length - o.length) <= _EQUAL for o in out
        ):
            out.append(pair)
    return out


def _thinned(body: Body, axis: Frame, pair: _Pair) -> tuple[float, float] | None:
    """(share of its round section that is solid, place along the axis) where a drawn pin
    has least in or beside the bore that turns on it: a groove, a cross hole or a bore of
    its own. None if it is whole there."""
    holder, bush = pair.holder, pair.bush
    # Each stretch of the bore and a little beyond. The very ends of a pin are left out, as
    # they are often chamfered.
    ranges = [
        (max(a - 0.5 * _MM, holder.low + _MM), min(b + 0.5 * _MM, holder.high - _MM))
        for a, b in bush.spans
    ]
    ranges = [(a, b) for a, b in ranges if b > a]
    if not body.shape or not ranges:
        return None
    z = axis.rot[:, 2]
    # Points spread evenly over the disc.
    n = np.arange(150)
    u, v = _ring(z, 1.0, np.array([0.0, math.pi / 2]))
    r = 0.98 * holder.radius * np.sqrt((n + 0.5) / len(n))
    disc = (r * np.cos(2.39996 * n))[:, None] * u + (r * np.sin(2.39996 * n))[:, None] * v
    t = np.concatenate(
        [np.linspace(a, b, math.ceil((b - a) / (0.25 * _MM)) + 1) for a, b in ranges]
    )
    at = axis.origin + t[:, None, None] * z + disc
    found = _solid_at([body], at.reshape(-1, 3))
    if found is None:
        return None
    share = found.reshape(len(t), -1).mean(axis=1)
    share[share == 0] = 1  # a gap between two stubs carries no pin at all
    i = int(np.argmin(share))
    return (float(share[i]), float(t[i])) if share[i] < 0.97 else None


# Solids along a slide or round a gear


def _solid_at(bodies: list, points: np.ndarray) -> np.ndarray | None:
    """Which world points (m) are in any of the bodies."""
    out = np.zeros(len(points), bool)
    for body in bodies:
        local = (points - body.placement.origin) @ body.placement.rot / _MM
        found = inside(body.shape, local)
        if found is None:
            return None
        out |= found
    return out


def _range(bodies: list, origin: np.ndarray, direction: np.ndarray) -> tuple[float, float]:
    """How far the bodies go each way along a line in the world, mm."""
    ends = [extent(b.shape, *_to_body(b, origin, direction)) for b in bodies]
    return min(a for a, _ in ends), max(b for _, b in ends)


def _shared(a: list, b: list) -> float:
    """Length that two sets of intervals have in common."""
    return sum(max(0.0, min(a1, b1) - max(a0, b0)) for a0, a1 in a for b0, b1 in b)


def _toothed(body: Body, centre: np.ndarray, z: np.ndarray, radius: float) -> list | None:
    """The stretches of the line through `centre` along z (SI) at which the part has
    teeth: its pitch circle is partly solid there. None if that cannot be worked out."""
    if not body.shape:
        return None
    # A prime number of places, so that they fall differently on every tooth.
    ring = _ring(z, radius, np.arange(101) * 2 * math.pi / 101)

    def test(_, t):
        at = centre + t[:, None, None] * _MM * z + ring
        found = _solid_at([body], at.reshape(-1, 3))
        if found is None:
            return None
        share = found.reshape(len(t), -1).mean(axis=1)
        return (share > 0.2) & (share < 0.8)

    runs = stretches(test, *_range([body], centre, z), _STEP)
    if runs is None:
        return None
    return [(round(a, 2) * _MM, round(b, 2) * _MM) for a, b in runs[0]]


@dataclass
class _Section:
    """A runner's cross-section: a circle of radius half[0], or a rectangle of half sides."""

    origin: np.ndarray  # a world point on its middle line
    rot: np.ndarray  # columns: the section's two directions, then along the slide
    half: list  # mm
    height: float  # of the extrusion, m
    cut: bool  # it has cuts that the section does not show

    @property
    def width(self) -> float:
        return 2 * max(self.half) * _MM

    @property
    def square(self) -> bool:
        return len(self.half) == 1 or math.isclose(*self.half, rel_tol=0.01)

    def faces(self, out: float) -> np.ndarray:
        """Places (faces by samples by 3, m) `out` mm outside each face."""
        u, v = self.rot[:, 0], self.rot[:, 1]
        if len(self.half) == 1:
            ring = _ring(self.rot[:, 2], self.half[0] + out, _ANGLES)
            return ring[:, None] * _MM
        a, b = self.half
        spots = np.array([-0.7, 0.0, 0.7])
        return _MM * np.array(
            [side * (first + out) * n + np.outer(spots * second, t)
             for n, t, first, second in ((u, v, a, b), (v, u, b, a))
             for side in (-1, 1)]
        )  # fmt: skip


def _engaged(runner: Body, guides: list, section: _Section):
    """Lengths (m) along the slide: guided, of runner there is, of guide there is."""
    z = section.rot[:, 2]
    inner = section.faces(-_SKIN)
    # A guide may stand off the face by its running clearance.
    outer = np.concatenate([section.faces(g) for g in (_SKIN, 0.1, 0.25, 0.5)], axis=1)
    needed = math.ceil(_ROUND * len(inner)) if len(section.half) == 1 else 2

    def faces(bodies, spots, t):
        """Which faces (t by face) have material of the bodies at one of their places."""
        at = section.origin + t[:, None, None, None] * _MM * z + spots
        found = _solid_at(bodies, at.reshape(-1, 3))
        return None if found is None else found.reshape(len(t), *spots.shape[:2]).any(axis=2)

    def length(sides, bodies):
        def test(_, t):
            found = [faces(*side, t) for side in sides]
            if any(f is None for f in found):
                return None
            return np.all(found, axis=0).sum(axis=1) >= needed

        low, high = _range(bodies, section.origin, z)
        runs = stretches(test, low, high, _STEP)
        return None if runs is None else round(sum(b - a for a, b in runs[0]), 2) * _MM

    mine, theirs = ([runner], inner), (guides, outer)
    found = (
        length([mine, theirs], [runner]),
        length([mine], [runner]),
        length([theirs], guides),
    )
    return None if None in found else found


# Pins, bearings and slides


class _Builder:
    def __init__(self, mech: Mechanism):
        self.mech = mech
        self.library = Library.load()
        self.draft = Draft()
        self.teeth: dict[str, list | None] = {}  # gear -> where it has teeth, as measured

    def material(self, body: str) -> str | None:
        found = self.mech.bodies[body].material if body in self.mech.bodies else None
        return found if found and self.library.get(found) else None

    def roles(self, table: tuple, joint: str, roles: list[tuple[str, str]]) -> None:
        """Each role takes the material of its body, or a question."""
        for role, body in roles:
            found = self.material(body)
            if found:
                why = f"the material of {body} in the design"
                self.draft.put((*table, role), found, "design", why)
            else:
                what = "the ground" if body == GROUND else body
                self.draft.ask(f"joint.{joint}.{role}", f"What is the {role} ({what}) made of?")

    def joint(self, name: str, joint: Joint) -> None:
        if joint.kind == "prismatic":
            self.slider(name, joint)
            return
        if joint.source.startswith("ball bearing "):
            code = joint.source.split()[2].rstrip(",")
            if code in BEARINGS:
                self.stated_bearing(name, joint, code)
                return
        surfaces = _surfaces(self.mech, joint)
        pairs = _best(surfaces)
        if not pairs and self.bearing(name, joint, surfaces):
            return
        table = ("joint", name)
        if len(pairs) == 1:
            self.pin(table, name, joint, pairs[0], surfaces)
            return
        why = f"{name} turns, so it is taken as a pin in a bush"
        self.draft.put((*table, "type"), "plain_pin", "guess", why)
        self.ask_pin(name, joint, pairs)
        self.roles(table, name, [("pin", joint.child), ("bush", joint.parent)])

    def ask_pin(self, name: str, joint: Joint, pairs: list[_Pair]) -> None:
        where = f"{name} (between {joint.parent} and {joint.child})"
        choices = " or ".join(
            f"{_mm(p.d)} ({_mm(p.length)} long, {p.holder.body} to {p.bush.body})" for p in pairs
        )
        hint = f" The design could mean {choices}." if pairs else ""
        self.draft.ask(f"joint.{name}.d", f"What diameter is the pin at {where}?{hint}")
        question = f"How long is the bore that turns on the pin at {where}?{hint}"
        self.draft.ask(f"joint.{name}.length", question)

    def put_size(self, path, value, source: str, why: str, unsure: list[str]) -> None:
        """A size read off solids; those in `unsure` could not be worked out."""
        if unsure and source == "measured":
            names = " and ".join(sorted(set(unsure)))
            source = "guess"
            why += f"; the shape of {names} could not be checked, so this is not confirmed"
        self.draft.put(path, value, source, why)

    def pin(self, table, name: str, joint: Joint, pair: _Pair, surfaces) -> None:
        put = self.draft.put
        holder, bush = pair.holder, pair.bush
        unsure = [s.body for s in (holder, bush) if s.unsure]
        d = _mm(pair.d)
        if pair.drawn:
            fit = f"{d} shaft of {holder.body} in a {_mm(bush.d)} hole of {bush.body}"
            self.put_size((*table, "type"), "plain_pin", "measured", fit, unsure)
            body = self.mech.bodies[holder.body]
            if thin := _thinned(body, _axis(self.mech, self.mech.joints[name]), pair):
                why = (
                    f"{fit}; but only {100 * thin[0]:.0f}% of the pin's round section is solid "
                    "there or beside it, and the checks take a solid round pin"
                )
                self.draft.put((*table, "d"), d, "guess", why)
            else:
                self.put_size((*table, "d"), d, "measured", fit, unsure)
            why = "overlap of the bore and shaft, where they are at least three quarters round"
            self.put_size((*table, "length"), _mm(pair.length), "measured", why, unsure)
            gap = max(0.0, bush.d - holder.d)
            self.put_size((*table, "clearance"), _mm(gap), "measured", fit, unsure)
            put(
                (*table, "pin_fixed_to"),
                holder.side,
                "design",
                f"the shaft is part of {holder.body}",
            )
        else:
            holes = f"holes in {holder.body} and {bush.body} on one axis, with no shaft drawn"
            put((*table, "type"), "plain_pin", "guess", f"{holes}: a separate pin is taken")
            put((*table, "d"), d, "guess", f"{holes}: the pin is taken as the smaller hole")
            why = f"length of the bore of {bush.body}, which is taken to turn on the pin"
            put((*table, "length"), _mm(pair.length), "guess", why)
            why = f"the pin is taken to be held by {holder.body}"
            put((*table, "pin_fixed_to"), holder.side, "guess", why)
        self.support(table, pair, surfaces)
        if pair.drawn:
            self.roles(table, name, [("pin", holder.body), ("bush", bush.body)])
        else:
            why = "no pin is drawn; a steel dowel is assumed"
            put((*table, "pin"), "hardened steel", "guess", why)
            self.roles(table, name, [("bush", bush.body)])
            question = f"What is the separate pin at {name} made of? Hardened steel is assumed."
            self.draft.ask(f"joint.{name}.pin", question)

    def support(self, table, pair: _Pair, surfaces) -> None:
        holder = pair.holder.body
        double, sides = _supports(pair.holder, pair.bush, surfaces, pair.drawn)
        unsure = [s.body for s in surfaces if s.unsure and s.side == pair.holder.side]
        unsure += [pair.bush.body] if pair.bush.unsure else []
        if double:
            why = f"{holder} holds the pin on both sides"
        else:
            why = f"no material of {holder} is seen on both sides of the bore"
        value = "double" if double else "single"
        self.put_size((*table, "support"), value, "measured", why, unsure)
        if sides:
            why = f"the thinner of the two supports in {holder}"
            self.put_size((*table, "side"), _mm(min(sides)), "measured", why, unsure)

    def bearing(self, name: str, joint: Joint, surfaces: list[_Surface]) -> bool:
        """A hole the size of a ball bearing's outside, with nothing in it."""
        for seat in (s for s in surfaces if s.hole):
            fits = [k for k, b in BEARINGS.items() if abs(seat.d - b[1] * _MM) <= 0.2 * _MM]
            if not fits:
                continue
            shafts = [s.d for s in surfaces if not s.hole and s.side != seat.side]
            on_shaft = [
                k for k in fits if any(abs(d - BEARINGS[k][0] * _MM) <= 0.2 * _MM for d in shafts)
            ]
            fits = on_shaft or fits
            table = ("joint", name)
            why = f"the empty {_mm(seat.d)} hole in {seat.body} is the size of a ball bearing"
            self.draft.put((*table, "type"), "rolling_bearing", "guess", why)
            sizes = " or ".join(
                f"{k} ({b[0]} x {b[1]} x {b[2]} mm)" for k, b in BEARINGS.items() if k in fits
            )
            question = f"Is there a ball bearing at {name}? It looks like {sizes}."
            self.draft.ask(f"joint.{name}.type", question)
            if len(fits) == 1:
                bore = BEARINGS[fits[0]][0]
                why = f"bore of a {fits[0]} bearing"
                self.draft.put((*table, "d"), f"{bore} mm", "guess", why)
            else:
                self.draft.ask(f"joint.{name}.d", f"What is the bore of the bearing at {name}?")
            question = f"What is the dynamic load rating C of the bearing at {name}?"
            self.draft.ask(f"joint.{name}.C", question)
            question = f"What is the static load rating C0 of the bearing at {name}?"
            self.draft.ask(f"joint.{name}.C0", question)
            return True
        return False

    def stated_bearing(self, name: str, joint: Joint, code: str) -> None:
        """A ball bearing that is drawn as one, so its size is known."""
        d, outside, width = BEARINGS[code]
        table = ("joint", name)
        why = f"a {code} ball bearing is drawn there ({d} x {outside} x {width} mm)"
        self.draft.put((*table, "type"), "rolling_bearing", "measured", why)
        self.draft.put((*table, "d"), f"{d} mm", "measured", why)
        for key, what in (("C", "dynamic"), ("C0", "static")):
            question = f"What is the {what} load rating {key} of the bearing at {name}?"
            self.draft.ask(f"joint.{name}.{key}", question)

    def slider(self, name: str, joint: Joint) -> None:
        table = ("joint", name)
        why = f"{name} slides"
        self.draft.put((*table, "type"), "slider", "design", why)
        section = self.section(joint)
        length = None
        if section:
            width, length, source, why = self.guided(joint, section)
            ignored = "; other cuts in it were ignored" if section.cut else ""
            what = f"the section of {joint.child} along the slide{ignored}"
            if not section.square:
                what += "; the wider side is taken as the sliding face"
            if length == 0:
                what += f"; no part of {joint.parent} is seen against these faces"
            sure = section.square and not section.cut and length != 0
            self.draft.put((*table, "width"), _mm(width), "measured" if sure else "guess", what)
            if length:
                self.draft.put((*table, "length"), _mm(length), source, why)
        else:
            self.draft.ask(f"joint.{name}.width", f"How wide are the sliding faces at {name}?")
        if not length:
            question = f"How long is the part of {joint.child} that is guided at {name}?"
            self.draft.ask(f"joint.{name}.length", question)
        self.roles(table, name, [("runner", joint.child), ("rail", joint.parent)])

    def section(self, joint: Joint) -> _Section | None:
        """The cross-section of a runner that starts as one extrusion along the slide."""
        body = self.mech.bodies.get(joint.child)
        found = body and _extrusion(body)
        if not found:
            return None
        region, height, frame, cut = found
        along = body.placement.rot.T @ _axis(self.mech, joint).rot[:, 2]
        if abs(frame.rot[:, 2] @ along) < _PARALLEL:
            return None
        line = body.placement @ frame
        if region.get("op") == "circle":
            centre, half = np.array(region.get("at", [0, 0]), float), [region["r"]]
        else:
            points = _outline(region)
            if points is None:
                return None
            size = np.ptp(points, axis=0)
            if not math.isclose(_area(points), size[0] * size[1], rel_tol=0.01):
                return None
            centre, half = (points.max(0) + points.min(0)) / 2, list(size / 2)
        origin = line.origin + line.rot[:, :2] @ centre * _MM
        return _Section(origin, line.rot, half, height, cut)

    def guided(self, joint: Joint, section: _Section):
        """(width, length guided as drawn, source, why). A length of 0 means that the
        parent's solids are not seen against the faces at all."""
        runner = self.mech.bodies[joint.child]
        guides = [self.mech.bodies[n] for n in _group(self.mech, joint.parent)]
        guides = [b for b in guides if b.shape]
        length = section.height
        if not guides:
            why = f"length of {joint.child} along the slide; no shape of what guides it is known"
            return section.width, length, "guess", why
        found = _engaged(runner, guides, section)
        if found is None:
            why = (
                f"length of {joint.child} along the slide; a shape here could not be "
                "checked, so how much is guided is not confirmed"
            )
            return section.width, length, "guess", why
        engaged, of_runner, of_guide = found
        why = f"length of {joint.child} inside {joint.parent}, in the position drawn"
        source = "measured"
        if engaged < min(of_runner, of_guide) - 0.05 * _MM:
            source = "guess"
            why += "; only part of each meets the other there, so it changes as it moves"
        return section.width, engaged, source, why

    # Gears

    def gear_joint(self, gear: str) -> Joint | None:
        turning = [j for j in self.mech.joints.values() if j.kind in _TURNS]
        for joint in sorted(turning, key=lambda j: j.closure):
            if gear in _group(self.mech, joint.child):
                return joint
        return None

    def gears(self) -> None:
        toothed = []
        for name, body in self.mech.bodies.items():
            params = body.params
            if "gear.teeth" not in params or "gear.module" not in params:
                continue
            if joint := self.gear_joint(name):
                teeth, module = params["gear.teeth"].nominal, params["gear.module"].nominal
                toothed.append((name, joint, teeth, module))
        count = 0
        for i, a in enumerate(toothed):
            for b in toothed[i + 1 :]:
                internal = self.meshes(a, b)
                if internal is None:
                    continue
                first, second = sorted((a, b), key=lambda g: g[2])  # the pinion is a
                count += 1
                self.mesh(self.free_name(count), first, second, internal)

    def meshes(self, a, b) -> bool | None:
        """False for a pair of outside gears, True with a ring gear, None if apart."""
        (name_a, joint_a, teeth_a, module), (name_b, joint_b, teeth_b, other) = a, b
        if joint_a.name == joint_b.name or not math.isclose(module, other, rel_tol=1e-3):
            return None
        first, second = _axis(self.mech, joint_a), _axis(self.mech, joint_b)
        z = first.rot[:, 2]
        if abs(z @ second.rot[:, 2]) < _PARALLEL:
            return None
        offset = second.origin - first.origin
        distance = np.linalg.norm(offset - (offset @ z) * z)
        # Gears in different planes do not touch.
        teeth = self.teeth_of(a, b)
        if all(teeth):
            if not _shared(*teeth):
                return None
        else:
            # Without teeth to look at, the cylinders tell; without those it cannot be seen.
            spans = [
                [s for _, _, s, _ in _on_axis(self.mech.bodies[n], axis)]
                for n, axis in ((name_a, first), (name_b, second))
            ]
            if all(spans):
                flip = 1 if z @ second.rot[:, 2] > 0 else -1
                shift = offset @ z
                moved = [
                    sorted((shift + flip * low, shift + flip * high)) for low, high in spans[1]
                ]
                if not _shared(spans[0], moved):
                    return None
        for internal, teeth in ((False, teeth_a + teeth_b), (True, abs(teeth_a - teeth_b))):
            wanted = teeth * module / 2
            if wanted and abs(distance - wanted) <= 0.05 * wanted:
                return internal
        return None

    def teeth_of(self, a, b) -> list:
        """Where each of two gears has teeth, measured along the first one's axis."""
        first = _axis(self.mech, a[1])
        z = first.rot[:, 2]
        out = []
        for name, joint, teeth, module in (a, b):
            centre = _axis(self.mech, joint).origin
            # Levels are kept from the world's origin, so that one look serves every pair.
            centre = centre - z * float(centre @ z)
            key = f"{name} {np.round(z, 6)}"
            if key not in self.teeth:
                self.teeth[key] = _toothed(self.mech.bodies[name], centre, z, teeth * module / 2)
            out.append(self.teeth[key])
        return out

    def face_width(self, name: str, a, b) -> None:
        path = ("gear", name, "face_width")
        spans = self.teeth_of(a, b)
        found = [_extrusion(self.mech.bodies[g[0]]) for g in (a, b)]
        if all(spans):
            why = "length along the axes over which both gears have teeth"
            self.draft.put(path, _mm(_shared(*spans)), "measured", why)
        elif None in spans and None not in found:
            why = (
                "the thinner of the two gear extrusions; the shapes could not be checked "
                "for where the teeth are"
            )
            self.draft.put(path, _mm(min(f[1] for f in found)), "guess", why)
        else:
            question = f"How wide are the teeth where {a[0]} and {b[0]} mesh?"
            self.draft.ask(f"gear.{name}.face_width", question)

    def free_name(self, count: int) -> str:
        taken = {*self.mech.joints, *self.mech.bodies}
        while (name := "mesh" if count == 1 else f"mesh_{count}") in taken:
            count += 1
        return name

    def mesh(self, name: str, a, b, internal: bool) -> None:
        table = ("gear", name)
        for side, (gear, joint, teeth, module) in (("a", a), ("b", b)):
            why = (
                f"{gear} has {teeth:.0f} teeth of module {_mm(module)} "
                "and the axes are spaced to suit"
            )
            self.draft.put((*table, f"joint_{side}"), joint.name, "design", why)
            group = _group(self.mech, joint.child)
            if sum("gear.teeth" in self.mech.bodies[n].params for n in group) > 1:
                why = f"{joint.name} turns more than one gear"
                self.draft.put((*table, f"part_{side}"), gear, "design", why)
            found = self.material(gear)
            if found:
                why = f"the material of {gear} in the design"
                self.draft.put((*table, side), found, "design", why)
            else:
                self.draft.ask(f"gear.{name}.{side}", f"What is {gear} made of?")
        if internal:
            self.draft.put((*table, "internal"), True, "design", f"{b[0]} is a ring gear")
        self.face_width(name, a, b)

    # Links

    def shapes(self) -> None:
        """Imported parts that carry load between two joints are offered to be checked from
        their shape, which needs no size. Eyes that were measured are kept."""
        mech = self.mech
        still = {GROUND, *mech.fixed_to(GROUND)}
        geared = {p for g in mech.gears.values() for p in (g.part_a, g.part_b)}
        geared |= {
            getattr(mech.joints.get(j), "child", "")
            for g in mech.gears.values()
            for j in (g.joint_a, g.joint_b)
        }
        done: set[str] = set()
        for name, body in mech.bodies.items():
            if body.mesh is None or name in still or name in done or name in geared:
                continue
            group = {name, *mech.fixed_to(name)}
            joints = [
                j
                for j in mech.joints.values()
                if j.kind != "fixed" and (j.parent in group) != (j.child in group)
            ]
            if len(joints) != 2:
                continue
            first, second = (_axis(mech, j) for j in joints)
            along = second.origin - first.origin
            z = first.rot[:, 2]
            # Two joints on one line hold a shaft or a pin, which this is not for.
            if np.linalg.norm(np.cross(z, along)) < _MM and abs(z @ second.rot[:, 2]) > _PARALLEL:
                continue
            body = self._spanning(group, first.origin, along)
            if body is None:
                continue
            done |= group
            table = self.draft.loadcase.setdefault("part", {})
            old = table.pop(body.name, {})
            prefix = f"part.{body.name}."
            self.draft.notes = [
                n
                for n in self.draft.notes
                if not n["path"].startswith(prefix) or n["path"].split(".")[-1] in _EYE_SIZES
            ]
            self.draft.asks = [a for a in self.draft.asks if not a["path"].startswith(prefix)]
            where = ("part", body.name)
            why = f"checked from its shape: {body.name} carries load between two joints"
            self.draft.put((*where, "type"), "shape", "design", why)
            ends = [j.name for j in joints]
            self.draft.put((*where, "from"), ends[0], "design", f"a joint of {body.name}")
            self.draft.put((*where, "to"), ends[1], "design", f"the other joint of {body.name}")
            table[body.name] |= {k: v for k, v in old.items() if k in _EYE_SIZES}
            if all(j.kind in _TURNS for j in joints):
                eyes.put(
                    self.draft, body, [(j.name, *_in_body(body, _axis(mech, j))) for j in joints]
                )

    def _spanning(self, group: set[str], start: np.ndarray, along: np.ndarray) -> Body | None:
        """The part of the group that reaches furthest from one joint to the other."""
        span = float(np.linalg.norm(along))
        best, found = 0.6 * span, None
        for name, body in self.mech.bodies.items():
            if name not in group or body.mesh is None or span < _MM:
                continue
            points = np.asarray(body.mesh[0], float) * _MM
            share = (points @ body.placement.rot.T + body.placement.origin - start) @ along / span
            reach = min(share.max(), span) - max(share.min(), 0.0)
            if reach > best:
                best, found = reach, body
        return found

    def links(self) -> None:
        still = set(self.mech.fixed_to(GROUND))
        for name, body in self.mech.bodies.items():
            joints = [
                j
                for j in self.mech.joints.values()
                if j.kind != "fixed" and name in (j.parent, j.child)
            ]
            if name in still or name in self.mech.joints or "gear.teeth" in body.params:
                continue
            if len(joints) == 2 and all(j.kind == "revolute" for j in joints):
                self.link(name, body, joints)

    def not_measured(self, name: str, joints: list[Joint], because: str) -> None:
        question = (
            f"{name} joins {joints[0].name} and {joints[1].name} but {because}, so it is not "
            "assessed: its bending, buckling and eyes are not checked. If it is a link, give "
            "its width, thickness, eye_width and edge."
        )
        self.draft.ask(f"part.{name}.type", question)

    def unmeasured(self, name: str, body: Body, joints: list[Joint]) -> None:
        """A part whose shape is not one that can be read as a bar, if it is long enough
        between its pins to be one."""
        first, second = (_axis(self.mech, j) for j in joints)
        z = first.rot[:, 2]
        along = second.origin - first.origin
        along -= (along @ z) * z
        span = float(np.linalg.norm(along))
        if span < _MM or abs(z @ second.rot[:, 2]) < _PARALLEL:
            return
        across = np.cross(z, along / span)
        low, high = extent(body.shape, *_to_body(body, first.origin, across))
        if span / _MM >= high - low:
            self.not_measured(name, joints, "its shape is not one that can be measured")

    def link(self, name: str, body: Body, joints: list[Joint]) -> None:
        if not body.shape:
            return
        found = _solid(body.shape, Frame(), fuse=True)
        if not found:
            self.unmeasured(name, body, joints)
            return
        region, thickness, frame, cut = found
        centres, radii = [], []
        for joint in joints:
            axis = _axis(self.mech, joint)
            holes = [radius for hole, radius, _, _ in _on_axis(body, axis) if hole]
            normal = body.placement.rot @ frame.rot[:, 2]
            if not holes or abs(normal @ axis.rot[:, 2]) < _PARALLEL:
                return
            local = (body.placement @ frame).inverse()
            centres.append((local.rot @ axis.origin + local.origin)[:2] / _MM)
            radii.append(min(holes) / _MM)
        span = np.linalg.norm(centres[1] - centres[0])
        if span < 1:
            return
        width = _bar_width(region, *centres)
        if width and span < 2 * width[0]:
            return  # too stubby to be treated as a bar
        if cut:
            self.not_measured(name, joints, "it has a cut that is not a round hole")
            return
        table = ("part", name)
        put = self.draft.put
        why = f"{name} joins two pins"
        put((*table, "type"), "link", "measured" if width else "guess", why)
        put((*table, "from"), joints[0].name, "design", f"a joint of {name}")
        put((*table, "to"), joints[1].name, "design", f"the other joint of {name}")
        solid = _Bar(body, region, frame, thickness / _MM)
        net = width and _net_width(solid, region, centres, radii, width, joints[0].name)
        if net and net[0] > 0:
            put((*table, "width"), _mm(net[0] * _MM), net[1], net[2])
            put((*table, "thickness"), _mm(net[3] * _MM), net[4], net[5])
        else:
            question = f"How wide is {name}? It has a hole or a gap between its eyes."
            self.draft.ask(f"part.{name}.width", question)
            question = f"How thick is {name} where it is thinnest between its eyes?"
            self.draft.ask(f"part.{name}.thickness", question)
        eyes = _eyes(solid, region, centres, radii)
        keys = ("eye_width", "edge")
        asks = ("wide is the narrower eye", "much material is beyond the hole in an eye")
        for key, ask, found in zip(keys, asks, eyes or (None, None), strict=True):
            value, source, why = found or (0, "", "")
            if value > 0:
                put((*table, key), _mm(value * _MM), source, why)
            else:
                self.draft.ask(f"part.{name}.{key}", f"How {ask} of {name}?")

    # Drive and the questions for every mechanism

    def drive(self) -> None:
        moving = [j for j in self.mech.joints.values() if j.kind in _MOVES and not j.closure]
        turning = [j for j in moving if j.kind == "revolute"]
        still = {GROUND, *self.mech.fixed_to(GROUND)}
        free = [j for j in turning if j.free and not j.follows]
        rooted = [j for j in turning if j.parent in still and not j.follows]
        pick = (free or rooted or turning or moving or [None])[0]
        if pick:
            why = "marked free in the design" if free else "the first joint from the ground"
            self.draft.put(("drive", "joint"), pick.name, "guess", why)
        else:
            self.draft.ask("drive.joint", "Which joint does the motor or your hand move?")
        slides = pick is not None and pick.kind == "prismatic"
        self.draft.ask(
            "drive.speed", "How fast does it move?" if slides else "How fast does it turn?"
        )
        self.draft.ask("load", "What does it push or lift, and how hard?")
        self.draft.ask("duty.life", "How many hours of running should it last?")
        if slides:
            self.draft.ask("drive.motor_force", "How hard can the actuator push?")
        else:
            self.draft.ask("drive.motor_torque", "How much torque can the motor give?")


# Shape trees


def _frame(numbers: list[float]) -> Frame:
    m = np.array(numbers, float).reshape(3, 4)
    return Frame(m[:, 3] * _MM, m[:, :3])


def _is_round(node: dict) -> bool:
    """A tool that only makes a hole, so it leaves the outline of the base alone."""
    op = node.get("op")
    if op in ("place", "repeat"):
        return _is_round(node["of"])
    if op in ("union", "cut"):
        return all(map(_is_round, node["of"]))
    if op == "loft":
        return round_taper(node) is not None  # a countersink
    if op != "extrude":
        return False
    region = node["region"]
    while region.get("op") in ("place", "repeat"):  # one hole drawn at several places
        region = region["of"]
    return region.get("op") == "circle"


def _solid(node: dict, frame: Frame, fuse: bool = False):
    op = node.get("op")
    if op == "extrude" and node.get("scale", 1) == 1 and not node.get("twist"):
        return node["region"], node["height"] * _MM, frame @ _frame(node["frame"]), False
    if op == "place":
        return _solid(node["of"], frame @ _frame(node["frame"]), fuse)
    if op == "union" and len(node["of"]) == 1:
        return _solid(node["of"][0], frame, fuse)
    if op == "union" and fuse:
        return _joined([_solid(n, frame, fuse) for n in node["of"]])
    if op == "cut":
        base = _solid(node["of"][0], frame, fuse)
        other = not all(map(_is_round, node["of"][1:]))
        return base and (*base[:3], base[3] or other)
    return None


def _joined(parts: list):
    """Several extrusions in one direction as one, over all their heights: the outline is
    all of theirs together. None if they cannot be put so."""
    if not all(parts):
        return None
    base = parts[0][2]
    regions, lows, highs = [], [], []
    for region, height, frame, _ in parts:
        rel = base.inverse() @ frame
        if rel.rot[2, 2] < 1 - 1e-6:
            return None
        turn = math.degrees(math.atan2(rel.rot[1, 0], rel.rot[0, 0]))
        at = [float(v) for v in rel.origin[:2] / _MM]
        regions.append({"op": "place", "of": region, "turn": turn, "at": at})
        lows.append(float(rel.origin[2]))
        highs.append(float(rel.origin[2]) + height)
    frame = base @ Frame(np.array([0.0, 0.0, min(lows)]))
    cut = any(p[3] for p in parts)
    return {"op": "union", "of": regions}, max(highs) - min(lows), frame, cut


def _extrusion(body: Body):
    """(region, height in m, frame, has other cuts) if the part starts as one extrusion.

    "Other cuts" are any that are not round holes; the region does not show them.
    """
    tree = getattr(body, "shape", None)
    return _solid(tree, Frame()) if tree else None


def _outline(region: dict) -> np.ndarray | None:
    """Corner points (mm) of a region that is one polygon, holes aside."""
    op = region.get("op")
    if op == "polygon":
        return np.array(region["points"], float)
    if op == "cut" and all(r.get("op") == "circle" for r in region["of"][1:]):
        return _outline(region["of"][0])
    if op == "union" and len(region["of"]) == 1:
        return _outline(region["of"][0])
    if op == "place":
        points = _outline(region["of"])
        if points is None:
            return None
        a = math.radians(region.get("turn", 0))
        turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        return points @ turn.T + region.get("at", [0, 0])
    return None


def _area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    return float(abs(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2


# Scanning a region and a solid


def _reach(region: dict) -> float:
    """No solid point of the region is farther than this from its origin."""
    op = region["op"]
    if op == "circle":
        return float(np.linalg.norm(region.get("at", [0, 0]))) + region["r"]
    if op == "polygon":
        return float(np.linalg.norm(region["points"], axis=1).max())
    if op in ("union", "cut", "intersect"):
        return max(map(_reach, region["of"]))
    if op in ("place", "repeat"):
        return max(math.hypot(x, y) for x, y, _ in places(region)) + _reach(region["of"])
    return _reach(region["of"]) + abs(region.get("by", 0))


def _corners(region: dict) -> np.ndarray:
    """The corner points (n by 2) of every polygon in a region."""
    op = region.get("op")
    if op == "polygon":
        return np.array(region["points"], float)
    if op in ("union", "cut", "intersect"):
        return np.concatenate([_corners(r) for r in region["of"]])
    if op in ("place", "repeat"):
        points = _corners(region["of"])
        out = []
        for x, y, turn in places(region):
            c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            out.append(points @ np.array([[c, s], [-s, c]]) + [x, y])
        return np.concatenate(out)
    if op == "offset":
        return _corners(region["of"])
    return np.empty((0, 2))


def _runs(region: dict, starts: np.ndarray, direction: np.ndarray) -> list | None:
    """The solid stretches (from, to) of each line starts[i] + t * direction."""
    far = _reach(region) + float(np.linalg.norm(starts, axis=1).max()) + 1

    def test(line, t):
        return region_inside(region, starts[line] + t[:, None] * direction)

    return stretches(test, -far, far, min(far / 200, 0.5), len(starts))


def _run_at(region: dict, start, direction, t: float):
    runs = _runs(region, start[None], direction)
    return next((r for r in runs[0] if r[0] <= t <= r[1]), None) if runs else None


def _bar_width(region: dict, first: np.ndarray, second: np.ndarray):
    """(narrowest, widest) width of the outline over the middle of the bar; None if it
    has a hole or gap there."""
    u = (second - first) / np.linalg.norm(second - first)
    across = np.array([-u[1], u[0]])
    shares = np.linspace(0.2, 0.8, 31)
    lines = _runs(region, first + shares[:, None] * (second - first), across)
    if not lines or any(len(r) != 1 or not r[0][0] <= 0 <= r[0][1] for r in lines):
        return None
    widths = [r[0][1] - r[0][0] for r in lines]
    return float(min(widths)), float(max(widths))


_UNCHECKED = "; its shape could not be checked for cuts, so this is not confirmed"
_PART_WAY = "; a cut goes only part of the way through, so this keeps the area of the section"


def _prismatic(node: dict, normal: np.ndarray) -> bool:
    """Whether every solid in the tree is a straight extrusion along `normal`."""
    op = node.get("op")
    if op == "extrude":
        if node.get("scale", 1) != 1 or node.get("twist"):
            return False
        return abs(_frame(node["frame"]).rot[:, 2] @ normal) > 1 - 1e-9
    if op in ("union", "cut", "intersect"):
        return all(_prismatic(n, normal) for n in node["of"])
    if op == "place":
        return _prismatic(node["of"], _frame(node["frame"]).rot.T @ normal)
    if op == "repeat":
        return all(
            _prismatic(node["of"], _frame(f).rot.T @ normal) for f in node["frames"]
        )  # fmt: skip
    return False


class _Bar:
    """The finished solid of a bar, read in the axes of the outline it starts from (mm).

    A section is sampled at several depths between the places where a feature starts, ends
    or has its middle, and each depth counts for the share of the thickness it stands for.
    """

    def __init__(self, body: Body, region: dict, frame: Frame, thickness: float):
        self.shape, self.frame = body.shape, frame
        self.thickness = thickness
        self.runs: list = []  # of the lines last looked along, by line then depth
        boxes = feature_boxes(body.shape)
        local = [(box - frame.origin / _MM) @ frame.rot for box in boxes]
        low = np.array([b.min(0) for b in local]).reshape(-1, 3)
        high = np.array([b.max(0) for b in local]).reshape(-1, 3)
        # Where a section can be at its least: the middle of each feature, and the corners
        # of the outline.
        self.middles = (low[:, :2] + high[:, :2]) / 2
        self.marks = np.concatenate([self.middles, _corners(region)])
        marks = np.concatenate([low[:, 2], (low[:, 2] + high[:, 2]) / 2, high[:, 2]])
        marks = marks[(marks > 0.02) & (marks < thickness - 0.02)]
        marks = np.unique(np.concatenate([[0.0, thickness], np.round(marks, 2)]))
        # Straight extrusions along the normal do not change between the marks, so one
        # look there is exact; anything else is sampled every millimetre or so.
        normal = frame.rot[:, 2]
        spacing = thickness if _prismatic(body.shape, normal) else max(1.0, thickness / 16)
        levels, shares = [], []
        for a, b in zip(marks[:-1], marks[1:], strict=True):
            n = max(1, math.ceil((b - a) / spacing))
            levels += list(a + (np.arange(n) + 0.5) * (b - a) / n)
            shares += [(b - a) / n / thickness] * n
        self.levels, self.shares = np.array(levels), np.array(shares)

    def lengths(self, starts: np.ndarray, way: np.ndarray, spans: np.ndarray, split=False):
        """Solid length (line by depth) of each line starts[i] + t * way with t in spans[i];
        None if the shape cannot be worked out there. With `split`, what lies each side of
        t = 0 is told apart: (side, line, depth)."""
        depths = len(self.levels)

        def test(line, t):
            start, level = np.divmod(line, depths)
            flat = starts[start] + t[:, None] * way
            points = np.column_stack([flat, self.levels[level]])
            return inside(self.shape, self.frame.origin / _MM + points @ self.frame.rot.T)

        low, high = float(spans[:, 0].min()), float(spans[:, 1].max())
        runs = stretches(test, low, high, 0.5, len(starts) * depths)
        if runs is None:
            return None
        self.runs = runs

        def within(low, high):
            found = [
                sum(max(0.0, min(b, high[i // depths]) - max(a, low[i // depths]))
                    for a, b in run)
                for i, run in enumerate(runs)
            ]  # fmt: skip
            return np.reshape(found, (len(starts), depths))

        if split:
            zero = np.zeros(len(starts))
            return np.stack([within(spans[:, 0], zero), within(zero, spans[:, 1])])
        return within(spans[:, 0], spans[:, 1])


def _depths(bar: _Bar, runs: list, wide: float) -> tuple[float, float]:
    """(width that has any material, least depth of it) of one section, from the solid runs
    across it at each depth."""
    clipped = [[(max(a, -wide), min(b, wide)) for a, b in run] for run in runs]
    ends = np.unique([x for run in clipped for a, b in run if b > a for x in (a, b)])
    width, least = 0.0, bar.thickness
    for a, b in zip(ends[:-1], ends[1:], strict=True):
        middle = (a + b) / 2
        depth = bar.thickness * sum(
            share
            for share, run in zip(bar.shares, clipped, strict=True)
            if any(low <= middle <= high for low, high in run)
        )
        if depth > 0.02:
            width += b - a
            # Slivers, where edges at two depths do not quite meet, are not a depth.
            if b - a > 0.05:
                least = min(least, float(depth))
    return float(width), least


def _net_width(bar: _Bar, region, centres: list, radii: list, outline: tuple, start: str):
    """(width, source, why, thickness, source, why) of the narrowest section between the two
    eyes, with everything cut from the bar since the outline. `outline` is what `_bar_width`
    found in the middle, and `start` names the joint at the first centre.

    Where the depth is not the same all over, the width is all that has material and the
    thickness the least depth of it anywhere between the eyes: a bar of those sizes is inside
    the real one, so neither its area nor its stiffness either way is overstated."""
    narrow, wide = outline
    along = centres[1] - centres[0]
    span = float(np.linalg.norm(along))
    across = np.array([-along[1], along[0]]) / span
    # From one hole to the other; the sections through a hole belong to its eye.
    low, high = (radii[0] + 0.01) / span, 1 - (radii[1] + 0.01) / span

    def sides(shares):
        """Solid width each side of the line between the holes (side, station, depth)."""
        spans = np.tile([-wide, wide], (len(shares), 1))
        found = bar.lengths(centres[0] + shares[:, None] * along, across, spans, split=True)
        if found is not None:
            sections.extend(
                bar.runs[i : i + len(bar.levels)] for i in range(0, len(bar.runs), len(bar.levels))
            )
        return found

    sections: list = []
    depth = (bar.thickness, "measured", "height of the extrusion")

    step = min(1 / span, 0.05)
    marks = np.round((bar.marks - centres[0]) @ along / span * 4) / 4 / span  # to 0.25 mm
    marks = marks[(marks >= low) & (marks <= high)]
    shares = np.linspace(low, high, math.ceil((high - low) / step) + 1)
    shares = np.unique(np.round(np.concatenate([shares, marks, [0.2, 0.8]]), 5))
    found = sides(shares)
    if found is not None:
        worst = shares[np.argmin(found.sum(axis=0) @ bar.shares)]
        near = np.clip(worst + np.linspace(-step, step, 9), low, high)
        fine = sides(near)
        if fine is None:
            found = None
        else:
            shares, found = np.concatenate([shares, near]), np.concatenate([found, fine], axis=1)
    if found is None:
        lines = _runs(region, centres[0] + shares[:, None] * along, across)
        if lines:
            solid = (sum(max(0.0, min(b, wide) - max(a, -wide)) for a, b in r) for r in lines)
            narrow = min(narrow, *solid)
        why = "height of the extrusion" + _UNCHECKED
        return narrow, "guess", "narrowest width between the eyes" + _UNCHECKED, *(
            bar.thickness, "guess", why,
        )  # fmt: skip
    widths = found.sum(axis=0)
    means = widths @ bar.shares
    i = int(np.argmin(means))
    mean = float(means[i])
    why, source = "narrowest width between the eyes", "measured"
    if mean > narrow - 0.05:
        mean = narrow
    else:
        why += f", {shares[i] * span:.3g} mm along from {start}, less what is cut from the bar"
        mean = round(mean, 2)
    # Twice the lesser side: what a bar of the same width on both sides would have.
    even = 2 * (found @ bar.shares).min(axis=0)
    j = int(np.argmin(even))
    aside = ""
    if even[j] < 0.9 * mean:
        source = "guess"
        aside = (
            f"; {shares[j] * span:.3g} mm along from {start} the section sits to one side of "
            "the line between the holes, so it also bends, which the checks leave out"
        )
    if np.ptp(widths, axis=1).max() >= 0.02:  # not the same at every depth
        found = [_depths(bar, runs, wide) for runs in sections]
        mean = round(min(width for width, _ in found), 2)
        k = min(range(len(found)), key=lambda k: found[k][1])
        source = "guess"
        why = "narrowest width between the eyes that has any material, whatever its depth"
        depth = (
            round(found[k][1], 2),
            "guess",
            f"least depth left, {shares[k] * span:.3g} mm along from {start}; the eyes are "
            "taken as this thick too, which can only make them look weaker",
        )
    return mean, source, why + aside, *depth


def _eyes(bar: _Bar, region: dict, centres: list, radii: list):
    """((width across an eye, source, why), (material from a hole to the end, source, why)),
    the least of the two ends, or None where the outline has no eye to measure.

    The eye checks take (width - pin) x thickness as the section that carries the pull, half
    of it each side of the hole, and 2 x edge x thickness as the two planes that tear out.
    So the width given is the hole and twice the lesser side beside it, and where a cut goes
    only part of the way through, the size that keeps the area of what is left. The smallest
    width at any one depth would leave nothing beside a hole at a mere oil hole.
    """
    u = (centres[1] - centres[0]) / np.linalg.norm(centres[1] - centres[0])
    across = np.array([-u[1], u[0]])
    widths, edges = [], []
    for centre, radius, outward in zip(centres, radii, (-u, u), strict=True):
        width = _eye_width(bar, region, centre, radius, outward, across)
        edge = _eye_edge(bar, region, centre, radius, outward, across)
        if not (width and edge):
            return None
        widths.append(width)
        edges.append(edge)
    why = "narrowest eye: the hole and twice the lesser side beside it"
    wide = _least(bar, widths, why)
    why = "least material between a hole and the end of the part"
    return wide, _least(bar, edges, why)


def _eye_edge(bar: _Bar, region: dict, centre, radius: float, outward, across):
    """(material the outline leaves past a hole, the least at each depth of the solid or
    None). The pin can tear out along either of the lines that touch the sides of its hole,
    so lines near those, and any feature level with the hole, are looked at too."""
    end = _run_at(region, centre, outward, radius + 0.01)
    if not end:
        return None
    level = (bar.middles - centre) @ across
    level = level[np.abs(level) < 0.95 * radius]
    offsets = np.unique(np.round([0.0, -0.9 * radius, 0.9 * radius, *level], 2))
    starts = centre + offsets[:, None] * across
    spans = np.array([[math.sqrt(radius**2 - y**2), end[1]] for y in offsets])
    found = bar.lengths(starts, outward, spans)
    size = end[1] - radius
    if found is None:
        return size, None
    return size, found[np.argmin(found @ bar.shares)]


def _eye_width(bar: _Bar, region: dict, centre, radius: float, outward, across):
    """(width the outline gives an eye, the same at each depth of the solid or None), each
    the hole and twice the lesser of the two sides beside it.

    The finished solid is looked at through the centre of the hole and through any feature
    level with it. The outline alone is also looked at towards each end of the hole and at
    its corners, for a notch that is not level with the centre.
    """

    def levels(marks):
        found = (marks - centre) @ outward
        return found[np.abs(found) < 0.95 * radius]

    stations = np.unique(np.round([0.0, *levels(bar.middles)], 2))
    # An arc is drawn with many corners, so those close together are looked at once.
    grain = 0.1 * radius
    others = [-0.9 * radius, 0.9 * radius, *(np.round(levels(bar.marks) / grain) * grain)]
    places_ = np.unique(np.round([*stations, *others], 2))
    lines = _runs(region, centre + places_[:, None] * outward, across)
    if not lines:
        return None
    beside = {}  # station -> the outline's length each side of the hole, 0 where none
    for x, runs in zip(places_, lines, strict=True):
        half = math.sqrt(radius**2 - x**2) + 0.01
        beside[x] = [
            next((b - a for a, b in runs if a <= t <= b), 0.0) for t in (-half, half)
        ]  # fmt: skip
    full = beside[0.0]
    if not all(full):
        return None
    size = 2 * radius + 2 * min(min(sides) for sides in beside.values())
    left = _run_at(region, centre, across, -radius - 0.01)
    right = _run_at(region, centre, across, radius + 0.01)
    spans = np.tile([left[0], right[1]], (len(stations), 1))
    found = bar.lengths(centre + stations[:, None] * outward, across, spans, split=True)
    if found is None:
        return size, None
    for i, x in enumerate(stations):
        for side in (0, 1):
            # A round end makes the outline longer away from the centre of the hole, so
            # what is cut there is taken off the side as it is through the centre.
            removed = np.maximum(beside[x][side] - found[side, i], 0)
            found[side, i] = np.clip(full[side] - removed, 0, found[side, i])
    sides = found.reshape(-1, found.shape[-1])  # one row for each side at each station
    lesser = sides[np.argmin(sides @ bar.shares)]
    if size - 2 * radius < 2 * float(lesser @ bar.shares):
        return size, np.full(len(bar.shares), size)
    return size, 2 * radius + 2 * lesser


def _least(bar: _Bar, ends: list, why: str) -> tuple[float, str, str]:
    """(size, source, why) of the smaller of two ends, each (outline size, size by depth)."""
    if any(left is None for _, left in ends):
        return float(min(size for size, _ in ends)), "guess", why + _UNCHECKED
    found = []
    for size, left in ends:
        mean = float(left @ bar.shares)
        if size - mean < 0.02:
            found.append((float(size), "measured", why))
        elif np.ptp(left) < 0.02:
            found.append((round(mean, 2), "measured", why + ", less what is cut from it"))
        else:
            text = why + ", less what is cut from it" + _PART_WAY
            found.append((round(mean, 2), "guess", text))
    return min(found, key=lambda f: f[0])


def clearances(mech: Mechanism, joints: list[str]) -> dict[str, float]:
    """The diametral clearance (m) of those `joints` where the pin and its hole are drawn."""
    out = {}
    for name in joints:
        pairs = _best(_surfaces(mech, mech.joints[name]))
        if len(pairs) == 1 and pairs[0].drawn:
            out[name] = max(0.0, round(pairs[0].bush.d - pairs[0].holder.d, 6))
    return out


def _resting(mech: Mechanism, joint: Joint, walls: dict, holes: list) -> list[tuple]:
    """(parent surface, child surface) that could rest on each other: two round walls, or a
    wall and, where the other side of an imported assembly has none, the face round its hole."""
    out = [(p, c) for p in walls["parent"] for c in walls["child"]]
    axis = _axis(mech, joint)
    for side, other in (("parent", "child"), ("child", "parent")):
        if walls[side]:
            continue
        for hole in (h for h in holes if h.side == side):
            body = mech.bodies[hole.body]
            if body.mesh is None:
                continue
            reach = eyes.reach_round(body, *_in_body(body, axis))
            if reach:
                face = replace(hole, radius=reach)
                out += [(face, w) if side == "parent" else (w, face) for w in walls[other]]
    return out


def thrust_faces(mech: Mechanism, joints: list[str]) -> dict[str, list]:
    """The flat rings by which a part of one side of a joint rests on the other, round
    its axis: {joint: [(way, inside diameter, outside diameter)]}, in m.

    `way` is 1 where the child lies beyond the parent along +z, so that the parent pushes
    it that way. A ring is seen where round walls of the two end level, or nearly.
    """
    out = {}
    for name in joints:
        surfaces = _surfaces(mech, mech.joints[name])
        walls = {
            side: [s for s in surfaces if s.side == side and not s.hole]
            for side in ("parent", "child")
        }
        holes = [s for s in surfaces if s.hole]
        faces = []
        for p, c in _resting(mech, mech.joints[name], walls, holes):
            for way, low, high in (
                *((1, b, a) for _, b in p.spans for a, _ in c.spans),
                *((-1, b, a) for a, _ in p.spans for _, b in c.spans),
            ):
                # low and high are the two faces, in the order they have where way is 1
                gap = way * (high - low)
                if not -0.05 * _MM <= gap <= _FACE_GAP:
                    continue
                inner = [
                    h.radius
                    for h in holes
                    if any(min(abs(low - x), abs(high - x)) <= _FACE_GAP
                           for span in h.spans for x in span)
                ]  # fmt: skip
                r, big = max(inner, default=0.0), min(p.radius, c.radius)
                if big > r:
                    faces.append((way, round(2 * r, 6), round(2 * big, 6)))
        if faces:
            out[name] = sorted(set(faces))
    return out


def tooth_overlap(mech: Mechanism) -> dict[str, tuple[float, float]]:
    """For each gear mesh whose teeth are drawn, the length along the shafts that both
    gears cover with teeth, and the distance between the two sets where that is none."""
    out, seen = {}, {}
    for name, mesh in mech.gears.items():
        joints = [mech.joints.get(mesh.joint_a), mech.joints.get(mesh.joint_b)]
        if None in joints:
            continue
        z = _axis(mech, joints[0]).rot[:, 2]
        if abs(z @ _axis(mech, joints[1]).rot[:, 2]) < 0.9998:  # crossed: not seen this way
            continue
        rows = []
        for side, joint in zip("ab", joints, strict=True):
            part = getattr(mesh, f"part_{side}") or joint.child
            teeth, module = mesh.dims.get(f"teeth_{side}"), mesh.dims.get("module")
            if part not in mech.bodies or teeth is None or module is None:
                break
            # Levels are kept from the world's origin, as in `_Builder.teeth_of`.
            centre = _axis(mech, joint).origin
            centre = centre - z * float(centre @ z)
            radius = teeth.nominal * module.nominal / 2
            key = (part, *np.round([*z, *centre, radius], 6))
            if key not in seen:
                seen[key] = _toothed(mech.bodies[part], centre, z, radius)
            rows.append(seen[key])
        if len(rows) == 2 and all(rows):
            apart = min(max(b0 - a1, a0 - b1) for a0, a1 in rows[0] for b0, b1 in rows[1])
            out[name] = (_shared(*rows), max(apart, 0.0))
    return out


def suggest(mech: Mechanism) -> Draft:
    """The load case as far as the design settles it, and what is left to ask."""
    builder = _Builder(mech)
    builder.drive()
    for name, joint in mech.joints.items():
        if joint.kind in _MOVES:
            builder.joint(name, joint)
    builder.gears()
    builder.links()
    builder.shapes()
    return builder.draft
