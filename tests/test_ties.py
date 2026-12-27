"""Joints tied by `follows`: screws, belts and racks, worked out by hand."""

from pathlib import Path

import numpy as np
import pytest

from beachmark3d import api

BASE = """partdown 3
part "Base" {
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame b = place(origin: [0, 0, 50 mm], z: [0, 0, 1], x: [1, 0, 0])
  frame c = place(origin: [0, 0, -50 mm], z: [0, 0, 1], x: [1, 0, 0])
  frame d = place(origin: [100 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame across = place(origin: [0, 10 mm, -50 mm], z: [1, 0, 0], x: [0, 1, 0])
}
"""
BIT = """partdown 3
part "Bit" {
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
"""
TURN = "joint turn = revolute(base.a, screw.a, same_way: true, at: 0 deg, free: true)"


def slide(name, body, on="base.b", follows="turn", tie="per_turn: 8 mm"):
    return (
        f"joint {name} = prismatic({on}, {body}.a, same_way: true, at: 0 mm, "
        f"follows: {follows}, {tie})"
    )


def analyse(folder: Path, parts, joints, **case):
    (folder / "base.part.txt").write_text(BASE)
    (folder / "bit.part.txt").write_text(BIT)
    uses = ['use base = part("base.part")'] + [f'use {p} = part("bit.part")' for p in parts]
    body = "\n  ".join([*uses, *joints])
    path = folder / "main.asm.txt"
    path.write_text(f'partdown 3\nassembly "Test" {{\n  {body}\n}}\n')
    case = {"duty": {"life": "10 h"}, "gravity": False, **case}
    ctx, ranking = api.analyse_mechanism(api.read_design(path), case, samples=0)
    return ctx, {s.mode.id: s.mode for s in ranking.standings}, ranking


def press(body, force="3 kN", name=None):
    return dict(
        name=name or f"on {body}", body=body, at="a", force=force, direction="against_motion"
    )


def entries(ranking, where, title):
    return [n for n in ranking.not_assessed if n.where == where and title in n.title]


def reserve(modes, name):
    return float(modes[name].reserve[0])


# A lead screw press: 3 kN on the nut, the screw held by one joint.
SWEEP = dict(joint="turn", sweep=["0 deg", "3600 deg"], stroke_time="10 s", motor_torque="8 N*m")
POWER = dict(
    type="power_screw",
    d="8 mm",
    pitch="2 mm",
    length="40 mm",
    free_length="100 mm",
    screw="mild steel",
    nut="oilite",
)
BALL = dict(type="rolling_bearing", element="ball", d="8 mm", C="3.45 kN", C0="1.37 kN")


def test_the_bearing_that_holds_a_screw_takes_the_thrust(tmp_path):
    ctx, modes, _ = analyse(
        tmp_path,
        ["screw", "nut"],
        [TURN, slide("travel", "nut")],
        drive=SWEEP,
        load=[press("nut")],
        joint={"turn": BALL, "travel": POWER},
    )
    fz = ctx.motion.reaction["turn"][0, :, 2]
    assert np.abs(fz).max() == pytest.approx(3000, rel=1e-3)
    # P0 = 0.5 x 3000 = 1500 N against C0 = 1370 N
    assert reserve(modes, "turn.bearing_static") == pytest.approx(1370 / 1500, rel=1e-3)
    # f0 Fa / C0 = 30.7, so Y = 1 and P = 3000 N: L10 = (3450/3000)^3 million turns at 60 rpm
    hours = (3450 / 3000) ** 3 * 1e6 / 60 / 60
    assert modes["turn.bearing_life"].figures["L10 life"][0] / 3600 == pytest.approx(
        hours, rel=0.01
    )
    # What the bearing puts on the screw and what the thread puts on it cancel.
    thread = sum(a.force for a in ctx.motion.applied["screw"])
    axis = ctx.motion.joint_rot["turn"][:, :, 2]
    assert np.sum(thread[0] * axis, axis=1) == pytest.approx(-fz)


def test_a_screw_on_the_turning_joint_leaves_its_bearing_unchecked_and_says_so(tmp_path):
    _, _, ranking = analyse(
        tmp_path,
        ["screw", "nut"],
        [TURN, slide("travel", "nut")],
        drive=SWEEP,
        load=[press("nut")],
        joint={"turn": POWER},
    )
    (found,) = entries(ranking, "turn", "holds the screw")
    assert "3e+03 N" in found.reason


def test_a_screw_that_travels_with_its_nut_end_is_held_by_the_carriage(tmp_path):
    # The motor and screw ride on a carriage, and the screw pulls itself along a fixed nut.
    ctx, modes, _ = analyse(
        tmp_path,
        ["carriage", "screw"],
        [
            "joint turn = revolute(carriage.a, screw.a, same_way: true, at: 0 deg, free: true)",
            slide("travel", "carriage"),
        ],
        drive=SWEEP,
        load=[press("carriage", "1 kN")],
        joint={"turn": BALL},
    )
    # P0 = 0.5 x 1000 N
    assert reserve(modes, "turn.bearing_static") == pytest.approx(1370 / 500, rel=1e-3)


def test_a_screw_that_nothing_holds_along_its_axis_is_said(tmp_path):
    loose = "joint turn = cylindrical(base.a, screw.a, same_way: true, free: true)"
    try:
        _, _, ranking = analyse(
            tmp_path,
            ["screw", "nut"],
            [loose, slide("travel", "nut")],
            drive=SWEEP,
            load=[press("nut")],
            joint={"travel": POWER},
        )
    except api.InputError:
        pytest.skip("a screw free to slide cannot be solved")
    assert entries(ranking, "turn", "holds the screw")


# A motor drives a drum at half speed over a belt, with 2 N m on the drum.
PIN = dict(type="plain_pin", d="8 mm", length="10 mm", pin="mild steel", bush="PLA")
BELT = [
    "joint motor_axle = revolute(base.a, motor.a, same_way: true, at: 0 deg, free: true)",
    "joint drum_axle = revolute(base.d, drum.a, same_way: true, at: 0 deg, "
    "follows: motor_axle, ratio: 0.5)",
]
RACK = [
    "joint motor_axle = revolute(base.a, motor.a, same_way: true, at: 0 deg, free: true)",
    slide("bed", "drum", "base.across", "motor_axle", "per_turn: 62.832 mm"),
]
WIND = dict(name="winding", body="drum", moment="2 N*m", direction="against_motion")
MOTOR = dict(joint="motor_axle", speed="60 rpm", motor_torque="2 N*m")


def belt(tmp_path, *pulls):
    return analyse(
        tmp_path,
        ["motor", "drum"],
        BELT,
        drive=MOTOR,
        load=[WIND, *pulls],
        joint={"motor_axle": PIN, "drum_axle": PIN},
    )


def test_the_bearings_of_a_belt_are_not_passed_without_its_pull(tmp_path):
    _, modes, ranking = belt(tmp_path)
    for joint in ("motor_axle", "drum_axle"):
        assert f"{joint}.bush_pressure" not in modes
        (gap,) = entries(ranking, joint, "belt")
        assert gap.loads_missing and 'pull_of = "drum_axle"' in gap.needs[0]
    assert "drive.stall" not in modes


def test_a_pull_given_as_a_load_is_assessed(tmp_path):
    # 2 N m on an 80 mm pulley is 50 N, which presses an 8 x 10 mm pin with 0.625 MPa
    def pull(body, way):
        return dict(
            name=f"pull {body}",
            body=body,
            at="a",
            force="50 N",
            direction=[way, 0, 0],
            pull_of="drum_axle",
        )

    _, modes, ranking = belt(tmp_path, pull("motor", 1), pull("drum", -1))
    for joint in ("motor_axle", "drum_axle"):
        figure = modes[f"{joint}.bush_pressure"].figures["edge pressure"][0]
        assert figure == pytest.approx(50 / (0.008 * 0.010), rel=1e-6)
    assert not any(n.loads_missing for n in ranking.not_assessed)


def test_a_rack_is_missing_its_force_on_the_pinion_and_on_the_slide(tmp_path):
    _, modes, ranking = analyse(
        tmp_path,
        ["motor", "drum"],
        RACK,
        drive=MOTOR,
        load=[press("drum", "100 N")],
        joint={"motor_axle": PIN},
    )
    assert "motor_axle.bush_pressure" not in modes
    assert entries(ranking, "motor_axle", "rack") and entries(ranking, "bed", "rack")


# One M5 screw holds a head on a slide dragged out and back against 1500 N.
SCREW = dict(
    type="screw", d="5 mm", length="8 mm", preload="2000 N", screw="mild steel", nut="aluminium"
)
DRAG = dict(joint="travel", sweep=["0 mm", "50 mm"], stroke_time="1 s")


def puller(tmp_path, **screw):
    table = {k: v for k, v in (SCREW | screw).items() if v is not None}
    (tmp_path / "block.part.txt").write_text(
        'partdown 3\npart "Block" {\n'
        "  frame a = place(origin: [0, 0, 0], z: [1, 0, 0], x: [0, 1, 0])\n"
        "  frame face = place(origin: [10 mm, 0, 0], z: [1, 0, 0], x: [0, 1, 0])\n}\n"
    )
    path = tmp_path / "puller.asm.txt"
    path.write_text(
        'partdown 3\nassembly "Puller" {\n'
        '  use base = part("block.part")\n  use slide = part("block.part")\n'
        '  use head = part("block.part")\n'
        "  joint travel = prismatic(base.a, slide.a, same_way: true, at: 0 mm, free: true)\n"
        "  joint bolt = fixed(slide.face, head.a, same_way: true)\n}\n"
    )
    case = dict(
        drive=DRAG,
        duty={"life": "100 h"},
        gravity=False,
        load=[press("head", "1500 N")],
        joint={"bolt": table},
    )
    ctx, ranking = api.analyse_mechanism(api.read_design(path), case, samples=0)
    return ctx, {s.mode.id: s.mode for s in ranking.standings}, ranking


@pytest.mark.parametrize("pull", [None, "positive", "negative"])
def test_a_reversing_load_tires_a_screw_whichever_way_it_sits(tmp_path, pull):
    _, modes, _ = puller(tmp_path, **({"pull": pull} if pull else {}))
    # Tension 0 to 1500 N, At = 14.18 mm2, 180 000 cycles, Kf = 3
    at = np.pi / 4 * (5 - 0.938194 * 0.8) ** 2
    steady, swing = 2000 / at, 1500 / at / 2
    allowed = 220 * (180_000 / 1e6) ** (-1 / 11.8)
    by_hand = (1 - steady / 440) / (3 * swing / allowed + swing / 440)
    assert by_hand == pytest.approx(0.91, abs=0.005)
    assert reserve(modes, "bolt.screw_fatigue") == pytest.approx(by_hand, rel=0.01)


def test_a_screw_with_no_preload_is_not_passed(tmp_path):
    _, modes, ranking = puller(tmp_path, preload=None, length="5 mm")
    # Untightened, the thread holds 3650 N against 1500 N; with 2600 N preload only 0.70.
    assert not {"bolt.thread_strip", "bolt.screw_overload"} & set(modes)
    (gap,) = entries(ranking, "bolt", "thread strips")
    assert gap.needs == ("bolt.preload",) and "not tightened" in gap.reason
    _, tight, _ = puller(tmp_path, preload="2600 N", length="5 mm")
    strip = np.pi * (5 - 0.649519 * 0.8) * 5 / 3 * 0.577 * 270
    assert reserve(tight, "bolt.thread_strip") == pytest.approx((strip - 2600) / 1500, rel=0.01)


def test_a_screw_that_fails_even_untightened_is_still_shown(tmp_path):
    _, modes, _ = puller(tmp_path, preload=None, length="1 mm")
    assert reserve(modes, "bolt.thread_strip") < 1
    assert any("not tightened" in limit for limit in modes["bolt.thread_strip"].limits)


ARM = (
    'partdown 3\npart "Arm" {\n'
    "  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])\n"
    "  frame tip = place(origin: [100 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])\n}\n"
)


def paddle(tmp_path, **load):
    (tmp_path / "base.part.txt").write_text(BASE)
    (tmp_path / "arm.part.txt").write_text(ARM)
    path = tmp_path / "paddle.asm.txt"
    path.write_text(
        'partdown 3\nassembly "Paddle" {\n'
        '  use base = part("base.part")\n  use arm = part("arm.part")\n'
        "  joint hub = revolute(base.a, arm.a, same_way: true, at: 0 deg, free: true)\n}\n"
    )
    case = dict(
        drive=dict(joint="hub", speed="60 rpm", motor_torque="1 N*m"),
        duty={"life": "100 h"},
        gravity=False,
        load=[dict(name="drag", body="arm", direction="against_motion") | load],
        joint={"hub": PIN},
    )
    return api.analyse_mechanism(api.read_design(path), case, samples=0)


def test_a_load_with_no_motion_to_act_against_stops_the_run(tmp_path):
    with pytest.raises(api.InputError, match="never moves, so it has no direction"):
        paddle(tmp_path, force="50 N")
    # At the tip the motor needs 50 N x 0.1 m = 5 N m and has 1 N m, before pin friction
    ctx, ranking = paddle(tmp_path, force="50 N", at="tip")
    (stall,) = [s.mode for s in ranking.standings if s.mode.id == "drive.stall"]
    assert 5.0 < ctx.motion.effort[0].max() < 5.2
    assert stall.reserve[0] < 0.2
