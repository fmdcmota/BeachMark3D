import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.gear import GEAR
from beachmark3d.model import Body, GearMesh, Joint
from beachmark3d.results import MissingInput, NotAssessed

A20 = np.radians(20)
CHECKS = {f.__name__: f for f in GEAR}


def mesh_of(za=20, zb=30, spin=(0.0, 0.0), force=2660.0, mat="steel", width=0.020, lib=None):
    motion = steady("ja", [0] * 6)
    motion.spin = {"ja": np.full(72, spin[0]), "jb": np.full(72, spin[1])}
    motion.mesh_force = {"m": np.full((1, 72), force)}
    ctx = context(motion, library=lib or Library(steel(), plastic()))
    ctx.mech.joints = {j: Joint(j, "revolute", "base", j + "_gear") for j in ("ja", "jb")}
    ctx.mech.bodies = {n: Body(n, mat) for n in ("ja_gear", "jb_gear")}
    dims = dict(teeth_a=za, teeth_b=zb, module=0.004, pressure_angle=A20, face_width=width)
    mesh = GearMesh("m", "ja", "jb", {k: exact(v) for k, v in dims.items()}, {"a": mat, "b": mat})
    return ctx, mesh


def test_published_steel_pair():
    """Jonkoping University gear-strength, example 1 (mechanics.ju.se), with Kv = 1.

    z = 20/30, m = 4, b = 20 mm, T1 = 100 N m, so Ft = 2500 N and Fn = 2660 N.
    Lewis stress 97.05 and 87.05 MPa; contact pressure 771.5 MPa at E = 210 GPa.
    """
    lib = Library(steel(E=210e9, nu=0.3))
    ctx, mesh = mesh_of(force=2500 / np.cos(A20), lib=lib)
    for side, stress in (("a", 97.05e6), ("b", 87.05e6)):
        bend = CHECKS[f"bending_yield_{side}"](ctx, mesh)
        assert bend.figures["bending stress"][0] == pytest.approx(stress, rel=1e-3)
        assert bend.reserve[0] == pytest.approx(350e6 / stress, rel=1e-3)
        face = CHECKS[f"flank_contact_{side}"](ctx, mesh)
        assert face.figures["peak contact pressure"][0] == pytest.approx(771.5e6, rel=1e-3)
        assert face.reserve[0] == pytest.approx((0.577 * 350 / (0.3 * 771.5)) ** 2, rel=2e-3)
    assert bend.id == "m.b_tooth_bending" and bend.part == "jb_gear"


def test_twelve_against_eleven_teeth():
    ctx, mesh = mesh_of(za=12)
    assert CHECKS["bending_yield_a"](ctx, mesh).limits  # undercut warning
    ctx, mesh = mesh_of(za=11)
    with pytest.raises(MissingInput) as err:
        CHECKS["bending_yield_a"](ctx, mesh)
    assert err.value.needs == ["m.teeth_a"]


def test_missing_face_width_and_force():
    ctx, mesh = mesh_of()
    del mesh.dims["face_width"]
    with pytest.raises(MissingInput) as err:
        CHECKS["bending_yield_a"](ctx, mesh)
    assert err.value.needs == ["m.face_width"]
    ctx.motion.mesh_force = {}
    with pytest.raises(MissingInput):
        CHECKS["tooth_wear_b"](ctx, mesh)


def test_two_to_one_engagements():
    # a turns twice and b once in a 1 s cycle
    ctx, mesh = mesh_of(20, 40, (4 * np.pi, -2 * np.pi), 200.0, "plastic")
    for side, count in (("a", 2), ("b", 1)):
        mode = CHECKS[f"bending_fatigue_{side}"](ctx, mesh)
        assert mode.figures["engagements per cycle"][0] == pytest.approx(count)
        # Basquin with Goodman, 0 to s: life = 1e6 (f (1 - s/2u) / (s/2))^8, in engagements.
        # Layers not known, so f = 10 and u = 50 MPa are halved.
        s = mode.figures["peak root stress"][0]
        life = 1e6 * (5e6 * (1 - s / 2 / 25e6) / (s / 2)) ** 8
        assert mode.cycles[0] == pytest.approx(life / count)
        assert (mode.reserve[0] < 1) == (mode.cycles[0] < ctx.cycles_wanted)
    assert isinstance(CHECKS["flank_contact_a"](ctx, mesh), NotAssessed)


def test_wear_by_hand():
    # e1 = 0.77833, e2 = 0.82694 (sum 1.605, as published)
    # Hv = pi (1/20 + 1/30) (1 - e1 - e2 + e1^2 + e2^2) = 0.17916; pb = 11.8085 mm
    # gear a: rho = 13.6808 mm, ends 22.872 and 3.916 mm, rb = 37.588 mm, l = 6.7546 mm
    # k = 1e-15 m2/N: h = k F Hv pb / (b l) = 4.166e-11 m
    lib = Library(plastic(), wear=1e-15)
    ctx, mesh = mesh_of(spin=(2 * np.pi, -2 * np.pi * 2 / 3), mat="plastic", lib=lib)
    mode = CHECKS["tooth_wear_a"](ctx, mesh)
    assert mode.figures["loss factor Hv"][0] == pytest.approx(0.17916, rel=1e-4)
    assert mode.figures["wear per engagement"][0] == pytest.approx(4.166e-11, rel=1e-3)
    assert mode.cycles[0] == pytest.approx(0.4e-3 / 4.166e-11, rel=1e-3)
    assert mode.reserve[0] == pytest.approx(mode.cycles[0] / 3600)
