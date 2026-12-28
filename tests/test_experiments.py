"""Experiments at home: what the readings say, and what a setup with them does."""

import math
import tomllib

import pytest

from beachmark3d import experiments, loadcase, report
from beachmark3d.api import analyse_mechanism, read_design
from beachmark3d.library import Library
from beachmark3d.web import service

LIBRARY = Library.load()
TILT = {"keeps": [13, 13.5, 14, 14.5, 15], "date": "2026-12-28", "temperature": "21"}
# 30 N on a 5 mm pin in an 8 mm bush, 100 rpm for 8 h, play 0.20 to 0.42 mm.
PIN = {"d": 5, "length": 8, "mass": 30 / 9.81, "rpm": 100, "hours": 8}
PIN |= {"before": "0.20", "after": "0.42", "date": "2026-12-28"}


def found(kind: str, readings: dict) -> dict:
    return experiments.evaluate(kind, "PLA", "steel", readings, LIBRARY)


def test_friction_worked_example():
    out = experiments.friction(TILT)
    low, mean, high = out["mu"]
    assert mean == pytest.approx(0.2494, rel=0.01)
    assert out["scatter"] == pytest.approx(0.0341, rel=0.01)
    assert (high - low) / 2 == pytest.approx(0.0506, rel=0.01)
    assert found("friction", TILT)["said"] == "Friction 0.25, between 0.20 and 0.30."
    assert found("friction", TILT)["was"] == "The table said 0.11 to 0.55."
    assert out["source"] == "measured by you by tilting, 5 readings, 28 December 2026, at 21 °C"


def test_a_ruler_and_an_angle_agree():
    heights = [200 * math.sin(math.radians(a)) for a in TILT["keeps"]]
    by_ruler = experiments.friction({"read": "height", "length": 200, "keeps": heights})
    assert by_ruler["mu"] == pytest.approx(experiments.friction(TILT)["mu"], rel=0.005)


def test_equal_readings_are_not_taken_as_exact():
    out = experiments.friction({"keeps": [14, 14, 14]})
    low, mean, high = out["mu"]
    assert out["scatter"] > 0
    assert (high - low) / 2 > 0.15 * mean


def test_more_scatter_and_fewer_readings_widen():
    def width(readings):
        low, _, high = experiments.friction({"keeps": readings})["mu"]
        return high - low

    assert width([12, 14, 16]) > width([13, 14, 15])
    assert width([13, 14, 15]) > width([13, 14, 15] * 3)


def test_friction_at_rest_is_kept_apart():
    out = experiments.friction(TILT | {"starts": [15, 15.5, 16, 16.5, 17]})
    low, ratio, high = out["static"]
    assert out["mu"] == experiments.friction(TILT)["mu"]
    assert ratio == pytest.approx(math.tan(math.radians(16)) / math.tan(math.radians(14)), rel=0.01)
    assert 1 <= low < ratio < high
    below = experiments.friction(TILT | {"starts": [11, 11, 11]})
    assert below["static"][1] == 1 and below["remarks"]
    few = experiments.friction(TILT | {"starts": [15, 16]})
    assert few["static"] is None and few["remarks"]


@pytest.mark.parametrize(
    ("readings", "why"),
    [
        ({"keeps": [13, 14]}, "at least three"),
        ({"keeps": [13, 14, 70]}, "70° is so steep"),
        ({"keeps": [0.5, 14, 14]}, "so shallow"),
        ({"keeps": [13, "x", 14]}, "not a number"),
        ({"keeps": [13, 14, 15], "read": "height"}, "length of the strip"),
        ({"keeps": [13, 14, 250], "read": "height", "length": 200}, "cannot be reached"),
        (TILT | {"date": "yesterday"}, "date"),
        (TILT | {"temperature": 900}, "Celsius"),
    ],
)
def test_friction_refusals(readings, why):
    with pytest.raises(experiments.Refused, match=why):
        experiments.friction(readings)


def test_wear_worked_example():
    out = experiments.wear(PIN, 0.04)
    low, k, high = (x / 1e-9 for x in out["wear_rate"])  # mm3/(N m)
    assert out["distance"] == pytest.approx(754, rel=0.01)
    assert out["pv"] == pytest.approx(0.020, rel=0.03)
    assert k == pytest.approx(3.1e-4, rel=0.02)
    assert out["factor"] == pytest.approx(1.42, rel=0.01)
    assert high / k == pytest.approx(k / low)


def test_repeated_readings_of_the_play_can_only_widen():
    one = experiments.wear(PIN, 0.04)["factor"]
    close = experiments.wear(PIN | {"before": "0.20 0.20 0.20", "after": "0.42 0.42 0.42"}, 0.04)
    loose = experiments.wear(PIN | {"before": "0.14 0.20 0.26", "after": "0.36 0.42 0.48"}, 0.04)
    assert close["factor"] == pytest.approx(one)
    assert loose["factor"] > one


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"after": "0.24"}, "Too little wear"),
        ({"mass": 30, "rpm": 300}, "melt before it wears"),
        ({"hours": ""}, "hours"),
        ({"d": 0}, "above zero"),
        ({"before": ""}, "before and after"),
        ({"before": "-0.1"}, "below zero"),
    ],
)
def test_wear_refusals(change, why):
    with pytest.raises(experiments.Refused, match=why):
        experiments.wear(PIN | change, 0.04)


def test_a_result_outside_the_table_is_said():
    assert found("friction", {"keeps": [40, 41, 42]})["outside"]
    assert found("friction", TILT)["outside"] is None


def test_which_inputs_an_experiment_can_find():
    assert experiments.offer("PLA on steel.friction", LIBRARY)["kind"] == "friction"
    assert experiments.offer("PLA on steel.wear_rate", LIBRARY)["pv_limit"] == pytest.approx(0.04)
    for key in ("crank_pin.friction", "PLA on steel, greased.friction", "PLA.E", "duty.life"):
        assert experiments.offer(key, LIBRARY) is None


def test_the_range_written_is_never_narrower():
    out = experiments.written((0.19866, 0.24937, 0.30007), "x")
    assert (out["low"], out["nominal"], out["high"]) == ("0.198", "0.249", "0.301")
    assert experiments.written((0.2, 0.25, 0.3), "x")["low"] == "0.2"


@pytest.fixture(scope="module")
def press() -> dict:
    return next(s for s in service.handle("samples", {})["samples"] if s["id"] == "slider_crank")


@pytest.fixture(scope="module")
def pair() -> dict:
    tilted = found("friction", TILT | {"starts": [15, 15.5, 16, 16.5, 17]})["values"]
    return {"a": "PLA", "b": "steel", **tilted, **found("wear", PIN)["values"]}


def analysed(press, setup, tmp_path):
    for name, text in press["files"].items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    ctx, ranking = analyse_mechanism(read_design(tmp_path / press["main"]), setup, samples=100)
    return ctx, report.to_dict(ctx, ranking)


def test_a_setup_with_the_pair(press, pair, tmp_path):
    lc = press["loadcase"]
    before, was = analysed(press, lc, tmp_path)
    after, now = analysed(press, {**lc, "pair": [pair]}, tmp_path)
    old = {k: r.value for k, r in before.sampler.records.items()}
    new = {k: r.value for k, r in after.sampler.records.items()}
    changed = {k for k in old if (old[k].nominal, old[k].low) != (new[k].nominal, new[k].low)}
    assert changed == {"PLA on steel.friction", "PLA on steel.wear_rate", "drive.static_friction"}
    assert after.mech.drive.static.source.startswith("measured by you")
    inputs = {i["key"]: i for i in now["inputs"]}
    for key in changed - {"drive.static_friction"}:
        assert inputs[key]["from"].startswith("measured by you")
        assert inputs[key]["origin"] == "user" and not inputs[key]["assumed"]
        assert inputs[key]["experiment"]["table"] != inputs[key]["value"]
    assert was["experiments"] == []
    what = [e["what"] for e in now["experiments"]]
    assert what == ["Friction", "Friction at rest, times moving", "Wear rate"]
    assert "keeps sliding at 13, 13.5" in now["experiments"][0]["readings"]
    assert "MEASURED BY YOU" in report.to_text(now)
    assert "<h2>Measured by you</h2>" in report.to_html(now)


def test_a_value_typed_for_a_joint_is_kept_and_said(press, pair, tmp_path):
    joints = dict(press["loadcase"]["joint"])
    joints["crank_pin"] = {**joints["crank_pin"], "friction": 0.3}
    setup = {**press["loadcase"], "joint": joints, "pair": [pair]}
    setup["drive"] = {**setup["drive"], "static_friction": 1.5}
    ctx, out = analysed(press, setup, tmp_path)
    assert ctx.sampler.records["crank_pin.friction"].value.nominal == 0.3
    assert ctx.mech.drive.static.nominal == 1.5
    assert any("crank_pin: the friction typed" in n for n in out["loads"]["notes"])


def test_the_setup_file_round_trip(press, pair):
    data = {**press["loadcase"], "pair": [pair]}
    assert tomllib.loads(loadcase.to_toml(data))["pair"] == [pair]
    saved = service.handle("toml", {"loadcase": data})
    assert saved["ok"] and "[[pair]]" in saved["text"]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"a": "wood"}, "no pair wood on steel"),
        ({"colour": "red"}, "unknown key colour"),
        ({"mu": {"low": "0.3", "nominal": "0.2", "high": "0.4", "source": "x"}}, "low <= nominal"),
        ({"mu": {"nominal": "0.2"}}, "needs low"),
    ],
)
def test_a_wrong_pair_is_refused(press, pair, tmp_path, change, why):
    with pytest.raises(Exception, match=why):
        analysed(press, {**press["loadcase"], "pair": [pair | change]}, tmp_path)


def test_the_app_asks_the_same_functions():
    asked = {"kind": "friction", "a": "PLA", "b": "steel", "readings": TILT}
    assert service.handle("experiment", asked) == {"ok": True, **found("friction", TILT)}
    short = service.handle("experiment", asked | {"readings": {"keeps": [1]}})
    assert not short["ok"] and "at least three" in short["error"]
