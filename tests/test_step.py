"""Reading STEP files of our own, written as SolidWorks writes them."""

import math
import random

import numpy as np
import pytest
import step_files as ws

from beachmark3d.api import InputError
from beachmark3d.cad.solids import open_edges, solids, volume
from beachmark3d.cad.step import outline

FULL = ["halves", "loops", "seam"]


def read(text, chord=0.01):
    return solids(outline(text), chord=chord)


def check(part, exact, within=0.01):
    """Closed, nothing unread, facing out, and the right size. Closed alone is not enough."""
    assert part.gaps == []
    assert part.closed
    assert open_edges(part.triangles, len(part.points)) == 0
    assert volume(part.points, part.triangles) == pytest.approx(exact, rel=within)


SHAPES = {
    "plate": (ws.plate, (60, 40, 5), [(10, 10, 3), (45, 20, 4)]),
    "shaft with fillet and chamfer": (ws.shaft, 4, 7, 25, 5, 0.8, 0.5),
    "lever": (ws.lever, 50, 9, 4.1, 3.0, 6),
    "ball on a neck": (ws.ball_end, 6, 2.95, 14),
    "free-form top": (ws.wave, 40, 20, [6, 12, 2, 9]),
    "rod with a cross hole": (ws.drilled_rod, 5, 30, 2.0),
    "rational cylinder": (ws.nurbs_cylinder, 5, 20),
    "offset of a rational cylinder": (ws.nurbs_cylinder, 5, 20, 1.0),
    "offset cylinder": (ws.offset_cylinder, 5, 20, 1.5),
    "closed spline loft": (ws.closed_loft, 20, [5, 6, 5, 4, 5, 7, 5, 6]),
    "ellipse edge": (ws.slant, 5, 20),
    "cone to a point": (ws.cone, 5, 12),
    "ball in two halves": (ws.ball, 6, "lunes"),
    "ball cut at the equator": (ws.ball, 6, "caps"),
    "ball with one seam": (ws.ball, 6, "seam"),
    "ball with no edge": (ws.ball, 6, "vertex"),
    "voids": (ws.hollow, 30, 5),
    "rod bent half round": (ws.bent_rod, 20, 4),
    "whole ring": (ws.bent_rod, 20, 4, True),
    "turned spline": (ws.vase, [5, 9, 3, 6], 20),
    "turned line": (ws.vase, [8, 4], 10),
    "ellipse drawn along": (ws.oval, 8, 5, 12),
    "spline drawn along": (ws.swept_wave, 40, 20, [6, 12, 2, 9]),
    "bead": (ws.bead, 8, 3),
    "bead with a tilted axis": (ws.bead, 8, 3, (1, 2, 3)),
    "rounded block": (ws.rounded_box, (30, 20, 10), 3),
    "hollow of half a ball": (ws.dimple, 6, "caps"),
    "hollow of two quarter balls": (ws.dimple, 6, "quarters"),
    "countersink": (ws.countersunk, 3, 2),
    "free-form top written inwards": (ws.wave_turned, 40, 20, [6, 12, 2, 9]),
}


@pytest.mark.parametrize("full", FULL)
@pytest.mark.parametrize("name", SHAPES)
def test_each_shape_has_its_exact_volume(name, full):
    build, *args = SHAPES[name]
    text, exact = ws.one(build, *args, full=full)
    check(read(text)["part"], exact)


def test_a_rounded_block_whichever_way_the_corner_balls_point():
    turn = random.Random(3)
    for _ in range(12):
        tilt = [turn.gauss(0, 1) for _ in range(3)]
        text, exact = ws.one(ws.rounded_box, (30, 20, 10), 3, tilt)
        check(read(text)["part"], exact)


def test_the_error_falls_with_the_chord():
    text, exact = ws.one(ws.ball_end, 6, 2.95, 14)
    coarse, fine = (abs(volume(p.points, p.triangles) - exact) for p in
                    (read(text, c)["part"] for c in (0.05, 0.005)))  # fmt: skip
    assert fine < coarse / 4


def test_degrees():
    text, exact = ws.one(ws.cone, 5, 12, "deg")
    assert "DEGREE" in text
    check(read(text)["part"], exact)


def test_an_inch_part():
    w = ws.Writer()
    part, exact = ws.plate(w, "p", (2, 1, 0.25), [(1, 0.5, 0.2)], unit_name="inch")
    w.assembly("a", [(part, ws.V((1, 0, 0)), (0, 0, 1), (1, 0, 0))], "inch")
    tree = outline(w.text())
    check(solids(tree)["p"], exact * 25.4**3)
    assert tree.uses[0].frame.origin == pytest.approx([0.0254, 0, 0])


@pytest.mark.parametrize(("full", "swap", "own_rep"), [
    ("halves", False, False), ("loops", False, True), ("seam", True, False)])  # fmt: skip
def test_an_assembly(full, swap, own_rep):
    text, exact = ws.gripper(full, swap, own_rep)
    tree = outline(text)
    assert tree.name == "gripper"
    assert sorted(u.name for u in tree.uses) == [
        "base plate", "cover", "lever", "shaft[1]", "shaft[2]",
        "side.arm with ball.ball", "side.arm with ball.lever",
    ]  # fmt: skip
    assert set(tree.faces) == set(exact)
    deep = next(u for u in tree.uses if u.name == "side.arm with ball.lever")
    assert deep.part == "lever"
    assert deep.frame.origin * 1000 == pytest.approx([90, 30, 10])
    assert deep.frame.rot[:, 0] == pytest.approx([math.sqrt(3) / 2, 0.5, 0])
    knob = next(u for u in tree.uses if u.part == "ball")
    at = [90 + 50 * math.sqrt(3) / 2, 30 + 25, 10]
    assert knob.frame.origin * 1000 == pytest.approx(at)
    parts = solids(tree)
    for name, part in parts.items():
        check(part, exact[name])
    assert parts["base plate"].color == "#c9d1ed"
    assert parts["lever"].color is None


def test_cylinders_and_flats():
    text, _ = ws.one(ws.lever, 50, 9, 4.1, 3.0, 6)
    part = read(text)["part"]
    found = sorted((round(c.radius, 3), c.hole, round(c.share, 2)) for c in part.cylinders)
    assert found == [(3.0, True, 1.0), (4.1, True, 1.0), (9.0, False, 0.5), (9.0, False, 0.5)]
    for c in part.cylinders:
        assert c.end - c.start == pytest.approx(6)
    for flat in part.flats:
        a, b, c = flat.corners.transpose(1, 0, 2)
        normals = np.cross(b - a, c - a)
        assert (normals @ flat.normal >= -1e-9).all()
        assert np.allclose(part.points[part.triangles[flat.first : flat.first + flat.count]],
                           flat.corners)  # fmt: skip
        assert np.allclose((flat.corners - flat.origin) @ flat.normal, 0)


def test_a_part_of_plain_extrusion_is_described():
    text, _ = ws.one(ws.plate, (60, 40, 5), [(10, 10, 3), (45, 20, 4)])
    node = read(text)["part"].node
    assert node["op"] == "extrude" and node["height"] == 5
    holes = node["region"]["of"][1:]
    assert sorted(h["r"] for h in holes) == [3, 4]
    assert read(ws.one(ws.shaft, 4, 7, 25, 5, 0.8, 0.5)[0])["part"].node is None


def test_names_with_quotes_semicolons_and_accents():
    w = ws.Writer()
    part, _ = ws.plate(w, "Jo''s; plate \\X2\\00E9\\X0\\ #1=(", (10, 10, 2), [])
    w.assembly("a", [(part, ws.V((0, 0, 0)), (0, 0, 1), (1, 0, 0))])
    text = w.text().replace("DATA;", "DATA;\n/* a note; with 'a quote */")
    assert [u.name for u in outline(text).uses] == ["Jo's; plate é #1=("]


def test_a_face_that_cannot_be_read_is_covered_and_named():
    text, exact = ws.one(ws.ball_end, 6, 2.95, 14)
    part = read(text.replace("SPHERICAL_SURFACE", "UNHEARD_OF_SURFACE"))["part"]
    assert part.gaps == [("1 face (unheard of surface) could not be read",
                          "closed with flat covers, so it is not weighed")]  # fmt: skip
    assert part.closed and part.node is None
    assert volume(part.points, part.triangles) < 0.6 * exact


def test_an_edge_that_cannot_be_read():
    text, _ = ws.one(ws.wave, 40, 20, [6, 12, 2, 9])
    part = read(text.replace("B_SPLINE_CURVE_WITH_KNOTS", "UNHEARD_OF_CURVE"))["part"]
    assert part.gaps and "unheard of curve" in part.gaps[0][0]


def test_leaving_parts_out():
    text, _ = ws.gripper()
    told = []
    parts = solids(outline(text), leave_out=["shaft", "cover"],
                   tell=lambda share, words: told.append((share, words)))  # fmt: skip
    assert set(parts) == {"base plate", "lever", "ball"}
    assert told[-1][0] == 1.0 and any("of 3" in words for _, words in told)


def refused(text) -> str:
    with pytest.raises(InputError) as error:
        solids(outline(text))
    message = str(error.value)
    assert "Traceback" not in message and message.endswith((".", ")"))
    return message


def test_not_a_step_file():
    assert "not a STEP file" in refused("solid thing\nfacet normal 0 0 1\n")
    assert "not a STEP file" in refused("")


def test_a_file_cut_off():
    text, _ = ws.gripper()
    for share in (0.5, 0.97):
        assert "cut off" in refused(text[: int(len(text) * share)])


def test_a_file_with_a_hole_in_it():
    text, _ = ws.one(ws.lever, 50, 9, 4.1, 3.0, 6)
    lines = text.split("\n")
    turn = random.Random(1)
    for _ in range(30):
        cut = lines.copy()
        del cut[turn.randrange(8, len(cut) - 4)]
        try:
            for part in solids(outline("\n".join(cut))).values():
                assert part.gaps or volume(part.points, part.triangles) > 0
        except InputError:
            pass


def test_scrambled_numbers_end_in_words():
    text, _ = ws.gripper()
    turn = random.Random(2)
    head, data = text.split("DATA;")
    for _ in range(40):
        spoilt = list(data)
        for _ in range(20):
            at = turn.randrange(len(spoilt) - 40)
            if spoilt[at].isdigit():
                spoilt[at] = turn.choice("0123456789")
        try:
            solids(outline(head + "DATA;" + "".join(spoilt)))
        except InputError:
            pass


def step(*lines) -> str:
    return "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\n" + "\n".join(lines) + (
        "\nENDSEC;\nEND-ISO-10303-21;\n")  # fmt: skip


def test_only_surfaces():
    w = ws.Writer()
    w.add("SHELL_BASED_SURFACE_MODEL ( 'NONE', ( ) )")
    assert "only surfaces" in refused(w.text())


def test_parts_in_other_files():
    text, _ = ws.gripper()
    text = step("#1 = DOCUMENT_FILE ( 'lever.stp', '', '', #2, '', $ ) ;")
    assert "other STEP files" in refused(text)


def test_nothing_in_it():
    assert "No solid" in refused(step("#1 = APPLICATION_CONTEXT ( 'x' ) ;"))


def test_a_mirrored_copy_is_refused_by_name():
    text, _ = ws.gripper()
    text = text.replace("ITEM_DEFINED_TRANSFORMATION", "CARTESIAN_TRANSFORMATION_OPERATOR_3D")
    assert "mirrored" in refused(text)


def test_an_assembly_that_doubles_for_ever():
    w = ws.Writer()
    part = ws.plate(w, "p", (1, 1, 1), [])[0]
    for n in range(40):
        part = w.assembly(f"a{n}", [(part, ws.V((x, 0, 0)), (0, 0, 1), (1, 0, 0)) for x in (0, 2)])
    assert "more than" in refused(w.text())


def test_a_spline_that_asks_for_all_the_memory():
    text, _ = ws.one(ws.wave, 40, 20, [6, 12, 2, 9])
    for huge in ("( 2000000000, 2000000000 )", "( 4, -4 )"):
        part = read(text.replace("( 4, 4 )", huge))["part"]
        assert "knots" in part.gaps[0][0]


def test_sizes_that_ask_for_all_the_memory():
    text, _ = ws.one(ws.plate, (60, 40, 5), [(10, 10, 3)])
    assert "outside any machine" in refused(text.replace("60.000000000000000000", "6.0E+300"))
    part = read(text.replace(", 3.000000000000000000 )", ", 1.0E+300 )"))["part"]
    assert part.gaps


def test_many_brackets():
    text = step("#1 = PRODUCT_DEFINITION_SHAPE " + "(" * 100000 + ") ;")
    assert "damaged" in refused(text)


def test_five_hundred_parts():
    w = ws.Writer()
    block = ws.plate(w, "block", (4, 4, 2), [(2, 2, 1)])
    uses = [(block[0], ws.V((5 * (n % 25), 5 * (n // 25), 0)), (0, 0, 1), (1, 0, 0))
            for n in range(500)]  # fmt: skip
    w.assembly("tray", uses)
    tree = outline(w.text())
    assert len(tree.uses) == 500 and len({u.name for u in tree.uses}) == 500
    check(solids(tree)["block"], block[1])


def test_a_copy_placed_as_a_mapped_item():
    w = ws.Writer()
    (_, rep, origin), exact = ws.plate(w, "block", (10, 8, 2), [(5, 4, 1)])
    at = w.place((100, 0, 0), (1, 0, 0), (0, 1, 0))
    source = w.add(f"REPRESENTATION_MAP ( #{origin}, #{rep} )")
    item = w.add(f"MAPPED_ITEM ( 'NONE', #{source}, #{at} )")
    mine = w.add(f"SHAPE_REPRESENTATION ( 'holder', ( #{item} ), #{w.context()} )")
    w.product("holder", mine)
    # The block itself is then no product of its own.
    text = w.text().replace("PRODUCT_DEFINITION ( 'UNKNOWN'", "PRODUCT_WAS ( 'UNKNOWN'", 1)
    tree = outline(text)
    part = solids(tree)["holder"]
    check(part, exact)
    assert [part.points.min(0)[0], part.points.max(0)[0]] == pytest.approx([100, 102])
    assert np.ptp(part.points, axis=0) == pytest.approx([2, 10, 8])


def test_solids_with_no_products():
    w = ws.Writer()
    _, exact = ws.plate(w, "block", (10, 8, 2), [])
    text = w.text().replace("PRODUCT_DEFINITION (", "PRODUCT_WAS (")
    check(read(text)["block"], exact)


def test_two_loops_that_meet_in_one_point():
    w = ws.Writer()
    (part, exact) = ws.plate(w, "p", (20, 10, 2), [(5, 5, 5)])
    w.assembly("a", [(part, ws.V((0, 0, 0)), (0, 0, 1), (1, 0, 0))])
    for p in solids(outline(w.text())).values():
        assert p.gaps or volume(p.points, p.triangles) == pytest.approx(exact, rel=0.01)
