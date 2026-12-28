"""Targets: met, not met or can't say. The shares are counted by hand from made-up samples."""

from pathlib import Path
from types import SimpleNamespace as Say

import numpy as np
import pytest

from beachmark3d import loadcase, targets
from beachmark3d.api import analyse_mechanism, read_design

PRESS = Path(__file__).parent.parent / "examples" / "slider_crank"


def mode(*samples, guessed=False, ident="pin.wear"):
    reserve = np.array([1.7, *samples])  # the typical value first
    return Say(id=ident, reserve=reserve, guessed=guessed, partial=None)


def judged(modes, gaps=(), state="yes", blocked=""):
    ctx = Say(sampler=Say(n=11), motion=Say(blocked=blocked), mech=Say())
    ctx.mech.target = {"reserve": 1.5, "share": 90.0}
    works = Say(state=state, checks=[], gaps=[])
    standings = [Say(mode=m) for m in modes]
    ranking = Say(standings=standings, works=works, not_assessed=list(gaps))
    ctx.mech.bodies = {}
    return targets.judge(ctx, ranking)


def gap(loads=False):
    return Say(where="rod", title="buckling", loads_missing=loads)


def test_nine_samples_of_ten_is_enough_and_eight_is_not():
    nine = judged([mode(*[2.0] * 9, 1.4)])
    assert nine["state"] == "met" and nine["rows"][0]["share"] == 90.0
    eight = judged([mode(*[2.0] * 8, 1.4, 1.4)])
    assert eight["state"] == "not met" and eight["rows"][0]["share"] == 80.0


def test_each_sample_needs_every_failure_to_hold():
    # Each alone holds in 9 of 10 samples, but not in the same ones: 8 of 10.
    a = mode(1.0, *[2.0] * 9)
    b = mode(2.0, 1.0, *[2.0] * 8, ident="pin.heat")
    assert judged([a, b])["rows"][0]["share"] == 80.0


def test_what_was_not_assessed_is_never_met_but_can_be_not_met():
    assert judged([mode(*[2.0] * 10)], gaps=[gap()])["state"] == "can't say"
    assert judged([mode(*[1.0] * 10)], gaps=[gap()])["state"] == "not met"
    assert judged([mode(*[1.0] * 10)], gaps=[gap(loads=True)])["state"] == "can't say"


def test_guesses_blocked_loads_and_a_machine_that_does_not_work():
    low = mode(*[1.0] * 10, guessed=True, ident="rod.stop")
    assert judged([mode(*[2.0] * 10), low])["state"] == "can't say"
    assert judged([mode(*[2.0] * 10)], blocked="it is stuck")["state"] == "can't say"
    assert judged([mode(*[2.0] * 10)], state="no")["state"] == "not met"
    assert judged([])["state"] == "can't say"


def press(target):
    data = loadcase.read(PRESS / "loadcase.toml")
    data["target"] = target
    return analyse_mechanism(read_design(PRESS / "main.asm.txt"), data, samples=100)


def test_the_press_answers_its_targets():
    # The main bearing overheats at about 1.1 times whatever else is done: 3 can't be met.
    ctx, ranking = press({"reserve": 3, "share": 90, "mass": "1 g"})
    found = targets.judge(ctx, ranking)
    assert [r["state"] for r in found["rows"]] == ["not met", "can't say"]


def test_mistakes_in_the_table_are_said():
    with pytest.raises(loadcase.LoadCaseError) as error:
        loadcase.apply(
            read_design(PRESS / "main.asm.txt"),
            loadcase.read(PRESS / "loadcase.toml") | {"target": {"reserve": 1.5, "mas": 1}},
        )
    said = " ".join(error.value.errors)
    assert "share" in said and "mas" in said
    text = loadcase.to_toml({"target": {"reserve": 1.5, "share": 90, "printed_mass": "150 g"}})
    assert "[target]" in text and 'printed_mass = "150 g"' in text
