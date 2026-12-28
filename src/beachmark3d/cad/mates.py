"""Joints, materials and masses from the file that the SolidWorks macro writes.

The macro (`solidworks/beachmark3d-mates.swb`) has not been run in SolidWorks: what is read
here follows the SolidWorks API help, and every mate axis is checked against the round faces
of the shapes before it is trusted. docs/CHECKS.md gives the format.

A mate stops some motions of one part against another. The motions that all the mates of a
pair leave free say what kind of joint it is; parts that are left none are one group, and the
pairs of groups are looked at again. A mate that is not understood is named, never dropped.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

import numpy as np

from ..api import InputError
from ..model import Mechanism, Origin, Proposal, Value
from . import meshfile

FORMAT = "beachmark3d-mates"
# swMateType_e, and what each mate is called in a sentence. Those above 6 are from the
# API help of recent releases.
TYPES = {
    0: "coincident", 1: "concentric", 2: "perpendicular", 3: "parallel", 4: "tangent",
    5: "distance", 6: "angle", 8: "symmetric", 9: "cam", 10: "gear", 11: "width",
    12: "lock to sketch", 13: "rack and pinion", 15: "path", 16: "lock", 17: "screw",
    18: "linear coupler", 19: "universal joint", 20: "coordinate system", 21: "slot",
    22: "hinge", 23: "slider", 24: "profile centre", 25: "magnetic",
}  # fmt: skip
# swMateEntity2ReferenceType_e
POINT, LINE, CIRCLE, PLANE, CYLINDER = range(5)
_AXIAL = (LINE, CIRCLE, CYLINDER)
# Names of materials in SolidWorks that mean one of ours and nothing else.
MATERIALS = {
    "pla": "PLA", "petg": "PETG", "abs": "ABS", "pom": "POM", "acetal": "POM",
    "aisi 1018": "1018 steel", "1018 steel": "1018 steel",
    "aisi 304": "304 stainless", "304 stainless": "304 stainless",
    "6061-t6": "6061-T6", "6061-t6 (ss)": "6061-T6",
}  # fmt: skip
ON_AXIS = 0.1  # mm
PARALLEL = math.cos(math.radians(0.5))
SAME_VOLUME = 0.01


def read(text: str) -> dict:
    """The mates file as written by the macro, or an InputError that says what is wrong."""
    try:
        data = json.loads(text.lstrip("﻿"))
    except ValueError as error:
        raise InputError(f"the mates file is not JSON: {error}") from error
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise InputError("this is not a mates file written by the BeachMark3D macro")
    if data.get("version") != 1:
        raise InputError("the mates file is of a newer version than this program reads")
    for key in ("components", "mates"):
        if not isinstance(data.get(key), list) or not all(isinstance(x, dict) for x in data[key]):
            raise InputError(f"the mates file has no list of {key}")
    return data


def _numbers(given, n: int) -> np.ndarray | None:
    try:
        out = np.array(given, float)
    except (TypeError, ValueError):
        return None
    return out if out.shape == (n,) and np.isfinite(out).all() else None


def _stem(name: str) -> str:
    """ "sub-1/arm-2" and "sub.arm[1]" are both "arm"."""
    leaf = re.split(r"[/.]", name)[-1]
    return re.sub(r"(-\d+|\[\d+\])$", "", leaf).strip().lower()


@dataclass
class _Body:
    name: str
    origin: np.ndarray  # mm, in the assembly
    rot: np.ndarray
    centre: np.ndarray  # mm, in the assembly
    volume: float  # mm3, 0 where the shape is not whole
    rounds: list  # (point, axis, radius) in the assembly
    spins: tuple | None = None  # (point, axis) of a part that is round all over
    part: str = ""


def _bodies(mech: Mechanism, uses, parts) -> dict[str, _Body]:
    out = {}
    for use in uses:
        if use.name not in mech.bodies or use.part not in parts:
            continue
        part = parts[use.part]
        if not len(part.triangles):
            continue
        volume, com, _ = meshfile.mass_properties(part.points, part.triangles)
        origin, rot = np.asarray(use.frame.origin, float) * 1000, np.asarray(use.frame.rot, float)
        rounds = [(origin + rot @ c.origin, rot @ c.axis, float(c.radius)) for c in part.cylinders]
        whole = part.closed and not part.gaps
        out[use.name] = _Body(
            use.name,
            origin,
            rot,
            origin + rot @ com,
            volume if whole else 0.0,
            rounds,
            _round_about(part, origin, rot),
            use.part,
        )
    return out


def _round_about(part, origin, rot):
    """The axis of a part that looks the same however it is turned about it, as a pin does:
    one of its own round faces holds all of it."""
    for c in part.cylinders:
        if c.hole:
            continue
        off = part.points - c.origin
        out = np.linalg.norm(off - np.outer(off @ c.axis, c.axis), axis=1)
        if out.max() <= c.radius * 1.01 + 0.05 or (
            # or a wider head on the same axis
            any(not d.hole and out.max() <= d.radius * 1.01 + 0.05
                and abs(d.axis @ c.axis) > PARALLEL for d in part.cylinders)
        ):  # fmt: skip
            return origin + rot @ c.origin, rot @ c.axis
    return None


def _match(components: list[dict], bodies: dict[str, _Body]) -> dict[str, str]:
    """{component name: body name}: by name and place, then by name where only one has it."""
    found: dict[str, str] = {}
    free = dict(bodies)

    def known(name):  # what a body may be called: its own name, or its part's
        return {_stem(name), _stem(bodies[name].part)}

    rows = [c for c in components if not c.get("assembly") and not c.get("suppressed")]

    def stem_of(c):
        file = str(c.get("file") or "")
        return {_stem(str(c.get("name", ""))), file.rsplit(".", 1)[0].lower()} - {""}

    for c in rows:
        t = _numbers(c.get("transform"), 16)
        if t is None:
            continue
        rot, origin = t[:9].reshape(3, 3).T, t[9:12] * 1000
        for name, body in free.items():
            if (
                known(name) & stem_of(c)
                and np.linalg.norm(body.origin - origin) < 0.5
                and np.abs(body.rot - rot).max() < 0.01
            ):
                found[str(c.get("name"))] = name
                del free[name]
                break
    for c in rows:
        if str(c.get("name")) in found:
            continue
        same = [n for n in free if known(n) & stem_of(c)]
        others = [x for x in rows if str(x.get("name")) not in found and stem_of(x) & stem_of(c)]
        if len(same) == 1 and len(others) == 1:
            found[str(c.get("name"))] = same[0]
            del free[same[0]]
    return found


# Constraints: each row stops one motion (turn w, slide v); a point p moves by v + w x p.


@dataclass
class _Stop:
    kind: str  # pin, face, parallel, square, point, onto, ball, all; limit and spin stop nothing
    at: np.ndarray | None  # mm
    axis: np.ndarray | None
    mate: str
    pair: tuple  # the two bodies the mate joins
    limit: tuple | None = None  # (distance least, most) mm, on a face
    near: float = 0.0  # the distance now, signed along `axis` from pair[0] to pair[1]


def _unit(v):
    size = np.linalg.norm(v)
    return v / size if size > 1e-9 else None


def _across(z):
    x = _unit(np.cross(np.eye(3)[np.argmin(np.abs(z))], z))
    return x, np.cross(z, x)


def _rows(stop: _Stop, centre: np.ndarray, reach: float) -> list:
    at = None if stop.at is None else (stop.at - centre) / reach
    z = stop.axis

    def slide(d):
        return np.r_[np.cross(at, d), d]

    def turn(d):
        return np.r_[d, 0, 0, 0]

    if stop.kind in ("spin", "limit"):  # a mark, for the words or the travel
        return []
    if stop.kind == "all":
        return list(np.eye(6))
    if stop.kind == "ball":
        return [slide(d) for d in np.eye(3)]
    if stop.kind == "point":
        return [slide(z)]
    if stop.kind == "square":
        return [turn(z)]
    x, y = _across(z)
    if stop.kind == "parallel":
        return [turn(x), turn(y)]
    if stop.kind == "face":
        return [slide(z), turn(x), turn(y)]
    if stop.kind == "onto":
        return [slide(x), slide(y)]
    return [slide(x), slide(y), turn(x), turn(y)]  # pin


def _free(stops: list[_Stop]) -> tuple[str, np.ndarray | None, np.ndarray | None]:
    """(kind, a point on its axis, the axis) of the motion that all of `stops` leave."""
    points = [s.at for s in stops if s.at is not None]
    centre = np.mean(points, axis=0) if points else np.zeros(3)
    reach = max([np.linalg.norm(p - centre) for p in points] + [10.0])
    rows = [r for s in stops for r in _rows(s, centre, reach)]
    _, size, vt = np.linalg.svd(np.array(rows))
    free = vt[np.sum(size > 1e-3) :]
    pins = [s for s in stops if s.kind == "pin"]
    if len(free) == 0:
        first = pins[0] if pins else None
        return "fixed", first and first.at, first and first.axis
    if len(free) == 1:
        w, v = free[0][:3], free[0][3:]
        if np.linalg.norm(w) < 1e-6:
            at = next((s.at for s in stops if s.at is not None), centre)
            return "prismatic", at, _unit(v)
        z = _unit(w)
        if abs(v @ z) > 1e-6:
            return "", None, None
        point = centre + reach * np.cross(w, v) / (w @ w)
        near = pins[0].at if pins else centre
        return "revolute", point + z * ((near - point) @ z), z
    if len(free) == 2 and pins:
        return "cylindrical", pins[0].at, pins[0].axis
    if len(free) == 3 and any(s.kind == "ball" for s in stops):
        return "ball", next(s.at for s in stops if s.kind == "ball"), np.array([0, 0, 1.0])
    return "", None, None


def _stops(mate: dict, ents: list, name: str, pair: tuple) -> list[_Stop] | None:
    """What one mate stops, or None where it is not understood. `ents` are
    (body, kind, point, direction) in the assembly, the first of each side of `pair`."""
    what = TYPES.get(mate.get("type"))

    def stop(kind, at=None, axis=None, **more):
        return _Stop(kind, at, axis, name, pair, **more)

    if what == "lock":
        return [stop("all")]
    a = next((e for e in ents if e[0] == pair[0]), None)
    b = next((e for e in ents if e[0] == pair[1]), None)
    axial = [e for e in ents if e[1] in _AXIAL and e[3] is not None]
    flat = [e for e in ents if e[1] == PLANE and e[3] is not None]
    if what == "hinge":
        if not axial:
            return None
        axis = axial[0]
        face = flat[0] if flat else axis
        return [stop("pin", axis[2], axis[3]), stop("face", face[2], face[3])]
    if a is None or b is None:
        return None
    kinds = sorted((a[1], b[1]))
    both = a[3] is not None and b[3] is not None
    round_pair = a[1] in _AXIAL and b[1] in _AXIAL and both
    if what == "concentric":
        if round_pair:
            return [stop("pin", a[2], a[3])]
        if kinds[0] == POINT:
            return [stop("ball", a[2] if a[1] == POINT else b[2])]
        return None
    if what == "coincident":
        if kinds == [PLANE, PLANE] and both:
            return [stop("face", a[2], a[3])]
        if kinds == [CIRCLE, CIRCLE] and both:  # an edge on an edge: in the hole and on the face
            return [stop("pin", a[2], a[3]), stop("face", a[2], a[3])]
        if kinds == [CIRCLE, PLANE]:
            face = a if a[1] == PLANE else b
            return [stop("face", face[2], face[3])] if face[3] is not None else None
        if round_pair:
            return [stop("pin", a[2], a[3])]
        if kinds == [POINT, POINT]:
            return [stop("ball", a[2])]
        if kinds == [POINT, PLANE]:
            point, face = (a, b) if a[1] == POINT else (b, a)
            return [stop("point", point[2], face[3])] if face[3] is not None else None
        if kinds[0] == POINT:
            point, line = (a, b) if a[1] == POINT else (b, a)
            return [stop("onto", point[2], line[3])] if line[3] is not None else None
        if kinds[1] == PLANE and kinds[0] == LINE and both:
            line, face = (a, b) if a[1] == LINE else (b, a)
            square = _unit(np.cross(face[3], line[3]))
            if square is None:
                return None
            return [stop("point", line[2], face[3]), stop("square", None, square)]
        return None
    if what == "width" and both:
        return [stop("face", a[2], a[3])]
    if not both:
        return None
    if what == "parallel":
        return [stop("parallel", None, a[3])]
    if what == "perpendicular":
        square = _unit(np.cross(a[3], b[3]))
        return None if square is None else [stop("square", None, square)]
    if what in ("distance", "angle"):
        least, most = mate.get("minimum"), mate.get("maximum")
        limited = (
            isinstance(least, int | float) and isinstance(most, int | float) and most - least > 1e-9
        )
        if what == "angle":
            square = _unit(np.cross(a[3], b[3]))
            if limited:
                return []
            return [
                stop("parallel", None, a[3]) if square is None else stop("square", None, square)
            ]
        if kinds != [PLANE, PLANE]:
            return None
        if limited:
            gap = float((b[2] - a[2]) @ a[3])
            return [
                stop("parallel", None, a[3]),
                stop("limit", a[2], a[3], limit=(least * 1000, most * 1000), near=gap),
            ] if least >= 0 else None  # fmt: skip
        return [stop("face", a[2], a[3])]
    return None


def _on_round(body: _Body, at: np.ndarray, axis: np.ndarray) -> bool:
    for point, along, _ in body.rounds:
        off = at - point
        if abs(along @ axis) > PARALLEL and np.linalg.norm(off - (off @ along) * along) <= ON_AXIS:
            return True
    return False


def _entities(data: dict, matched: dict, bodies: dict) -> tuple[list, bool]:
    """Each mate's entities as (body, kind, point mm, direction), and whether the file gave
    them in the axes of the component and not of the assembly: the round faces say which."""
    places = {}
    for c in data["components"]:
        t = _numbers(c.get("transform"), 16)
        if t is not None:
            places[str(c.get("name"))] = (t[:9].reshape(3, 3).T, t[9:12] * 1000)

    def read(local: bool) -> list:
        out = []
        for mate in data["mates"]:
            row = []
            for e in mate.get("entities") or []:
                p = _numbers(e.get("params") if isinstance(e, dict) else None, 8)
                if p is None:
                    continue
                component = str(e.get("component") or "")
                point, way = p[:3] * 1000, _unit(p[3:6])
                if local and component in places:
                    rot, origin = places[component]
                    point = origin + rot @ point
                    way = None if way is None else rot @ way
                body = "" if not component else matched.get(component)
                row.append((body, int(e.get("kind", -1)), point, way))
            out.append(row)
        return out

    def fits(rows) -> int:
        return sum(
            e[0] in bodies and e[1] == CYLINDER and e[3] is not None
            and _on_round(bodies[e[0]], e[2], e[3])
            for row in rows
            for e in row
        )  # fmt: skip

    given, local = read(False), read(True)
    return (local, True) if fits(local) > fits(given) else (given, False)


_SAY = {
    "fixed": "no movement", "revolute": "turning", "prismatic": "sliding",
    "cylindrical": "turning and sliding", "ball": "a ball joint", "": "no one joint",
}  # fmt: skip


class _Mates:
    def __init__(self, mech: Mechanism, data: dict, uses, parts):
        self.mech, self.data = mech, data
        self.bodies = _bodies(mech, uses, parts)
        self.matched = _match(data["components"], self.bodies)
        self.notes: list[str] = []
        self.group = {n: n for n in self.bodies}
        self.out: list[Proposal] = []
        self.gears: list[str] = []
        self.fixed = [
            self.matched[str(c.get("name"))]
            for c in data["components"]
            if c.get("fixed") and str(c.get("name")) in self.matched
        ]

    def note(self, words: str) -> None:
        if words not in self.notes:
            self.notes.append(words)

    def top(self, name: str) -> str:
        while self.group[name] != name:
            name = self.group[name]
        return name

    def merge(self, a: str, b: str) -> None:
        self.group[self.top(b)] = self.top(a)

    def stops(self) -> list[_Stop]:
        rows, _ = _entities(self.data, self.matched, self.bodies)
        out = []
        for mate, ents in zip(self.data["mates"], rows, strict=True):
            name = str(mate.get("name") or "a mate")[:80]
            what = TYPES.get(mate.get("type"), f"mate of type {mate.get('type')}")
            if mate.get("suppressed"):
                self.note(f"{name} is suppressed in SolidWorks and was not used.")
                continue
            if any(e[0] is None for e in ents):
                self.note(f"{name} ({what}) joins a part that was not found in the STEP file.")
                continue
            sides = list(dict.fromkeys(e[0] for e in ents if e[0]))
            if len(sides) == 1 and any(e[0] == "" for e in ents):
                self.note(
                    f"{name} ({what}) holds {sides[0]} to the assembly's own planes or origin: "
                    "not made a joint. Say what stands still."
                )
                continue
            if what == "width" and len(sides) > 2:
                sides = sides[:2]
            if len(sides) != 2:
                self.note(f"{name} ({what}) was not read: it does not join two parts.")
                continue
            if what == "gear":
                ratio = _numbers(mate.get("ratio"), 2)
                turns = f" in the ratio {ratio[0]:g} to {ratio[1]:g}" if ratio is not None else ""
                words = (
                    f"{name}: a gear mate between {sides[0]} and {sides[1]}{turns}. A mate has "
                    "no teeth: add a gear pair in Set up."
                )
                self.gears.append(words)
                self.note(words)
                continue
            found = _stops(mate, ents, name, (sides[0], sides[1]))
            if found is None:
                self.note(
                    f"{name} ({what}) between {sides[0]} and {sides[1]} is not one this program "
                    "reads: say yourself what moves there."
                )
                continue
            if what == "angle" and not found:
                low, high = (math.degrees(mate[k]) for k in ("minimum", "maximum"))
                self.note(
                    f"{name}: an angle limit of {low:.4g} to {high:.4g} degrees between "
                    f"{sides[0]} and {sides[1]}. Set the travel in Set up: which way is turning "
                    "cannot be told from the mate."
                )
                continue
            out += found
        return out

    def rigid_subassemblies(self) -> list[_Stop]:
        out = []
        for c in self.data["components"]:
            if not c.get("assembly") or c.get("suppressed"):
                continue
            top = str(c.get("name"))
            inside = [b for n, b in self.matched.items() if n.startswith(top + "/")]
            if c.get("flexible"):
                self.note(
                    f"{top} is a flexible sub-assembly: the mates inside it are not read, and "
                    "its joints are proposed from the shapes."
                )
                continue
            out += [_Stop("all", None, None, f"sub-assembly {top}", (inside[0], b))
                    for b in inside[1:]]  # fmt: skip
        return out

    def joints(self, stops: list[_Stop]) -> None:
        """Pairs of groups, again and again while one of them turns out to be rigid."""
        while True:
            pairs: dict[frozenset, list[_Stop]] = {}
            for s in stops:
                key = frozenset(map(self.top, s.pair))
                if len(key) == 2:
                    pairs.setdefault(key, []).append(s)
            rigid = next((v for v in pairs.values() if _free(v)[0] == "fixed"), None)
            if rigid is None:
                break
            self.propose(rigid)
            self.merge(*rigid[0].pair)
        if self.seat_pins(stops, pairs):
            return self.joints(stops)
        for found in pairs.values():
            self.propose(found)

    def seat_pins(self, stops: list[_Stop], pairs: dict) -> bool:
        """A round pin can still spin in its mates, and the spin changes nothing: it is taken as
        held in one part. Which one is a matter of fit, which mates do not say and the shapes
        may; without them it is the part whose face it is seated on."""
        for name, body in self.bodies.items():
            if body.spins is None or self.top(name) != name or name in self.fixed:
                continue
            if any(self.top(n) == name for n in self.group if n != name):
                continue
            mine = []  # (the other part, its stops, what they leave)
            for key, v in pairs.items():
                if name not in key:
                    continue
                kind, _, axis = _free(v)
                if kind in ("revolute", "cylindrical") and abs(axis @ body.spins[1]) > PARALLEL:
                    mine.append((next(iter(key - {name})), v, kind))
            held = [
                m for m in mine
                if any(p.kind == "fixed" and {self.top(n) for n in p.parts} == {name, m[0]}
                       for p in self.mech.proposals)
            ]  # fmt: skip
            seated = sorted((m for m in mine if m[2] == "revolute"), key=lambda m: m[0]
                            not in self.fixed)  # fmt: skip
            chosen = (held or seated or [None])[0]
            if chosen is None:
                continue
            _, found, _ = chosen
            _, at, axis = _free(found)
            pair, mate = found[0].pair, found[0].mate
            stops.append(_Stop("square", None, axis, mate, pair))
            if held:  # as the shapes have it, it neither turns nor slides there
                stops.append(_Stop("point", at, axis, mate, pair))
            stops.append(_Stop("spin", None, None, mate, pair))
            return True
        return False

    def propose(self, stops: list[_Stop]) -> None:
        kind, at, axis = _free(stops)
        main = next((s for s in stops if s.kind in ("pin", "all")), stops[0])
        a, b = main.pair
        mates = list(dict.fromkeys(s.mate for s in stops))
        said = " and ".join([", ".join(mates[:-1]), mates[-1]] if len(mates) > 1 else mates)
        trust = "likely"
        why = f"From SolidWorks: {said} leave{'s' if len(mates) == 1 else ''} {_SAY[kind]}."
        if kind == "fixed" and any(s.kind == "spin" for s in stops):
            why = (
                f"From SolidWorks: {said}. A round part that can only spin there is taken as held: "
                "the spin changes nothing. Change it if it is driven through that spin."
            )
        if not kind:
            if all(s.kind == "face" for s in stops):
                self.note(f"{said} only keep {a} and {b} in one plane: not made a joint.")
                return
            trust, why = "ask", f"From SolidWorks: {said}, which leave no one kind of joint."
        limit = None
        limits = [s for s in stops if s.limit]
        if limits and kind == "prismatic" and at is not None:
            s = limits[0]
            along = float(axis @ s.axis)
            now = abs(s.near)
            low, high = s.limit
            # The sign: the travel that makes the distance grow, seen from the holder.
            way = (
                (1 if s.near >= 0 else -1)
                * along
                * (1 if self.top(s.pair[0]) == self.top(a) else -1)
            )
            if abs(abs(along) - 1) < 1e-3 and now > 1e-6 and low - 0.1 <= now <= high + 0.1:
                limit = tuple(sorted(way * (x - now) / 1000 for x in (low, high)))
                why += f" Its limits, {low:g} to {high:g} mm, are taken over."
            else:
                self.note(f"{s.mate}: limits of {low:g} to {high:g} mm were not taken over.")
        elif limits:
            self.note(f"{limits[0].mate}: its limits were not taken over.")
        if kind in ("revolute", "cylindrical") and at is not None:
            bare = [n for n in (a, b) if not _on_round(self.bodies[n], at, axis)]
            if bare:
                trust = "ask"
                why += f" But its axis is on no round face of {' or '.join(bare)}: check it."
        found = Proposal("", [a, b], kind, trust, why, at=None, axis=None)
        if at is not None:
            found.at, found.axis = np.asarray(at, float) / 1000, np.asarray(axis, float)
        if limit:
            found.limit = limit
        self.out.append(found)

    def with_shapes(self) -> None:
        """Set what the mates say beside what the shapes say. Where they differ, ask."""
        shapes = {}
        for p in self.mech.proposals:
            shapes.setdefault(frozenset(p.parts), []).append(p)
        mated = set()
        for found in self.out:
            mated.add(frozenset(found.parts))
            seen = shapes.get(frozenset(found.parts))
            if not seen:
                continue
            other = seen[0]
            found.bearing = other.bearing
            found.holder, found.holders = other.holder, list(other.holders)
            if other.holder:
                found.parts = list(other.parts)
            if found.kind == "revolute" and found.axis is None:
                found.at, found.axis = other.at, other.axis
            if other.kind and found.kind and other.kind != found.kind:
                found.trust = "ask"
                found.why += f" The shapes say {_SAY[other.kind]}: {other.why}"
        tied = {}
        for found in self.out:
            if found.kind == "fixed":
                a, b = (self.tie(tied, n) for n in found.parts)
                tied[b] = a
        for key, found in shapes.items():
            if key in mated:
                continue
            a, b = key
            if a in self.group and b in self.group and self.tie(tied, a) == self.tie(tied, b):
                continue  # the mates already hold the two as one
            for p in found:
                p.trust = "ask"
                p.why = f"No mate joins these in SolidWorks. From the shapes: {p.why}"
                self.out.append(p)

    @staticmethod
    def tie(tied: dict, name: str) -> str:
        while tied.get(name, name) != name:
            name = tied[name]
        return name

    def materials(self) -> dict:
        """Materials and masses onto the bodies. Returns what SolidWorks weighed."""
        weighed = {}
        for c in self.data["components"]:
            name = self.matched.get(str(c.get("name")))
            if name is None:
                continue
            body, shape = self.mech.bodies[name], self.bodies[name]
            given = str(c.get("material") or "").strip()
            ours = MATERIALS.get(given.lower())
            if ours:
                body.material = ours
            elif given:
                self.note(f'{name} is "{given}" in SolidWorks, which is not in the library: '
                          "choose a material.")  # fmt: skip
            mass, volume = c.get("mass"), c.get("volume")
            if not isinstance(mass, int | float) or not isinstance(volume, int | float):
                continue
            if not (0 < mass < math.inf and 0 < volume < math.inf):
                continue
            weighed[name] = {"mass_g": mass * 1000, "volume_mm3": volume * 1e9}
            if not given:
                self.note(f"{name} has no material in SolidWorks: its mass there was not taken.")
            elif shape.volume and abs(volume * 1e9 / shape.volume - 1) > SAME_VOLUME:
                self.note(
                    f"{name}: SolidWorks has {volume * 1e9:.4g} mm3 and the STEP file "
                    f"{shape.volume:.4g} mm3, so its mass was not taken. See Weigh it."
                )
            else:
                body.mass = Value(float(mass), "g", Origin.DESIGN, "SolidWorks mass properties")
        return weighed

    def run(self, file: str) -> None:
        stops = self.stops() + self.rigid_subassemblies()
        self.joints(stops)
        self.with_shapes()
        lost = [
            str(c.get("name"))
            for c in self.data["components"]
            if not c.get("assembly") and not c.get("suppressed")
            and str(c.get("name")) not in self.matched
        ]  # fmt: skip
        if lost:
            self.note(f"Not found in the STEP file: {', '.join(lost[:12])}. Save both again.")
        first: dict[tuple, str] = {}
        for i, p in enumerate(self.out, 1):
            p.id = f"m{i}"
            key = (*(_stem(n) for n in p.parts), p.kind, p.trust)
            p.like = first.setdefault(key, p.id)
        self.mech.proposals = self.out
        weighed = self.materials()
        if self.fixed:
            self.mech.imported["likely_ground"] = self.fixed[0]
        self.mech.imported["mates"] = {
            "file": file,
            "solidworks": str(self.data.get("solidworks") or ""),
            "read": len(self.data["mates"]),
            "parts": len(self.matched),
            "fixed": self.fixed,
            "weighed": weighed,
            "notes": self.notes,
        }


def apply(mech: Mechanism, data: dict, uses, parts, file: str = "") -> None:
    """Put what a mates file says on a design that was just read from its STEP file."""
    try:
        _Mates(mech, data, uses, parts).run(file)
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        raise InputError(f"the mates file is damaged: {error}") from error
