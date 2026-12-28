import numpy as np
import pytest

from beachmark3d.api import read_design
from beachmark3d.clashes import judge
from beachmark3d.web import service

SAMPLE = service.SAMPLES / "slider_crank"


def record(**changes) -> dict:
    found = {
        "a": "rod",
        "b": "base",
        "kind": "moving",
        "always": False,
        "depth_mm": 3.1,
        "fit_mm": 0,
        "share": 0.2,
        "at_value": 72,
        "point_a": [10, 0, 0],
        "point_b": [40, 0, 0],
        "world": [40, 2, 0],
    }
    return found | changes


def sent(*found, untested=()) -> dict:
    return {"found": list(found), "untested": list(untested), "meshed": 0}


@pytest.fixture(scope="module")
def mech():
    mech = read_design(SAMPLE / "main.asm.txt")
    from beachmark3d import loadcase

    mech.drive = loadcase.drive_from(mech, loadcase.read(SAMPLE / "loadcase.toml")["drive"])
    return mech


def test_a_deep_hit_is_a_failure_said_in_words(mech):
    (mode,), missed, notes = judge(mech, sent(record()))
    assert mode.kind == "works" and mode.reserve[0] == 0
    assert mode.said.startswith(
        "Rod hits base at 72 deg, 20% into the cycle, 3.1 mm deep, near x 40, y 2, z 0 mm."
    )
    assert "cut at least 4 mm" in mode.said
    np.testing.assert_allclose(mode.meet["parts"][0][1], [0.01, 0, 0])
    assert not missed
    assert len(notes) == 1


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"depth_mm": 0.3}, "within the 0.5 mm"),
        ({"depth_mm": 3.0, "fit_mm": 2.8}, "within the 0.5 mm"),
        ({"kind": "fixed"}, "held to each other"),
    ],
)
def test_slight_or_harmless_overlap_is_a_remark(mech, changes, words):
    modes, _, notes = judge(mech, sent(record(**changes)))
    assert not modes
    assert words in notes[-1]


def test_overlap_in_the_drawing_is_worded_as_that(mech):
    (mode,), _, _ = judge(mech, sent(record(kind="drawn")))
    assert mode.said.startswith("Rod overlaps base in the drawn position, 3.1 mm deep")
    assert "If this is not meant" in mode.said


def test_what_was_not_tested_is_listed(mech):
    _, missed, _ = judge(mech, sent(untested=[{"part": "rod", "why": "incomplete"}]))
    assert [(n.where, n.reason) for n in missed] == [("rod", "not all of its shape can be drawn")]
    _, (command_line,), _ = judge(mech, None)
    assert "open the design in the app" in command_line.reason


def test_a_pair_that_was_given_up_counts_against_the_verdict(mech):
    late = {"part": "rod", "other": "crank", "why": "too_long"}
    _, (gap,), _ = judge(mech, sent(untested=[late]))
    assert "whether it hits crank is not known" in gap.reason
    assert not gap.minor


@pytest.mark.parametrize(
    "bad",
    [
        {"a": "nothing"},
        {"depth_mm": float("nan")},
        {"depth_mm": -1},
        {"share": 2},
        {"point_a": [1, 2]},
        {"kind": "<b>"},
    ],
)
def test_clashes_that_cannot_be_read_are_refused(mech, bad):
    with pytest.raises(ValueError, match="cannot be read"):
        judge(mech, sent(record(**bad)))


def test_a_test_with_a_clash_puts_it_first_in_the_report_and_the_model():
    files, main = service.folder_files(SAMPLE / "main.asm.txt")
    from beachmark3d import loadcase

    payload = {
        "files": files,
        "main": main,
        "loadcase": loadcase.read(SAMPLE / "loadcase.toml"),
        "samples": 100,
        "clashes": sent(record()),
    }
    result = service.handle("run", payload)
    assert result["ok"], result
    report = result["report"]
    first = report["works"]["checks"][0]
    assert (first["title"], first["state"]) == ("Rod hits base", "fails")
    assert not any(row["mode"] == first["id"] for row in report["ranking"])
    assert report["verdict"].startswith("It won't work: rod hits base at 72 deg")
    assert "Change first: move rod or base aside" in report["verdict"]
    place = result["places"][first["id"]]
    assert place["t"] == 0.2
    assert [body for body, _ in place["meet"]] == ["rod", "base"]
    assert "Rod hits base at 72 deg" in result["html"]
    refused = service.handle("run", payload | {"clashes": {"found": 3}})
    assert not refused["ok"] and "cannot be read" in refused["error"]


def test_the_command_line_says_that_it_did_not_look():
    from beachmark3d import report
    from beachmark3d.api import analyse

    ctx, ranking = analyse(SAMPLE / "main.asm.txt", SAMPLE / "loadcase.toml", samples=100)
    found = report.to_dict(ctx, ranking)
    said = [n for n in found["not_assessed"] if n["title"] == "whether parts hit each other"]
    assert len(said) == 1
    assert "open the design in the app" in said[0]["reason"]
