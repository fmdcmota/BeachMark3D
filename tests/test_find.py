"""Joints found in small machines whose right answer is known."""

import numpy as np
import pytest
from mesh_parts import (
    bolted,
    four_bar,
    gripper,
    machine,
    pin,
    plate,
    screw,
    slide,
    tube,
    twice,
)

from beachmark3d.cad import find


def joints(uses_parts):
    return {(frozenset(p.parts), p.kind, p.trust) for p in find.propose(*uses_parts)}


def joint(a, b, kind, trust="likely"):
    return (frozenset((a, b)), kind, trust)


def test_a_pin_is_held_by_the_tighter_hole():
    found = find.propose(*gripper())
    assert joints(gripper()) == {
        joint("base", "pin", "fixed"),
        joint("pin", "lever", "revolute"),
    }
    held, turns = found
    assert held.holder == "base"
    assert "0.05 mm of play there and 0.20 mm in lever" in held.why
    assert turns.axis == pytest.approx([0, 0, 1])  # one way, whichever side drew it
    assert turns.at[:2] == pytest.approx([0.02, 0.02])


def test_equal_plays_are_asked():
    held, turns = find.propose(*gripper(8.1, 8.1))
    assert held.trust == "ask" and set(held.holders) == {"base", "lever"}
    assert "either could hold it" in held.why


def test_two_bolts_hold_two_plates_fast():
    assert joints(bolted()) == {
        joint("bottom", "M4x10 screw[1]", "fixed"),
        joint("bottom", "M4x10 screw[2]", "fixed"),
        joint("bottom", "top", "fixed"),
    }
    first, second, _ = find.propose(*bolted())
    assert first.parts[0] == "M4x10 screw[1]" and first.holder == "bottom"
    assert second.like == first.id  # a copy of the same thing


def test_one_bolt_may_clamp_or_turn():
    found = find.propose(*bolted(1))
    assert (frozenset(("bottom", "top")), "", "ask") in joints(bolted(1))
    assert "clamps them" in found[-1].why


def test_carriage_on_two_rods():
    assert joints(slide()) == {
        joint("end plate", "rod[1]", "fixed"),
        joint("end plate", "rod[2]", "fixed"),
        joint("rod[1]", "carriage", "prismatic"),
    }


def test_four_bar():
    found = find.propose(*four_bar())
    assert sorted(p.kind for p in found) == ["fixed"] * 4 + ["revolute"] * 4
    # Two of the pins have the same play in both their holes, and are asked about.
    assert sorted(p.trust for p in found) == ["ask"] * 2 + ["likely"] * 6


def test_a_hinge_with_two_pins_is_one_joint():
    post = twice("post", plate("leaf", 20, 20, 5, [4.0]), 30)
    door = twice("door", plate("leaf", 20, 20, 5, [4.2]), 30)
    rod = pin("pin", 3.9, 10)
    found = find.propose(
        *machine(("post", post, (0, 0, 0)), ("door", door, (0, 0, 5)),
                 ("pin 1", rod, (10, 10, 0)), ("pin 2", rod, (10, 10, 30)))
    )  # fmt: skip
    assert sorted(p.kind for p in found) == ["fixed", "fixed", "revolute"]


def test_nuts_and_washers_are_fixed():
    bottom = plate("bottom", 30, 30, 5, [4.4])
    top = plate("top", 30, 30, 5, [4.4])
    uses, parts = machine(
        ("bottom", bottom, (0, 0, 0)),
        ("top", top, (0, 0, 5)),
        ("washer", tube("washer", 4.3, 9, 1), (15, 15, 10)),
        ("bolt", screw("bolt", 4, 16, 7, 3), (15, 15, -4), (1, 0, 0), (0, 0, 1)),
        ("nut", tube("nut", 3.4, 7, 3), (15, 15, -3)),
    )
    found = {p.parts[0]: p for p in find.propose(uses, parts) if p.holder}
    assert found["washer"].holder == "top"
    assert found["nut"].holder == "bolt"
    assert found["bolt"].holder in ("top", "bottom")


def test_a_headed_part_is_a_screw_by_its_shape():
    uses, parts = machine(
        ("plate", plate("plate", 30, 30, 8, [3.3]), (0, 0, 0)),
        ("part 7", screw("part 7", 4, 10), (15, 15, -2)),
    )
    (found,) = find.propose(uses, parts)
    assert found.kind == "fixed" and "by its shape" in found.why


@pytest.mark.parametrize("name", ["lead screw nut", "screw mount", "boltplate holder"])
def test_names_that_are_no_fastener(name):
    assert find.by_name(name) == ""


@pytest.mark.parametrize(
    "name, kind",
    [("M3x8", "screw"), ("ISO 4762 M4 x 12[3]", "screw"), ("sub.hex_nut[2]", "nut"),
     ("DIN125 washer", "washer"), ("SHCS", "screw"), ("Dowel Pin", "dowel")],
)  # fmt: skip
def test_names_of_fasteners(name, kind):
    assert find.by_name(name) == kind


def test_a_ball_bearing_turns_between_shaft_and_housing():
    uses, parts = machine(
        ("housing", plate("housing", 40, 40, 7, [22.0]), (0, 0, 0)),
        ("608", tube("608", 8, 22, 7), (20, 20, 0)),
        ("axle", pin("axle", 8, 30), (20, 20, -5)),
    )
    held, turns = find.propose(uses, parts)
    assert held.parts == ["608", "housing"] and held.kind == "fixed"
    assert turns.kind == "revolute" and turns.bearing == "608"
    assert set(turns.parts) == {"axle", "608"}


@pytest.mark.parametrize(
    "hole, off, found",
    [(9.0, 0, True), (9.02, 0, False), (7.9, 0, True), (7.88, 0, False),
     (8.2, 0.08, True), (8.2, 0.12, False)],
)  # fmt: skip
def test_the_limits_of_a_pin_in_a_hole(hole, off, found):
    uses, parts = machine(
        ("base", plate("base", 30, 30, 10, [hole]), (0, 0, 0)),
        ("peg", pin("peg", 8, 30), (15 + off, 15, -10)),
    )
    assert bool(find.propose(uses, parts)[0].kind) is found


def test_every_part_can_be_joined_to_something():
    block = plate("block", 30, 30, 10, [0])
    uses, parts = machine(
        ("table", block, (0, 0, 0)), ("on it", block, (0, 0, 10)), ("away", block, (90, 0, 0))
    )
    found, remarks, ground = find.find(uses, parts)
    assert {p.kind for p in found} == {""} and {p.trust for p in found} == {"ask"}
    assert len(found) == 2 and np.all([p.why for p in found])
    assert "only touch" in " ".join(p.why for p in found)
