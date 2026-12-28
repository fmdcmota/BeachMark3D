import math
from pathlib import Path

import numpy as np
import pytest

from beachmark3d import loadcase as loadcases
from beachmark3d.api import InputError, assess, read_design
from beachmark3d.checks import jam
from beachmark3d.sampling import Sampler

PRESS = Path(__file__).parents[1] / "src/beachmark3d/web/samples/slider_crank"


def press(torque="0.8 N*m"):
    data = loadcases.read(PRESS / "loadcase.toml")
    data["drive"]["motor_torque"] = torque
    return data


def mech():
    return read_design(PRESS / "main.asm.txt", False)


def look(data):
    return jam.look(mech(), data, folder=PRESS)


@pytest.fixture(scope="module")
def found():
    return look(press())


def test_the_press_at_its_hardest_and_easiest(found):
    assert found["typical_least"] == pytest.approx(39.2, rel=0.02)
    # Well oiled, near the start of the stroke, it pushes far harder.
    assert found["friction"] == "low"
    assert found["force"][0] == pytest.approx(483.5, rel=0.02)
    assert any(found["capped"])
    assert max(found["force"]) == pytest.approx(20 * 30)
    assert "20 times the given load" in found["sentence"]
    assert all(row["id"] != "crank_pin.bush_wear" for row in found["rows"])


def test_that_force_asks_the_whole_torque_of_the_motor(found):
    data = press()
    data["load"][0]["force"] = f"{found['typical_least']:.4f} N"
    ctx, _, _ = assess(mech(), data, Sampler(0), 72, folder=PRESS, compare=False)
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.8, rel=0.005)


def test_without_friction_it_is_the_textbook_force_of_a_slider_crank():
    """F = T / (r sin a (1 + r cos a / sqrt(l^2 - r^2 sin^2 a))), no weights."""
    data = press()
    del data["joint"]
    data["gravity"] = False
    out = jam.look(mech(), data, folder=PRESS)
    r, length = 0.015, 0.060
    checked = 0
    for q, force, capped in zip(out["drive"], out["force"], out["capped"], strict=True):
        s, c = math.sin(q), math.cos(q)
        arm = abs(r * s * (1 + r * c / math.sqrt(length**2 - (r * s) ** 2)))
        if not capped:
            assert force == pytest.approx(0.8 / arm, rel=0.01)
            checked += 1
    assert checked > 50


def test_without_a_stall_torque_it_asks_for_one():
    data = press()
    del data["drive"]["motor_torque"]
    with pytest.raises(InputError, match="stall torque"):
        look(data)


@pytest.mark.parametrize("given", ["30 N", "1 N"])
def test_a_cut_force_is_not_a_pass(given):
    """A strong motor on a light load: the force is cut, so what was not broken is not settled."""
    data = press("8 N*m")
    data["load"][0]["force"] = given
    out = look(data)
    assert out["cut"]
    assert "Nothing that was checked breaks" not in out["sentence"]
    assert "was not checked" in out["sentence"]
    if all(row["reserve"] is None or row["reserve"] >= 1 for row in out["rows"]):
        assert "not settled" in out["sentence"]
    else:
        assert given == "30 N"


def test_with_no_load_given_the_force_is_not_cut_at_twenty_newtons():
    data = press()
    del data["load"]
    data["no_external_load"] = True
    out = look(data)
    assert out["given"] is None
    assert out["typical_least"] == pytest.approx(39.2, rel=0.02)
