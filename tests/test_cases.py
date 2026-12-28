"""Several jobs for one machine, and starts and stops, against sums done by hand."""

from pathlib import Path

import numpy as np
import pytest
from fakes import context, exact, steady

from beachmark3d import cases
from beachmark3d import loadcase as loadcases
from beachmark3d.api import InputError, assess, read_design
from beachmark3d.checks import pin
from beachmark3d.checks.bearing import fatigue_life
from beachmark3d.model import Interface
from beachmark3d.sampling import Sampler

EXAMPLE = Path(__file__).parent.parent / "examples" / "slider_crank"
RPS = 2 * np.pi


def setup(**jobs):
    data = loadcases.read(EXAMPLE / "loadcase.toml")
    if jobs:
        data["case"] = jobs
    return data


def results(data, samples=60):
    mech = read_design(EXAMPLE / "main.asm.txt")
    _, modes, missed = assess(mech, data, Sampler(samples), 36)
    return {m.id: m for m in modes}, missed


@pytest.fixture(scope="module")
def alone():
    return results(setup())


def test_two_equal_jobs_of_half_the_hours_are_one_job(alone):
    one, gaps = alone
    both, missed = results(setup(a={"hours": "100 h"}, b={"hours": "100 h"}))
    assert both.keys() == one.keys()
    assert len(missed) == len(gaps)
    for ident, mode in both.items():
        assert np.array_equal(mode.reserve, one[ident].reserve), ident
        assert np.array_equal(mode.cycles, one[ident].cycles), ident


def test_a_job_with_no_share_counts_for_overload_alone(alone):
    one, _ = alone
    heavy = {"share": 0, "load": {"press force": {"force": "300 N"}}}
    both, _ = results(setup(usual={"share": 1}, jolt=heavy))
    worse = 0
    for ident, mode in both.items():
        if mode.kind == "overload":
            worse += mode.reserve[0] < 0.9 * one[ident].reserve[0]
        else:
            assert np.array_equal(mode.reserve, one[ident].reserve), ident
    assert worse


def test_what_a_job_may_change():
    data = setup(
        a={"share": 0.5, "drive": {"speed": "30 rpm"}, "load": {"press force": {"off": True}}},
        b={"share": 0.5, "load": {"kick": {"body": "ram", "force": "5 N", "direction": [1, 0, 0]}}},
    )
    jobs, errors, _ = cases.split(data)
    assert not errors
    first, second = jobs
    assert first.data["drive"]["speed"] == "30 rpm" and first.data["no_external_load"] is True
    assert [x["name"] for x in second.data["load"]] == ["press force", "kick"]


@pytest.mark.parametrize(
    "jobs, said",
    [
        ({"a": {"share": 0.5}, "b": {"share": 0.4}}, "add up to 0.9"),
        ({"a": {"share": 0.5}, "b": {"hours": "3 h"}}, "not both"),
        ({"a": {"share": 1}, "b": {}}, "b has neither"),
        ({"a": {"hours": "3 h"}}, "add up to 3 h"),
        ({"a": {"share": 1, "gravity": {}}}, "is not used"),
        ({"a": {"share": 1, "load": {"nothing": {"off": True}}}}, "no load of that name"),
    ],
)
def test_mistakes_are_named(jobs, said):
    with pytest.raises(InputError, match=said):
        results(setup(**jobs))


def joined(checks_of, jobs):
    """`cases.combine` on jobs made by hand: [(share, context, item)]."""
    found = [(ctx, [checks_of(ctx, item)], []) for _, ctx, item in jobs]
    named = [cases.Job(f"job {i}", share, {}) for i, (share, _, _) in enumerate(jobs)]
    modes, _, rows = cases.combine(named, found, 0)
    return modes[0], rows[0]


def test_a_bearing_with_two_loads_has_the_equivalent_load_of_iso_281():
    # 6308, C = 50.9 kN. Half the time 3500 N at 800 rpm, half 2000 N at 400 rpm:
    # Pm = ((3500^3 x 800 + 2000^3 x 400) / 1200)^(1/3) = 3129 N at a mean 600 rpm.
    dims = {"C": exact(50900), "C0": exact(24000), "f0": exact(13.2)}
    item = Interface("j", "rolling_bearing", dims, options={"type": "ball"})
    jobs = []
    for load, rpm in ((3500, 800), (2000, 400)):
        motion = steady("j", [load, 0, 0, 0, 0, 0], spin=rpm / 60 * RPS, period=60 / rpm)
        jobs.append((0.5, context(motion, interfaces=(item,)), item))
    mode, row = joined(fatigue_life, jobs)
    mean = ((3500**3 * 800 + 2000**3 * 400) / 1200) ** (1 / 3)
    hours = (50900 / mean) ** 3 * 1e6 / (600 * 60)
    median = (np.log(2) / np.log(1 / 0.9)) ** (1 / 1.5)  # of the Weibull scatter
    assert mode.cycles[0] * (60 / 800) / 3600 == pytest.approx(median * hours, rel=1e-6)
    wanted = 1.0  # h
    assert mode.reserve[0] == pytest.approx((median * hours / wanted) ** (1 / 3), rel=1e-6)
    assert "equivalent load" in mode.method and row["job"] == "job 0"


def bush(load, rps, **options):
    item = Interface(
        "j",
        "plain_pin",
        {"d": exact(5e-3), "length": exact(8e-3), "wear_limit": exact(0.5e-3)},
        {"pin": "steel", "bush": "plastic"},
        {"pin_fixed_to": "child"} | options,
    )
    motion = steady("j", [load, 0, 0, 0, 0, 0], spin=rps * RPS, period=1 / rps)
    return context(motion, interfaces=(item,)), item


def test_a_bush_adds_up_the_depths_of_two_jobs():
    # Archard with p0 = 4F/(pi d L) on a load fixed in the bush: 30 N at 1 turn/s wears
    # 4 x 2e-14 x 30 / 8e-3 = 3.0e-10 m/s, and 60 N at 2 turns/s four times that.
    jobs = [(0.25, *bush(30, 1)), (0.75, *bush(60, 2))]
    mode, row = joined(pin.bush_wear, jobs)
    seconds = 0.5e-3 / (0.25 * 3.0e-10 + 0.75 * 12.0e-10)
    assert mode.cycles[0] * 1.0 == pytest.approx(seconds, rel=1e-6)
    assert mode.reserve[0] == pytest.approx(seconds / 3600, rel=1e-6)
    assert row["job"] == "job 1"


def test_fatigue_of_two_jobs_is_miner_s_sum():
    # A pin turning under a still load is fully reversed: 30 N gives 10.267 MPa and
    # N = 1e6 x (220/10.267)^10 turns; 60 N twice the stress.
    jobs = [(0.5, *bush(30, 1, support="single")), (0.5, *bush(60, 1, support="single"))]
    mode, _ = joined(pin.pin_fatigue, jobs)
    lives = [1e6 * (220 / s) ** 10 for s in (10.2674, 20.5348)]
    assert mode.cycles[0] == pytest.approx(1 / (0.5 / lives[0] + 0.5 / lives[1]), rel=1e-3)
    reserves = [220 * (3600 / 1e6) ** -0.1 / s for s in (10.2674, 20.5348)]
    mean = (0.5 * reserves[0] ** -10 + 0.5 * reserves[1] ** -10) ** -0.1
    assert mode.reserve[0] == pytest.approx(mean, rel=1e-3)


def test_starts_load_a_pin_that_is_steady_while_it_runs():
    # Held by the parent, the pin sees a steady 10.267 MPa per 30 N: no fatigue while it
    # runs. Each start takes it from nothing to that: amplitude and mean are half of it.
    ctx, item = bush(600, 1, support="single", pin_fixed_to="parent")
    still = pin.pin_fatigue(ctx, item)
    ctx.mech.duty.starts = 3600.0  # 3600 starts in the one hour wanted
    mode = pin.pin_fatigue(ctx, item)
    half = 600 / 30 * 10.2674 / 2
    reserve = 1 / (half / (220 * (3600 / 1e6) ** -0.1) + half / 450)
    assert mode.reserve[0] == pytest.approx(reserve, rel=1e-3)
    starts = 1e6 * (220 * (1 - half / 450) / half) ** 10
    assert mode.cycles[0] == pytest.approx(starts, rel=5e-3)  # one start in a second
    assert still.cycles[0] > 100 * mode.cycles[0]


def test_starts_are_read_and_said():
    data = setup()
    data["duty"]["starts"] = 20
    modes, _ = results(data, samples=0)
    said = [m for m in modes.values() if any("starts and stops" in x for x in m.limits)]
    assert said and all(m.kind == "fatigue" for m in said)
    data["duty"]["starts"] = -1
    with pytest.raises(InputError, match="starts"):
        results(data)


def test_each_run_starts_once_and_it_is_said():
    data = setup()
    data["duty"] |= {"runs_for": "60 s", "rests_for": "5 min"}
    modes, _ = results(data, samples=0)
    said = [x for m in modes.values() for x in m.limits if "starts and stops" in x]
    assert said and said[0].startswith("60 starts") and "one for each run" in said[0]
    data["duty"]["starts"] = 0
    with pytest.raises(InputError, match="each run starts once"):
        results(data)


def test_a_swing_from_one_job_to_the_next_is_named_as_not_counted():
    back = {"share": 0.5, "load": {"press force": {"direction": [1, 0, 0]}}}
    _, missed = results(setup(a={"share": 0.5}, b=back), samples=0)
    assert [g for g in missed if "one job" in g.title]
    _, missed = results(setup(a={"share": 0.5}, b={"share": 0.5}), samples=0)
    assert not [g for g in missed if "one job" in g.title]
