"""Clutches and gears, against the Willis equation on a Simpson set worked out by hand."""

import numpy as np
import pytest

from beachmark3d import loadcase as loadcases
from beachmark3d.api import InputError, assess
from beachmark3d.checks.clutch import capacity, peak_pressure
from beachmark3d.model import Body, Frame, Joint, Mechanism
from beachmark3d.sampling import Sampler

SUN, PLANET, RING = 30, 18, 66  # teeth, module 2 mm, both sets
K = RING / SUN
# Willis: (w_sun - w_carrier) = -K (w_ring - w_carrier), and by hand for each gear:
RATIOS = {"first": 2 + 1 / K, "second": 1 + 1 / K, "third": 1.0, "reverse": -K}
LOAD = 100.0  # N m on the output
# A load against the motion is eased near standstill, which at a steady speed takes off 0.005%.
FELT = LOAD / np.sqrt(1.0001)
# Torque on b of each engaged clutch over the load: the input torque is LOAD / ratio, what a
# brake holds follows from the case taking the rest, and in third the sun and the ring of
# one set share the input as their teeth do.
TORQUES = {
    "first": {"forward": 1 / RATIOS["first"], "low": 1 - 1 / RATIOS["first"]},
    "second": {"forward": 1 / RATIOS["second"], "band": 1 - 1 / RATIOS["second"]},
    "third": {"forward": K / (1 + K), "direct": 1 / (1 + K)},
    "reverse": {"direct": 1 / K, "low": 1 + 1 / K},
}


def simpson() -> Mechanism:
    at = Frame(np.array([0.048, 0.0, 0.0]))
    names = ("input", "sun", "ring", "output", "rear", "planet_f", "planet_r")
    mech = Mechanism("simpson", bodies={n: Body(n) for n in names})
    for name in ("planet_f", "planet_r"):
        mech.bodies[name].placement = at
    for name, child in (
        ("in", "input"),
        ("shell", "sun"),
        ("ringf", "ring"),
        ("out", "output"),
        ("rearc", "rear"),
    ):
        mech.joints[name] = Joint(name, "revolute", "world", child)
    mech.joints["pf"] = Joint("pf", "revolute", "output", "planet_f", at, Frame())
    mech.joints["pr"] = Joint("pr", "revolute", "rear", "planet_r", at, Frame())
    return mech


def case(gear: str, **more) -> dict:
    gears = {}
    for set_, pin, ring in (("front", "pf", "ringf"), ("rear", "pr", "out")):
        sizes = {"module": "2 mm", "pressure_angle": "20 deg", "face_width": "20 mm"}
        gears[f"{set_}_sun"] = sizes | {
            "joint_a": "shell",
            "joint_b": pin,
            "teeth_a": SUN,
            "teeth_b": PLANET,
        }
        gears[f"{set_}_ring"] = sizes | {
            "joint_a": pin,
            "joint_b": ring,
            "teeth_a": PLANET,
            "teeth_b": RING,
            "internal": True,
        }
    lining = {
        "surfaces": 8,
        "od": "116 mm",
        "id": "92 mm",
        "friction": 0.12,
        "force": "4 kN",
        "pressure_limit": "2 MPa",
    }
    ends = {
        "forward": ("input", "ring"),
        "direct": ("input", "sun"),
        "low": ("world", "rear"),
        "band": ("world", "sun"),
    }
    return {
        "drive": {"joint": "in", "speed": "1000 rpm", "gear": gear},
        "output": {"joint": "out"},
        "duty": {"life": "100 h"},
        "load": [{"body": "output", "moment": f"{LOAD} N*m", "direction": "against_motion"}],
        "gear": gears,
        "clutch": {n: lining | {"a": a, "b": b} for n, (a, b) in ends.items()},
        "shift": {
            "first": ["forward", "low"],
            "second": ["forward", "band"],
            "third": ["forward", "direct"],
            "reverse": ["direct", "low"],
        },
        **more,
    }


def run(data: dict):
    return assess(simpson(), data, Sampler(0), 24, compare=False)


@pytest.mark.parametrize("gear", RATIOS)
def test_each_gear_against_willis(gear):
    ctx, modes, _ = run(case(gear))
    motion = ctx.motion
    into, out = motion.spin["in"], motion.spin["out"]
    assert into / out == pytest.approx(np.full(len(out), RATIOS[gear]), rel=1e-9)
    # Without friction the power in is the power out.
    effort = np.abs(motion.effort[0])
    assert effort * np.abs(into) == pytest.approx(FELT * np.abs(out), rel=1e-9)
    for name, share in TORQUES[gear].items():
        torque = np.abs(motion.reaction[name][0, :, 5])
        assert torque == pytest.approx(np.full(len(torque), share * FELT), rel=1e-9)
    assert set(motion.reaction) & {"forward", "direct", "low", "band"} == set(TORQUES[gear])
    assert any("free and carry no torque" in note for note in motion.notes)


def test_capacity_and_pressure_by_hand():
    # 8 faces, mu 0.12, 4 kN, 116 and 92 mm: 8 * 0.12 * 4000 * 0.208 / 4 = 199.68 N m,
    # and 8000 / (pi * 0.092 * 0.024) = 1.1533 MPa.
    assert capacity(8, 0.12, 4000, 0.116, 0.092) == pytest.approx(199.68)
    assert peak_pressure(4000, 0.116, 0.092) == pytest.approx(1.15331e6, rel=1e-4)
    modes = {m.id: m for m in run(case("reverse"))[1]}
    assert modes["low.slip"].reserve[0] == pytest.approx(199.68 / (FELT * (1 + 1 / K)), 1e-9)
    assert modes["low.pressure"].reserve[0] == pytest.approx(2 / 1.15331, rel=1e-4)


def test_one_way_holds_one_way_only():
    data = case("first")
    data["clutch"]["low"] = {
        "type": "one_way",
        "a": "world",
        "b": "rear",
        "stops": "against_input",
        "rating": "50 N*m",
    }
    modes = {m.id: m for m in run(data)[1]}
    assert modes["low.overload"].reserve[0] == pytest.approx(50 / TORQUES["first"]["low"] / FELT)
    data["clutch"]["low"]["stops"] = "with_input"
    modes = {m.id: m for m in run(data)[1]}
    assert modes["low.freewheels"].reserve[0] == 0


def test_gears_that_cannot_work_are_named():
    locked = case("first")
    locked["shift"]["first"] = ["forward", "low", "band"]
    with pytest.raises(InputError, match="engages too much"):
        run(locked)
    loose = case("first")
    loose["shift"]["first"] = ["low"]
    with pytest.raises(InputError, match="nothing drives the output"):
        run(loose)
    loose["shift"]["first"] = []
    with pytest.raises(InputError, match="nothing is engaged"):
        run(loose)


def test_a_saved_setup_reads_back():
    data = case("second")
    data["load"][0]["gear"] = ["first", "second"]
    assert loadcases.tomllib.loads(loadcases.to_toml(data)) == data


def test_a_one_way_left_out_of_a_gear_still_holds_its_way():
    # Second gear turns the rear carrier with the input (at 0.47 of its speed), and first
    # gear is where it would be held. A one-way clutch is there in every gear.
    data = case("second")
    data["clutch"]["roller"] = {"type": "one_way", "a": "world", "b": "rear", "rating": "50 N*m"}
    data["clutch"]["roller"]["stops"] = "with_input"
    with pytest.raises(InputError, match="cannot run.*one-way clutch roller"):
        run(data)
    data["clutch"]["roller"]["stops"] = "against_input"  # it overruns here
    assert run(data)[1]
    data["drive"] = {
        "joint": "in",
        "sweep": ["0 deg", "90 deg"],
        "stroke_time": "1 s",
        "gear": "second",
    }
    with pytest.raises(InputError, match="one-way clutch roller"):
        run(data)
