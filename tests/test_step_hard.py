"""Shapes and files that were once read wrongly without a word, and ones that never ended."""

import math
import random
import re
import time

import numpy as np
import pytest
import step_files as ws
from test_step import check, read

from beachmark3d.cad import curves, flat
from beachmark3d.cad.solids import solids, volume
from beachmark3d.cad.step import outline


def leans(seed, count=12):
    turn = random.Random(seed)
    return [[turn.gauss(0, 1) for _ in range(3)] for _ in range(count)]


@pytest.mark.parametrize("cut", [{"hole": 8}, {"top": 8}, {"top": 9.17, "bottom": 9.17}])
def test_a_cut_ball_whichever_way_its_own_axis_leans(cut):
    for lean in leans(1):
        text, exact = ws.one(ws.cut_ball, 10, lean, **cut)
        check(read(text)["part"], exact, 0.005)


@pytest.mark.parametrize("count", [5, 35, 45, 70, 200])
def test_a_tube_with_many_windows(count):
    text, exact = ws.one(ws.slotted_tube, count, phase=0.137 * count % 1)
    check(read(text)["part"], exact, 0.002)


@pytest.mark.parametrize("count, rows", [(5, 2), (6, 2), (9, 4), (30, 3)])
def test_windows_that_no_straight_cut_misses(count, rows):
    for phase in (0.0, 0.31, 0.77):
        text, exact = ws.one(ws.slotted_tube, count, rows=rows, phase=phase, shift=0.7)
        check(read(text)["part"], exact, 0.002)


def test_bumps_of_several_sizes_on_a_free_form_face():
    for seed in range(4):
        text, exact = ws.one(ws.bumpy_plate, seed)
        check(read(text)["part"], exact, 0.002)


def rounded_to_a_thousandth(text, seed):
    """Every point moved by up to half a thousandth, as a file with three decimals has it."""
    moved = random.Random(seed)

    def move(m):
        values = [float(v) + moved.uniform(-5e-4, 5e-4) for v in m[1].split(",")]
        return "CARTESIAN_POINT ( 'NONE', ( " + ", ".join(f"{v:.12f}" for v in values) + " ) )"

    return re.sub(r"CARTESIAN_POINT \( 'NONE', \( ([^)]*) \) \)", move, text)


@pytest.mark.parametrize("build, args", [(ws.cone, (5, 12)), (ws.ball, (6, "lunes"))])
def test_tips_and_poles_that_are_only_nearly_met(build, args):
    for seed in range(8):
        text, exact = ws.one(build, *args)
        check(read(rounded_to_a_thousandth(text, seed))["part"], exact)


@pytest.mark.parametrize("flags", ["FF", "FT", "TF", "TT"])
def test_each_void_wall_is_turned_by_itself(flags):
    text, exact = ws.one(ws.hollow, 30, 5, flags=flags)
    check(read(text)["part"], exact)


def test_circles_written_as_trimmed_curves_that_run_the_other_way():
    w = ws.Writer()
    w.trimmed = True
    part, exact = ws.shaft(w, "part", 4, 7, 25, 5, 0.8, 0.5)
    w.assembly("all", [(part, np.zeros(3), (0, 0, 1), (1, 0, 0))])
    assert "TRIMMED_CURVE" in w.text()
    check(read(w.text())["part"], exact)


@pytest.mark.parametrize(
    "build, args", [(ws.vase, ([5, 8, 4, 6], 10)), (ws.oval, (8, 5, 6))], ids=["turned", "drawn"]
)
def test_a_surface_over_a_curve_that_is_trimmed_the_other_way_round(build, args):
    w = ws.Writer()
    w.trimmed = True
    part, exact = build(w, "part", *args)
    w.assembly("all", [(part, np.zeros(3), (0, 0, 1), (1, 0, 0))])
    assert "SURFACE_OF_" in w.text() and ".F., .PARAMETER." in w.text()
    check(read(w.text())["part"], exact)


def small_block(*extra):
    """A cube of side 10, with more lines written in and named in its representation."""
    w = ws.Writer()
    named = [w.add(line) for line in extra]
    faces = ws.box_faces(w, (0, 0, 0), (10, 10, 10))
    part = w.solid("part", faces, beside=named)
    w.assembly("all", [(part, np.zeros(3), (0, 0, 1), (1, 0, 0))])
    return w


@pytest.mark.parametrize(
    "line",
    [
        "EXTRUDED_AREA_SOLID ( 'b', $, $, $, 10. )",
        "TESSELLATED_SOLID ( 'b', ( ), $ )",
        "CSG_SOLID ( 'b', $ )",
    ],
)
def test_a_second_solid_that_cannot_be_read_is_said(line):
    part = read(small_block(line).text())["part"]
    assert any("cannot be read" in what for what, _ in part.gaps)


def test_a_second_solid_written_as_several_types_is_read():
    w = ws.Writer()
    second = ws.box_faces(w, (20, 0, 0), (30, 10, 10))
    shell = w.add("CLOSED_SHELL ( 'NONE', ( " + ", ".join(f"#{f}" for f in second) + " ) )")
    solid = w.add(
        f"( GEOMETRIC_REPRESENTATION_ITEM ( ) MANIFOLD_SOLID_BREP ( #{shell} ) "
        "REPRESENTATION_ITEM ( 'b' ) SOLID_MODEL ( ) )"
    )
    part = w.solid("part", ws.box_faces(w, (0, 0, 0), (10, 10, 10)), beside=[solid])
    w.assembly("all", [(part, np.zeros(3), (0, 0, 1), (1, 0, 0))])
    check(read(w.text())["part"], 2000)


def test_one_solid_named_by_two_representations_is_one():
    w = small_block()
    solid = next(i for i, t in enumerate(w.lines, 1) if t.startswith("MANIFOLD_SOLID_BREP"))
    rep = next(i for i, t in enumerate(w.lines, 1) if t.startswith("ADVANCED_BREP_SHAPE"))
    twin = w.add(f"SHAPE_REPRESENTATION ( 'twin', ( #{solid} ), #{w.context()} )")
    w.add(f"SHAPE_REPRESENTATION_RELATIONSHIP ( 'NONE', 'NONE', #{twin}, #{rep} )")
    check(read(w.text())["part"], 1000)


def test_an_assembly_of_mapped_items():
    w = ws.Writer()
    ctx = w.context()
    definition, rep, origin = w.solid("block", ws.box_faces(w, (0, 0, 0), (10, 10, 10)))
    source = w.add(f"REPRESENTATION_MAP ( #{origin}, #{rep} )")
    places = [w.place((x, 0, 0), (0, 0, 1), (1, 0, 0)) for x in (0, 50)]
    items = [w.add(f"MAPPED_ITEM ( '', #{source}, #{at} )") for at in places]
    listed = ", ".join(f"#{i}" for i in items)
    whole = w.add(f"SHAPE_REPRESENTATION ( 'all', ( {listed} ), #{ctx} )")
    top = w.product("all", whole)
    for n, item in enumerate(items):
        use = w.add(f"NEXT_ASSEMBLY_USAGE_OCCURRENCE ( 'U{n}', '', '', #{top}, #{definition}, $ )")
        shape = w.add(f"PRODUCT_DEFINITION_SHAPE ( '', '', #{use} )")
        own = w.add(f"SHAPE_REPRESENTATION ( '', ( #{item} ), #{ctx} )")
        w.add(f"SHAPE_DEFINITION_REPRESENTATION ( #{shape}, #{own} )")
    tree = outline(w.text())
    assert [u.part for u in tree.uses] == ["block", "block"]
    assert sorted(round(float(u.frame.origin[0]), 3) for u in tree.uses) == [0, 0.05]


def test_two_copies_in_one_place_are_not_weighed():
    w = ws.Writer()
    part, _ = ws.ball(w, "part", 5)
    w.assembly("all", [(part, np.zeros(3), (0, 0, 1), (1, 0, 0))] * 2)
    assert any("same place" in what for what, _ in read(w.text())["part"].gaps)


def test_a_mesh_that_strays_from_its_surfaces_is_caught(monkeypatch):
    """With the triangles of bent faces left as first cut, the second opinion must object."""
    monkeypatch.setattr(flat.Net, "settle", lambda self, edges=None: None)
    monkeypatch.setattr(flat.Net, "insert", lambda self, q, start: start)
    text, exact = ws.one(ws.slotted_tube, 45)
    part = read(text)["part"]
    assert volume(part.points, part.triangles) != pytest.approx(exact, rel=0.01)
    assert any("not surely" in what for what, _ in part.gaps)


def test_a_search_along_a_coil_finds_the_right_turn():
    coil = lambda t: np.column_stack([10 * np.cos(t), 10 * np.sin(t), 0.2 * t])  # noqa: E731
    wanted = np.linspace(0.05, 31.0, 500)
    found = curves.nearest(coil, 0.0, 10 * math.pi, False, coil(wanted), samples=60)
    assert np.abs(coil(found) - coil(wanted)).max() < 1e-3


# files that once ran for ever, or nearly


def test_a_shape_that_holds_copies_of_itself():
    w = small_block()
    rep = len(w.lines) + 1
    at = w.lines.index(next(t for t in w.lines if t.startswith("AXIS2"))) + 1
    items = [rep + 2 + n for n in range(12)]
    listed = ", ".join(f"#{i}" for i in items)
    w.add(f"SHAPE_REPRESENTATION ( 'loop', ( {listed} ), #{w.context()} )")
    source = w.add(f"REPRESENTATION_MAP ( #{at}, #{rep} )")
    text = w.text()
    assert source and text  # the file is only read for its end
    started = time.monotonic()
    outline(text)
    assert time.monotonic() - started < 2


def test_a_style_that_names_itself():
    w = small_block()
    solid = next(i for i, t in enumerate(w.lines, 1) if t.startswith("MANIFOLD_SOLID_BREP"))
    style = len(w.lines) + 1
    w.add(f"PRESENTATION_STYLE_ASSIGNMENT (( {', '.join([f'#{style}'] * 12)} ))")
    w.add(f"STYLED_ITEM ( 'NONE', ( #{style} ), #{solid} )")
    started = time.monotonic()
    outline(w.text())
    assert time.monotonic() - started < 2


class Enough(Exception):
    pass


def test_stop_is_heard_while_the_shapes_are_read():
    text, _ = ws.one(ws.slotted_tube, 200, rows=3)
    tree = outline(text)
    calls = []

    def tell(share, words):
        calls.append(time.monotonic())
        if len(calls) > 2:
            raise Enough

    with pytest.raises(Enough):
        solids(tree, tell=tell)
    assert calls[-1] - calls[0] < 2
