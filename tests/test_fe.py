"""The stress analysis against answers that do not come from this program: beam theory, the
stress round a hole in a wide plate, and Lame's thick ring under pressure."""

import fe_shapes as shapes
import numpy as np
import pytest

from beachmark3d import fe, fe_mesh, fe_part

E, NU = 200_000.0, 0.3  # MPa
UP = np.array([0.0, 1.0, 0.0])


def solved(points, triangles, size, loads):
    """`loads(faces)` gives [(which faces, traction(at) in MPa)]."""
    grid = fe.grid(points, triangles, size)
    faces = fe_mesh.faces(*fe_mesh.refine(points, triangles, grid.h.min() / 2))
    given = [(mask(faces), traction) for mask, traction in loads]
    at = np.concatenate([faces.at[m] for m, _ in given])
    force = np.concatenate([t(faces.at[m]) * faces.area[m, None] for m, t in given])
    inward = np.concatenate([-faces.normal[m] for m, _ in given])
    return fe.solve(grid, E, NU, fe.Load(at, force, inward))


def even(*vector):
    return lambda x: np.tile(vector, (len(x), 1))


def test_bar_in_pull():
    points, triangles = shapes.box(0, 100, 0, 10, 0, 10)
    s = solved(
        points,
        triangles,
        2.5,
        [
            (lambda f: f.normal[:, 0] > 0.9, even(10.0, 0, 0)),
            (lambda f: f.normal[:, 0] < -0.9, even(-10.0, 0, 0)),
        ],
    )
    surface = fe_mesh.refine(points, triangles, 4)[0]
    assert fe.von_mises(s.stress_at(surface)) == pytest.approx(10, rel=1e-4)
    ends = s.displacement_at(np.array([[100.0, 5, 5], [0, 5, 5]]))
    assert ends[0, 0] - ends[1, 0] == pytest.approx(10 * 100 / E, rel=1e-4)


@pytest.mark.parametrize(
    ("degrees", "size", "bend", "stress"), [(0, 2.5, 0.01, 0.02), (30, 2.5, 0.07, 0.03)]
)
def test_cantilever(degrees, size, bend, stress):
    """Square to the grid, and turned in it so that every face cuts through boxes."""
    length, high, wide, load = 100.0, 10.0, 10.0, 100.0
    second = wide * high**3 / 12
    a = np.radians(degrees)
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    points, triangles = shapes.box(0, length, 0, high, 0, wide)

    def shear(x):
        y = (x @ turn)[:, 1] - high / 2
        return load / (2 * second) * (high**2 / 4 - y**2)

    def root(x):
        y = (x @ turn)[:, 1] - high / 2
        own = np.stack([-load * length * y / second, shear(x), 0 * y], 1)
        return own @ turn.T

    s = solved(
        points @ turn.T,
        triangles,
        size,
        [
            (lambda f: f.normal @ turn[:, 0] > 0.9, lambda x: -shear(x)[:, None] * turn[:, 1]),
            (lambda f: f.normal @ turn[:, 0] < -0.9, root),
        ],
    )
    # The tip against the plane of the root, which is free to move and turn.
    ys, zs = np.meshgrid(np.linspace(0.5, 9.5, 6), np.linspace(0.5, 9.5, 6))
    base = np.stack([0 * ys.ravel(), ys.ravel(), zs.ravel()], 1)
    r = base - base.mean(0)
    move = np.zeros((len(r), 3, 6))
    move[:, :, :3] = np.eye(3)
    for k in range(3):
        move[:, :, 3 + k] = np.cross(np.eye(3)[k], r)
    u = s.displacement_at(base @ turn.T) @ turn
    rigid = np.linalg.lstsq(move.reshape(-1, 6), u.ravel(), rcond=None)[0]
    tip = np.array([length, high / 2, wide / 2])
    down = s.displacement_at((tip @ turn.T)[None])[0] @ turn
    down -= rigid[:3] + np.cross(rigid[3:], tip - base.mean(0))
    shear_modulus = E / 2 / (1 + NU)
    exact = load * length**3 / (3 * E * second) + load * length / (
        5 / 6 * shear_modulus * wide * high
    )
    assert -down[1] == pytest.approx(exact, rel=bend)
    # Mc/I at the top, at half and a quarter of the length.
    q = np.array([[50, high, 5], [25, high, 5]]) @ turn.T
    t = s.stress_at(q)
    along = turn[:, 0]
    normal = t[:, :3] @ along**2 + 2 * t[:, 3] * along[0] * along[1]
    assert normal == pytest.approx([30, 45], rel=stress)


@pytest.mark.parametrize("size", [1.25, 1.0])
def test_hole_in_a_plate(size):
    """Howland's and Peterson's factor for a hole across a quarter of the width, on the
    stress of the section left beside it."""
    width, radius, pull = 40.0, 5.0, 10.0
    d = 2 * radius / width
    factor = 3 - 3.14 * d + 3.667 * d**2 - 1.527 * d**3  # 2.42
    points, triangles = shapes.plate_with_hole(100, width, radius, 4)
    s = solved(
        points,
        triangles,
        size,
        [
            (lambda f: f.at[:, 0] > 49.99, even(pull, 0, 0)),
            (lambda f: f.at[:, 0] < -49.99, even(-pull, 0, 0)),
        ],
    )
    a = np.radians(np.arange(75, 106))
    edge = np.stack([radius * np.cos(a), radius * np.sin(a), 0 * a], 1)
    net = pull * width / (width - 2 * radius)
    assert s.stress_at(edge)[:, 0].max() / net == pytest.approx(factor, rel=0.05)


def test_thick_ring_under_pressure():
    a, b, pressure = 10.0, 20.0, 10.0
    points, triangles = shapes.ring(a, b, 10)

    def outwards(x):
        return pressure * x * [1, 1, 0] / np.hypot(x[:, 0], x[:, 1])[:, None]

    def bore(f):
        return (np.hypot(f.at[:, 0], f.at[:, 1]) < a + 0.1) & (np.abs(f.normal[:, 2]) < 0.1)

    s = solved(points, triangles, 1.5, [(bore, outwards)])
    angle = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    c, sine = np.cos(angle), np.sin(angle)
    for radius, within in ((a, 0.06), (15.0, 0.02), (b, 0.05)):
        q = np.stack([radius * c, radius * sine, np.full(72, 5.0)], 1)
        t = s.stress_at(q)
        hoop = t[:, 0] * sine**2 + t[:, 1] * c**2 - 2 * t[:, 3] * sine * c
        lame = pressure * a**2 / (b**2 - a**2) * (1 + b**2 / radius**2)
        assert hoop == pytest.approx(lame, rel=within)
    out = s.displacement_at(np.array([[a, 0, 5.0], [-a, 0, 5]]))
    grows = pressure * a / E * ((b**2 + a**2) / (b**2 - a**2) + NU)
    assert (out[0, 0] - out[1, 0]) / 2 == pytest.approx(grows, rel=0.01)


def test_bracket_with_a_sharp_corner():
    """The bend of an L settles as the grid is refined, the stress in its sharp corner does
    not have to, and the peak is said to be at that corner."""
    outline = [[0, 0], [40, 0], [40, 10], [10, 10], [10, 40], [0, 40]]
    points, triangles = shapes.extrude(outline, 0, 8)
    push = np.array([0.0, -200.0, 0.0])
    hold = -push
    tip, top = np.array([40.0, 5, 4]), np.array([5.0, 40, 4])
    loads = [
        fe_part.Force("tip", "load", tip, None, push, np.zeros(3)),
        fe_part.Force("top", "load", top, None, hold, -np.cross(tip - top, push)),
    ]
    out = fe_part.analyse(points, triangles, loads, E, NU, finest=2.5)
    assert "at a sharp inner corner" in out.where
    assert np.linalg.norm(out.at[:2] - [10, 10]) < 3
    assert out.elsewhere < out.peak
    finer = fe_part.analyse(points, triangles, loads, E, NU, finest=2.5 / fe_part.FINER)
    away = np.array([[25.0, 10, 4], [25, 0, 4], [0, 25, 4]])
    moved = [np.linalg.norm(x.bent, axis=1).max() for x in (out, finer)]
    assert moved[0] == pytest.approx(moved[1], rel=0.04)
    # Mc/I halfway along the flat arm: 200 N * 15 mm on 8 by 10.
    sigma = 200 * 15 * 5 / (8 * 10**3 / 12)
    for x in (out, finer):
        near = np.linalg.norm(x.points[:, None] - away[None], axis=2).argmin(axis=0)
        assert x.stress[near[1]] == pytest.approx(sigma, rel=0.08)


def test_inside_and_spread_loads():
    points, triangles = shapes.ring(3, 8, 5, n=90)
    at = [np.linspace(-9, 9, 37), np.linspace(-9, 9, 37), np.linspace(-1, 6, 15)]
    inside = fe_mesh.inside_grid(points, triangles, *at)
    x, y, z = np.meshgrid(*at, indexing="ij")
    r = np.hypot(x, y)
    clear = (np.abs(r - 3) > 0.05) & (np.abs(r - 8) > 0.05) & (np.abs(z) > 0.01)
    clear &= np.abs(z - 5) > 0.01
    assert (inside == ((r > 3) & (r < 8) & (z > 0) & (z < 5)))[clear].all()

    faces = fe_mesh.faces(*fe_mesh.refine(points, triangles, 0.7))
    hole = fe_mesh.cylinder(faces, [0, 0, 2.5], [0, 0, 1])
    assert hole.hole and hole.radius == pytest.approx(3, rel=0.01)
    centre, force, moment = np.array([0, 0, 2.5]), np.array([40.0, 10, 7]), np.array([3.0, 8, 90])
    each = fe_mesh.spread(faces, hole, centre, [0, 0, 1], force, moment)
    assert each.sum(0) == pytest.approx(force)
    assert np.cross(faces.at[hole.which] - centre, each).sum(0) == pytest.approx(moment)


def test_a_twist_on_its_own_goes_round_a_hole():
    points, triangles = shapes.ring(5, 12, 6, n=60)
    loads = [
        fe_part.Force(
            "twist", "load", np.array([0, 0, 3.0]), None, np.zeros(3), np.array([0, 0, 500.0])
        ),
        fe_part.Force(
            "hold", "load", np.array([12.0, 0, 3]), None, np.array([0, -40.0, 0]), np.zeros(3)
        ),
    ]
    out = fe_part.analyse(points, triangles, loads, E, NU, finest=2.0)
    assert out.loads[0]["on"].startswith("the hole of")
    assert out.peak > 0


@pytest.mark.parametrize("radius, said", [(1.0, True), (15.0, False)])
def test_a_rounded_corner_too_small_for_the_boxes(radius, said):
    """Two grids can agree on a figure that is far too low in a small fillet."""
    turn = np.radians(np.linspace(270, 180, 13))
    arc = np.stack([np.cos(turn), np.sin(turn)], 1) * radius + 10 + radius
    outline = [[0, 0], [40, 0], [40, 10], *arc.tolist(), [10, 40], [0, 40]]
    points, triangles = shapes.extrude(outline, 0, 8)
    push = np.array([0.0, -200.0, 0.0])
    tip, top = np.array([40.0, 5, 4]), np.array([5.0, 40, 4])
    loads = [
        fe_part.Force("tip", "load", tip, None, push, np.zeros(3)),
        fe_part.Force("top", "load", top, None, -push, -np.cross(tip - top, push)),
    ]
    out = fe_part.analyse(points, triangles, loads, E, NU, finest=2.5)
    assert out.rounded == (pytest.approx(radius, rel=0.15) if said else None)
