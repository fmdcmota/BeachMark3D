import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.base import goodman
from beachmark3d.checks.member import (
    de_goodman,
    eye_fatigue,
    link_buckling,
    link_eye,
    link_fatigue,
    link_yield,
    section_loads,
    shaft_fatigue,
    shaft_yield,
)
from beachmark3d.model import Interface, Joint, Member
from beachmark3d.results import Applied, MissingInput, NotAssessed

LENGTH = 0.1
# Joint axes whose z is the world x.
ALONG_X = np.array([[0.0, 0, 1], [1, 0, 0], [0, 1, 0]])


def bar(
    at_start,
    at_end,
    *,
    material="steel",
    length=LENGTH,
    dims=None,
    library=None,
    rot=None,
    steps=72,
):
    """`arm` from joint `a` (arm is the child) to joint `b` (arm is the parent).

    `at_start` and `at_end` are wrenches on the arm in world axes.
    """
    motion = steady("a", np.zeros(6), steps=steps)
    turn = np.broadcast_to(np.eye(3), (steps, 3, 3)) if rot is None else rot
    motion.rot["arm"] = turn.copy()
    motion.pos["arm"] = np.zeros((steps, 3))
    for name, x, wrench, sense in (("a", 0.0, at_start, 1), ("b", length, at_end, -1)):
        motion.joint_pos[name] = np.tile([x, 0.0, 0.0], (steps, 1))
        motion.joint_rot[name] = np.broadcast_to(np.eye(3), (steps, 3, 3)).copy()
        motion.reaction[name] = sense * np.tile(np.asarray(wrench, float), (1, steps, 1))
        motion.spin[name] = np.zeros(steps)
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


# Al 2024, Sy 324 MPa, E 73.1 GPa, on the Eurocode 3 curve c (0.49). At slenderness 100 the
# relative slenderness is 2.119, phi 3.215, chi 0.1775; at 40 it is 0.848, 1.018 and 0.633.
@pytest.mark.parametrize(("slender", "stress"), [(100, 57.5e6), (40, 204.9e6)])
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


def central_load(angle, d=0.01, force=200.0):
    """A shaft turned through `angle` (T,) about its axis, under a load fixed in space."""
    steps = len(angle)
    c, s, o, i = np.cos(angle), np.sin(angle), np.zeros(steps), np.ones(steps)
    turning = np.stack([i, o, o, o, c, -s, o, s, c], -1).reshape(steps, 3, 3)
    held = [0, 0, force / 2, 0, 0, 0]
    ctx, member = bar(held, held, dims={"d": d}, rot=turning, steps=steps)
    for joint in "ab":
        ctx.motion.joint_rot[joint] = np.tile(ALONG_X, (steps, 1, 1))
        sense = 1 if joint == "a" else -1
        in_joint_axes = np.concatenate([ALONG_X.T @ held[:3], np.zeros(3)])
        ctx.motion.reaction[joint] = sense * np.tile(in_joint_axes, (1, steps, 1))
    push = np.tile([0.0, 0, -force], (1, steps, 1))
    middle = np.tile([LENGTH / 2, 0, 0], (steps, 1))
    ctx.motion.applied["arm"] = [Applied("weight", (), middle, push, np.zeros_like(push))]
    member.kind = "shaft"
    member.dims["stress_factor"] = exact(1.0)
    return ctx, member


def test_shaft_with_a_central_load_fixed_in_space():
    steps, d, force = 72, 0.01, 200.0
    ctx, member = central_load(np.arange(steps) * 2 * np.pi / steps, d, force)
    member.options["finish"] = "ground"
    mode = shaft_fatigue(ctx, member)
    alternating = 32 * (force * LENGTH / 4) / (np.pi * d**3)
    assert mode.limits == []
    assert mode.figures["alternating stress"][0] == pytest.approx(alternating, rel=1e-5)
    assert mode.figures["mean stress"][0] == pytest.approx(0, abs=1.0)
    ka = 1.58 * 450**-0.085
    assert mode.reserve[0] == pytest.approx(220e6 * ka / alternating, rel=1e-5)
    # Eight turns in each cycle of the mechanism use up the life eight times faster.
    ctx.motion.spin["a"] = np.full(steps, 8 * 2 * np.pi)
    faster = shaft_fatigue(ctx, member)
    assert faster.cycles[0] == pytest.approx(mode.cycles[0] / 8)
    assert faster.reserve[0] == pytest.approx(mode.reserve[0] * 8 ** (-1 / 10))
    member.options["finish"] = "hot_rolled"
    assert shaft_fatigue(ctx, member).reserve[0] < faster.reserve[0]


def test_de_goodman_published_example():
    # Shigley example 7-1: n = 1.62.
    inch, lbf, ksi = 0.0254, 4.4482216, 6894757.3
    d = 1.1 * inch
    sigma = 32 * 1260 * lbf * inch / (np.pi * d**3)
    tau = 16 * 1100 * lbf * inch / (np.pi * d**3)
    alt, mean = de_goodman(sigma, 0.0, 0.0, tau, 1.58, 1.39)
    reserve, _ = goodman(mean - alt, mean + alt, 29.3 * ksi, 10.0, 105 * ksi, 1e6)
    assert reserve == pytest.approx(1.622, abs=2e-3)


def pulsed(repeats, peak):
    """A link pulled from nothing to `peak` and back, `repeats` times in each cycle."""
    steps = 72 * repeats
    ctx, member = axial(peak, steps=steps)
    share = (1 - np.cos(2 * np.pi * repeats * np.arange(steps) / steps)) / 2
    for joint in "ab":
        ctx.motion.reaction[joint] = ctx.motion.reaction[joint] * share[None, :, None]
    ctx.motion.period = float(repeats)  # each swing still takes 1 s
    return ctx, member


@pytest.mark.parametrize("repeats", [1, 20])
def test_link_fatigue_counts_every_swing(repeats):
    mode = link_fatigue(*pulsed(repeats, 4500.0))
    # 0 to 90 MPa: 45 alternating on 45 mean. Machined surface on 450 MPa steel.
    ka = 4.51 * 450**-0.265
    swings = 1e6 * (220 * ka * (1 - 45 / 450) / 45) ** 10
    assert mode.cycles[0] * repeats == pytest.approx(swings)  # each swing takes 1 s
    assert mode.reserve[0] == pytest.approx(1 / (45 / (220 * ka) + 45 / 450))


def test_rocking_shaft_counts_every_swing():
    def rocked(repeats):
        steps = 72 * repeats
        phase = 2 * np.pi * repeats * np.arange(steps) / steps
        ctx, member = central_load(np.pi / 4 * np.sin(phase))
        ctx.motion.period = float(repeats)
        ctx.motion.spin["a"] = np.pi / 4 * 2 * np.pi * np.cos(phase)
        return shaft_fatigue(ctx, member)

    once, often = rocked(1), rocked(20)
    assert often.cycles[0] * 20 == pytest.approx(once.cycles[0])
    assert often.reserve[0] == pytest.approx(once.reserve[0])


@pytest.mark.parametrize("fixed", [("a",), ("a", "b")])
def test_shaft_held_by_a_fixed_joint(fixed):
    """A fixed joint has no turning of its own, which used to end the whole test."""
    ctx, member = central_load(2 * np.pi * np.arange(72) / 72)
    for joint in fixed:
        ctx.motion.spin.pop(joint, None)
    assert shaft_fatigue(ctx, member).reserve[0] > 0


def test_link_surface_finish():
    ctx, member = bar([0] * 6, [0] * 6)
    wave = np.cos(ctx.motion.drive + 2 * np.pi * ctx.motion.time)[None, :, None]
    for joint in "ab":
        ctx.motion.reaction[joint] = np.tile([-1000.0, 0, 0, 0, 0, 0], (1, 72, 1)) * wave
    mode = link_fatigue(ctx, member)
    # Reversed 20 MPa, machined.
    assert mode.reserve[0] == pytest.approx(220 * 4.51 * 450**-0.265 / 20)
    assert "arm.surface_factor" in mode.inputs
    member.options["finish"] = "ground"
    assert link_fatigue(ctx, member).reserve[0] == pytest.approx(220 * 1.58 * 450**-0.085 / 20)


def eyes(ctx, member):
    member.dims |= {"eye_width": exact(0.012, "mm"), "edge": exact(0.003, "mm")}
    for joint in "ab":
        ctx.mech.interfaces[joint] = Interface(joint, "plain_pin", {"d": exact(0.006, "mm")})


@pytest.mark.parametrize("repeats", [1, 20])
def test_eye_fatigue(repeats):
    ctx, member = pulsed(repeats, 1000.0)
    assert eye_fatigue(ctx, member) is None  # link_eye lists the gap
    assert "crack" in link_eye(ctx, member).reason
    eyes(ctx, member)
    mode = eye_fatigue(ctx, member)
    # 1000 N on 6 x 5 mm is 33.3 MPa; 3.5 times that, from nothing to the peak.
    half = 3.5 * 1000 / 30 / 2
    assert mode.id == "arm.eye_fatigue"
    assert mode.reserve[0] == pytest.approx(1 / (half / 220 + half / 450))
    swings = 1e6 * (220 * (1 - half / 450) / half) ** 10
    assert mode.cycles[0] * repeats == pytest.approx(swings)


def test_eye_fatigue_ignores_a_push():
    ctx, member = axial(-1000.0)
    eyes(ctx, member)
    assert eye_fatigue(ctx, member).reserve[0] > 1e6


@pytest.mark.parametrize("build", [[1, 0, 0], [0, 0, 1], None])
def test_printed_shaft_in_torsion(build):
    pla = plastic(layer_ratio=0.33)
    twist = [0, 0, 0, 1.0, 0, 0]
    ctx, member = bar(
        twist, [-x for x in twist], material="plastic", dims={"d": 0.01}, library=Library(pla)
    )
    member.kind = "shaft"
    member.dims["stress_factor"] = exact(1.0)
    if build:
        ctx.mech.bodies["arm"].build_dir = np.array(build, float)
    tau = 16 * 1.0 / (np.pi * 0.01**3) / 1e6  # 5.09 MPa
    # The layers carry the whole shear whichever way the shaft was printed.
    assert shaft_yield(ctx, member).reserve[0] == pytest.approx(
        0.33 * 40 / np.sqrt(3) / (tau * 1.0), rel=1e-6
    )
    # Steady torque: Goodman leaves only the mean against the ultimate strength.
    assert shaft_fatigue(ctx, member).reserve[0] == pytest.approx(
        0.33 * 50 / (np.sqrt(3) * tau), rel=1e-6
    )


def test_fatigue_reserve_and_life_agree():
    rng = np.random.default_rng(3)
    failed = 0
    for _ in range(300):
        pull = rng.uniform(-30e3, 30e3)
        swing = rng.uniform(0, 30e3)
        ctx, member = axial(1.0, steps=24)
        wave = pull + swing * np.sin(2 * np.pi * np.arange(24) / 24)
        for joint in "ab":
            ctx.motion.reaction[joint] = ctx.motion.reaction[joint] * wave[None, :, None]
        ctx.mech.duty.life = exact(10 ** rng.uniform(0, 8), "h")
        eyes(ctx, member)
        shaft = Member("arm", "shaft", "a", "b", {"d": exact(rng.uniform(0.005, 0.02), "mm")})
        for mode in (
            link_fatigue(ctx, member),
            eye_fatigue(ctx, member),
            shaft_fatigue(ctx, shaft),
        ):
            assert (mode.reserve[0] < 1) == (mode.cycles[0] < ctx.cycles_wanted)
            failed += mode.reserve[0] < 1
    assert 100 < failed < 800  # both sides of the limit were tried


def narrow_eyes(ctx, member):
    eyes(ctx, member)
    member.dims["eye_width"] = exact(0.005, "mm")  # round a 6 mm pin


def test_an_eye_no_wider_than_its_pin_fails_at_once():
    ctx, member = axial(1000.0)
    narrow_eyes(ctx, member)
    mode = link_eye(ctx, member)
    assert (mode.reserve[0], mode.cycles[0]) == (0, 0)
    assert mode.title == "the eye of arm is no wider than its hole"
    assert mode.limits[0].startswith("The eye is no wider than its hole")
    # Beside the hole 1.5 x 1000 N / (350 MPa x 5 mm) = 0.857 mm: 6.857, so 7 mm.
    assert mode.fixes[0].to == 7.0


def test_a_narrow_eye_fails_from_repeated_load_too():
    ctx, member = pulsed(1, 1000.0)
    narrow_eyes(ctx, member)
    mode = eye_fatigue(ctx, member)
    assert (mode.reserve[0], mode.cycles[0]) == (0, 0)
    # Reserve 1.5 at (1/1.5) / (1/220 + 1/450) = 98.5 MPa half swing. 3.5 x 1000 / (2 x gap
    # x 5) is that at a gap of 3.55 mm: 9.55, so 10 mm.
    assert mode.fixes[0].to == 10.0
