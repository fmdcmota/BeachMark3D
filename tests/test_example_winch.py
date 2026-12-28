"""The geared winch example against a hand calculation."""

from pathlib import Path

import numpy as np
import pytest

from beachmark3d.api import analyse
from beachmark3d.checks.run import run_checks

FOLDER = Path(__file__).parents[1] / "examples" / "geared_winch"

# Inputs, SI
CORD = 30.0  # N
DRUM_R = 0.015
MOTOR = 0.3  # N m
MODULE, Z_PINION, Z_WHEEL, FACE = 0.002, 15, 45, 0.008
ALPHA = np.radians(20)
SHAFT_R = 0.004
Y_DRUM, Y_BEARING, Y_WHEEL = 0.030, 0.060, 0.075  # from the bush, along the shaft
MU_BUSH = 0.4  # PLA on steel, dry
MU_BALL = 0.002
PLA_YIELD_ACROSS = 51e6 * 0.33  # Pa
Y15 = 0.290  # Lewis form factor, 15 teeth (Shigley table 14-2)


def by_hand():
    """Cord to shaft torque, tooth force and both bearings, with the bearings' friction."""
    r_pinion, r_wheel = MODULE * Z_PINION / 2, MODULE * Z_WHEEL / 2
    cord_torque = CORD * DRUM_R
    friction = 0.0
    for _ in range(20):
        shaft_torque = cord_torque + friction
        tangential = shaft_torque / r_wheel  # down on the gear
        radial = tangential * np.tan(ALPHA)  # away from the pinion
        # Moments about the bush give the ball bearing; the sum of forces gives the bush.
        bearing = np.array([-radial * Y_WHEEL, CORD * Y_DRUM + tangential * Y_WHEEL]) / Y_BEARING
        bush = np.array([-radial, CORD + tangential]) - bearing  # (x, up)
        # A loose shaft in a bush rubs on its friction circle.
        friction = SHAFT_R * MU_BUSH / np.hypot(1, MU_BUSH) * np.linalg.norm(bush)
        friction += SHAFT_R * MU_BALL * np.linalg.norm(bearing)
    return {
        "shaft torque": shaft_torque,
        "motor torque": tangential * r_pinion,
        "tangential": tangential,
        "tooth": tangential / np.cos(ALPHA),
        "bush": np.linalg.norm(bush),
        "bearing": np.linalg.norm(bearing),
    }


@pytest.fixture(scope="module")
def result():
    return analyse(FOLDER / "main.asm.txt", FOLDER / "loadcase.toml", samples=50)


def test_forces_and_torques(result):
    motion, hand = result[0].motion, by_hand()
    radial = {j: np.hypot(*motion.reaction[j][0, :, :2].T) for j in ("motor", "bush", "bearing")}

    # No friction involved: the ratio, the pressure angle and the balance of forces.
    assert motion.spin["bush"] == pytest.approx(-motion.spin["motor"] * Z_PINION / Z_WHEEL)
    x, y = np.abs(motion.reaction["motor"][0, 0, :2])
    assert min(x, y) / max(x, y) == pytest.approx(np.tan(ALPHA), rel=1e-6)

    assert motion.effort[0] == pytest.approx(hand["motor torque"], rel=0.005)
    assert np.abs(motion.mesh_force["reduction"][0]) == pytest.approx(hand["tooth"], rel=0.005)
    assert radial["motor"] == pytest.approx(hand["tooth"], rel=0.005)
    # The tool lets the two bearings share a little tilting moment, so not exact statics.
    assert radial["bush"] == pytest.approx(hand["bush"], rel=0.02)
    assert radial["bearing"] == pytest.approx(hand["bearing"], rel=0.02)


def test_stall_and_pinion_bending(result):
    modes = {s.mode.id: s.mode for s in result[1].standings}
    hand = by_hand()
    # Sliding between the teeth: with contact ratios e1 and e2 the loss is mu Hv of the work.
    teeth = np.array([Z_PINION, Z_WHEEL])
    tips = np.arccos(teeth * np.cos(ALPHA) / (teeth + 2))
    e1, e2 = teeth * (np.tan(tips) - np.tan(ALPHA)) / (2 * np.pi)
    lost = 0.45 * np.pi * (1 / teeth).sum() * (1 - e1 - e2 + e1**2 + e2**2)
    assert lost == pytest.approx(0.087, abs=0.001)
    needed = hand["motor torque"] * (1 + lost)
    assert modes["drive.stall"].reserve[0] == pytest.approx(MOTOR / needed, rel=0.005)

    stress = hand["tangential"] / (FACE * MODULE * Y15)  # Lewis, no speed factor for plastic
    bending = modes["reduction.a_tooth_bending"]
    assert bending.figures["bending stress"][0] == pytest.approx(stress, rel=0.005)
    assert bending.reserve[0] == pytest.approx(PLA_YIELD_ACROSS / stress, rel=0.005)


def test_one_cycle_is_a_whole_turn_of_the_drum(result):
    motion = result[0].motion
    assert motion.period == pytest.approx(3.0)  # three turns of the pinion at 60 rpm
    assert "one cycle is 3 turns of the drive" in motion.notes


def test_shaft_bends_both_ways_as_it_turns(result):
    """The drum and wheel are separate parts, so their loads reach the shaft through them."""
    mode = next(s.mode for s in result[1].standings if s.mode.id == "shaft.fatigue")
    hand = by_hand()
    # The largest bending moment is at the ball bearing, from the gear on the overhang.
    moment = hand["tooth"] * (Y_WHEEL - Y_BEARING)
    bending = 32 * moment / (np.pi * (2 * SHAFT_R) ** 3)
    # A stress factor of 1.5 is assumed. The teeth meet at the height of the wheel.
    alternating = mode.figures["alternating stress"][0]
    assert alternating == pytest.approx(1.5 * max(bending, bending_at_drum(hand)), rel=0.02)
    assert not any("do not balance" in x or "not known" in x for x in mode.limits)


def bending_at_drum(hand):
    moment = hand["bush"] * Y_DRUM
    return 32 * moment / (np.pi * (2 * SHAFT_R) ** 3)


def test_the_teeth_mesh_and_the_drawn_play_is_used(result):
    ctx, ranking = result
    # Whether it works is not ranked.
    modes = {m.id: m for m in run_checks(ctx)[0]}
    # u 9.505 and 20.515, s 20.521, pb 5.904 mm
    assert modes["reduction.mesh"].reserve[0] == pytest.approx(1.609, abs=0.001)
    assert modes["bush.fit"].reserve[0] == pytest.approx(0.2 / 0.15)  # an 8.2 mm bore on 8 mm
    assert ctx.mech.interfaces["bush"].drawn_clearance.source == "the drawing"
