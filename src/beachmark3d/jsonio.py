"""The neutral JSON form of a `Mechanism`.

Any CAD tool can feed this tool by writing it. All numbers are SI (m, kg, s, K, rad).
Keys are the field names in `model.py`; a key left out takes the field's default.

Top level: schema (must be 1), name, bodies, joints, interfaces, gears, contacts,
members (each an object keyed by name; interfaces by joint name, members by body name),
drive, loads (list), duty, gravity ([x, y, z] in m/s2), gaps (list), fits (list of
[kind, body, body]), source.

An assembly read from STEP also has imported (an object) and proposals (a list): the joints
that its shapes suggest. `joints` holds only those a person accepted. A body's drawing is
its mesh file, beside this one.

A value is {nominal, unit, origin, source, low, high, note}: `unit` is only used to
print it, `origin` is one of user, design, geometry, table, default.

body: name, material, mass (value), com [x, y, z], inertia (3 by 3, about the com),
made_by, build_dir, placement (frame), frames, params (values), source, drawing.
proposal: id, parts, kind, trust, why, state, at, axis, holders, holder, like, bearing.
frame: origin [x, y, z], rot (3 by 3, columns are the x, y, z axes).
joint: name, kind, parent, child, frame_parent, frame_child, closure, turn, slide,
limit [low, high], follows, ratio, lead, free, source.
interface: joint, kind, dims (values), materials, options, source.
gear: name, joint_a, joint_b, dims, materials, internal, source, part_a, part_b.
contact: name, dims, materials, source.
spring: name, kind, a, at_a, b, at_b, joint, dims, wire, ends, support, source.
member: body, kind, start, end, dims, options, source.
drive: joint, mode, speed, start, stop, stroke_time, effort (value), at.
load: name, body, size (value), point, kind, direction, vector, schedule, source.
duty: life (value), ambient (value).
gap: where, reason, effect, source.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from enum import Enum

import numpy as np

from .model import GROUND, SCHEMA_VERSION, Mechanism


def _encode(x):
    if dataclasses.is_dataclass(x):
        kept = (f for f in dataclasses.fields(x) if "drawn" not in f.metadata)
        return {f.name: _encode(getattr(x, f.name)) for f in kept}
    if isinstance(x, dict):
        return {k: _encode(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_encode(v) for v in x]
    if isinstance(x, np.ndarray | np.generic):
        return x.tolist()
    return str(x) if isinstance(x, Enum) else x


def _shape(x, kind, what: str, where: str):
    if not isinstance(x, kind) or isinstance(x, bool) and kind is not bool:
        raise ValueError(f"{where}: must be {what}")


_PLAIN = {
    str: (str, "a piece of text"),
    bool: (bool, "true or false"),
    int: (int, "a whole number"),
    float: ((int, float), "a number"),
}


def _decode(kind, x, where: str):
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if origin in (types.UnionType, typing.Union):
        return None if x is None else _decode(args[0], x, where)
    if dataclasses.is_dataclass(kind):
        _shape(x, dict, "an object {...}", where)
        hints = typing.get_type_hints(kind)
        fields = [f for f in dataclasses.fields(kind) if "drawn" not in f.metadata]
        unknown = set(x) - {f.name for f in fields}
        if unknown:
            raise ValueError(f"{where}: unknown key {sorted(unknown)[0]!r}")
        for f in fields:
            needed = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
            if needed and f.name not in x:
                raise ValueError(f"{where}: {f.name!r} is missing")
        return kind(**{k: _decode(hints[k], v, f"{where}.{k}") for k, v in x.items()})
    if origin is dict:
        _shape(x, dict, "an object {...}", where)
        return {k: _decode(args[1], v, f"{where}.{k}") for k, v in x.items()}
    if origin is list:
        _shape(x, list, "a list [...]", where)
        return [_decode(args[0], v, where) for v in x]
    if origin is tuple:
        _shape(x, list | tuple, "a list [...]", where)
        if len(x) != len(args):
            raise ValueError(f"{where}: must be a list of {len(args)}")
        return tuple(_decode(a, v, where) for a, v in zip(args, x, strict=True))
    if kind is np.ndarray:
        try:
            return np.array(x, float)
        except (TypeError, ValueError):
            raise ValueError(f"{where}: must be a list of numbers") from None
    if isinstance(kind, type) and issubclass(kind, Enum):
        if x not in [e.value for e in kind]:
            raise ValueError(f"{where}: must be one of {', '.join(e.value for e in kind)}")
        return kind(x)
    if kind in _PLAIN:
        _shape(x, *_PLAIN[kind], where)
    return x


def _references(mech: Mechanism) -> None:
    """Every name that points at a body or a joint must be there."""

    def body(name: str, where: str) -> None:
        if name != GROUND and name not in mech.bodies:
            raise ValueError(f"{where}: there is no body called {name!r}")

    def joint(name: str, where: str) -> None:
        if name not in mech.joints:
            raise ValueError(f"{where}: there is no joint called {name!r}")

    for name, j in mech.joints.items():
        body(j.parent, f"joints.{name}.parent")
        body(j.child, f"joints.{name}.child")
        if j.follows is not None:
            joint(j.follows, f"joints.{name}.follows")
    for name in mech.interfaces:
        joint(name, f"interfaces.{name}")
    for name, gear in mech.gears.items():
        joint(gear.joint_a, f"gears.{name}.joint_a")
        joint(gear.joint_b, f"gears.{name}.joint_b")
    for name, spring in mech.springs.items():
        if "rate" not in spring.dims:
            raise ValueError(f"springs.{name}: 'rate' is missing")
        if spring.kind == "twist":
            joint(spring.joint, f"springs.{name}.joint")
        else:
            body(spring.a, f"springs.{name}.a")
            body(spring.b, f"springs.{name}.b")
    for name in mech.members:
        body(name, f"members.{name}")
    for load in mech.loads:
        body(load.body, f"loads.{load.name}.body")
    if mech.drive:
        joint(mech.drive.joint, "drive.joint")
    for found in mech.proposals:
        if len(found.parts) != 2:
            raise ValueError(f"proposals.{found.id}: must name two parts")
        for name in found.parts:
            body(name, f"proposals.{found.id}")


def dump(mech: Mechanism) -> dict:
    """A JSON-ready dictionary."""
    return _encode(mech)


def load(data: dict) -> Mechanism:
    """Read what `dump` wrote. Raises `ValueError` if it cannot."""
    if not isinstance(data, dict):
        raise ValueError("a mechanism file holds one object {...} with 'schema', 'name' and so on")
    version = data.get("schema")
    if version != SCHEMA_VERSION:
        raise ValueError(f"this file has schema {version!r}; only {SCHEMA_VERSION} can be read")
    if "gravity" in data:
        data = {"down_given": True, **data}
    mech = _decode(Mechanism, data, "mechanism")
    _references(mech)
    return mech
