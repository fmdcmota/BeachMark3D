"""Which points are inside small shape trees written out here."""

from __future__ import annotations

import numpy as np
import pytest

from beachmark3d.partdown.inside import inside, region_inside, stretches


def at(x=0.0, y=0.0, z=0.0) -> list:
    return [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z]


def square(half: float) -> dict:
    points = [[-half, -half], [half, -half], [half, half], [-half, half]]
    return {"op": "polygon", "points": points}


def block(half=10.0, height=8.0, z=0.0, region=None) -> dict:
    return {"op": "extrude", "region": region or square(half), "height": height, "frame": at(z=z)}


def holds(tree, *points) -> list:
    return inside(tree, np.array(points, float)).tolist()


def test_cut_union_and_intersect():
    drill = block(height=20, z=-5, region={"op": "circle", "r": 3, "at": [0, 0]})
    part = {"op": "cut", "of": [block(), drill]}
    assert holds(part, [0, 0, 4], [3.1, 0, 4], [0, 0, 9], [11, 0, 4]) == [0, 1, 0, 0]
    both = {"op": "union", "of": [part, block(half=2, height=4)]}
    assert holds(both, [0, 0, 2], [0, 0, 6]) == [1, 0]
    common = {"op": "intersect", "of": [block(), block(z=6)]}
    assert holds(common, [0, 0, 5], [0, 0, 7]) == [0, 1]


def test_placed_repeated_and_mirrored():
    small = block(half=1, height=1)
    placed = {"op": "place", "of": small, "frame": at(x=5)}
    assert holds(placed, [5, 0, 0.5], [0, 0, 0.5]) == [1, 0]
    repeated = {"op": "repeat", "of": small, "frames": [at(x=5), at(x=-5)]}
    assert holds(repeated, [5, 0, 0.5], [-5, 0, 0.5], [0, 0, 0.5]) == [1, 1, 0]
    mirrored = {"op": "mirror", "of": placed, "normal": [1, 0, 0], "offset": 1}
    # 5 mirrored in the plane x = 1 is -3.
    assert holds(mirrored, [-3, 0, 0.5], [5, 0, 0.5]) == [1, 0]


def test_revolve_sphere_twist_and_scale():
    ring = {"op": "polygon", "points": [[2, 0], [4, 0], [4, 1], [2, 1]]}
    half = {"op": "revolve", "region": ring, "angle": 180, "frame": at()}
    assert holds(half, [0, 3, 0.5], [0, -3, 0.5], [1, 0, 0.5], [3, 0, 2]) == [1, 0, 0, 0]
    ball = {"op": "sphere", "r": 2, "frame": at(z=5)}
    assert holds(ball, [0, 0, 6.9], [0, 0, 7.1]) == [1, 0]
    bar = {"op": "polygon", "points": [[0, -1], [6, -1], [6, 1], [0, 1]]}
    # A quarter turn over 8 mm: the bar along x at the bottom lies along y at the top.
    twisted = block(region=bar) | {"twist": 90}
    assert holds(twisted, [5, 0, 0.01], [0, 5, 7.99], [5, 0, 7.99]) == [1, 1, 0]
    # Half as wide at the top: 10 * 0.5 = 5.
    narrowed = block() | {"scale": 0.5}
    assert holds(narrowed, [9, 0, 0.1], [9, 0, 7.9], [4, 0, 7.9]) == [1, 0, 1]


def test_offset_regions():
    grown = {"op": "offset", "of": square(5), "by": 1}
    # Round corners: (5.9, 0) is within 1 mm of an edge, (5.9, 5.9) is 1.27 mm from the corner.
    assert region_inside(grown, np.array([[5.9, 0], [5.9, 5.9]])).tolist() == [True, False]
    several = {"op": "offset", "of": {"op": "union", "of": [square(5), square(2)]}, "by": 1}
    assert region_inside(several, np.array([[0.0, 0]])).tolist() == [True]
    assert region_inside(several, np.array([[5.5, 0]])) is None


def test_what_cannot_be_worked_out():
    corners = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
    mesh = {"op": "mesh", "vertices": corners, "triangles": [[0, 1, 2]]}
    part = {"op": "union", "of": [block(half=2), mesh]}
    # Away from the mesh, and where the block already settles it, the answer is known.
    assert holds(part, [5, 5, 5], [-1, -1, 1]) == [0, 1]
    assert holds(part, [0.5, 0.5, 0.5]) == [1]
    assert inside(mesh, np.array([[0.1, 0.1, 0.1]])) is None
    assert inside({"op": "cut", "of": [block(), mesh]}, np.array([[0.5, 0.5, 0.5]])) is None


def test_stretches_finds_the_edges():
    def test(line, t):
        return (t > 1.234) & (t < 7.5 + line)

    first, second = stretches(test, 0, 10, 0.5, lines=2)
    assert first == [pytest.approx((1.234, 7.5), abs=1e-3)]
    assert second == [pytest.approx((1.234, 8.5), abs=1e-3)]
    # Held all the way: closed at the two ends asked for.
    assert stretches(lambda _, t: t > -1, 0, 4, 0.5) == [[(0, 4)]]


def test_a_closed_mesh_is_answered_like_the_shape_it_draws():
    import time

    from mesh_parts import tube

    from beachmark3d.cad import meshfile

    part = tube("ring", 8, 20, 6)
    node = meshfile.read(meshfile.write(part)).node
    rng = np.random.default_rng(1)
    points = rng.uniform([-12, -12, -2], [12, 12, 8], (10000, 3))
    r, z = np.hypot(points[:, 0], points[:, 1]), points[:, 2]
    want = (r > 4) & (r < 10) & (z > 0) & (z < 6)
    clear = (np.abs(r - 4) > 0.05) & (np.abs(r - 10) > 0.05)
    start = time.perf_counter()
    found = inside(node, points)
    assert time.perf_counter() - start < 0.5
    assert np.array_equal(found[clear], want[clear])
    written = {"op": "mesh", "vertices": part.points.tolist(), "triangles": part.triangles.tolist()}
    assert np.array_equal(inside(written, points[:200]), found[:200])


def test_a_mesh_with_a_hole_in_it_has_no_inside():
    node = {"op": "mesh", "vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]]}
    assert inside(node, np.array([[0.2, 0.2, 0.0]])) is None
