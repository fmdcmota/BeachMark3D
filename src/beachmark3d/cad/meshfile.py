"""One part of an imported assembly as a `.mesh` file: its triangles, and what is known of them.

JSON text, in mm and in the part's own axes. The corners and triangles are base64 of
little-endian float32 and uint32, so that they are neither rounded nor slow to read.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field

import numpy as np

from ..partdown.shape import Cylinder, ShapeGap

VERSION = 1
_KEY = 1e-4  # mm: corners this close are one corner


@dataclass
class Drawing:
    name: str
    points: np.ndarray  # (n, 3) mm
    triangles: np.ndarray  # (m, 3)
    color: str | None = None
    cylinders: list = field(default_factory=list)  # partdown.shape.Cylinder, in SI
    gaps: list = field(default_factory=list)  # partdown.shape.ShapeGap
    volume: float = 0.0  # mm3
    com: np.ndarray = field(default_factory=lambda: np.zeros(3))  # mm
    inertia: np.ndarray = field(default_factory=lambda: np.zeros((3, 3)))  # about com, mm5
    closed: bool = True
    node: dict = field(default_factory=dict)  # what the part looks like, as a shape tree


def pack(array, kind: str) -> str:
    return base64.b64encode(np.ascontiguousarray(array, kind).tobytes()).decode("ascii")


def mass_properties(points: np.ndarray, triangles: np.ndarray):
    """(volume, centre, inertia about the centre at unit density) of a closed mesh."""
    if not len(triangles):
        return 0.0, np.zeros(3), np.zeros((3, 3))
    middle = points.mean(axis=0)
    a, b, c = (points - middle)[triangles].transpose(1, 0, 2)
    # Each triangle makes a tetrahedron with the middle; its sign takes care of the outside.
    six = np.einsum("ij,ij->i", a, np.cross(b, c))
    volume = float(six.sum() / 6)
    if abs(volume) < 1e-12:
        return 0.0, middle, np.zeros((3, 3))
    total = a + b + c
    com = (six[:, None] * total).sum(axis=0) / 24 / volume
    second = sum(np.einsum("i,ij,ik->jk", six, p, p) for p in (a, b, c, total)) / 120
    second = second - volume * np.outer(com, com)
    return volume, com + middle, np.eye(3) * np.trace(second) - second


def _flat_triangles(part) -> list[tuple]:
    """(flat, triangle numbers) for each flat face of a part, found by their corners."""
    if not part.flats:
        return []
    key = lambda corners: frozenset(map(tuple, np.round(corners / _KEY).astype(np.int64)))  # noqa: E731
    at = {key(part.points[t]): i for i, t in enumerate(part.triangles)}
    out = []
    for flat in part.flats:
        found = [at.get(key(np.asarray(c, float))) for c in flat.corners]
        out.append((flat, [i for i in found if i is not None]))
    return out


def write(part) -> str:
    """A part as the reader gives it, as the text of its file."""
    points = np.asarray(part.points, float).reshape(-1, 3)
    triangles = np.asarray(part.triangles, int).reshape(-1, 3)
    # The triangles of each flat face are put next to each other, so that two numbers say which.
    order, flats, taken = [], [], np.zeros(len(triangles), bool)
    for flat, found in _flat_triangles(part):
        found = [i for i in found if not taken[i]]
        if not found:
            continue
        taken[found] = True
        flats.append(_row(flat.origin) + _row(flat.normal) + [len(order), len(found)])
        order += found
    order += np.nonzero(~taken)[0].tolist()
    volume, com, inertia = mass_properties(points, triangles)
    gaps = [{"what": str(w), "effect": str(e)} for w, e in part.gaps]
    if not part.closed:
        gaps.append({"what": "its mesh is not closed", "effect": "it is not weighed"})
    data = {
        "mesh": VERSION,
        "name": part.name,
        "color": part.color,
        "v": pack(points, "<f4"),
        "t": pack(triangles[order], "<u4"),
        "cylinders": [
            _row(c.origin)
            + _row(c.axis)
            + _row([c.radius, c.start, c.end])
            + [int(bool(c.hole)), round(float(c.share), 4)]
            for c in part.cylinders
        ],
        "flats": flats,
        "volume": round(volume, 6),
        "com": _row(com),
        "inertia": [float(f"{x:.10g}") for x in inertia.ravel()],
        "closed": bool(part.closed),
        "gaps": gaps,
    }
    if part.node and not gaps:
        data["node"] = part.node
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _row(numbers) -> list[float]:
    return [round(float(x), 7) + 0.0 for x in numbers]


def unpack(node: dict) -> tuple[np.ndarray, np.ndarray]:
    """(corners, triangles) of a mesh node, packed or written out."""
    if "v" not in node:
        return np.array(node["vertices"], float), np.array(node["triangles"], int)
    points = np.frombuffer(base64.b64decode(node["v"]), "<f4").reshape(-1, 3).astype(float)
    triangles = np.frombuffer(base64.b64decode(node["t"]), "<u4").reshape(-1, 3).astype(int)
    return points, triangles


def read(text: str) -> Drawing:
    """What `write` wrote. Raises `ValueError` if it cannot be read."""
    try:
        data = json.loads(text.removeprefix("\ufeff"))
        if data["mesh"] != VERSION:
            raise ValueError(f"mesh version {data['mesh']!r} cannot be read")
        mesh = {"op": "mesh", "v": data["v"], "t": data["t"]}
        points, triangles = unpack(mesh)
        if len(triangles) and (triangles.max() >= len(points) or not np.isfinite(points).all()):
            raise ValueError("a triangle has a corner that is not there")
        cylinders = [
            Cylinder(
                np.array(r[0:3], float) * 1e-3,
                np.array(r[3:6], float),
                r[6] * 1e-3,
                r[7] * 1e-3,
                r[8] * 1e-3,
                bool(r[9]),
                "imported",
            )
            for r in data["cylinders"]
        ]
        gaps = [ShapeGap(f"{g['what']}", 0, f"{g['effect']}") for g in data.get("gaps", [])]
        return Drawing(
            str(data["name"]),
            points,
            triangles,
            data.get("color"),
            cylinders,
            gaps,
            float(data["volume"]),
            np.array(data["com"], float).reshape(3),
            np.array(data["inertia"], float).reshape(3, 3),
            bool(data.get("closed", True)),
            data.get("node") or mesh,
        )
    except (KeyError, TypeError, IndexError, binascii.Error) as error:
        raise ValueError(f"it is not a mesh file ({error!r})") from None
