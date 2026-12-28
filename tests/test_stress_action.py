"""The app's request for the stresses of a part: loads from the solver, shape from the page."""

import base64
import tomllib
from pathlib import Path

import fe_shapes as shapes
import numpy as np
import pytest

from beachmark3d.web import service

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
