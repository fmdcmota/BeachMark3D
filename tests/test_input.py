"""What is typed is used or refused, and what is assumed is said."""

import re
from pathlib import Path

import pytest

from beachmark3d import report
from beachmark3d.api import InputError, analyse
from beachmark3d.partdown.expressions import place

HEADER = "partdown 3\n"
PLACE = " frame {} = place(origin: [{}], z: [0, 0, 1], x: [1, 0, 0])\n"


def machine(folder, moving, *extra):
    """An arm on a level shaft in a base. `moving` is what its part file holds."""
    frames = PLACE.format("a", "0, 0, 0")
    (folder / "base.part").write_text(f'{HEADER}part "Base" {{\n{frames}}}\n', encoding="utf-8")
    body = "\n".join([moving, *extra])
    (folder / "arm.part").write_text(f'{HEADER}part "Arm" {{\n{body}\n{frames}}}\n', "utf-8")
    text = f'{HEADER}assembly "Swing arm" {{\n use base = part("base.part")\n'
    text += ' use arm = part("arm.part")\n joint hub = revolute(base.a, arm.a, same_way: true)\n}\n'
    (folder / "main.asm").write_text(text, encoding="utf-8")
    return folder / "main.asm"


SWEEP = """
no_external_load = true
[drive]
joint = "hub"
sweep = ["0 deg", "90 deg"]
stroke_time = "10 s"
motor_torque = "1.5 N*m"
[duty]
life = "100 h"
"""


def run(folder, design, loadcase):
    path = folder / "loadcase.toml"
    path.write_text(loadcase, encoding="utf-8")
    ctx, ranking = analyse(design, path, samples=100, steps=24)
    return report.to_dict(ctx, ranking)


def pulled_bar(folder):
    """A printed bar 80 mm long that hangs from a pin and holds a hook."""
    upright = PLACE.format("a", "0, 0, 0")
    for name, body in (
        ("base", upright),
        ("rod", ' material "PLA"\n' + upright + PLACE.format("b", "0, 0, 80 mm")),
        ("hook", upright),
    ):
        (folder / f"{name}.part").write_text(f'{HEADER}part "{name}" {{\n{body}}}\n', "utf-8")
    lines = [f' use {n} = part("{n}.part")' for n in ("base", "rod", "hook")]
    lines.append(" joint top = revolute(base.a, rod.a, same_way: true, free: true)")
    lines.append(" joint low = revolute(rod.b, hook.a, same_way: true)")
    text = "\n".join([HEADER + 'assembly "Hanger" {', *lines, "}"])
    (folder / "main.asm").write_text(text, encoding="utf-8")
    return folder / "main.asm"


PULL = """
[drive]
joint = "top"
speed = "1 rpm"
[duty]
life = "10 h"
[[load]]
name = "pull"
body = "hook"
at = "a"
force = "800 N"
direction = [0, 0, 1]
[part.rod]
type = "link"
from = "top"
to = "low"
"""


def test_which_way_is_down_is_said_when_it_decides(tmp_path):
    # 2 kg at 100 mm is 1.96 N m on a level shaft, more than the motor has; along -z it is none.
    design = machine(tmp_path, " mass 2 kg\n com [100 mm, 0, 0]")
    found = run(tmp_path, design, SWEEP)
    assert "motor stalls would fail first" in found["verdict"]
    assert found["confidence"] != "clear"
    assert "assumed" in found["loads"]["notes"][0]
    assert "[gravity]" in report.to_text(found) and "[gravity]" in report.to_html(found)

    found = run(tmp_path, design, SWEEP + "[gravity]\ndirection = [0, 0, -1]\n")
    assert "Which way" not in found["verdict"]
    assert found["loads"]["notes"][0] == "weight acts along [0, 0, -1] of the design, as given"


@pytest.mark.parametrize(
    "given", ["com = ['1 mm', '0 mm', '0 mm']", "inertia = ['1 kg*m2', '1 kg*m2', '1 kg*m2']"]
)
def test_an_inertia_or_centre_without_a_mass_is_refused(tmp_path, given):
    design = machine(tmp_path, "")
    with pytest.raises(InputError, match=r"\[part.arm\]\.\w+ needs a mass too"):
        run(tmp_path, design, SWEEP + f"[part.arm]\n{given}\n")


@pytest.mark.parametrize("layers", ["", 'layers = "z"'])
def test_a_typed_layer_factor_is_used(tmp_path, layers):
    design = pulled_bar(tmp_path)
    link = f'd = "10 mm"\nlayer_factor = 0.15\n{layers}\n'
    found = run(tmp_path, design, PULL + link)
    mode = next(m for m in found["modes"] if m["mode"] == "rod.yield")
    assert mode["figures"]["layer factor"]["value"] == pytest.approx(0.15)


def test_a_link_is_round_or_flat_not_both(tmp_path):
    design = pulled_bar(tmp_path)
    with pytest.raises(InputError, match="either d, or width and thickness"):
        run(tmp_path, design, PULL + 'd = "10 mm"\nwidth = "10 mm"\nthickness = "2 mm"\n')


def test_a_type_left_open_in_a_draft_does_not_stop_the_run(tmp_path):
    design = machine(tmp_path, "")
    tables = '[joint.hub]\nd = "5 mm"\n[part.arm]\nfrom = "hub"\nwidth = "5 mm"\n'
    found = run(tmp_path, design, SWEEP + tables)
    open_ = {n["where"] for n in found["not_assessed"] if "type is still open" in n["reason"]}
    assert open_ == {"hub", "arm"}
    with pytest.raises(InputError, match="unknown key 'typ'"):
        run(tmp_path, design, SWEEP + '[joint.hub]\ntyp = "plain_pin"\n')


def test_a_typed_mass_keeps_the_measured_centre(tmp_path):
    design = machine(tmp_path, ' material "mild steel"')
    loadcase = 'no_external_load = true\n[gravity]\ndirection = [0, -1, 0]\n[duty]\nlife = "1 h"\n'
    loadcase += '[drive]\njoint = "hub"\nspeed = "600 rpm"\n[part.arm]\nmass = "2 kg"\n'
    loadcase += "[measured.arm]\nvolume_mm3 = 100000\ncom = [20, 0, 0]\n"
    loadcase += "inertia_mm5 = [[5e7, 0, 0], [0, 5e7, 0], [0, 0, 8e7]]\n"
    found = run(tmp_path, design, loadcase)
    hub = next(j for j in found["loads"]["joints"] if j["joint"] == "hub")
    # 2 kg x (20 pi rad/s)^2 x 20 mm, give or take its 19.6 N of weight.
    assert hub["radial"] == pytest.approx(158, abs=21)
    assert any("as if the mass given" in note for note in found["loads"]["notes"])


def test_the_report_says_what_was_tested(tmp_path):
    design = pulled_bar(tmp_path)
    found = run(tmp_path, design, PULL + 'd = "10 mm"\n')
    drive = "top turns all the time at 1 rpm"
    load = "pull: 800 N on hook at a, along [0, 0, 1] in world axes, all cycle"
    assert (found["test"]["drive"]["said"], found["test"]["loads"][0]["said"]) == (drive, load)
    assert load[1:] in report.to_text(found) and load[1:] in report.to_html(found)
    (tmp_path / "swing").mkdir()
    found = run(tmp_path / "swing", machine(tmp_path / "swing", ""), SWEEP)
    assert found["test"]["drive"]["said"] == (
        "hub sweeps from 0° to 90° and back, 10 s each way, starting and stopping smoothly"
    )


def test_the_first_failure_has_one_time(tmp_path):
    crank = Path(__file__).parents[1] / "examples" / "slider_crank"
    ctx, ranking = analyse(crank / "main.asm.txt", crank / "loadcase.toml", samples=100, steps=24)
    found = report.to_dict(ctx, ranking)
    life = found["ranking"][0]["life"]
    assert life["median"] == found["first_after"]["median"] < life["overall"]
    assert "Time to failure: the median" in report.to_text(found).replace("\n", " ")


@pytest.mark.parametrize(
    "line, said",
    [
        ("force = 30 N", 'line 2: a value with a unit needs quotes, such as force = "30 N"'),
        ("speed = 2.5e1 rpm  # fast", 'such as speed = "2.5e1 rpm"'),
        ("force = \u201c30 N\u201d", "line 2: use straight quotes"),
        ("force = = 1", "not valid TOML"),
    ],
)
def test_a_likely_slip_in_the_file_is_said_in_plain_words(tmp_path, line, said):
    path = tmp_path / "loadcase.toml"
    path.write_text(f"[drive]\n{line}\n", encoding="utf-8")
    with pytest.raises(InputError, match=re.escape(said)):
        run(tmp_path, machine(tmp_path, ""), path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("sign", ["+-", "+/-", "\u00b1"])
def test_a_spread_on_the_speed_is_named_as_one(tmp_path, sign):
    loadcase = SWEEP.replace("sweep", "speed = '60 rpm " + sign + " 10%'\n# sweep")
    loadcase = loadcase.replace("stroke_time", "# stroke_time")
    with pytest.raises(InputError, match="speed takes one value without a spread"):
        run(tmp_path, machine(tmp_path, ""), loadcase)


@pytest.mark.parametrize("key, meant", [("orgin", "origin"), ("xdir", "x")])
def test_a_misspelt_word_in_place_is_named(key, meant):
    with pytest.raises(ValueError, match=rf"has no '{key}'. Did you mean '{meant}'"):
        place([], {key: [0.0, 0.0, 0.0]})


def test_layer_factor_on_a_part_that_is_not_printed_is_refused(tmp_path):
    design = pulled_bar(tmp_path)
    link = 'd = "10 mm"\nmaterial = "mild steel"\nlayer_factor = 0.5\n'
    with pytest.raises(InputError, match="steel is not printed, so it has no layers"):
        run(tmp_path, design, PULL + link)
