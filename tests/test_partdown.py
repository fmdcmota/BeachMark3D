import math
from pathlib import Path

import numpy as np
import pytest

from beachmark3d.partdown import PartdownError, part, read, shape

DESIGNS = Path(__file__).parent / "designs"
EXAMPLES = Path(__file__).parents[1] / "examples" / "slider_crank"


def world(mech, joint):
    """The joint frame as seen from each of its two bodies."""
    j = mech.joints[joint]
    ends = ((j.parent, j.frame_parent), (j.child, j.frame_child))
    return [f if b == "world" else mech.bodies[b].placement @ f for b, f in ends]


def mm(frame):
    return frame.origin * 1000


def test_slider_crank():
    mech = read(EXAMPLES / "main.asm.txt")
    a, b = world(mech, "wrist_pin")
    assert np.linalg.norm(a.origin - b.origin) < 1e-9
    # 15 mm throw plus 60 mm rod, both along x at zero crank angle.
    np.testing.assert_allclose(mm(a), [75, 0, 0], atol=1e-9)
    assert mech.joints["wrist_pin"].closure
    assert mech.joints["base.ground"].source.startswith("assumed")
    assert mech.gaps == [] and mech.joints["base.ground"].source.startswith("assumed")
    rod = mech.bodies["rod"]
    assert rod.material == "PLA" and rod.made_by == "print"
    assert rod.mass.nominal == pytest.approx(0.0073)
    assert rod.params["span"].nominal == pytest.approx(0.060)


def test_same_way_and_offsets():
    mech = read(DESIGNS / "joints.asm")
    # block.east is at x = w/2 = 25 mm with z along +x and x along +y (z is nearly X).
    # offset_a moves 2 mm along that frame's y = z cross x = +z of the world.
    parent, child = world(mech, "hang")
    np.testing.assert_allclose(mm(parent), [25, 0, 2], atol=1e-9)
    np.testing.assert_allclose(parent.rot, child.rot, atol=1e-12)
    np.testing.assert_allclose(parent.rot[:, 2], [1, 0, 0], atol=1e-12)
    # The child's z opposes: the peg points back along -x. Its offset_b point, 1 mm up
    # the peg, lies on the joint, so the peg's foot is 1 mm further out.
    peg = mech.bodies["a"].placement
    np.testing.assert_allclose(peg.rot[:, 2], [-1, 0, 0], atol=1e-12)
    np.testing.assert_allclose(peg.rot[:, 0], [0, 1, 0], atol=1e-12)
    np.testing.assert_allclose(mm(peg), [26, 0, 2], atol=1e-9)
    # same_way true: no flip.
    np.testing.assert_allclose(mech.bodies["b"].placement.rot[:, 2], [0, 0, 1], atol=1e-12)


def test_coupling_and_closure():
    mech = read(DESIGNS / "joints.asm")
    turn, travel = mech.joints["turn"], mech.joints["travel"]
    assert turn.turn == pytest.approx(math.pi / 2)
    assert turn.limit == pytest.approx((-1, 1))
    # A quarter turn at 12 mm per turn is 3 mm.
    assert travel.follows == "turn"
    assert travel.ratio == pytest.approx(0.012 / (2 * math.pi))
    assert travel.slide == pytest.approx(0.003)
    assert mech.bodies["c"].placement.origin[2] == pytest.approx(0.011)
    assert mech.joints["geared"].turn == pytest.approx(-math.pi / 4)
    loop = mech.joints["loop"]
    assert loop.closure and loop.kind == "pin_slot"


def test_sets_copies_and_body_data():
    mech = read(DESIGNS / "joints.asm")
    assert [n for n in mech.bodies if n.startswith(("pins", "spare"))] == [
        f"pins[{i}]" for i in range(4)
    ]
    # Seats are spun a quarter turn apart at 10 mm radius.
    np.testing.assert_allclose(mm(mech.bodies["pins[1]"].placement), [0, 10, 8], atol=1e-9)
    assert mech.fits == [("threaded", f"pins[{i}]", "block") for i in range(4)]
    block = mech.bodies["block"]
    assert block.params["w"].nominal == pytest.approx(0.050)
    assert block.params["density"].nominal == 7850
    assert block.made_by == "cut then machine"
    np.testing.assert_allclose(block.com, [0.001, 0.002, 0.003])
    wheel = mech.bodies["wheel"].params
    assert wheel["gear.teeth"].nominal == 20
    assert wheel["gear.module"].nominal == pytest.approx(0.0015)
    assert wheel["gear.pressure_angle"].nominal == pytest.approx(math.radians(20))


def test_face_frames_and_gap():
    mech = read(DESIGNS / "joints.asm")
    frames = mech.bodies["block"].frames
    # The plate runs from z = 2 to 8 mm; v is reversed on the lower cap.
    np.testing.assert_allclose(mm(frames["lid"]), [3, 4, 8], atol=1e-9)
    np.testing.assert_allclose(mm(frames["under"]), [3, -4, 2], atol=1e-9)
    np.testing.assert_allclose(frames["under"].rot[:, 2], [0, 0, -1], atol=1e-12)
    np.testing.assert_allclose(mm(frames["holes[1]"]), [-5, 0, 8], atol=1e-9)
    broken = mech.joints["broken"]
    np.testing.assert_allclose(broken.frame_parent.rot, np.eye(3))
    gap = next(g for g in mech.gaps if g.where == "broken")
    assert "solid geometry" in gap.reason and gap.source.startswith("joints.asm:")


def test_nested():
    mech = read(DESIGNS / "outer.asm")
    assert {"unit.block", "unit.pins[3]", "cap"} <= set(mech.bodies)
    assert mech.joints["unit.travel"].follows == "unit.turn"
    assert mech.joints["spin_cap"].follows == "unit.turn"
    assert mech.joints["spin_cap"].turn == pytest.approx(math.pi)
    a, b = world(mech, "cap_on")
    np.testing.assert_allclose(a.origin, b.origin, atol=1e-12)


@pytest.mark.parametrize("version", [2, 3])
def test_units(version):
    mech = read(DESIGNS / f"units{version}.asm")
    np.testing.assert_allclose(mm(mech.bodies["p"].frames["end"]), [6, 5, 10], atol=1e-9)
    assert mech.joints["j"].turn == pytest.approx(math.pi / 4)


def test_bad_files(tmp_path):
    bad = tmp_path / "x.asm"
    bad.write_text('partdown 3\nassembly "x" {\n  joint j = revolute(world,, a)\n}\n')
    with pytest.raises(PartdownError) as error:
        read(bad)
    assert (error.value.file, error.value.line) == ("x.asm", 3)
    bad.write_text('partdown 3\nassembly "x" {\n  use a = part("../gone.part")\n}\n')
    mech = read(bad)
    assert "a" in mech.bodies and "outside" in mech.gaps[0].reason


def design(tmp_path, assembly, part):
    """One part file and an assembly that uses it as `a`, held on the world."""
    head = 'partdown 3\n{} "x" {{\n'
    (tmp_path / "p.part").write_text(head.format("part") + part + "\n}\n")
    lines = 'use a = part("p.part")\n' + assembly
    (tmp_path / "x.asm").write_text(head.format("assembly") + lines + "\n}\n")
    return read(tmp_path / "x.asm")


def gaps(mech, where):
    return " / ".join(f"{g.reason} ({g.effect})" for g in mech.gaps if g.where == where)


@pytest.mark.parametrize(
    "statement", ["let r = 2 ft", "let r = 7 % 4", "param r = 2 ft", 'param r = 2 ft "Reach"']
)
@pytest.mark.parametrize("in_part", [True, False])
def test_trailing_text_leaves_the_value_unknown(tmp_path, statement, in_part):
    frame = "frame f = place(origin: [r, 0, 0])"
    joint = "joint j = fixed(world, a.f)"
    if in_part:
        mech = design(tmp_path, joint, f"{statement}\n{frame}")
        where = "a: p r"
        assert "f" not in mech.bodies["a"].frames
    else:
        mech = design(tmp_path, f"{statement}\n{frame.replace('frame f', 'frame g')}\n{joint}", "")
        where = "r"
        assert "'r' is not defined" in gaps(mech, "g")
    assert statement.split(" = ")[1].split()[0] in gaps(mech, where)
    assert "cannot read" in gaps(mech, where) and "unknown" in gaps(mech, where)


def test_range_and_label_after_a_parameter_are_not_trailing_text(tmp_path):
    mech = design(tmp_path, "", 'param r: length = 2 in 0..5 "Reach"')
    assert mech.bodies["a"].params["r"].nominal == pytest.approx(0.002)
    assert mech.gaps == []


@pytest.mark.parametrize("line", ["mass 2 lb", "mass 0 g", "mass -3 g"])
def test_mass_that_cannot_be_used_is_not_given(tmp_path, line):
    mech = design(tmp_path, "", f"mass 5 g\n{line}")
    assert mech.bodies["a"].mass is None
    assert "mass" in gaps(mech, "a: p mass")


@pytest.mark.parametrize(
    "joint, option",
    [
        ("revolute(world, a.f, angle: 20 deg)", "angle"),
        ("fixed(world, a.f, offset: 3 mm)", "offset"),
        ("revolute(world, a.f, pitch: 2 mm)", "pitch"),
        ("revolute(world, a.f, ratio: 2)", "ratio"),
        ("revolute(world, a.f, limit: 3, at: 90)", "limit"),
    ],
)
def test_joint_option_that_is_not_used(tmp_path, joint, option):
    mech = design(tmp_path, f"joint j = {joint}", "frame f = place()")
    assert f"'{option}'" in gaps(mech, "j")
    # An option that can be read still is, after one that cannot.
    assert mech.joints["j"].turn == pytest.approx(math.pi / 2 if "at: 90" in joint else 0)


@pytest.mark.parametrize(
    "options, slide_mm, conflict",
    [
        # A quarter turn of a 2 mm pitch travels 0.5 mm.
        ("at: 90, pitch: 2", 0.5, False),
        ("at: 90, pitch: 2, at_z: 0.5", 0.5, False),
        ("at: 90, pitch: 2, at_z: 7", 7.0, True),
    ],
)
def test_at_z_and_pitch(tmp_path, options, slide_mm, conflict):
    mech = design(tmp_path, f"joint j = cylindrical(world, a.f, {options})", "frame f = place()")
    joint = mech.joints["j"]
    assert joint.slide == pytest.approx(slide_mm / 1000)
    assert joint.lead == pytest.approx(0.002 / (2 * math.pi))
    assert ("at_z is" in gaps(mech, "j")) == conflict


@pytest.mark.parametrize("step", ["b = move(b, by: [0, 0, 5])", "b = extrude(s, height: 2 ft)"])
def test_changed_solid_forgets_its_faces(tmp_path, step):
    part = (
        "sketch s on xy { circle(d: 4) }\nb = extrude(s, height: 10)\n"
        f"frame before = place(b.top)\n{step}\nframe after = place(b.top)"
    )
    mech = design(
        tmp_path, "joint j = fixed(world, a.before)\njoint k = fixed(world, a.after)", part
    )
    assert mech.bodies["a"].frames == {}
    assert "changes in a way that is not read" in gaps(mech, "a: p before")
    assert "changes in a way that is not read" in gaps(mech, "j")
    assert "solid geometry" in gaps(mech, "k")


def test_parameters_can_be_changed_and_are_described():
    mech = read(EXAMPLES / "main.asm.txt", params={"crank": {"throw": "19 mm"}})
    crank = mech.bodies["crank"]
    assert crank.params["throw"].nominal == pytest.approx(0.019)
    assert crank.frames["pin"].origin == pytest.approx([0.019, 0, 0])
    label, low, high = crank.param_info["throw"]
    assert label == "Crank throw" and (low, high) == pytest.approx((0.008, 0.025))
    with pytest.raises(PartdownError, match="wrong kind of value"):
        read(EXAMPLES / "main.asm.txt", params={"crank": {"throw": "30 deg"}})


def test_a_mirrored_part_is_drawn_mirrored(tmp_path):
    (tmp_path / "plate.part").write_text(
        'partdown 3\npart "Plate" {\n'
        "  sketch plan on xy {\n    hole = circle(d: 4 mm, center: [10 mm, 0])\n"
        "    outline = rect(40 mm, 20 mm) - hole\n  }\n"
        "  body = extrude(plan, 3 mm)\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.asm").write_text(
        'partdown 3\nassembly "Pair" {\n  use left = part("plate.part", mirror: yz)\n}\n',
        encoding="utf-8",
    )
    body = read(tmp_path / "main.asm", shapes=True).bodies["left"]
    assert body.shape["op"] == "mirror" and body.shape["normal"] == [1, 0, 0]
    # The hole drawn at x = +10 mm is at -10 mm in the mirror image.
    assert [c.origin[0] for c in body.cylinders] == pytest.approx([-0.010])
    assert read(tmp_path / "main.asm").bodies["left"].shape is None


FOLLOWER = (
    'use b = part("p.part")'
    "\n joint turn = revolute(world, a.f, free: true)\n joint s = prismatic(world, b.f, "
)


@pytest.mark.parametrize("ratio", ["3 mm / 360 deg", "per_turn"])
def test_a_travel_per_angle_ties_a_slide_to_a_turn(tmp_path, ratio):
    option = "per_turn: 3 mm" if ratio == "per_turn" else f"ratio: {ratio}"
    mech = design(tmp_path, f"{FOLLOWER}follows: turn, {option})", "frame f = place()")
    # 3 mm for 2 pi rad of the screw.
    assert mech.joints["s"].follows == "turn"
    assert mech.joints["s"].ratio == pytest.approx(0.003 / (2 * math.pi))


@pytest.mark.parametrize("option", [", ratio: 3 g", ", per_turn: 3 deg", ""])
def test_a_slide_whose_travel_cannot_be_read_is_not_tied(tmp_path, option):
    mech = design(tmp_path, f"{FOLLOWER}follows: turn{option})", "frame f = place()")
    # A ratio of 1 would be 6283 mm a turn.
    assert mech.joints["s"].follows in (None, "")
    assert "not tied" in gaps(mech, "s")


def test_a_part_imported_many_times_is_read_once(tmp_path, monkeypatch):
    end = "  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])\n}\n"

    def imports(name, file):
        lines = "".join(f'  c{i} = import("{file}", at: [{10 * i} mm, 0, 0])\n' for i in range(3))
        return f'partdown 3\npart "{name}" {{\n{lines}{end}'

    tooth = 'partdown 3\npart "Tooth" {\n  sketch s on xy { outline = rect(8 mm, 2 mm) }\n'
    (tmp_path / "tooth.part.txt").write_text(tooth + "  b = extrude(s, 1 mm)\n" + end)
    (tmp_path / "strip.part.txt").write_text(imports("Strip", "tooth.part"))
    (tmp_path / "plate.part.txt").write_text(imports("Plate", "strip.part"))
    (tmp_path / "main.asm.txt").write_text(
        'partdown 3\nassembly "A" {\n  use base = part("plate.part")\n'
        '  use arm = part("plate.part")\n'
        "  joint turn = revolute(base.a, arm.a, same_way: true, at: 0 deg, free: true)\n}\n"
    )
    loaded = []

    def count(path, load=part.load):
        loaded.append(path.name)
        return load(path)

    monkeypatch.setattr(part, "load", count)
    monkeypatch.setattr(shape, "load", count)
    mech = read(tmp_path / "main.asm.txt", shapes=True)
    # Each file is read for its numbers (once at each depth) and drawn once, whatever the copies.
    assert loaded.count("tooth.part.txt") <= 4 and loaded.count("plate.part.txt") <= 2
    base, arm = mech.bodies["base"], mech.bodies["arm"]
    assert base.shape == arm.shape and base.shape is not arm.shape
    assert len(base.frames) == 1 and base.frames is not arm.frames


@pytest.mark.parametrize(
    ("lines", "said"),
    [
        (["joint h = revolute(a.f, b.f)", "close h = revolute(a.g, b.g)"], "two joints are"),
        (['use a = part("a.part")'], "two parts are"),
        (["frame a = place(origin: [0, 0, 0])"], "a part and a frame are both"),
    ],
)
def test_one_name_is_not_taken_twice(tmp_path, lines, said):
    part_text = 'partdown 3\npart "P" {\n frame f = place(origin: [0, 0, 0])\n'
    part_text += " frame g = place(origin: [0, 0, 1 mm])\n}\n"
    for name in ("a.part", "b.part"):
        (tmp_path / name).write_text(part_text, encoding="utf-8")
    uses = ['use a = part("a.part")', 'use b = part("b.part")']
    text = "\n".join(["partdown 3", 'assembly "A" {', *uses, *lines, "}"])
    (tmp_path / "main.asm").write_text(text, encoding="utf-8")
    with pytest.raises(PartdownError, match=f"{said} called '.' \\(lines"):
        read(tmp_path / "main.asm")


def test_two_frames_of_one_name_in_a_part(tmp_path):
    frame = " frame f = place(origin: [0, 0, 0])\n"
    (tmp_path / "a.part").write_text(f'partdown 3\npart "P" {{\n{frame}{frame}}}\n')
    text = 'partdown 3\nassembly "A" {\n use a = part("a.part")\n}\n'
    (tmp_path / "main.asm").write_text(text, encoding="utf-8")
    with pytest.raises(PartdownError, match="two frames are called 'f' .lines 3 and 4"):
        read(tmp_path / "main.asm")


def test_a_misspelt_size_of_a_sub_assembly_is_said(tmp_path):
    lever = 'partdown 3\nassembly "L" {\n param reach = 100 mm\n}\n'
    (tmp_path / "lever.asm").write_text(lever, encoding="utf-8")
    text = 'partdown 3\nassembly "A" {\n use lever = assembly("lever.asm", raech: 300 mm)\n}\n'
    (tmp_path / "main.asm").write_text(text, encoding="utf-8")
    (gap,) = read(tmp_path / "main.asm").gaps
    assert (gap.where, gap.effect) == ("lever", "override ignored")
    assert gap.reason == "no such parameter 'raech' (did you mean 'reach'?)"


@pytest.mark.parametrize(
    "line, says",
    [
        ("b = cut(extrude(h, 10 mm))", "draw the outline first"),
        ("cut(h)", "has no name"),
        ("b = a - extrude(h, 20 mm)", "difference(a, c)"),
        ("b = extrude(h, 20 mm, bothh: true)", "did you mean 'both'"),
    ],
)
def test_a_step_that_is_not_read_says_so(tmp_path, line, says):
    (tmp_path / "a.part.txt").write_text(
        'partdown 3\npart "A" {\n  sketch s on xy { outline = circle(d: 40 mm) }\n'
        "  a = extrude(s, 10 mm)\n  sketch h on xy { outline = circle(d: 8 mm) }\n"
        f"  {line}\n}}\n",
        encoding="utf-8",
    )
    (tmp_path / "main.asm.txt").write_text(
        'partdown 3\nassembly "A" {\n  use a = part("a.part")\n  ground a\n}\n',
        encoding="utf-8",
    )
    said = [f"{g.where} {g.reason}" for g in read(tmp_path / "main.asm.txt").gaps]
    assert any(says in s and "line 6" in s for s in said), said
