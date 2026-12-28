from pathlib import Path

import pytest

from beachmark3d import broke
from beachmark3d import loadcase as loadcases
from beachmark3d.api import read_design

PRESS = Path(__file__).parents[1] / "src/beachmark3d/web/samples/slider_crank"


def press():
    data = loadcases.read(PRESS / "loadcase.toml")
    data["drive"]["motor_torque"] = "0.8 N*m"
    return data


def ask(where, how, low, high=None):
    mech = read_design(PRESS / "main.asm.txt", False)
    return broke.ask(mech, press(), where, how, low, high, folder=PRESS)


@pytest.fixture(scope="module")
def pin():
    return ask("crank_pin", "worn", 40)


def test_a_worn_crank_pin_was_seen_coming(pin):
    assert pin["mode"] == "crank_pin.bush_wear"
    assert pin["within"] == pytest.approx(162, rel=0.02)
    assert pin["before"] == pytest.approx(211, rel=0.02)


def test_wear_goes_straight_with_its_rate_and_the_search_agrees(pin):
    rate = next(r for r in pin["rows"] if r["key"].endswith("wear_rate"))
    assert rate["factor"] == pytest.approx(pin["take"]["times"], rel=0.01)


def test_taking_the_rate_over_gives_that_life(pin):
    data = press()
    table, where, what = pin["take"]["path"]
    data[table][where][what] = pin["take"]["value"]
    mech = read_design(PRESS / "main.asm.txt", False)
    out = broke.ask(mech, data, "crank_pin", "worn", 40, folder=PRESS)
    assert out["take"]["times"] == pytest.approx(1, rel=0.01)


def test_a_cracked_rod_is_not_explained_by_anything_the_test_knows():
    out = ask("rod", "cracked", 336)
    assert out["mode"] == "rod.fatigue"
    assert (out["within"], out["before"]) == (0, 0)
    force = next(r for r in out["rows"] if r["key"].startswith("load."))
    assert force["factor"] == pytest.approx(15.48, rel=0.02)
    text = out["answer"] + str(out["rows"]) + str(out["unlooked"])
    assert "because" not in text.lower() and "cause" not in text.lower()
    assert out["take"] is None


def test_a_failure_that_is_not_checked_says_so():
    out = ask("rod", "loose", 10, 20)
    assert out["mode"] is None
    assert "does not look at this" in out["answer"]
