"""The motor checks against numbers worked out by hand: one arm on a pivot along z."""

from __future__ import annotations

import math

import numpy as np
import pytest
from fakes import Library, exact

from beachmark3d import loadcase, names, trial
from beachmark3d.checks.base import Context
from beachmark3d.checks.run import run_checks
from beachmark3d.model import Body, Drive, Duty, Frame, Interface, Joint, Load, Mechanism, Origin
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

RPM = math.pi / 30
DEG = math.pi / 180


def rig(drive, *, moment=None, out=0.0, mass=None, pivot=False):
    """An arm with `mass` kg `out` metres along x. Weight acts along -y, with g = 10 m/s2."""
    arm = Body(
        "arm",
        mass=None if mass is None else exact(mass, "kg"),
        com=np.array([out, 0.0, 0.0]),
        inertia=np.zeros((3, 3)),
        placement=Frame(np.zeros(3), np.eye(3)),
    )
    loads = [Load("drag", "arm", exact(moment, "N*m"), kind="moment")] if moment else []
    pin = {"d": exact(0.02, "m"), "length": exact(0.01, "m"), "friction": exact(0.5)}
    return Mechanism(
        "rig",
        bodies={"arm": arm},
        joints={"A": Joint("A", "revolute", "world", "arm")},
        interfaces={"A": Interface("A", "plain_pin", pin)} if pivot else {},
        drive=drive,
        loads=loads,
        duty=Duty(exact(3600, "h"), exact(295.15, "degC")),
        gravity=np.array([0.0, -10.0, 0.0]),
    )


def motor(torque, rpm=None, **more):
    if rpm:
        more["no_load"] = exact(rpm * RPM, "rpm")
    return dict(effort=exact(torque, "N*m"), **more)


def swing(degrees, seconds, **drive):
    return Drive("A", mode="sweep", stop=degrees * DEG, stroke_time=seconds, **drive)


def checked(mech):
    library, sampler = Library(), Sampler(0)
    motion = solve(mech, sampler, library)
    modes, missed = run_checks(Context(mech, motion, sampler, library))
    return {m.id: m for m in modes if m.where == "drive"}, missed


def figure(mode, name):
    return mode.figures[name][0]


def test_torque_falls_in_a_straight_line_with_speed():
    # At 30 rpm of 60 the motor has half of its 2 N m left, against 0.5 N m of drag.
    modes, _ = checked(rig(Drive("A", speed=30 * RPM, **motor(2.0, 60)), moment=0.5))
    stall = modes["drive.stall"]
    assert stall.reserve[0] == pytest.approx(2.0, rel=1e-3)
    assert figure(stall, "available there") == pytest.approx(1.0)
    assert figure(stall, "speed there") == pytest.approx(30 * RPM)
    assert modes["drive.speed"].reserve[0] == pytest.approx(2.0, rel=1e-3)


def test_without_a_speed_the_report_says_it_flatters():
    modes, _ = checked(rig(Drive("A", speed=30 * RPM, **motor(2.0)), moment=0.5))
    assert list(modes) == ["drive.stall"]
    assert modes["drive.stall"].reserve[0] == pytest.approx(4.0, rel=1e-3)
    assert "flatters" in modes["drive.stall"].limits[0]


def test_a_motion_faster_than_the_motor_is_its_own_failure():
    # 180 deg in 1 s with a cosine profile peaks at pi/2 * pi rad/s, 47.1 rpm.
    modes, _ = checked(rig(swing(180, 1.0, **motor(2.0, 30)), moment=0.5))
    slow = modes["drive.speed"]
    peak = math.pi**2 / 2
    assert slow.reserve[0] == pytest.approx(30 * RPM / peak)
    at = math.asin(30 * RPM / peak)
    assert figure(slow, "into the cycle") == pytest.approx(at / (2 * math.pi))
    assert figure(slow, "at position") == pytest.approx(math.pi / 2 * (1 - math.cos(at)))
    assert names.of_failure(slow.where, slow.title, slow.id) == "Motor too slow to follow"
    faster, slower = slow.fixes
    assert (faster.parameter, faster.to) == ("drive.motor_speed", 71)  # 1.5 * 47.1
    assert slower.parameter == "drive.stroke_time"
    assert slower.to == 2.4  # 1.5 * 47.1 / 30 = 2.36 times as long


def test_the_stall_is_found_where_the_speed_leaves_least_torque():
    # 2 N m * (1 - 47.1 / 60) = 0.429 N m at the middle of the sweep, against 0.5.
    modes, _ = checked(rig(swing(180, 1.0, **motor(2.0, 60)), moment=0.5))
    stall = modes["drive.stall"]
    assert stall.reserve[0] == pytest.approx(0.429 / 0.5, rel=0.01)
    assert figure(stall, "at position") == pytest.approx(math.pi / 2, rel=0.1)
    slower = next(f for f in stall.fixes if f.parameter == "drive.stroke_time")
    # Slow enough that 2 (1 - w / w0) is 1.5 times 0.5: w = 0.625 w0, 1.26 s for a stroke.
    assert slower.to == 1.3
    changed = trial._changed(rig(swing(180, 1.0, **motor(2.0, 60))), "drive.stroke_time", "s", 1.3)
    assert changed.drive.stroke_time == 1.3


@pytest.mark.parametrize(("travel", "reserve"), [(120, 2 / 3), (200, 10 / 9)])
def test_a_sweep_beyond_the_travel(travel, reserve):
    modes, _ = checked(rig(swing(180, 1.0, travel=travel * DEG)))
    mode = modes["drive.travel"]
    assert mode.reserve[0] == pytest.approx(reserve)
    if reserve < 1:
        assert figure(mode, "at position") == pytest.approx(travel * DEG)
        # 1 - cos(2 pi f) = 2 * 120 / 180
        assert figure(mode, "into the cycle") == pytest.approx(math.acos(-1 / 3) / (2 * math.pi))


def test_a_drive_that_turns_on_and_on_is_beyond_any_travel():
    modes, _ = checked(rig(Drive("A", speed=1.0, travel=math.pi, servo=True)))
    assert modes["drive.travel"].reserve[0] == 0


def test_a_servo_without_travel_is_not_passed_in_silence():
    _, missed = checked(rig(swing(90, 1.0, servo=True, **motor(1.0))))
    gap = next(m for m in missed if m.needs == ("drive.motor_travel",))
    assert "assumed" in gap.reason


def test_friction_at_rest():
    # A 1 kg weight on the pivot: 10 N on a 20 mm pin. Friction torque is
    # r mu / sqrt(1 + mu^2) N: 0.04472 N m in motion, 0.05300 with mu 1.25 times as large.
    drive = Drive("A", speed=1.0, **motor(0.06, 1000))
    modes, _ = checked(rig(drive, mass=1.0, pivot=True))
    running = 0.1 * 0.5 / math.sqrt(1.25)
    rest = 0.1 * 0.625 / math.sqrt(1 + 0.625**2)
    start = modes["drive.start"]
    assert figure(start, "demand to start") == pytest.approx(rest, rel=1e-3)
    assert start.reserve[0] == pytest.approx(0.06 / rest, rel=1e-3)
    assert start.title == "motor cannot start it"
    # 1000 rpm leaves 0.06 (1 - 1/104.7) N m while turning.
    left = 0.06 * (1 - 1 / (1000 * RPM))
    assert modes["drive.stall"].reserve[0] == pytest.approx(left / running, rel=1e-3)
    # All the work of this motor goes into friction at A.
    fix = next(f for f in start.fixes if f.parameter == "A.friction")
    assert "friction at A takes 100%" in fix.why
    heat = modes["drive.heat"]
    assert heat.reserve[0] == pytest.approx(0.35 * 0.06 / running, rel=1e-3)


def test_a_typed_start_factor_checks_a_motor_without_a_speed():
    typed = exact(2.0)
    drive = Drive("A", speed=1.0, static=typed, **motor(0.06))
    modes, _ = checked(rig(drive, mass=1.0, pivot=True))
    assert figure(modes["drive.start"], "demand to start") == pytest.approx(
        0.1 / math.sqrt(2), rel=1e-3
    )
    assert "drive.heat" not in modes


def test_holding_an_arm_out_overheats_the_motor():
    # 1 kg at 0.1 m: the torque is cos(angle) N m. It is 1 N m to hold at 0 deg, and its mean
    # over a slow cycle is cos(45 deg) J0(45 deg) = 0.6022 N m.
    modes, _ = checked(rig(swing(90, 100.0, **motor(2.0, 60)), mass=1.0, out=0.1))
    heat = modes["drive.heat"]
    assert figure(heat, "mean demand") == pytest.approx(0.6022, rel=1e-3)
    assert figure(heat, "holding at an end") == pytest.approx(1.0, rel=1e-3)
    assert figure(heat, "held at") == 0
    assert heat.reserve[0] == pytest.approx(0.35 * 2.0, rel=1e-3)
    assert heat.fixes[0].to == 4.3  # 1.5 * 1.0 / 0.35 = 4.29 N m
    assert heat.title == "motor overheats"
    # Heat goes with torque squared: the limit is reached at -300 s ln(1 - 0.7^2), 202 s.
    assert heat.cycles[0] * 200 == pytest.approx(-300 * math.log(1 - 0.7**2), rel=1e-3)


def test_the_load_case_reads_a_servo():
    table = {
        "joint": "A",
        "sweep": ["0 deg", "90 deg"],
        "stroke_time": "1 s",
        "motor_torque": "15 kg*cm",
        "motor_speed": "0.16 s/60 deg",
        "motor_travel": "180 deg",
        "continuous_share": "0.3",
    }
    drive = loadcase.drive_from(rig(Drive("A")), table)
    assert drive.effort.nominal == pytest.approx(15 * 9.80665 / 100)
    assert drive.no_load.nominal == pytest.approx(62.5 * RPM)
    assert drive.travel == pytest.approx(math.pi)
    assert drive.servo
    assert (drive.share.nominal, drive.share.origin) == (0.3, Origin.USER)
    assert drive.static.assumed


@pytest.mark.parametrize(
    ("key", "value"), [("static_friction", "0.9"), ("continuous_share", "1.5")]
)
def test_factors_out_of_range_are_refused(key, value):
    table = {"joint": "A", "speed": "1 rpm", key: value}
    with pytest.raises(loadcase.LoadCaseError, match=key):
        loadcase.drive_from(rig(Drive("A")), table)
