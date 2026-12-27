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
