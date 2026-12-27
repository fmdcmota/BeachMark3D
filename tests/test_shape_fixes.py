import json

import numpy as np
import pytest
from test_shape import area, checks, inside2, make, round_surfaces, shape, solid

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


# ---- draft


def extents(section):
    """The size of the first loop of a loft section."""
    loop = np.array(section["loops"][0])
    return loop.max(0) - loop.min(0)


def test_draft_moves_every_side_in_by_the_same(tmp_path):
    made = solid(tmp_path, "sketch s on xy { r = rect(40, 10) }\np = extrude(s, 10, draft: 10 deg)")
    bottom, top = made.tree["sections"]
    # Each side moves 10 tan 10 = 1.7633: 40 x 10 becomes 36.47 x 6.47.
    np.testing.assert_allclose(extents(bottom), (40, 10))
    np.testing.assert_allclose(extents(top), (36.473, 6.473), atol=1e-3)


def test_draft_keeps_a_hole_where_it_is(tmp_path):
    made = solid(
        tmp_path,
        "sketch s on xy { r = rect(40, 40) - circle(d: 10, center: [12, 0]) }\n"
        "p = extrude(s, 10, draft: 5 deg)",
    )
    for section, inset in zip(made.tree["sections"], (0, 0.87489), strict=True):
        hole = np.array(section["loops"][1])
        np.testing.assert_allclose(hole.mean(0), (12, 0), atol=1e-4)
        # The hole widens as the material around it narrows.
        np.testing.assert_allclose(np.linalg.norm(hole - (12, 0), axis=1), 5 + inset, atol=1e-4)


def test_draft_of_a_pocket_and_both_ways(tmp_path):
    made = solid(
        tmp_path,
        "sketch s on xy { r = rect(40, 40) }\nplate = extrude(s, 10)\n"
        "sketch t on xy(10) { r = rect(20, 10) }\np = cut(t, depth: 5, draft: 45 deg)",
    )
    # 5 deep at 45 degrees: the floor at z = 5 is 10 by 0.
    checks(made, [(0, 4, 5.2), (6, 0, 5.1), (9.95, 0, 9.9)], [(9.8, 0, 9.9), (4, 0, 5.1)])
    made = solid(
        tmp_path,
        "sketch s on xy { r = rect(10, 10) }\np = extrude(s, 4, both: true, draft: 45 deg)",
    )
    # Narrows by 2 a side towards z = -2 and towards z = 2.
    checks(made, [(4.8, 0, 0), (2.9, 0, 1.9), (2.9, 0, -1.9)], [(3.2, 0, 1.9), (3.2, 0, -1.9)])


@pytest.mark.parametrize(
    "outline",
    [
        "rect(40, 3)",  # the narrow sides meet before the top
        "rect(10, 10) + rect(10, 10, center: [10, 0])",  # joined outlines
        "rect(40, 40, corner: 1)",  # corners tighter than the inset
    ],
)
def test_draft_that_cannot_be_said_is_drawn_straight(tmp_path, outline):
    made = shape(tmp_path, f"sketch s on xy {{ b = {outline} }}\np = extrude(s, 10, draft: 10 deg)")
    assert made.tree["op"] == "extrude" and not made.complete
    assert [(g.what, g.effect) for g in made.gaps] == [
        ("tilted faces (draft) on 'p'", "drawn with straight sides")
    ]


# ---- copies


BOSS = (
    "sketch s on xy { b = rect(20, 20, center: [12, 0]) }\nbody = extrude(s, 10)\n"
    "sketch q on xy(10) { c = circle(d: 8, center: [12, 0]) }\nboss = extrude(q, 5)\n"
)


@pytest.mark.parametrize(
    "copy",
    ["mirror(f, across: yz)", "repeat(f, count: 2, by: [40, 0, 0])", "spin(f, count: 4)"],
)
@pytest.mark.parametrize("edge", ["fillet", "chamfer"])
def test_a_copied_fillet_adds_nothing(tmp_path, copy, edge):
    made = shape(tmp_path, BOSS + f"f = {edge}(edges(body.top), 1)\nm = {copy}\nn = {copy}")
    json.dumps(made.tree)
    assert made.complete and made.tree["of"][1]["id"] == "boss" and len(made.tree["of"]) == 2
    assert "copies of rounded or bevelled edges" in [g.what for g in made.gaps]


def test_features_beside_a_copied_fillet_are_still_copied(tmp_path):
    made = shape(
        tmp_path, BOSS + "f = fillet(edges(body.top), 1)\nm = mirror([boss, f], across: yz)"
    )
    json.dumps(made.tree)
    checks(made, [(-12, 0, 14), (12, 0, 14)], [(-12, 0, 5)])


def test_a_mirrored_half_does_not_hold_itself(tmp_path):
    made = solid(
        tmp_path,
        BOSS + "half = split(by: yz(40), half: 2)\nm = mirror(half, across: yz)",
    )
    json.dumps(made.tree)
    checks(made, [(-12, 0, 14), (12, 0, 14)], [(0, 15, 5)])


@pytest.mark.parametrize(
    "copy",
    [
        "repeat(h{a}, count: 2, by: [{i}, 0, 0])",
        "union(h{a}, h{a})",
        "mirror(h{a}, across: yz({i}))",
    ],
)
def test_chained_copies_stop_at_a_limit(tmp_path, copy):
    chain = "".join(f"h{i} = {copy.format(a=i - 1, i=i)}\n" for i in range(1, 30))
    made = shape(tmp_path, BOSS + "h0 = hole(body.top, at: [12, 0], d: 1)\n" + chain)
    # Doubling 29 times over would be 500 million holes.
    assert not made.complete and "too many copies" in made.gaps[0].effect
    assert len(json.dumps(made.tree)) < 2_000_000


# ---- holes, filled fields, strokes and cuts

PLATE = "sketch s on xy { b = rect(40, 20) }\nblock = extrude(s, 10)\n"


def spans(made):
    """The z range of each round surface, in mm."""
    return [[z for *_, z in ends] for _, _, ends in round_surfaces(made)]


def test_hole_from_a_frame_below_the_surface_is_open_above(tmp_path):
    frame = PLATE + "frame f = place(origin: [0, 0, 6], z: [0, 0, 1])\n"
    made = solid(tmp_path, frame + "h = hole(f, at: [0, 0], d: 4, depth: 3)")
    # From z = 3 to the top at 10: pi 4 7 = 88 mm3.
    checks(made, [(0, 0, 2.9)], [(0, 0, 3.1), (0, 0, 8), (0, 0, 9.9)])
    assert spans(made) == [[3, 10]]
    made = solid(tmp_path, frame + "h = hole(f, at: [0, 0], d: 4)")
    checks(made, [], [(0, 0, 0.1), (0, 0, 9.9)])
    assert spans(made) == [[0, 10]]
    made = solid(tmp_path, frame + "h = hole(f, at: [0, 0], d: 4, depth: 3, countersink_d: 8)")
    checks(made, [(3, 0, 3.5)], [(3, 0, 8), (0, 0, 8)])


def test_hole_on_a_face_starts_at_the_face(tmp_path):
    made = solid(tmp_path, PLATE + "h = hole(block.bottom, at: [0, 0], d: 4, depth: 3)")
    assert spans(made) == [[0, 3]]


def places(tmp_path, field, spread):
    made = solid(
        tmp_path,
        f"sketch s on xy {{ f = {field}\n v = repeat(circle(r: 0.3), at: spread(f, {spread})) }}\n"
        "p = extrude(s, 1)",
    )
    return sorted(tuple(np.round(c.origin[:2] * 1000, 3) + 0.0) for c in made.cylinders)


def test_staggered_rows_are_odd_in_number(tmp_path):
    found = places(tmp_path, "rect(40, 14)", "step: 4, margin: 1, stagger: true")
    # 12 mm of height fits 4 rows 3.46 apart; 3 are used: 10, 9 and 10 places.
    assert len(found) == 29 and sorted({y for _, y in found}) == [-3.464, 0, 3.464]


def test_filled_field_stays_inside_rounded_corners(tmp_path):
    found = places(tmp_path, "rect(16, 12, corner: 5)", "step: 2, margin: 1")
    # 8 by 6 places in the 14 by 10 box. The arc centres are at (3, 1), so with 4 mm left
    # (7, 5) and (7, 3) and (5, 5) are too far out: 3 at each corner.
    assert len(found) == 48 - 12
    assert (7.0, 1.0) in found and (5.0, 3.0) in found and (5.0, 5.0) not in found


def stroke(tmp_path, steps, version=3):
    path = tmp_path / "stroke.part"
    path.write_text(
        f'partdown {version}\npart "t" {{\nsketch s on xy {{ b = stroke({steps}, width: 4) }}\n'
        "p = extrude(s, 1)\n}\n"
    )
    return read_shape(path)


def test_stroke_of_several_pieces_has_square_ends_and_pointed_corners(tmp_path):
    made = stroke(tmp_path, "[[0,0], [20,0], [20,20]]")
    # Width 4 along a 40 mm centre line: 160 mm2.
    pieces = made.tree["region"]["of"]
    assert sum(area(p["points"]) for p in pieces) == pytest.approx(160) and not made.gaps
    checks(made, [(21.9, -1.9, 0.5), (0.1, 0, 0.5)], [(-0.1, 0, 0.5), (20, 20.1, 0.5)])
    # Partdown 2 strokes keep their round ends.
    checks(stroke(tmp_path, "[[0,0], [20,0], [20,20]]", 2), [(-1.5, 0, 0.5)], [])


def test_stroke_that_doubles_back_keeps_round_ends(tmp_path):
    made = stroke(tmp_path, "[[0,0], [20,0], [0,1]]")
    assert [g.effect for g in made.gaps] == ["drawn with round ends and corners"]
    checks(made, [(21.5, 0, 0.5)], [])


@pytest.mark.parametrize("depth, gaps", [("depth: 4, down: true", 1), ("depth: 4", 0)])
def test_down_on_a_cut_with_a_depth_is_reported(tmp_path, depth, gaps):
    made = solid(
        tmp_path, PLATE + f"sketch a on xy(10) {{ c = circle(d: 8) }}\nk = cut(a, {depth})"
    )
    assert len(made.gaps) == gaps
    checks(made, [(0, 0, 5.9)], [(0, 0, 6.1)])


# ---- outlines and steps that double

SQUARE = "rect(1, 1)"


@pytest.mark.parametrize(
    "outline",
    [
        "a{p} + a{p}",
        "a{p} - a{p}",
        "a{p} & a{p}",
        "offset(a{p} + a{p}, 0.01)",
        "mirror(a{p}, across: x) + a{p}",
        "move(a{p}, by: [1, 0]) + turn(a{p}, 10)",
        "repeat(a{p}, at: [[0, 0], [1, 0]])",
        "spin(a{p}, count: 3)",
    ],
)
@pytest.mark.parametrize("first", [SQUARE, "gear(60, module: 1)"])
def test_doubling_outlines_stop_at_a_limit(tmp_path, outline, first):
    lines = [f"a{i} = " + outline.format(p=i - 1) for i in range(1, 30)]
    body = "sketch s on xy {{ a0 = {}\n{} }}\np = extrude(s, 1)".format(first, "\n".join(lines))
    made = shape(tmp_path, body)
    assert not made.complete and "too many copies" in made.gaps[0].effect


def doubled(times):
    return "\n".join(f"a{i + 1} = a{i} + a{i}" for i in range(times))


def test_loose_outlines_count_together(tmp_path):
    loose = "\n".join(f"b{i} = move(a11, by: [{i}, 0])" for i in range(10))
    body = f"sketch s on xy {{ a0 = circle(d: 1)\n{doubled(11)}\n{loose} }}\np = extrude(s, 1)"
    made = shape(tmp_path, body)
    assert not made.complete and "too many copies" in made.gaps[0].effect


def test_many_solids_from_a_large_outline_stop_at_a_limit(tmp_path):
    steps = "\n".join(f"p{i} = extrude(s, 1)" for i in range(30))
    made = shape(tmp_path, f"sketch s on xy {{ a0 = {SQUARE}\n{doubled(12)} }}\n{steps}")
    # 4096 squares each: four solids fit under 20 000.
    assert [g.effect for g in made.gaps].count(
        "left out of the drawing: there are too many copies"
    ) == 26


def test_copies_that_move_nothing_stop_at_a_limit(tmp_path):
    chain = "".join(
        f"h{i} = repeat(h{i - 1} + h{i - 1}, count: 1, by: [1, 0, 0])\n" for i in range(1, 30)
    )
    made = shape(tmp_path, BOSS + "h0 = hole(body.top, at: [12, 0], d: 1)\n" + chain)
    assert not made.complete and "too many copies" in made.gaps[0].effect
