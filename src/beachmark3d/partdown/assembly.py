"""One .asm file, and the nested ones it uses, turned into bodies and joints."""

from __future__ import annotations

import math
import sys
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from ..model import GROUND, Body, Frame, Gap, Joint, Mechanism
from ..units import (
    ANGLE,
    DENSITY,
    FORCE,
    LENGTH,
    MASS,
    NONE,
    POWER,
    SPEED,
    SPIN,
    STRESS,
    TEMPERATURE,
    TIME,
    TORQUE,
    Quantity,
    UnitError,
)
from ..units import parse as parse_quantity
from .expressions import Leftover, Parser, evaluate, make_frame, si
from .part import (
    FACES,
    MOST_PARTS,
    Budget,
    Missing,
    Part,
    face_frame,
    limits,
    once,
    part_file,
    read_part,
    unknown_param,
)
from .shape import part_shape
from .tokens import PartdownError, Refused, follow, load, tokens

_JOINTS = ("fixed", "revolute", "prismatic", "cylindrical")
_CLOSURES = ("fixed", "revolute", "prismatic", "pin_slot", "rides", "ball")
_MIRRORS = {"yz": 0, "xz": 1, "xy": 2}
_LIMIT = 1000  # frames from one spin, so that a bad count cannot exhaust memory


class ParamError(PartdownError):
    """A change to a design parameter that cannot be made."""

    def __init__(self, message: str):
        Exception.__init__(self, message)
        self.message = message


@dataclass
class Scope:
    """The names one assembly file can refer to."""

    prefix: str = ""
    env: dict = field(default_factory=dict)
    uses: dict[str, list[str]] = field(default_factory=dict)  # alias -> body names
    nested: dict[str, Scope] = field(default_factory=dict)
    frames: dict[str, list[Frame]] = field(default_factory=dict)  # world frames


class Reader:
    def __init__(self, mech: Mechanism, params: dict | None = None, shapes: bool = False):
        self.mech = mech
        self.parts: dict[str, Part] = {}  # by body name
        self.params = params or {}  # use name -> {parameter: text or Quantity}
        self.shapes = shapes
        self.changed: set[str] = set()  # use names whose parameters were changed
        self.chain: tuple[Path, ...] = ()  # the assembly files being read
        self.budget = Budget()

    def gap(self, where: str, reason: str, effect: str, source: str) -> None:
        self.mech.gaps.append(Gap(where, reason, effect, source))

    def assembly(self, path: Path, statements: list, scope: Scope, overrides: dict, depth: int):
        above = self.chain
        self.chain = follow(above, path)
        taken: dict = {}
        for line, text in statements:
            source = f"{path.name}:{line}"
            toks = tokens(text)
            if not toks:
                continue
            word = toks[0][1]
            if word in ("pose", "check", "color", "colour"):
                continue
            if word not in ("param", "let", "use", "frame", "joint", "close", "fit"):
                self.gap(word, "this statement is not supported", "it was skipped", source)
                continue
            try:
                name, node, parser = self.parse(toks)
            except (ValueError, IndexError) as error:
                raise PartdownError(str(error), path.name, line) from error
            if word in ("use", "frame", "joint", "close"):
                once(taken, name, word, path.name, line)
            try:
                if word == "param":
                    value, _ = overrides.get(name, (None, None))
                    if value is None:
                        parser.param_tail()
                        value = evaluate(node, scope.env)
                    scope.env[name] = value
                elif word == "let":
                    if not (node[0] == "call" and node[1] == ("name", "formula")):
                        parser.done()
                        scope.env[name] = evaluate(node, scope.env)
                elif word == "use":
                    self.use(path.parent, scope, name, node, source, depth)
                elif word == "frame":
                    scope.frames[name] = self.world_frames(node, scope.env)
                else:
                    self.relation(word, scope, name, node, source)
            except PartdownError:
                raise
            except Exception as error:  # one unreadable thing must not stop the import
                reason, effect = str(error), f"'{word}' was not used"
                if isinstance(error, Leftover):
                    reason = f"cannot read '{' '.join(text.split())}': {error}"
                if word in ("param", "let"):
                    scope.env.pop(name, None)
                    effect += f"; '{name}' and what depends on it is unknown"
                self.gap(scope.prefix + name, reason, effect, source)
        self.chain = above

    @staticmethod
    def parse(toks: list) -> tuple[str, tuple, Parser]:
        """`word name [: type] = expression`. The end of a `param` or `let` is checked
        by the caller, so that one bad value does not stop the whole import."""
        p = Parser(toks, 1)
        name = p.take()[1]
        if p.peek() == ":":
            p.take()
            p.take()
        p.take("=")
        node = p.expr()
        if toks[0][1] not in ("param", "let"):
            p.done()
        if toks[0][1] in ("use", "joint", "close", "fit"):
            if node[0] != "call" or node[1][0] != "name":
                raise ValueError(f"expected {toks[0][1]} {name} = something(...)")
        return name, node, p

    @staticmethod
    def world_frames(node: tuple, env: dict) -> list[Frame]:
        if node[0] == "call" and node[1] == ("name", "spin"):
            count = int(si(evaluate(node[3]["count"], env), NONE))
            base = evaluate(node[2][0], env)
            about = node[3].get("about", ("name", "z"))[1]
            if about != "z" or not 0 <= count <= _LIMIT:
                raise ValueError("this form of spin(...) is not supported")
            out = []
            for k in range(count):
                a = 2 * math.pi * k / count
                out.append(Frame(rot=_about_z(a)) @ base)
            return out
        frame = evaluate(node, env)
        if not isinstance(frame, Frame):
            raise ValueError("not a frame")
        return [frame]

    def use(self, folder: Path, scope: Scope, name: str, node: tuple, source: str, depth: int):
        _, (_, function), args, options = node
        mirror = options.get("mirror", (None, None))[1]
        copies = options.get("copies")
        values = {
            k: (evaluate(n, scope.env), source)
            for k, n in options.items()
            if k not in ("mirror", "copies")
        }
        full = scope.prefix + name
        changes = self.params.get(name, {}) if depth == 0 else {}
        if changes:
            self.changed.add(name)
        if function == "assembly":
            if depth >= 8:
                raise ValueError("assemblies are nested too deeply")
            if copies or mirror:
                raise ValueError("copies and mirror of an assembly are not supported")
            path = part_file(folder, evaluate(args[0], scope.env))
            self.budget.spend()
            _, kind, _, statements = load(path)
            if kind != "assembly":
                raise ValueError("this file is not an assembly")
            scope.nested[name] = Scope(prefix=full + ".")
            declared = [t[1][1] for t in (tokens(s) for _, s in statements) if _is_param(t)]
            for key in options.keys() - set(declared):
                self.gap(full, unknown_param(key, declared), "override ignored", source)
                del values[key]
            for key, given in changes.items():
                _known(name, key, declared)
                values[key] = _new_value(f"{name}.{key}", given), source
            self.assembly(path, statements, scope.nested[name], values, depth + 1)
            return
        if function != "part":
            raise ValueError(f"use of '{function}' is not supported")
        count = 1 if copies is None else int(si(evaluate(copies, scope.env), NONE))
        if count < 0:
            raise ValueError("the number of copies must not be below zero")
        if count > MOST_PARTS - len(self.mech.bodies):
            raise Refused(
                f"{source}: the design has more than {MOST_PARTS} parts, which is the most "
                "that can be analysed; use fewer copies or open one assembly at a time"
            )
        names = [full] if count == 1 else [f"{full}[{i}]" for i in range(count)]
        scope.uses[name] = names
        try:
            path = part_file(folder, evaluate(args[0], scope.env))
            part = read_part(path, values, budget=self.budget)
            if changes:
                values |= _changed(name, part, changes, source)
                part = read_part(path, values, budget=self.budget)
        except (ParamError, Refused):
            raise
        except (PartdownError, ValueError) as error:
            self.gap(full, str(error), "the body has no frames or material", source)
            if isinstance(error, Missing):
                self.mech.missing.setdefault(error.file, []).extend(names)
            path, part = None, Part(missing=str(error))
        for g in part.gaps:
            self.gap(f"{full}: {g.where}", g.reason, g.effect, g.source)
        shape = self.shape(path, part, full) if self.shapes and path else None
        if mirror:
            part = _mirrored(part, _MIRRORS[mirror])
            if shape:
                shape = _mirrored_shape(shape, _MIRRORS[mirror])
        for body in names:
            self.parts[body] = part
            self.mech.bodies[body] = Body(
                body,
                material=part.material,
                mass=part.mass,
                com=part.com,
                made_by=part.made_by,
                teeth=part.teeth,
                frames=dict(part.frames),
                params=_with_units(part),
                source=path.name if path else source,
                resized=bool(changes) and not part.mass_follows,
                param_info=dict(part.declared),
            )
            if shape:
                drawn = self.mech.bodies[body]
                drawn.shape, drawn.color = shape.tree, shape.color
                drawn.shape_gaps, drawn.cylinders = list(shape.gaps), list(shape.cylinders)

    def shape(self, path: Path, part: Part, name: str):
        """What the part looks like, or None with a gap that says why."""
        try:
            return part_shape(path, dict(part.env), part.material, self.budget.seen)
        except Exception as error:  # a part that cannot be drawn can still be analysed
            traceback.print_exc(file=sys.stderr)
            why = f"the shape could not be read ({type(error).__name__}: {error})"
            self.gap(name, why, "the part is not drawn", path.name)
            return None

    def endpoint(self, node: tuple, scope: Scope) -> list[tuple[str, Frame | None, str]]:
        """Each (body, frame, why it has none) that an endpoint expression names."""
        steps: list[list] = []  # [name, index]
        while node[0] != "name":
            if node[0] == "index":
                index = int(si(evaluate(node[2], scope.env), NONE))
                node = node[1]
                if node[0] == "attr":
                    steps.append([node[2], index])
                    node = node[1]
                else:
                    steps.append([node[1], index])
                    break
            elif node[0] == "attr":
                steps.append([node[2], None])
                node = node[1]
            else:
                raise ValueError("an endpoint must be a frame name")
        else:
            steps.append([node[1], None])
        steps.reverse()
        while len(steps) > 1 and steps[0][0] in scope.nested:
            scope = scope.nested[steps.pop(0)[0]]
        name, index = steps[0]
        if name == "world" and len(steps) == 1:
            return [(GROUND, Frame(), "")]
        if name in scope.frames:
            return [(GROUND, f, "") for f in _pick(scope.frames[name], index, name)]
        if name not in scope.uses:
            raise ValueError(f"'{name}' is not a part or frame of this assembly")
        out = []
        for body in _pick(scope.uses[name], index, name):
            if len(steps) != 2:
                out.append((body, None, "the endpoint does not name a frame of the part"))
                continue
            out.extend(self.frame_of(body, *steps[1]))
        return out

    def frame_of(self, body: str, name: str, index: int | None) -> list:
        part = self.parts[body]
        if name in part.sets:
            keys = [f"{name}[{i}]" for i in range(part.sets[name])]
            return [(body, part.frames[k], "") for k in _pick(keys, index, name)]
        if name in part.frames and index is None:
            return [(body, part.frames[name], "")]
        why = part.missing or part.failed.get(name, f"the part has no frame '{name}'")
        return [(body, None, why)]

    def face(self, node: tuple, scope: Scope, joint: str, source: str) -> list | None:
        """`part.feature.face` used directly as an endpoint."""
        if not (node[0] == "attr" and node[2] in FACES and node[1][0] == "attr"):
            return None
        _, (_, owner, feature), face = node
        if owner[0] != "name" or owner[1] not in scope.uses:
            return None
        out = []
        for body in scope.uses[owner[1]]:
            try:
                out.append((body, face_frame(self.parts[body], feature, face), ""))
            except ValueError as error:
                out.append((body, None, str(error)))
                continue
            self.gap(
                joint,
                f"the joint sits on the face {feature}.{face}, whose centre is not known",
                "assumed: the sketch origin, moved onto the face",
                source,
            )
        return out

    def relation(self, word: str, scope: Scope, name: str, node: tuple, source: str):
        _, (_, kind), args, options = node
        full = scope.prefix + name
        if word == "fit":
            a, b = (self.bodies_of(n, scope) for n in args[:2])
            self.mech.fits.extend((kind, x, y) for x in a for y in b)
            return
        if kind not in (_JOINTS if word == "joint" else _CLOSURES):
            raise ValueError(f"joint type '{kind}' is not supported")
        ends = []
        for arg in args[:2]:
            ends.append(self.face(arg, scope, full, source) or self.endpoint(arg, scope))
        a, b = ends
        if not a or not b:
            return  # zero copies
        if len(a) != len(b) and 1 not in (len(a), len(b)):
            raise ValueError("the two endpoints name different numbers of frames")
        count = max(len(a), len(b))
        for i in range(count):
            label = full if count == 1 else f"{full}[{i}]"
            (parent, fa, why_a), (child, fb, why_b) = a[i % len(a)], b[i % len(b)]
            joint = Joint(label, kind, parent, child, closure=word == "close", source=source)
            try:
                if fa is None or fb is None:
                    raise ValueError(why_a or why_b)
                offsets = [
                    evaluate(options[k], scope.env) if k in options else Frame()
                    for k in ("offset_a", "offset_b")
                ]
                joint.frame_parent = fa @ offsets[0]
                joint.frame_child = fb @ offsets[1]
                same = "same_way" in options and evaluate(options["same_way"], scope.env)
                if not same:
                    flip = Frame(rot=np.diag([1.0, -1.0, -1.0]))
                    joint.frame_child = joint.frame_child @ flip
            except Exception as error:  # the joint still exists
                joint.frame_parent, joint.frame_child = Frame(), Frame()
                self.gap(label, str(error), "the joint position and axis are unknown", source)
            try:
                self.options(joint, options, scope, i)
            except Exception as error:  # as above
                self.gap(label, str(error), "a joint option was not used", source)
            self.mech.joints[label] = joint

    def bodies_of(self, node: tuple, scope: Scope) -> list[str]:
        index = None
        if node[0] == "index":
            index, node = int(si(evaluate(node[2], scope.env), NONE)), node[1]
        while node[0] == "attr" and node[1][0] == "name" and node[1][1] in scope.nested:
            scope, node = scope.nested[node[1][1]], ("name", node[2])
        if node[0] != "name" or node[1] not in scope.uses:
            raise ValueError("a fit must name parts of this assembly")
        return _pick(scope.uses[node[1]], index, node[1])

    def options(self, joint: Joint, options: dict, scope: Scope, i: int) -> None:
        def value(key, dims):
            return si(evaluate(options[key], scope.env), dims)

        @contextmanager
        def reading(key, effect="a joint option was not used"):
            # One unreadable option must not stop the others being read.
            try:
                yield
            except Exception as error:
                reason = f"the option '{key}' could not be read: {error}"
                self.gap(joint.name, reason, effect, joint.source)

        angular = joint.kind != "prismatic"
        main = ANGLE if angular else LENGTH
        used = {"offset_a", "offset_b", "same_way", "free", "limit", "follows", "at"}
        if "follows" in options:
            used.add("ratio" if "ratio" in options else "per_turn")
        if joint.kind == "cylindrical":
            used |= {"at_z", "pitch"}
        for key in options:
            if key not in used:
                self.gap(
                    joint.name,
                    f"the option '{key}' is not one that is read for this {joint.kind} joint",
                    "it was not used, so the position, motion or loads of this joint may "
                    "differ from the design",
                    joint.source,
                )
        if "free" in options:
            with reading("free"):
                joint.free = bool(evaluate(options["free"], scope.env))
        if "limit" in options:
            with reading("limit"):
                joint.limit = limits(options["limit"], scope.env, main)
        if "follows" in options:
            leader = None
            with reading("follows", "the joint is not tied, so its motion is missing"):
                node, path = options["follows"], []
                while node[0] == "attr":
                    path.insert(0, node[2])
                    node = node[1]
                if node[0] == "index":
                    i, node = int(si(evaluate(node[2], scope.env), NONE)), node[1]
                target = scope.prefix + ".".join([node[1], *path])
                if target not in self.mech.joints:
                    target = f"{target}[{i}]"
                leader = self.mech.joints.get(target)
                if leader is None:
                    raise ValueError(f"the followed joint '{target}' does not exist")
            # Tied only once the ratio is known, so that it is never taken to be 1 by mistake.
            key = "per_turn" if "per_turn" in options and "ratio" not in options else "ratio"
            effect = "the joint is not tied to the one it follows, so its motion is missing"
            if leader is not None:
                with reading(key, effect):
                    sliding_leader = leader.kind == "prismatic"
                    mixed = angular == sliding_leader  # one turns and the other slides
                    if "ratio" in options:
                        lead_dims = LENGTH if sliding_leader else ANGLE
                        # A travel per angle, or an angle per travel, may carry its units.
                        dims = tuple(p - q for p, q in zip(main, lead_dims, strict=True))
                        ratio = value("ratio", dims)
                    elif "per_turn" in options:
                        per_rad = value("per_turn", LENGTH) / (2 * math.pi)
                        ratio = 1 / per_rad if angular else per_rad
                    elif mixed:
                        raise ValueError("give per_turn, the travel for each turn")
                    else:
                        ratio = 1.0
                    joint.follows, joint.ratio = target, ratio
                    driven = ratio * (leader.slide if sliding_leader else leader.turn)
                    if angular:
                        joint.turn = driven
                    else:
                        joint.slide = driven
        if "at" in options:
            with reading("at"):
                if angular:
                    joint.turn = value("at", ANGLE)
                else:
                    joint.slide = value("at", LENGTH)
        if joint.kind != "cylindrical":
            return
        stated = None
        if "at_z" in options:
            with reading("at_z"):
                joint.slide = stated = value("at_z", LENGTH)
        if "pitch" in options:
            with reading("pitch"):
                joint.lead = value("pitch", LENGTH) / (2 * math.pi)
                travel = joint.turn * joint.lead
                if stated is None:
                    joint.slide = travel
                elif not math.isclose(stated, travel, abs_tol=1e-9):
                    self.gap(
                        joint.name,
                        f"at_z is {stated * 1000:g} mm, but pitch at this angle gives "
                        f"{travel * 1000:g} mm of travel; make them agree or remove one",
                        "at_z was used for the position and pitch for the motion",
                        joint.source,
                    )

    def place_bodies(self) -> None:
        """Walk the tree of non-closure joints, holding each root part still."""
        mech = self.mech
        tree = [j for j in mech.joints.values() if not j.closure]
        children = {j.child for j in tree}
        roots = [b for b in mech.bodies if b not in children]
        tied = any(GROUND in (j.parent, j.child) for j in tree)
        if not tied and len(roots) > 1:
            self.gap(
                mech.name,
                f"there are {len(roots)} possible root parts: {', '.join(roots[:5])}",
                "each is held still",
                Path(mech.source).name,
            )
        poses = {GROUND: Frame()}
        while len(poses) <= len(mech.bodies):
            for j in tree:
                motion = Frame(np.array([0.0, 0.0, j.slide]), _about_z(j.turn))
                if j.parent in poses and j.child not in poses:
                    poses[j.child] = (
                        poses[j.parent] @ j.frame_parent @ motion @ j.frame_child.inverse()
                    )
                    break
                if j.child == GROUND and j.parent not in poses:
                    poses[j.parent] = j.frame_child @ motion.inverse() @ j.frame_parent.inverse()
                    break
            else:
                # Nothing more can be reached: the next part nobody places becomes a root.
                loose = [b for b in roots if b not in poses] or [
                    b for b in mech.bodies if b not in poses
                ]
                body = loose[0]
                poses[body] = Frame()
                name = f"{body}.ground"
                why = "assumed: the root part is held still"
                mech.joints[name] = Joint(name, "fixed", GROUND, body, source=why)
                if len(roots) > 1:  # one root is how most designs are drawn
                    self.gap(body, "no joint places this part", why, Path(mech.source).name)
        for name, body in mech.bodies.items():
            body.placement = poses[name]


def _about_z(a: float) -> np.ndarray:
    return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])


def _pick(items: list, index: int | None, name: str) -> list:
    if index is None:
        return items
    if not 0 <= index < len(items):
        raise ValueError(f"'{name}[{index}]' does not exist")
    return [items[index]]


def _mirrored(part: Part, axis: int) -> Part:
    flip = np.ones(3)
    flip[axis] = -1
    frames = {
        k: make_frame(f.origin * flip, f.rot[:, 2] * flip, f.rot[:, 0] * flip)
        for k, f in part.frames.items()
    }
    caps = {k: (axes * flip, *rest) for k, (axes, *rest) in part.caps.items()}
    com = None if part.com is None else part.com * flip
    teeth = None if part.teeth is None else tuple(v * flip for v in part.teeth)
    return replace(part, frames=frames, caps=caps, com=com, teeth=teeth)


def _mirrored_shape(shape, axis: int):
    flip = np.ones(3)
    flip[axis] = -1
    tree = shape.tree
    if tree is not None:
        normal = [1.0 if i == axis else 0.0 for i in range(3)]
        tree = {"op": "mirror", "of": tree, "normal": normal, "offset": 0.0}
    cylinders = [replace(c, origin=c.origin * flip, axis=c.axis * flip) for c in shape.cylinders]
    return replace(shape, tree=tree, cylinders=cylinders)


# The units a parameter is shown and changed in, by what it measures.
_UNITS = {
    LENGTH: "mm",
    ANGLE: "deg",
    MASS: "g",
    TIME: "s",
    TEMPERATURE: "degC",
    FORCE: "N",
    TORQUE: "N*m",
    STRESS: "MPa",
    POWER: "W",
    SPEED: "mm/s",
    SPIN: "rpm",
    DENSITY: "kg/m3",
}


def _unit_of(dims) -> str:
    """A unit for `dims`, such as 'g' or 'mm^2'. None is needed for a plain number."""
    if dims in _UNITS:
        return _UNITS[dims]
    names = ("mm", "g", "s", "K", "deg")
    up = [(n, p) for n, p in zip(names, dims, strict=True) if p > 0]
    down = [(n, -p) for n, p in zip(names, dims, strict=True) if p < 0]
    text = "*".join(n if p == 1 else f"{n}^{p}" for n, p in up)
    return text + "".join(f"/{n}" if p == 1 else f"/{n}^{p}" for n, p in down)


def _with_units(part: Part) -> dict:
    """The part's parameters, each with a unit for what it measures."""
    out = dict(part.params)
    for name in part.declared:
        value = part.env.get(name)
        if name in out and isinstance(value, Quantity) and not out[name].unit:
            out[name] = replace(out[name], unit=_unit_of(value.dims))
    return out


def _is_param(toks: list) -> bool:
    return len(toks) > 1 and toks[0][1] == "param"


def _known(use: str, key: str, declared) -> None:
    if key not in declared:
        have = ", ".join(declared) or "none"
        raise ParamError(f"{use} has no parameter called '{key}'. Its parameters are: {have}")


def _new_value(where: str, given) -> Quantity:
    if isinstance(given, Quantity):
        return given
    try:
        return parse_quantity(str(given), None, where)
    except UnitError as error:
        raise ParamError(str(error)) from error


def _changed(use: str, part: Part, changes: dict, source: str) -> dict:
    """Overrides for `read_part`, each checked against the kind of value it replaces."""
    out = {}
    for key, given in changes.items():
        _known(use, key, part.declared)
        where, old = f"{use}.{key}", part.env.get(key)
        if not isinstance(old, Quantity):
            raise ParamError(f"{where} is not a number that can be changed here")
        new = _new_value(where, given)
        if new.dims != old.dims:
            examples = {LENGTH: "a length, such as '19 mm'", ANGLE: "an angle, such as '30 deg'"}
            wanted = examples.get(old.dims, "a plain number" if old.dims == NONE else "")
            wanted = wanted or "a number with the same kind of unit as in the design"
            raise ParamError(f"{where}: '{given}' is the wrong kind of value; give {wanted}")
        out[key] = new, source
    return out
