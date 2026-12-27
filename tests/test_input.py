"""What is typed is used or refused, and what is assumed is said."""

import pytest

from beachmark3d import report
from beachmark3d.api import InputError, analyse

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


@pytest.mark.parametrize("given", ["com = ['1 mm', '0 mm', '0 mm']", "inertia = ['1 kg*m2', '1 kg*m2', '1 kg*m2']"])
def test_an_inertia_or_centre_without_a_mass_is_refused(tmp_path, given):
    design = machine(tmp_path, "")
    with pytest.raises(InputError, match=r"\[part.arm\]\.\w+ needs a mass too"):
        run(tmp_path, design, SWEEP + f"[part.arm]\n{given}\n")
