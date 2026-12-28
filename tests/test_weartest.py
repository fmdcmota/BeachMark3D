"""The bench test of a bush: the rig runs, and the comparison says where a measurement lies."""

import math
import shutil
from pathlib import Path

import pytest

from beachmark3d import api, cli, weartest

RIG = Path(__file__).resolve().parents[1] / "experiments" / "bush_wear"


@pytest.fixture
def rig(tmp_path):
    shutil.copytree(RIG, tmp_path / "rig")
    return tmp_path / "rig"


def test_the_rig_runs_and_wears_as_archard_says():
    ctx, ranking = api.analyse(RIG / "main.asm.txt", RIG / "loadcase.toml", samples=100)
    wear = next(s.mode for s in ranking.standings if s.mode.id == "bush.bush_wear")
    # 29.4 N on an 8 mm pin in 12 mm of PLA at 60 rpm, peak pressure 4F/(pi d L)
    depth = 7e-14 * 4 * 29.4 / (math.pi * 0.008 * 0.012) * math.pi * 0.008  # m a turn
    assert wear.figures["depth per cycle"][0] == pytest.approx(depth, rel=0.02)


def fill(rig, *lines):
    path = rig / "results.csv"
    path.write_text("\n".join(["hours,vertical_mm,horizontal_mm", *lines]), encoding="utf-8")
    return path


@pytest.mark.parametrize("grown, word, code", [(0.15, "inside", 0), (3.9, "above", 1)])
def test_a_measurement_is_placed(rig, capsys, grown, word, code):
    path = fill(rig, "0,8.20,8.20", f"60,{8.2 + grown},8.20")
    assert cli.main(["compare-test", str(path)]) == code
    assert word in capsys.readouterr().out


def test_an_empty_form_is_refused(rig):
    with pytest.raises(api.InputError):
        weartest.compare(rig / "results.csv")
    with pytest.raises(api.InputError):
        weartest.compare(fill(rig, "0,8.2,8.2", "10,eight,8.2"))
