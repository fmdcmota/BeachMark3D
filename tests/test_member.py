import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.base import goodman
from beachmark3d.checks.member import (
    de_goodman,
    link_buckling,
    link_eye,
    link_fatigue,
    link_yield,
    section_loads,
    shaft_fatigue,
)
from beachmark3d.model import Body, GearMesh, Interface, Joint, Load, Member
from beachmark3d.results import MissingInput, NotAssessed

LENGTH = 0.1
# Joint axes whose z is the world x.
ALONG_X = np.array([[0.0, 0, 1], [1, 0, 0], [0, 1, 0]])


def bar(at_start, at_end, *, material="steel", length=LENGTH, dims=None, library=None, rot=None):
    """`arm` from joint `a` (arm is the child) to joint `b` (arm is the parent).

    `at_start` and `at_end` are wrenches on the arm in world axes.
    """
    motion = steady("a", np.zeros(6))
    steps = len(motion.time)
    turn = np.broadcast_to(np.eye(3), (steps, 3, 3)) if rot is None else rot
    motion.rot["arm"] = turn.copy()
    motion.pos["arm"] = np.zeros((steps, 3))
    for name, x, wrench, sense in (("a", 0.0, at_start, 1), ("b", length, at_end, -1)):
        motion.joint_pos[name] = np.tile([x, 0.0, 0.0], (steps, 1))
        motion.joint_rot[name] = np.broadcast_to(np.eye(3), (steps, 3, 3)).copy()
        motion.reaction[name] = sense * np.tile(np.asarray(wrench, float), (1, steps, 1))
    ctx = context(motion, life=1e6, library=library)
    ctx.mech.bodies["arm"].material = material
    ctx.mech.joints["b"] = Joint("b", "revolute", "arm", "tip")
    sizes = {k: exact(v, "mm") for k, v in (dims or {"width": 0.01, "thickness": 0.005}).items()}
    return ctx, Member("arm", "link", "a", "b", sizes)


def axial(pull, **kw):
    """A two-force member; `pull` positive is tension."""
    return bar([-pull, 0, 0, 0, 0, 0], [pull, 0, 0, 0, 0, 0], **kw)


@pytest.mark.parametrize("pull", [1000.0, -1000.0])
def test_two_force_link(pull):
    ctx, member = axial(pull)
    loads = section_loads(ctx, member)
    assert loads.length == pytest.approx(LENGTH)
    assert loads.notes == []
    assert loads.N[0, 0].max() == pytest.approx(max(pull, 0))
    assert loads.N[0, 0].min() == pytest.approx(min(pull, 0))
    # 1000 N on 10 x 5 mm is 20 MPa; steel yields at 350 MPa.
    assert link_yield(ctx, member).reserve[0] == pytest.approx(350 / 20)
    if pull > 0:
        assert link_buckling(ctx, member) is None


def test_imbalance_is_reported():
    ctx, member = bar([-100, 0, 0, 0, 0, 0], [90, 0, 0, 0, 0, 0])
    assert "out by 10%" in link_yield(ctx, member).limits[0]


# Al 2024 (Wikipedia, Johnson's parabolic formula): transition slenderness 66.7.
@pytest.mark.parametrize(("slender", "stress"), [(100, 72.1e6), (40, 265.8e6)])
def test_column(slender, stress):
    alloy = steel("al", yield_strength=324e6, E=73.1e9)
    d = 0.01
    ctx, member = axial(
        -1000.0, material="al", length=slender * d / 4, dims={"d": d}, library=Library(alloy)
    )
    mode = link_buckling(ctx, member)
    assert mode.reserve[0] == pytest.approx(stress * np.pi * d**2 / 4 / 1000, rel=1e-3)


@pytest.mark.parametrize(("build", "factor"), [([1, 0, 0], 0.5), ([0, 0, 1], 1.0)])
def test_layers_along_and_across_the_load(build, factor):
    ctx, member = axial(1000.0, material="plastic")
    ctx.mech.bodies["arm"].build_dir = np.array(build, float)
    # 20 MPa against 40 MPa in plane, halved across the layers.
    assert link_yield(ctx, member).reserve[0] == pytest.approx(2 * factor)


def test_unknown_layers_are_an_assumption():
    ctx, member = axial(1000.0, material="plastic")
    assert link_yield(ctx, member).reserve[0] == pytest.approx(2 * np.sqrt(0.5))
    assert "layers" in ctx.sampler.records["arm.layer_factor"].value.source


def test_steady_tension_fatigue_is_the_ultimate_ratio():
    ctx, member = axial(1000.0)
    assert link_fatigue(ctx, member).reserve[0] == pytest.approx(450 / 20)


def test_eye():
    ctx, member = axial(1000.0)
    missing = link_eye(ctx, member)
    assert isinstance(missing, NotAssessed)
    assert "arm.edge" in missing.needs
    member.dims |= {"eye_width": exact(0.012, "mm"), "edge": exact(0.003, "mm")}
    with pytest.raises(MissingInput):
        link_eye(ctx, member)  # no pin sizes
    for joint in "ab":
        ctx.mech.interfaces[joint] = Interface(joint, "plain_pin", {"d": exact(0.006, "mm")})
    mode = link_eye(ctx, member)
    # Net: 1000/(6 mm x 5 mm) = 33.3 MPa. Tear: 1000/(2 x 3 x 5) = 33.3 MPa shear.
    assert mode.reserve[0] == pytest.approx(350 / (np.sqrt(3) * 100 / 3))


def test_shaft_with_a_central_load_fixed_in_space():
    steps, d, force = 72, 0.01, 200.0
    angle = np.arange(steps) * 2 * np.pi / steps
    c, s, o, i = np.cos(angle), np.sin(angle), np.zeros(steps), np.ones(steps)
    turning = np.stack([i, o, o, o, c, -s, o, s, c], -1).reshape(steps, 3, 3)
    held = [0, 0, force / 2, 0, 0, 0]
    ctx, member = bar(held, held, dims={"d": d}, rot=turning)
    for joint in "ab":
        ctx.motion.joint_rot[joint] = np.tile(ALONG_X, (steps, 1, 1))
        sense = 1 if joint == "a" else -1
        in_joint_axes = np.concatenate([ALONG_X.T @ held[:3], np.zeros(3)])
        ctx.motion.reaction[joint] = sense * np.tile(in_joint_axes, (1, steps, 1))
    ctx.mech.loads = [
        Load(
            "weight",
            "arm",
            exact(force, "N"),
            point=np.array([LENGTH / 2, 0, 0]),
            direction="with_world",
            vector=np.array([0.0, 0, -1]),
        )
    ]
    member.kind = "shaft"
    member.dims["stress_factor"] = exact(1.0)
    member.options["finish"] = "ground"
    mode = shaft_fatigue(ctx, member)
    alternating = 32 * (force * LENGTH / 4) / (np.pi * d**3)
    assert mode.limits == []
    assert mode.figures["alternating stress"][0] == pytest.approx(alternating, rel=1e-5)
    assert mode.figures["mean stress"][0] == pytest.approx(0, abs=1.0)
    ka = 1.58 * 450**-0.085
    assert mode.reserve[0] == pytest.approx(220e6 * ka / alternating, rel=1e-5)


def test_de_goodman_published_example():
    # Shigley example 7-1: n = 1.62.
    inch, lbf, ksi = 0.0254, 4.4482216, 6894757.3
    d = 1.1 * inch
    sigma = 32 * 1260 * lbf * inch / (np.pi * d**3)
    tau = 16 * 1100 * lbf * inch / (np.pi * d**3)
    alt, mean = de_goodman(sigma, 0.0, 0.0, tau, 1.58, 1.39)
    reserve, _ = goodman(mean - alt, mean + alt, 29.3 * ksi, 10.0, 105 * ksi, 1e6)
    assert reserve == pytest.approx(1.622, abs=2e-3)


def test_gear_force_direction_comes_from_the_balance():
    """A gear on its own axle: 100 N normal tooth force, 20 degrees."""
    normal, angle, radius = 100.0, np.radians(20), 0.02
    # Centre of the other gear at +y, so the radial part is -y; tangential along x.
    teeth = normal * np.array([np.cos(angle), -np.sin(angle), 0])
    torque = np.cross([0, radius, 0], teeth)
    held = np.concatenate([-teeth, -torque])
    ctx, member = bar(held, np.zeros(6), library=Library(plastic(), steel()))
    steps = len(ctx.motion.time)
    ctx.motion.joint_pos["c"] = np.tile([0.0, 0.06, 0.0], (steps, 1))
    ctx.motion.joint_rot["c"] = np.tile(np.eye(3), (steps, 1, 1))
    ctx.motion.mesh_force["g"] = np.full((1, steps), normal)
    ctx.mech.joints["c"] = Joint("c", "revolute", "base", "wheel")
    ctx.mech.bodies["wheel"] = Body("wheel", "steel")
    dims = {"teeth_a": exact(20), "module": exact(0.002), "pressure_angle": exact(angle)}
    ctx.mech.gears["g"] = GearMesh("g", "a", "c", dims)
    assert not any("balance" in note for note in section_loads(ctx, member).notes)
    del dims["module"]
    with pytest.raises(MissingInput):
        section_loads(ctx, member)
