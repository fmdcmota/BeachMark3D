"""The joints that the shapes of an assembly suggest, each with its reason.

A STEP file keeps no mates, so all of this is a proposal and none of it is a fact. Two parts
are in contact where a pin sits in a hole or two flat faces lie on each other. Screws, nuts,
washers, ball bearings and loose pins are dealt with first; then, for each pair of groups
that move together, the motions that no contact forbids say what kind of joint is left.
Lengths are in mm, in the axes of the assembly.
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field

import numpy as np

from ..measure import BEARINGS
from ..model import Proposal

ON_AXIS = 0.1  # mm
PARALLEL = math.cos(math.radians(0.5))
TIGHT, LOOSE = -0.1, 1.0  # mm on the diameter, between a pin and its hole
# A screw may sit in a hole drawn at the tapping drill, or in a wide clearance hole.
THREADED, SCREW_LOOSE = 0.3, 1.5  # share of the shank that the hole may be smaller; mm
ROUND = 0.75  # of a full turn
OVERLAP = 0.5  # mm along the axis
TOUCH = 0.05  # mm between two faces that touch
LEAST_AREA = 0.5  # mm2
APART = 0.04  # mm: plays closer than this do not say which part a pin is held by
NEAR = 1.5  # mm: parts whose boxes are farther apart than this cannot touch
BEARING_FIT = 0.05  # mm

# Names that say a part stands still: they decide between parts that touch as many others.
FRAME_NAMES = re.compile(r"(?<![a-z])(frame|base|housing|chassis|mount|ground|stand)(?![a-z])")
_KINDS = ("screw", "nut", "washer", "dowel", "circlip", "insert")
_WORDS = {
    **{w: "screw" for w in ("screw", "screws", "bolt", "bolts", "shcs", "bhcs", "grubscrew")},
    "nut": "nut",
    "nuts": "nut",
    "nyloc": "nut",
    "washer": "washer",
    "washers": "washer",
    "dowel": "dowel",
    "circlip": "circlip",
    "insert": "insert",
}
# Names that have such a word in them and are no such thing.
_NOT = frozenset(
    "lead leadscrew drive driving trapezoidal acme mount plate bracket holder cover housing "
    "block arm boss support gear wheel pulley motor knob clamp base".split()
)


@dataclass
class _Round:
    at: np.ndarray  # a point of its axis
    axis: np.ndarray
    radius: float
    start: float
    end: float
    hole: bool
    share: float

    @property
    def d(self) -> float:
        return 2 * self.radius

    def ends(self) -> np.ndarray:
        return np.array([self.at + t * self.axis for t in (self.start, self.end)])


@dataclass
class _Flat:
    at: np.ndarray
    normal: np.ndarray
    corners: np.ndarray  # (n, 3, 3)
    low: np.ndarray
    high: np.ndarray


@dataclass
class _Placed:
    name: str
    part: str
    rounds: list
    flats: list
    low: np.ndarray
    high: np.ndarray
    rot: np.ndarray
    origin: np.ndarray
    local: object  # the part as the reader gave it
    fastener: str = ""  # screw, nut, ...
    named: bool = False  # by its name, not only by its shape
    bearing: str = ""
    turned: bool = field(default=False)  # every round face is on one axis


def _placed(use, part) -> _Placed:
    rot, origin = np.asarray(use.frame.rot, float), np.asarray(use.frame.origin, float) * 1000

    def world(p):
        return np.asarray(p, float) @ rot.T + origin

    rounds = [
        _Round(world(r.origin), rot @ r.axis, r.radius, r.start, r.end, bool(r.hole), r.share)
        for r in part.cylinders
    ]
    flats = []
    for f in part.flats:
        corners = world(f.corners)
        if len(corners):
            flats.append(
                _Flat(world(f.origin), rot @ f.normal, corners, corners.min((0, 1)),
                      corners.max((0, 1)))
            )  # fmt: skip
    points = world(part.points)
    found = _Placed(
        use.name, use.part, rounds, flats, points.min(0), points.max(0), rot, origin, part
    )
    found.turned = _one_axis(part.cylinders)
    return found


def _one_axis(rounds) -> bool:
    if not rounds:
        return False
    first = rounds[0]
    for r in rounds[1:]:
        off = np.asarray(r.origin, float) - first.origin
        off -= (off @ first.axis) * np.asarray(first.axis, float)
        if abs(r.axis @ first.axis) < PARALLEL or np.linalg.norm(off) > ON_AXIS:
            return False
    return True


# Screws, nuts, washers and bearings


def by_name(name: str) -> str:
    """ "screw", "nut", "washer", "dowel", "circlip", "insert" or "", as a part's name says."""
    last = re.sub(r"\[\d+\]", "", name.rsplit(".", 1)[-1])
    words = [w.lower() for w in re.split(r"[^A-Za-z]+|(?<=[a-z])(?=[A-Z])", last) if w]
    if _NOT.intersection(words):
        return ""
    said = [_WORDS[w] for w in words if w in _WORDS]
    if said:
        return said[-1]
    if re.search(r"(?i)\b(ISO|DIN)[ _-]?\d{3,5}\b|(?<![a-z])M\d+(\.\d+)?\s*x\s*\d+", last):
        return "screw"
    return ""


def _screw_shaped(p: _Placed) -> bool:
    """A turned part with one wider head at one end of a longer round shank."""
    outer = [r for r in p.rounds if not r.hole and r.share >= ROUND]
    if not p.turned or len(outer) < 2:
        return False
    z, origin = outer[0].axis, outer[0].at
    spans = [(sorted((e - origin) @ z for e in r.ends()), r.d) for r in outer]
    head_span, head = max(spans, key=lambda s: s[1])
    shanks = [s for s in spans if s[1] <= head / 1.3]
    if not shanks:
        return False
    span, d = max(shanks, key=lambda s: s[0][1] - s[0][0])
    long, thick = span[1] - span[0], head_span[1] - head_span[0]
    at_end = head_span[0] >= span[1] - 0.6 * d or head_span[1] <= span[0] + 0.6 * d
    return d <= 20 and at_end and thick <= 1.3 * d and long >= 1.5 * thick


def _bearing_size(members: list[_Placed]) -> str:
    """The ball bearing whose bore, outside and width these parts together have."""
    rounds = [r for p in members for r in p.rounds if r.share >= ROUND]
    outer = [r for r in rounds if not r.hole]
    if not outer:
        return ""
    big = max(outer, key=lambda r: r.radius)
    bores = [r for r in rounds if r.hole]
    if not bores:
        return ""
    bore = min(bores, key=lambda r: r.radius)
    z = big.axis
    for r in (big, bore):
        off = r.at - big.at
        if abs(r.axis @ z) < PARALLEL or np.linalg.norm(off - (off @ z) * z) > ON_AXIS:
            return ""
    along = np.concatenate(
        [(np.asarray(p.local.points) @ p.rot.T + p.origin - big.at) @ z for p in members]
    )
    width = along.max() - along.min()
    for code, (d, outside, wide) in BEARINGS.items():
        if max(abs(bore.d - d), abs(big.d - outside), abs(width - wide)) <= BEARING_FIT:
            return code
    return ""


# Contacts


def _pins(a: _Placed, b: _Placed) -> list[dict]:
    """Pins of one of two parts in holes of the other."""
    out = []
    for p, q in ((a, b), (b, a)):
        for hole in (r for r in p.rounds if r.hole and r.share >= ROUND):
            z, o = hole.axis, hole.at
            for pin in (r for r in q.rounds if not r.hole and r.share >= ROUND):
                play = hole.d - pin.d
                low_play, high_play = TIGHT, LOOSE
                if q.fastener == "screw":
                    low_play, high_play = -THREADED * pin.d, SCREW_LOOSE
                elif p.fastener == "nut":
                    low_play, high_play = -THREADED * pin.d, SCREW_LOOSE
                if not low_play <= play <= high_play or abs(pin.axis @ z) < PARALLEL:
                    continue
                ends = pin.ends() - o
                if max(np.linalg.norm(e - (e @ z) * z) for e in ends) > ON_AXIS:
                    continue
                low, high = sorted(e @ z for e in ends)
                low, high = max(low, hole.start), min(high, hole.end)
                if high - low < OVERLAP:
                    continue
                out.append(
                    {"kind": "pin", "hole": p.name, "shaft": q.name, "d": pin.d, "play": play,
                     "axis": z, "at": o + z * (low + high) / 2, "length": high - low}
                )  # fmt: skip
    return out


def _faces(a: _Placed, b: _Placed) -> list[dict]:
    out = []
    if not a.flats or not b.flats:
        return out
    normals = np.array([f.normal for f in b.flats])
    ats = np.array([f.at for f in b.flats])
    for f in a.flats:
        n = f.normal
        close = (normals @ n <= -PARALLEL) & (np.abs((ats - f.at) @ n) <= TOUCH)
        for i in np.nonzero(close)[0]:
            g = b.flats[i]
            if (np.minimum(f.high, g.high) - np.maximum(f.low, g.low) < -TOUCH).any():
                continue
            at, area = _shared(f.corners, g.corners, n)
            if area > LEAST_AREA:
                out.append(
                    {"kind": "face", "a": a.name, "b": b.name, "axis": n, "at": at, "area": area}
                )
    return out


def _shared(one: np.ndarray, two: np.ndarray, n: np.ndarray):
    """The middle and size of what two flat faces have in common, from a grid of points."""
    x = _unit(np.cross(np.eye(3)[np.argmin(np.abs(n))], n))
    xy = np.column_stack([x, np.cross(n, x)])
    a, b = one @ xy, two @ xy
    low = np.maximum(a.min((0, 1)), b.min((0, 1)))
    high = np.minimum(a.max((0, 1)), b.max((0, 1)))
    if (high - low <= 1e-6).any():
        return None, 0.0
    k = 40
    grid = [np.linspace(p, q, k + 1)[:-1] + (q - p) / k / 2 for p, q in zip(low, high, strict=True)]
    g = np.stack(np.meshgrid(*grid), -1).reshape(-1, 2)
    hit = _within(a, g, low, high)
    hit[hit] = _within(b, g[hit], low, high)
    if not hit.any():
        return None, 0.0
    at = xy @ g[hit].mean(0) + n * (one[0, 0] @ n)
    return at, float(hit.mean() * np.prod(high - low))


def _within(t: np.ndarray, g: np.ndarray, low: np.ndarray, high: np.ndarray) -> np.ndarray:
    """Which points of the plane are in one of the triangles t (n, 3, 2)."""
    t = t[((t.max(1) >= low) & (t.min(1) <= high)).all(axis=1)]
    out = np.zeros(len(g), bool)
    for chunk in range(0, len(t), 100):
        u = t[None, chunk : chunk + 100]
        left = np.flatnonzero(~out)
        if not len(left):
            break
        p = g[left, None]
        sides = []
        for i in range(3):
            a, b = u[:, :, i], u[:, :, (i + 1) % 3]
            sides.append(
                (b[..., 0] - a[..., 0]) * (p[..., 1] - a[..., 1])
                - (b[..., 1] - a[..., 1]) * (p[..., 0] - a[..., 0])
            )
        s = np.stack(sides)
        out[left] = ((s >= 0).all(0) | (s <= 0).all(0)).any(1)
    return out


def _unit(v):
    return v / np.linalg.norm(v)


def _forward(v):
    """The same line, pointing the way of its largest part."""
    v = _unit(v)
    return v if v[np.argmax(np.abs(np.round(v, 6)))] > 0 else -v


def freedom(found: list[dict]) -> tuple[str, np.ndarray | None, np.ndarray | None]:
    """What motion a pair's contacts leave: (kind, a point on its axis, the axis).

    A motion is (turn w, slide v): a point p then moves by v + w x p. A pin in a hole stops
    sliding and tilting across its axis; two faces stop sliding along their normal and
    tilting out of it. The motions that nothing stops are the null space of all of these.
    """
    rows = []
    centre = np.mean([c["at"] for c in found], axis=0)
    reach = max(max(np.linalg.norm(c["at"] - centre) for c in found), 10.0)
    for c in found:
        z, at = c["axis"], (c["at"] - centre) / reach
        x = _unit(np.cross(np.eye(3)[np.argmin(np.abs(z))], z))
        y = np.cross(z, x)
        slides, turns = ((x, y), (x, y)) if c["kind"] == "pin" else ((z,), (x, y))
        rows += [np.r_[np.cross(at, d), d] for d in slides]
        rows += [np.r_[d, 0, 0, 0] for d in turns]
    _, s, vt = np.linalg.svd(np.array(rows))
    free = vt[np.sum(s > 1e-3) :]
    if len(free) == 0:
        return "fixed", None, None
    pins = [c for c in found if c["kind"] == "pin"]
    if len(free) == 1:
        w, v = free[0][:3], free[0][3:]
        if np.linalg.norm(w) < 1e-6:
            return "prismatic", centre, _unit(v)
        z = _unit(w)
        if abs(v @ z) > 1e-6:
            return "unclear", None, None  # it moves only as a screw would
        point = centre + reach * np.cross(w, v) / (w @ w)
        near = pins[0]["at"] if pins else centre
        return "revolute", point + z * ((near - point) @ z), z
    if len(free) == 2 and pins:
        return "cylindrical", pins[0]["at"], pins[0]["axis"]
    return "unclear", None, None


# Proposals


class _Finder:
    def __init__(self, uses, parts):
        self.placed = {u.name: _placed(u, parts[u.part]) for u in uses if u.part in parts}
        self.order = {name: i for i, name in enumerate(self.placed)}
        self.group = {name: name for name in self.placed}
        self.out: list[Proposal] = []
        self.remarks: list[str] = []
        self.done: set[frozenset] = set()  # pairs of parts that have their joint
        self.touch: dict[tuple[str, str], list] = {}

    def classify(self) -> None:
        groups: dict[str, list] = {}
        for p in self.placed.values():
            if "." in p.name:
                groups.setdefault(p.name.rsplit(".", 1)[0], []).append(p)
        for prefix, members in groups.items():
            last = prefix.rsplit(".", 1)[-1].lower()
            if len(members) > 1 and ("bearing" in last or any(c in last for c in BEARINGS)):
                if code := _bearing_size(members):
                    for p in members:
                        p.bearing = code
        for p in self.placed.values():
            if p.bearing:
                continue
            p.fastener = by_name(p.name)
            p.named = bool(p.fastener)
            lower = p.name.lower()
            if not p.fastener and not re.search("spacer|washer", lower):
                p.bearing = _bearing_size([p])
            if not p.fastener and not p.bearing and _screw_shaped(p):
                p.fastener = "screw"

    def contacts(self) -> None:
        boxes = list(self.placed.values())
        for a, b in itertools.combinations(boxes, 2):
            if (a.low > b.high + NEAR).any() or (b.low > a.high + NEAR).any():
                continue
            found = _pins(a, b) + _faces(a, b)
            if found:
                self.touch[a.name, b.name] = found

    # joining

    def join(self, a: str, b: str) -> None:
        old, new = self.group[b], self.group[a]
        for name in self.group:
            if self.group[name] == old:
                self.group[name] = new

    def propose(self, a, b, kind, why, trust, at=None, axis=None, **more) -> None:
        self.out.append(
            Proposal(
                "", [a, b], kind, trust, why, at=None if at is None else at * 1e-3,
                axis=None if axis is None else _forward(axis), **more
            )
        )  # fmt: skip
        self.done.add(frozenset((a, b)))

    def fix(self, holder: str, held: str, why: str, trust: str, pin: dict | None, **more):
        at, axis = (pin["at"], pin["axis"]) if pin else self.middle(holder, held)
        self.propose(holder, held, "fixed", why, trust, at, axis, holder=holder, **more)
        self.join(holder, held)

    def middle(self, a: str, b: str):
        found = self.between(a, b)
        if found:
            return found[0]["at"], found[0]["axis"]
        p, q = self.placed[a], self.placed[b]
        return (p.low + p.high + q.low + q.high) / 4, np.array([0.0, 0.0, 1.0])

    def between(self, a: str, b: str) -> list:
        return self.touch.get((a, b)) or self.touch.get((b, a)) or []

    def pins_of(self, shaft: str) -> list[dict]:
        return [c for cs in self.touch.values() for c in cs
                if c["kind"] == "pin" and c["shaft"] == shaft]  # fmt: skip

    def faces_of(self, name: str) -> list[tuple[str, dict]]:
        """(other part, contact) of each face that lies on a face of `name`."""
        found = [
            (c["b"] if c["a"] == name else c["a"], c)
            for cs in self.touch.values()
            for c in cs
            if c["kind"] == "face" and name in (c["a"], c["b"])
        ]
        return sorted(found, key=lambda f: -f[1]["area"])

    def bearings(self) -> None:
        sets: dict[str, list] = {}
        for p in self.placed.values():
            if p.bearing:
                alone = by_prefix = p.name.rsplit(".", 1)[0]
                last = by_prefix.rsplit(".", 1)[-1].lower()
                grouped = "." in p.name and ("bearing" in last or p.bearing in last)
                sets.setdefault(alone if grouped else p.name, []).append(p)
        for name, members in sets.items():
            code = members[0].bearing
            d, outside, _ = BEARINGS[code]
            inside_ = {p.name for p in members}
            rounds = [(r, p) for p in members for r in p.rounds if r.share >= ROUND]
            outer = max((x for x in rounds if not x[0].hole), key=lambda x: x[0].radius)[1].name
            inner = min((x for x in rounds if x[0].hole), key=lambda x: x[0].radius)[1].name
            seats = [c for p in members for c in self.pins_of(p.name)
                     if c["hole"] not in inside_ and abs(c["d"] - outside) <= 0.1]  # fmt: skip
            shafts = [c for cs in self.touch.values() for c in cs
                      if c["kind"] == "pin" and c["hole"] == inner and c["shaft"] not in inside_
                      and abs(c["d"] - d) <= 0.5]  # fmt: skip
            is_one = f"{name} is a {code} ball bearing by its sizes ({d} x {outside} mm)"
            for p in members:
                if p.name not in (outer, inner):
                    self.fix(
                        outer, p.name, f"{p.name} is part of the bearing {name}.", "likely", None
                    )
            seat = min(seats, key=lambda c: abs(c["play"]), default=None)
            if seat:
                hole = outside + seat["play"]
                why = f"{is_one}, seated in the {hole:.2f} mm hole of {seat['hole']}."
                self.fix(seat["hole"], outer, why, "likely", seat)
            shaft = min(shafts, key=lambda c: abs(c["play"]), default=None)
            if shaft:
                why = (
                    f"{is_one}, with the {shaft['d']:.2f} mm shaft of {shaft['shaft']} in its bore."
                )
                self.propose(shaft["shaft"], inner, "revolute", why, "likely", shaft["at"],
                             shaft["axis"], bearing=code)  # fmt: skip
                if inner != outer:  # the rings turn on each other through the balls
                    self.done.add(frozenset((inner, outer)))
            elif inner != outer:
                self.fix(outer, inner, f"{inner} is part of the bearing {name}.", "likely", None)

    def fasteners(self) -> None:
        for kind in ("screw", "insert", "dowel", "circlip", "nut", "washer"):
            for p in [p for p in self.placed.values() if p.fastener == kind]:
                self.fastener(p)

    def fastener(self, p: _Placed) -> None:
        kind = p.fastener
        said = f"{p.name} is a {kind} by its name"
        if not p.named:  # a headed pin looks the same as a screw
            said = f"{p.name} has a wider head, as a screw or a headed pin does"
        loose = lambda n: not self.placed[n].fastener  # noqa: E731
        pins = self.pins_of(p.name)
        holes = [c for cs in self.touch.values() for c in cs
                 if c["kind"] == "pin" and c["hole"] == p.name]  # fmt: skip
        if kind in ("screw", "dowel", "insert", "circlip"):
            holds = sorted((c for c in pins if loose(c["hole"])), key=lambda c: c["play"])
            if holds:
                first = holds[0]
                others = [
                    c for c in holds[1:] if self.group[c["hole"]] != self.group[first["hole"]]
                ]
                hole = first["d"] + first["play"]
                if first["play"] <= 0.02:
                    why = (f"{said}, and its {first['d']:.2f} mm shank goes into {first['hole']} "
                           f"(hole {hole:.2f} mm, so it is held there).")  # fmt: skip
                else:
                    why = (f"{said}, and its {first['d']:.2f} mm shank is in {first['hole']} with "
                           f"{first['play']:.2f} mm of play.")  # fmt: skip
                trust, more = "likely", {}
                if not p.named and others:
                    if others[0]["play"] - first["play"] < APART:
                        trust = "ask"
                    more["holders"] = list(dict.fromkeys(c["hole"] for c in [first, *others]))
                self.fix(first["hole"], p.name, why, trust, first, **more)
                return
            if kind == "insert" and holes:
                return
        faces = self.faces_of(p.name)
        if kind == "nut":
            on = [c for c in holes if self.placed[c["shaft"]].fastener == "screw"] or holes
            if on:
                first = on[0]
                why = f"{said}, and it sits on the {first['d']:.2f} mm shank of {first['shaft']}."
                self.fix(first["shaft"], p.name, why, "likely", first)
                return
        flat = [(o, c) for o, c in faces if loose(o)] or faces
        if flat:
            other, c = flat[0]
            why = f"{said}, and it lies flat on {other} over {c['area']:.0f} mm2."
            self.fix(other, p.name, why, "likely", holes[0] if holes else None)
        elif holes:
            first = holes[0]
            why = f"{said}, and it sits on the {first['d']:.2f} mm shank of {first['shaft']}."
            self.fix(first["shaft"], p.name, why, "likely", first)

    def loose_pins(self) -> None:
        for p in self.placed.values():
            if p.fastener or p.bearing or not p.turned:
                continue
            holds = sorted(self.pins_of(p.name), key=lambda c: c["play"])
            holds = [c for c in holds if not self.placed[c["hole"]].fastener
                     and not self.placed[c["hole"]].bearing]  # fmt: skip
            if not holds:
                continue
            first = holds[0]
            others = [c for c in holds if self.group[c["hole"]] != self.group[first["hole"]]]
            if not others:
                continue
            second = others[0]
            holders = list(dict.fromkeys(c["hole"] for c in [first, *others]))
            if second["play"] - first["play"] >= APART:
                why = (f"{p.name} is held by {first['hole']}, because its {first['d']:.2f} mm end "
                       f"has {first['play']:.2f} mm of play there and {second['play']:.2f} mm in "
                       f"{second['hole']}.")  # fmt: skip
                trust = "likely"
            else:
                why = (f"The {first['d']:.2f} mm end of {p.name} has {first['play']:.2f} mm of "
                       f"play in {first['hole']} and {second['play']:.2f} mm in {second['hole']}, "
                       "so either could hold it.")  # fmt: skip
                trust = "ask"
            self.fix(first["hole"], p.name, why, trust, first, holders=holders)

    def groups(self) -> None:
        """What the contacts between each two groups that move together leave free."""
        while True:
            pairs: dict[tuple, list] = {}
            for (a, b), cs in self.touch.items():
                if self.group[a] != self.group[b]:
                    key = tuple(sorted((self.group[a], self.group[b]), key=self.order.get))
                    pairs.setdefault(key, []).extend(cs)
            decided = {
                tuple(sorted((self.group[a], self.group[b]), key=self.order.get))
                for a, b in (tuple(d) for d in self.done)
            }
            open_ = []
            for key, cs in pairs.items():
                if key in decided:
                    continue
                found = self.left(cs)
                if found and found[2] == "fixed":
                    a, b, kind, trust, why, at, axis = found
                    self.propose(a, b, kind, why, trust, at, axis)
                    self.join(a, b)
                    break  # the groups have changed: look again
                if found:
                    open_.append(found)
            else:
                for a, b, kind, trust, why, at, axis in open_:
                    self.propose(a, b, kind, why, trust, at, axis)
                return

    def left(self, cs: list):
        """(part, part, kind, trust, why, at, axis) for the contacts of two groups."""
        pins = [c for c in cs if c["kind"] == "pin"]
        faces = [c for c in cs if c["kind"] == "face"]
        if not pins:  # faces that touch hold nothing together by themselves
            return None
        kind, at, axis = freedom(cs)

        # A screw, by its name or by its thread, clamps; a headed pin is a pin.
        def clamping(c):
            p = self.placed[c["shaft"]]
            return p.fastener == "screw" and (p.named or c["play"] < TIGHT)

        # The part that has the pin is named first; a screw is not where the joint is.
        plain = [c for c in pins if not clamping(c)] or pins
        first = plain[0]
        a, b = first["shaft"], first["hole"]
        n = f"{len(pins)} pin{'s' * (len(pins) != 1)} in holes"
        m = f"{len(faces)} pair{'s' * (len(faces) != 1)} of touching faces"
        fit = (f"The {first['d']:.2f} mm pin of {a} sits in a hole of {b} with "
               f"{first['play']:.2f} mm of play")  # fmt: skip
        screws = all(clamping(c) for c in pins)
        if kind == "fixed":
            if faces:
                a, b = faces[0]["a"], faces[0]["b"]
            why = f"{n} and {m} leave {b} no way to move on {a}."
            return a, b, "fixed", "likely", why, first["at"], first["axis"]
        if screws and kind in ("revolute", "cylindrical"):
            if faces:
                a, b = faces[0]["a"], faces[0]["b"]
            why = (f"One {first['d']:.2f} mm screw holds {a} and {b}: done up tight it clamps them "
                   "(fixed), and left loose it is a pivot (revolute).")  # fmt: skip
            return a, b, "", "ask", why, first["at"], first["axis"]
        if kind == "revolute":
            stop = "stops" if len(faces) == 1 else "stop"
            return a, b, kind, "likely", f"{fit}, and {m} {stop} it sliding.", at, axis
        if kind == "cylindrical":
            why = f"{fit}; nothing drawn stops it sliding along the pin."
            return a, b, "revolute", "check", why, at, axis
        if kind == "prismatic":
            why = f"{n} and {m} leave {b} only sliding on {a}."
            return a, b, kind, "likely", why, at, axis
        why = f"{n} and {m} between {a} and {b} do not say what kind of joint this is."
        return a, b, "", "ask", why, first["at"], first["axis"]

    def likely_ground(self) -> str:
        def score(p):
            n = sum(len(cs) for key, cs in self.touch.items() if p.name in key)
            named = bool(FRAME_NAMES.search(p.name.rsplit(".", 1)[-1].lower()))
            return (not p.fastener and not p.bearing, n, named, float(np.prod(p.high - p.low)))

        return max(self.placed.values(), key=score).name if self.placed else ""

    def rest(self, ground: str) -> None:
        """A question for every part that nothing proposed connects to the one that stands
        still, so that a person can say what holds it."""
        while True:
            reached, grew = {ground}, True
            while grew:
                grew = False
                for found in self.out:
                    a, b = found.parts
                    if (a in reached) != (b in reached):
                        reached |= {a, b}
                        grew = True
            loose = [n for n in self.placed if n not in reached]
            if not loose:
                return
            beside = [(c["area"], o, n) for n in loose for o, c in self.faces_of(n) if o in reached]
            if beside:
                area, other, name = max(beside)
                why = (f"{name} and {other} only touch, over {area:.0f} mm2: say whether it is "
                       "held there.")  # fmt: skip
            else:
                name = loose[0]
                near = sorted(reached, key=self.order.get)
                other = min(near, key=lambda o, name=name: self.gap(name, o))
                why = (f"Nothing in the file holds {name}; the nearest part that is held is "
                       f"{other}, {self.gap(name, other):.1f} mm from its box.")  # fmt: skip
            at, axis = self.middle(other, name)
            self.propose(name, other, "", why, "ask", at, axis)

    def gap(self, a: str, b: str) -> float:
        """How far apart the boxes of two parts are."""
        p, q = self.placed[a], self.placed[b]
        return float(np.linalg.norm(np.maximum(0, np.maximum(p.low - q.high, q.low - p.high))))

    def only_touching(self) -> None:
        linked = {frozenset(self.group[n] for n in found.parts) for found in self.out}
        for (a, b), cs in self.touch.items():
            said = frozenset((self.group[a], self.group[b]))
            if (
                len(said) == 2
                and said not in linked
                and not any(c["kind"] == "pin" for c in cs)
                and len(self.remarks) < 20
            ):
                self.remarks.append(f"{a} and {b} only touch: no joint is proposed between them.")

    def run(self) -> tuple[list[Proposal], list[str], str]:
        if not self.placed:
            return [], [], ""
        self.classify()
        self.contacts()
        self.bearings()
        self.fasteners()
        self.loose_pins()
        self.groups()
        ground = self.likely_ground()
        self.rest(ground)
        self.only_touching()
        first: dict[tuple, str] = {}
        for i, found in enumerate(self.out, 1):
            found.id = f"p{i}"
            key = (*(self.placed[n].part for n in found.parts), found.kind, found.trust)
            found.like = first.setdefault(key, found.id)
        return self.out, self.remarks, ground


def find(uses, parts) -> tuple[list[Proposal], list[str], str]:
    """(proposals, remarks, the part that probably stands still) for the uses of an assembly
    and its parts, as the reader gives them."""
    return _Finder(uses, parts).run()


def propose(uses, parts) -> list[Proposal]:
    return find(uses, parts)[0]
