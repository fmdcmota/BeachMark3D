"""The working of a result must come to the result, and be plain arithmetic."""

import math
from pathlib import Path

import pytest

from beachmark3d import report, working
from beachmark3d.api import analyse

EXAMPLES = Path(__file__).parents[1] / "examples"
# Results that have no working yet. Anything else that was checked must have one.
WITHOUT = {"range", "output", "mesh", "drives_back", "screw_overload", "screw_fatigue"}


@pytest.fixture(scope="module", params=["hinged_lid", "slider_crank", "geared_winch"])
def tested(request):
    folder = EXAMPLES / request.param
    return analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=20)


def _modes(ranking):
    checked = [m for c in ranking.works.checks for m in (c.mode, *c.also)]
    return {m.id: m for m in [*checked, *(s.mode for s in ranking.standings)]}


def test_every_working_gives_its_reserve(tested):
    ctx, ranking = tested
    modes = _modes(ranking)
    before = set(ctx.sampler.records)
    sheets = working.every(ctx, list(modes.values()))
    assert set(ctx.sampler.records) == before  # it draws nothing of its own
    for ident, mode in modes.items():
        end = ident.rsplit(".", 1)[-1]
        if not math.isfinite(mode.reserve[0]) or end in WITHOUT or ident == "shaft.fatigue":
            continue
        assert ident in sheets, ident
    for ident, sheet in sheets.items():
        values = {i["symbol"]: None for i in sheet["inputs"]}
        context = working.nominal(ctx)
        for item in sheet["inputs"]:
            values[item["symbol"]] = context.sampler.records[item["key"]].samples[0]
        for step in sheet["steps"]:
            if step["formula"]:
                found = working.evaluate(step["formula"], values)
                assert found == pytest.approx(step["value"], rel=1e-9), ident
            values[step["symbol"]] = step["value"]
        assert sheet["steps"][-1]["value"] == pytest.approx(modes[ident].reserve[0], rel=0.005)


@pytest.mark.parametrize(
    "formula", ["__import__('os')", "a.real", "a if a else 1", "[a]", "open('x')", "a; a"]
)
def test_only_arithmetic_is_worked_out(formula):
    with pytest.raises((ValueError, SyntaxError, KeyError)):
        working.evaluate(formula, {"a": 1.0})


def test_how_a_formula_is_written():
    assert working.written("3 * π * d**2 / (a - b)", {"d": "5 mm"}) == "3 × π × (5 mm)² / (a − b)"
    assert working.written("1 / (1 / a + 1 / b)", {}) == "1 / (1 / a + 1 / b)"


def test_bush_wear_by_hand():
    """k 4 W / (pi d L) a cycle, against the depth allowed, over the wanted cycles."""
    folder = EXAMPLES / "slider_crank"
    ctx, ranking = analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=0)
    sheets = working.every(ctx, list(_modes(ranking).values()))
    sheet = next(s for ident, s in sheets.items() if ident.endswith(".bush_wear"))
    steps = {s["symbol"]: s["value"] for s in sheet["steps"]}
    values = {i["symbol"]: i for i in sheet["inputs"]}
    keys = {s: ctx.sampler.records[i["key"]].samples[0] for s, i in values.items()}
    depth = keys["k"] * 4 * steps["W"] / (math.pi * keys["d"] * keys["L"])
    assert steps["n"] == pytest.approx(keys["h_a"] / depth / steps["N"], rel=1e-6)


def test_report_holds_the_working():
    folder = EXAMPLES / "hinged_lid"
    ctx, ranking = analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=0)
    found = report.to_dict(ctx, ranking)
    page = report.to_html(found)
    assert found["working"]
    assert "The working" in page
    for sheet in found["working"].values():
        assert sheet["question"] in page or "&#x27;" in page
