"""Fills in as much of a load case as the design itself settles.

`suggest` reads the cylinders, shape trees and parameters of the parts and returns the
values they give, a note on where each came from, and questions for what is left. A value
the design does not settle is left out, or put in with its note marked "guess".

Lengths are SI inside this module. Shape trees are in mm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .library import Library
from .model import GROUND, Body, Frame, Joint, Mechanism

_MM = 1e-3
_ON_AXIS = 0.1 * _MM
_PARALLEL = math.cos(math.radians(0.5))
_TOUCH = 1.0 * _MM  # spans this far apart still share one pin
_LOOSE = 1.0 * _MM  # most that a hole may be larger than the shaft in it
_SAME_HOLE = 0.5 * _MM
_EQUAL = 0.1 * _MM  # fits this close cannot be told apart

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
    spans: list[tuple[float, float]]  # along the joint axis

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
    """(hole, radius, span) of each cylinder of `body` whose axis is the joint's."""
    z = axis.rot[:, 2]
    for c in getattr(body, "cylinders", None) or []:
        direction = body.placement.rot @ c.axis
        if abs(direction @ z) < _PARALLEL:
            continue
        start = body.placement.origin + body.placement.rot @ c.origin
        ends = [start + t * direction - axis.origin for t in (c.start, c.end)]
        if any(np.linalg.norm(p - (p @ z) * z) > _ON_AXIS for p in ends):
            continue
        yield bool(c.hole), float(c.radius), tuple(sorted(float(p @ z) for p in ends))


def _surfaces(mech: Mechanism, joint: Joint) -> list[_Surface]:
    axis = _axis(mech, joint)
    found: dict[tuple, _Surface] = {}
    for side, root in (("parent", joint.parent), ("child", joint.child)):
        for name in _group(mech, root):
            for hole, radius, span in _on_axis(mech.bodies[name], axis):
                key = (name, hole, round(radius * 1e6))
                empty = _Surface(name, side, hole, radius, [])
                found.setdefault(key, empty).spans.append(span)
    for surface in found.values():
        surface.spans = _merge(surface.spans)
    return list(found.values())


def _overlap(a: _Surface, b: _Surface) -> float:
    return sum(
        max(0.0, min(a1, b1) - max(a0, b0)) for a0, a1 in a.spans for b0, b1 in b.spans
    )  # fmt: skip


def _apart(a: _Surface, b: _Surface) -> float:
    return min(max(b0 - a1, a0 - b1) for a0, a1 in a.spans for b0, b1 in b.spans)


def _supports(holder: _Surface, bush: _Surface, surfaces: list[_Surface], drawn: bool):
    """Lengths of the holder's material just below and just above the bore, or None."""
    near = [
        span
        for s in surfaces
        if s.side == holder.side and not (drawn and (s is holder or s.radius <= holder.radius))
        for span in s.spans
    ]
    below = [s for s in near if s[1] <= bush.low + 1e-6]
    above = [s for s in near if s[0] >= bush.high - 1e-6]
    if not below or not above:
        return None
    first, last = max(below, key=lambda s: s[1]), min(above, key=lambda s: s[0])
    return first[1] - first[0], last[1] - last[0]


def _bore_pair(a: _Surface, b: _Surface, surfaces: list[_Surface]) -> _Pair:
    """Two holes with a separate pin through both: which of them holds it?"""
    if abs(a.d - b.d) > 0.02 * _MM:
        holder, bush = sorted((a, b), key=lambda s: s.d)
    elif _supports(b, a, surfaces, False):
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


# Pins, bearings and slides


class _Builder:
    def __init__(self, mech: Mechanism):
        self.mech = mech
        self.library = Library.load()
        self.draft = Draft()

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

    def pin(self, table, name: str, joint: Joint, pair: _Pair, surfaces) -> None:
        put = self.draft.put
        holder, bush = pair.holder, pair.bush
        d = _mm(pair.d)
        if pair.drawn:
            fit = f"{d} shaft of {holder.body} in a {_mm(bush.d)} hole of {bush.body}"
            put((*table, "type"), "plain_pin", "measured", fit)
            put((*table, "d"), d, "measured", fit)
            put((*table, "length"), _mm(pair.length), "measured", "overlap of the bore and shaft")
            gap = max(0.0, bush.d - holder.d)
            put((*table, "clearance"), _mm(gap), "measured", fit)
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
        sides = _supports(pair.holder, pair.bush, surfaces, pair.drawn)
        if sides:
            why = f"{holder} has material on both sides of the bore"
            self.draft.put((*table, "support"), "double", "measured", why)
            why = f"the thinner of the two supports in {holder}"
            self.draft.put((*table, "side"), _mm(min(sides)), "measured", why)
        else:
            why = f"no material of {holder} is seen on both sides of the bore"
            self.draft.put((*table, "support"), "single", "measured", why)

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

    def slider(self, name: str, joint: Joint) -> None:
        table = ("joint", name)
        why = f"{name} slides"
        self.draft.put((*table, "type"), "slider", "design", why)
        section = self.section(joint)
        if section:
            width, length, square = section
            source = "measured" if square else "guess"
            why = f"the section of {joint.child} along the slide"
            if not square:
                why += "; the wider side is taken as the sliding face"
            self.draft.put((*table, "width"), _mm(width), source, why)
            why = f"length of {joint.child} along the slide"
            self.draft.put((*table, "length"), _mm(length), "measured", why)
        else:
            self.draft.ask(f"joint.{name}.width", f"How wide are the sliding faces at {name}?")
            question = f"How long is the part of {joint.child} that is guided at {name}?"
            self.draft.ask(f"joint.{name}.length", question)
        self.roles(table, name, [("runner", joint.child), ("rail", joint.parent)])

    def section(self, joint: Joint) -> tuple[float, float, bool] | None:
        """(width, length, whether the width is unambiguous) of a plain runner."""
        body = self.mech.bodies.get(joint.child)
        found = body and _extrusion(body)
        if not found:
            return None
        region, height, frame = found
        along = body.placement.rot.T @ _axis(self.mech, joint).rot[:, 2]
        if abs(frame.rot[:, 2] @ along) < _PARALLEL:
            return None
        if region.get("op") == "circle":
            return 2 * region["r"] * _MM, height, True
        points = _outline(region)
        if points is None:
            return None
        size = np.ptp(points, axis=0)
        if not math.isclose(_area(points), size[0] * size[1], rel_tol=0.01):
            return None
        square = math.isclose(size[0], size[1], rel_tol=0.01)
        return float(max(size)) * _MM, height, square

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
            joint = self.gear_joint(name)
            if joint and "gear.teeth" in params and "gear.module" in params:
                teeth, module = params["gear.teeth"].nominal, params["gear.module"].nominal
                toothed.append((name, joint, teeth, module))
        count = 0
        for i, a in enumerate(toothed):
            for b in toothed[i + 1 :]:
                internal = self.meshes(a, b)
                if internal is None:
                    continue
                if internal and a[2] > b[2]:
                    a_, b_ = b, a
                else:
                    a_, b_ = a, b
                count += 1
                self.mesh(self.free_name(count), a_, b_, internal)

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
        # Gears in different planes do not touch; without cylinders this cannot be seen.
        spans = [
            [span for _, _, span in _on_axis(self.mech.bodies[n], first if n == name_a else second)]
            for n in (name_a, name_b)
        ]
        if all(spans):
            flip = 1 if z @ second.rot[:, 2] > 0 else -1
            shift = offset @ z
            moved = [sorted((shift + flip * low, shift + flip * high)) for low, high in spans[1]]
            if not any(min(h, q) > max(low, p) for low, h in spans[0] for p, q in moved):
                return None
        for internal, teeth in ((False, teeth_a + teeth_b), (True, abs(teeth_a - teeth_b))):
            wanted = teeth * module / 2
            if wanted and abs(distance - wanted) <= 0.05 * wanted:
                return internal
        return None

    def free_name(self, count: int) -> str:
        taken = {*self.mech.joints, *self.mech.bodies}
        while (name := "mesh" if count == 1 else f"mesh_{count}") in taken:
            count += 1
        return name

    def mesh(self, name: str, a, b, internal: bool) -> None:
        table = ("gear", name)
        heights = []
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
            extrusion = _extrusion(self.mech.bodies[gear])
            heights.append(extrusion[1] if extrusion else None)
        if internal:
            self.draft.put((*table, "internal"), True, "design", f"{b[0]} is a ring gear")
        if None in heights:
            question = f"How wide are the teeth where {a[0]} and {b[0]} mesh?"
            self.draft.ask(f"gear.{name}.face_width", question)
        else:
            why = "the thinner of the two gear extrusions"
            self.draft.put((*table, "face_width"), _mm(min(heights)), "measured", why)

    # Links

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

    def link(self, name: str, body: Body, joints: list[Joint]) -> None:
        found = _extrusion(body)
        if not found:
            return
        region, thickness, frame = found
        points = _outline(region)
        if points is None:
            return
        centres, radii = [], []
        for joint in joints:
            axis = _axis(self.mech, joint)
            holes = [radius for hole, radius, _ in _on_axis(body, axis) if hole]
            normal = body.placement.rot @ frame.rot[:, 2]
            if not holes or abs(normal @ axis.rot[:, 2]) < _PARALLEL:
                return
            local = (body.placement @ frame).inverse()
            centres.append((local.rot @ axis.origin + local.origin)[:2] / _MM)
            radii.append(min(holes) / _MM)
        bar = _bar(points, *centres)
        if not bar:
            return
        width, ends = bar
        edge = min(end - r for end, r in zip(ends, radii, strict=True))
        table = ("part", name)
        put = self.draft.put
        why = f"{name} is a straight bar with a hole at each end"
        put((*table, "type"), "link", "measured", why)
        put((*table, "from"), joints[0].name, "design", f"a joint of {name}")
        put((*table, "to"), joints[1].name, "design", f"the other joint of {name}")
        put((*table, "width"), _mm(width * _MM), "measured", "width of the outline")
        put((*table, "thickness"), _mm(thickness), "measured", "height of the extrusion")
        if edge > 0 and width > 2 * max(radii):
            why = "the eye is as wide as the bar"
            put((*table, "eye_width"), _mm(width * _MM), "measured", why)
            why = "least material between a hole and the end of the part"
            put((*table, "edge"), _mm(edge * _MM), "measured", why)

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
    return op == "extrude" and node["region"].get("op") == "circle"


def _solid(node: dict, frame: Frame):
    op = node.get("op")
    if op == "extrude" and node.get("scale", 1) == 1 and not node.get("twist"):
        return node["region"], node["height"] * _MM, frame @ _frame(node["frame"])
    if op == "place":
        return _solid(node["of"], frame @ _frame(node["frame"]))
    if op == "union" and len(node["of"]) == 1:
        return _solid(node["of"][0], frame)
    if op == "cut" and all(map(_is_round, node["of"][1:])):
        return _solid(node["of"][0], frame)
    return None


def _extrusion(body: Body):
    """(region, height in m, frame) if the part is one extrusion, holes aside."""
    tree = getattr(getattr(body, "shape", None), "tree", None)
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


def _bar(points: np.ndarray, first: np.ndarray, second: np.ndarray):
    """(width, material past each centre) if the outline is a rectangle or slot on them."""
    span = np.linalg.norm(second - first)
    if span == 0:
        return None
    u = (second - first) / span
    along = (points - first) @ u
    across = (points - first) @ np.array([-u[1], u[0]])
    width, length = np.ptp(across), np.ptp(along)
    if abs(across.max() + across.min()) > 0.2 * width or length < 2 * width:
        return None
    rect, slot = length * width, (length - width) * width + math.pi * width**2 / 4
    if not any(math.isclose(_area(points), a, rel_tol=0.02) for a in (rect, slot)):
        return None
    return float(width), (float(-along.min()), float(along.max() - span))


def suggest(mech: Mechanism) -> Draft:
    """The load case as far as the design settles it, and what is left to ask."""
    builder = _Builder(mech)
    builder.drive()
    for name, joint in mech.joints.items():
        if joint.kind in _MOVES:
            builder.joint(name, joint)
    builder.gears()
    builder.links()
    return builder.draft
