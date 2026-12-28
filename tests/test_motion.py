"""Whether it can make its motion and whether its output moves, on designs worked by hand."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from beachmark3d import api, cli
from beachmark3d.checks.run import run_checks
from beachmark3d.loadcase import read
from beachmark3d.report import to_dict, to_text
from beachmark3d.web import service

DESIGNS = Path(__file__).parent / "designs" / "motion"


def analyse(name, asm="main.asm.txt", case="loadcase.toml", samples=0, **more):
    folder = DESIGNS / name
    data = read(folder / case) | more
    mech = api.read_design(folder / asm)
    ctx, ranking = api.analyse_mechanism(mech, data, samples=samples)
    modes, missed = run_checks(ctx)
    return ctx, ranking, {m.id: m for m in modes}, [n for n in missed if n.where == "motion"]


def shown(mode, name):
    """A figure in degrees or mm."""
    value, unit = mode.figures[name]
    return np.degrees(value) if unit == "deg" else value * 1000


def test_a_screw_beside_its_guide_tilts_the_nut():
    # F = 10 / (1 - 2 x 0.4 x 40 / 36) = 90 N, and the screw takes 90 x 0.874 N mm.
    ctx, _, modes, _ = analyse("09_barely_slides")
    assert np.abs(ctx.motion.thread_force["rail"][0]).max() == pytest.approx(90, rel=1e-3)
    assert np.abs(ctx.motion.reaction["rail"][0, :, 4]).max() == pytest.approx(3.6, rel=1e-3)
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.0787, rel=2e-3)
    assert modes["motion.range"].reserve[0] == np.inf
    assert modes["motion.output"].reserve[0] == np.inf


def test_a_four_bar_that_cannot_go_round():
    # acos((40^2 + 60^2 - 95^2) / (2 x 40 x 60)) = 142.8 deg
    ctx, ranking, modes, _ = analyse("03_half_turn")
    found = modes["motion.range"]
    assert shown(found, "low") == pytest.approx(-142.8, rel=0.01)
    assert shown(found, "high") == pytest.approx(142.8, rel=0.01)
    assert found.reserve[0] == pytest.approx(285.7 / 720, rel=0.01)
    assert found.say == "the parts lock at 142.8 deg"
    assert found.at[2] == "motor"
    assert not ranking.standings and ranking.survive_share is None
    # The motion that it can make is there to be shown, with no loads.
    assert np.degrees(ctx.motion.drive).max() == pytest.approx(142.8, rel=0.01)
    assert not ctx.motion.effort.any()
    report = to_dict(ctx, ranking)
    assert report["ranking"] == [] and report["loads"]["joints"] == []
    assert report["loads"]["drive"] is None and to_text(report)


def test_cranks_that_fit_together_only_as_drawn():
    # With no play at the pins. With the 0.2 mm of the load case the 0.25 mm misfit is taken up.
    joints = read(DESIGNS / "06_three_cranks" / "loadcase.toml")["joint"]
    tight = {name: table | {"clearance": "0 mm"} for name, table in joints.items()}
    _, ranking, modes, _ = analyse("06_three_cranks", joint=tight)
    assert modes["motion.range"].say == "as drawn it fits together only near 90 deg"
    assert modes["motion.range"].reserve[0] < 0.05
    assert not ranking.standings


def test_a_sweep_that_ends_on_a_dead_point():
    # Crank 20 mm and rod 60 mm are in line at 80 mm.
    _, _, modes, _ = analyse("08_pushed_crank")
    found = modes["motion.range"]
    assert found.reserve[0] == 0
    assert found.say == "the parts lock at 80 mm"
    assert "second crank" in found.fixes[0].why
    assert modes["drive.stall"].reserve[0] < 1 and not modes["drive.stall"].fixes


def test_a_dead_point_on_the_way_and_a_joint_past_its_limit():
    ctx, _, _, _ = analyse("09_barely_slides")
    motion = ctx.motion
    ctx.motion = replace(motion, dead=(motion.drive[10],))
    modes, missed = run_checks(ctx)
    assert "motion.range" not in {m.id for m in modes}
    (gap,) = [n for n in missed if n.where == "motion"]
    assert "only its own speed carries it past" in gap.reason
    ctx.motion = replace(motion, beyond={"rail": "rail goes too far"})
    found = next(m for m in run_checks(ctx)[0] if m.id == "motion.range")
    assert found.reserve[0] == 0 and found.say == "rail goes past its limit"


def test_an_output_that_nothing_drives():
    _, ranking, modes, _ = analyse("05_loose_flag", output={"joint": "flag_pivot"})
    assert modes["motion.output"].reserve[0] == 0
    assert modes["motion.output"].say == "nothing drives flag_pivot"
    assert not ranking.standings


def test_an_output_that_moves_too_little():
    # flag = dir(P - D) - acos((d^2 + 40^2 - 60^2) / (80 d)), from 84.92 to 108.81 deg
    want = {"joint": "flag_pivot", "travel": "40 deg"}
    _, ranking, modes, _ = analyse("05_loose_flag", "joined.asm.txt", output=want)
    found = modes["motion.output"]
    assert shown(found, "travel") == pytest.approx(23.9, rel=0.01)
    assert found.reserve[0] == pytest.approx(0.60, rel=0.01)
    assert found.say == "flag_pivot moves 23.9 of the 40 deg wanted"
    assert ranking.standings
    assert all(s.mode.kind != "works" for s in ranking.standings)
    _, _, modes, _ = analyse(
        "05_loose_flag", "joined.asm.txt", output={"joint": "flag_pivot", "travel": "24 deg"}
    )
    assert modes["motion.output"].reserve[0] == np.inf


def test_without_an_output_a_part_left_free_is_the_open_question():
    _, ranking, modes, gaps = analyse("05_loose_flag")
    assert "motion.output" not in modes
    assert gaps[0].reason == "say which joint is the output: nothing drives rod, flag"
    assert gaps[0].needs == ("[output] joint",)
    assert ranking.standings
    _, _, modes, gaps = analyse("05_loose_flag", "joined.asm.txt")
    assert modes["motion.output"].reserve[0] == np.inf and not gaps


def test_a_load_on_a_part_that_nothing_holds_gives_a_report():
    ctx, ranking, modes, _ = analyse("05_loose_flag", case="with_load.toml")
    assert modes["motion.output"].reserve[0] == 0
    assert modes["motion.output"].say == "nothing drives or holds rod, flag, and loads act on it"
    assert not ranking.standings and to_text(to_dict(ctx, ranking))


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ({"joint": "nothing"}, "nothing"),
        ({"travel": "4 deg"}, "give the joint"),
        ({"joint": "flag_pivot", "travel": "-4 deg"}, "above zero"),
        ({"joint": "flag_pivot", "travel": "4 mm"}, "travel"),
    ],
)
def test_output_mistakes(table, message):
    with pytest.raises(api.InputError, match=message):
        analyse("05_loose_flag", output=table)


def test_a_mechanism_that_locks_gets_a_report_and_not_an_error(capsys):
    folder = DESIGNS / "03_half_turn"
    args = ["run", str(folder / "main.asm.txt"), str(folder / "loadcase.toml")]
    assert cli.main(args) == 0
    assert "Not ranked" in capsys.readouterr().out
    files = {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}
    case = read(folder / "loadcase.toml")
    got = service.handle("run", {"files": files, "main": "main.asm.txt", "loadcase": case})
    assert got["ok"] and got["motion"]["bodies"]
