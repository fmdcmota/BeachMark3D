"""The motor checks against numbers worked out by hand: one arm on a pivot along z."""

from __future__ import annotations

import math

import numpy as np
import pytest
from fakes import Library, exact

from beachmark3d import loadcase, names, trial, works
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
    assert list(modes) == ["drive.stall", "drive.start"]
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
    assert heat.reserve[0] == pytest.approx(0.25 * 0.06 / running, rel=1e-3)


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
    assert heat.reserve[0] == pytest.approx(0.25 * 2.0, rel=1e-3)
    assert heat.fixes[0].to == 6.0  # 1.5 * 1.0 / 0.25 N m
    assert heat.title == "motor overheats"
    # Heat goes with torque squared: the limit is reached at -300 s ln(1 - 0.5^2), 86 s.
    assert heat.cycles[0] * 200 == pytest.approx(-300 * math.log(1 - 0.5**2), rel=1e-3)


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


def carriage(length, *, at=True, friction=0.4, **drive):
    """A carriage on a runner of `length` m, pushed 40 mm beside it against 10 N along it."""
    push = np.array([0.04, 0.0, 0.0]) if at else None
    dims = {"length": exact(length, "m"), "friction": exact(friction)}
    return Mechanism(
        "carriage",
        bodies={"carriage": Body("carriage", placement=Frame(np.zeros(3), np.eye(3)))},
        joints={"rail": Joint("rail", "prismatic", "world", "carriage")},
        interfaces={"rail": Interface("rail", "slider", dims)},
        drive=Drive(
            "rail",
            mode="sweep",
            start=0.02,
            stop=0.12,
            stroke_time=5.0,
            at=push,
            effort=exact(60, "N"),
            **drive,
        ),
        loads=[
            Load(
                "shelf",
                "carriage",
                exact(10, "N"),
                direction="with_world",
                vector=np.array([0.0, 0.0, -1.0]),
            )
        ],
        duty=Duty(exact(36000, "h"), exact(295.15, "degC")),
        gravity=np.array([0.0, 0.0, -10.0]),
    )


def test_a_push_beside_the_rail_locks_it():
    # 2 mu a / L = 2 x 0.4 x 40 / 20 = 1.6: it locks at mu 0.25, 0.625 of the 0.4 taken.
    modes, _ = checked(carriage(0.02))
    jam = modes["drive.jam"]
    assert (jam.kind, jam.guessed) == ("works", False)
    assert jam.reserve[0] == pytest.approx(0.625, rel=0.01)
    assert jam.say == "friction locks it at 20 mm"
    assert jam.at == (pytest.approx(0.02, abs=1e-3), "mm", "rail")
    assert figure(jam, "largest offset of the push") == pytest.approx(0.025)
    (fix,) = jam.fixes
    assert (fix.parameter, fix.now, fix.to) == ("rail.length", 20, 48)
    assert "push within 17 mm of the rail" in fix.why


def test_the_longer_runner_needs_three_times_the_load():
    # At 48 mm, F = 10 / (1 - 32 / 48) = 30 N on the way up.
    modes, _ = checked(carriage(0.048))
    assert figure(modes["drive.stall"], "peak demand") == pytest.approx(30, rel=0.01)
    # It now locks at mu 0.6, 1.5 times that taken: just within what is looked for.
    assert modes["drive.jam"].reserve[0] == pytest.approx(1.5, rel=0.01)


def test_a_slide_that_nearly_locks():
    # L = 36 mm: 2 mu a / L = 0.889, F = 90 N, and it locks at mu 0.45, 1.125 times 0.4.
    modes, _ = checked(carriage(0.036))
    jam = modes["drive.jam"]
    assert figure(modes["drive.stall"], "peak demand") == pytest.approx(90, rel=0.01)
    assert jam.reserve[0] == pytest.approx(1.125, rel=0.015)
    assert jam.say == "12% more friction would lock it"


def test_on_the_axis_there_is_nothing_to_lock():
    modes, _ = checked(carriage(0.02, at=False))
    assert "drive.jam" not in modes
    assert figure(modes["drive.stall"], "peak demand") == pytest.approx(10, rel=1e-3)


def judged(mech):
    library, sampler = Library(), Sampler(200)
    ctx = Context(mech, solve(mech, sampler, library), sampler, library)
    return works.judge(ctx, *run_checks(ctx))


def test_a_slide_pushed_nobody_knows_where_cannot_be_passed():
    verdict = judged(carriage(0.02, at=False))
    assert verdict.state == "unknown"
    assert verdict.verdict.startswith(
        "Can't say whether it works: where the motor pushes carriage is not given, and more "
        "than 25 mm beside rail it locks."
    )


def test_pushed_beside_its_rail_the_carriage_does_not_move():
    verdict = judged(carriage(0.02))
    assert verdict.state == "no"
    assert "friction locks it at 20 mm" in verdict.verdict


def test_a_push_that_would_lock_only_far_outside_the_part_is_no_gap():
    # L / (2 mu) is ten lengths or more at a friction of 0.05 or less.
    _, missed = checked(carriage(0.02, at=False, friction=0.04))
    assert not [m for m in missed if m.needs == ("[drive] at",)]


def test_the_push_acts_where_it_is_given():
    motion = solve(carriage(0.048), Sampler(0), Library())
    force, back = (a for a in motion.applied["carriage"] if a.name == "drive")
    assert force.point[0][0] == pytest.approx(0.04)
    assert back.point[0][0] == pytest.approx(0.0)
    np.testing.assert_allclose(force.force, -back.force)


@pytest.mark.parametrize(
    ("factor", "start", "guessed"),
    [(exact(1.3), 0.18 / 0.5265, False), (Drive("A").static, 0.18 / 0.50625, True)],
)
def test_a_servo_that_cannot_start_a_table(factor, start, guessed):
    # 60 N on the end of a 30 mm post: 60 x 0.015 x 0.45 = 0.405 N m, all of it friction.
    drive = swing(90, 1.0, static=factor, **motor(0.18))
    modes, _ = checked(post(drive, 0.03, along=60))
    assert modes["drive.start"].reserve[0] == pytest.approx(start, rel=0.01)
    assert modes["drive.start"].guessed is guessed
    assert modes["drive.stall"].reserve[0] == pytest.approx(0.444, rel=0.01)
    first = modes["drive.start"].fixes[0]
    assert first.parameter == "A.friction"
    assert first.why.startswith("friction at A takes 100% of the torque: try a ball or thrust")
    assert figure(modes["drive.stall"], "from friction at A") == pytest.approx(0.405, rel=0.01)


def test_a_flap_that_runs_but_barely_starts():
    # 40 N across a 20 mm axle: 0.4 mu / sqrt(1 + mu^2) N m, mu 0.45 moving and 0.585 at rest.
    drive = swing(60, 2.0, static=exact(1.3), **motor(0.18))
    modes, _ = checked(post(drive, 0.02, across=40))
    assert modes["drive.start"].reserve[0] == pytest.approx(0.891, rel=0.01)
    assert modes["drive.stall"].reserve[0] == pytest.approx(1.097, rel=0.01)


def post(drive, d, *, along=0, across=0):
    """A part on a plain pin along z, with a force along the pin and one across it."""
    mech = rig(drive)
    mech.interfaces = {
        "A": Interface(
            "A",
            "plain_pin",
            {"d": exact(d, "m"), "length": exact(0.02, "m"), "friction": exact(0.45)},
        )
    }
    mech.loads = [
        Load(
            "weight",
            "arm",
            exact(float(np.hypot(along, across)), "N"),
            direction="with_world",
            vector=np.array([0.0, -across, -along]) / np.hypot(along, across),
        )
    ]
    return mech


def test_the_parts_of_the_effort_add_up_to_it():
    modes, _ = checked(rig(swing(90, 0.2, **motor(2.0)), mass=1.0, out=0.1, moment=0.5, pivot=True))
    stall = modes["drive.stall"]
    parts = {k: v for k, (v, _) in stall.figures.items() if k.startswith("from ")}
    assert set(parts) == {"from weight", "from inertia", "from load drag", "from friction at A"}
    assert sum(parts.values()) == pytest.approx(figure(stall, "peak demand"), rel=2e-3)


def test_a_loaded_joint_without_friction_cannot_be_judged():
    mech = carriage(0.048)
    mech.interfaces = {}
    _, missed = checked(mech)
    gap = next(m for m in missed if m.title == "friction locks the mechanism")
    assert gap.works
    assert gap.needs == ("[joint.rail] with its type and sizes",)


def test_the_shaft_of_the_motor_needs_no_entry():
    modes, missed = checked(rig(swing(90, 1.0, **motor(2.0)), mass=1.0, out=0.1))
    assert not [m for m in missed if m.title == "friction locks the mechanism"]
    assert "motor's own bearing" in modes["drive.stall"].limits[-1]


def test_a_drive_that_turns_on_and_on_may_have_stopped_anywhere():
    # 1 kg at 0.1 m takes cos(angle) N m: nothing straight up, 1 N m level. The design stands
    # straight up here, and the steps are 5 deg apart.
    mech = rig(Drive("A", speed=1.0, static=exact(1.3), **motor(2.0)), mass=1.0, out=0.1)
    mech.gravity = np.array([-10.0, 0.0, 0.0])
    start = checked(mech)[0]["drive.start"]
    assert start.reserve[0] == pytest.approx(2.0, rel=2e-3)
    assert start.guessed
    position, unit, joint = start.at
    assert (unit, joint) == ("deg", "A")
    assert abs(math.sin(position)) == pytest.approx(1.0, abs=2e-3)


def test_only_a_sliding_drive_pushes_somewhere():
    table = {"joint": "A", "speed": "1 rpm", "at": [0, 0, 0]}
    with pytest.raises(loadcase.LoadCaseError, match="only a sliding drive"):
        loadcase.drive_from(rig(Drive("A")), table)


def test_the_load_case_reads_where_a_slide_is_pushed():
    table = {"joint": "rail", "sweep": ["0 mm", "10 mm"], "stroke_time": "1 s"}
    drive = loadcase.drive_from(carriage(0.02), table | {"at": ["40 mm", "0 mm", "0 mm"]})
    np.testing.assert_allclose(drive.at, [0.04, 0, 0])
    assert loadcase.drive_from(carriage(0.02), table).at is None


def test_a_motor_with_no_speed_has_its_speed_and_heat_listed_as_not_checked():
    mech = rig(swing(90, 0.02, **motor(20.0)), moment=0.5)
    _, missed = checked(mech)
    gaps = {g.title: g for g in missed if g.cond}
    assert set(gaps) == {"whether the motor is fast enough", "whether it overheats"}
    assert all(g.works and g.minor for g in gaps.values())
    verdict = found_of(mech).verdict
    assert verdict.startswith(
        "It works, by this estimate, if the motor is fast enough and does not overheat, "
        "which was not checked"
    )


def test_an_actuator_with_no_stroke_is_not_known_to_reach():
    drive = Drive("A", mode="sweep", stop=0.016, stroke_time=0.5, **motor(100.0))
    mech = rig(drive)
    mech.joints["A"] = Joint("A", "prismatic", "world", "arm")
    _, missed = checked(mech)
    titles = [g.title for g in missed if g.cond]
    assert titles == [
        "how far it reaches",
        "whether the motor is fast enough",
        "whether it overheats",
    ]


def found_of(mech):
    library, sampler = Library(), Sampler(0)
    ctx = Context(mech, solve(mech, sampler, library), sampler, library)
    return works.judge(ctx, *run_checks(ctx))


def test_a_motor_that_can_start_nowhere_will_not_move():
    # A 1 kg weight on the pivot takes 0.0707 N m to start with friction at rest twice that
    # in motion, at every angle, and the motor has 0.06.
    drive = Drive("A", speed=1.0, static=exact(2.0), **motor(0.06, 1000))
    mech = rig(drive, mass=1.0, pivot=True)
    modes, _ = checked(mech)
    assert not modes["drive.start"].guessed
    assert found_of(mech).verdict.startswith("It won't move: the motor has 0.06 of the 0.0707")
