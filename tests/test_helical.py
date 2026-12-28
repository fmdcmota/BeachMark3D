import numpy as np
import pytest
from fakes import Library, exact, steel
from rigs import closure, mesh, two_shafts

from beachmark3d.checks.base import Context
from beachmark3d.checks.gear import GEAR, mesh_check
from beachmark3d.checks.run import run_checks
from beachmark3d.model import Interface
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

CHECKS = {f.__name__: f for f in GEAR}
LBF, INCH = 4.4482216, 0.0254


def shigley(psi=30.0, mate=36):
    """Shigley example 13-9: an 18 tooth pinion, 20 degrees normal pressure angle, 30 degrees
    helix, normal diametral pitch 12 per inch, passing 1 hp at 1800 rev/min. The book has
    Wt = 40.4, Wr = 17.0 and Wa = 23.3 lbf on a 1.732 in pitch circle."""
    module = INCH / 12
    apart = module * (18 + mate) / 2 / np.cos(np.radians(psi))
    torque = 63025 / 1800 * LBF * INCH
    mech = two_shafts((apart, 0, 0), torque * mate / 18, rpm=1800)
    mesh(mech, teeth_a=18, teeth_b=mate, module=module, pressure_angle=np.radians(20),
         face_width=0.02, helix_angle=np.radians(psi))  # fmt: skip
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    return mech, motion, Context(mech, motion, Sampler(0), lib)


def test_forces_on_the_shafts():
    mech, motion, _ = shigley()
    force = motion.reaction["ja"][0, 0, :3]
    assert np.hypot(force[0], force[1]) == pytest.approx(np.hypot(40.4, 17.0) * LBF, rel=3e-3)
    assert abs(force[2]) == pytest.approx(23.3 * LBF, rel=3e-3)
    assert motion.reaction["jb"][0, 0, 2] == pytest.approx(-force[2])
    left, turning = closure(motion, mech)
    np.testing.assert_allclose(left, 0, atol=1e-8)
    np.testing.assert_allclose(turning, 0, atol=1e-8)


def test_a_right_hand_driver_thrusts_along_its_turn():
    """Turning about +z, a right-hand driver is pushed towards +z, and its bearing holds it
    back; a left-hand one the other way."""
    for psi, way in ((30.0, -1.0), (-30.0, 1.0)):
        _, motion, _ = shigley(psi)
        assert np.sign(motion.reaction["ja"][0, 0, 2]) == way


def test_stress_is_that_of_the_equivalent_spur_gear():
    _, _, ctx = shigley()
    gears = ctx.mech.gears["m"]
    bend = CHECKS["bending_yield_a"](ctx, gears)
    # zv = 18 / cos(30)^3 = 27.71, between Y(26) = 0.346 and Y(28) = 0.353: Y = 0.352.
    assert bend.figures["form factor Y"][0] == pytest.approx(0.3520, abs=5e-4)
    # Kv = (6.1 + 4.147 m/s) / 6.1 = 1.680, Ft = 40.4 lbf = 179.7 N, b = 20, m = 2.117 mm.
    assert bend.figures["bending stress"][0] == pytest.approx(
        1.680 * 179.7 / (0.020 * INCH / 12 * 0.3520), rel=4e-3
    )
    found = mesh_check(ctx, gears)
    assert found.reserve[0] > 2  # transverse contact ratio plus 20 sin30 / (pi 2.117) = 1.50
    assert found.figures["made for"][0] == pytest.approx(found.figures["shafts apart"][0])


def test_no_helix_is_a_spur_pair():
    _, motion, _ = shigley(0.0)
    force = motion.reaction["ja"][0, 0, :3]
    assert force[2] == 0
    assert np.hypot(*force[:2]) * np.cos(np.radians(20)) == pytest.approx(
        63025 / 1800 * LBF / (18 / 12 / 2), rel=1e-3
    )


def test_a_planet_cannot_be_both_right_and_left_handed():
    """A planet takes the other hand than its sun and the same hand as its ring, so a sun and a
    ring mesh must be given opposite signs."""
    from beachmark3d.checks.gear import _hands_clash
    from beachmark3d.model import GearMesh, Joint

    def stage(ring_helix):
        mech = two_shafts((0.06, 0, 0), 1.0)
        for name, body_ in (("sun", "s"), ("planet", "p"), ("ring", "r")):
            mech.joints[name] = Joint(name, "revolute", "world", body_)
        for name, a, b, helix, inside in (
            ("low", "sun", "planet", 0.35, False),
            ("high", "planet", "ring", ring_helix, True),
        ):
            teeth = {"teeth_a": 20, "teeth_b": 60 if inside else 20, "module": 0.002}
            dims = {k: exact(v) for k, v in {**teeth, "helix_angle": helix}.items()}
            mech.gears[name] = GearMesh(name, a, b, dims, {}, internal=inside)
        return mech

    good, bad = stage(-0.35), stage(0.35)
    for mech, wrong in ((good, False), (bad, True)):
        for gear_mesh in mech.gears.values():
            found = _hands_clash(mech, gear_mesh)
            assert bool(found) == wrong
    assert "planet" not in (_hands_clash(good, good.gears["low"]) or "")
    assert "right-handed" in _hands_clash(bad, bad.gears["low"])


def test_the_flank_radii_of_a_helical_gear_are_across_the_shaft():
    """By hand: 20 and 20 teeth, normal module 2 mm, helix 30 degrees, 5 N m at 60 rpm. Pitch
    radius 23.094 mm, pressure angle across the shaft 22.796 degrees, so radius of curvature
    8.948 mm; force on the flank 5 / 0.023094 / cos 22.796 = 234.9 N, times (6.1 + 0.1451) / 6.1."""
    mech = two_shafts((0.04 / np.cos(np.radians(30)), 0, 0), 5.0)
    mesh(mech, teeth_a=20, teeth_b=20, module=0.002, pressure_angle=np.radians(20),
         face_width=0.02, helix_angle=np.radians(30))  # fmt: skip
    lib = Library(steel())
    motion = solve(mech, Sampler(0), lib)
    ctx = Context(mech, motion, Sampler(0), lib)
    mode = CHECKS["flank_contact_a"](ctx, mech.gears["m"])
    e, nu = (lib.get("steel").props[k].nominal for k in ("E", "nu"))
    pmax = np.sqrt(240.45 / 0.02 / (np.pi * 0.008948 / 2 * 2 * (1 - nu**2) / e))
    assert mode.figures["peak contact pressure"][0] == pytest.approx(pmax, rel=2e-3)


def test_a_thrust_that_tilts_a_bearing_is_not_passed_over():
    mech, motion, _ = shigley()
    dims = {"C": 9000.0, "C0": 5000.0, "f0": 14.0, "d": 0.01}
    for joint in ("ja", "jb"):
        mech.interfaces[joint] = Interface(
            joint,
            "rolling_bearing",
            {k: exact(v) for k, v in dims.items()},
            {},
            {"element": "ball"},
        )
    # The gear's plane passes through the joint, so only the thrust at the pitch radius tilts.
    ctx = Context(mech, motion, Sampler(0), Library(steel()))
    modes, missed = run_checks(ctx)
    assert any(m.title == "bearing under a tilting load" for m in missed)
