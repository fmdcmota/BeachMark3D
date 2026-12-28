"""The mates file of the SolidWorks macro: what joints, materials and masses it gives.

The machines are those of mesh_parts, whose joints are known from how they are built.
"""

import numpy as np
import pytest
from mates_files import (
    CYLINDER,
    DISTANCE,
    GEAR,
    LOCK,
    PLANE,
    SLOT,
    axes,
    component,
    entity,
    faces,
    mate,
    written,
)
from mesh_parts import four_bar, gripper, slide
from test_import import reader  # noqa: F401 - the STEP reader stood in for

from beachmark3d import cli
from beachmark3d.api import InputError
from beachmark3d.cad import design, mates


def pairs(mech):
    """{the two parts: (kind, trust)} of what is proposed."""
    return {frozenset(p.parts): (p.kind, p.trust) for p in mech.proposals}


def key(a, b):
    return frozenset((a, b))


def read(reader, machine, text):  # noqa: F811
    reader(machine)
    return design.read_step("machine.STEP", "ISO-10303-21;", mates=("machine.mates.json", text))[0]


def gripper_mates(machine, *more, material="ABS"):
    parts = [
        component("base", machine, fixed=True, material="AISI 304"),
        component("pin", machine, material="Plain Carbon Steel"),
        component("lever", machine, material=material),
    ]
    mates_ = [
        axes("Concentric1", "base-1", "pin-1", (20, 20, 0)),
        faces("Coincident1", "base-1", "pin-1", (20, 20, 0)),
        axes("Concentric2", "pin-1", "lever-1", (20, 20, 10)),
        faces("Coincident2", "base-1", "lever-1", (20, 20, 10)),
        *more,
    ]
    return written(parts, mates_)


def test_a_gripper_is_a_fixed_pin_and_a_turning_lever(reader):  # noqa: F811
    machine = gripper()
    mech = read(reader, machine, gripper_mates(machine))
    assert pairs(mech) == {
        key("base", "pin"): ("fixed", "likely"),
        key("pin", "lever"): ("revolute", "likely"),
    }
    lever = next(p for p in mech.proposals if "lever" in p.parts)
    np.testing.assert_allclose(lever.at[:2], [0.02, 0.02], atol=1e-9)
    np.testing.assert_allclose(np.abs(lever.axis), [0, 0, 1], atol=1e-9)
    assert "Concentric2" in lever.why
    assert mech.imported["likely_ground"] == "base"
    assert mech.imported["mates"]["read"] == 4
    assert all(p.state == "open" for p in mech.proposals) and not mech.joints


def test_materials_and_masses_come_across_only_where_they_are_sure(reader):  # noqa: F811
    machine = gripper()
    mech = read(reader, machine, gripper_mates(machine))
    assert mech.bodies["base"].material == "304 stainless"
    assert mech.bodies["lever"].material == "ABS"
    assert mech.bodies["pin"].material is None
    assert any('"Plain Carbon Steel"' in n for n in mech.imported["mates"]["notes"])
    # A 40 x 40 x 10 block with an 8.05 hole, as water: the file's mass is volume x 1000.
    volume = 40 * 40 * 10 - np.pi * 8.05**2 / 4 * 10  # mm3
    assert mech.bodies["base"].mass.nominal == pytest.approx(volume * 1e-6, rel=2e-3)
    assert mech.imported["mates"]["weighed"]["base"]["volume_mm3"] == pytest.approx(volume, 2e-3)


def test_a_mass_of_another_shape_is_not_taken(reader):  # noqa: F811
    machine = gripper()
    text = gripper_mates(machine).replace('"volume": ', '"volume": 2', 1)
    mech = read(reader, machine, text)
    assert mech.bodies["base"].mass is None
    assert any("was not taken" in n for n in mech.imported["mates"]["notes"])


def test_concentric_alone_turns_and_slides_and_the_shapes_are_asked_about(reader):  # noqa: F811
    machine = gripper()
    text = written(
        [component("base", machine), component("pin", machine), component("lever", machine)],
        [axes("Concentric2", "pin-1", "lever-1", (20, 20, 10))],
    )
    mech = read(reader, machine, text)
    found = next(p for p in mech.proposals if set(p.parts) == {"pin", "lever"})
    assert found.kind == "cylindrical" and found.trust == "ask"
    assert "The shapes say turning" in found.why
    other = next(p for p in mech.proposals if set(p.parts) == {"base", "pin"})
    assert other.trust == "ask" and other.why.startswith("No mate joins these")


def test_lock_holds_and_unknown_mates_are_named(reader):  # noqa: F811
    machine = gripper()
    ends = (entity("base-1", PLANE, (0, 0, 0), (0, 0, 1)),
            entity("lever-1", PLANE, (0, 0, 10), (0, 0, 1)))  # fmt: skip
    text = gripper_mates(
        machine,
        mate("Slot1", SLOT, *ends),
        mate("GearMate1", GEAR, *ends, ratio=[2, 1]),
        mate("Odd1", 77, *ends),
    )
    notes = " ".join(read(reader, machine, text).imported["mates"]["notes"])
    assert "Slot1 (slot)" in notes and "ratio 2 to 1" in notes and "mate of type 77" in notes
    locked = written(
        [component("base", machine), component("lever", machine)],
        [mate("Lock1", LOCK, *ends)],
    )
    assert pairs(read(reader, machine, locked))[key("base", "lever")][0] == "fixed"


def test_an_axis_that_is_on_no_round_face_is_asked(reader):  # noqa: F811
    machine = gripper()
    text = gripper_mates(machine).replace("0.02, 0.02, 0.01,", "0.03, 0.02, 0.01,")
    mech = read(reader, machine, text)
    assert pairs(mech)[key("pin", "lever")] == ("revolute", "ask")


def test_a_four_bar_has_four_turning_joints(reader):  # noqa: F811
    machine = four_bar()
    uses = {u.name: u for u in machine[0]}
    parts = [component(n, machine, n == "frame", "PLA") for n in uses]
    named = {n: c["name"] for n, c in zip(uses, parts, strict=True)}
    # Each part has its own name here; the two bars of one kind of pin are numbered.
    for i, (n, c) in enumerate(zip(uses, parts, strict=True)):
        c["name"] = named[n] = f"{uses[n].part}-{i + 1}"
    at = {pin: uses[pin].frame.origin * 1000 for pin in ("pin p", "pin q", "pin b", "pin c")}
    held = {"pin p": ("frame", "crank"), "pin q": ("frame", "rocker"),
            "pin b": ("crank", "coupler"), "pin c": ("rocker", "coupler")}  # fmt: skip
    rows = []
    for pin, (first, second) in held.items():
        here = (at[pin][0], at[pin][1], 5)
        rows.append(axes(f"{pin} a", named[first], named[pin], here))
        rows.append(faces(f"{pin} b", named[first], named[pin], here))
        rows.append(axes(f"{pin} c", named[pin], named[second], here))
        rows.append(faces(f"{pin} d", named[first], named[second], here))
    mech = read(reader, machine, written(parts, rows))
    moving = [p for p in mech.proposals if p.kind == "revolute"]
    assert len(moving) == 4 and sum(p.kind == "fixed" for p in mech.proposals) == 4
    # Where each pin is fitted is a matter of its play, which the shapes give and mates do not.
    held = {frozenset(p.parts) for p in mech.proposals if p.kind == "fixed"}
    assert {key("pin q", "rocker"), key("pin b", "coupler")} <= held
    assert all(p.trust == "likely" for p in mech.proposals), mech.imported["mates"]["notes"]
    answers = {p.id: {"state": "accepted"} for p in mech.proposals}
    design.settle(mech, "frame", answers)
    assert len([j for j in mech.joints.values() if j.kind == "revolute"]) == 4
    assert not design.loose(mech)


def test_a_slide_with_limits(reader):  # noqa: F811
    machine = slide()
    parts = [
        component("end plate", machine, True),
        component("carriage", machine),
        component("rod[1]", machine, number=1),
        component("rod[2]", machine, number=2),
    ]
    rows = []
    for i, x in ((1, 15), (2, 45)):
        rows.append(axes(f"In{i}", "end plate-1", f"rod-{i}", (x, 15, 0)))
        rows.append(faces(f"Seat{i}", "end plate-1", f"rod-{i}", (x, 15, 0)))
        rows.append(axes(f"Run{i}", "carriage-1", f"rod-{i}", (x, 15, 40)))
    # The faces of the plate and the carriage are 34 mm apart, and may be 10 to 60 mm.
    ends = (entity("end plate-1", PLANE, (0, 0, 6), (0, 0, 1)),
            entity("carriage-1", PLANE, (0, 0, 40), (0, 0, -1)))  # fmt: skip
    rows.append(mate("LimitDistance1", DISTANCE, *ends, minimum=0.01, maximum=0.06))
    mech = read(reader, machine, written(parts, rows))
    run = next(p for p in mech.proposals if p.kind == "prismatic")
    assert "carriage" in run.parts and run.trust == "likely"
    design.settle(mech, "end plate", {p.id: {"state": "accepted"} for p in mech.proposals})
    joint = next(j for j in mech.joints.values() if j.kind == "prismatic")
    # The travel that makes the gap of 34 mm into 10 and 60 mm, seen along the joint's axis.
    z = mech.bodies[joint.parent].placement.rot @ joint.frame_parent.rot[:, 2]
    away = z[2] * (1 if joint.child == "carriage" or joint.child.startswith("rod") else -1)
    np.testing.assert_allclose(sorted(away * x for x in joint.limit), [-0.024, 0.026], atol=1e-9)


def test_a_file_that_is_not_one(reader):  # noqa: F811
    for text in ("{", "{}", '{"format": "beachmark3d-mates", "version": 2}'):
        with pytest.raises(InputError):
            mates.read(text)


def test_parts_in_the_axes_of_their_component_are_found_too(reader):  # noqa: F811
    machine = gripper()
    parts = [component("pin", machine), component("lever", machine)]
    # The lever stands at (5, 10, 10): (15, 10, 0) in its own axes is (20, 20, 10).
    row = mate("Concentric2", 1, entity("pin-1", CYLINDER, (0, 0, 10), (0, 0, 1)),
               entity("lever-1", CYLINDER, (15, 10, 0), (0, 0, 1)))  # fmt: skip
    mech = read(reader, machine, written(parts, [row]))
    found = next(p for p in mech.proposals if set(p.parts) == {"pin", "lever"})
    np.testing.assert_allclose(found.at[:2], [0.02, 0.02], atol=1e-9)


def test_a_damaged_entry_is_refused_in_words(reader):  # noqa: F811
    machine = gripper()
    text = gripper_mates(machine).replace('"kind": 4', '"kind": "four"')
    with pytest.raises(InputError, match="damaged"):
        read(reader, machine, text)


def test_the_command_line_finds_the_mates_file_by_its_name(reader, tmp_path, capsys):  # noqa: F811
    machine = gripper()
    reader(machine)
    (tmp_path / "gripper.STEP").write_text("ISO-10303-21;")
    (tmp_path / "gripper.mates.json").write_text(gripper_mates(machine))
    assert cli.main(["import", str(tmp_path / "gripper.STEP"), "-o", str(tmp_path / "out")]) == 0
    assert "Read 4 mates from gripper.mates.json" in capsys.readouterr().out
