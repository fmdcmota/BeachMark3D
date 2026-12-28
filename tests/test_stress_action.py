"""The app's request for the stresses of a part: loads from the solver, shape from the page."""

import base64
import tomllib
from pathlib import Path

import fe_shapes as shapes
import numpy as np
import pytest

from beachmark3d.web import service, stress

LEG = Path(__file__).parent.parent / "examples" / "slider_crank"


def request(part, points, triangles):
    packed = {
        "v": base64.b64encode(np.asarray(points, "<f4").tobytes()).decode(),
        "t": base64.b64encode(np.asarray(triangles, "<u4").tobytes()).decode(),
    }
    return {
        "files": {p.name: p.read_text(encoding="utf-8") for p in LEG.glob("*.txt")},
        "main": "main.asm.txt",
        "loadcase": tomllib.loads((LEG / "loadcase.toml").read_text(encoding="utf-8")),
        "part": part,
        "mesh": packed,
    }


def test_stress_of_a_part():
    # A plain bar stands in for the ram: it is the shape that the page would send.
    points, triangles = shapes.box(-20, 20, -10, 10, -10, 10)
    answer = service.handle("stress", request("ram", points, triangles))
    assert answer["ok"], answer
    found = answer["stress"]
    assert found["peak"] > 0
    assert found["reserve"] == pytest.approx(found["strength"] / found["peak"], rel=1e-4)
    assert {load["name"] for load in found["loads"]}
    count = len(np.frombuffer(base64.b64decode(answer["mesh"]["v"]), "<f4")) // 3
    assert count == len(np.frombuffer(base64.b64decode(answer["mesh"]["stress"]), "<f4"))


def test_stress_refuses_in_words():
    points, triangles = shapes.box(0, 10, 0, 10, 0, 10)
    assert "choose a part" in service.handle("stress", request("nut", points, triangles))["error"]
    open_shape = service.handle("stress", request("ram", points, triangles[:-1]))
    assert "not closed" in open_shape["error"]


def test_teeth_are_loaded_where_they_are(monkeypatch):
    """The winch's gear pair names only its joints: the tooth force is still the wheel's."""
    seen = {}

    def stop(points, triangles, forces, *args, **more):
        seen.update({f.name: f for f in forces})
        raise ValueError("far enough")

    monkeypatch.setattr(stress.fe_part, "analyse", stop)
    winch = LEG.parent / "geared_winch"
    for part, outside in (("wheel", 47.0), ("shaft", 4.0)):
        seen.clear()
        asked = request(part, *shapes.extrude(shapes.circle(outside, 60), -5, 5))
        asked["files"] = {p.name: p.read_text(encoding="utf-8") for p in winch.glob("*.txt")}
        asked["loadcase"] = tomllib.loads((winch / "loadcase.toml").read_text(encoding="utf-8"))
        service.handle("stress", asked)
        force = np.linalg.norm(seen["reduction"].force)
        if part == "wheel":  # 30 N on a 15 mm drum, taken off at 45 mm by 20 degree teeth
            assert seen["reduction"].kind == "teeth"
            assert force == pytest.approx(10 / np.cos(np.radians(20)), rel=0.1)
        else:  # the same force, come in through the key with the arm it had
            assert seen["reduction"].kind == "joint"
            assert abs(seen["reduction"].moment[2]) == pytest.approx(450, rel=0.1)


def test_stress_refuses_a_part_that_is_not_solid():
    asked = request("rod", *shapes.box(0, 40, 0, 10, 0, 10))
    asked["loadcase"]["part"]["rod"]["infill"] = "15%"
    answer = service.handle("stress", asked)
    assert not answer["ok"] and "infill" in answer["error"]


def test_stress_with_a_material_of_ones_own():
    asked = request("rod", *shapes.box(0, 40, 0, 10, 0, 10))
    asked["loadcase"]["material"] = [{"name": "My PLA", "copy_of": "PLA", "printed": True}]
    for name, text in asked["files"].items():
        if name.startswith("rod"):
            assert 'material "PLA"' in text
            asked["files"][name] = text.replace('material "PLA"', 'material "My PLA"')
    answer = service.handle("stress", asked)
    assert answer["ok"] and answer["stress"]["material"] == "My PLA", answer
