"""Each input at the ends of its range, the reasons kept in the setup, and the report's title."""

import shutil
import tomllib
from pathlib import Path

import pytest

from beachmark3d import loadcase, numbers, report
from beachmark3d.api import InputError, analyse, read_design

FOLDER = Path(__file__).parents[1] / "examples" / "slider_crank"
WHY = {"why": {"load.press.force": "Luggage scale, three pulls"}, "report": {"author": "A. Person"}}


def _ends(key):
    data = loadcase.read(FOLDER / "loadcase.toml")
    return numbers.ends(
        lambda: read_design(FOLDER / "main.asm.txt"), data, key, steps=72, folder=FOLDER
    )


def test_wear_goes_as_one_over_the_wear_rate():
    """Archard: depth is in proportion to k, so the reserve against it is one over k."""
    found = _ends("")
    low, high = found["low"], found["high"]
    assert low == high and not found["used"]

    ctx, _ = analyse(FOLDER / "main.asm.txt", FOLDER / "loadcase.toml", samples=0)
    key = next(k for k in ctx.sampler.records if k.endswith(".wear_rate") and " on " in k)
    value = ctx.sampler.records[key].value
    found = _ends(key)
    assert found["used"]
    assert found["high"]["mode"].endswith(".bush_wear")
    by_hand = low["reserve"] * value.nominal / value.high
    # The wear that leads at typical values grows as k does, unless it is not yet the lowest.
    assert found["high"]["reserve"] <= low["reserve"]
    assert found["high"]["reserve"] >= by_hand * 0.999


def test_an_input_is_held_at_its_end_in_every_job():
    data = loadcase.read(FOLDER / "loadcase.toml")
    data["case"] = {"one": {"share": 0.5}, "two": {"share": 0.5}}
    ctx, _ = analyse(FOLDER / "main.asm.txt", FOLDER / "loadcase.toml", samples=0)
    key = next(k for k in ctx.sampler.records if k.endswith(".wear_rate") and " on " in k)
    found = numbers.ends(
        lambda: read_design(FOLDER / "main.asm.txt"), data, key, steps=72, folder=FOLDER
    )
    assert found["used"] and found["high"]["reserve"] < found["low"]["reserve"]


def test_reasons_are_kept_and_change_no_result(tmp_path):
    shutil.copytree(FOLDER, tmp_path / "press")
    setup = tmp_path / "press" / "loadcase.toml"
    data = loadcase.read(setup) | WHY
    text = loadcase.to_toml(data)
    assert tomllib.loads(text)["why"] == WHY["why"]
    plain = analyse(tmp_path / "press" / "main.asm.txt", setup, samples=0)
    setup.write_text(text, encoding="utf-8")
    ctx, ranking = analyse(tmp_path / "press" / "main.asm.txt", setup, samples=0)
    assert ranking.verdict == plain[1].verdict
    assert [s.reserve for s in ranking.standings] == [s.reserve for s in plain[1].standings]

    found = report.to_dict(ctx, ranking)
    page = report.to_html(found)
    assert "A. Person" in page and "no reason given" in page
    assert "Numbers and reasons" in page and 'class="contents"' in page
    one = report.one_page(found)
    for gap in found["not_assessed"]:
        assert report._e(report._words(gap["where"])) in one
    assert "not a certification" in one


def test_a_reason_has_to_be_text(tmp_path):
    data = loadcase.read(FOLDER / "loadcase.toml") | {"why": {"x": 1}}
    with pytest.raises((InputError, loadcase.LoadCaseError)):
        loadcase.apply(read_design(FOLDER / "main.asm.txt"), data)
