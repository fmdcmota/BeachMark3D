import math
from pathlib import Path

import numpy as np
import pytest

from beachmark3d import loadcase as loadcases
from beachmark3d import play
from beachmark3d.api import InputError, read_design
from beachmark3d.model import Body, Frame, Joint, Mechanism

PRESS = Path(__file__).parents[1] / "src/beachmark3d/web/samples/slider_crank"


def look(joint, hours=0):
    data = loadcases.read(PRESS / "loadcase.toml")
    data["joint"][joint] |= {"clearance": "0.5 mm", "print_loss": "0 mm"}
    mech = read_design(PRESS / "main.asm.txt", False)
    return play.look(mech, data, hours, folder=PRESS)


@pytest.mark.parametrize("joint", ["wrist_pin", "crank_pin", "main_bearing"])
def test_one_loose_pin_of_a_slider_crank(joint):
    """The rod's end cannot leave the guide's line, so a gap c gives the ram at most c / cos(f),
    where sin(f) = r sin(a) / l. It is most at a = 90 degrees."""
    out = look(joint)
    assert out["new"] == pytest.approx(0.5 / math.cos(math.asin(15 / 60)), rel=0.002)
    assert out["unit"] == "mm"
    assert "crank_pin" not in out["unknown"] or joint != "crank_pin"
    assert out["sentence"].startswith("After no running there is at least")


def test_wear_adds_its_depth_and_grows_with_the_hours():
    one, two = look("crank_pin", 100), look("crank_pin", 200)
    worn = [next(r for r in o["rows"] if r["joint"] == "crank_pin")["worn"] for o in (one, two)]
    assert worn[0] > 0
    assert worn[1] == pytest.approx(2 * worn[0])
    row = next(r for r in one["rows"] if r["joint"] == "crank_pin")
    assert row["gives"] == pytest.approx((0.5 + worn[0]) * out_factor(one), rel=0.01)


def out_factor(found):
    """1 / cos(f) at the loosest moment."""
    angle = 2 * math.pi * found["most_at"]
    return 1 / math.sqrt(1 - (15 / 60 * math.sin(angle)) ** 2)


def test_with_no_clearance_anywhere_it_asks():
    mech = read_design(PRESS / "main.asm.txt", False)
    with pytest.raises(InputError, match="clearance"):
        play.look(mech, loadcases.read(PRESS / "loadcase.toml"), 0, folder=PRESS)


def carriage(height):
    """Carriage a slides along x and carries a pin `height` above its rail; a level rod pushes b,
    which slides along x at that height."""
    rod = 0.2
    x_axis = np.array([[0, 0, 1.0], [1, 0, 0], [0, 1, 0]])  # a joint's z along world x
    mech = Mechanism("tip")
    for name, at in (("a", (0, 0, 0)), ("rod", (0, height, 0)), ("b", (rod, height, 0))):
        place = Frame(np.array(at, float))
        mech.bodies[name] = Body(name, placement=place, com=np.zeros(3), inertia=np.zeros((3, 3)))
    frame = Frame(rot=x_axis)
    pin = Frame(np.array([0, height, 0.0]))
    end = Frame(np.array([rod, 0, 0.0]))
    mech.joints["slide_a"] = Joint("slide_a", "prismatic", "world", "a", frame, frame)
    mech.joints["p1"] = Joint("p1", "revolute", "a", "rod", pin, Frame())
    mech.joints["p2"] = Joint("p2", "revolute", "rod", "b", end, Frame())
    far = Frame(np.array([rod, height, 0.0]), x_axis)
    mech.joints["slide_b"] = Joint("slide_b", "prismatic", "world", "b", far, frame, closure=True)
    return mech


@pytest.mark.parametrize("height, length, gap", [(100, 20, 0.2), (60, 30, 0.3)])
def test_a_slide_tips_both_ways(height, length, gap):
    """A carriage in a guide of length L with clearance c tips c/L each way, so a point h above
    the guide moves 2 c h / L from side to side."""
    runner = {"type": "slider", "width": "10 mm", "length": f"{length} mm", "runner": "PLA"}
    runner |= {"rail": "hardened steel", "clearance": f"{gap} mm", "print_loss": "0 mm"}
    data = {
        "drive": {"joint": "slide_a", "sweep": ["0 mm", "20 mm"], "stroke_time": "1 s"},
        "output": {"joint": "slide_b"},
        "duty": {"life": "1 h"},
        "load": [{"body": "b", "force": "10 N", "direction": "against_motion"}],
        "joint": {"slide_a": runner},
    }
    out = play.look(carriage(height / 1000), data, 0)
    assert out["new"] == pytest.approx(2 * gap * height / length, rel=0.002)


def test_wear_counts_where_the_clearance_is_not_known():
    out = look("main_bearing", 200)
    row = next(r for r in out["rows"] if r["joint"] == "crank_pin")
    assert "crank_pin" in out["unknown"]
    assert row["play"] is None
    assert row["worn"] > 0 and row["gives"] > 0


def test_no_number_is_said_twice():
    said = look("crank_pin", 0)["sentence"]
    assert said.count(" 0.52 mm") == 1, said
