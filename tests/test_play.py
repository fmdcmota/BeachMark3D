import math
from pathlib import Path

import pytest

from beachmark3d import loadcase as loadcases
from beachmark3d import play
from beachmark3d.api import InputError, read_design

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
        play.look(mech, loadcases.read(PRESS / "loadcase.toml"), folder=PRESS)
