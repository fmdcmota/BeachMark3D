import math
from pathlib import Path

import numpy as np
import pytest

from beachmark3d.partdown import PartdownError, read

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
    assert rod.mass.nominal == pytest.approx(0.009)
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
