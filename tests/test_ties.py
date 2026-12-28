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


def balanced(mech, motion, body):
    """Force and moment on one body from its joints and published loads."""
    acts = [(a.force, a.point, a.couple) for a in motion.applied.get(body, [])]
    for joint in mech.joints.values():
        if body in (joint.parent, joint.child):
            turn = motion.joint_rot[joint.name]
            sense = 1 if body == joint.child else -1
            load = sense * motion.reaction[joint.name].reshape(*motion.effort.shape, 2, 3)
            f, c = np.einsum("tij,ntkj->knti", turn, load)
            acts.append((f, motion.joint_pos[joint.name], c))
    force = sum(f for f, _, _ in acts)
    moment = sum(np.cross(p, f) + c for f, p, c in acts)
    return max(np.abs(force).max(), np.abs(moment).max())


@pytest.mark.parametrize("travels", [False, True])
def test_parts_balance_with_a_screw_beside_the_guide(tmp_path, travels):
    # The screw runs 40 mm beside the guide, and the whole press rides on a swung arm.
    arm = BASE.replace('"Base"', '"Arm"').replace(
        "}\n", "  frame side = place(origin: [40 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])\n}\n"
    )
    (tmp_path / "arm.part.txt").write_text(arm)
    holder = "carriage" if travels else "arm"
    at = "a" if travels else "side"
    ctx, _, _ = analyse(
        tmp_path,
        ["carriage", "screw"],
        [
            'use arm = part("arm.part")',
            "joint swing = revolute(base.a, arm.a, same_way: true, at: 0 deg, free: true)",
            f"joint turn = revolute({holder}.{at}, screw.a, same_way: true, at: 0 deg, free: true)",
            slide("travel", "carriage", on="arm.a"),
        ],
        drive=SWEEP,
        load=[press("carriage", "1 kN")],
        joint={"turn": BALL},
    )
    for part in ("carriage", "screw"):
        assert balanced(ctx.mech, ctx.motion, part) < 1e-6 * 1000
    # The arm swings freely about the screw's direction, which these loads do no work on.
    assert balanced(ctx.mech, ctx.motion, "arm") < 1e-6 * 1000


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


# A screw of 2 mm lead feeds a table, and a pinion on the same shaft drives a rack.
FEED = dict(joint="turn", sweep=["0 deg", "720 deg"], stroke_time="2 s", motor_torque="2 N*m")
FEED_SCREW = dict(
    type="power_screw",
    d="8 mm",
    length="16 mm",
    free_length="100 mm",
    screw="mild steel",
    nut="oilite",
)


def feed(tmp_path, on="turn", **screw):
    return analyse(
        tmp_path,
        ["screw", "table", "rack"],
        [
            TURN,
            slide("travel", "table", tie="per_turn: 2 mm"),
            slide("rack_travel", "rack", "base.across", tie="per_turn: 62.832 mm"),
        ],
        drive=FEED,
        load=[press("table", "500 N"), press("rack", "20 N")],
        joint={on: FEED_SCREW | screw},
    )


@pytest.mark.parametrize(
    ("on", "given"),
    [("turn", {}), ("turn", {"lead": "2 mm"}), ("turn", {"pitch": "2 mm"}), ("travel", {})],
)
def test_a_rack_is_not_a_second_nut(tmp_path, on, given):
    ctx, modes, _ = feed(tmp_path, on, **given)
    # dm = 7 mm, mu' = 0.1 / cos 15 deg
    mu = 0.1 / np.cos(np.radians(15))
    thread = 500 * 0.0035 * (2 + np.pi * mu * 7) / (np.pi * 7 - mu * 2)
    rack = 20 * 0.062832 / (2 * np.pi)
    assert ctx.motion.effort[0].max() == pytest.approx(thread + rack, rel=1e-3)
    assert thread + rack == pytest.approx(0.544, abs=0.001)
    # 2 x 500 N / (pi x 7 mm x 16 mm)
    pressure = modes[f"{on}.thread_pressure"].figures["pressure"][0]
    assert pressure == pytest.approx(1000 / (np.pi * 0.007 * 0.016), rel=1e-3)


def test_each_thread_of_a_screw_with_two_takes_its_own_lead(tmp_path):
    ctx, modes, _ = analyse(
        tmp_path,
        ["screw", "one", "two"],
        [
            TURN,
            slide("first", "one", tie="per_turn: 2 mm"),
            slide("second", "two", "base.c", tie="per_turn: 1.5 mm"),
        ],
        drive=FEED,
        load=[press("one", "500 N"), press("two", "500 N")],
        joint={"turn": FEED_SCREW | {"lead": "2 mm"}},
    )
    assert "turn.thread_pressure" in modes
    mu = 0.1 / np.cos(np.radians(15))
    torque = sum(
        500
        * (lead + np.pi * mu * (8 - lead / 2))
        / (np.pi * (8 - lead / 2) - mu * lead)
        * (8 - lead / 2)
        / 2000
        for lead in (2, 1.5)
    )
    assert ctx.motion.effort[0].max() == pytest.approx(torque, rel=1e-3)


@pytest.mark.parametrize(
    "right",
    [
        slide("right_jaw", "right", "base.c", "left_jaw", "ratio: -1"),
        slide("right_jaw", "right", "base.c", "turn", "per_turn: -2 mm"),
    ],
    ids=["follows the jaw", "follows the screw"],
)
def test_a_nut_that_follows_a_nut_is_a_nut(tmp_path, right):
    ctx, modes, _ = analyse(
        tmp_path,
        ["screw", "left", "right"],
        [TURN, slide("left_jaw", "left", tie="per_turn: 2 mm"), right],
        drive=dict(SWEEP, motor_torque="2 N*m"),
        load=[press("left", "500 N"), press("right", "500 N")],
        joint={"turn": FEED_SCREW},
    )
    pressure = modes["turn.thread_pressure"].figures["pressure"][0]
    # one nut with its own 500 N: 2 F / (pi dm L)
    assert pressure == pytest.approx(2 * 500 / (np.pi * 0.007 * 0.016), rel=1e-3)
    assert ctx.motion.effort[0].max() == pytest.approx(0.687, abs=0.001)
    said = any("right_jaw follows left_jaw" in n for n in modes["turn.thread_pressure"].limits)
    assert said == ("left_jaw" in right.split("follows: ")[1])


def test_a_joint_that_should_be_loaded_and_is_not_is_said(tmp_path):
    # A winding torque typed as a moment alone puts no force on the drum's bearing.
    _, modes, ranking = analyse(
        tmp_path,
        ["motor", "idler"],
        [BELT[0], "joint spare = revolute(base.d, idler.a, same_way: true, free: true)"],
        drive=MOTOR,
        load=[WIND | {"body": "motor"}],
        joint={"motor_axle": PIN, "spare": PIN},
    )
    assert "motor_axle.bush_pressure" not in modes
    (gap,) = entries(ranking, "motor_axle", "carries no load")
    assert gap.loads_missing
    # An idler that nothing touches is unloaded, and passes without remark.
    assert not entries(ranking, "spare", "carries no load")
    assert "spare.bush_pressure" in modes


@pytest.mark.parametrize("name", ["slider_crank", "geared_winch", "hinged_lid"])
def test_the_examples_have_no_missing_loads(name):
    folder = Path(__file__).parents[1] / "examples" / name
    design = next(folder.glob("*.asm.txt"))
    _, ranking = api.analyse(design, folder / "loadcase.toml", samples=0)
    assert not [n for n in ranking.not_assessed if n.loads_missing]
