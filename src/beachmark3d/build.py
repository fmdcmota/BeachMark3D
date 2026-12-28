"""A mechanism drawn flat in the app, turned into ordinary Partdown files.

The drawing (a "plan") holds pivots, links, slides, gears and one motor, in millimetres in
the x-y plane. `movement` follows it round; `write` lays the parts out in layers so that none
runs into another, and writes the assembly, one file for each part and a load case. The plan
itself rides in a comment of the assembly, so that the app can open it in the plane again.

    plan = {"points": {name: {"x", "y", "fixed", "bearings"}},
            "links": [{"id", "points": [name, ...]}],
            "slides": [{"id", "point", "on": link id or None, "angle": deg}],
            "gears": [{"id", "point", "teeth", "module"}],
            "drive": {"link" or "gear": id},
            "loads": [{"point", "force": N, "direction": "against" or deg}
                      or {"gear", "moment": N*m}],
            "settings": {see SETTINGS}}
"""

from __future__ import annotations

import json
import math
import re

import numpy as np

from .api import InputError

SETTINGS = {
    "rpm": 30.0,  # shown in the drawing, so it is never a silent guess
    "torque": None,  # N*m of the motor; blank stays blank
    "life": None,  # hours; blank stays blank
    "no_load": False,
    "material": "PLA",
    "pin": 5.0,
    "width": 10.0,
    "thick": 6.0,
}
CLEARANCE = 0.4  # diametral, printed pin in printed bore
_GAP = 0.5  # between two layers
_WALL = 2.5  # round a bore
_MARK = "// built-here: "
_SHAFT = 8.0  # of a shaft in two ball bearings
_BEARING = {"od": 22.0, "width": 7.0, "C": "3.45 kN", "C0": "1.37 kN", "f0": "12"}  # 608
_SPAN = 34.0  # between the middles of the two bearings
_MOST = {"points": 40, "links": 16, "gears": 10, "slides": 8}
_STEP = math.radians(5)


# ------------------------------------------------------------------------------- the plan


def _number(value, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InputError(f"{what} must be a number")
    if not low <= value <= high:
        raise InputError(f"{what} must be from {low:g} to {high:g}")
    return float(value)


def _name(value, what: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{1,8}", value):
        raise InputError(f"{what} needs a name of up to 8 letters and digits")
    return value


def checked(plan) -> dict:
    """The plan with every value looked at and the settings filled in."""
    try:
        return _checked(plan)
    except (TypeError, ValueError, AttributeError, KeyError, IndexError, RecursionError) as error:
        # A number or a list where a table belongs, from a file or a script.
        raise InputError("the drawing is not as expected and cannot be read") from error


def _checked(plan) -> dict:
    if not isinstance(plan, dict):
        raise InputError("there is no drawing")
    for key, most in _MOST.items():
        if len(plan.get(key) or []) > most:
            raise InputError(f"the drawing holds more than {most} {key}")
    points = {}
    for name, p in (plan.get("points") or {}).items():
        _name(name, "a point")
        points[name] = {
            "x": _number(p.get("x"), f"x of point {name}", -2000, 2000),
            "y": _number(p.get("y"), f"y of point {name}", -2000, 2000),
            "fixed": bool(p.get("fixed")),
            "bearings": bool(p.get("bearings")) and bool(p.get("fixed")),
        }

    def point(name, what):
        if name not in points:
            raise InputError(f"{what} names a point that is not there")
        return name

    links, gears, slides, ids = [], [], [], set()

    def ident(kind, value):
        _name(value, f"a {kind}")
        if (kind, value) in ids:
            raise InputError(f"two {kind}s are called {value}")
        ids.add((kind, value))
        return value

    for link in plan.get("links") or []:
        held = [point(n, "a link") for n in link.get("points") or []]
        if len(set(held)) != len(held) or not 2 <= len(held) <= 6:
            raise InputError("a link joins 2 to 6 different points")
        for i, a in enumerate(held):
            for b in held[i + 1 :]:
                if math.dist(_at(points, a), _at(points, b)) < 4:
                    raise InputError(f"points {a} and {b} of one link are closer than 4 mm")
        links.append({"id": ident("link", link.get("id")), "points": held})
    for gear in plan.get("gears") or []:
        where = point(gear.get("point"), "a gear")
        if not points[where]["fixed"]:
            raise InputError("a gear turns on a fixed pivot")
        teeth = _number(gear.get("teeth"), "teeth", 8, 200)
        module = _number(gear.get("module"), "module", 0.5, 10)
        if teeth != int(teeth):
            raise InputError("teeth must be a whole number")
        one = {"id": ident("gear", gear.get("id")), "point": where}
        gears.append(one | {"teeth": int(teeth), "module": module})
    for slide in plan.get("slides") or []:
        where, on = point(slide.get("point"), "a slide"), slide.get("on")
        if points[where]["fixed"]:
            raise InputError(f"point {where} is fixed, so nothing can slide there")
        if on is not None:
            host = next((x for x in links if x["id"] == on), None)
            if host is None or where in host["points"]:
                raise InputError("a slot goes in a link that does not already pass the point")
        angle = _number(slide.get("angle", 0), "the slide's angle", -360, 360)
        slides.append(
            {"id": ident("slide", slide.get("id")), "point": where, "on": on, "angle": angle}
        )
    drive = plan.get("drive") or {}
    if drive:
        kind = "gear" if "gear" in drive else "link"
        found = next((x for x in (gears if kind == "gear" else links) if x["id"] == drive[kind]), 0)
        if not found:
            raise InputError("the motor drives something that is not there")
        if kind == "link" and not any(points[n]["fixed"] for n in found["points"]):
            raise InputError("the motor turns a link about a fixed pivot; this one has none")
        drive = {kind: drive[kind]}
    loads = []
    for load in plan.get("loads") or []:
        if "gear" in load:
            if not any(g["id"] == load["gear"] for g in gears):
                raise InputError("a load names a gear that is not there")
            moment = _number(load.get("moment"), "the torque of a load", 0, 1000)
            loads.append({"gear": load["gear"], "moment": moment})
            continue
        direction = load.get("direction", "against")
        if direction != "against":
            direction = _number(direction, "the direction of a load", -360, 360)
        force = _number(load.get("force"), "the force of a load", 0, 100000)
        where = point(load.get("point"), "a load")
        loads.append({"point": where, "force": force, "direction": direction})
    given = plan.get("settings") or {}
    settings = dict(SETTINGS)
    for key, low, high in (
        ("rpm", 0.1, 3000),
        ("torque", 0.001, 1000),
        ("life", 0.01, 1e6),
        ("pin", 2, 20),
        ("width", 5, 60),
        ("thick", 3, 30),
    ):
        if given.get(key) not in (None, ""):
            settings[key] = _number(given[key], key, low, high)
    settings["no_load"] = bool(given.get("no_load"))
    material = given.get("material", "PLA")
    if material not in ("PLA", "PETG", "ABS", "ASA", "PA12", "POM"):
        raise InputError("choose a material from the list")
    settings["material"] = material
    return {
        "points": points,
        "links": links,
        "gears": gears,
        "slides": slides,
        "drive": drive,
        "loads": loads,
        "settings": settings,
    }


def _at(points: dict, name: str) -> tuple[float, float]:
    return points[name]["x"], points[name]["y"]


# ------------------------------------------------------------------------------ the bodies


class _Body:
    """One rigid thing that moves. `origin` and `angle` are where it is drawn."""

    def __init__(self, name: str, kind: str, origin, angle: float, data: dict):
        self.name, self.kind, self.data = name, kind, data
        self.origin, self.angle = np.array(origin, float), angle
        self.layer = 0

    def local(self, world) -> np.ndarray:
        return _turn(-self.angle) @ (np.asarray(world, float) - self.origin)


def _turn(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s], [s, c]])


class _Machine:
    """The bodies and what ties them, from a checked plan."""

    def __init__(self, plan: dict):
        self.plan = plan
        points = plan["points"]
        self.bodies: list[_Body] = []
        self.links, self.gears, self.blocks = {}, {}, {}
        drive = plan["drive"]
        order = sorted(plan["links"], key=lambda x: x["id"] != drive.get("link"))
        for link in order:
            held = link["points"]
            pivots = [n for n in held if points[n]["fixed"]]
            if pivots and pivots[0] != held[0]:  # a link's own zero is at its pivot
                held = [pivots[0]] + [n for n in held if n != pivots[0]]
                link = link | {"points": held}
            a, b = (np.array(_at(points, n)) for n in held[:2])
            angle = math.atan2(*(b - a)[::-1])
            self.links[link["id"]] = self._add(f"link_{link['id']}", "link", a, angle, link)
        for gear in sorted(plan["gears"], key=lambda g: g["id"] != drive.get("gear")):
            origin = _at(points, gear["point"])
            self.gears[gear["id"]] = self._add(f"gear_{gear['id']}", "gear", origin, 0.0, gear)
        for slide in plan["slides"]:
            host = self.links.get(slide["on"])
            angle = host.angle if host else 0.0
            origin = _at(points, slide["point"])
            body = self._add(f"block_{slide['id']}", "block", origin, angle, slide)
            self.blocks[slide["id"]] = body
        self.meshes = self._meshes()
        self._phase()
        self.driven = None
        if "link" in drive:
            self.driven = self.links[drive["link"]]
        elif "gear" in drive:
            self.driven = self.gears[drive["gear"]]

        # Who meets whom at each point: the first is the one the others turn on.
        self.at: dict[str, list] = {}  # point -> [ground (None) or body, ...]
        for name, p in points.items():
            here = [b for b in self.links.values() if name in b.data["points"]]
            here += [b for b in self.blocks.values() if b.data["point"] == name]
            gears = [b for b in self.gears.values() if b.data["point"] == name]
            here = gears + here
            if not here:
                continue
            self.at[name] = ([None] if p["fixed"] else []) + here

    def _add(self, name, kind, origin, angle, data) -> _Body:
        body = _Body(name, kind, origin, angle, data)
        self.bodies.append(body)
        return body

    def _meshes(self) -> list[tuple[_Body, _Body]]:
        found = []
        gears = list(self.gears.values())
        for i, a in enumerate(gears):
            for b in gears[i + 1 :]:
                m = a.data["module"]
                want = m * (a.data["teeth"] + b.data["teeth"]) / 2
                if b.data["module"] == m and abs(math.dist(a.origin, b.origin) - want) < 0.05:
                    found.append((a, b))
        return found

    def _phase(self) -> None:
        """Turn each gear so that its teeth fall into the gaps of the one that drives it."""
        done: set = set()
        drive = self.plan["drive"].get("gear")
        for start in sorted(self.gears.values(), key=lambda g: g.data["id"] != drive):
            if start in done:
                continue
            done.add(start)
            queue = [start]
            while queue:
                a = queue.pop()
                for pair in self.meshes:
                    if a not in pair:
                        continue
                    b = pair[0] if pair[1] is a else pair[1]
                    if b in done:
                        continue
                    aim = math.atan2(*(b.origin - a.origin)[::-1])
                    part = ((aim - a.angle) * a.data["teeth"] / (2 * math.pi)) % 1
                    b.angle = aim + math.pi - (0.5 - part) * 2 * math.pi / b.data["teeth"]
                    b.angle %= 2 * math.pi / b.data["teeth"]
                    done.add(b)
                    queue.append(b)

    def anchor(self, body, name: str) -> np.ndarray:
        """Where point `name` is in the coordinates of a body (None for the ground)."""
        world = np.array(_at(self.plan["points"], name))
        return world if body is None else body.local(world)

    # ------------------------------------------------------------------------- the motion

    def equations(self):
        """What holds the bodies, as a list of constraints for `_residual`."""
        out = []
        for name, here in self.at.items():
            hub = here[0]
            for other in here[1:]:
                out.append(("pin", hub, self.anchor(hub, name), other, self.anchor(other, name)))
                if hub is not None and hub.kind == "gear" and other.kind == "gear":
                    out.append(("weld", hub, other, other.angle - hub.angle))
            fixed = [b for b in here[1:] if b is not None]
            if hub is None:  # gears and links on one pivot turn each by itself, gears as one
                gears = [b for b in fixed if b.kind == "gear"]
                for other in gears[1:]:
                    out.append(("weld", gears[0], other, other.angle - gears[0].angle))
        for body in self.blocks.values():
            slide = body.data
            host = self.links.get(slide["on"])
            aim = math.radians(slide["angle"]) - body.angle
            anchor = self.anchor(host, slide["point"])
            out.append(("weld", host, body, body.angle - (host.angle if host else 0.0)))
            out.append(("line", host, anchor, np.array([math.cos(aim), math.sin(aim)]), body))
        for a, b in self.meshes:
            out.append(("mesh", a, b, a.data["teeth"] / b.data["teeth"]))
        return out

    def _residual(self, q: np.ndarray, ties: list, turn: float):
        n = len(self.bodies)
        where = {b: i for i, b in enumerate(self.bodies)}
        rows, jac = [], []

        def row():
            jac.append(np.zeros(3 * n))
            return jac[-1]

        def place(body, local):
            if body is None:
                return local, None, None
            i = 3 * where[body]
            r = _turn(q[i + 2])
            return q[i : i + 2] + r @ local, i, r @ np.array([-local[1], local[0]])

        def angle(body):
            return (0.0, None) if body is None else (q[3 * where[body] + 2], 3 * where[body] + 2)

        def plain(value, terms):
            rows.append(value)
            line = row()
            for index, weight in terms:
                if index is not None:
                    line[index] += weight

        for tie in ties:
            if tie[0] == "pin":
                _, a, la, b, lb = tie
                pa, ia, da = place(a, la)
                pb, ib, db = place(b, lb)
                for k in range(2):
                    terms = []
                    if ia is not None:
                        terms += [(ia + k, 1), (ia + 2, da[k])]
                    if ib is not None:
                        terms += [(ib + k, -1), (ib + 2, -db[k])]
                    plain(pa[k] - pb[k], terms)
            elif tie[0] == "weld":
                _, a, b, offset = tie
                (ta, ia), (tb, ib) = angle(a), angle(b)
                plain((tb - ta - offset) * 30, [(ib, 30), (ia, -30)])
            elif tie[0] == "mesh":
                _, a, b, ratio = tie
                (ta, ia), (tb, ib) = angle(a), angle(b)
                value = (tb - b.angle) + ratio * (ta - a.angle)
                plain(value * 30, [(ib, 30), (ia, 30 * ratio)])
            else:  # a block stays on the line through `anchor` of its host
                _, host, anchor, axis, block = tie
                po, ih, do = place(host, anchor)
                pb, ib, _ = place(block, np.zeros(2))
                t, it = angle(host)
                u = _turn(t) @ axis
                normal = np.array([-u[1], u[0]])
                gap = pb - po
                terms = [(ib, normal[0]), (ib + 1, normal[1])]
                if ih is not None:
                    terms += [(ih, -normal[0]), (ih + 1, -normal[1])]
                    terms.append((it, -(u @ gap) - normal @ do))
                plain(normal @ gap, terms)
        if self.driven is not None:
            t, it = angle(self.driven)
            plain((t - self.driven.angle - turn) * 30, [(it, 30)])
        return np.array(rows), np.array(jac)

    def drawn(self) -> np.ndarray:
        return np.array([v for b in self.bodies for v in (*b.origin, b.angle)], float)

    def solve(self, q: np.ndarray, ties: list, turn: float) -> np.ndarray | None:
        for _ in range(12):
            r, j = self._residual(q, ties, turn)
            if not r.size or np.abs(r).max() < 1e-7:
                return q
            step = np.linalg.lstsq(j, -r, rcond=1e-9)[0]
            if not np.isfinite(step).all() or np.abs(step).max() > 500:
                return None
            q = q + step
        return None

    def loose(self) -> list[str]:
        """The bodies that could still move with the motor held."""
        if not self.bodies:
            return []
        _, j = self._residual(self.drawn(), self.equations(), 0.0)
        if not j.size:
            return [b.name for b in self.bodies]
        j = j * np.tile([1.0, 1.0, 30.0], len(self.bodies)) ** -1
        _, s, vt = np.linalg.svd(j)
        rank = int((s > 1e-8 * max(1.0, s[0])).sum())
        free = np.abs(vt[rank:]).max(axis=0) if rank < vt.shape[0] else np.zeros(vt.shape[0])
        return [b.name for i, b in enumerate(self.bodies) if free[3 * i : 3 * i + 3].max() > 1e-6]

    def follow(self, ties: list, to: float) -> tuple[list[tuple[float, np.ndarray]], float]:
        """Poses from the drawn one as the motor turns to `to`, and how far it got."""
        turn, q, speed = 0.0, self.drawn(), None
        poses = [(0.0, q)]
        step = math.copysign(_STEP, to)
        while abs(to - turn) > 1e-9:
            if abs(step) > abs(to - turn):
                step = to - turn
            guess = q if speed is None else q + speed * step
            found = self.solve(guess, ties, turn + step)
            # A jump to the other way of closing a loop is not motion.
            if found is not None and np.abs(found - guess).max() < 6 + 0.1 * abs(step):
                speed = (found - q) / step
                turn, q = turn + step, found
                poses.append((turn, q))
                step = math.copysign(min(_STEP, abs(step) * 2), to)
                continue
            step /= 2
            if abs(step) < math.radians(0.05):
                break
        return poses, turn


class Motion:
    def __init__(self, machine: _Machine):
        self.machine = machine
        self.full = True
        self.low = self.high = 0.0  # radians from the drawn pose, if it cannot go round
        self.poses = [machine.drawn()]
        self.problem = ""
        if not machine.bodies:
            self.problem = "Nothing moves yet: draw a link or a gear."
            return
        if machine.driven is None:
            self.problem = "Choose what the motor turns."
            return
        loose = machine.loose()
        if loose:
            named = ", ".join(_words(n) for n in loose[:4])
            self.problem = f"Not held: {named} could move with the motor standing still."
            return
        ties = machine.equations()
        ahead, high = machine.follow(ties, 2 * math.pi)
        if high < 2 * math.pi - 1e-6:
            back, low = machine.follow(ties, -2 * math.pi)
            self.full = False
            self.low, self.high = low, high
            if high - low < math.radians(1):
                self.problem = "It cannot move: the bars hold each other rigid."
                return
            self.poses = [q for _, q in back[::-1]] + [q for _, q in ahead[1:]]
            return
        self.poses = [q for t, q in ahead if t < 2 * math.pi - 1e-6]
        # Gears come back to where they were only after more turns of the motor.
        turns = 1
        speed = self._ratios()
        while turns < 6 and any(abs(r * turns - round(r * turns)) > 1e-6 for r in speed):
            turns += 1
        if turns > 1:
            q = ahead[-1][1]
            for k in range(72, 72 * turns):
                q = machine.solve(q, ties, k * _STEP)
                if q is None:
                    break
                self.poses.append(q)

    def _ratios(self) -> list[float]:
        machine = self.machine
        ratios = {machine.driven: 1.0}
        for _ in machine.gears:
            for a, b in machine.meshes:
                for one, other in ((a, b), (b, a)):
                    if one in ratios and other not in ratios:
                        ratios[other] = -ratios[one] * one.data["teeth"] / other.data["teeth"]
            for here in machine.at.values():
                same = [x for x in here if x is not None and x.kind == "gear"]
                for one in same:
                    for other in same:
                        if one in ratios:
                            ratios.setdefault(other, ratios[one])
        return list(ratios.values())

    def of(self, body) -> np.ndarray:
        """(poses, 3): where a body is at each pose."""
        i = 3 * self.machine.bodies.index(body)
        return np.array([q[i : i + 3] for q in self.poses])

    def place(self, body, local) -> np.ndarray:
        """(poses, 2): where a place on a body (None for the ground) is at each pose."""
        if body is None:
            return np.tile(local, (len(self.poses), 1))
        q = self.of(body)
        c, s = np.cos(q[:, 2]), np.sin(q[:, 2])
        x, y = local
        return q[:, :2] + np.stack([c * x - s * y, s * x + c * y], axis=1)


def _words(name: str) -> str:
    return name.replace("_", " ")


def grashof(plan: dict) -> str:
    """For a four-bar with the motor on one of its links: what Grashof's rule says."""
    points, links = plan["points"], plan["links"]
    crank = next((x for x in links if x["id"] == plan["drive"].get("link")), None)
    if crank is None:
        return ""
    fixed = {n for n, p in points.items() if p["fixed"]}
    for o2 in (n for n in crank["points"] if n in fixed):
        for a in (n for n in crank["points"] if n != o2):
            for rod in (x for x in links if x is not crank and a in x["points"]):
                for b in (n for n in rod["points"] if n != a and n not in fixed):
                    for rocker in (x for x in links if x not in (crank, rod) and b in x["points"]):
                        for o4 in (n for n in rocker["points"] if n in fixed and n != o2):
                            return _rule(points, o2, a, b, o4)
    return ""


def _rule(points: dict, o2: str, a: str, b: str, o4: str) -> str:
    bars = {
        "the frame": math.dist(_at(points, o2), _at(points, o4)),
        "the crank": math.dist(_at(points, o2), _at(points, a)),
        "the coupler": math.dist(_at(points, a), _at(points, b)),
        "the rocker": math.dist(_at(points, b), _at(points, o4)),
    }
    order = sorted(bars, key=bars.get)
    short, long = bars[order[0]], bars[order[3]]
    ends, others = short + long, bars[order[1]] + bars[order[2]]
    said = f"shortest {short:.1f} + longest {long:.1f} = {ends:.1f} mm"
    rest = f"the other two, {others:.1f} mm"
    if ends > others + 1e-6:
        return (
            f"Grashof: {said}, more than {rest}, so no bar of this four-bar can turn right round."
        )
    if order[0] in ("the crank", "the frame"):
        return f"Grashof: {said}, no more than {rest}, so the crank can turn right round."
    return (
        f"Grashof: {said}, no more than {rest}, but the shortest bar is {order[0]}: "
        "make the crank or the frame the shortest for the crank to turn right round."
    )


def movement(plan) -> dict:
    """What the drawing does, for the plane to show: poses, or why it cannot move."""
    plan = checked(plan)
    machine = _Machine(plan)
    motion = Motion(machine)
    names = [n for n in machine.at]
    frames = []
    step = max(1, len(motion.poses) // 144)
    carriers = {}
    for name in names:
        body = next(b for b in machine.at[name] if b is not None)
        carriers[name] = motion.place(body, machine.anchor(body, name))
    for k in range(0, len(motion.poses), step):
        frames.append(
            {
                "points": {n: [round(float(v), 2) for v in carriers[n][k]] for n in names},
                "gears": {g: round(float(motion.of(b)[k][2]), 4) for g, b in machine.gears.items()},
            }
        )
    said = [grashof(plan)] if plan["drive"] else []
    if motion.problem:
        said.insert(0, motion.problem)
    elif not motion.full:
        a, b = math.degrees(motion.low), math.degrees(motion.high)
        said.insert(0, f"The motor cannot go right round: it swings from {a:.0f} to {b:.0f} deg.")
    return {
        "moves": not motion.problem,
        "full": motion.full,
        "frames": frames,
        "angles": {g: round(b.angle, 4) for g, b in machine.gears.items()},
        "meshes": [[a.data["id"], b.data["id"]] for a, b in machine.meshes],
        "said": [s for s in said if s],
    }


# ------------------------------------------------------------------------ parts in layers


def _point_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab, ap = b - a, p - a
    t = np.clip((ap * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    return np.linalg.norm(ap - t[:, None] * ab, axis=1)


def _apart(a, b, c, d) -> np.ndarray:
    """Distance between segments ab and cd at each pose."""

    def side(o, p, q):
        return (p - o)[:, 0] * (q - o)[:, 1] - (p - o)[:, 1] * (q - o)[:, 0]

    cross = (side(a, b, c) * side(a, b, d) < 0) & (side(c, d, a) * side(c, d, b) < 0)
    near = np.minimum(
        np.minimum(_point_segment(a, c, d), _point_segment(b, c, d)),
        np.minimum(_point_segment(c, a, b), _point_segment(d, a, b)),
    )
    return np.where(cross, 0.0, near)


class _Layout:
    """Which layer each body goes in, and everything that needs to be known to draw it."""

    def __init__(self, motion: Motion):
        machine = self.machine = motion.machine
        self.motion = motion
        plan = machine.plan
        self.settings = plan["settings"]
        self.pin = self.settings["pin"]
        self.thick = self.settings["thick"]
        self.end = max(self.settings["width"] / 2, self.pin / 2 + _WALL)  # radius round a bore
        self.block = (max(self.pin + 5, 10.0), max(2 * self.pin + 6, 16.0))  # width, length
        self.travel: dict[str, tuple[float, float]] = {}  # slide id -> along its line
        for slide in plan["slides"]:
            body = machine.blocks[slide["id"]]
            host = machine.links.get(slide["on"])
            anchor = machine.anchor(host, slide["point"])
            origin = motion.place(host, anchor)
            aim = math.radians(slide["angle"]) - body.angle
            turn = motion.of(host)[:, 2] if host else np.zeros(len(motion.poses))
            axis = np.stack([np.cos(turn + aim), np.sin(turn + aim)], axis=1)
            along = ((motion.of(body)[:, :2] - origin) * axis).sum(1)
            self.travel[slide["id"]] = (float(along.min()), float(along.max()))
        self.shapes = {b: self._outline(b) for b in machine.bodies}
        self.pins = self._pins()

    def guide(self, slide: dict, reach: float) -> tuple[np.ndarray, np.ndarray]:
        """The two ends of the line a block runs on, in its host's coordinates."""
        machine = self.machine
        host = machine.links.get(slide["on"])
        body = machine.blocks[slide["id"]]
        anchor = machine.anchor(host, slide["point"])
        aim = math.radians(slide["angle"]) - body.angle
        axis = np.array([math.cos(aim), math.sin(aim)])
        low, high = self.travel[slide["id"]]
        return anchor + axis * (low - reach), anchor + axis * (high + reach)

    def slot(self) -> float:
        """How far the centre of a block is from the closed end of its slot."""
        return self.block[1] / 2 + 0.5

    def _outline(self, body: _Body) -> list[tuple]:
        """(host or body whose coordinates are used, from, to, radius) capsules in plan view."""
        machine = self.machine
        if body.kind == "gear":
            radius = body.data["module"] * (body.data["teeth"] / 2 + 1)
            return [(body, np.zeros(2), np.zeros(2), radius)]
        if body.kind == "block":
            width, length = self.block
            aim = math.radians(body.data["angle"]) - body.angle
            half = np.array([math.cos(aim), math.sin(aim)]) * (length - width) / 2
            out = [(body, -half, half, width / 2)]
            if body.data["on"] is None:  # the guide on the frame, in the block's layer
                a, b = self.guide(body.data, self.slot())
                out.append((None, a, b, width / 2 + 4))
            return out
        corners = [machine.anchor(body, n) for n in body.data["points"]]
        out = [(body, a, b, self.end) for a, b in _edges(corners)]
        for slide in machine.plan["slides"]:
            if slide["on"] == body.data["id"]:
                a, b = self.guide(slide, self.slot())
                radius = self.block[0] / 2 + 4
                out.append((body, a, b, radius))
                # The slot is joined to the rest of the link, from its nearer end.
                near = min(corners, key=lambda c: min(math.dist(c, a), math.dist(c, b)))
                out.append(
                    (body, near, a if math.dist(near, a) < math.dist(near, b) else b, radius)
                )
        return out

    def _pins(self) -> list[dict]:
        """Every round thing that passes through layers: where it is, and whom it joins."""
        machine, motion = self.machine, self.motion
        pins = []
        for name, here in machine.at.items():
            ground = here[0] is None
            members = [b for b in here if b is not None]
            body = members[0]
            place = motion.place(body, machine.anchor(body, name))
            radius = self.pin / 2
            if machine.plan["points"][name]["bearings"]:
                radius = _SHAFT / 2
            # A pin in a block that runs in a slot goes through that slot.
            through = [
                machine.links[b.data["on"]] for b in members if b.kind == "block" and b.data["on"]
            ]
            pins.append(
                {"at": place, "r": radius, "members": members, "ground": ground, "through": through}
            )
        for slide in machine.plan["slides"]:
            if slide["on"] is None:
                body = machine.blocks[slide["id"]]
                for end in self.guide(slide, self.slot() + 4):
                    place = motion.place(None, end)
                    post = {"at": place, "r": 4.0, "members": [body], "ground": True}
                    pins.append(post | {"through": []})
        return pins

    def arrange(self) -> None:
        """Give every body a layer, or say which pin or part is in the way."""
        machine, motion = self.machine, self.motion
        bodies = machine.bodies
        n = len(bodies)
        placed = {
            b: [(motion.place(h, a), motion.place(h, c), r) for h, a, c, r in self.shapes[b]]
            for b in bodies
        }
        same = {frozenset(pair) for pair in machine.meshes}
        for slide in machine.plan["slides"]:
            if slide["on"] is not None:
                same.add(frozenset((machine.blocks[slide["id"]], machine.links[slide["on"]])))
        joined = set()
        for here in machine.at.values():
            members = [b for b in here if b is not None]
            joined |= {frozenset((a, b)) for a in members for b in members if a is not b}
        differ = np.zeros((n, n), bool)
        for i, a in enumerate(bodies):
            for j, b in enumerate(bodies):
                if i >= j or frozenset((a, b)) in same:
                    continue
                touch = frozenset((a, b)) in joined or any(
                    (_apart(p, q, r, s) < ra + rb + 0.3).any()
                    for p, q, ra in placed[a]
                    for r, s, rb in placed[b]
                )
                differ[i, j] = differ[j, i] = touch
        index = {b: i for i, b in enumerate(bodies)}
        in_way = []  # for each pin: the bodies that cross it
        for pin in self.pins:
            crossed = []
            for b in bodies:
                if b in pin["members"] or b in pin["through"]:
                    continue
                if any(
                    (_point_segment(pin["at"], p, q) < r + pin["r"] + 0.3).any()
                    for p, q, r in placed[b]
                ):
                    crossed.append(index[b])
            in_way.append(([index[b] for b in pin["members"]], pin["ground"], crossed))
        ties = [tuple(index[b] for b in pair) for pair in same]
        order = sorted(range(n), key=lambda i: (bodies[i] is not machine.driven, -differ[i].sum()))
        layer = [None] * n
        budget = [200000]

        def fits(i: int) -> bool:
            for a, b in ties:
                if i in (a, b) and None not in (layer[a], layer[b]) and layer[a] != layer[b]:
                    return False
            if any(differ[i, j] and layer[j] == layer[i] for j in range(n) if j != i):
                return False
            for members, ground, crossed in in_way:
                have = [layer[m] for m in members if layer[m] is not None]
                if not have or not (i in members or i in crossed):
                    continue
                low, high = (-1 if ground else min(have)), max(have)
                if any(layer[c] is not None and low <= layer[c] <= high for c in crossed):
                    return False
            return True

        def search(k: int, height: int) -> bool:
            if k == n:
                return True
            i = order[k]
            for value in range(height):
                budget[0] -= 1
                if budget[0] < 0:
                    return False
                layer[i] = value
                if fits(i) and search(k + 1, height):
                    return True
                layer[i] = None
            return False

        for height in range(1, min(n + 1, 10)):
            budget[0] = 40000
            if search(0, height):
                for body, value in zip(bodies, layer, strict=True):
                    body.layer = value
                return
        for members, ground, crossed in sorted(in_way, key=lambda x: -len(x[2])):
            if crossed and (ground or len(members) > 1):
                who = " and ".join(_words(bodies[m].name) for m in members)
                first = _words(bodies[crossed[0]].name)
                raise InputError(
                    f"The parts cannot be laid in layers: {first} crosses the pin that carries "
                    f"{who}. Move that pivot out of its path, or shorten it."
                )
        raise InputError("The parts cannot be laid in layers without running into each other.")

    def z(self, layer: int) -> float:
        """The lower face of a layer. The frame plate is just below layer 0."""
        return layer * (self.thick + _GAP)


def _edges(corners: list) -> list[tuple]:
    """The bars that make a link through its points: the bar, or the rim of the plate."""
    if len(corners) == 2:
        return [(corners[0], corners[1])]
    pts = sorted({(float(p[0]), float(p[1])) for p in corners})

    def half(seq):
        out = []
        for p in seq:
            while (
                len(out) > 1
                and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])
                <= 1e-6
            ):
                out.pop()
            out.append(p)
        return out[:-1]

    hull = half(pts) + half(pts[::-1])
    if len(hull) < 3:  # all in a line
        return [(np.array(pts[0]), np.array(pts[-1]))]
    return [(np.array(a), np.array(b)) for a, b in zip(hull, hull[1:] + hull[:1], strict=True)]


# --------------------------------------------------------------------------------- files


def _mm(v: float) -> str:
    text = f"{v:.4f}".rstrip("0").rstrip(".")
    return f"{'0' if text in ('-0', '') else text} mm"


def _xy(p) -> str:
    return f"[{_mm(p[0])}, {_mm(p[1])}]"


class _Part:
    def __init__(self, title: str, material: str, color: str):
        self.head = [f'part "{title}" {{', f'  material "{material}"']
        if material != "mild steel":
            self.head.append("  made by print")
        self.head.append(f'  color "{color}"')
        self.lines: list[str] = []
        self.count = 0

    def add(self, z: float, height: float, *shapes: str, less: tuple = ()) -> None:
        """A flat piece from `z` up: the union of `shapes` without `less`."""
        self.count += 1
        k = self.count
        terms = [f"    a{i} = {s}" for i, s in enumerate(shapes)]
        holes = [f"    b{i} = {s}" for i, s in enumerate(less)]
        total = " + ".join(f"a{i}" for i in range(len(shapes)))
        total += "".join(f" - b{i}" for i in range(len(less)))
        self.lines.append(f"  sketch s{k} on xy({_mm(z)}) {{")
        self.lines += terms + holes
        self.lines.append(f"    outline = {total}")
        self.lines += ["  }", f"  e{k} = extrude(s{k}, {_mm(height)})"]

    def frame(self, name: str, p, z: float, axis=(0, 0, 1), x=(1, 0, 0)) -> None:
        def vector(v):
            return "[" + ", ".join(f"{float(c):.9g}" for c in v) + "]"

        self.lines.append(
            f"  frame {name} = place(origin: [{_mm(p[0])}, {_mm(p[1])}, {_mm(z)}], "
            f"z: {vector(axis)}, x: {vector(x)})"
        )

    def text(self) -> str:
        return "\n".join(["partdown 3", *self.head, *self.lines, "}"]) + "\n"


def _circle(p, d: float) -> str:
    return f"circle(d: {_mm(d)}, center: {_xy(p)})"


def _bar(a, b, width: float) -> str:
    if math.dist(a, b) < 0.01:
        return _circle(a, width)
    return f"slot(from: {_xy(a)}, to: {_xy(b)}, width: {_mm(width)})"


_COLOURS = ("#d9763a", "#e3b23c", "#c9ccc6", "#5b87a8", "#a86b5b", "#8a7ca8", "#b9a06a")


def write(plan, name: str = "Mechanism") -> dict:
    """The files of the drawn mechanism: {files, main, said}."""
    plan = checked(plan)
    name = re.sub(r"[^A-Za-z0-9 -]", "", str(name)).strip()[:40] or "Mechanism"
    machine = _Machine(plan)
    motion = Motion(machine)
    if motion.problem:
        raise InputError(motion.problem)
    layout = _Layout(motion)
    layout.arrange()
    files, said = _Writer(layout).write(name)
    if not motion.full:
        a, b = math.degrees(motion.low), math.degrees(motion.high)
        said.append(
            f"The motor cannot go right round, so it is set to swing from {a:.0f} to {b:.0f} deg."
        )
        rule = grashof(plan)
        if rule:
            said.append(rule)
    return {"files": files, "main": "main.asm.txt", "said": said}


class _Writer:
    def __init__(self, layout: _Layout):
        self.layout = layout
        self.machine = layout.machine
        self.motion = layout.motion
        self.plan = layout.machine.plan
        self.settings = layout.settings
        material = self.settings["material"]
        self.parts = {None: _Part("Frame", material, "#56616d")}
        for i, body in enumerate(self.machine.bodies):
            title = _words(body.name).capitalize()
            self.parts[body] = _Part(title, material, _COLOURS[i % len(_COLOURS)])
        self.uses = {None: "base"} | {b: b.name for b in self.machine.bodies}
        self.files: dict[str, str] = {}
        self.joints: list[str] = []
        self.closes: list[str] = []
        self.tables: list[str] = []  # of the load case
        self.shafts: list[str] = []
        self.placed = {None}
        self.names: dict[tuple, str] = {}  # (body, point) -> joint name

    def table(self, head: str, **rows) -> None:
        lines = [f"[{head}]"]
        for key, value in rows.items():
            lines.append(f"{key} = {json.dumps(value)}")
        self.tables.append("\n".join(lines))

    def mid(self, body) -> float:
        return self.layout.z(body.layer) + self.layout.thick / 2

    def angle(self, body) -> float:
        return 0.0 if body is None else body.angle

    def write(self, name: str) -> tuple[dict, list[str]]:
        self._shapes()
        self._pins()
        self._order()
        self._frame()
        uses = ['  use base = part("frame.part")'] + [
            f'  use {b.name} = part("{b.name}.part")' for b in self.machine.bodies
        ]
        uses += [f'  use {s} = part("{s}.part")' for s in self.shafts]
        plan = json.dumps(self.plan, separators=(",", ":"))
        body = [*uses, "", *self.joints, *self.closes]
        self.files["main.asm.txt"] = "\n".join(
            ["partdown 3", f"{_MARK}{plan}", f'assembly "{name}" {{', *body, "}", ""]
        )
        for key, part in self.parts.items():
            stem = "frame" if key is None else key.name
            self.files[f"{stem}.part.txt"] = part.text()
        self.files["loadcase.toml"] = self._loadcase()
        layers = max(b.layer for b in self.machine.bodies) + 1
        said = [f"{len(self.machine.bodies)} moving parts in {layers} layers, on a frame plate."]
        return self.files, said

    # ------------------------------------------------------------------------- the shapes

    def _shapes(self) -> None:
        layout, machine = self.layout, self.machine
        for body in machine.bodies:
            part, z, thick = self.parts[body], layout.z(body.layer), layout.thick
            if body.kind == "link":
                self._link(body, part, z)
            elif body.kind == "gear":
                g = body.data
                part.head.append(f'  param teeth: count = {g["teeth"]} "Teeth"')
                part.add(
                    z,
                    thick,
                    f"gear(teeth, module: {_mm(g['module'])}, pressure_angle: 20 deg)",
                    less=(f"circle(d: {_mm(self._bore(g['point']))})",),
                )
            else:
                width, length = layout.block
                aim = math.radians(body.data["angle"]) - body.angle
                # Round ends, to sit in the round ends of the slot.
                half = np.array([math.cos(aim), math.sin(aim)]) * (length - width) / 2
                outline = _bar(-half, half, width)
                holes = ()
                if machine.at[body.data["point"]][0] is not body:
                    holes = (_circle((0, 0), self._bore(body.data["point"])),)
                part.add(z, thick, outline, less=holes)

    def _bore(self, point: str) -> float:
        if self.plan["points"][point]["bearings"]:
            return _SHAFT
        return self.settings["pin"] + CLEARANCE

    def _link(self, body, part, z: float) -> None:
        layout, machine = self.layout, self.machine
        names = body.data["points"]
        corners = [machine.anchor(body, n) for n in names]
        width = self.settings["width"]
        part.head.append(f'  param width = {_mm(width)} "Width"')
        plain = len(names) == 2 and not any(s["on"] == body.data["id"] for s in self.plan["slides"])
        ends = [_circle(c, 2 * layout.end) for c in corners]
        holes = tuple(
            _circle(c, self._bore(n))
            for c, n in zip(corners, names, strict=True)
            if machine.at[n][0] is not body
        )
        if plain:
            part.head.append(f'  param span = {_mm(corners[1][0])} "Between pin centres"')
            holes = tuple(h.replace(_xy(corners[1]), "[span, 0]") for h in holes)
            ends[1] = ends[1].replace(_xy(corners[1]), "[span, 0]")
            bar = "slot(from: [0, 0], to: [span, 0], width: width)"
            part.add(z, layout.thick, bar, *ends, less=holes)
            return
        shapes = [_bar(a, b, width) for a, b in _edges(corners)]
        if len(corners) > 2:
            rim = [a for a, _ in _edges(corners)]
            if len(rim) > 2:
                shapes.append("polygon([" + ", ".join(_xy(c) for c in rim) + "])")
        slots = []
        for slide in self.plan["slides"]:
            if slide["on"] != body.data["id"]:
                continue
            for host, a, b, radius in layout.shapes[body][-2:]:
                if host is body:
                    shapes.append(_bar(a, b, 2 * radius))
            a, b = layout.guide(slide, layout.slot() - layout.block[0] / 2)
            slots.append(_bar(a, b, layout.block[0] + CLEARANCE))
        part.add(z, layout.thick, *shapes, *ends, less=(*slots, *holes))

    # ----------------------------------------------------------------- pins and frames

    def _pins(self) -> None:
        layout, machine = self.layout, self.machine
        pin, thick = self.settings["pin"], layout.thick
        for name, here in machine.at.items():
            hub = here[0]
            members = [b for b in here if b is not None]
            if self.plan["points"][name]["bearings"]:
                self._shaft(name, members)
                continue
            if hub is None and members[0] is machine.driven:
                # The motor turns this one: its shaft goes back into a bore of the frame.
                body = members[0]
                p = machine.anchor(body, name)
                self.parts[body].add(
                    -_GAP - thick, layout.z(body.layer) + _GAP + 2 * thick, _circle(p, pin)
                )
                holder, others = body, [None, *members[1:]]
            else:
                holder, others = hub, here[1:]
                low = -_GAP if holder is None else layout.z(holder.layer)
                top = max(layout.z(b.layer) for b in members) + thick
                bottom = min([low] + [layout.z(b.layer) for b in members])
                p = machine.anchor(holder, name)
                self.parts[holder].add(bottom, top - bottom, _circle(p, pin))
                if holder is None:
                    under = layout.z(min(b.layer for b in members)) - _GAP
                    if under > 0:
                        self.parts[None].add(-_GAP, under + _GAP, _circle(p, pin + 4))
            gears = [b for b in members if b.kind == "gear"]
            for body in others:
                if body is not None and body in gears[1:]:
                    self._keyed(name, gears[0], body)
                else:
                    self._turns(name, holder, body)

    def _keyed(self, point: str, first, gear) -> None:
        """Gears on one pivot turn as one."""
        frame = f"k_{point}_{gear.layer}"
        for body in (first, gear):
            self.parts[body].frame(frame, self.machine.anchor(body, point), self.mid(gear))
        self.pending.append((f"key_{gear.name}", "fixed", first, frame, gear, frame))
        self.names[(gear, point)] = self.names[(first, point)]

    def _turns(self, point: str, holder, other) -> None:
        """A revolute joint between `holder`, which has the pin, and `other`."""
        layout, machine = self.layout, self.machine
        bush = other if other is not None else holder
        z = -_GAP - layout.thick / 2 if other is None else self.mid(bush)
        frame = f"p_{point}_{'base' if other is None else other.layer}"
        for body in (holder, other):
            part = self.parts[body]
            if not any(line.startswith(f"  frame {frame} ") for line in part.lines):
                part.frame(frame, machine.anchor(body, point), z)
        # Two bodies on one point need the same height there.
        a, b = (holder, other) if other is not None else (None, holder)
        joint = f"pin_{point}" + ("" if (holder, point) not in self.names else f"_{other.name}")
        if machine.driven is not None and None in (holder, other) and machine.driven in (a, b):
            joint = "motor"
        self.names.setdefault((holder, point), joint)
        self.names[(other, point)] = joint
        fixed_to = holder if other is None else holder
        self.table(
            f"joint.{joint}",
            type="plain_pin",
            d=_mm(self.settings["pin"]),
            length=_mm(layout.thick),
            clearance=_mm(CLEARANCE),
            support="single",
            pin_fixed_to="child" if fixed_to is b else "parent",
            pin=self.settings["material"],
            bush=self.settings["material"],
            wear_limit="0.3 mm",
        )
        self.links_between(joint, a, frame, b, frame)

    def links_between(self, joint, a, frame_a, b, frame_b, kind="revolute") -> None:
        self.pending = getattr(self, "pending", [])
        self.pending.append((joint, kind, a, frame_a, b, frame_b))

    def _shaft(self, point: str, members: list) -> None:
        """A steel shaft in two ball bearings, carrying whatever turns at this pivot."""
        layout, machine = self.layout, self.machine
        stem = f"shaft_{point}"
        x, y = _at(self.plan["points"], point)
        back = -_GAP - _BEARING["width"] / 2 - _SPAN
        front = -_GAP - _BEARING["width"] / 2
        top = max(layout.z(b.layer) for b in members) + layout.thick
        bottom = back - _BEARING["width"] / 2
        part = _Part(f"Shaft {point}", "mild steel", "#9aa3ab")
        part.head.append(f'  param d = {_mm(_SHAFT)} "Shaft diameter"')
        part.add(bottom, top - bottom, "circle(d: d)")
        part.frame("a", (0, 0), front)
        part.frame("b", (0, 0), back)
        for body in members:
            part.frame(f"on_{body.name}", (0, 0), self.mid(body))
            self.parts[body].frame("shaft", machine.anchor(body, point), self.mid(body))
        self.files[f"{stem}.part.txt"] = part.text()
        self.shafts.append(stem)
        self.parts[None].frame(f"a_{point}", (x, y), front)
        self.parts[None].frame(f"b_{point}", (x, y), back)
        carried = machine.driven if machine.driven in members else members[0]
        first = "motor" if carried is machine.driven else f"bearing_{point}"
        self.pending = getattr(self, "pending", [])
        self.pending.append((first, "revolute", None, f"a_{point}", stem, "a"))
        self.pending.append((f"far_{point}", "revolute", None, f"b_{point}", stem, "b"))
        for joint in (first, f"far_{point}"):
            self.table(
                f"joint.{joint}",
                type="rolling_bearing",
                element="ball",
                d=_mm(_SHAFT),
                C=_BEARING["C"],
                C0=_BEARING["C0"],
                f0=_BEARING["f0"],
            )
        for body in members:
            key = f"key_{point}_{body.name}"
            self.pending.append((key, "fixed", stem, f"on_{body.name}", body, "shaft"))
            self.names[(body, point)] = first
        self.table(
            f"part.{stem}",
            type="shaft",
            **{"from": first, "to": f"far_{point}"},
            d=_mm(_SHAFT),
            finish="machined",
        )

    # ------------------------------------------------------------- the order of the joints

    def _order(self) -> None:
        """Each part is placed once by a `joint`, from the frame outwards; the rest close."""
        layout, machine = self.layout, self.machine
        slides = []
        for slide in self.plan["slides"]:
            body = machine.blocks[slide["id"]]
            host = machine.links.get(slide["on"])
            joint = f"slide_{slide['id']}"
            aim = math.radians(slide["angle"]) - body.angle
            axis = (math.cos(aim), math.sin(aim), 0)
            side = (-math.sin(aim), math.cos(aim), 0)
            self.parts[host].frame(
                joint, machine.anchor(host, slide["point"]), self.mid(body), axis, side
            )
            self.parts[body].frame(joint, (0, 0), self.mid(body), axis, side)
            slides.append((joint, "prismatic", host, joint, body, joint))
            self.table(
                f"joint.{joint}",
                type="slider",
                width=_mm(layout.thick),
                length=_mm(layout.block[1]),
                clearance=_mm(CLEARANCE),
                runner=self.settings["material"],
                rail=self.settings["material"],
                wear_limit="0.3 mm",
            )
        waiting = sorted(getattr(self, "pending", []), key=lambda j: j[0] != "motor") + slides
        rank = {"fixed": 0, "prismatic": 1, "revolute": 2}
        while waiting:
            ready = [j for j in waiting if j[2] in self.placed or j[4] in self.placed]
            if not ready:
                raise InputError("Some part is not connected to the frame.")
            new = [j for j in ready if not (j[2] in self.placed and j[4] in self.placed)]
            if new:
                new.sort(key=lambda j: (j[0] != "motor", rank[j[1]]))
                joint = new[0]
                waiting.remove(joint)
                self._joint(joint, tree=True)
                self.placed |= {joint[2], joint[4]}
            else:
                for joint in ready:
                    waiting.remove(joint)
                    self._joint(joint, tree=False)

    def _joint(self, entry, tree: bool) -> None:
        name, kind, a, frame_a, b, frame_b = entry
        if tree and a not in self.placed:
            a, frame_a, b, frame_b = b, frame_b, a, frame_a
        use_a = a if isinstance(a, str) else self.uses[a]
        use_b = b if isinstance(b, str) else self.uses[b]
        options = "same_way: true"
        if tree:
            if kind == "prismatic":
                options += ", at: 0 mm"
            elif kind == "revolute":
                turn = self._heading(b) - self._heading(a)
                turn = (turn + math.pi) % (2 * math.pi) - math.pi
                options += f", at: {math.degrees(turn):.7g} deg"
            if name == "motor" or name.startswith("bearing_") or a is None and kind == "revolute":
                options += ", free: true"
        word = "joint" if tree else "close"
        line = f"  {word} {name} = {kind}({use_a}.{frame_a}, {use_b}.{frame_b}, {options})"
        (self.joints if tree else self.closes).append(line)

    def _heading(self, body) -> float:
        return 0.0 if isinstance(body, str) else self.angle(body)

    # ------------------------------------------------------------------------- the frame

    def _frame(self) -> None:
        layout, machine = self.layout, self.machine
        part, thick = self.parts[None], layout.thick
        pin = self.settings["pin"]
        anchors, holes, seats = [], [], []
        for name, p in self.plan["points"].items():
            if not p["fixed"] or name not in machine.at:
                continue
            here = machine.at[name]
            anchors.append((p["x"], p["y"]))
            if p["bearings"]:
                seats.append((p["x"], p["y"]))
            elif len(here) > 1 and here[1] is machine.driven:
                holes.append(_circle((p["x"], p["y"]), pin + CLEARANCE))
        for slide in self.plan["slides"]:
            if slide["on"] is not None:
                continue
            a, b = layout.guide(slide, layout.slot() + 4)
            body = machine.blocks[slide["id"]]
            top = layout.z(body.layer) + thick
            width = layout.block[0]
            for end in (a, b):
                anchors.append((float(end[0]), float(end[1])))
                part.add(-_GAP, top + _GAP, _circle(end, 8))
            inner = layout.guide(slide, layout.slot() - width / 2)
            part.add(
                layout.z(body.layer),
                thick,
                _bar(a, b, width + 8),
                less=(_bar(*inner, width + CLEARANCE),),
            )
        if not anchors:
            raise InputError("Nothing is fixed: make at least one pivot a fixed one.")
        order = sorted(anchors)
        webs = [_bar(a, b, 12.0) for a, b in zip(order, order[1:], strict=False)]
        feet = [_circle(a, 16.0) for a in anchors]
        seat_holes = [_circle(s, _BEARING["od"]) for s in seats]
        rings = [_circle(s, _BEARING["od"] + 8) for s in seats]
        part.add(-_GAP - thick, thick, *webs, *feet, *rings, less=(*holes, *seat_holes))
        if seats:  # the second bearings, in a plate held off the first by two posts
            z = -_GAP - _BEARING["width"] / 2 - _SPAN - _BEARING["width"] / 2
            xs, ys = [p[0] for p in anchors], [p[1] for p in anchors]
            low = min(ys) - _BEARING["od"]
            posts = [(min(xs), low), (max(xs) + 1, low)]
            ties = [_bar(s, posts[0], 10) for s in seats] + [_bar(posts[0], posts[1], 10)]
            ties += [_bar(posts[1], s, 10) for s in seats]
            bearing = _BEARING["width"]
            part.add(z, bearing, *rings, *ties, less=tuple(seat_holes))
            part.add(-_GAP - bearing, bearing, *rings, less=tuple(seat_holes))
            for post in posts:
                part.add(z, -_GAP - thick - z, _circle(post, 8))
            part.add(
                -_GAP - thick,
                thick,
                *[_bar(posts[i], seats[0], 10) for i in (0, 1)],
                less=tuple(seat_holes),
            )
        for stem_frame in ():
            del stem_frame

    # ---------------------------------------------------------------------- the load case

    def _loadcase(self) -> str:
        machine, motion, settings = self.machine, self.motion, self.settings
        out = ["# Written from the drawing. A blank there is left out here.", ""]
        drive = {"joint": "motor"}
        if motion.full:
            drive["speed"] = f"{settings['rpm']:g} rpm"
        else:
            span = motion.high - motion.low
            low, high = math.degrees(motion.low) + 0.5, math.degrees(motion.high) - 0.5
            drive["sweep"] = [f"{low:.2f} deg", f"{high:.2f} deg"]
            drive["stroke_time"] = f"{span / (settings['rpm'] * 2 * math.pi / 60):.4g} s"
        if settings["torque"]:
            drive["motor_torque"] = f"{settings['torque']:g} N*m"
        rows = [f"{k} = {json.dumps(v)}" for k, v in drive.items()]
        out += ["[drive]", *rows, ""]
        if settings["life"]:
            out += ["[duty]", f'life = "{settings["life"]:g} h"', ""]
        if settings["no_load"] and not self.plan["loads"]:
            out = ["no_external_load = true", "", *out]
        for i, load in enumerate(self.plan["loads"], 1):
            if "gear" in load:
                body = machine.gears[load["gear"]]
                point = body.data["point"]
                size = f'moment = "{load["moment"]:g} N*m"'
                direction = '"against_motion"'
            else:
                point = load["point"]
                if point not in machine.at or machine.at[point][0] is None:
                    raise InputError(f"A load at point {point} needs a moving part there.")
                body = machine.at[point][-1]
                size = f'force = "{load["force"]:g} N"'
                if load["direction"] == "against":
                    direction = '"against_motion"'
                else:
                    a = math.radians(load["direction"])
                    direction = f"[{math.cos(a):.6f}, {math.sin(a):.6f}, 0]"
            frame = f"load_{i}"
            self.parts[body].frame(frame, machine.anchor(body, point), self.mid(body))
            stem = f"{body.name}.part.txt"
            self.files[stem] = self.parts[body].text()
            out += [
                "[[load]]",
                f'name = "load {i}"',
                f'body = "{body.name}"',
                f'at = "{frame}"',
                size,
                f"direction = {direction}",
                "",
            ]
        for i, (a, b) in enumerate(machine.meshes, 1):
            small, big = sorted((a, b), key=lambda g: g.data["teeth"])
            self.table(
                f"gear.mesh_{i}",
                joint_a=self.names[(small, small.data["point"])],
                joint_b=self.names[(big, big.data["point"])],
                face_width=_mm(self.layout.thick),
                part_a=small.name,
                part_b=big.name,
                a=settings["material"],
                b=settings["material"],
            )
        for body in machine.links.values():
            names = body.data["points"]
            if len(names) != 2 or any(s["on"] == body.data["id"] for s in self.plan["slides"]):
                continue
            ends = [self.names.get((body, n)) for n in names]
            if None in ends or ends[0] == ends[1]:
                continue
            self.table(
                f"part.{body.name}",
                type="link",
                **{"from": ends[0], "to": ends[1]},
                width=f"={body.name}.width",
                thickness=_mm(self.layout.thick),
                layers="z",
            )
        return "\n".join(out) + "\n" + "\n\n".join(self.tables) + "\n"


def reopen(text: str) -> dict:
    """The plan that an assembly written here carries."""
    for line in text.splitlines():
        if line.startswith(_MARK):
            try:
                return checked(json.loads(line[len(_MARK) :]))
            except (ValueError, TypeError, AttributeError, RecursionError) as error:
                raise InputError("the drawing kept in this assembly cannot be read") from error
    raise InputError("this assembly was not drawn here")


# -------------------------------------------------------------------------------- starters


def _meet(a, ra: float, b, rb: float) -> list[float]:
    """Where two circles cross, to the left of the way from a to b."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    d = math.hypot(dx, dy)
    x = (ra * ra - rb * rb + d * d) / (2 * d)
    y = math.sqrt(ra * ra - x * x)
    return [ax + (x * dx - y * dy) / d, ay + (x * dy + y * dx) / d]


def _plan(points: dict, links=(), slides=(), gears=(), drive=None, loads=(), **settings) -> dict:
    return {
        "points": {
            n: {"x": round(x, 4), "y": round(y, 4), "fixed": bool(f), "bearings": False}
            for n, (x, y, f) in points.items()
        },
        "links": [{"id": str(i), "points": p.split()} for i, p in enumerate(links, 1)],
        "slides": list(slides),
        "gears": list(gears),
        "drive": drive or {"link": "1"},
        "loads": list(loads),
        "settings": {"rpm": 30, "torque": 0.5, "life": 50, **settings},
    }


def _slide(ident: str, point: str, angle: float = 0, on: str | None = None) -> dict:
    return {"id": ident, "point": point, "on": on, "angle": angle}


def _pull(point: str, force: float, direction="against") -> dict:
    return {"point": point, "force": force, "direction": direction}


def starters() -> dict[str, tuple[str, str, dict]]:
    """id -> (title, one line, plan). Each moves, is free of clashes and can be tested."""
    a = (10.0, 17.3205)
    b = _meet(a, 55, (60, 0), 42)
    four = _plan(
        {"A": (0, 0, 1), "B": (*a, 0), "C": (*b, 0), "D": (60, 0, 1)},
        links=("A B", "B C", "D C"),
        loads=(_pull("C", 5),),
    )
    a = (0.0, 15.0)
    slider = _plan(
        {"A": (0, 0, 1), "B": (*a, 0), "C": (math.sqrt(50**2 - 15**2), 0, 0)},
        links=("A B", "B C"),
        slides=(_slide("1", "C"),),
        loads=(_pull("C", 6),),
        torque=1.0,
    )
    # Two arms 90 long crossing at their middles; a crank and rod push one foot along.
    a = (-40.0, 15.0)
    foot = a[0] + math.sqrt(70**2 - a[1] ** 2)
    base = foot + 55.0
    mid = ((foot + base) / 2, math.sqrt(45**2 - ((base - foot) / 2) ** 2))
    top_a = (2 * mid[0] - base, 2 * mid[1])
    top_b = (2 * mid[0] - foot, 2 * mid[1])
    scissor = _plan(
        {
            "A": (-40, 0, 1),
            "B": (-40 + 0, 15, 0),
            "C": (foot, 0, 0),
            "D": (base, 0, 1),
            "E": (*mid, 0),
            "F": (*top_a, 0),
            "G": (*top_b, 0),
        },
        links=("A B", "B C", "D E F", "C E G"),
        slides=(_slide("1", "C"),),
        loads=(_pull("F", 3, 270), _pull("G", 3, 270)),
    )
    module = 1.5
    one = module * (14 + 42) / 2
    gears = _plan(
        {"A": (0, 0, 1), "B": (one, 0, 1), "C": (one, one, 1)},
        gears=(
            {"id": "1", "point": "A", "teeth": 14, "module": module},
            {"id": "2", "point": "B", "teeth": 42, "module": module},
            {"id": "3", "point": "B", "teeth": 14, "module": module},
            {"id": "4", "point": "C", "teeth": 42, "module": module},
        ),
        drive={"gear": "1"},
        loads=({"gear": "4", "moment": 0.3},),
        rpm=90,
        torque=0.2,
    )
    # Crank 12, lever pivot 50 below it: the lever swings asin(12 / 50) to each side.
    pin = (12 * math.cos(math.radians(30)), 12 * math.sin(math.radians(30)))
    reach = math.atan2(pin[1] + 50, pin[0])
    back = _plan(
        {
            "A": (0, 0, 1),
            "B": (*pin, 0),
            "C": (0, -50, 1),
            "D": (85 * math.cos(reach), 85 * math.sin(reach) - 50, 0),
        },
        links=("A B", "C D"),
        slides=(_slide("1", "B", math.degrees(reach), "2"),),
        loads=(_pull("D", 1),),
        torque=1.0,
    )
    a = (0.0, 15.0)
    c = _meet(a, 37.5, (30, 0), 37.5)
    toe = (2 * c[0] - a[0], 2 * c[1] - a[1])
    leg = _plan(
        {"A": (0, 0, 1), "B": (*a, 0), "C": (*c, 0), "D": (30, 0, 1), "E": (*toe, 0)},
        links=("A B", "B C E", "D C"),
        loads=(_pull("E", 4, 270),),
    )
    return {
        "four_bar": ("Four-bar", "A crank swings a rocker through a coupler.", four),
        "slider_crank": ("Slider-crank", "A crank and rod push a block to and fro.", slider),
        "scissor": ("Scissor", "A crank and rod open and close two crossed arms.", scissor),
        "gear_train": ("Gear train", "Two stages of 3 to 1 on three shafts.", gears),
        "quick_return": (
            "Quick return",
            "A slotted lever that comes back faster than it goes.",
            back,
        ),
        "walking_leg": ("Walking leg", "A coupler point draws a long, flat step.", leg),
    }


# ------------------------------------------------------------------------ what the app asks


def web_motion(payload: dict) -> dict:
    return movement(payload.get("plan"))


def web_write(payload: dict) -> dict:
    return write(payload.get("plan"), payload.get("name") or "Mechanism")


def web_starters(payload: dict) -> dict:
    return {
        "starters": [
            {"id": key, "title": title, "blurb": blurb, "plan": checked(plan)}
            for key, (title, blurb, plan) in starters().items()
        ]
    }


def web_reopen(payload: dict) -> dict:
    return {"plan": reopen(str(payload.get("text") or ""))}
