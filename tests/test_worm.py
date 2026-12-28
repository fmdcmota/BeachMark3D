import numpy as np
import pytest
from fakes import Library, steel
from rigs import closure, mesh, two_shafts

from beachmark3d import loadcase
from beachmark3d.checks.base import Context
from beachmark3d.checks.run import run_checks
from beachmark3d.checks.worm import WORM
from beachmark3d.dynamics import CannotRun, Machine, Setting
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

CHECKS = {f.__name__: f for f in WORM}
ALONG_X = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]


def pair(starts=2, module=0.004, diameter=0.04, teeth=30, mu=0.05, torque=100.0, helps=False):
    """A worm along z drives a wheel whose shaft lies along x, `torque` N m against it."""
    apart = (diameter + module * teeth) / 2
    mech = two_shafts((0, apart, 0), torque, ALONG_X)
    mesh(mech, teeth_a=starts, teeth_b=teeth, module=module, pressure_angle=np.radians(20),
         face_width=0.02, worm_diameter=diameter, friction=mu)  # fmt: skip
    if helps:  # the load turns the wheel the way it is going
        mech.loads[0].direction = "with_world"
        mech.loads[0].vector = np.array([1.0, 0, 0])
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    return mech, motion, Context(mech, motion, Sampler(0), lib)


def test_torque_and_forces_with_friction():
    # tan(lead) = 2 x 4 / 40 = 0.2. Efficiency (cos20 - 0.05 x 0.2) / (cos20 + 0.05 / 0.2)
    # = 0.7815, so the worm needs 100 / (15 x 0.7815) = 8.531 N m. Force on the wheel's teeth
    # 100 / 0.06 = 1666.7 N, along the worm; the push apart is that times
    # sin20 / (cos20 cos(lead) - 0.05 sin(lead)) = 625.3 N.
    mech, motion, _ = pair()
    assert abs(motion.effort[0, 0]) == pytest.approx(8.531, rel=2e-3)
    worm = motion.reaction["ja"][0, 0, :3]
    assert abs(worm[2]) == pytest.approx(1666.7, rel=2e-3)
    assert np.hypot(*worm[:2]) == pytest.approx(np.hypot(8.531 / 0.02, 625.3), rel=2e-3)
    assert worm[1] > 0  # the bearing holds the worm against a push away from the wheel
    for step in (0, 31):
        left, turning = closure(motion, mech, step)
        np.testing.assert_allclose(left, 0, atol=1e-6)
        np.testing.assert_allclose(turning, 0, atol=1e-6)


def test_a_worm_that_holds_has_to_be_driven_down():
    # tan(lead) = 0.0667, cos20 tan(lead) = 0.063: friction 0.1 holds, 0.02 does not.
    for mu, sign in ((0.1, 1), (0.02, -1)):
        _, motion, _ = pair(1, 0.002, 0.03, mu=mu, torque=10.0, helps=True)
        power = motion.effort[0, 0] * motion.spin["ja"][0]
        assert np.sign(power) == sign


def test_checks_of_a_worm_pair():
    mech, _, ctx = pair()
    modes, missed = run_checks(ctx)
    found = {m.id: m for m in modes}
    assert found["m.wheel_tooth_bending"].figures["efficiency"][0] == pytest.approx(
        0.7815, rel=1e-3
    )
    assert "m.mesh" in found
    assert not [m for m in mech.gears if f"{m}.a_tooth_bending" in found]


def test_a_worm_from_a_load_case():
    mech = two_shafts((0, 0.08, 0), 1.0, ALONG_X)
    case = {
        "drive": {"joint": "ja", "speed": "300 rpm", "motor_torque": "1 N*m"},
        "duty": {"life": "1 h"},
        "load": [{"name": "work", "body": "b_wheel", "moment": "3 N*m",
                  "direction": "against_motion"}],
        "gear": {"m": {"joint_a": "ja", "joint_b": "jb", "teeth_a": 2, "teeth_b": 30,
                       "module": "4 mm", "pressure_angle": "20 deg", "face_width": "20 mm",
                       "worm_diameter": "40 mm", "friction": 0.2, "must_hold": "yes",
                       "hand": "left", "a": "steel", "b": "steel"}},
    }  # fmt: skip
    loadcase.apply(mech, case)
    assert mech.gears["m"].options == {"must_hold": "yes", "hand": "left"}
    assert mech.gears["m"].source == "load case [gear.m]"
    lib = Library(steel())
    motion = solve(mech, Sampler(20), lib)  # solves at rest too, as there is a motor
    modes, _ = run_checks(Context(mech, motion, Sampler(20), lib))
    # Friction 0.2 over cos(20) x tan(lead 0.2): 1.06.
    held = next(m for m in modes if m.id == "m.holds")
    assert held.reserve[0] == pytest.approx(1.064, rel=2e-3)


def test_a_run_up_says_that_it_does_not_follow_a_worm():
    mech, _, _ = pair()
    with pytest.raises(CannotRun, match="m: bevel and worm gears cannot be followed"):
        Machine(mech, Library(steel()), Setting("runup"))
