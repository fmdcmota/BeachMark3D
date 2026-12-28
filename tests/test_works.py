"""The verdict on whether it works, from made-up results."""

from dataclasses import replace

import numpy as np
import pytest
from fakes import context, steady

from beachmark3d import clashes, report
from beachmark3d.ranking import answer
from beachmark3d.results import Mode, NotAssessed, Suggestion
from beachmark3d.works import _check

N = 101  # the nominal case and 100 samples
LOCKS = "friction locks it at 72 deg"


def make(ident, nominal, failing=None, say="", kind="works", guessed=False, fixes=(), figures=()):
    """A result with this nominal reserve, that fails in `failing` of the 100 samples."""
    where = ident.rsplit(".", 1)[0]
    failing = (100 if nominal < 1 else 0) if failing is None else failing
    reserve = np.r_[nominal, np.full(failing, 0.5), np.full(N - 1 - failing, max(nominal, 2.0))]
    cycles = np.where(reserve < 1, 0.0, np.inf)
    return Mode(
        ident,
        where,
        "motor",
        kind,
        "motor stalls",
        reserve,
        cycles,
        "made up",
        figures=dict(figures),
        say=say,
        at=(1.2566, "deg", "crank"),
        guessed=guessed,
        fixes=list(fixes),
    )


def judged(modes, missed=()):
    ctx = context(steady("elbow", [0] * 6), samples=N - 1)
    return ctx, answer(ctx, list(modes), list(missed))


def verdict(modes, missed=()):
    works = judged(modes, missed)[1].works
    return works.state, works.verdict


def gap(reason="the motor's torque is not given", title="motor stalls", minor=False):
    return NotAssessed("drive", title, reason, ("drive.motor_torque",), works=True, minor=minor)


def test_a_jam_at_typical_values_will_not_move_and_is_not_ranked():
    modes = [make("drive.jam", 0.0, say=LOCKS), make("arm.yield", 3.0, kind="overload")]
    ctx, ranking = judged(modes)
    assert ranking.works.verdict == f"It won't move: {LOCKS}."
    assert not ranking.standings and ranking.survive_share is None
    d = report.to_dict(ctx, ranking)
    assert d["verdict"].startswith(f"It won't move: {LOCKS}. Change first:")
    assert d["ranking_note"].startswith("Not ranked") and d["survive_share"] is None
    assert d["works"]["at"]["value"] == pytest.approx(72, abs=0.01)
    assert d["works"]["checks"][0]["state"] == "fails"
    for out in (report.to_text(d), report.to_html(d)):
        assert "Not ranked" in out


def test_below_nine_in_ten_it_probably_will_not():
    assert verdict([make("drive.jam", 0.0, 70, LOCKS)])[1] == f"It probably won't move: {LOCKS}."


def test_samples_that_jam_are_left_out_of_the_ranking_of_the_others():
    ctx = context(steady("elbow", [0] * 6), samples=400)
    jam = np.r_[2.0, np.zeros(40), np.full(360, np.inf)]
    part = np.r_[2.0, np.full(40, 0.5), np.full(360, 2.0)]
    modes = [
        Mode("drive.jam", "drive", "mechanism", "works", "", jam, jam, "made up", say=LOCKS),
        Mode("arm.yield", "arm", "arm", "overload", "arm yields", part, part * 0, "made up"),
    ]
    ranking = answer(ctx, modes, [])
    assert ranking.standings[0].fail_share == 0 and ranking.survive_share == 1
    assert ranking.works.state == "barely"
    assert ranking.works.verdict.endswith(f"{LOCKS} in 10% of samples.")


def test_only_just_names_the_reserve_or_how_often_it_fails():
    state, said = verdict([make("drive.stall", 1.1, say="the motor has 1.1 times")])
    assert (state, said) == (
        "barely",
        "It works, by this estimate, but only just: the motor has 1.1 times.",
    )
    said = verdict([make("drive.stall", 2.0, 12, "the motor has 2 times")])[1]
    assert said.endswith("only just: the motor stalls in 12% of samples.")


def test_it_works_names_what_has_least_to_spare():
    modes = [make("drive.stall", 1.7, say="seven"), make("drive.speed", 4.0, say="four")]
    assert verdict(modes) == ("yes", "It works, by this estimate: seven.")


def test_a_gap_that_matters_leaves_the_answer_open_unless_something_fails():
    stall = make("drive.speed", 1.1, say="slow")
    state, said = verdict([stall], [gap()])
    assert (state, said) == (
        "unknown",
        "Can't say whether it works: the motor's torque is not given.",
    )
    state, said = verdict([make("drive.speed", 0.5, say="too slow")], [gap()])
    assert state == "no"
    assert said == ("It won't work: too slow. 1 thing about whether it works was not checked.")


def test_the_change_for_an_open_answer_is_to_give_what_is_missing():
    ctx, ranking = judged([], [gap()])
    assert report.to_dict(ctx, ranking)["works"]["change"] == "To find out, give the motor torque."


def test_a_minor_gap_is_counted_with_the_answer():
    pins = gap("no clearance is given for 4 joints", "whether the pins turn freely", minor=True)
    state, said = verdict([make("drive.stall", 1.7, say="enough")], [pins])
    assert state == "yes"
    assert said == (
        "It works, by this estimate: enough. 1 thing about whether it works was not checked."
    )


def test_parts_nobody_tried_against_each_other_are_in_the_first_sentence():
    who = "only the app checks"
    unseen = clashes.judge(None, None)[1]
    cond = f"if no parts run into each other, which {who}"
    said = verdict([make("drive.stall", 2.0, say="the motor has 2 times")], unseen)[1]
    assert said == f"It works, by this estimate, {cond}. The motor has 2 times."
    said = verdict([make("drive.stall", 1.1, say="the motor has 1.1 times")], unseen)[1]
    assert said.startswith(f"It works, by this estimate, but only just, {cond}. The motor")
    said = verdict([make("drive.stall", 0.9, 10, "stalls")], unseen)[1]
    assert said.startswith(f"It may not move, even {cond}: ")
    # One that does not work needs no such word.
    said = verdict([make("drive.speed", 0.5, say="too slow")], unseen)[1]
    assert said == "It won't work: too slow. 1 thing about whether it works was not checked."
    # Whatever else was left is counted apart from it.
    modes = [make("drive.stall", 2.0, say="enough")]
    said = verdict(modes, [*unseen, gap("no clearance", minor=True)])[1]
    assert said.endswith("Enough. 1 other thing about whether it works was not checked.")
    ctx, ranking = judged(modes, unseen)
    assert report.to_dict(ctx, ranking)["works"]["unseen"] == who
    assert f"which {who}" in report.to_html(report.to_dict(ctx, ranking))


def test_a_search_for_clashes_that_failed_never_leaves_works():
    failed = clashes.judge(None, {"failed": True})[1]
    open_ = "Can't say whether it works: the search for parts that hit each other failed."
    for reserve in (2.0, 1.1):
        state, said = verdict([make("drive.stall", reserve, say="enough")], failed)
        assert (state, said) == ("unknown", open_)
    # Spread that fails now and then does not make it "works, but only just" either.
    some = make("drive.stall", 1.4, say="enough")
    some.reserve[1:40] = 0.9
    assert verdict([some], failed) == ("unknown", open_)
    said = verdict([make("drive.stall", 0.9, 10, "stalls")], failed)[1]
    assert said.startswith("It may not move, even if no parts run into each other")
    said = verdict([make("drive.speed", 0.5, say="too slow")], failed)[1]
    assert said.startswith("It won't work, with clashes not checked: too slow.")


def test_where_the_app_tried_the_parts_the_verdict_is_as_before():
    searched = {"found": [], "untested": [], "meshed": 0}
    missed = clashes.judge(None, searched)[1]
    assert verdict([make("drive.stall", 2.0, say="enough")], missed)[1] == (
        "It works, by this estimate: enough."
    )


def play(ident, drawn, failing):
    figures = {"clearance": (drawn * 1e-3, "mm"), "lost in printing": (0.15e-3, "mm")}
    return make(ident, drawn / 0.15, failing, guessed=True, figures=figures)


def test_a_guess_alone_gives_at_most_only_just():
    state, said = verdict([play("elbow.fit", 0.1, 70)])
    assert (state, said) == (
        "barely",
        "It may not move: the 0.1 mm of play at elbow is less than the 0.15 mm that printing "
        "usually takes off.",
    )


def test_joints_that_may_be_tight_are_told_as_one():
    ctx, ranking = judged([play(f"{name}.fit", 0.2, 30) for name in ("hip", "knee", "heel")])
    (check,) = ranking.works.checks
    assert len(check.also) == 2
    assert ranking.works.verdict == (
        "It works, by this estimate. To try first: the 0.2 mm of play at 3 joints is close "
        "to the 0.15 mm that printing usually takes off."
    )
    assert report.to_dict(ctx, ranking)["works"]["checks"][0]["title"] == "Play at 3 joints"


def test_a_motion_that_passes_is_not_listed_as_a_failure():
    mode = make("motion.range", np.inf)
    mode.title = "cannot make its motion"
    modes = [mode]
    (check,) = judged(modes)[1].works.checks
    assert check.said == "it can make its whole motion"


def test_the_largest_share_is_named_and_ties_go_by_the_order_of_checks():
    modes = [make("drive.stall", 0.5, say="stalls"), make("elbow.mesh", 0.5, say="teeth apart")]
    assert verdict(modes)[1] == "It won't move: teeth apart."
    modes = [make("drive.stall", 0.5, say="stalls"), make("elbow.mesh", 0.5, 60, "teeth apart")]
    assert verdict(modes)[1] == "It won't move: stalls."


def test_a_stall_is_ranked_once_it_moves_and_changed_first():
    fix = Suggestion("drive.motor_torque", "increase", 0.2, 0.6, "N*m", "a bigger motor")
    modes = [
        make("drive.stall", 0.4, say="stalls", fixes=[fix]),
        make("arm.yield", 3.0, kind="overload"),
    ]
    ctx, ranking = judged(modes)
    assert [s.mode.id for s in ranking.standings] == ["arm.yield"]
    assert ranking.verdict.startswith("Once it moves: no failure")
    d = report.to_dict(ctx, ranking)
    assert d["works"]["change"] == "Change first: increase the motor torque from 0.2 to 0.6 N·m."
    assert d["changes"][0]["mode"] == "drive.stall"
    text = report.to_text(d)
    assert text.index("DOES IT WORK?") < text.index("ONCE IT MOVES, WHAT FAILS FIRST")
    page = report.to_html(d)
    assert page.index("Does it work?") < page.index("Once it moves, what fails first")
    assert 'class="verdict bad"' in page


def test_locked_at_rest_is_said_first_though_friction_at_rest_is_assumed():
    locked = make("drive.start", 0.0, say="friction at rest locks it at 0 deg", guessed=True)
    locked = replace(locked, doubt="if friction at rest is as assumed")
    near = make("drive.jam", 1.2, say="19% more friction would lock it")
    text = verdict([near, locked])[1]
    assert text.startswith(
        "It may not move: friction at rest locks it at 0 deg, if friction at rest is as assumed."
    )


def test_the_words_of_a_check_give_the_reserve_that_stands_beside_them():
    mode = make("drive.stall", 2.6, say="the motor has 2.6 times what it needs")
    spread = replace(mode, reserve=np.array([2.6, 2.5, 2.7, 2.9]))
    check = _check(spread, slice(1, None))
    assert f"{check.reserve[1]:.2g}" == "2.7"
    assert check.said == "the motor has 2.7 times what it needs"
    # A figure that is something else than the reserve is left alone.
    other = replace(spread, say="it could take 3.5 times the friction")
    assert _check(other, slice(1, None)).said == "it could take 3.5 times the friction"


@pytest.mark.parametrize(("reserve", "words"), [(0.8, "It runs at first"), (1.2, "It works")])
def test_it_only_runs_at_first_where_a_part_fails_within_the_wanted_life(reserve, words):
    modes = [make("drive.stall", 7, say="seven"), make("pin.wear", reserve, kind="wear")]
    assert verdict(modes) == ("yes", f"{words}, by this estimate: seven.")
