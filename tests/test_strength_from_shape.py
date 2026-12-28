"""Imported parts checked from their shape: worked examples, and what cannot be said."""

import numpy as np
import pytest
from mesh_parts import four_bar, plate
from test_import import ask, decide, reader, setup  # noqa: F401  (reader is a fixture)
from test_member import bar

from beachmark3d.cad.cuts import Solid
from beachmark3d.checks.member import (
    link_buckling,
    link_fatigue,
    link_yield,
    shape_buckling,
    shape_fatigue,
    shape_yield,
)
from beachmark3d.model import Joint
from beachmark3d.results import NotAssessed


def prism(outline, low, high):
    """(points in mm, triangles) of a flat outline [(x, y)], drawn anticlockwise, from z = low
    to high. Its ends are cut into triangles ear by ear."""
    outline = np.array(outline, float)
    n = len(outline)

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    left, ears = list(range(n)), []
    while len(left) > 2:
        for k, i in enumerate(left):
            h, j = left[k - 1], left[(k + 1) % len(left)]
            a, b, c = outline[[h, i, j]]
            inside = any(
                min(cross(a, b, p), cross(b, c, p), cross(c, a, p)) >= 0
                for p in outline[[m for m in left if m not in (h, i, j)]]
            )
            if cross(a, b, c) > 0 and not inside:
                ears.append((h, i, j))
                del left[k]
                break
        else:
            raise AssertionError("no ear")
    points = np.array([(x, y, z) for z in (low, high) for x, y in outline])
    triangles = [(c, b, a) for a, b, c in ears] + [(a + n, b + n, c + n) for a, b, c in ears]
    for i in range(n):
        j = (i + 1) % n
        triangles += [(i, j, j + n), (i, j + n, i + n)]
    return points, np.array(triangles)


# A link whose back, 10 wide and 5 thick, runs 15 mm beside the line of its two pins.
C_LINK = prism(
    [(-5, -5), (5, -5), (5, 10), (55, 10), (55, -5), (65, -5), (65, 20), (-5, 20)], -2.5, 2.5
)


def shaped(mesh, at_start, at_end, length=0.1, turn=None, **kw):
    """`bar` with `mesh` as the drawn shape of the arm, all turned by `turn` in its own axes."""
    ctx, member = bar(at_start, at_end, length=length, **kw)
    member.kind, member.dims = "shape", {}
    turn = np.eye(3) if turn is None else turn
    points, triangles = mesh
    ctx.mech.bodies["arm"].mesh = (np.asarray(points) @ turn.T, triangles)
    for name in ("a", "b"):
        ctx.motion.joint_pos[name] = ctx.motion.joint_pos[name] @ turn.T
        ctx.motion.joint_rot[name] = turn @ ctx.motion.joint_rot[name]
    return ctx, member


def pulled(mesh, pull, **kw):
    return shaped(mesh, [-pull, 0, 0, 0, 0, 0], [pull, 0, 0, 0, 0, 0], **kw)


def test_the_cut_of_a_bar_and_of_a_bar_through_its_hole():
    part = plate("bar", 50, 12, 5, [4.0])  # 50 long with a hole of 4 at the middle
    solid = Solid(part.points, part.triangles)
    assert solid.gap() is None
    whole = solid.cut(10.0)
    assert whole.area == pytest.approx(60)
    assert whole.second[0, 0] == pytest.approx(720)
    assert whole.second[1, 1] == pytest.approx(125)
    assert whole.second[0, 1] == pytest.approx(0, abs=1e-9)
    assert (whole.pieces, whole.holes) == (1, 0)
    holed = solid.cut(25.0)
    assert holed.area == pytest.approx(40)
    assert holed.second[0, 0] == pytest.approx((12**3 - 4**3) * 5 / 12, rel=1e-3)
    assert holed.pieces == 2


def test_a_tapered_lever_is_not_most_loaded_at_its_root():
    # 8 wide at the load and 20 at the root 60 away, 6 thick, 20 N across the end.
    lever = prism([(0, -4), (60, -10), (60, 10), (0, 4)], -3, 3)
    ctx, member = shaped(lever, [0, 20, 0, 0, 0, 0], [0, -20, 0, 0, 0, 1.2], length=0.06)
    mode = shape_yield(ctx, member)
    assert mode.figures["section stress"][0] == pytest.approx(3.125e6, rel=0.01)
    assert mode.cut["at"][0] == pytest.approx(0.040, abs=0.003)


DIRECTIONS = [
    np.eye(3),
    np.diag([-1.0, 1, -1]),
    np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]]),
    np.array([[0.0, 1, 0], [-1, 0, 0], [0, 0, 1]]),
    np.array([[0.0, 0, -1], [0, 1, 0], [1, 0, 0]]),
    np.array([[0.0, 0, 1], [0, 1, 0], [-1, 0, 0]]),
]


@pytest.mark.parametrize("turn", DIRECTIONS)
@pytest.mark.parametrize("pull", [50.0, -50.0])
def test_a_c_shaped_link_bends_as_it_is_pulled(turn, pull):
    ctx, member = pulled(C_LINK, pull, length=0.06, turn=turn)
    mode = shape_yield(ctx, member)
    # 50/50 + 50 x 15 x 5 / 416.7 = 10 MPa; a straight bar would have 1.
    assert mode.figures["section stress"][0] == pytest.approx(10e6, rel=0.01)
    assert mode.figures["bend factor"][0] == pytest.approx(1.2)
    assert mode.reserve[0] == pytest.approx(350 / 12, rel=0.01)
    assert "most loaded" in mode.said
    assert (shape_buckling(ctx, member) is None) == (pull > 0)


def test_the_inner_side_of_a_pulled_c_link_is_in_tension():
    from beachmark3d.checks.member import _prepared, _stress

    ctx, member = pulled(C_LINK, 50.0, length=0.06)
    loads, shape, _ = _prepared(ctx.at_peaks(), member)
    i = int(np.argmin(np.abs(shape.x - 0.03)))
    sigma = _stress(shape, i, slice(1))[0][0, 0]
    assert shape.cuts[i].centre[0] == pytest.approx(0.015)
    inner = shape.cuts[i].corners[:, 0] < 0  # towards the line of the pins
    assert sigma[inner] == pytest.approx(10e6, rel=0.01)
    assert sigma[~inner] == pytest.approx(-8e6, rel=0.01)


@pytest.mark.parametrize("pull", [1000.0, -1000.0])
def test_a_straight_bar_is_the_same_as_a_link(pull):
    box = prism([(-5, -5), (105, -5), (105, 5), (-5, 5)], -2.5, 2.5)
    ctx, member = pulled(box, pull)
    mode = shape_yield(ctx, member)
    plain_ctx, plain = bar([-pull, 0, 0, 0, 0, 0], [pull, 0, 0, 0, 0, 0])
    assert mode.reserve[0] == pytest.approx(link_yield(plain_ctx, plain).reserve[0], rel=0.01)
    if pull < 0:
        thin = link_buckling(plain_ctx, plain).reserve[0]
        assert shape_buckling(ctx, member).reserve[0] == pytest.approx(thin, rel=0.01)
    cracks = link_fatigue(plain_ctx, plain).reserve[0]
    assert shape_fatigue(ctx, member).reserve[0] == pytest.approx(cracks, rel=0.01)


def test_a_load_through_a_pin_held_in_the_part():
    """The joint that turns is on a pin that "No movement" holds in the part."""
    ctx, member = pulled(C_LINK, 50.0, length=0.06)
    whole = shape_yield(ctx, member)
    ctx, member = pulled(C_LINK, 50.0, length=0.06)
    ctx.mech.joints["b"] = Joint("b", "revolute", "peg", "tip")
    ctx.mech.joints["held"] = Joint("held", "fixed", "arm", "peg")
    held = shape_yield(ctx, member)
    assert held.reserve[0] == pytest.approx(whole.reserve[0])


def test_a_mesh_with_a_gap_is_not_assessed():
    points, triangles = C_LINK
    ctx, member = pulled((points, triangles[:-1]), 50.0, length=0.06)
    found = shape_yield(ctx, member)
    assert isinstance(found, NotAssessed)
    assert "not closed" in found.reason
    assert shape_fatigue(ctx, member) is None and shape_buckling(ctx, member) is None


def test_two_solids_are_not_one_part():
    points, triangles = C_LINK
    other = (np.vstack([points, points + [0, 0, 20]]), np.vstack([triangles, triangles + 16]))
    ctx, member = pulled(other, 50.0, length=0.06)
    assert "2 separate solids" in shape_yield(ctx, member).reason


def test_a_third_loaded_joint_is_not_assessed():
    ctx, member = pulled(C_LINK, 50.0, length=0.06)
    ctx.mech.joints["c"] = Joint("c", "revolute", "arm", "other")
    ctx.motion.joint_pos["c"] = ctx.motion.joint_pos["a"] + [0.03, 0.015, 0]
    ctx.motion.joint_rot["c"] = ctx.motion.joint_rot["a"]
    ctx.motion.reaction["c"] = ctx.motion.reaction["a"]
    assert "three or more joints" in shape_yield(ctx, member).reason


def test_a_plate_is_not_a_bar():
    wide = prism([(-5, -60), (65, -60), (65, 60), (-5, 60)], -1, 1)
    ctx, member = pulled(wide, 50.0, length=0.06)
    assert "plate" in shape_yield(ctx, member).reason


def test_twist_that_matters_where_the_section_is_no_rectangle():
    flat = prism([(-5, -10), (105, -10), (105, 10), (-5, 10)], -1, 1)  # 10 to 1
    ctx, member = shaped(flat, [0, 0, 0, 1, 0, 0], [0, 0, 0, -1, 0, 0])
    assert "twisted" in shape_yield(ctx, member).reason


def test_a_hole_through_the_part_raises_the_stress_for_cracking_only():
    from beachmark3d.partdown.shape import Cylinder

    bar_with_hole = plate("bar", 100, 12, 5, [4.0])
    for hole in ([], [Cylinder(np.array([0.05, 0.006, 0]), np.array([0, 0, 1.0]), 0.002, 0, 0.005,
                               True, "imported")]):  # fmt: skip
        ctx, member = pulled((bar_with_hole.points - [0, 6, 2.5], bar_with_hole.triangles), 600.0)
        for c in hole:
            c.origin = c.origin - [0, 0.006, 0.0025]
        ctx.mech.bodies["arm"].cylinders = hole
        mode = shape_fatigue(ctx, member)
        if hole:  # 600 N on 40 mm2, twice
            assert mode.figures["stress factor"][0] == pytest.approx(2)
            assert mode.reserve[0] == pytest.approx(450 / 30, rel=0.01)
            assert shape_yield(ctx, member).reserve[0] == pytest.approx(350 / 15, rel=0.01)


def test_an_imported_four_bar_is_offered_and_checked(reader):  # noqa: F811
    """Import, joints accepted with the pins held in the bars, and the coupler tested."""
    reader(four_bar())
    found = ask("import", {"name": "bars.step", "text": "x"})
    done = decide(found, "frame")
    files = done["files"]
    offered = ask("open", {"files": files, "main": "bars.json"})["draft"]["part"]
    assert {n: t["type"] for n, t in offered.items()} == {
        n: "shape" for n in ("crank", "coupler", "rocker")
    }
    assert {offered["coupler"]["from"], offered["coupler"]["to"]} == {
        "crank on pin b",
        "rocker on pin c",
    }
    _, case = setup(done)
    case["no_external_load"] = False
    case["load"] = [
        {"body": "rocker", "force": "20 N", "at": ["60 mm", "6 mm", "2.5 mm"],
         "direction": "against_motion"}
    ]  # fmt: skip
    case["part"]["coupler"] |= offered["coupler"] | {"layers": "z"}
    ran = ask("run", {"files": files, "main": "bars.json", "loadcase": case, "samples": 100})
    ids = [k for k in ran["places"] if k.startswith("coupler.")]
    assert sorted(ids) == ["coupler.buckling", "coupler.fatigue", "coupler.yield"]
    cut = ran["places"]["coupler.yield"]["cut"]
    assert len(cut) == 1 and len(cut[0]) == 4  # a rectangle of 12 by 5
    sides = np.ptp(np.array(cut[0]), axis=0)
    assert np.hypot(*sides[:2]) == pytest.approx(12, rel=0.01)
    assert sides[2] == pytest.approx(5, rel=0.01)
