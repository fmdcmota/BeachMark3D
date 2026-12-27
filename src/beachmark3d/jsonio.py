"""The neutral JSON form of a `Mechanism`.

Any CAD tool can feed this tool by writing it. All numbers are SI (m, kg, s, K, rad).
Keys are the field names in `model.py`; a key left out takes the field's default.

Top level: schema (must be 1), name, bodies, joints, interfaces, gears, contacts,
members (each an object keyed by name; interfaces by joint name, members by body name),
drive, loads (list), duty, gravity ([x, y, z] in m/s2), gaps (list), fits (list of
[kind, body, body]), source.

A value is {nominal, unit, origin, source, low, high, note}: `unit` is only used to
print it, `origin` is one of user, design, geometry, table, default.

body: name, material, mass (value), com [x, y, z], inertia (3 by 3, about the com),
made_by, build_dir, placement (frame), frames, params (values), source.
frame: origin [x, y, z], rot (3 by 3, columns are the x, y, z axes).
joint: name, kind, parent, child, frame_parent, frame_child, closure, turn, slide,
limit [low, high], follows, ratio, lead, free, source.
interface: joint, kind, dims (values), materials, options, source.
gear: name, joint_a, joint_b, dims, materials, internal, source, part_a, part_b.
contact: name, dims, materials, source.
member: body, kind, start, end, dims, options, source.
drive: joint, mode, speed, start, stop, stroke_time, effort (value).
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

from .model import SCHEMA_VERSION, Mechanism


def _encode(x):
    if dataclasses.is_dataclass(x):
        return {f.name: _encode(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, dict):
        return {k: _encode(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_encode(v) for v in x]
    if isinstance(x, np.ndarray | np.generic):
        return x.tolist()
    return str(x) if isinstance(x, Enum) else x


def _decode(kind, x, where: str):
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if origin in (types.UnionType, typing.Union):
        return None if x is None else _decode(args[0], x, where)
    try:
        if dataclasses.is_dataclass(kind):
            hints = typing.get_type_hints(kind)
            unknown = set(x) - set(hints)
            if unknown:
                raise ValueError(f"{where}: unknown key {sorted(unknown)[0]!r}")
            return kind(**{k: _decode(hints[k], v, f"{where}.{k}") for k, v in x.items()})
        if origin is dict:
            return {k: _decode(args[1], v, f"{where}.{k}") for k, v in x.items()}
        if origin is list:
            return [_decode(args[0], v, where) for v in x]
        if origin is tuple:
            return tuple(_decode(a, v, where) for a, v in zip(args, x, strict=True))
        if kind is np.ndarray:
            return np.array(x, float)
        if isinstance(kind, type) and issubclass(kind, Enum):
            return kind(x)
    except (TypeError, AttributeError) as exc:
        raise ValueError(f"{where}: {exc}") from exc
    return x


def dump(mech: Mechanism) -> dict:
    """A JSON-ready dictionary."""
    return _encode(mech)


def load(data: dict) -> Mechanism:
    """Read what `dump` wrote. Raises `ValueError` if it cannot."""
    version = data.get("schema")
    if version != SCHEMA_VERSION:
        raise ValueError(f"this file has schema {version!r}; only {SCHEMA_VERSION} can be read")
    return _decode(Mechanism, data, "mechanism")
