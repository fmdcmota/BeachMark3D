import numpy as np
import pytest
from test_shape import area, checks, inside2, make, round_surfaces, solid

from beachmark3d.partdown.part import face_frame, read_part
from beachmark3d.partdown.shape import read_shape

# ---- faces and joint frames


@pytest.mark.parametrize("plane", ["xy", "xz", "yz"])
@pytest.mark.parametrize("role", ["top", "bottom", "start", "end"])
@pytest.mark.parametrize("down", ["false", "true"])
def test_face_frame_matches_the_drawn_hole(tmp_path, plane, role, down):
    path = make(
        tmp_path,
        f"sketch s on {plane}(3) {{ b = rect(60, 40) }}\np = extrude(s, 8, down: {down})\n"
        f"h = hole(p.{role}, at: [10, 5], d: 4, depth: 3)\n"
        f"frame f = place(p.{role}, at: [10, 5])",
    )
    made, part = read_shape(path), read_part(path, {})
    (surface,) = made.cylinders
    if role in ("top", "bottom") and plane != "xy":
        # A side face of the plate: where it is depends on the outline, which is not built here.
        assert "f" not in part.frames and "needs solid geometry" in part.failed["f"]
        return
    frame = part.frames["f"]
    # The drilled surface ends on the face, and runs along its normal.
    np.testing.assert_allclose(surface.origin + surface.axis * surface.end, frame.origin, atol=1e-9)
    np.testing.assert_allclose(surface.axis, frame.rot[:, 2], atol=1e-9)


def test_face_directions_on_upright_sketches(tmp_path):
    part = read_part(
        make(
            tmp_path,
            "sketch s on xz { b = rect(60, 40) }\np = extrude(s, 8)\n"
            "frame a = place(p.start, at: [10, 5])\nframe b = place(p.end, at: [10, 5])\n"
            "sketch t on yz { b = rect(60, 40) }\nq = extrude(t, -8)\n"
            "frame c = place(q.start, at: [10, 5])",
        ),
        {},
    )
    # xz runs to -y. Its start at y = 0 faces +y, where the face's x is world -x.
    for name, at in (("a", (-10, 0, 5)), ("b", (10, -8, 5))):
        np.testing.assert_allclose(part.frames[name].origin * 1000, at, atol=1e-9)
    # A negative height runs to -x, so the start is the cap at x = 0, facing +x (face x is +y).
    np.testing.assert_allclose(part.frames["c"].origin * 1000, (0, 10, 5), atol=1e-9)
    np.testing.assert_allclose(part.frames["c"].rot[:, 2], (1, 0, 0), atol=1e-9)


def test_face_frame_of_a_mirrored_sketch(tmp_path):
    part = read_part(make(tmp_path, "sketch s on xz { b = rect(60, 40) }\np = extrude(s, 8)"), {})
    before = face_frame(part, "p", "end", np.array([0.010, 0.005]))
    axes, *rest = part.caps["p"]
    for flip in ([-1, 1, 1], [1, -1, 1], [1, 1, -1]):
        part.caps["p"] = (axes * flip, *rest)
        after = face_frame(part, "p", "end", np.array([0.010, 0.005]))
        np.testing.assert_allclose(after.origin, before.origin * flip, atol=1e-12)
        np.testing.assert_allclose(after.rot[:, 0], before.rot[:, 0] * flip, atol=1e-12)


# ---- turned outlines


def test_part_turn_of_an_outline_on_the_negative_side(tmp_path):
    made = solid(
        tmp_path,
        "sketch s on xy { r = rect(4, 2, center: [0, -5]) }\n"
        "a = revolve(s, axis: x, angle: 90 deg)",
    )
    # Radius 4 to 6; a quarter turn from -y towards the sketch normal, +z.
    half = 5 * np.sqrt(0.5)
    checks(made, [(0, -half, half), (0, -0.1, 5)], [(0, -half, -half), (0, half, half)])


def test_turned_outline_with_both_sides_of_the_axis(tmp_path):
    outline = (
        "sketch s on xy { a = rect(2, 4, center: [-7, 0])\n b = rect(2, 4, center: [5, 10]) }\n"
    )
    made = solid(tmp_path, outline + "r = revolve(s, axis: y)")
    # Two whole rings about y: radius 6 to 8 at y -2..2, and 4 to 6 at y 8..12.
    checks(made, [(7, 0, 0), (-7, 0, 0), (0, 0, 7), (5, 10, 0), (-5, 10, 0)], [(5, 0, 0)])
    assert sorted((r, hole) for r, hole, _ in round_surfaces(made)) == [
        (4.0, True),
        (6.0, False),
        (6.0, True),
        (8.0, False),
    ]
    made = solid(tmp_path, outline + "r = revolve(s, axis: y, angle: 90 deg)")
    # As a hinge: the negative side rises towards +z while the positive side drops.
    half = np.sqrt(0.5)
    checks(
        made,
        [(-7 * half, 0, 7 * half), (5 * half, 10, -5 * half)],
        [(-7 * half, 0, -7 * half), (5 * half, 10, 5 * half), (7 * half, 0, 7 * half)],
    )


@pytest.mark.parametrize(
    "outline, radius",
    [("rect(10, 40)", 5.0), ("rect(11, 40, center: [2.5, 0])", 8.0)],  # -5..5 and -3..8
)
def test_turned_outline_across_the_axis_has_one_surface(tmp_path, outline, radius):
    made = solid(tmp_path, f"sketch s on xz {{ b = {outline} }}\nr = revolve(s, axis: y)")
    assert round_surfaces(made) == [(radius, False, [(0, 0, -20), (0, 0, 20)])]


# ---- rounded corners


def outline_of(tmp_path, outline):
    """The drawn outline of a plate 1 mm thick, and the gaps."""
    made = solid(tmp_path, f"sketch s on xy {{ b = {outline} }}\np = extrude(s, 1)")
    return made.tree["region"], [g.what for g in made.gaps]


def test_one_large_corner_keeps_its_radius(tmp_path):
    region, gaps = outline_of(
        tmp_path, "polygon([[0,0], [20,0], [20,5], [0,5]], corner: [0, 4, 0, 0])"
    )
    # 100 less one corner of radius 4: 100 - 16 (1 - pi / 4) = 96.57.
    assert area(region["points"]) == pytest.approx(96.566, rel=0.002) and not gaps


def test_round_keeps_a_small_hole(tmp_path):
    region, gaps = outline_of(tmp_path, "round(rect(40, 20) - circle(d: 4), 3)")
    plate, hole = region["of"]
    # Four corners of radius 3 come off: 800 - 9 (4 - pi) = 792.27. The hole stays.
    assert area(plate["points"]) == pytest.approx(792.274, rel=0.002)
    assert hole == {"op": "circle", "r": 2.0, "at": [0.0, 0.0]} and not gaps


def test_round_keeps_a_thin_arm(tmp_path):
    region, gaps = outline_of(tmp_path, "round(rect(20, 20) + rect(30, 3, center: [20, 0]), 2)")
    block, arm = region["of"]
    # The block's corners round: 400 - 4 (4 - pi) = 396.57. A 3 mm end cannot take radius 2.
    assert area(block["points"]) == pytest.approx(396.566, rel=0.002)
    assert area(arm["points"]) == pytest.approx(90)
    assert inside2(region, (34.9, 1.4)) and gaps == [
        "corners of round() that do not fit, or where outlines join"
    ]


def test_round_does_not_notch_where_outlines_join(tmp_path):
    region, gaps = outline_of(tmp_path, "round(rect(10, 10) + rect(10, 10, center: [10, 0]), 2)")
    assert inside2(region, (5, 4.9)) and not inside2(region, (-4.9, 4.9)) and gaps
    region, gaps = outline_of(tmp_path, "round(rect(20, 10) - rect(4, 4, center: [10, 0]), 1)")
    # The notch in the right side keeps its corners; the far corners still round.
    assert not inside2(region, (9, 0)) and not inside2(region, (-9.9, 4.9)) and gaps


def test_round_of_copies(tmp_path):
    region, gaps = outline_of(tmp_path, "round(repeat(rect(4, 4), at: [[0, 0], [10, 0]]), 1)")
    # Two squares apart, each 16 - (4 - pi) = 15.14.
    assert [area(r["points"]) for r in region["of"]] == pytest.approx([15.14] * 2, rel=0.01)
    assert not gaps
