import numpy as np
import pytest
from fakes import Library, exact, steel
from rigs import closure, two_shafts

from beachmark3d import loadcase
from beachmark3d.checks.base import Context
from beachmark3d.checks.belt import BELT, Belt
from beachmark3d.checks.run import run_checks
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

CHECKS = {f.__name__: f for f in BELT}
APART, RA, RB, TI, TORQUE = 0.5, 0.05, 0.10, 400.0, 20.0


def drive(kind="flat", tension=TI, **sizes):
    """100 mm pulley driving a 200 mm one 500 mm away, which is held back by 20 N m."""
    mech = two_shafts((APART, 0, 0), TORQUE, ratio=RA / RB)
    dims = dict(diameter_a=2 * RA, strength=2000.0, **sizes)
    if tension is not None:
        dims["tension"] = tension
    mech.belts["b"] = Belt("b", "ja", "jb", kind, {k: exact(v) for k, v in dims.items()})
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    return mech, motion, Context(mech, motion, Sampler(0), lib)


def test_the_pull_on_the_shafts():
    """By hand: the difference of the pulls is 20 N m / 0.1 m = 200 N, the runs lean at
    asin(0.05 / 0.5) to the line of centres, and keep the sum of 800 N."""
    mech, motion, _ = drive()
    sin, cos = 0.1, np.sqrt(1 - 0.01)
    fa = motion.reaction["ja"][0, 0, :3]
    fb = motion.reaction["jb"][0, 0, :3]
    # The bearing holds the shaft back against the belt.
    assert fa[0] == pytest.approx(-800 * cos, rel=1e-3)
    assert abs(fa[1]) == pytest.approx(200 * sin, rel=1e-3)
    np.testing.assert_allclose(fb, -fa, atol=1e-6)
    assert abs(motion.effort[0, 0]) == pytest.approx(TORQUE * RA / RB, rel=1e-3)
    for step in (0, 17):
        force, moment = closure(motion, mech, step)
        np.testing.assert_allclose(force, 0, atol=1e-6)
        np.testing.assert_allclose(moment, 0, atol=1e-6)


def test_slip_by_the_capstan_rule():
    # Wrap on the small pulley pi - 2 asin(0.1) = 2.9413 rad. With mu = 0.3,
    # T1/T2 = exp(0.88238) = 2.4166, so the most it drives is 2*400*1.4166/3.4166 = 331.7 N.
    _, _, ctx = drive(friction=0.3)
    mode = CHECKS["slips"](ctx, ctx.mech.belts["b"])
    assert mode.reserve[0] == pytest.approx(331.7 / 200, rel=1e-3)
    # In a 38 degree groove the grip is 0.88238 / sin 19 = 2.7102, T1/T2 = 15.03.
    _, _, ctx = drive("v", friction=0.3)
    mode = CHECKS["slips"](ctx, ctx.mech.belts["b"])
    assert mode.reserve[0] == pytest.approx(800 * 14.03 / 16.03 / 200, rel=2e-3)


def test_a_chain_pulls_on_one_side_only():
    mech, motion, ctx = drive("chain", tension=None)
    # 200 N in the tight run and none in the other.
    assert np.linalg.norm(motion.reaction["ja"][0, 0, :3]) == pytest.approx(200, rel=1e-3)
    force, moment = closure(motion, mech)
    np.testing.assert_allclose(force, 0, atol=1e-6)
    np.testing.assert_allclose(moment, 0, atol=1e-6)
    mode = CHECKS["breaks"](ctx, mech.belts["b"])
    assert mode.reserve[0] == pytest.approx(10, rel=1e-3) and mode.partial is None
    _, _, ctx = drive("chain", tension=None)
    mech = ctx.mech
    mech.belts["b"].dims["strength"] = exact(1000.0)
    assert CHECKS["breaks"](ctx, mech.belts["b"]).partial is not None
    assert CHECKS["slips"](ctx, mech.belts["b"]) is None


def test_what_is_missing_is_not_assessed():
    from beachmark3d.results import MissingInput

    _, _, ctx = drive("toothed")
    with pytest.raises(MissingInput) as err:
        CHECKS["teeth_jump"](ctx, ctx.mech.belts["b"])
    assert err.value.needs == ["b.tooth_force"]


def test_a_belt_from_a_load_case():
    mech = two_shafts((APART, 0, 0), TORQUE, ratio=RA / RB)
    case = {
        "drive": {"joint": "ja", "speed": "60 rpm"},
        "duty": {"life": "1 h"},
        "load": [{"name": "work", "body": "b_wheel", "moment": "20 N*m",
                  "direction": "against_motion"}],
        "belt": {"b": {"type": "v", "joint_a": "ja", "joint_b": "jb", "diameter_a": "100 mm",
                       "tension": "400 N", "strength": "5 kN"}},
    }  # fmt: skip
    assert 'type = "v"' in loadcase.to_toml(case)
    loadcase.apply(mech, case)
    lib = Library(steel())
    motion = solve(mech, Sampler(20), lib)
    modes, missed = run_checks(Context(mech, motion, Sampler(20), lib))
    found = {m.id: m for m in modes}
    assert found["b.slip"].reserve[0] > 1 and found["b.break"].reserve[0] > 1
    assert not [m for m in missed if m.where == "b"]


def test_a_v_belt_grips_no_more_than_its_maker_says():
    """By hand: 60 and 120 mm pulleys 300 mm apart, 5 N m on the large one, so 83.3 N. The wrap
    is pi - 2 asin(0.1) = 2.9413 rad and 0.5123 makes T1/T2 = 4.513: 2*60*3.513/5.513 = 76.5 N,
    which is 0.918 of what is wanted."""
    mech = two_shafts((0.3, 0, 0), 5.0, ratio=0.5)
    dims = {"diameter_a": 0.06, "tension": 60.0, "strength": 3000.0}
    mech.belts["b"] = Belt("b", "ja", "jb", "v", {k: exact(v) for k, v in dims.items()})
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    ctx = Context(mech, motion, Sampler(0), lib)
    assert CHECKS["slips"](ctx, mech.belts["b"]).reserve[0] == pytest.approx(0.918, rel=2e-3)


def test_a_belt_close_to_its_breaking_load_is_not_passed():
    mech, _, ctx = drive()
    mech.belts["b"].dims["strength"] = exact(700.0)  # the tight run pulls 500 N
    mode = CHECKS["breaks"](ctx, mech.belts["b"])
    assert mode.reserve[0] == pytest.approx(1.4, rel=1e-3)
    assert mode.partial is not None
