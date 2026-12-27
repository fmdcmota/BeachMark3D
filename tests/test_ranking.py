import warnings

import numpy as np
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
    # Leads, by failing or by being nearest: Phi(-ln(2 / 1.2) / 0.7005) = Phi(-0.729) = 0.233.
    # Standard error with 400 samples is about 0.02; allow three.
    assert abs(wear.fail_share - 0.161) < 0.055
    assert stall.fail_share == 0
    assert abs(wear.lead_share - 0.233) < 0.065
    assert wear.lead_share + stall.lead_share == 1
    assert stall.reserve[1] < wear.reserve[1]
    assert abs(result.survive_share - 0.839) < 0.055
    # Most samples survive, so the verdict names what is nearest.
    assert "stall fails (stall)" in result.verdict and "1.2 times" in result.verdict
    assert result.confidence == "clear"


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
    assert "b fails (b)" in result.verdict and "on the first cycle" in result.verdict
    assert result.verdict.endswith("1 thing could not be assessed, and it could fail earlier.")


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
    assert "(a)" in result.verdict and "(b)" in result.verdict
    # 3600 cycles at a 1 s period.
    assert "after about 1 hour of running" in result.verdict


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
    assert "Nothing assessed is likely to fail" in result.verdict
    assert "1.3 times" in result.verdict and "could not be assessed" not in result.verdict


def test_no_modes():
    result = rank(ctx_with(samples=3), [], [NotAssessed("c", "c", "no data")] * 2)
    assert result.verdict.startswith("Nothing could be assessed. 2 things")
    assert result.standings == []
