"""Small mechanisms drawn here, set away from the origin and tilted, and the drafts for them."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pytest

from beachmark3d import loadcase
from beachmark3d.measure import suggest
from beachmark3d.model import Body, Frame, Joint, Mechanism, Origin, Value

try:
    from beachmark3d.partdown.shape import Cylinder, Shape
except ImportError:

    @dataclass
    class Cylinder:
        origin: np.ndarray
        axis: np.ndarray
        radius: float
        start: float
        end: float
        hole: bool
        feature: str

    @dataclass
    class Shape:
        tree: dict | None
        gaps: list
        cylinders: list
        complete: bool
        color: str | None


def _tilt() -> Frame:
    """40 degrees about (1, 2, 2)/3, then moved well away from the origin."""
    x, y, z = np.array([1.0, 2.0, 2.0]) / 3
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    a = math.radians(40)
    rot = np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k
    return Frame(np.array([0.3, -0.2, 0.5]), rot)


TILT = _tilt()


def place(x=0.0, y=0.0, z=0.0) -> Frame:
    """A pose given in mm in the design's own axes."""
    return Frame(np.array([x, y, z]) / 1000)


def cyl(d, start, end, hole, x=0.0, y=0.0) -> Cylinder:
    """A cylinder along the part's z; all in mm."""
    origin = np.array([x, y, 0.0]) / 1000
    axis = np.array([0.0, 0.0, 1.0])
    return Cylinder(origin, axis, d / 2000, start / 1000, end / 1000, hole, "f")


def build(parts: dict, joints: list, trees: dict | None = None, teeth: dict | None = None):
    """`parts` name -> (pose, material, cylinders). Each joint is
    (name, kind, parent, child, (x, y, z) in mm) with its axis along the design's z."""
    mech = Mechanism("test")
    for name, (pose, material, cylinders) in parts.items():
        body = Body(name, material=material, placement=TILT @ pose)
        body.cylinders = cylinders
        body.shape = Shape((trees or {}).get(name), [], cylinders, True, None)
        for key, number in (teeth or {}).get(name, {}).items():
            unit = "mm" if key == "module" else ""
            si = number / 1000 if key == "module" else number
            body.params[f"gear.{key}"] = Value(si, unit, Origin.DESIGN, "test")
        mech.bodies[name] = body
    for name, kind, parent, child, at in joints:
        world = TILT @ place(*at)
        base = mech.bodies[parent].placement if parent != "world" else Frame()
        mech.joints[name] = Joint(
            name,
            kind,
            parent,
            child,
            base.inverse() @ world,
            mech.bodies[child].placement.inverse() @ world,
        )
    return mech


def pinned(parent_cylinders, child_cylinders, material="PLA"):
    """A frame held to the ground and one arm on it, joined at (10, 20, 0)."""
    mech = build(
        {
            "frame": (place(10, 20, 0), material, parent_cylinders),
            "arm": (place(10, 20, 0), material, child_cylinders),
        },
        [("pivot", "revolute", "frame", "arm", (10, 20, 0))],
    )
    mech.joints["ground"] = Joint("ground", "fixed", "world", "frame")
    return mech


def toml(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "{" + ", ".join(f'"{k}" = {toml(v)}' for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    return f'"{value}"'


def accepted(mech, draft, tmp_path, answers: dict) -> None:
    """The draft with its asks answered loads."""
    case = draft.loadcase
    for path, value in answers.items():
        table = case
        *keys, last = path.split(".")
        for key in keys:
            table = table.setdefault(key, {})
        table[last] = value
    asked = {a["path"] for a in draft.asks}
    assert set(answers) - {"load"} <= asked
    path = tmp_path / "case.toml"
    path.write_text("\n".join(f"{k} = {toml(v)}" for k, v in case.items()), encoding="utf-8")
    loadcase.apply(mech, path)


def drive_answers(body="arm") -> dict:
    load = {"body": body, "force": "5 N", "direction": "against_motion"}
    return {
        "drive.speed": "30 rpm",
        "duty.life": "10 h",
        "drive.motor_torque": "1 N*m",
        "load": [load],
    }


def note(draft, path) -> str:
    return next(n["from"] for n in draft.notes if n["path"] == path)


def every_value_has_a_note(draft) -> None:
    def leaves(table, prefix):
        for key, value in table.items():
            if isinstance(value, dict):
                yield from leaves(value, f"{prefix}{key}.")
            else:
                yield prefix + key

    assert sorted(leaves(draft.loadcase, "")) == sorted(n["path"] for n in draft.notes)


def test_shaft_in_bore(tmp_path):
    # Shaft 5 mm over z -2..10 in the frame, hole 5.2 mm over z 0..8 in the arm:
    # overlap 0..8 = 8 mm, clearance 0.2 mm.
    mech = pinned([cyl(5, -2, 10, False)], [cyl(5.2, 0, 8, True)])
    draft = suggest(mech)
    joint = draft.loadcase["joint"]["pivot"]
    assert joint == {
        "type": "plain_pin",
        "d": "5 mm",
        "length": "8 mm",
        "clearance": "0.2 mm",
        "pin_fixed_to": "parent",
        "support": "single",
        "pin": "PLA",
        "bush": "PLA",
    }
    assert note(draft, "joint.pivot.d") == "measured"
    every_value_has_a_note(draft)
    accepted(mech, draft, tmp_path, drive_answers())


def test_separate_pin_through_two_bores(tmp_path):
    # Two 4 mm holes, z -6..0 and 0.5..5.5: 0.5 mm apart. Neither straddles, so the pin is
    # taken as held by the frame and the 5 mm bore of the arm turns on it.
    mech = pinned([cyl(4, -6, 0, True)], [cyl(4, 0.5, 5.5, True)])
    draft = suggest(mech)
    joint = draft.loadcase["joint"]["pivot"]
    assert (joint["d"], joint["length"], joint["pin"]) == ("4 mm", "5 mm", "hardened steel")
    assert joint["pin_fixed_to"] == "parent"
    assert "clearance" not in joint
    for key in ("d", "length", "pin", "pin_fixed_to"):
        assert note(draft, f"joint.pivot.{key}") == "guess"
    assert any(a["path"] == "joint.pivot.pin" for a in draft.asks)
    accepted(mech, draft, tmp_path, drive_answers())


def test_double_support(tmp_path):
    # The arm's ears are at z -5..-0.1 and 8.1..11 around the frame's bore 0..8: the arm
    # holds the pin, length is the frame's 8 mm, side the thinner ear, 11 - 8.1 = 2.9 mm.
    mech = pinned([cyl(3, 0, 8, True)], [cyl(3, -5, -0.1, True), cyl(3, 8.1, 11, True)])
    draft = suggest(mech)
    joint = draft.loadcase["joint"]["pivot"]
    assert (joint["support"], joint["side"], joint["length"]) == ("double", "2.9 mm", "8 mm")
    assert joint["pin_fixed_to"] == "child"
    accepted(mech, draft, tmp_path, drive_answers())


def test_two_equal_candidates_are_asked(tmp_path):
    # 5 mm in 5.2 mm and, further along, 8 mm in 8.2 mm: both have 0.2 mm clearance.
    mech = pinned(
        [cyl(5, 0, 10, False), cyl(8, 10, 14, False)],
        [cyl(5.2, 0, 10, True), cyl(8.2, 10, 14, True)],
    )
    draft = suggest(mech)
    joint = draft.loadcase["joint"]["pivot"]
    assert "d" not in joint
    assert "length" not in joint
    question = next(a["question"] for a in draft.asks if a["path"] == "joint.pivot.d")
    assert "5 mm (10 mm long" in question
    assert "8 mm (4 mm long" in question
    answers = drive_answers() | {"joint.pivot.d": "5 mm", "joint.pivot.length": "10 mm"}
    accepted(mech, draft, tmp_path, answers)


def test_off_axis_and_skew_cylinders_are_ignored():
    # 0.5 mm off the axis is beyond the 0.1 mm allowed.
    mech = pinned([cyl(5, 0, 10, False, x=0.5)], [cyl(5.2, 0, 8, True)])
    assert "d" not in suggest(mech).loadcase["joint"]["pivot"]


def test_bearing_seat(tmp_path):
    # A 22 mm hole with an 8 mm shaft in it: only the 608 has a 22 mm outside.
    mech = pinned([cyl(22, 0, 7, True)], [cyl(8, -3, 15, False)])
    draft = suggest(mech)
    assert draft.loadcase["joint"]["pivot"] == {"type": "rolling_bearing", "d": "8 mm"}
    assert note(draft, "joint.pivot.type") == "guess"
    paths = [a["path"] for a in draft.asks]
    assert "joint.pivot.C" in paths
    answers = drive_answers() | {"joint.pivot.C": "3.45 kN", "joint.pivot.C0": "1.37 kN"}
    accepted(mech, draft, tmp_path, answers)


def test_no_cylinders(tmp_path):
    mech = pinned([], [], material=None)
    draft = suggest(mech)
    assert draft.loadcase == {
        "drive": {"joint": "pivot"},
        "joint": {"pivot": {"type": "plain_pin"}},
    }
    paths = [a["path"] for a in draft.asks]
    assert paths[:4] == ["drive.speed", "load", "duty.life", "drive.motor_torque"]
    assert paths[4:] == [
        "joint.pivot.d",
        "joint.pivot.length",
        "joint.pivot.pin",
        "joint.pivot.bush",
    ]
    every_value_has_a_note(draft)
    answers = drive_answers() | {"joint.pivot.d": "5 mm", "joint.pivot.length": "8 mm"}
    accepted(mech, draft, tmp_path, answers)


def gear_pair(centres, teeth_b):
    mech = build(
        {
            "base": (place(), "PLA", []),
            "small": (place(), "PLA", [cyl(5, -4, 4, True)]),
            "big": (place(centres), "PLA", [cyl(8, -4, 4, True)]),
        },
        [
            ("motor", "revolute", "base", "small", (0, 0, 0)),
            ("out", "revolute", "base", "big", (centres, 0, 0)),
        ],
        teeth={"small": {"teeth": 15, "module": 2}, "big": {"teeth": teeth_b, "module": 2}},
    )
    mech.joints["ground"] = Joint("ground", "fixed", "world", "base")
    return mech


def test_gear_pair(tmp_path):
    # (15 + 45) x 2 / 2 = 60 mm between centres.
    mech = gear_pair(60, 45)
    draft = suggest(mech)
    assert draft.loadcase["gear"]["mesh"] == {
        "joint_a": "motor",
        "a": "PLA",
        "joint_b": "out",
        "b": "PLA",
    }
    assert note(draft, "gear.mesh.joint_a") == "design"
    assert any(a["path"] == "gear.mesh.face_width" for a in draft.asks)
    accepted(mech, draft, tmp_path, drive_answers("big"))


def test_ring_gear(tmp_path):
    # (45 - 15) x 2 / 2 = 30 mm; the ring is b.
    mech = gear_pair(30, 45)
    draft = suggest(mech)
    mesh = draft.loadcase["gear"]["mesh"]
    assert (mesh["joint_b"], mesh["internal"]) == ("out", True)
    accepted(mech, draft, tmp_path, drive_answers("big"))


def test_gears_too_far_apart():
    # 70 mm is neither 60 mm nor 30 mm within 5 %.
    assert "gear" not in suggest(gear_pair(70, 45)).loadcase


def slot(span, width, steps=24):
    """Outline of a slot from (0, 0) to (span, 0), in mm."""
    points = []
    for centre, first in ((span, -90), (0, 90)):
        for i in range(steps + 1):
            a = math.radians(first + 180 * i / steps)
            points.append([centre + width / 2 * math.cos(a), width / 2 * math.sin(a)])
    return points


def extrude(region, height, z):
    frame = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z]
    return {"op": "extrude", "region": region, "height": height, "frame": frame}


def test_link(tmp_path):
    holes = [{"op": "circle", "r": 2.6, "at": [x, 0]} for x in (0, 60)]
    outline = {"op": "polygon", "points": slot(60, 10)}
    tree = extrude({"op": "cut", "of": [outline, *holes]}, 8, -4)
    bores = [cyl(5.2, -4, 4, True), cyl(5.2, -4, 4, True, x=60)]
    mech = build(
        {
            "base": (place(), "PLA", [cyl(5, -8, 8, False)]),
            "rod": (place(), "PLA", bores),
            "end": (place(60), "PLA", [cyl(5, -8, 8, False)]),
        },
        [
            ("big_end", "revolute", "base", "rod", (0, 0, 0)),
            ("small_end", "revolute", "rod", "end", (60, 0, 0)),
        ],
        trees={"rod": tree},
    )
    mech.joints["ground"] = Joint("ground", "fixed", "world", "base")
    draft = suggest(mech)
    # Width 10, height 8; past each hole 10/2 - 5.2/2 = 2.4 mm.
    assert draft.loadcase["part"] == {
        "rod": {
            "type": "link",
            "from": "big_end",
            "to": "small_end",
            "width": "10 mm",
            "thickness": "8 mm",
            "eye_width": "10 mm",
            "edge": "2.4 mm",
        }
    }
    every_value_has_a_note(draft)
    accepted(mech, draft, tmp_path, drive_answers("rod"))


def test_slider_section(tmp_path):
    # A 16 mm square, 30 mm long, extruded along the slide (the design's z).
    square = {"op": "polygon", "points": [[-8, -8], [8, -8], [8, 8], [-8, 8]]}
    mech = build(
        {"rail": (place(), "hardened steel", []), "ram": (place(), "PLA", [])},
        [("slide", "prismatic", "rail", "ram", (0, 0, 0))],
        trees={"ram": extrude(square, 30, -15)},
    )
    mech.joints["ground"] = Joint("ground", "fixed", "world", "rail")
    draft = suggest(mech)
    assert draft.loadcase["joint"]["slide"] == {
        "type": "slider",
        "width": "16 mm",
        "length": "30 mm",
        "runner": "PLA",
        "rail": "hardened steel",
    }
    answers = drive_answers("ram")
    answers["drive.motor_force"] = "50 N"
    del answers["drive.motor_torque"]
    answers["drive.speed"] = "10 mm/s"
    accepted(mech, draft, tmp_path, answers)


@pytest.mark.parametrize(("free", "chosen"), [(None, "near"), ("far", "far")])
def test_drive_guess(free, chosen):
    # With nothing marked free, the joint on the ground is taken, though listed second.
    mech = build(
        {name: (place(), None, []) for name in ("base", "a", "b")},
        [
            ("far", "revolute", "a", "b", (0, 0, 0)),
            ("near", "revolute", "base", "a", (0, 0, 0)),
        ],
    )
    mech.joints["ground"] = Joint("ground", "fixed", "world", "base")
    if free:
        mech.joints[free].free = True
    draft = suggest(mech)
    assert draft.loadcase["drive"] == {"joint": chosen}
    assert note(draft, "drive.joint") == "guess"
