"""Closed triangle shapes with known stresses, for the stress analysis tests."""

import numpy as np


def loft(outer, inner, z0, z1):
    """A prism between two loops of as many points each, the inner one a hole."""
    outer, inner = np.asarray(outer, float), np.asarray(inner, float)
    n = len(outer)
    points = np.array([[x, y, z] for z in (z0, z1) for loop in (outer, inner) for x, y in loop])
    tris = []
    for i in range(n):
        j = (i + 1) % n
        o, p, q, r = i, j, n + i, n + j  # outer i, outer j, inner i, inner j below
        top = 2 * n
        # bottom faces down, top faces up
        tris += [[o, q, r], [o, r, p]]
        tris += [[top + o, top + r, top + q], [top + o, top + p, top + r]]
        tris += [[o, p, top + p], [o, top + p, top + o]]  # outer wall
        tris += [[q, top + r, r], [q, top + q, top + r]]  # the hole's wall
    return points, np.array(tris)


def extrude(polygon, z0, z1):
    """A prism of a simple polygon given anticlockwise, its ends cut into triangles by ears."""
    polygon = np.asarray(polygon, float)
    n = len(polygon)
    left, ears = list(range(n)), []

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    while len(left) > 3:
        for k in range(len(left)):
            a, b, c = left[k - 1], left[k], left[(k + 1) % len(left)]
            pa, pb, pc = polygon[[a, b, c]]
            if cross(pa, pb, pc) <= 1e-9:
                continue
            if any(
                min(cross(pa, pb, polygon[p]), cross(pb, pc, polygon[p]), cross(pc, pa, polygon[p]))
                >= -1e-9
                for p in left
                if p not in (a, b, c)
            ):
                continue
            ears.append([a, b, c])
            left.pop(k)
            break
        else:
            raise ValueError("not a simple polygon")
    ears.append(left)
    points = np.array([[x, y, z] for z in (z0, z1) for x, y in polygon])
    tris = [[a, c, b] for a, b, c in ears] + [[n + a, n + b, n + c] for a, b, c in ears]
    for i in range(n):
        j = (i + 1) % n
        tris += [[i, j, n + j], [i, n + j, n + i]]
    return points, np.array(tris)


def box(x0, x1, y0, y1, z0, z1):
    return extrude([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], z0, z1)


def circle(r, n):
    a = 2 * np.pi * np.arange(n) / n
    return np.stack([r * np.cos(a), r * np.sin(a)], 1)


def ring(inner, outer, height, n=180):
    return loft(circle(outer, n), circle(inner, n), 0.0, height)


def plate_with_hole(length, width, radius, thick, n=200):
    hole = circle(radius, n)
    # The outer point of each radius, with the four corners taken by the nearest.
    d = hole / radius
    with np.errstate(divide="ignore"):
        t = np.minimum(length / 2 / np.abs(d[:, 0]), width / 2 / np.abs(d[:, 1]))
    outer = d * t[:, None]
    for corner in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        c = np.array(corner) * [length / 2, width / 2]
        outer[np.linalg.norm(outer - c, axis=1).argmin()] = c
    return loft(outer, hole, -thick / 2, thick / 2)
