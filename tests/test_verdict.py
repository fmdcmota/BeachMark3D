"""What a verdict says of designs that a check by hand found it got wrong."""

from __future__ import annotations

# The designs are written out as their files are, long lines and all.
# ruff: noqa: E501
from pathlib import Path

import pytest

from beachmark3d import api
from beachmark3d.loadcase import read

SLIDE = Path(__file__).parent / "designs" / "motion" / "09_barely_slides"


def slide(joint, **changed):
    """The screw-driven carriage with these entries changed at one joint."""
    data = read(SLIDE / "loadcase.toml")
    data["joint"][joint] |= changed
    mech = api.read_design(SLIDE / "main.asm.txt")
    return api.analyse_mechanism(mech, data, samples=20)[1].works


def analysed(folder, files, loadcase, samples=20):
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    (folder / "loadcase.toml").write_text(loadcase, encoding="utf-8")
    return api.analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=samples)


def verdict(folder, files, loadcase, samples=20):
    return analysed(folder, files, loadcase, samples)[1].works


# A table on three cranks, the middle pivot a little low.
CRANKS = {
    "crank.part.txt": """partdown 3
part "crank" {
  material "PLA"
  made by print
  param span = 30 mm "Between pin centres"
  sketch s on xy(-2 mm) { outline = slot(from: [0, 0], to: [span, 0], width: 10 mm) - circle(d: 4.2 mm) - circle(d: 4.2 mm, center: [span, 0]) }
  bar = extrude(s, 4 mm)
  frame near = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame far = place(origin: [span, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "frame.part.txt": """partdown 3
part "Frame" {
  material "PLA"
  made by print
  param low = 0.02 mm "How far the middle pivot sits too low"
  sketch b on xy(-10 mm) { outline = rect(150 mm, 20 mm, center: [60 mm, 0]) }
  plate = extrude(b, 4 mm)
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame b = place(origin: [60 mm, -low, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame c = place(origin: [120 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "main.asm.txt": """partdown 3
assembly "Table on three cranks" {
  use frame_ = part("frame.part")
  use left = part("crank.part")
  use right = part("crank.part")
  use mid = part("middle.part")
  use table = part("table.part")
  joint motor = revolute(frame_.a, left.near, same_way: true, at: 90 deg, free: true)
  joint left_pin = revolute(left.far, table.a, same_way: true, at: -90 deg, free: true)
  joint right_pivot = revolute(frame_.c, right.near, same_way: true, at: 90 deg, free: true)
  close right_pin = revolute(table.c, right.far, same_way: true)
  joint mid_pivot = revolute(frame_.b, mid.near, same_way: true, at: 90 deg, free: true)
  close mid_pin = revolute(table.b, mid.far, same_way: true)
}
""",
    "middle.part.txt": """partdown 3
part "middle" {
  material "PLA"
  made by print
  param span = 30.02 mm "Between pin centres"
  sketch s on xy(-2 mm) { outline = slot(from: [0, 0], to: [span, 0], width: 10 mm) - circle(d: 4.2 mm) - circle(d: 4.2 mm, center: [span, 0]) }
  bar = extrude(s, 4 mm)
  frame near = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame far = place(origin: [span, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "table.part.txt": """partdown 3
part "Table" {
  material "PLA"
  made by print
  sketch s on xy(2 mm) { outline = slot(from: [0, 0], to: [120 mm, 0], width: 12 mm) }
  bar = extrude(s, 4 mm)
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame b = place(origin: [60 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame c = place(origin: [120 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
}
PIN = """type = "plain_pin"
d = "4 mm"
length = "4 mm"
clearance = "0.2 mm"
pin = "hardened steel"
bush = "PLA"
"""
CRANKS_CASE = """[gravity]
direction = [0, -1, 0]
[drive]
joint = "motor"
sweep = ["60 deg", "120 deg"]
stroke_time = "1 s"
motor_torque = "0.5 N*m"
[duty]
life = "10 h"
[[load]]
name = "tray"
body = "table"
at = "b"
force = "5 N"
direction = [0, -1, 0]
""" + "".join(
    f"[joint.{name}]\n{PIN}"
    for name in ("motor", "left_pin", "right_pivot", "right_pin", "mid_pivot", "mid_pin")
)


def test_a_misfit_smaller_than_the_play_turns_and_names_the_play_it_takes(tmp_path):
    works = verdict(tmp_path, CRANKS, CRANKS_CASE)
    assert works.state != "no"
    assert "The parts do not quite fit: they take up 0.0021 of the 0.4 mm of play" in works.verdict


def test_the_same_misfit_with_no_play_locks(tmp_path):
    tight = CRANKS_CASE.replace('clearance = "0.2 mm"', 'clearance = "0 mm"')
    works = verdict(tmp_path, CRANKS, tight)
    assert works.verdict.startswith("It won't work: the parts lock at 100 deg.")


CAM = {
    "base.part.txt": """partdown 3
part "Base" {
  sketch s on xy(-30 mm) { outline = rect(20 mm, 20 mm) }
  body = extrude(s, 5 mm)
  frame axle = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame rail = place(origin: [0, 0, 0], z: [0, 1, 0], x: [0, 0, 1])
}
""",
    "cam.part.txt": """partdown 3
part "Cam" {
  material "PLA"
  sketch s on xy(-5 mm) { outline = circle(d: 40 mm, center: [10 mm, 0]) }
  body = extrude(s, 10 mm)
  frame bore = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame face = place(origin: [10 mm, 20 mm, 0], z: [0, 1, 0], x: [0, 0, 1])
}
""",
    "follower.part.txt": """partdown 3
part "Follower" {
  material "PLA"
  sketch s on xy(-5 mm) { outline = rect(20 mm, 10 mm, center: [0, 5 mm]) }
  body = extrude(s, 10 mm)
  frame guide = place(origin: [0, 0, 0], z: [0, 1, 0], x: [0, 0, 1])
  frame pad = place(origin: [0, 0, 0], z: [0, 1, 0], x: [0, 0, 1])
}
""",
    "main.asm.txt": """partdown 3
assembly "cam" {
  use base = part("base.part")
  use cam = part("cam.part")
  use follower = part("follower.part")
  joint motor = revolute(base.axle, cam.bore, same_way: true, at: 90 deg, free: true)
  joint slide = prismatic(base.rail, follower.guide, same_way: true, at: 30 mm)
  close contact = rides(cam.face, follower.pad)
}
""",
}
CAM_CASE = """
[drive]
joint = "motor"
speed = "30 rpm"
motor_torque = "0.5 N*m"
[duty]
life = "10 h"
[[load]]
name = "valve"
body = "follower"
at = "pad"
force = "20 N"
direction = [0, -1, 0]
"""


def test_a_cam_is_not_called_broken(tmp_path):
    works = verdict(tmp_path, CAM, CAM_CASE)
    assert works.verdict.startswith("Can't say whether it works: cam contact is not worked out")


def arm(limit="", material='"mild steel"', length=200):
    """A flat bar on a hinge along z, swung out from level by a small motor."""
    made = f"  material {material}\n" if material else ""
    return {
        "base.part.txt": """partdown 3
part "Base" {
  sketch s on xy(-30 mm) { outline = rect(20 mm, 20 mm) }
  body = extrude(s, 10 mm)
  frame axis = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
        "arm.part.txt": f"""partdown 3
part "Arm" {{
{made}  sketch s on xy(-10 mm) {{ outline = rect({length} mm, 30 mm, center: [{length / 2} mm, 0]) }}
  body = extrude(s, 20 mm)
  frame hub = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame tip = place(origin: [{length} mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}}
""",
        "main.asm.txt": f"""partdown 3
assembly "arm" {{
  use base = part("base.part")
  use arm = part("arm.part")
  joint hinge = revolute(base.axis, arm.hub, same_way: true, at: 0 deg, free: true{limit})
}}
""",
    }


ARM_CASE = """
[gravity]
direction = [0, -1, 0]
[drive]
joint = "hinge"
sweep = ["0 deg", "90 deg"]
stroke_time = "2 s"
motor_torque = "0.2 N*m"
motor_speed = "60 rpm"
[duty]
life = "10 h"
[[load]]
name = "touch"
body = "arm"
at = "tip"
force = "0.1 N"
direction = [0, -1, 0]
[joint.hinge]
type = "plain_pin"
d = "8 mm"
length = "20 mm"
clearance = "0.5 mm"
pin = "hardened steel"
bush = "SAE 841 bronze"
"""


def test_a_limit_that_could_not_be_read_is_not_passed(tmp_path):
    files = arm(limit=", limit: [0, 25 deg]")
    works = verdict(
        tmp_path, files, ARM_CASE + '[part.arm]\nmass = "1 g"\ncom = ["0 mm", "0 mm", "0 mm"]\n'
    )
    assert works.verdict.startswith(
        "Can't say whether it works: the limit at hinge could not be read"
    )


def weighed(**drive):
    """The arm with its weight given, and these lines in place of the drive's."""
    case = ARM_CASE
    for key, value in drive.items():
        old = next((s for s in case.splitlines() if s.startswith(f"{key} =")), None)
        case = (
            case.replace(old, f"{key} = {value}")
            if old
            else case.replace("[duty]", f"{key} = {value}\n[duty]")
        )
    return case + (
        '[part.arm]\nmass = "0.944 kg"\ncom = ["100 mm", "0 mm", "0 mm"]\n'
        'inertia = ["1.02e-4 kg*m2", "3.178e-3 kg*m2", "3.217e-3 kg*m2"]\n'
    )


@pytest.mark.parametrize("stroke", ["0.3 s", "0.385 s"])
def test_a_motor_that_is_too_slow_is_told_so_and_not_to_be_far_stronger(tmp_path, stroke):
    case = weighed(stroke_time=f'"{stroke}"', motor_torque='"4 N*m"', motor_speed='"0.16 s/60deg"')
    ctx, ranking = analysed(tmp_path, arm(), case)
    works = ranking.works
    assert works.verdict.startswith("It won't work: the motor is too slow")
    assert works.lead.mode.fixes[0].parameter in ("drive.motor_speed", "drive.stroke_time")
    for check in works.checks:
        torques = [f.to for f in check.mode.fixes if f.parameter == "drive.motor_torque"]
        assert not any(to > 8 for to in torques)


def test_a_servo_that_only_just_reaches_says_both_angles(tmp_path):
    works = verdict(tmp_path, arm(), weighed(motor_torque='"4 N*m"', motor_travel='"100 deg"'))
    assert "he motor goes 100 deg and the motion needs 90 deg" in works.verdict


def test_a_motor_that_overheats_in_minutes_is_in_the_first_sentence(tmp_path):
    works = verdict(tmp_path, arm(), weighed(motor_torque='"1.5 N*m"'))
    assert works.state == "barely"
    first = works.verdict.split(". ")[0]
    assert "not for long" in first and "he motor overheats after" in works.verdict


def test_a_screw_that_the_load_drives_back_is_said(tmp_path):
    works = slide("turn", friction=0.04)
    assert "can drive turn backwards once the motor is off" in works.verdict


def test_a_longer_guide_is_offered_for_a_jam():
    works = slide("rail", length="30 mm")
    jam = next(c.mode for c in works.checks if c.mode.id == "drive.jam")
    assert jam.reserve[0] < 1
    assert [f.parameter for f in jam.fixes] == ["rail.length"]


def unweighed_arm(folder, files):
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    (folder / "loadcase.toml").write_text(ARM_CASE, encoding="utf-8")
    return api.analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=20)[1].works


def test_a_heavy_arm_whose_weight_was_not_given_is_not_passed(tmp_path):
    works = unweighed_arm(tmp_path, arm())
    assert works.verdict.startswith("Can't say whether it works: the weight of arm is not known.")
    # 200 x 30 x 20 mm of steel.
    assert "arm 94" in works.gaps[0].reason


def test_a_weight_that_is_small_beside_the_loads_is_not_asked_for(tmp_path):
    works = unweighed_arm(tmp_path, arm(material='"PLA"', length=10))
    assert not any(g.where == "weight" for g in works.gaps)


def test_a_part_of_unknown_size_is_named(tmp_path):
    works = unweighed_arm(tmp_path, arm(material=""))
    assert works.verdict.startswith("Can't say whether it works: the weight of arm is not known.")
    assert "no size or material" in works.gaps[0].reason


def test_a_mass_with_no_centre_is_not_taken_to_act_at_the_hinge(tmp_path):
    for name, text in arm(material="").items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    case = ARM_CASE + '[part.arm]\nmass = "0.944 kg"\n'
    (tmp_path / "loadcase.toml").write_text(case, encoding="utf-8")
    works = api.analyse(tmp_path / "main.asm.txt", tmp_path / "loadcase.toml", samples=20)[1].works
    assert works.verdict.startswith("Can't say whether it works: where the weight of arm acts")
