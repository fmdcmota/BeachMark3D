"""Hollow printed parts, against box sections worked out by hand."""

import numpy as np
import pytest
from fakes import Library, plastic
from test_member import axial, bar, exact
from test_strength_from_shape import prism, pulled

from beachmark3d import infill
from beachmark3d.checks.member import link_buckling, link_eye, link_yield, shape_yield
from beachmark3d.model import Interface
from beachmark3d.results import NotAssessed

# 10 wide and 5 thick with 2 walls of 0.4 mm and no infill: a box 0.8 mm thick.
AREA = (10 * 5 - 8.4 * 3.4) * 1e-6  # 21.44 mm2
ALONG = (10 * 5**3 - 8.4 * 3.4**3) / 12 * 1e-12  # bending through the thickness, m4
SOLID = 10 * 5**3 / 12 * 1e-12


def emptied(member, share=0.0):
    member.dims |= {
        "infill": exact(share, ""),
        "walls": exact(2, ""),
        "line_width": exact(0.0004, "mm"),
        "infill_share_counted": exact(1, ""),
    }


def test_the_box_is_the_hand_sum():
    area, through, across, _ = infill.rectangle(0.01, 0.005, 0.0008, 0.0)
    assert area == pytest.approx(AREA)
    assert through == pytest.approx(ALONG)
    assert across == pytest.approx((5 * 10**3 - 3.4 * 8.4**3) / 12 * 1e-12)
    # Full infill that counts in full is solid.
    assert infill.rectangle(0.01, 0.005, 0.0008, 1.0)[:3] == pytest.approx(
        (5e-5, SOLID, 5 * 10**3 / 12 * 1e-12)
    )
    round_ = infill.circle(0.01, 0.0008, 0.0)
    assert round_[0] == pytest.approx(np.pi * (100 - 8.4**2) / 4 * 1e-6)


def test_a_hollow_link_in_pull_has_less_in_reserve_by_the_areas():
    solid = link_yield(*axial(500.0)).reserve[0]
    ctx, member = axial(500.0)
    emptied(member)
    mode = link_yield(ctx, member)
    assert mode.reserve[0] == pytest.approx(solid * AREA / 5e-5, rel=0.001)
    assert any("not solid" in note for note in mode.limits)


def test_a_hollow_link_in_bending_has_less_in_reserve_by_the_second_moments():
    def bent():  # a moment of 0.5 N m about axis 2 at both ends: bending through the thickness
        return bar([0, 0, 0, 0, 0.5, 0], [0, 0, 0, 0, -0.5, 0])

    solid = link_yield(*bent()).reserve[0]
    ctx, member = bent()
    emptied(member)
    assert link_yield(ctx, member).reserve[0] == pytest.approx(solid * ALONG / SOLID, rel=0.001)


def test_infill_adds_to_the_walls():
    found = []
    for share in (0.0, 0.2, 1.0):
        ctx, member = axial(500.0)
        emptied(member, share)
        found.append(link_yield(ctx, member).reserve[0])
    assert found[0] < found[1] < found[2] == pytest.approx(link_yield(*axial(500.0)).reserve[0])


def test_a_hollow_strut_buckles_sooner_and_its_eyes_tear_sooner():
    for check in (link_buckling, link_eye):
        ctx, member = axial(-500.0 if check is link_buckling else 500.0)
        member.dims |= {"eye_width": exact(0.014, "mm"), "edge": exact(0.006, "mm")}
        if check is link_eye:
            for joint in "ab":
                ctx.mech.interfaces[joint] = Interface(
                    joint, "plain_pin", {"d": exact(0.006, "mm")}
                )
        solid = check(ctx, member).reserve[0]
        emptied(member)
        assert check(ctx, member).reserve[0] < 0.8 * solid


def test_a_hollow_shape_part_is_the_same_box():
    box = prism([(-5, -5), (105, -5), (105, 5), (-5, 5)], -2.5, 2.5)
    solid = shape_yield(*pulled(box, 500.0)).reserve[0]
    ctx, member = pulled(box, 500.0)
    emptied(member)
    assert shape_yield(ctx, member).reserve[0] == pytest.approx(solid * AREA / 5e-5, rel=0.001)


def test_infill_on_a_section_that_is_no_rectangle_is_not_assessed():
    # Slotted from one end, so that every cut is in two pieces.
    outline = [(-5, -8), (105, -8), (105, -2), (0, -2), (0, 2), (105, 2), (105, 8), (-5, 8)]
    slotted = prism(outline, -2.5, 2.5)
    ctx, member = pulled(slotted, 50.0)
    emptied(member)
    found = shape_yield(ctx, member)
    assert isinstance(found, NotAssessed)
    assert "infill" in found.reason


def test_the_way_up_of_a_bar_in_pull():
    from beachmark3d import printing

    pla = plastic(layer_ratio=0.5)
    ctx, member = axial(100.0, material="plastic", library=Library(pla))
    ctx.mech.members["arm"] = member
    found = printing.ways(ctx)[0]
    across = {w["up"]: w["reserve"] for w in found["ways"]}
    ratio = 0.5
    # Pulled along x: printed with x up, the layers are pulled apart.
    assert across["x"] / across["y"] == pytest.approx(ratio, rel=0.03)
    assert found["best"] == ["y", "z"]
    assert ctx.mech.bodies["arm"].build_dir is None
