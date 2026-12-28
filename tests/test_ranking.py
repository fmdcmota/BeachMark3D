import warnings

import numpy as np
import pytest
from fakes import context, spread, steady

from beachmark3d.ranking import rank
from beachmark3d.results import Mode, NotAssessed


def make(name, reserve, cycles):
    return Mode(f"{name}.x", name, name, "wear", f"{name} fails", reserve, cycles, "test")


def ctx_with(samples=400, life=3600.0):
    return context(steady("j", [0] * 6), samples=samples, life=life)


def overload(name, reserve):
    return make(name, reserve, np.where(reserve < 1, 0.0, np.inf))


def wear_and_stall(ctx):
    # Wear: median 2, 95th/5th percentile = 10. Stall: median 1.2, 95th/5th = 1.1025.
    w = ctx.sampler.draw("j.wear_rate", spread(2.0, 2 / 10**0.5, 2 * 10**0.5))
    s = ctx.sampler.draw("drive.effort", spread(1.2, 1.2 / 1.05, 1.2 * 1.05))
    ctx.sampler.draw("arm.width", spread(1.0, 0.9, 1.1))  # used by nothing
    return [overload("stall", s), make("wear", w, w * ctx.cycles_wanted)]


def test_shares_match_the_normal_distribution():
    ctx = ctx_with()
    result = rank(ctx, wear_and_stall(ctx), [])
    stall, wear = result.standings
    assert stall.mode.where == "stall"
    # sigma = ln(sqrt 10) / 1.645 = 0.700, so P(W < 1) = Phi(-ln 2 / 0.700) = 0.161.
    # Stall: sigma = 0.0297, so P(S < 1) = Phi(-6.1), nil.
    # Wear is below stall in Phi(-ln(2 / 1.2) / 0.7005) = Phi(-0.729) = 0.233 of samples. In
    # 0.161 of them it has failed, so it is the nearest to failing in 0.233 - 0.161 = 0.072.
    # Standard error with 400 samples is about 0.02; allow three.
    assert abs(wear.fail_share - 0.161) < 0.055
    assert stall.fail_share == 0
    assert abs(wear.lead_share - 0.072) < 0.04
    assert abs(wear.lead_share + stall.lead_share - result.survive_share) < 1e-9
    assert stall.reserve[1] < wear.reserve[1]
    assert abs(result.survive_share - 0.839) < 0.055
    # Most samples survive, so the verdict names what is nearest.
    assert "nearest its limit: stall fails" in result.verdict and "1.2 times" in result.verdict
    assert result.confidence == "leaning"  # 84% survive, which is short of nine in ten


def test_influential_and_irrelevant_inputs_are_told_apart():
    ctx = ctx_with()
    result = rank(ctx, wear_and_stall(ctx), [])
    by_key = {i.key: i for i in result.influences}
    assert result.influences[0].key == "j.wear_rate"
    assert by_key["j.wear_rate"].shift > 0.3
    assert by_key["arm.width"].shift < 0.1
    assert by_key["j.wear_rate"].leads_if_low == "wear.x"
    assert by_key["j.wear_rate"].leads_if_high == "stall.x"
    # All 16% of the failures are in the low third.
    assert abs(by_key["j.wear_rate"].fails_if_low - 3 * 0.161) < 0.12
    assert by_key["j.wear_rate"].fails_if_high == 0


def test_equal_first_cycle_failures_go_to_the_lower_reserve():
    ctx = ctx_with(samples=0)
    modes = [overload("a", np.array([0.8])), overload("b", np.array([0.5]))]
    result = rank(ctx, modes, [NotAssessed("c", "c", "no data")])
    assert result.standings[0].mode.where == "b"
    assert result.standings[0].lead_share == 1
    assert result.standings[1].fail_share == 1
    assert "b fails" in result.verdict and "on the first cycle" in result.verdict
    assert result.verdict.endswith("1 thing could not be assessed, and it could fail earlier.")


def test_a_frequent_near_miss_is_not_called_the_first_failure():
    # b fails in 60 of 100 samples and nothing else does. In the other 40, a is the nearest.
    ctx = ctx_with(samples=100)
    n = np.arange(101)
    b = np.where(n <= 60, 0.9, 3.0)
    modes = [overload("a", np.full(101, 1.01)), overload("b", b)]
    result = rank(ctx, modes, [])
    first, second = result.standings
    assert (first.mode.where, first.lead_share, first.fail_share) == ("b", 0.6, 0.6)
    assert (second.lead_share, second.fail_share) == (0.0, 0.0)
    assert "Most often first: b fails" in result.verdict


def test_an_even_chance_of_failing_is_said_first():
    ctx = ctx_with(samples=100)
    for failing, words in ((55, "Most often first: a fails"), (45, "Nearest its limit")):
        reserve = np.where(np.arange(101) <= failing, 0.9, 1.1)
        result = rank(ctx, [overload("a", reserve)], [])
        assert result.verdict.startswith("It could go either way: something fails within")
        assert f"in {failing}% of samples" in result.verdict and words in result.verdict
        assert result.confidence == "too close to call"


def test_the_time_given_is_one_at_which_it_fails():
    # a and b take turns to fail, so either lasts in half of the samples.
    ctx = ctx_with(samples=100, life=1000.0)
    even = np.arange(101) % 2 == 0
    a, b = np.where(even, 0.5, 2.0), np.where(even, 2.0, 0.5)
    result = rank(ctx, [make("a", a, 1000 * a), make("b", b, 1000 * b)], [])
    assert result.survive_share == 0
    assert "8.3 minutes" in result.verdict  # 500 s, and not 2000 s


def test_the_time_given_is_the_median_where_it_comes_first():
    # a fails in every sample: first in 45 of 100, at 100 s. In the rest b or c beat it, and it
    # follows at 10000 s, so over all samples its median time is 10000 s.
    n = np.arange(101)
    a = np.where(n <= 45, 100.0, 10000.0)
    b = np.where((n > 45) & (n <= 75), 50.0, np.inf)
    c = np.where(n > 75, 50.0, np.inf)
    modes = [
        make(k, np.where(np.isfinite(t), 0.5, 2.0), t)
        for k, t in zip("abc", (a, b, c), strict=True)
    ]
    result = rank(ctx_with(samples=100, life=1e5), modes, [])
    assert result.standings[0].life[1] == 10000
    assert result.first_after == (100, 100, 100)
    assert "a fails, typically after about 1.7 minutes (first in 45%" in result.verdict


@pytest.mark.parametrize(
    ("ending", "words"),
    [
        ("drives_back", "has about 1.2 times the friction it needs to hold"),
        ("hub_split", "has a strength about 1.2 times the stress from pressing it on"),
        ("thread_strip", "could take about 1.2 times the load"),
    ],
)
def test_a_reserve_that_is_not_on_the_load_is_said_as_what_it_is(ending, words):
    mode = overload("j", np.full(1, 1.2))
    mode.id = f"j.{ending}"
    result = rank(ctx_with(samples=0), [mode], [])
    assert words in result.verdict
    assert result.first_after is None


def test_time_of_first_failure_and_too_close_to_call():
    ctx = ctx_with(samples=30)
    half = np.full(31, 0.5)
    modes = []
    for k, name in enumerate("abc"):
        reserve = np.where(np.arange(31) % 3 == k, 0.5, 2.0)
        modes.append(make(name, reserve, np.where(reserve < 1, 7200 * half, np.inf)))
    result = rank(ctx_with(samples=30, life=1e5), modes, [])
    assert ctx.sampler.n == 31
    assert result.confidence == "too close to call"
    assert "a fails" in result.verdict and "or b fails (33%)" in result.verdict
    # 3600 cycles at a 1 s period.
    assert "typically after about 1 hour (first in" in result.verdict
    assert result.first_after == (3600, 3600, 3600)


def test_infinite_life_and_all_survive():
    ctx = ctx_with(samples=10)
    reserve = np.full(11, 1.3)
    life = np.where(np.arange(11) % 2 == 0, np.inf, 1e9)
    never = np.full(11, np.inf)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = rank(ctx, [make("a", reserve, life), make("b", never, never)], [])
    a = result.standings[0]
    assert a.life == (1e9, 1e9, np.inf)
    assert result.standings[1].reserve == (np.inf, np.inf, np.inf)
    assert result.survive_share == 1 and a.fail_share == 0 and a.lead_share == 1
    assert "No failure is likely within" in result.verdict
    assert "1.3 times" in result.verdict and "could not be assessed" not in result.verdict


def test_no_modes():
    result = rank(ctx_with(samples=3), [], [NotAssessed("c", "c", "no data")] * 2)
    assert result.verdict.startswith("No part could be checked for strength or wear. 2 things")
    assert result.standings == []
