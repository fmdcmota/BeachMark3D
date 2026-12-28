"""A part whose every face is square or parallel to one direction, as one plain extrusion.

Its outline, with round holes as circles, can then be measured like that of our own parts.
"""

from __future__ import annotations

import math

import numpy as np

from .surfaces import Cone, Plane, Swept

MOST_CORNERS = 5000
SQUARE = 1e-7


def extrusion(faces, rot, world, triangles, turned, volume) -> dict | None:
    """The part as an `extrude` node in mm, or None. `rot` turns the surfaces of `faces`
    into the axes of `world`."""
    planes, others = [], []
    for face in faces:
        s = face.surface
        if face.why or face.hollow:
            return None
        if isinstance(s, Plane):
            if face.end > face.start:
                outward = 1 if face.same != turned else -1
                planes.append((face, rot @ s.rot[:, 2] * outward))
        elif isinstance(s, Cone) and not s.slope:
            others.append(rot @ s.rot[:, 2])
        elif isinstance(s, Swept):
            others.append(rot @ s.way)
        else:
            return None
    if not planes:
        return None
    normals = np.array([n for _, n in planes])
    ways = np.array(others).reshape(-1, 3)
    at = np.array([world[triangles[face.start]][0] for face, _ in planes])
    found, seen = [], []
    for d in normals:
        if any(abs(d @ e) > 1 - SQUARE for e in seen) or len(seen) >= 8:
            continue
        seen.append(d)
        along = normals @ d
        cap = np.abs(along) > 1 - SQUARE
        if not (cap | (np.abs(along) < SQUARE)).all():
            continue
        if len(ways) and (np.abs(ways @ d) < 1 - SQUARE).any():
            continue
        level = at[cap] @ d
        low, high = level.min(), level.max()
        if high - low > 1e-3 and (np.minimum(level - low, high - level) < 1e-5).all():
            # The end that looks back along d is the start.
            if (along[cap][level - low < 1e-5] > 0).any():
                continue
            found.append((high - low, len(found), d, low, cap))
    for height, _, d, low, cap in sorted(found, key=lambda c: c[:2]):
        x = np.cross(np.eye(3)[np.argmin(np.abs(d))], d)
        x /= np.linalg.norm(x)
        y = np.cross(d, x)
        xy = np.column_stack([x, y])
        regions, area = [], 0.0
        for (face, normal), is_cap, point in zip(planes, cap, at, strict=True):
            if not is_cap or normal @ d > 0 or abs(point @ d - low) > 1e-5:
                continue
            # The loops' points are those of the mesh before the body was placed.
            loops = [face.world[loop] @ xy for loop in face.loops if len(loop) > 2]
            if not loops or sum(map(len, loops)) > MOST_CORNERS:
                return None
            sizes = [abs(_area(p)) for p in loops]
            outer = int(np.argmax(sizes))
            shapes = []
            for n in [outer, *[n for n in range(len(loops)) if n != outer]]:
                shapes.append(_shape(loops[n])[0])
                # The outline as the mesh has it, so that a coarse circle is not held against it.
                area += sizes[n] if n == outer else -sizes[n]
            regions.append(shapes[0] if len(shapes) == 1 else {"op": "cut", "of": shapes})
        if not regions or not volume > 0 or abs(area * height / volume - 1) > 0.005:
            continue
        frame = np.column_stack([x, y, d, low * d])
        return {
            "op": "extrude",
            "region": regions[0] if len(regions) == 1 else {"op": "union", "of": regions},
            "height": round(float(height), 5),
            "frame": [round(float(v), 9) + 0.0 for v in frame.ravel()],
        }
    return None


def _area(p) -> float:
    x, y = p.T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2


def _shape(p) -> tuple[dict, float]:
    """A circle where the corners lie on one, else a polygon; with its area."""
    if len(p) >= 12:
        mean = p.mean(0)
        q = p - mean
        a = np.column_stack([2 * q, np.ones(len(q))])
        cx, cy, c = np.linalg.lstsq(a, (q * q).sum(1), rcond=None)[0]
        r = math.sqrt(max(c + cx * cx + cy * cy, 0.0))
        away = np.hypot(q[:, 0] - cx, q[:, 1] - cy)
        angle = np.sort(np.arctan2(q[:, 1] - cy, q[:, 0] - cx))
        gap = np.diff(angle, append=angle[0] + 2 * math.pi).max()
        if np.abs(away - r).max() < 1e-4 and gap < 0.5:
            at = [round(float(v), 5) + 0.0 for v in mean + [cx, cy]]
            return {"op": "circle", "r": round(r, 5), "at": at}, math.pi * r * r
    # Corners in the middle of a straight side say nothing.
    before, after = p - np.roll(p, 1, 0), np.roll(p, -1, 0) - p
    bend = np.abs(before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0])
    kept = p[bend > 1e-7 * np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1)]
    kept = kept if len(kept) >= 3 else p
    points = [[round(float(v), 5) + 0.0 for v in row] for row in kept]
    return {"op": "polygon", "points": points}, abs(_area(p))
