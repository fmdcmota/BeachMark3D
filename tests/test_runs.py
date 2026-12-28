"""Heat where the machine runs for a while and then rests."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from beachmark3d import api, loadcase
from beachmark3d.checks.base import heating, highest, time_to
from beachmark3d.model import Duty, Value
from beachmark3d.report import to_dict, to_text

TAU = 200.0
PRESS = Path(__file__).parents[1] / "examples" / "slider_crank"


def duty(on=None, off=None, life=200 * 3600.0):
    return Duty(Value(life, "h", "user"), Value(298.15, "degC", "user"), on, off)


class Press:
    """What `heating` reads of a context."""

    def __init__(self, d):
        self.mech = type("M", (), {"duty": d})()
        self.motion = type("T", (), {"period": 1.0})()


# The crank pin of the press: 25 K allowed and a final rise of 34.25 K.
@pytest.mark.parametrize(
    ("on", "off", "reserve", "minutes"),
    [
        (None, None, 0.73, 4.4),
        (300, 300, 0.89, 4.4),
        (240, 60, 0.81, 5.9),
        (30, 30, 1.36, None),
        (60, 240, 2.19, None),
    ],
)
def test_the_crank_pin_of_the_press(on, off, reserve, minutes):
    got, cycles = heating(Press(duty(on, off)), np.array([25.0]), np.array([34.25]))
    assert got[0] == pytest.approx(reserve, rel=0.01)
    if minutes:
        assert cycles[0] / 60 == pytest.approx(minutes, rel=0.01)
    else:
        assert cycles[0] == np.inf


def test_more_rest_never_lowers_the_reserve_and_longer_runs_never_raise_it():
    rest = [highest(duty(60.0, off), TAU) for off in (1.0, 30.0, 60.0, 600.0)]
    run = [highest(duty(on, 60.0), TAU) for on in (10.0, 60.0, 300.0, 3000.0)]
    assert rest == sorted(rest, reverse=True)
    assert run == sorted(run)


@pytest.mark.parametrize(
    ("on", "off", "share"),
    [(240, 60, 0.73), (60, 30, 0.6), (300, 300, 0.8), (100, 10, 0.9), (45, 90, 0.33)],
)
def test_the_time_agrees_with_stepping_through_it(on, off, share):
    dt, x, run = 0.1, 0.0, 0.0
    keep = math.exp(-dt / TAU)
    while True:
        for _ in range(round(on / dt)):
            x = keep * x + (1 - keep)
            run += dt
            if x >= share:
                assert time_to(duty(on, off), share, TAU) == pytest.approx(run, rel=0.005)
                return
        x *= keep ** round(off / dt)


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ({"runs_for": "60 s"}, "rests_for is missing"),
        ({"runs_for": "0.5 s", "rests_for": "1 min"}, "at least one cycle, which takes 1 s"),
        ({"runs_for": "60 s +/- 5 s", "rests_for": "1 min"}, "without a spread"),
        ({"runs_for": "300 h", "rests_for": "1 min"}, "longer than life"),
    ],
)
def test_mistakes_in_runs_and_rests(table, message):
    data = loadcase.read(PRESS / "loadcase.toml")
    data["duty"] |= table
    with pytest.raises(api.InputError, match=message):
        api.analyse_mechanism(api.read_design(PRESS / "main.asm.txt"), data, samples=0)


def test_the_press_is_told_it_was_tested_as_runs_and_survives_the_round_trip(tmp_path):
    data = loadcase.read(PRESS / "loadcase.toml")
    data["duty"] |= {"runs_for": "60 s", "rests_for": "4 min"}
    (tmp_path / "loadcase.toml").write_text(loadcase.to_toml(data), encoding="utf-8")
    assert loadcase.read(tmp_path / "loadcase.toml")["duty"] == data["duty"]
    ctx, ranking = api.analyse_mechanism(
        api.read_design(PRESS / "main.asm.txt"), data, samples=0
    )
    text = " ".join(to_text(to_dict(ctx, ranking)).split())
    assert "tested as runs of 60 s with 4 min of rest" in text.lower()
    pin = next(s.mode for s in ranking.standings if s.mode.id == "crank_pin.overheating")
    assert pin.reserve[0] == pytest.approx(2.19, rel=0.02)
    assert any("cool as fast as it warms" in limit for limit in pin.limits)
