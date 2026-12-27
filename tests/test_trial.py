"""Suggested changes are tried on the whole mechanism before they are given."""

from pathlib import Path

import pytest

from beachmark3d.api import analyse
from beachmark3d.results import Mode, Standing, Suggestion
from beachmark3d.trial import _away, _Trials, try_changes

SAMPLE = Path(__file__).parent.parent / "examples" / "slider_crank"


@pytest.fixture(scope="module")
def sample():
    return analyse(SAMPLE / "main.asm.txt", SAMPLE / "loadcase.toml", samples=100)


def trial(sample, mode_id, *fixes):
    """What is left of `fixes` for one failure of the sample."""
    ctx, ranking = sample
    standings = []
    for s in ranking.standings:
        m = s.mode
        mine = list(fixes) if m.id == mode_id else []
        mode = Mode(m.id, m.where, m.part, m.kind, m.title, m.reserve, m.cycles, "", fixes=mine)
        standings.append(Standing(mode, 0.0, 0.0, s.reserve, s.life))
    standings.sort(key=lambda s: s.mode.id != mode_id)
    try_changes(ctx, standings, 72)
    return standings[0].mode.fixes


def longer(to, now=8.0):
    return Suggestion("crank_pin.length", "increase", now, to, "mm", "lowers the pressure")


def test_a_change_that_works_is_kept_with_its_result(sample):
    # Wear falls in proportion to the length: 0.72 x 17/8 = 1.53.
    (fix,) = trial(sample, "crank_pin.bush_wear", longer(17.0))
    assert fix.to == 17
    assert "goes from 0.72 to 1.5" in fix.result


def test_a_change_is_taken_as_far_as_it_needs_and_no_further(sample):
    # 1.5/0.72 x 8 = 16.7 mm is what it takes.
    (short,) = trial(sample, "crank_pin.bush_wear", longer(12.0))
    (long,) = trial(sample, "crank_pin.bush_wear", longer(60.0))
    assert 16 <= short.to <= 20
    assert 16 <= long.to <= 20


def test_a_change_that_does_not_help_is_dropped(sample):
    shorter = Suggestion("crank_pin.length", "decrease", 8.0, 6.0, "mm", "wrong way")
    unknown = Suggestion("nowhere.length", "increase", 8.0, 9.0, "mm", "no such joint")
    grease = Suggestion("crank_pin.bush", "replace", None, None, "", "a bush that wears less")
    assert trial(sample, "crank_pin.bush_wear", shorter, unknown, grease) == [grease]


def test_a_change_that_harms_the_weakest_place_is_dropped(sample):
    # A thicker pin bends less, but it rubs faster and further out, so it runs hotter, and
    # overheating is already the lowest reserve but one.
    thicker = Suggestion("crank_pin.d", "increase", 5.0, 10.0, "mm", "a thicker pin")
    assert trial(sample, "crank_pin.pin_bending", thicker) == []


def test_a_change_of_size_is_tried_on_the_motion_already_found(sample, monkeypatch):
    ctx, ranking = sample
    quick = _Trials(ctx, ranking.standings, 72).with_size(longer(14), 14)
    monkeypatch.setattr(ctx.motion, "path", None)
    fresh = _Trials(ctx, ranking.standings, 72).with_size(longer(14), 14)
    assert quick.keys() == fresh.keys()
    for name, mode in quick.items():
        assert mode.reserve[0] == pytest.approx(fresh[name].reserve[0], rel=1e-12), name


def test_rounding_goes_away_from_the_present_size():
    assert _away(16.01, 8.0) == 17
    assert _away(0.00683, 0.007) == 0.0068
    assert _away(17.0, 8.0) == 17
