"""The solver against answers worked out independently of it."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from fakes import Library, exact

from beachmark3d.api import InputError, analyse
from beachmark3d.checks.base import Context
from beachmark3d.kinematics import Linkage
from beachmark3d.checks.run import run_checks
from beachmark3d.model import (
    Body,
    Drive,
    Duty,
    Frame,
    GearMesh,
    Interface,
    Joint,
    Load,
    Mechanism,
)
from beachmark3d.results import first_peak
from beachmark3d.sampling import Sampler
from beachmark3d.solver import SolveError, solve
from beachmark3d.web import scene

X, Y, Z = np.eye(3)
ALONG_X = np.column_stack([Y, Z, X])  # joint axes with z along world x
ALONG_Y = np.column_stack([Z, X, Y])
R, L, W, F = 0.015, 0.06, 10.0, 30.0


def at(x=0.0, y=0.0, z=0.0, rot=None):
    return Frame(np.array([x, y, z], float), np.eye(3) if rot is None else rot)


def body(name, frame=None, mass=None):
    return Body(
        name,
        mass=None if mass is None else exact(mass, "kg"),
        com=np.zeros(3),
        inertia=np.zeros((3, 3)),
        placement=frame or at(),
    )


def mechanism(bodies, joints, drive, **more):
    return Mechanism(
        "test",
        bodies={b.name: b for b in bodies},
        joints={j.name: j for j in joints},
        drive=drive,
        gravity=more.pop("gravity", np.zeros(3)),
        **more,
    )


def against(body_name, size, name="push", **more):
    return Load(name, body_name, exact(size, "N"), **more)


def pin(joint, d):
    return Interface(joint, "plain_pin", {"d": exact(d, "m"), "length": exact(0.01, "m")})


def with_mu(iface, mu):
    iface.dims["friction"] = exact(mu)
    return iface


def slider_crank(speed=W, mass=None, loads=(), interfaces=()):
    bodies = [body("crank"), body("rod", at(R)), body("slider", at(R + L), mass)]
    joints = [
        Joint("A", "revolute", "world", "crank"),
        Joint("B", "revolute", "crank", "rod", at(R)),
        Joint("guide", "prismatic", "world", "slider", at(rot=ALONG_X), at(rot=ALONG_X)),
        Joint("C", "revolute", "rod", "slider", at(L), at(), closure=True),
    ]
    joints[2].slide = R + L
    return mechanism(
        bodies,
        joints,
        Drive("A", speed=speed),
        loads=list(loads),
        interfaces={i.joint: i for i in interfaces},
    )


def soft_sign(v):
    return v / np.sqrt(v**2 + 0.01**2 * np.mean(v**2))


def planar_slider_crank(mu, steps=72):
    """Force balance of each part in the plane, with friction circles at the pins.

    Returns the force the slider puts on the rod (steps, 2) and the crank torque.
    """
    th = (np.arange(steps) + 0.5) * 2 * np.pi / steps
    phi = np.arcsin(-R * np.sin(th) / L)  # rod angle
    phidot = -R * np.cos(th) * W / (L * np.cos(phi))
    by = R * np.sin(th)
    dx = L * np.cos(phi)
    xdot = -R * np.sin(th) * W + L * -np.sin(phi) * phidot
    s_a, s_b = soft_sign(np.full(steps, W)), soft_sign(phidot - W)
    s_c, s_x = soft_sign(phidot), soft_sign(xdot)
    k = mu / math.sqrt(1 + mu**2)
    r_a, r_b, r_c, guide = 0.004, 0.0025, 0.0025, 0.01
    qx, qy = -F * s_x, np.zeros(steps)
    for _ in range(200):
        mag = np.hypot(qx, qy)
        # Each pin has no tilting moment, so its two end forces add up to |Q|.
        m_b, m_c = r_b * k * mag, r_c * k * mag
        qy = (s_b * m_b + s_c * m_c - by * qx) / dx
        # The pin's friction torque also loads the guide as a couple over its length.
        ends = np.maximum(np.abs(qy), 2 * np.abs(s_c * m_c) / guide)
        qx = -s_x * (F + mu * ends)
    mag = np.hypot(qx, qy)
    torque = -(R * np.cos(th) * qy - by * qx) - s_b * r_b * k * mag + s_a * r_a * k * mag
    return np.stack([qx, qy], axis=1), torque


def check_slider_crank(motion, mu, tolerance):
    q, torque = planar_slider_crank(mu)
    size = np.linalg.norm(q, axis=1)
    for joint in "ABC":
        got = np.linalg.norm(motion.reaction[joint][0, :, :2], axis=1)
        np.testing.assert_allclose(got, size, rtol=tolerance, atol=1e-9)
    np.testing.assert_allclose(motion.reaction["A"][0, :, :2], -q, rtol=tolerance, atol=1e-9)
    np.testing.assert_allclose(motion.effort[0], torque, rtol=tolerance, atol=1e-9)


def test_slider_crank_without_friction():
    motion = solve(slider_crank(loads=[against("slider", F)]), Sampler(0), Library())
    check_slider_crank(motion, 0.0, 1e-3)
    assert motion.determinate["B"].radial and not motion.determinate["B"].axial
    assert not motion.determinate["B"].matters  # nothing pushes across the plane
    assert not motion.jammed.any()


def test_slider_crank_with_friction():
    guide = Interface("guide", "slider", {"length": exact(0.01, "m")})
    interfaces = [with_mu(i, 0.3) for i in (pin("A", 0.008), pin("B", 0.005), pin("C", 0.005))]
    mech = slider_crank(loads=[against("slider", F)], interfaces=[*interfaces, with_mu(guide, 0.3)])
    motion = solve(mech, Sampler(3), Library())
    check_slider_crank(motion, 0.3, 5e-3)
    balances(mech, motion)


def test_inertia_of_a_fast_slider():
    mass, w = 0.2, 100.0
    motion = solve(slider_crank(speed=w, mass=mass), Sampler(0), Library())
    th = (np.arange(72) + 0.5) * 2 * np.pi / 72
    s, c = np.sin(th), np.cos(th)
    root = np.sqrt(L**2 - R**2 * s**2)
    xdot = w * (-R * s - R**2 * s * c / root)
    xddot = w**2 * (-R * c - R**2 * (L**2 * np.cos(2 * th) + R**2 * s**4) / root**3)
    # The guide gives no force along x, so the pin at C gives all of m x''.
    on_slider = np.einsum("tij,tj->ti", motion.joint_rot["C"], motion.reaction["C"][0, :, :3])
    np.testing.assert_allclose(on_slider[:, 0], mass * xddot, rtol=1e-5)
    np.testing.assert_allclose(motion.effort[0] * w, mass * xddot * xdot, rtol=1e-5, atol=1e-6)
    balances(motion=motion, mech=slider_crank(speed=w, mass=mass))


CRANK, COUPLER, ROCKER, BASE = 0.03, 0.09, 0.07, 0.1
TORQUE = 1.0


def four_bar_pose(th):
    b = CRANK * np.stack([np.cos(th), np.sin(th)], axis=-1)
    d = np.array([BASE, 0.0])
    bd = d - b
    dist = np.linalg.norm(bd, axis=-1, keepdims=True)
    along = (COUPLER**2 - ROCKER**2 + dist**2) / (2 * dist)
    up = np.sqrt(COUPLER**2 - along**2)
    unit = bd / dist
    c = b + along * unit + up * np.stack([-unit[..., 1], unit[..., 0]], axis=-1)
    return b, c, d


def four_bar():
    b, c, d = four_bar_pose(0.0)
    turn = lambda v: Frame(np.zeros(3), _rz(math.atan2(v[1], v[0])))  # noqa: E731
    coupler = Frame(np.r_[b, 0], turn(c - b).rot)
    rocker = Frame(np.r_[d, 0], turn(c - d).rot)
    bodies = [body("crank"), body("coupler", coupler), body("rocker", rocker)]
    joints = [
        Joint("A", "revolute", "world", "crank"),
        Joint("B", "revolute", "crank", "coupler", at(CRANK)),
        Joint("D", "revolute", "world", "rocker", at(BASE)),
        Joint("C", "revolute", "coupler", "rocker", at(COUPLER), at(ROCKER), closure=True),
    ]
    load = Load("resist", "rocker", exact(TORQUE, "N*m"), kind="moment")
    return mechanism(bodies, joints, Drive("A", speed=W), loads=[load])


def _rz(a):
    return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])


def rocker_speed(th):
    def angle(t):
        _, c, d = four_bar_pose(t)
        return np.arctan2(c[..., 1] - d[1], c[..., 0] - d[0])

    return (angle(th + 1e-6) - angle(th - 1e-6)) / 2e-6 * W


def test_four_bar_and_energy():
    motion = solve(four_bar(), Sampler(0), Library())
    th = (np.arange(72) + 0.5) * 2 * np.pi / 72
    b, c, d = four_bar_pose(th)
    w4 = rocker_speed(th)
    s4 = soft_sign(w4)
    # The coupler is a two-force member: moments about D give the force along it.
    u = (c - b) / COUPLER
    arm = (c - d)[:, 0] * u[:, 1] - (c - d)[:, 1] * u[:, 0]
    force = np.abs(TORQUE * s4 / arm)
    for joint in "BCD":
        got = np.linalg.norm(motion.reaction[joint][0, :, :2], axis=1)
        np.testing.assert_allclose(got, force, rtol=5e-3)
    np.testing.assert_allclose(motion.effort[0], TORQUE * s4 * w4 / W, rtol=5e-3)
    # Work in equals work against the load over a cycle.
    work = np.mean(TORQUE * s4 * w4) * motion.period
    assert np.mean(motion.effort[0]) * 2 * np.pi == pytest.approx(work, rel=1e-6)
    swing = np.ptp(np.unwrap(np.arctan2(c[:, 1], c[:, 0] - BASE)))
    assert work == pytest.approx(2 * TORQUE * swing, rel=0.01)


def test_door_on_two_hinges():
    mass, out, high = 5.0, 0.3, 0.2
    g = 9.80665
    door = body("door", mass=mass)
    door.com = np.array([out, 0.0, 0.1])
    joints = [
        Joint("low", "ball", "world", "door"),
        Joint("top", "ball", "world", "door", at(z=high), at(z=high), closure=True),
    ]
    mech = mechanism([door], joints, Drive("low", speed=1e-4), gravity=np.array([0, 0, -g]))
    motion = solve(mech, Sampler(40), Library())
    low, top = motion.reaction["low"], motion.reaction["top"]
    pull = mass * g * out / high
    for reaction in (low, top):
        np.testing.assert_allclose(np.linalg.norm(reaction[..., :2], axis=-1), pull, rtol=1e-6)
    np.testing.assert_allclose(low[..., 2] + top[..., 2], mass * g, rtol=1e-9)
    assert motion.determinate["low"].radial and not motion.determinate["low"].axial
    assert motion.determinate["top"].radial and not motion.determinate["top"].axial
    # Equal stiffness shares the weight equally; other draws do not.
    assert low[0, 0, 2] == pytest.approx(mass * g / 2)
    assert np.ptp(low[:, 0, 2]) > 0.1 * mass * g
    assert motion.determinate["low"].matters


def rod_pushing_slider(angle, mu):
    """Slider `in` moves down y and pushes slider `out` along x through a rod."""
    xb, ya = L * math.cos(angle), L * math.sin(angle)
    bodies = [
        body("in", at(y=ya)),
        body("rod", at(y=ya, rot=_rz(-angle))),
        body("out", at(xb)),
    ]
    joints = [
        Joint("down", "prismatic", "world", "in", at(rot=ALONG_Y), at(rot=ALONG_Y)),
        Joint("A", "revolute", "in", "rod"),
        Joint("guide", "prismatic", "world", "out", at(rot=ALONG_X), at(rot=ALONG_X)),
        Joint("B", "revolute", "rod", "out", at(L), at(), closure=True),
    ]
    joints[0].slide, joints[2].slide = ya, xb
    drive = Drive("down", "sweep", start=ya, stop=ya - 1e-4, stroke_time=1.0)
    guide = with_mu(Interface("guide", "slider", {"length": exact(0.01, "m")}), mu)
    return mechanism(bodies, joints, drive, loads=[against("out", F)], interfaces={"guide": guide})


def test_friction_below_and_past_self_locking():
    mu = 0.5
    angle = math.radians(63.0)  # mu tan = 0.98
    motion = solve(rod_pushing_slider(angle, mu), Sampler(2), Library())
    fast = [18, 54]  # mid stroke, where the friction is fully on
    psi = np.arcsin(motion.drive[fast] / L)
    assert not motion.jammed.any()
    t = (np.arange(72) + 0.5) * 2 / 72
    speed = -0.5e-4 * np.pi * np.sin(np.pi * t)  # of the drive
    xdot = speed * -np.tan(np.arcsin(motion.drive / L))
    s = np.abs(soft_sign(xdot))[fast]
    rod = s * F / (np.cos(psi) - mu * s * np.sin(psi))
    np.testing.assert_allclose(np.hypot(*motion.reaction["B"][1, fast, :2].T), rod, rtol=1e-6)
    np.testing.assert_allclose(np.abs(motion.effort[1, fast]), rod * np.sin(psi), rtol=1e-6)

    locked = solve(rod_pushing_slider(math.radians(70.0), mu), Sampler(2), Library())
    assert locked.jammed[:, fast].all()
    assert np.isinf(locked.effort[:, fast]).all()
    assert np.isfinite(locked.reaction["B"]).all()


@pytest.mark.parametrize("speed", [W, -W])
def test_spur_pair(speed):
    alpha, module, za, zb, load = math.radians(20), 0.001, 20, 40, 0.5
    ra, rb = module * za / 2, module * zb / 2
    load *= 1 / math.sqrt(1 + 0.01**2)  # the smoothing of a load against steady motion
    bodies = [body("small"), body("large", at(ra + rb))]
    joints = [
        Joint("a", "revolute", "world", "small"),
        Joint("b", "revolute", "world", "large", at(ra + rb), follows="a", ratio=-0.5),
    ]
    dims = dict(teeth_a=za, teeth_b=zb, module=module, pressure_angle=alpha)
    mesh = GearMesh("teeth", "a", "b", {k: exact(v) for k, v in dims.items()})
    resist = Load("resist", "large", exact(0.5, "N*m"), kind="moment")
    mech = mechanism(bodies, joints, Drive("a", speed=speed), gears={"teeth": mesh}, loads=[resist])
    motion = solve(mech, Sampler(0), Library())
    tooth = load / (rb * math.cos(alpha))
    np.testing.assert_allclose(np.abs(motion.mesh_force["teeth"]), tooth, rtol=1e-6)
    np.testing.assert_allclose(np.abs(motion.effort), load * ra / rb, rtol=1e-6)
    np.testing.assert_allclose(motion.spin["b"], -speed / 2, rtol=1e-6)
    # The teeth push gear a towards -x, so its bearing holds it towards +x.
    np.testing.assert_allclose(motion.reaction["a"][..., 0], tooth * math.sin(alpha), rtol=1e-6)
    np.testing.assert_allclose(motion.reaction["b"][..., 0], -tooth * math.sin(alpha), rtol=1e-6)
    balances(mech, motion)


def balances(mech, motion):
    """Joint loads and published applied loads add up to nothing on every body."""
    for name in mech.bodies:
        force = moment = 0.0
        acts = [(a.force, a.point, a.couple) for a in motion.applied.get(name, [])]
        for joint in mech.joints.values():
            if name in (joint.parent, joint.child):
                sense = 1 if name == joint.child else -1
                turn = motion.joint_rot[joint.name]
                load = sense * motion.reaction[joint.name].reshape(*motion.effort.shape, 2, 3)
                f, c = np.einsum("tij,ntkj->knti", turn, load)
                acts.append((f, motion.joint_pos[joint.name], c))
        for f, point, couple in acts:
            force, moment = force + f, moment + np.cross(point, f) + couple
        assert np.abs(force).max() < 1e-6 and np.abs(moment).max() < 1e-8


def test_undriven_part_is_refused():
    loose = body("pendulum", mass=0.1)
    loose.com = np.array([0.05, 0.0, 0.0])
    mech = mechanism(
        [body("crank"), loose],
        [Joint("A", "revolute", "world", "crank"), Joint("P", "revolute", "world", "pendulum")],
        Drive("A", speed=W),
        gravity=np.array([0, -9.81, 0]),
    )
    with pytest.raises(SolveError, match="pendulum"):
        solve(mech, Sampler(0), Library())
    # Balanced on its axis, nothing acts on the free motion.
    loose.com = np.zeros(3)
    motion = solve(mech, Sampler(0), Library())
    assert any("pendulum can move freely" in note for note in motion.notes)


def test_impossible_motion_is_refused():
    mech = four_bar()
    mech.joints["C"].frame_parent = at(0.2)  # too long a coupler to reach the rocker
    with pytest.raises(SolveError, match="does not close: C"):
        solve(mech, Sampler(0), Library())
    mech = rod_pushing_slider(math.radians(60), 0.0)
    mech.drive.stop = 1.2 * L  # higher than the rod can reach
    with pytest.raises(SolveError, match="cannot move past (59|60)"):
        solve(mech, Sampler(0), Library())


def test_missing_friction_is_said():
    iface = Interface("A", "plain_pin", {"d": exact(0.008, "m")})
    mech = slider_crank(loads=[against("slider", F)], interfaces=[iface])
    motion = solve(mech, Sampler(0), Library())
    assert any("A: no friction data" in note for note in motion.notes)
    check_slider_crank(motion, 0.0, 1e-3)


def geared_slider_crank(pinion, wheel, module=0.001):
    """The slider-crank with its crank turned through a pair of spur gears."""
    mech = slider_crank(loads=[against("slider", F)])
    apart = module * (pinion + wheel) / 2
    mech.bodies["pinion"] = body("pinion", at(-apart))
    mech.joints["P"] = Joint("P", "revolute", "world", "pinion", at(-apart))
    mech.joints["A"].follows, mech.joints["A"].ratio = "P", -pinion / wheel
    sizes = {
        "teeth_a": exact(pinion),
        "teeth_b": exact(wheel),
        "module": exact(module, "m"),
        "pressure_angle": exact(math.radians(20)),
    }
    mech.gears["mesh"] = GearMesh("mesh", "P", "A", sizes)
    mech.drive = Drive("P", speed=W)
    return mech


def test_a_geared_crank_is_followed_for_its_whole_turn():
    plain = solve(slider_crank(loads=[against("slider", F)]), Sampler(0), Library())
    geared = solve(geared_slider_crank(15, 45), Sampler(0), Library())
    assert geared.period == pytest.approx(3 * plain.period)
    assert "one cycle is 3 turns of the drive" in geared.notes
    # One turn of the pinion takes the crank to 120 degrees. The return stroke comes later.
    assert np.ptp(geared.slip["guide"]) == pytest.approx(np.ptp(plain.slip["guide"]) / 3, rel=5e-3)
    top, gear_top = np.abs(plain.effort).max(), np.abs(geared.effort).max()
    assert gear_top == pytest.approx(top / 3, rel=5e-3)

    never = solve(geared_slider_crank(15, 47), Sampler(0), Library())
    assert never.period == pytest.approx(4 * plain.period)  # the crank turns just over once
    assert any("not quite back" in n for n in never.notes)
    assert np.abs(never.effort).max() == pytest.approx(top * 15 / 47, rel=5e-3)


def lift(mu, h=0.06, x=0.1, guide=0.02, load=10.0):
    """A carriage on a vertical rail, lifted at `h` from the rail with a load hung at `x`."""
    bodies = [body("rod", at(h)), body("car")]
    joints = [
        Joint("act", "prismatic", "world", "rod", at(h)),
        Joint("rail", "prismatic", "world", "car"),
        Joint("link", "ball", "rod", "car", at(), at(h), closure=True),
    ]
    rail = Interface("rail", "slider", {"length": exact(guide, "m"), "friction": exact(mu)})
    hung = Load(
        "hung", "car", exact(load, "N"), np.array([x, 0, 0]), direction="with_world", vector=-Z
    )
    drive = Drive("act", "sweep", start=0.0, stop=0.05, stroke_time=1.0)
    return mechanism(bodies, joints, drive, loads=[hung], interfaces={"rail": rail})


@pytest.mark.parametrize(("mu", "lifting"), [(0.1, 12.5), (0.3, 14.2857), (0.4, 14.7059)])
def test_friction_that_relieves_its_own_load(mu, lifting):
    # The guide's two end forces are (10 x 0.1 - T x 0.06)/0.02 each, so the friction is
    # f = 2 mu (1 - 0.06 T)/0.02 and T = 10 + f. Both ways: T = 10 (1 + 10 mu)/(1 + 6 mu).
    # Friction above mu = 1/6 has a second balance, 25 N at mu = 0.3, that is never reached.
    assert lifting == pytest.approx(10 * (1 + 10 * mu) / (1 + 6 * mu), rel=1e-5)
    motion = solve(lift(mu), Sampler(0), Library())
    assert motion.effort[0, 18] == pytest.approx(lifting, rel=1e-3)
    # On the way down f = 2 mu (1 - 0.06 (10 - f))/0.02, which has no answer from mu = 1/6 on.
    assert motion.jammed[0, 54] == (mu > 1 / 6)


def screw_and_nut(drive, mu, d, lead, pitch=None, loads=()):
    ratio = lead / (2 * math.pi)
    bodies = [body("screw"), body("nut", at(z=0.05))]
    joints = [
        Joint("turn", "revolute", "world", "screw"),
        Joint("slide", "prismatic", "world", "nut", slide=0.05, follows="turn", ratio=ratio),
    ]
    dims = {"d": exact(d, "m"), "lead": exact(lead, "m"), "friction": exact(mu)}
    if pitch:
        dims["pitch"] = exact(pitch, "m")
    screw = Interface("turn", "power_screw", dims)
    return mechanism(bodies, joints, drive, loads=list(loads), interfaces={"turn": screw})


def test_a_pushed_nut_turns_its_screw_against_friction():
    # d 20, lead 4: dm = 18 mm, lead angle atan(4/(18 pi)) = 4.046 deg. mu 0.05 on a 30 deg
    # thread: atan(0.05/cos 15) = 2.963 deg. Turning the screw against 0.05 N m takes
    # 0.05/(0.009 tan 1.083 deg) = 293.9 N; without friction it would be 78.5 N.
    drag = Load("drag", "screw", exact(0.05, "N*m"), kind="moment", vector=-Z)
    drag.direction = "with_world"
    drive = Drive("slide", "sweep", start=0.05, stop=0.06, stroke_time=1.0)
    motion = solve(screw_and_nut(drive, 0.05, 0.02, 0.004, loads=[drag]), Sampler(0), Library())
    assert motion.effort[0, 18] == pytest.approx(293.9, rel=2e-3)
    # With mu 0.15 the friction angle, 8.8 deg, is the larger, so no push can turn it.
    motion = solve(screw_and_nut(drive, 0.15, 0.02, 0.004, loads=[drag]), Sampler(0), Library())
    assert motion.jammed[0, 18]


def test_thread_friction_acts_at_the_pitch_diameter():
    # T8 x 8, pitch 2: dm = 7 mm, lead angle 19.99 deg, friction angle atan(0.15/cos 15) =
    # 8.83 deg. Raising 100 N takes 100 x 0.0035 tan 28.82 deg = 0.1926 N m.
    weight = against("nut", 100.0, vector=-Z, direction="with_world")
    motion = solve(
        screw_and_nut(Drive("turn", speed=5.0), 0.15, 0.008, 0.008, 0.002, [weight]),
        Sampler(0),
        Library(),
    )
    assert motion.effort[0, 5] == pytest.approx(0.1926, rel=1e-3)


def gear_pair(za, zb, apart, internal=False, turned=0.0):
    bodies = [body("small"), body("large", at(apart))]
    joints = [
        Joint("a", "revolute", "world", "small"),
        Joint("b", "revolute", "world", "large", at(apart, rot=turned or None)),
    ]
    sizes = {
        "teeth_a": exact(za),
        "teeth_b": exact(zb),
        "module": exact(0.001, "m"),
        "pressure_angle": exact(math.radians(20)),
    }
    mesh = GearMesh("teeth", "a", "b", sizes, internal=internal)
    turn = Load("turn", "large", exact(1.0, "N*m"), kind="moment", vector=Z)
    turn.direction = "with_world"
    return mechanism(bodies, joints, Drive("a", speed=3.0), gears={"teeth": mesh}, loads=[turn])


def test_teeth_set_the_ratio_wherever_the_shafts_are():
    # 15 and 45 teeth of module 1 are made for 30 mm. The base circles do not change with the
    # distance, so the normal force stays 1/(0.0225 cos 20) = 47.30 N.
    for apart in (0.030, 0.0305):
        motion = solve(gear_pair(15, 45, apart), Sampler(0), Library())
        assert np.abs(motion.effort) == pytest.approx(1 / 3, rel=1e-9)
        assert motion.spin["b"] == pytest.approx(-1.0, rel=1e-9)
        assert np.abs(motion.mesh_force["teeth"]) == pytest.approx(47.30, rel=1e-3)
    assert any("30.5 mm apart" in n and "30 mm" in n for n in motion.notes)


def test_a_ring_gear_can_be_either_gear():
    inner = solve(gear_pair(15, 45, 0.015, internal=True), Sampler(0), Library())
    ring = solve(gear_pair(45, 15, 0.015, internal=True), Sampler(0), Library())
    assert np.abs(inner.effort) == pytest.approx(1 / 3, rel=1e-9)
    assert np.abs(ring.effort) == pytest.approx(3.0, rel=1e-9)
    # The teeth push the two shafts apart by tan 20 of the driving force, 1/0.0225 and
    # 1/0.0075 N: the small gear towards the ring's centre and the ring away from it.
    for motion, driving, small, centre in ((inner, 44.44, "a", 1), (ring, 133.3, "b", -1)):
        push = -motion.reaction[small][0, 0, 0]
        assert push == pytest.approx(centre * driving * math.tan(math.radians(20)), rel=1e-3)


def test_shafts_that_no_spur_gear_can_join():
    crossed = gear_pair(20, 20, 0.02)
    crossed.joints["b"].frame_parent = at(0.02, rot=ALONG_X)
    crossed.bodies["large"].placement = at(0.02, rot=ALONG_X)
    with pytest.raises(SolveError, match="not parallel"):
        solve(crossed, Sampler(0), Library())
    with pytest.raises(SolveError, match="same axis"):
        solve(gear_pair(20, 20, 0.0), Sampler(0), Library())


def test_a_crank_that_turns_faster_than_its_drive_is_followed():
    # At 72 turns of the crank for one of the motor, 72 even steps would all fall at one angle.
    plain = np.abs(solve(slider_crank(loads=[against("slider", F)]), Sampler(0), Library()).effort)
    for wheel, pinion in ((90, 15), (864, 12)):
        fast = solve(geared_slider_crank(wheel, pinion), Sampler(0), Library())
        up = wheel / pinion
        assert np.abs(fast.effort).max() == pytest.approx(up * plain.max(), rel=2e-3)
        assert np.abs(fast.effort).mean() == pytest.approx(up * plain.mean(), rel=5e-3)
    assert any("turns 72 times" in n for n in fast.notes)


def test_a_wheel_on_a_hub_or_pressed_on_its_shaft():
    # The wheel sits 40 mm up its shaft, on a hub or not, so the 50 N of driving force tilts
    # the shaft's joint by 50 x 0.04 = 2 N m. Pressed on, the fit carries the torque.
    def train(*fixed):
        mech = gear_pair(20, 20, 0.02)
        for name, below, up in fixed:
            z = up + (mech.bodies[below].placement.origin[2] if below != "large" else 0.0)
            mech.bodies[name] = body(name, at(0.02, z=z))
            mech.joints[f"{name}_on"] = Joint(f"{name}_on", "fixed", below, name, at(z=up))
        mech.gears["teeth"].part_b = fixed[-1][0]
        return mech

    direct = train(("wheel", "large", 0.04))
    hub = train(("hub", "large", 0.01), ("wheel", "hub", 0.03))
    pressed = train(("wheel", "large", 0.04))
    pressed.interfaces["wheel_on"] = Interface("wheel_on", "press_fit", {})
    for mech in (direct, hub, pressed):
        for load in mech.loads:
            load.size = exact(0.5, "N*m")
        motion = solve(mech, Sampler(0), Library())
        assert abs(motion.reaction["b"][0, 0, 3]) == pytest.approx(2.0, rel=1e-6)
    assert np.abs(motion.reaction["wheel_on"][0, :, 5]) == pytest.approx(0.5, rel=1e-6)


def test_a_middle_bearing_that_carries_nothing_when_all_are_alike():
    def shaft(*others):
        bodies = [*(body(n, at(1.0)) for n in others), body("shaft")]
        joints = [Joint(f"{n}_turn", "revolute", "world", n, at(1.0)) for n in others]
        joints += [
            Joint(n, "ball", "world", "shaft", at(z=z), at(z=z), closure=z > 0)
            for n, z in (("left", 0.0), ("middle", 0.1), ("right", 0.2))
        ]
        couple = Load("couple", "shaft", exact(2.0, "N*m"), kind="moment", vector=X)
        couple.direction = "with_world"
        return mechanism(bodies, joints, Drive("left", speed=1.0), loads=[couple])

    motion = solve(shaft(), Sampler(40), Library())
    # 2 N m over 0.2 m: 10 N at each end and none in the middle, until one end is softer.
    assert np.linalg.norm(motion.reaction["left"][0, 0, :3]) == pytest.approx(10.0)
    assert np.linalg.norm(motion.reaction["middle"][0, 0, :3]) < 1e-9
    assert np.linalg.norm(motion.reaction["middle"][1:, 0, :3], axis=1).max() > 1
    assert motion.determinate["middle"].matters
    # A part that has nothing to do with the shaft does not change its samples.
    more = solve(shaft("fan"), Sampler(40), Library())
    np.testing.assert_allclose(more.reaction["middle"], motion.reaction["middle"], atol=1e-9)


@pytest.mark.parametrize("slides", [True, False])
def test_a_pin_that_slides_as_it_turns_has_friction_along_both(slides):
    # A journal of d 10 with a screw lead of 5 mm/rad, so it slides as fast as it rubs round.
    # mu 0.5, radial 100 N: N = 100 / sqrt(1 + 0.5^2 / 2) = 94.281 N, and the motor does the
    # work mu N sqrt((w r)^2 + v^2): T = 0.5 x 94.281 x 0.005 x sqrt(2) = 0.33333 N m.
    # Turning only: T = 0.005 x 0.5 / sqrt(1.25) x 100 = 0.22361 N m.
    lead = 0.005 if slides else None
    kind = "cylindrical" if slides else "revolute"
    mech = mechanism(
        [body("shaft")],
        [Joint("j", kind, "world", "shaft", lead=lead)],
        Drive("j", speed=W),
        loads=[against("shaft", 100.0, direction="with_world", vector=X)],
        interfaces={"j": with_mu(pin("j", 0.01), 0.5)},
    )
    motion = solve(mech, Sampler(0), Library())
    np.testing.assert_allclose(motion.effort[0], 1 / 3 if slides else 0.22361, rtol=2e-4)


def scotch_yoke(kind, mu):
    # The crank pin runs in a slot across the yoke, which a 30 N load pushes along x.
    slot = np.column_stack([Y, -X, Z])  # slot along world y
    joints = [
        Joint("A", "revolute", "world", "crank"),
        Joint("guide", "prismatic", "world", "yoke", at(rot=ALONG_X), at(rot=ALONG_X), slide=R),
        Joint("slot", "pin_slot", "yoke", "crank", at(rot=slot), at(R, rot=slot), closure=True),
    ]
    dims = {"d": exact(1e-6, "m")} if kind == "plain_pin" else {"width": exact(0.01, "m")}
    dims |= {"length": exact(0.01, "m"), "friction": exact(mu)}
    return mechanism(
        [body("crank"), body("yoke", at(R))],
        joints,
        Drive("A", speed=W),
        loads=[against("yoke", F, direction="with_world", vector=X)],
        interfaces={"slot": Interface("slot", kind, dims)},
    )


@pytest.mark.parametrize("kind", ["plain_pin", "slider"])
def test_friction_along_a_slot(kind):
    # The wall carries the 30 N, and the pin moves up and down the slot at R w cos(angle),
    # so T = F R sin(angle) + mu F R |cos(angle)|. The pin here is too thin to matter.
    motion = solve(scotch_yoke(kind, 0.3), Sampler(0), Library())
    angle = W * motion.time
    want = F * R * np.sin(angle) + 0.3 * F * R * np.abs(np.cos(angle))
    away = np.abs(np.cos(angle)) > 0.1
    np.testing.assert_allclose(motion.effort[0][away], want[away], rtol=1e-3)
    assert np.abs(motion.slip["slot"]).max() == pytest.approx(R * W, rel=2e-3)


@pytest.mark.parametrize(
    "schedule",
    [
        [(0.494, 0), (0.496, 1), (0.504, 1), (0.506, 0)],  # flat top between two steps of 72
        [(0.49, 0), (0.5, 1), (0.51, 0)],  # a point
    ],
)
def test_a_short_peak_in_a_schedule_is_applied_in_full_and_for_its_own_time(schedule):
    # 300 N against the motion, 100 mm out: 30 N m at the peak, for 1% of each turn.
    arm = mechanism(
        [body("arm")],
        [Joint("hub", "revolute", "world", "arm")],
        Drive("hub", speed=1.0),
        loads=[against("arm", 300, point=np.array([0.1, 0, 0]), schedule=schedule)],
    )
    motion = solve(arm, Sampler(0), Library())
    effort = np.abs(motion.effort[0])
    assert effort.max() == pytest.approx(30, rel=0.02)
    assert effort.mean() == pytest.approx(30 * 0.01, rel=0.05)
    assert any("steps a cycle, to follow" in note for note in motion.notes)


def test_a_schedule_too_sharp_to_follow_stops_with_a_message():
    arm = mechanism(
        [body("arm")],
        [Joint("hub", "revolute", "world", "arm")],
        Drive("hub", speed=1.0),
        loads=[against("arm", 300, schedule=[(0.3, 0), (0.30001, 1), (0.30002, 0)])],
    )
    with pytest.raises(SolveError, match="load 'push' is too sharp"):
        solve(arm, Sampler(0), Library())


def linkage(second=0.03):
    """Two cranks of 30 mm joined by a 100 mm coupler, with 3 N m on the second crank."""
    lean = math.radians(60)
    r = np.array([[math.cos(lean), -math.sin(lean), 0], [math.sin(lean), math.cos(lean), 0], Z])
    tip = 0.03 * r[:, 0]
    # where the coupler and the second crank meet, when that crank is not parallel to the first
    pivot = np.array([0.1, 0, 0])
    gap = pivot - tip
    d = np.linalg.norm(gap)
    along = (0.1**2 - second**2 + d**2) / (2 * d)
    side = np.cross(Z, gap / d) * math.sqrt(0.1**2 - along**2)
    end = tip + along * gap / d + side

    def turned(v):
        x = v / np.linalg.norm(v)
        return np.column_stack([x, np.cross(Z, x), Z])

    coupler, rocker = turned(end - tip), turned(end - pivot)
    mech = mechanism(
        [body("crank", at(rot=r)), body("coupler", at(*tip, rot=coupler)),
         body("rocker", at(*pivot, rot=rocker))],
        [
            Joint("main", "revolute", "world", "crank", turn=lean),
            Joint("pin_a", "revolute", "crank", "coupler", at(0.03), at()),
            Joint("rock", "revolute", "world", "rocker", at(*pivot, rot=rocker), at()),
            Joint("pin_b", "revolute", "coupler", "rocker", at(0.1), at(second), closure=True),
        ],
        Drive("main", speed=2 * np.pi),
        loads=[Load("work", "rocker", exact(3, "N*m"), kind="moment")],
    )  # fmt: skip
    return mech


@pytest.mark.parametrize("steps", [72, 100])
def test_a_dead_point_between_the_steps_is_found_and_named(steps):
    motion = solve(linkage(), Sampler(0), Library(), steps)
    # The coupler turns the second crank: F = 3 / (0.03 sin angle), at the step nearest 0.
    angle = (60 + 360 * (np.arange(steps) + 0.5) / steps) % 180
    near = math.radians(np.minimum(angle, 180 - angle).min())
    force = np.linalg.norm(motion.reaction["pin_a"][0, :, :3], axis=1).max()
    assert force == pytest.approx(3 / (0.03 * math.sin(near)), rel=1e-3)
    title, reason = motion.unsure["pin_a"]
    assert title == "the load at a dead point"
    assert "main = 0 deg and 180 deg" in reason


def test_a_slider_crank_at_its_dead_centres_raises_no_alarm():
    mech = slider_crank(loads=[against("slider", F)], interfaces=[pin("B", 0.008)])
    motion = solve(mech, Sampler(0), Library())
    assert not motion.unsure
    assert not any("dead point" in note or "number of steps" in note for note in motion.notes)


def test_a_peak_that_moves_with_the_steps_is_said():
    # 0.02 mm off a parallel linkage: no dead point, but the second crank now turns back in
    # a small fraction of a step. Parallel, the drive needs the 3 N m of the load; there, more.
    motion = solve(linkage(0.03002), Sampler(0), Library())
    title, reason = motion.unsure["drive"]
    assert title == "the load between the steps"
    assert "(3 N m, or " in reason and "half a step on" in reason
    assert not motion.path.dead


@pytest.mark.parametrize(
    "drive, said",
    [
        (Drive("hub", "sweep", start=-1.5, stop=1.5, stroke_time=1.0), "swept to -85.94 deg"),
        (Drive("hub", "sweep", start=0.0, stop=1.0, stroke_time=1.0), "swept to 57.3 deg half"),
        (Drive("hub", speed=1.0), "driven on and on, but the design allows only -28.65 deg"),
    ],
)
def test_a_drive_past_the_limit_of_its_joint_is_refused(drive, said):
    mech = mechanism([body("arm")], [Joint("hub", "revolute", "world", "arm")], drive)
    mech.joints["hub"].limit = (-0.5, 0.5)
    with pytest.raises(SolveError, match=said):
        solve(mech, Sampler(0), Library())


def test_another_joint_past_its_limit_is_said():
    # The guide of a slider crank runs from R + L = 75 mm in to L - R = 45 mm.
    mech = slider_crank()
    mech.joints["guide"].limit = (0.05, 0.08)
    beyond = solve(mech, Sampler(0), Library()).beyond
    assert list(beyond) == ["guide"]
    assert (
        "goes to 45" in beyond["guide"]
        and "but the design allows 50 mm to 80 mm" in beyond["guide"]
    )
    mech.joints["guide"].limit = (0.045, 0.075)
    assert not solve(mech, Sampler(0), Library()).beyond


def test_a_loop_drawn_open_is_said_with_what_was_moved_to_close_it():
    # The second crank of the parallel linkage is drawn at -60 deg for 60 deg. Its tip is
    # then 2 x 30 x sin 60 = 51.96 mm from the end of the coupler.
    mech = linkage()
    mech.joints["rock"].turn = -math.radians(60)
    low = at(0.1, rot=_turned(-60))
    mech.bodies["rocker"] = body("rocker", low)
    mech.joints["rock"].frame_parent = at(0.1)
    (said,) = [n for n in solve(mech, Sampler(0), Library()).notes if "open" in n]
    assert said.startswith("pin_b is drawn 52 mm open. To close it moved ")
    assert "rock from -60 to " in said
    assert not any("open" in n for n in solve(linkage(), Sampler(0), Library()).notes)


def _turned(degrees):
    a = math.radians(degrees)
    return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], Z])


@pytest.mark.parametrize("ratio", [-0.5, 1 / 3])
def test_teeth_that_disagree_with_the_design_are_reported(ratio):
    # 20 and 60 outside teeth turn b -20/60 = -1/3 times as fast as a.
    mech = gear_pair(20, 60, 0.040)
    mech.joints["b"].follows, mech.joints["b"].ratio = "a", -1 / 3
    assert solve(mech, Sampler(0), Library()).spin["b"] == pytest.approx(-1.0, rel=1e-9)
    mech.joints["b"].ratio = ratio
    with pytest.raises(SolveError, match="20 and 60 teeth turn b -0.333 times as fast as a"):
        solve(mech, Sampler(0), Library())


def test_a_ring_gear_on_a_fixed_joint_that_only_the_meshes_name():
    # Sun 20, planet 20, ring 60 teeth: the carrier turns 20 / (20 + 60) = 1/4 as fast as
    # the sun, so 1 N m on it needs 0.25 N m at the sun.
    bodies = [body("sun"), body("carrier"), body("planet", at(0.02)), body("ring")]
    joints = [
        Joint("in", "revolute", "world", "sun"),
        Joint("out", "revolute", "world", "carrier"),
        Joint("pin", "revolute", "carrier", "planet", at(0.02)),
        Joint("mount", "fixed", "world", "ring"),
    ]

    def mesh(name, a, b, za, zb, **more):
        sizes = {
            "teeth_a": exact(za),
            "teeth_b": exact(zb),
            "module": exact(0.001, "m"),
            "pressure_angle": exact(math.radians(20)),
        }
        return GearMesh(name, a, b, sizes, **more)

    gears = [
        mesh("inner", "in", "pin", 20, 20),
        mesh("outer", "pin", "mount", 20, 60, internal=True),
    ]
    mech = mechanism(
        bodies,
        joints,
        Drive("in", speed=4.0),
        gears={g.name: g for g in gears},
        loads=[Load("work", "carrier", exact(1.0, "N*m"), kind="moment")],
    )
    motion = solve(mech, Sampler(0), Library())
    assert np.abs(motion.effort) == pytest.approx(0.25, rel=1e-4)  # eased, as every load
    # against the motion is
    assert np.abs(motion.spin["out"]) == pytest.approx(1.0, rel=1e-9)
    assert not any("left out" in note for note in motion.notes)
    shown, _ = scene.kinematics(mech)  # the preview goes by the same rule
    assert np.abs(shown.spin["out"]) == pytest.approx(1.0, rel=1e-9)


def test_a_flat_linkage_in_layers_is_said_with_the_share_of_tilting():
    # The second crank's pivot and pin sit 10 mm up its axis, so it pushes out of the plane.
    mech = linkage()
    mech.interfaces = {n: pin(n, 0.008) for n in ("main", "pin_a", "rock", "pin_b")}
    assert not any("flat linkage" in n for n in solve(mech, Sampler(0), Library()).notes)
    up = np.array([0, 0, 0.01])
    rock, closing = mech.joints["rock"], mech.joints["pin_b"]
    rock.frame_parent = Frame(rock.frame_parent.origin + up, rock.frame_parent.rot)
    closing.frame_child = Frame(closing.frame_child.origin + up, closing.frame_child.rot)
    closing.frame_parent = Frame(closing.frame_parent.origin + up, closing.frame_parent.rot)
    rock.frame_child = Frame(rock.frame_child.origin + up, rock.frame_child.rot)
    motion = solve(mech, Sampler(0), Library())
    (said,) = [n for n in motion.notes if "flat linkage" in n]
    assert "up to 10 mm apart" in said
    # F_eq is twice the larger end force on a 10 mm bush, F/2 + M/L.
    name = said.split("take at ")[1].split(".")[0]
    w = motion.reaction[name][0]
    ends = [w[:, :2] / 2 + s * w[:, [4, 3]] * [1, -1] / 0.01 for s in (1, -1)]
    tilted = 2 * max(np.linalg.norm(e, axis=1).max() for e in ends)
    share = 1 - np.linalg.norm(w[:, :2], axis=1).max() / tilted
    assert f"make up {share:.0%}" in said and share > 0.05


def test_a_ramp_over_the_end_of_the_cycle_is_no_peak_that_needs_more_steps():
    # From 0.5 at the end of one cycle on up to 1 at a tenth of the next: nothing turns at 0.
    arm = mechanism(
        [body("arm")],
        [Joint("hub", "revolute", "world", "arm")],
        Drive("hub", speed=1.0),
        loads=[
            against(
                "arm",
                30,
                point=np.array([0.1, 0, 0]),
                schedule=[(0, 0.5), (0.1, 1), (0.4, 1), (0.5, 0), (1, 0.5)],
            )
        ],
    )
    motion = solve(arm, Sampler(0), Library())
    assert len(motion.time) == 72


def toggle(stop):
    """A 30 mm crank and 90 mm rod, the slider swept from 90 mm to `stop` against 1 N m."""
    lean = math.radians(60)
    tip = 0.03 * np.array([math.cos(lean), math.sin(lean), 0])
    down = -math.asin(math.sin(lean) / 3)
    x = tip[0] + 0.09 * math.cos(down)
    steel_pin = pin("small", 0.008)
    steel_pin.materials["pin"] = "steel"
    mech = mechanism(
        [body("crank", at(rot=_turned(60))), body("rod", at(*tip, rot=_turned(math.degrees(down)))),
         body("slider", at(x))],
        [
            Joint("shaft", "revolute", "world", "crank", turn=lean),
            Joint("big", "revolute", "crank", "rod", at(0.03), at(), turn=down - lean),
            Joint("guide", "prismatic", "world", "slider", at(rot=ALONG_X), at(rot=ALONG_X),
                  slide=x),
            Joint("small", "revolute", "rod", "slider", at(0.09), at(), closure=True),
        ],
        Drive("guide", "sweep", start=0.09, stop=stop, stroke_time=1.0),
        loads=[Load("drum", "crank", exact(1, "N*m"), kind="moment", direction="with_world",
                    vector=Z)],
        interfaces={"small": steel_pin},
        duty=Duty(exact(10 * 3600, "s"), exact(293.15, "K")),
    )  # fmt: skip
    return mech


@pytest.mark.parametrize("steps", [72, 288])
def test_the_end_of_a_sweep_counts_for_the_peak_and_for_nothing_else(steps):
    motion = solve(toggle(0.11997), Sampler(0), Library(), steps)
    # At 119.97 mm: cos th = (x^2 + 30^2 - 90^2) / 60x, so th = 2.219 deg, sin phi = sin th / 3,
    # and F = T cos phi / (0.03 sin(th + phi)) = 645.7 N, 645.8 N along the rod.
    assert np.abs(motion.peaks.effort).max() == pytest.approx(645.7, abs=0.1)
    rod = np.linalg.norm(motion.peaks.reaction["small"][0, :, :3], axis=1)
    assert rod.max() == pytest.approx(645.8, abs=0.1)
    # The steps stay as they were, equal, for averages: none falls on the end.
    assert len(motion.time) == steps and np.ptp(np.diff(motion.time)) < 1e-12
    assert motion.drive.max() < 0.11997
    assert not motion.unsure
    modes, _ = run_checks(Context(toggle(0.11997), motion, Sampler(0), Library()), leave_out=False)
    # Pin shear is checked against the load at the end: 645.8 N on 8 mm.
    shear = next(m for m in modes if m.id == "small.pin_shear")
    assert shear.figures["force"][0] == pytest.approx(645.8, abs=0.1)


@pytest.mark.parametrize("steps", [72, 73])
def test_a_sweep_that_ends_on_a_dead_point_is_named_as_one(steps):
    motion = solve(toggle(0.12), Sampler(0), Library(), steps)
    title, reason = motion.unsure["drive"]
    assert title == "the load at a dead point" and "guide = 120 mm" in reason
    assert not any("number of steps" in note for note in motion.notes)


def test_a_limit_passed_only_at_the_end_of_a_sweep_is_said():
    # The guide is 75 mm out at the start. The first of 8 steps is already 0.04 mm in.
    mech = slider_crank()
    mech.drive = Drive(mech.drive.joint, "sweep", start=0.0, stop=1.5, stroke_time=1.0)
    mech.joints["guide"].limit = (0.0, 0.07498)
    beyond = solve(mech, Sampler(0), Library(), steps=8).beyond
    assert "goes to 75 mm, 0% into the cycle" in beyond["guide"]


def test_rounding_does_not_choose_between_two_ends_of_a_cycle():
    assert first_peak(np.array([0.3, 0.1, 0.3 + 1e-12])) == 0
    assert first_peak(np.array([0.1, 0.3, 0.2])) == 1
    assert first_peak(np.array([0.4999997, 0.5, 0.4999999])) == 1
    assert first_peak(np.array([2e-5, -0.05, 2e-5 + 1e-14])) == 0
    assert first_peak(np.array([-0.2, -0.1, -0.1])) == 1
    assert first_peak(np.array([1.0, np.inf, np.inf])) == 1
    assert first_peak(np.array([False, True, True])) == 1


@pytest.mark.parametrize(
    "out, said",
    [(0.002, "C's two ends stay 2 mm apart along z"), (-0.0005, "stay 0.5 mm apart along z")],
)
def test_a_loop_that_cannot_close_says_how_far_apart(out, said):
    mech = four_bar()
    mech.joints["C"].frame_parent = at(COUPLER, 0.0, out)
    with pytest.raises(SolveError, match=said):
        solve(mech, Sampler(0), Library())


def test_a_second_fixed_joint_between_two_parts_is_refused(tmp_path):
    """It used to be given no load without a word, which made stresses of several GPa."""
    example = Path(__file__).parents[1] / "examples" / "geared_winch"
    for file in example.iterdir():
        shutil.copy(file, tmp_path / file.name)
    design = tmp_path / "main.asm.txt"
    text = design.read_text(encoding="utf-8").rstrip()
    assert text.endswith("}")
    again = "  close again = fixed(shaft.drum_seat, drum.bore, same_way: true)"
    design.write_text(f"{text[:-1]}{again}\n}}\n", encoding="utf-8")
    with pytest.raises(InputError, match="already held rigidly together"):
        analyse(design, tmp_path / "loadcase.toml", samples=5)


def test_tooth_forces_act_where_the_teeth_are_drawn(tmp_path):
    """Not where the gear happens to be keyed, which may be well to one side of them."""

    def level(move):
        folder = tmp_path / str(move)
        shutil.copytree(Path(__file__).parents[1] / "examples" / "geared_winch", folder)
        for part in ("wheel", "pinion"):
            file = folder / f"{part}.part.txt"
            text = file.read_text(encoding="utf-8")
            assert "xy(-face / 2)" in text
            moved = text.replace("xy(-face / 2)", f"xy(-face / 2 + {move} mm)")
            file.write_text(moved, encoding="utf-8")
        ctx, _ = analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=5)
        (gear,) = Linkage(ctx.mech).gears
        return gear["level"]

    assert level(6) - level(0) == pytest.approx(0.006)
