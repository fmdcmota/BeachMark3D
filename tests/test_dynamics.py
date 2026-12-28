"""Motion from real forces, against answers that do not come from this program."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from fakes import Library, exact, steel
from test_belt import drive as belted
from test_helical import shigley
from test_solver import F, against, at, body, mechanism, pin, slider_crank

from beachmark3d import dynamics as dyn
from beachmark3d import loadcase as loadcases
from beachmark3d.model import Drive, Joint, Load
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve
from beachmark3d.web import service

G = 9.80665
DOWN = np.array([0.0, 0.0, -G])
# Joint axes with z along world y, so that a part turns in the upright x-z plane.
FLAT = np.column_stack([[0, 0, 1], [1, 0, 0], [0, 1, 0]]).astype(float)


def hung(mass, arm, gravity=DOWN, drive=None):
    """A point mass on a light arm that turns about world y."""
    part = body("bob", mass=mass)
    part.com = np.array([arm[0], 0.0, arm[1]])
    joint = Joint("pivot", "revolute", "world", "bob", at(rot=FLAT), at(rot=FLAT))
    return mechanism([part], [joint], drive or Drive("pivot", speed=1.0), gravity=gravity)


def follow(mech, setting):
    machine = dyn.Machine(mech, Library(), setting)
    found, change = dyn.follow(machine)
    return machine, found, change


def test_a_swing_has_the_period_of_a_pendulum():
    length, swing = 0.25, math.radians(5)
    mech = hung(0.4, (length * math.sin(swing), -length * math.cos(swing)))
    want = 2 * math.pi * math.sqrt(length / G) * (1 + swing**2 / 16)
    machine, found, _ = follow(mech, dyn.Setting(motor=False, time=2.5 * want))
    speed = found["speed"]
    up = [i for i in range(1, len(speed)) if speed[i - 1] < 0 <= speed[i]]
    down = [i for i in range(1, len(speed)) if speed[i - 1] > 0 >= speed[i]]
    turns = up if len(up) > 1 else down
    got = (turns[1] - turns[0]) * found["h"]
    assert math.isclose(got, want, rel_tol=3e-3)
    energy = found["kinetic"] + found["potential"]
    assert np.ptp(energy) < 0.04 * found["kinetic"].max()
    # At the bottom the pivot holds the weight and the pull to the centre.
    top = np.linalg.norm(found["wrench"][:, 0, :3], axis=1).max()
    assert math.isclose(top, 0.4 * G * (3 - 2 * math.cos(swing)), rel_tol=3e-3)


def test_a_mass_falls_as_gravity_says():
    block = body("block", mass=2.0)
    rail = np.column_stack([[1, 0, 0], [0, -1, 0], [0, 0, -1]]).astype(float)
    joint = Joint("rail", "prismatic", "world", "block", at(rot=rail), at(rot=rail))
    mech = mechanism([block], [joint], Drive("rail", speed=1.0), gravity=DOWN)
    _, found, _ = follow(mech, dyn.Setting(motor=False, time=0.4))
    t, z = found["time"][-1], found["q"][-1]
    assert math.isclose(z, G * t**2 / 2, rel_tol=2e-2)
    assert math.isclose(found["speed"][-1], G * t, rel_tol=1e-6)


def test_a_motor_brings_a_wheel_up_along_its_exponential():
    wheel = body("wheel", mass=1.0)
    inertia, stall, free = 0.002, 0.05, 20.0
    wheel.inertia = np.diag([inertia] * 3)
    joint = Joint("axle", "revolute", "world", "wheel")
    drive = Drive("axle", speed=free, effort=exact(stall, "N m"), no_load=exact(free, "rad/s"))
    mech = mechanism([wheel], [joint], drive)
    _, found, change = follow(mech, dyn.Setting(time=2.0, coast=False))
    tau = inertia * free / stall  # 0.8 s
    want = free * (1 - np.exp(-found["time"] / tau))
    np.testing.assert_allclose(found["speed"], want, rtol=0.01, atol=0.05)
    assert change < 0.02
    # The motor's work has gone into the spinning wheel.
    assert math.isclose(found["motor_work"][-1], found["kinetic"][-1], rel_tol=0.01)


def test_rotor_inertia_slows_the_run_up_and_is_not_passed_on():
    wheel = body("wheel", mass=1.0)
    wheel.inertia = np.diag([0.001] * 3)
    joint = Joint("axle", "revolute", "world", "wheel")
    drive = Drive("axle", speed=20.0, effort=exact(0.05, "N m"), no_load=exact(20.0, "rad/s"))
    mech = mechanism([wheel], [joint], drive)
    _, found, _ = follow(mech, dyn.Setting(time=1.0, coast=False, rotor=0.001))
    tau = 0.002 * 20.0 / 0.05
    assert math.isclose(
        found["speed"][-1], 20 * (1 - math.exp(-found["time"][-1] / tau)), rel_tol=0.01
    )
    # What reaches the wheel is what speeds the wheel up, half of the motor's torque.
    k = len(found["time"]) // 2
    motor = 0.05 * (1 - found["speed"][k] / 20.0)
    assert math.isclose(found["wrench"][k, 0, 5], motor / 2, rel_tol=0.02)


def test_a_load_too_great_holds_the_motor_at_rest():
    wheel = body("wheel", mass=1.0)
    wheel.inertia = np.diag([0.001] * 3)
    joint = Joint("axle", "revolute", "world", "wheel")
    drive = Drive("axle", speed=20.0, effort=exact(0.05, "N m"), no_load=exact(20.0, "rad/s"))
    brake = Load("brake", "wheel", exact(0.08, "N m"), kind="moment")
    mech = mechanism([wheel], [joint], drive, loads=[brake])
    _, found, _ = follow(mech, dyn.Setting(time=0.5, coast=False))
    assert np.abs(found["speed"]).max() < 1e-3


def arm_on_table():
    """A block held on a post, for a weight to land on."""
    block = body("deck", mass=0.001)
    joint = Joint("post", "revolute", "world", "deck")
    return mechanism([block], [joint], Drive("post", speed=1.0), gravity=DOWN)


def test_a_dropped_mass_on_a_spring():
    mass, k, height = 2.0, 4000.0, 0.4
    arrival = dyn.Arrival("deck", mass, k, height=height)
    mech = arm_on_table()
    machine, found, change = follow(mech, dyn.Setting("impact", arrival=arrival))
    squash = mass * G / k
    factor = 1 + math.sqrt(1 + 2 * height / squash)
    assert math.isclose(found["contact"].max(), factor * mass * G, rel_tol=0.01)
    assert change < 0.02
    still = dyn.standing(machine)
    assert math.isclose(np.linalg.norm(still[0, :3]), (mass + 0.001) * G, rel_tol=1e-6)
    peak = np.linalg.norm(found["wrench"][:, 0, :3], axis=1).max()
    assert math.isclose(peak, factor * mass * G + 0.001 * G, rel_tol=0.01)


def test_set_down_without_a_fall_is_twice_the_weight():
    arrival = dyn.Arrival("deck", 1.0, 1000.0)
    _, found, _ = follow(arm_on_table(), dyn.Setting("impact", arrival=arrival))
    assert math.isclose(found["contact"].max(), 2 * G, rel_tol=0.01)


def test_an_end_stop_takes_the_speed_of_a_wheel():
    wheel = body("wheel", mass=1.0)
    inertia, stiffness = 0.002, 5.0
    wheel.inertia = np.diag([inertia] * 3)
    joint = Joint("axle", "revolute", "world", "wheel")
    mech = mechanism([wheel], [joint], Drive("axle", speed=1.0))
    setting = dyn.Setting(
        motor=False, time=0.3, start_speed=4.0, stop=dyn.Stop("axle", 0.2, stiffness)
    )
    _, found, _ = follow(mech, setting)
    # All its energy of motion goes into the spring: k a^2 / 2 = I w^2 / 2.
    assert math.isclose(found["stop"].max(), 4.0 * math.sqrt(inertia * stiffness), rel_tol=0.01)


def test_friction_holds_until_it_is_overcome_and_then_takes_energy():
    wheel = body("wheel", mass=1.0)
    wheel.inertia = np.diag([0.001] * 3)
    joint = Joint("axle", "revolute", "world", "wheel")
    iface = pin("axle", 0.01)
    iface.dims["friction"] = exact(0.3)
    mech = mechanism([wheel], [joint], Drive("axle", speed=1.0), gravity=np.array([0, G, 0.0]))
    mech.interfaces = {"axle": iface}
    _, found, _ = follow(mech, dyn.Setting(motor=False, time=0.5, start_speed=5.0))
    # A loose pin: torque = r mu / sqrt(1 + mu^2) times the radial load.
    torque = 0.005 * 0.3 / math.sqrt(1.09) * G
    assert math.isclose(
        found["speed"][100], 5.0 - torque / 0.001 * found["time"][100], rel_tol=0.02
    )
    assert abs(found["speed"][-1]) < 1e-6
    assert math.isclose(found["lost"][-1], 0.5 * 0.001 * 25, rel_tol=0.02)


def test_at_constant_speed_it_agrees_with_the_present_solver():
    mech = slider_crank(mass=0.2, loads=[against("slider", F)])
    mech.bodies["slider"].inertia = np.eye(3) * 1e-5
    motion = solve(mech, Sampler(0), Library())
    machine, found, _ = follow(mech, dyn.Setting("speed"))
    q = np.mod(found["q"], 2 * math.pi)
    for joint in "ABC":
        i = machine.link.index[joint]
        got = np.linalg.norm(found["wrench"][:, i, :2], axis=1)
        want = np.linalg.norm(motion.reaction[joint][0, :, :2], axis=1)
        at_q = np.interp(np.mod(motion.drive, 2 * math.pi), q, got, period=2 * math.pi)
        # Away from the two dead points, where the load against the motion turns round.
        clear = np.abs(np.sin(motion.drive)) > 0.15
        np.testing.assert_allclose(at_q[clear], want[clear], rtol=0.03)


def test_the_app_gets_an_impact_with_its_factor_and_checks():
    folder = Path(__file__).parents[1] / "examples" / "slider_crank"
    files = {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir() if p.is_file()}
    asked = {"kind": "impact", "body": "ram", "mass": 2, "stiffness": 20, "height": 0.1}
    payload = {
        "files": files,
        "main": "main.asm.txt",
        "loadcase": loadcases.read(folder / "loadcase.toml"),
        "dynamics": asked,
    }
    found = service.handle("dynamics", payload)
    assert found["ok"], found
    # 1 + sqrt(1 + 2 h k / (m g)), with a damper of nothing.
    want = 1 + math.sqrt(1 + 2 * 0.1 * 20000 / (2 * G))
    assert math.isclose(found["impact"]["factor"], want, rel_tol=0.01)
    assert found["checks"] and found["notes"]
    refused = service.handle("dynamics", {**payload, "dynamics": {"kind": "impact"}})
    assert not refused["ok"] and "mass" in refused["error"]


def through_time(mech):
    """The same machine held to its speed and followed through time, at its last step."""
    machine = dyn.Machine(mech, Library(steel()), dyn.Setting("speed", time=0.05))
    found = dyn.run(machine, 0.005, 0.05)
    motion = dyn.motion_at(machine, found, np.array([len(found["time"]) - 1]))
    return machine, found, motion


@pytest.mark.parametrize("kind", ["flat", "chain", "spur", "helical"])
def test_every_shaft_carries_what_the_steady_solver_says(kind):
    """Belt tension, the separating force of teeth and the thrust of a helix. By hand, for
    the belt: two runs that keep 800 N between them, leaning at asin(0.1); a chain pulls
    with the 200 N it drives with; Shigley 13-9 for the helix, 23.3 lbf of thrust."""
    if kind in ("flat", "chain"):
        mech, steady, _ = belted(kind, tension=400.0 if kind == "flat" else None)
    else:
        mech, steady, _ = shigley(30.0 if kind == "helical" else 0.0)
    machine, found, motion = through_time(mech)
    for name in ("ja", "jb"):
        got = motion.reaction[name][0, 0]
        np.testing.assert_allclose(got, steady.reaction[name][0, 0], rtol=2e-3, atol=1e-3)
    force = motion.reaction["ja"][0, 0]
    if kind == "flat":
        assert np.linalg.norm(force[:2]) == pytest.approx(math.hypot(800 * 0.99499, 20), rel=2e-3)
    if kind == "chain":
        assert np.linalg.norm(force[:2]) == pytest.approx(200, rel=2e-3)
    if kind == "helical":
        assert abs(force[2]) == pytest.approx(23.3 * 4.4482216, rel=3e-3)
    # What the parts are pushed with is what the steady solver pushes them with.
    for part, acts in steady.applied.items():
        want = sum(a.force[0, 0] for a in acts)
        got = sum(a.force[0, 0] for a in motion.applied[part])
        np.testing.assert_allclose(got, want, rtol=2e-3, atol=1e-3)
    still = dyn.standing(machine)
    # At rest nothing drives, and only the belt's own tightness is left.
    assert np.linalg.norm(still[machine.link.index["ja"], :3]) == pytest.approx(
        800 * 0.99499 if kind == "flat" else 0, rel=2e-3, abs=1e-6
    )
