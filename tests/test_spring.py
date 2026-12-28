"""Springs against Shigley's example 10-1 and hand sums."""

import math

import numpy as np
import pytest
from fakes import exact
from rigs import body

from beachmark3d.checks import spring
from beachmark3d.checks.base import Context
from beachmark3d.checks.run import run_checks
from beachmark3d.dynamics import Machine, Setting, run
from beachmark3d.library import Library
from beachmark3d.model import Drive, Duty, Joint, Mechanism, Spring
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

INCH, LBF, KPSI = 0.0254, 4.4482216152605, 6.894757e6
# Example 10-1: no. 16 music wire, 7/16 in outside, 12.5 turns, squared ends.
D_WIRE, D_COIL, ACTIVE = 0.037 * INCH, 0.400 * INCH, 10.5


def test_strength_and_load_at_yield_match_the_book():
    sut = spring.strength("music", D_WIRE)
    assert sut / KPSI == pytest.approx(324, rel=0.003)
    # The book takes Bergstrasser's factor, 1.124; Wahl's is 1.133.
    load = math.pi * D_WIRE**3 * 0.45 * sut / (8 * spring.wahl(D_COIL / D_WIRE) * D_COIL)
    assert load / LBF == pytest.approx(6.46 * 1.124 / 1.1334, rel=0.005)


def test_rate_matches_the_book():
    k = spring.wire_rate("push", "music", D_WIRE, D_COIL, ACTIVE)
    # 4.13 lbf/in with G = 11.85 Mpsi = 81.7 GPa
    assert k / (LBF / INCH) == pytest.approx(4.13, rel=0.005)


def test_buckling_limit_of_steel_matches_equation_10_13():
    coil = 0.4 * INCH
    # 2.63 D / alpha is 10-12 with E / G = 2.6: 207 and 79.3 GPa.
    for alpha, free, folds in ((0.5, 2.09, False), (0.5, 2.12, True), (1.0, 1.10, True)):
        found = spring.buckling_deflection(free * INCH, coil, alpha, 207e9, 79.3e9)
        assert np.isfinite(found) == folds, (alpha, free)


def test_a_twist_spring_by_hand():
    # d = 2 mm, D = 16 mm, 5 coils, music wire: E d^4 / (10.8 D N) per turn.
    k = spring.wire_rate("twist", "music", 0.002, 0.016, 5)
    assert k * 2 * math.pi == pytest.approx(196.5e9 * 0.002**4 / (10.8 * 0.016 * 5))


ARM, ANCHOR, K, FREE = 0.05, np.array([0.12, 0.0, 0.0]), 800.0, 0.2


def lever(kind="push", **dims):
    """A lever turned once a second, with a spring from the frame to its end."""
    mech = Mechanism("lever")
    mech.bodies["lever"] = body("lever")
    mech.joints["pivot"] = Joint("pivot", "revolute", "world", "lever")
    mech.drive = Drive("pivot", speed=2 * np.pi)
    mech.duty = Duty(exact(3.6e6, "h"), exact(295.15, "degC"))
    mech.gravity = np.zeros(3)
    wire = dict(wire_d=exact(0.003), coil_d=exact(0.03), coils=exact(20.0))
    given = {"rate": exact(K, "N/mm"), "free_length": exact(FREE, "mm")} | wire | dims
    item = Spring("s", kind, b="lever", at_a=ANCHOR, at_b=np.array([ARM, 0, 0]), dims=given)
    item.wire = "music"
    mech.springs["s"] = item
    return mech


def by_hand(angle):
    """The spring's length, the torque to drive the lever, and the force in the spring."""
    end = ARM * np.array([np.cos(angle), np.sin(angle), 0 * angle]).T
    along = end - ANCHOR
    length = np.linalg.norm(along, axis=1)
    turn = ARM * np.array([-np.sin(angle), np.cos(angle), 0 * angle]).T
    squeeze = np.maximum(FREE - length, 0)
    return length, -K * squeeze * np.sum(along * turn, axis=1) / length, K * squeeze


def test_the_motor_and_the_pivot_carry_the_spring():
    mech = lever()
    motion = solve(mech, Sampler(0), Library.load(), steps=72)
    _, torque, force = by_hand(motion.drive)
    np.testing.assert_allclose(motion.effort[0], torque, atol=1e-9)
    pivot = np.linalg.norm(motion.reaction["pivot"][0, :, :3], axis=1)
    np.testing.assert_allclose(pivot, force, atol=1e-9)


def test_stress_and_coils_by_hand():
    mech = lever()
    motion = solve(mech, Sampler(0), Library.load(), steps=360)
    modes, _ = run_checks(Context(mech, motion, Sampler(0), Library.load()))
    found = {m.id: m for m in modes}
    # Longest force at the shortest length, 0.07 m: 800 (0.2 - 0.07) = 104 N.
    index = 10.0
    stress = (39 / 36 + 0.615 / index) * 8 * 104 * 0.03 / (math.pi * 0.003**3)
    sut = 2211e6 / 3.0**0.145
    assert found["s.stress"].reserve[0] == pytest.approx(0.45 * sut / stress, rel=0.002)
    solid = 0.003 * (22 + 1)
    squeeze = (FREE - solid) / (FREE - 0.07)
    assert found["s.solid"].reserve[0] == pytest.approx(squeeze, rel=0.002)
    # Fatigue by Goodman: the force runs from 800 (0.2 - 0.17) = 24 N to 104 N.
    unit = stress / 104
    swing, mean = 40 * unit, 64 * unit
    ultimate = 0.67 * sut
    endurance = 241e6 / (1 - 379e6 / ultimate)
    goodman = 1 / (swing / endurance + mean / ultimate)
    # 3.6 million turns wanted, so it is the endurance limit that counts.
    assert found["s.fatigue"].reserve[0] == pytest.approx(goodman, rel=0.002)


def test_the_time_simulation_carries_it_too():
    mech = lever()
    machine = Machine(mech, Library.load(), Setting("speed"))
    found = run(machine, 0.002, 1.0)
    _, torque, _ = by_hand(found["q"])
    np.testing.assert_allclose(found["torque"][1:-1], torque[1:-1], atol=0.02)


@pytest.mark.parametrize(("low", "high"), [(200, 300), (-250, -190), (0, 270)])
def test_a_twist_spring_more_than_half_a_turn_from_as_drawn(low, high):
    """The check must see the same wind-up as the motor, not one a whole turn away."""
    mech = lever("twist", rate=exact(0.05, "N*m/rad"), free_angle=exact(0.0))
    spring_ = mech.springs["s"]
    spring_.joint = "pivot"
    spring_.dims.update(wire_d=exact(0.002), coil_d=exact(0.016), coils=exact(5.0))
    mech.drive = Drive(
        "pivot",
        mode="sweep",
        start=math.radians(low),
        stop=math.radians(high),
        stroke_time=1.0,
    )
    motion = solve(mech, Sampler(0), Library.load(), steps=72)
    modes, _ = run_checks(Context(mech, motion, Sampler(0), Library.load()))
    most = 0.05 * math.radians(max(abs(low), abs(high)))
    assert np.abs(motion.peaks.effort).max() == pytest.approx(most, rel=1e-6)
    # Bending at the inner fibre, C = 8, against 0.78 of the music wire's strength.
    stress = (4 * 64 - 8 - 1) / (4 * 8 * 7) * 32 * most / (math.pi * 0.002**3)
    found = next(m for m in modes if m.id == "s.stress")
    assert found.reserve[0] == pytest.approx(0.78 * 2211e6 / 2.0**0.145 / stress, rel=1e-3)
