import numpy as np
import pytest
from fakes import Library, steel
from rigs import closure, mesh, two_shafts

from beachmark3d.checks.base import Context
from beachmark3d.checks.gear import GEAR, mesh_check
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

CHECKS = {f.__name__: f for f in GEAR}
LBF, INCH = 4.4482216, 0.0254
# Shigley's straight bevel example as worked in
# https://gennonotes.github.io/EMEC-4438/EngDes2-W12.pdf : 21 and 35 teeth, 20 degrees,
# shafts at 75 degrees, mean radii 2.230 and 3.717 in, Wt = 1413 lbf.
WT, PINION, WHEEL = 1413 * LBF, (459.7 * LBF, 230.6 * LBF), (341.7 * LBF, 384.3 * LBF)


def pair():
    angle, cone_a = np.radians(75), np.radians(26.641)
    cone_b = angle - cone_a
    mean, width = 2 * 2.230 * INCH / 21, 0.02
    distance = 2.230 * INCH / np.sin(cone_a)
    apex = np.array([0, 0, distance * np.cos(cone_a)])
    axis = np.array([np.sin(angle), 0, -np.cos(angle)])
    across = np.array([np.cos(angle), 0, np.sin(angle)])
    rot = np.column_stack([across, np.cross(axis, across), axis])
    second = apex + distance * np.cos(cone_b) * axis
    mech = two_shafts(second, WT * 3.717 * INCH, rot)
    mesh(mech, teeth_a=21, teeth_b=35, module=mean + width * np.sin(cone_a) / 21,
         pressure_angle=np.radians(20), face_width=width)  # fmt: skip
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    return mech, motion, Context(mech, motion, Sampler(0), lib)


def test_forces_on_both_shafts():
    mech, motion, _ = pair()
    for joint, (radial, axial) in (("ja", PINION), ("jb", WHEEL)):
        force = motion.reaction[joint][0, 0, :3]
        assert np.hypot(*force[:2]) == pytest.approx(np.hypot(WT, radial), rel=2e-3)
        assert abs(force[2]) == pytest.approx(axial, rel=2e-3)
    for step in (0, 23):
        left, turning = closure(motion, mech, step)
        np.testing.assert_allclose(left, 0, atol=1e-6)
        np.testing.assert_allclose(turning, 0, atol=1e-6)


def test_the_teeth_push_each_gear_away_from_the_crossing():
    _, motion, _ = pair()
    # The bearing holds gear a, which is below the crossing, against a push downwards.
    assert motion.reaction["ja"][0, 0, 2] > 0
    assert motion.reaction["jb"][0, 0, 2] < 0


def test_teeth_are_those_on_the_back_cone():
    _, _, ctx = pair()
    gears = ctx.mech.gears["m"]
    bend = CHECKS["bending_yield_a"](ctx, gears)
    # 21 / cos 26.641 = 23.49 teeth: Y between 22 (0.331) and 24 (0.337) is 0.3355.
    assert bend.figures["form factor Y"][0] == pytest.approx(0.3357, abs=5e-4)
    assert mesh_check(ctx, gears).reserve[0] > 1.2
