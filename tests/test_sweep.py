"""Sweeping one value, searching for the value that meets a goal, and the map of two."""

import csv
import math
import shutil
from pathlib import Path

import pytest

from beachmark3d import loadcase, sweep
from beachmark3d.api import analyse, read_design
from beachmark3d.cli import main
from beachmark3d.web import service

PRESS = Path(__file__).parent.parent / "examples" / "slider_crank"


@pytest.fixture(scope="module")
def press():
    """(point of a value, variables) of the press."""
    data = loadcase.read(PRESS / "loadcase.toml")

    def design(params, shapes):
        return read_design(PRESS / "main.asm.txt", shapes, params or None)

    listed = sweep.variables(design({}, False), data)

    def point(**at):
        at = {key.replace("__", "."): x for key, x in at.items()}
        return sweep.point(design, data, at, listed, folder=PRESS)

    return point, listed


@pytest.fixture(scope="module")
def thick(press):
    return [press[0](rod__thick=x) for x in (6, 8, 10, 12, 14, 24)]


def reserve(point, ident):
    return point["results"][ident]["reserve"]


def test_the_worked_table_of_the_rod(thick):
    wear = [0.54, 0.72, 0.90, 1.08, 1.26, 2.16]
    heat = [0.574, 0.73, 0.883, 1.036, 1.187, 1.94]
    for point, w, h in zip(thick, wear, heat, strict=True):
        assert reserve(point, "crank_pin.bush_wear") == pytest.approx(w, rel=0.01)
        assert reserve(point, "crank_pin.overheating") == pytest.approx(h, rel=0.01)
        assert reserve(point, "main_bearing.overheating") == pytest.approx(1.11, rel=0.01)


def test_the_sentence_of_the_rod(press, thick):
    rod = sweep.find(press[1], "rod.thick")
    assert sweep.sentence(thick, rod) == (
        "From 11.5 mm every failure that was checked stays above 1×. "
        "From 13 mm the crank pin is no longer the weakest and more gains nothing: "
        "the main bearing overheats at 1.1×."
    )


def test_the_present_size_gives_the_numbers_of_a_plain_run(thick):
    ctx, ranking = analyse(PRESS / "main.asm.txt", PRESS / "loadcase.toml", samples=100)
    for standing in ranking.standings:
        here = thick[1]["results"].get(standing.mode.id)
        if here and here["reserve"] < 1e5:
            assert here["reserve"] == pytest.approx(standing.mode.reserve[0], rel=1e-4)


def test_the_crank_throw(press):
    throws = (8, 10, 15, 20, 25)
    points = [press[0](crank__throw=x) for x in throws]
    for point, wear in zip(points, (0.76, 0.75, 0.72, 0.69, 0.66), strict=True):
        assert reserve(point, "crank_pin.bush_wear") == pytest.approx(wear, rel=0.01)
    # By hand with a motor of 0.8 N m: 0.88 and 0.66. This one stalls at 27 kg cm.
    stronger = 27 * 0.0980665 / 0.8
    assert reserve(points[3], "drive.start") == pytest.approx(0.88 * stronger, rel=0.01)
    assert reserve(points[4], "drive.start") == pytest.approx(0.66 * stronger, rel=0.01)
    said = sweep.sentence(points, sweep.find(press[1], "crank.throw"))
    assert said.startswith("No size in this range is enough.")


def test_a_size_that_cannot_be_made_is_a_gap(press):
    points = [press[0](rod__thick=x) for x in (-1, 8, 10)]
    assert "results" not in points[0] and points[0]["gap"]
    found = sweep.summary(points, sweep.find(press[1], "rod.thick"))
    assert found["gaps"][0] and found["low"][0] is None
    assert all(line["values"][0] is None for line in found["lines"])


def made(xs, **lines):
    """Points with the given reserves, as `sweep.point` gives them."""
    return [
        {
            "at": {"size": x},
            "results": {
                f"{name}.wear": {"reserve": values[i], "title": f"{name} wears", "where": name}
                for name, values in lines.items()
            },
            "missed": [],
        }
        for i, x in enumerate(xs)
    ]


SIZE = {"key": "size", "unit": "mm", "group": "Sizes of the parts", "label": "Size"}


@pytest.mark.parametrize(
    ("lines", "said"),
    [
        (
            {"pin": [0.5, 0.8, 1.25]},
            "From 4 mm every failure that was checked stays above 1×. "
            "The pin wears first at every value.",
        ),
        (
            {"pin": [0.2, 0.3, 0.4]},
            "No size in this range is enough. The pin wears first at every value.",
        ),
        (
            {"pin": [2, 3, 4]},
            "Every failure that was checked stays above 1× over the whole range. "
            "The pin wears first at every value.",
        ),
    ],
)
def test_the_sentence_for_a_crossing_none_and_all(lines, said):
    at = [1, 2, 5]
    if said.startswith("From"):  # 0.8 at 2 and 1.25 at 8 cross 1 half way on a log scale
        at = [1, 2, 8]
    assert sweep.sentence(made(at, **lines), SIZE) == said


def test_it_passes_one_where_the_last_line_below_does():
    """The lowest line passes 1 where the pin does, not on the straight from 0.9 to the
    teeth's 1.01."""
    points = made([11, 13], pin=[0.9, 1.1], teeth=[1.01, 1.01])
    assert sweep.sentence(points, SIZE).startswith(
        "From 12 mm every failure that was checked stays above 1×."
    )


def test_copies_are_one_line_and_six_at_most_are_drawn():
    points = made([1, 2], **{f"pin {i}": [0.5, 2] for i in (1, 2, 3)})
    assert [x["label"] for x in sweep.lines(points)] == ["pin wears, all 3"]
    many = made([1, 2], **{f"p{chr(97 + i)}": [1 + i / 10, 3 - i / 10] for i in range(9)})
    assert len(sweep.chosen(sweep.lines(many), 2)) <= sweep.MOST_LINES


def test_the_smallest_size_that_holds(press):
    point, listed = press
    rod = sweep.find(listed, "rod.thick")
    points = []
    while (x := sweep.nearer(points, "rod.thick", 6, 30, 1.5, "smallest", "crank_pin")) is not None:
        points.append(point(rod__thick=x))
    answer = sweep.best(points, rod, 6, 30, 1.5, "smallest", "crank_pin")
    # The pin reaches 1.5 by heat between the tabled 14 mm (1.19) and 24 mm (1.94).
    assert answer["found"] == pytest.approx(18.2, abs=0.2)
    assert "crank pin" in answer["sides"][0] and len(answer["sides"]) == 2
    whole = sweep.best(points, rod, 6, 30)
    assert whole["found"] is None and "main bearing overheats" in whole["sides"][0]


def test_a_map_has_the_same_row_as_a_sweep(press):
    point, listed = press
    force = sweep.find(listed, "load.0.force")
    speed = sweep.find(listed, "drive.speed")
    forces = (15, 30, 45)
    points = [point(load__0__force=f, drive__speed=v) for v in (45, 60) for f in forces]
    row = [point(load__0__force=f) for f in forces]
    for a, b in zip(points[3:], row, strict=True):
        assert a["results"] == b["results"]
    said = sweep.map_sentence(points, force, speed)
    assert said.startswith("At 60 rpm it takes 2") and "crank pin" in said


def test_the_csv_has_heads_with_units(press, thick, tmp_path):
    rod = sweep.find(press[1], "rod.thick")
    rows = list(csv.reader(sweep.to_csv(sweep.table(thick, rod)).splitlines()))
    assert rows[0][0] == "Rod, thickness (mm)" and rows[0][1] == "Lowest reserve (×)"
    assert len(rows) == 7 and rows[1][0] == "6" and float(rows[1][1]) == pytest.approx(0.541, 0.01)


def test_a_value_that_is_not_there(press):
    with pytest.raises(Exception, match="rod.thick"):
        sweep.find(press[1], "rod.fat")


def test_spaced_holds_the_present_value():
    assert sweep.spaced(6, 24, 4, 8) == [6, 8, 12, 18, 24]
    assert sweep.spaced(6, 24, 4, 11) == [6, 11, 18, 24]
    assert 8 in sweep.spaced(6, 24, 9, 8) and sweep.spaced(1, 2, 2, 5) == [1, 2]


def test_the_command_line(tmp_path, capsys):
    out = tmp_path / "out.csv"
    run = ["sweep", str(PRESS / "main.asm.txt"), str(PRESS / "loadcase.toml")]
    assert (
        main([*run, "rod.thick", "8", "14", "--points", "3", "--steps", "24", "--csv", str(out)])
        == 0
    )
    said = capsys.readouterr().out
    assert "From 11" in said and "run into each other" in said and "Not assessed:" in said
    assert out.read_text(encoding="utf-8").startswith('"Rod, thickness (mm)"')
    assert main([*run, "rod.fat"]) == 2 and "rod.thick" in capsys.readouterr().err


def test_the_service_reads_tests_and_says(tmp_path):
    folder = tmp_path / "press"
    shutil.copytree(PRESS, folder)
    files, name = service.folder_files(folder / "main.asm.txt")
    base = {"files": files, "main": name, "loadcase": loadcase.read(PRESS / "loadcase.toml")}
    listed = service.handle("sweep_vars", base)["variables"]
    rod = next(v for v in listed if v["key"] == "rod.thick")
    assert rod["now"] == 8 and rod["unit"] == "mm"
    points = [
        service.handle("sweep_point", {**base, "at": {"rod.thick": x}})["point"] for x in (8, 14)
    ]
    search = {"low": 8, "high": 14, "goal": 1.5, "want": "smallest"}
    read = service.handle("sweep_read", {"points": points, "variable": rod, "search": search})
    assert read["ok"] and read["next"] is not None and math.isfinite(read["low"][0])
    shapes = service.handle("sweep_shapes", {**base, "params": {"rod": {"thick": "12 mm"}}})
    assert [b["name"] for b in shapes["bodies"]].count("rod") == 1
    assert not service.handle("sweep_point", {**base, "at": {"rod.thick": "12"}})["ok"]


def test_the_value_the_sentence_names_is_given_to_look_at():
    points = made([10, 14], pin=[0.5, 1.5], teeth=[1.2, 1.2])
    found = sweep.recommended(points, SIZE)
    assert f"From {found:g} mm" in sweep.sentence(points, SIZE)
    assert sweep.recommended(made([10, 14], pin=[1.1, 1.5], teeth=[1.2, 1.2]), SIZE) is None


def test_a_size_named_after_its_part_is_not_said_twice():
    variable = {"key": "crank.throw", "label": "Crank, crank throw", "unit": "mm", "now": 15.0}
    points = [{"at": {"crank.throw": x}, "results": {}, "missed": []} for x in (8.0, 25.0)]
    points[0]["results"]["pin.wear"] = {"reserve": 0.5, "title": "Pin wears", "where": "pin"}
    points[1]["results"]["pin.wear"] = {"reserve": 0.6, "title": "Pin wears", "where": "pin"}
    head = sweep.best(points, variable, 8.0, 25.0)["headline"]
    assert head == "No crank throw from 8 mm to 25 mm gives a reserve of at least 1.5."


def test_a_map_says_so_where_the_present_values_were_not_tried():
    across = {"key": "a", "label": "a", "unit": "N", "now": 15.0}
    up = {"key": "b", "label": "b", "unit": "rpm", "now": 45.0}
    points = [{"at": {"a": x, "b": y}, "results": {}} for x in (10.0, 20.0) for y in (30.0, 60.0)]
    said = sweep.map_sentence(points, across, up)
    now = "The values now, 15 N and 45 rpm, lie between those tried."
    assert said == f"{now} Draw the map again to see them."
