import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.base import Context
from beachmark3d.checks.gear import GEAR, tooth_friction
from beachmark3d.model import Body, Drive, Duty, Frame, GearMesh, Joint, Load, Mechanism
from beachmark3d.results import MissingInput, Mode, NotAssessed
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

A20 = np.radians(20)
CHECKS = {f.__name__: f for f in GEAR}


def mesh_of(za=20, zb=30, spin=(0.0, 0.0), force=2660.0, mat="steel", width=0.020, lib=None):
    motion = steady("ja", [0] * 6)
    motion.spin = {"ja": np.full(72, spin[0]), "jb": np.full(72, spin[1])}
    motion.mesh_force = {"m": np.full((1, 72), force)}
    # Two shafts side by side, both with their axis along z.
    motion.joint_rot = {j: np.tile(np.eye(3), (72, 1, 1)) for j in ("ja", "jb")}
    motion.joint_pos = {"ja": np.zeros((72, 3)), "jb": np.tile([0.1, 0.0, 0.0], (72, 1))}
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
        assert face.reserve[0] == pytest.approx((0.5 * 350 / (0.3 * 771.5)) ** 2, rel=2e-3)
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


def rocking(ctx, sweep_deg):
    """Gear a sweeps out to `sweep_deg` and back in the 1 s cycle; b follows at 20/40."""
    t = (np.arange(72) + 0.5) / 72
    spin = np.radians(sweep_deg) / 2 * 2 * np.pi * np.sin(2 * np.pi * t)
    ctx.motion.spin = {"ja": spin, "jb": -spin / 2}


def engagements(ctx, mesh):
    return CHECKS["bending_fatigue_a"](ctx, mesh).figures["engagements per cycle"][0]


def test_engagements_count_the_way_back():
    ctx, mesh = mesh_of(20, 40, (6 * np.pi, -3 * np.pi), 200.0, "plastic")
    assert engagements(ctx, mesh) == 3  # three turns one way
    rocking(ctx, 90)
    assert engagements(ctx, mesh) == 2  # out and back
    rocking(ctx, 450)
    assert engagements(ctx, mesh) == 4  # one and a quarter turns, out and back


def test_reversing_load_bends_both_ways():
    ctx, mesh = mesh_of(20, 40, (2 * np.pi, -np.pi), 200.0, "plastic")
    ctx.motion.mesh_force["m"] = np.where(np.arange(72) < 36, 200.0, -200.0)[None, :]
    mode = CHECKS["bending_fatigue_a"](ctx, mesh)
    # Fully reversed: amplitude s, no mean. f = 10/2 = 5 MPa, so life = 1e6 (5e6 / s)^8.
    s = mode.figures["peak root stress"][0]
    assert mode.figures["reverse root stress"][0] == pytest.approx(s)
    assert mode.cycles[0] == pytest.approx(1e6 * (5e6 / s) ** 8)
    allowed = 5e6 * (3600 / 1e6) ** (-1 / 8)
    assert mode.reserve[0] == pytest.approx(allowed / s)
    # half the reverse peak: amplitude 0.75 s, mean 0.25 s, ultimate 25 MPa
    ctx.motion.mesh_force["m"] = np.where(np.arange(72) < 36, -200.0, 100.0)[None, :]
    mode = CHECKS["bending_fatigue_a"](ctx, mesh)
    assert mode.reserve[0] == pytest.approx(1 / (0.75 * s / allowed + 0.25 * s / 25e6))


@pytest.mark.parametrize("sweep", [None, 90])
def test_wear_is_on_the_flank_that_carries_the_load(sweep):
    lib = Library(plastic(), wear=1e-15)
    ctx, mesh = mesh_of(spin=(2 * np.pi, -2 * np.pi * 2 / 3), mat="plastic", lib=lib)
    if sweep:
        rocking(ctx, sweep)
    one_way = CHECKS["tooth_wear_a"](ctx, mesh).cycles[0]
    # the same load, reversed for the second half: each flank carries half the travel
    ctx.motion.mesh_force["m"] = np.where(np.arange(72) < 36, 2660.0, -2660.0)[None, :]
    assert CHECKS["tooth_wear_a"](ctx, mesh).cycles[0] == pytest.approx(2 * one_way)
    # loaded twice on the same flank when the load holds its direction on the way back
    ctx.motion.mesh_force["m"] = np.full((1, 72), -2660.0)
    assert CHECKS["tooth_wear_a"](ctx, mesh).cycles[0] == pytest.approx(one_way)


def pla_pair(width, mat_b="plastic"):
    """20/40 teeth, module 1, 0.6 Nm on the 40 tooth gear, pinion at 1500 rpm, mu 0.45."""
    lib = Library(plastic(max_temp=323.15), steel(), mu=0.45)
    w = 1500 * 2 * np.pi / 60
    force = 0.6 / 0.020 / np.cos(A20)
    ctx, mesh = mesh_of(20, 40, (w, -w / 2), -force, "plastic", width, lib)
    mesh.dims["module"] = exact(0.001)
    mesh.materials["b"] = mat_b
    return ctx, mesh


def test_plastic_gears_overheat():
    # e1 = 20 (tan(acos(20 cos20 / 22)) - tan20) / 2pi = 0.7781, e2 = 0.8568 for 40 teeth
    # Hv = pi (1/20 + 1/40) (1 - e1 - e2 + e1^2 + e2^2) = 0.2356 * 0.7046 = 0.1660
    # loss = mu Hv Ft v = 0.45 * 0.1660 * 30 N * 1.5708 m/s = 3.52 W
    ctx, mesh = pla_pair(0.008)
    power, key = tooth_friction(ctx, mesh)
    assert power.mean() == pytest.approx(3.52, rel=3e-3)
    # ambient 22 degC here, so 28 K are allowed
    # gear a: A = pi 0.02^2 / 2 + pi 0.02 * 0.008 = 1.131e-3 m2; rise = 1.761 / (25 A) = 62.3 K
    # gear b: A = pi 0.04^2 / 2 + pi 0.04 * 0.008 = 3.519e-3 m2; rise = 20.0 K
    for side, rise in (("a", 62.3), ("b", 20.0)):
        mode = CHECKS[f"tooth_overheating_{side}"](ctx, mesh)
        assert mode.id == f"m.{side}_tooth_overheating" and mode.kind == "heat"
        assert mode.figures["temperature rise"][0] == pytest.approx(rise, rel=5e-3)
        assert mode.reserve[0] == pytest.approx(28 / rise, rel=5e-3)
        assert (mode.reserve[0] < 1) == (mode.cycles[0] < ctx.cycles_wanted)
    # gear b needs 1.5/1.399 of its area: 0.008 + A (1.5/1.399 - 1) / (pi d) = 10.03 mm
    (fix,) = CHECKS["tooth_overheating_b"](ctx, mesh).fixes
    assert (fix.parameter, fix.to) == ("m.face_width", 10.5)
    # gear a would need 50 mm, past 16 modules
    (fix,) = CHECKS["tooth_overheating_a"](ctx, mesh).fixes
    assert (fix.parameter, fix.change, fix.to) == ("m.a", "replace", None)


def test_metal_gear_has_no_heat_mode_and_given_friction_is_used():
    ctx, mesh = pla_pair(0.008, "steel")
    assert CHECKS["tooth_overheating_b"](ctx, mesh) is None
    mesh.dims["friction"] = exact(0.09)
    power, key = tooth_friction(ctx, mesh)
    assert key == "m.friction"
    assert power.mean() == pytest.approx(3.52 * 0.09 / 0.45, rel=3e-3)


def planetary():
    """A 30 tooth sun, a 15 tooth planet on a carrier and a fixed 60 tooth ring, module 1 mm.

    The sun turns at 120 rpm, so the carrier turns at 120 x 30/(30 + 60) = 40 rpm.
    """

    def at(x=0.0):
        return Frame(np.array([x, 0.0, 0.0]))

    joints = [
        Joint("sun", "revolute", "world", "sun_gear"),
        Joint("arm", "revolute", "world", "carrier"),
        Joint("pin", "revolute", "carrier", "planet", at(0.0225)),
        Joint("hold", "revolute", "world", "ring", follows="sun", ratio=0.0),  # stands still
    ]
    bodies = [
        Body(n, placement=at(0.0225 if n == "planet" else 0.0), com=np.zeros(3),
             inertia=np.zeros((3, 3)))
        for n in ("sun_gear", "carrier", "planet", "ring")
    ]  # fmt: skip

    def mesh(name, a, b, za, zb, internal=False):
        sizes = dict(teeth_a=za, teeth_b=zb, module=0.001, pressure_angle=A20, face_width=0.01)
        dims = {k: exact(v) for k, v in sizes.items()}
        return GearMesh(name, a, b, dims, {"a": "steel", "b": "steel"}, internal)

    meshes = [
        mesh("inner", "sun", "pin", 30, 15),
        mesh("outer", "pin", "hold", 15, 60, True),
    ]
    return Mechanism(
        "planetary",
        bodies={b.name: b for b in bodies},
        joints={j.name: j for j in joints},
        gears={m.name: m for m in meshes},
        drive=Drive("sun", speed=4 * np.pi),
        loads=[
            Load("work", "carrier", exact(1.0, "N*m"), kind="moment",
                 vector=np.array([0, 0, 1.0]), direction="against_motion")
        ],
        duty=Duty(exact(3600.0, "h"), exact(295.15, "degC")),
        gravity=np.zeros(3),
    )  # fmt: skip


def per_minute(ctx, mode):
    return mode.figures["engagements per cycle"][0] * 60 / ctx.motion.period


def test_teeth_are_counted_relative_to_the_line_of_centres():
    mech, lib = planetary(), Library(steel())
    motion = solve(mech, Sampler(0), lib)
    ctx = Context(mech, motion, Sampler(0), lib)
    # A sun tooth meets the planet at 120 - 40 rpm, a ring tooth at 40 rpm and a planet
    # tooth, on its pin, at 80 x 30/15 rpm.
    for name, side, wanted in (("inner", "a", 80), ("inner", "b", 160), ("outer", "b", 40)):
        mode = CHECKS[f"bending_fatigue_{side}"](ctx, mech.gears[name])
        assert per_minute(ctx, mode) == pytest.approx(wanted, rel=0.02)


def test_the_ring_can_be_either_gear():
    mech, lib = planetary(), Library(steel(), plastic())
    outer = mech.gears["outer"]
    swapped = outer.dims | {"teeth_a": outer.dims["teeth_b"], "teeth_b": outer.dims["teeth_a"]}
    mech.gears["other"] = GearMesh("other", "hold", "pin", swapped, outer.materials, True)
    motion = solve(planetary(), Sampler(0), lib)
    motion.mesh_force["other"] = motion.mesh_force["outer"]
    ctx = Context(mech, motion, Sampler(0), lib)
    for name, check in CHECKS.items():
        kind, side = name.rsplit("_", 1)
        one = check(ctx, outer)
        two = CHECKS[f"{kind}_{'b' if side == 'a' else 'a'}"](ctx, mech.gears["other"])
        if isinstance(one, Mode):
            assert two.reserve[0] == pytest.approx(one.reserve[0])
