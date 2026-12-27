"""Rules shared by the fatigue checks."""

import numpy as np
import pytest
from fakes import context, spread, steady

from beachmark3d.checks.base import goodman, heating, peak_rise, stress_cycles
from beachmark3d.sampling import NameClash, Sampler


def test_life_and_reserve_agree_on_either_side_of_the_strength():
    # 60 MPa each way is past the 55 MPa ultimate, although the Basquin line alone
    # would give 1e6 (11/60)^4.4 = 573 cycles.
    reserve, life = goodman(np.array([-60e6]), np.array([60e6]), 11e6, 4.4, 55e6, 100)
    assert reserve[0] == pytest.approx(55 / 60)
    assert life[0] == 0
    # 30 MPa each way lasts 1e6 (11/30)^4.4 = 12,100 cycles.
    reserve, life = goodman(np.array([-30e6]), np.array([30e6]), 11e6, 4.4, 55e6, 12_100)
    assert life[0] == pytest.approx(12_100, rel=2e-3)
    assert reserve[0] == pytest.approx(1, rel=1e-3)


def test_stress_cycles_in_one_cycle_of_the_mechanism():
    t = (np.arange(720) + 0.5) / 720
    turn = 2 * np.pi * t
    history = np.stack(
        [
            np.sin(turn),
            np.sin(20 * turn),
            np.maximum(np.sin(5 * turn), 0),
            np.sin(turn) + 0.1 * np.sin(50 * turn),  # a small ripple on one large swing
            np.full(720, 7.0),
        ],
        axis=1,
    )
    # A ripple of a tenth of the range does next to no harm.
    assert stress_cycles(history, 8.0).tolist() == pytest.approx([1, 20, 5, 1, 1], rel=1e-3)


def test_smaller_swings_count_by_their_own_size():
    # One swing from 0 to 1 and nine to 0.74, on the slope of PLA: 1 + 9 x 0.74^4.4 = 3.39
    one = [0.0, 1.0]
    history = np.array(one + [0.0, 0.74] * 9)[:, None]
    assert stress_cycles(history, 4.4)[0] == pytest.approx(1 + 9 * 0.74**4.4)
    # With a strength of 5 the mean of each swing counts too: amplitude / (1 - mean / 5)
    share = (0.74 / (1 - 0.37 / 5)) / (1 / (1 - 0.5 / 5))
    assert stress_cycles(history, 4.4, 5.0)[0] == pytest.approx(1 + 9 * share**4.4)
    # A turn back made in many small steps is still seen.
    slow = np.concatenate([np.linspace(0, 1, 50), np.linspace(1, 0.4, 50)])
    slow = np.concatenate([slow, np.linspace(0.4, 1, 50), np.linspace(1, 0, 50)])[:, None]
    assert stress_cycles(slow, 4.0)[0] == pytest.approx(1 + 0.6**4)
    # A small swing on the way up a large one is its own cycle: 1 + (0.5)^4
    nested = np.array([0.0, 0.8, 0.3, 1.0])[:, None]
    assert stress_cycles(nested, 4.0)[0] == pytest.approx(1 + 0.5**4)


def test_a_short_run_can_end_before_it_gets_hot():
    # 95% of the way in 600 s is a time constant of 200 s. 50 K against 25 K allowed gets there
    # after 200 ln 2 = 138.6 s. A run of 100 s reaches 50 (1 - exp(-0.5)) = 19.67 K.
    final = np.array([50.0, 20.0, 0.0])
    reserve, cycles = heating(context(steady("j", [0] * 6), samples=2, life=1e6), 25.0, final)
    assert reserve == pytest.approx([0.5, 1.25, np.inf])
    assert cycles == pytest.approx([138.63, np.inf, np.inf], rel=1e-4)
    reserve, cycles = heating(context(steady("j", [0] * 6), samples=2, life=100.0), 25.0, final)
    assert reserve[0] == pytest.approx(25 / 19.67, rel=1e-3)
    assert cycles[0] == pytest.approx(138.63, rel=1e-4)  # after the end


def test_two_inputs_cannot_share_a_name():
    sampler = Sampler(10)
    first = sampler.draw("arm.width", spread(1.0, 0.9, 1.1))
    assert sampler.draw("arm.width", spread(1.0, 0.9, 1.1)) is first
    with pytest.raises(NameClash, match=r"arm\.width"):
        sampler.draw("arm.width", spread(2.0, 1.9, 2.1))


def test_a_plastic_already_too_hot_fails_at_once_without_any_heat():
    ctx = context(steady("j", [0] * 6), life=1e6)
    reserve, cycles = heating(ctx, np.array([0.0]), np.array([0.0]))
    assert reserve[0] == 0 and cycles[0] == 0


def test_peak_rise_over_a_cycle():
    # On for half of each cycle, off for the other half, time constant 200 s. In a cycle that
    # repeats the top is (1 - e^-(P/400)) / (1 - e^-(P/200)) = 1 / (1 + e^-(P/400)).
    power = np.concatenate([np.full(36, 10.0), np.zeros(36)])[None]
    for period, top in ((1.0, 5.006), (400.0, 7.311), (1e5, 10.0)):
        assert peak_rise(power, period)[0] == pytest.approx(top, rel=1e-3)
    assert peak_rise(np.full((2, 72), 3.0), 600.0) == pytest.approx([3.0, 3.0])
