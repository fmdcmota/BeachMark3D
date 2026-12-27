"""Small mechanisms drawn here, set away from the origin and tilted, and the drafts for them."""

from __future__ import annotations

import copy
import math
import re
import tomllib
from pathlib import Path

import numpy as np
import pytest

from beachmark3d import loadcase, measure, units
from beachmark3d.api import analyse_mechanism
from beachmark3d.measure import suggest
from beachmark3d.model import Body, Frame, Joint, Mechanism, Origin, Value
from beachmark3d.partdown import read
from beachmark3d.partdown.shape import Cylinder

EXAMPLES = Path(__file__).parents[1] / "examples"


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
        body.shape = (trees or {}).get(name)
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


def filled(draft, answers: dict) -> dict:
    case = copy.deepcopy(draft.loadcase)
    for path, value in answers.items():
        table = case
        *keys, last = path.split(".")
        for key in keys:
            table = table.setdefault(key, {})
        table[last] = value
    return case


def accepted(mech, draft, answers: dict) -> None:
    """The draft with its asks answered loads."""
    assert set(answers) - {"load"} <= {a["path"] for a in draft.asks}
    loadcase.apply(mech, filled(draft, answers))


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


def test_shaft_in_bore():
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
    accepted(mech, draft, drive_answers())


def test_separate_pin_through_two_bores():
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
    accepted(mech, draft, drive_answers())


def test_double_support():
    # The arm's ears are at z -5..-0.1 and 8.1..11 around the frame's bore 0..8: the arm
    # holds the pin, length is the frame's 8 mm, side the thinner ear, 11 - 8.1 = 2.9 mm.
    mech = pinned([cyl(3, 0, 8, True)], [cyl(3, -5, -0.1, True), cyl(3, 8.1, 11, True)])
    draft = suggest(mech)
    joint = draft.loadcase["joint"]["pivot"]
    assert (joint["support"], joint["side"], joint["length"]) == ("double", "2.9 mm", "8 mm")
    assert joint["pin_fixed_to"] == "child"
    accepted(mech, draft, drive_answers())


def test_two_equal_candidates_are_asked():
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
    accepted(mech, draft, answers)


def test_off_axis_and_skew_cylinders_are_ignored():
    # 0.5 mm off the axis is beyond the 0.1 mm allowed.
    mech = pinned([cyl(5, 0, 10, False, x=0.5)], [cyl(5.2, 0, 8, True)])
    assert "d" not in suggest(mech).loadcase["joint"]["pivot"]


def test_bearing_seat():
    # A 22 mm hole with an 8 mm shaft in it: only the 608 has a 22 mm outside.
    mech = pinned([cyl(22, 0, 7, True)], [cyl(8, -3, 15, False)])
    draft = suggest(mech)
    assert draft.loadcase["joint"]["pivot"] == {"type": "rolling_bearing", "d": "8 mm"}
    assert note(draft, "joint.pivot.type") == "guess"
    paths = [a["path"] for a in draft.asks]
    assert "joint.pivot.C" in paths
    answers = drive_answers() | {"joint.pivot.C": "3.45 kN", "joint.pivot.C0": "1.37 kN"}
    accepted(mech, draft, answers)


def test_no_cylinders():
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
    accepted(mech, draft, answers)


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


def test_gear_pair():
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
    accepted(mech, draft, drive_answers("big"))


def test_ring_gear():
    # (45 - 15) x 2 / 2 = 30 mm; the ring is b.
    mech = gear_pair(30, 45)
    draft = suggest(mech)
    mesh = draft.loadcase["gear"]["mesh"]
    assert (mesh["joint_b"], mesh["internal"]) == ("out", True)
    accepted(mech, draft, drive_answers("big"))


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


def test_link():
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
    accepted(mech, draft, drive_answers("rod"))


def test_slider_section():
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
    accepted(mech, draft, answers)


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


# Sizes of the finished solid, after every cut. Small parts written as designs.


def part(body: str) -> str:
    frame = "frame axis_ = place(origin: [0, 0, 0], z: [0, 0, 1])"
    return f'partdown 2\npart "p" {{\n{body}\n{frame}\n}}\n'


def design(tmp_path, parts: dict, joints: str):
    """`parts` name -> body text of a part; `joints` the lines that join them."""
    uses = "".join(f'use {name} = part("{name}.part")\n' for name in parts)
    for name, body in parts.items():
        (tmp_path / f"{name}.part").write_text(part(body), encoding="utf-8")
    text = f'partdown 2\nassembly "a" {{\n{uses}{joints}\n}}\n'
    (tmp_path / "main.asm").write_text(text, encoding="utf-8")
    return read(tmp_path / "main.asm", shapes=True)


HINGE = """joint g = fixed(world, base.axis_, same_way: true)
joint pivot = revolute(base.axis_, arm.axis_, same_way: true)"""


def rod(d=6, z=-20, length=40) -> str:
    return f"sketch s on xy({z}) {{ c = circle(d: {d}) }}\nr = extrude(s, {length})"


def plate(thick=10, hole="- circle(d: 6.2)") -> str:
    return f"sketch s on xy {{ b = rect(60, 20, center: [20, 0]) {hole} }}\np = extrude(s, {thick})"


def sizes(mech, joint="pivot"):
    draft = suggest(mech)
    return draft.loadcase["joint"][joint], draft


@pytest.mark.parametrize(
    ("arm", "length"),
    [
        # 10 thick less a 4 deep counterbore.
        (plate(hole="") + "\nh = hole(p.top, at: [0, 0], d: 6.2,"
         " counterbore_d: 12, counterbore_depth: 4)", "6 mm"),
        # 10 thick less a 7 deep seat.
        (plate() + "\nsketch t on p.top { c = circle(d: 12) }\nseat = cut(t, depth: 7)", "3 mm"),
        # A cut that starts 12 above an 8 plate and goes 30 deep: the plate's 8.
        (plate(8, "") + "\nsketch t on xy(20) { c = circle(d: 6.2) }"
         "\nbore = cut(t, depth: 30)", "8 mm"),
        # A 20 block with a 10 slot through the middle: two ears of 5.
        (plate(20) + "\nsketch u on xy(15) { c = rect(30, 20) }\ngap = cut(u, depth: 10)", "10 mm"),
    ],
)  # fmt: skip
def test_later_cuts_shorten_a_bore(tmp_path, arm, length):
    mech = design(tmp_path, {"base": rod(), "arm": arm}, HINGE)
    assert sizes(mech)[0]["length"] == length


@pytest.mark.parametrize(
    ("cut_away", "source"),
    [
        ("", "measured"),
        # A groove to 7 mm in the middle of the bore leaves half of the section.
        ("sketch g on xy(5) { q = circle(d: 14) - circle(d: 7) }\nu = cut(g, depth: 2)", "guess"),
        # A tube with a 7 mm bore has 1 - 0.7^2 = 51%.
        ("sketch g on xy(20) { q = circle(d: 7) }\nu = cut(g, depth: 40)", "guess"),
    ],
)
def test_a_pin_that_is_not_solid_round_is_a_guess(tmp_path, cut_away, source):
    pin = rod(10) + "\n" + cut_away
    mech = design(tmp_path, {"base": pin, "arm": plate(8, "- circle(d: 10.2)")}, HINGE)
    joint, draft = sizes(mech)
    assert joint["d"] == "10 mm"
    assert note(draft, "joint.pivot.d") == source


def test_groove_shortens_a_shaft(tmp_path):
    # An 8 bore over z 0..8: all of it bears on a plain shaft.
    mech = design(tmp_path, {"base": rod(10), "arm": plate(8, "- circle(d: 10.2)")}, HINGE)
    assert sizes(mech)[0]["length"] == "8 mm"
    # A groove in the shaft over z 2..7 leaves 8 - 5 = 3 mm.
    ring = "\nsketch g on xy(7) { q = circle(d: 14) - circle(d: 7) }\nu = cut(g, depth: 5)"
    mech = design(tmp_path, {"base": rod(10) + ring, "arm": plate(8, "- circle(d: 10.2)")}, HINGE)
    assert sizes(mech)[0]["length"] == "3 mm"


@pytest.mark.parametrize(
    "spoil",
    [
        # A 2 mm keyway along the bore: 2 of 19 mm of circumference.
        "- rect(2, 2, center: [0, 3.5])",
        # An oil hole across the bore.
        None,
    ],
)
def test_a_small_break_in_a_bore_does_not_count(tmp_path, spoil):
    arm = plate(8, f"- circle(d: 6.2) {spoil or ''}")
    if spoil is None:
        arm += "\nsketch t on yz(20) { c = circle(d: 2, center: [0, 4]) }\no = cut(t, depth: 20)"
    mech = design(tmp_path, {"base": rod(), "arm": arm}, HINGE)
    assert sizes(mech)[0]["length"] == "8 mm"


def test_a_hole_open_to_one_side_is_not_a_bore(tmp_path):
    # The outline stops at x = 0, through the middle of the hole.
    arm = "sketch s on xy { b = rect(30, 20, center: [15, 0]) - circle(d: 6.2) }\np = extrude(s, 8)"
    mech = design(tmp_path, {"base": rod(), "arm": arm}, HINGE)
    joint, draft = sizes(mech)
    assert "length" not in joint
    assert any(a["path"] == "joint.pivot.length" for a in draft.asks)


@pytest.mark.parametrize("hole", [6.05, 6])
def test_pin_in_a_fork(tmp_path, hole):
    # A 30 wide block with a 16 slot: ears of (30 - 16) / 2 = 7 mm, one each side of the
    # 8 mm tongue. The pin is its own part, fixed to the fork, in holes of its size or near.
    fork = f"""sketch s on xy(-15) {{ b = rect(40, 20, center: [10, 0]) - circle(d: {hole}) }}
p = extrude(s, 30)
sketch u on xy(8) {{ c = rect(30, 20) }}
gap = cut(u, depth: 16)"""
    tongue = "sketch s on xy(-4) { b = rect(60, 16, center: [-25, 0]) - circle(d: 6.2) }\n"
    parts = {"base": fork, "pin": rod(6, -15, 30), "arm": tongue + "p = extrude(s, 8)"}
    joints = HINGE + "\njoint held = fixed(base.axis_, pin.axis_, same_way: true)"
    joint = sizes(design(tmp_path, parts, joints))[0]
    assert (joint["length"], joint["support"], joint["side"]) == ("8 mm", "double", "7 mm")


SLIDE = """joint g = fixed(world, base.axis_, same_way: true)
joint slide = prismatic(base.axis_, arm.axis_, same_way: true)"""


@pytest.mark.parametrize("hole", ["rect(10.2, 10.2)", "circle(d: 10.2)"])
def test_slider_length_is_what_the_guide_covers(tmp_path, hole):
    section = "rect(10, 10)" if "rect" in hole else "circle(d: 10)"
    guide = f"sketch s on xy {{ b = rect(40, 40) - {hole} }}\np = extrude(s, 20)"
    runner = f"sketch s on xy(-90) {{ b = {section} }}\np = extrude(s, 200)"
    joint, draft = sizes(design(tmp_path, {"base": guide, "arm": runner}, SLIDE), "slide")
    assert joint["length"] == "20 mm"
    assert note(draft, "joint.slide.length") == "measured"


def test_slider_part_way_out_of_its_guide(tmp_path):
    # The runner spans z 5..35 and the guide 0..20: 15 mm of each, which changes with travel.
    guide = "sketch s on xy { b = rect(40, 40) - rect(10.2, 10.2) }\np = extrude(s, 20)"
    runner = "sketch s on xy(5) { b = rect(10, 10) }\np = extrude(s, 30)"
    joint, draft = sizes(design(tmp_path, {"base": guide, "arm": runner}, SLIDE), "slide")
    assert joint["length"] == "15 mm"
    assert note(draft, "joint.slide.length") == "guess"


def teeth_of(mech):
    draft = suggest(mech)
    return draft.loadcase["gear"]["mesh"]["face_width"], note(draft, "gear.mesh.face_width")


@pytest.mark.parametrize(
    ("first", "width"),
    [
        # 10 mm gears, one 6 mm further along the axis: 4 mm in common.
        ("sketch s on xy { g = gear(20, module: 2) - circle(d: 10) }\np = extrude(s, 10)", "4 mm"),
        # A 16 mm blank turned down over 10 mm: 6 mm of teeth, all inside the other's 6..16.
        ("sketch s on xy(6) { g = gear(20, module: 2) - circle(d: 10) }\np = extrude(s, 16)"
         "\nsketch t on xy(22) { r = circle(d: 60) - circle(d: 16) }\nhub = cut(t, depth: 10)",
         "6 mm"),
    ],
)  # fmt: skip
def test_gear_face_is_where_both_have_teeth(tmp_path, first, width):
    second = "sketch s on xy(6) { g = gear(30, module: 2) - circle(d: 10) }\np = extrude(s, 10)"
    text = {
        "a": first,
        "b": second,
        "base": "sketch s on xy(-10) { b = rect(100, 40) }\np = extrude(s, 4)",
    }
    text["base"] += "\nframe two = place(origin: [50, 0, 0], z: [0, 0, 1])"
    joints = """joint g = fixed(world, base.axis_, same_way: true)
joint ja = revolute(base.axis_, a.axis_, same_way: true)
joint jb = revolute(base.two, b.axis_, same_way: true)"""
    mech = design(tmp_path, text, joints)
    for name, teeth in (("a", 20), ("b", 30)):
        mech.bodies[name].params["gear.teeth"] = Value(teeth, "", Origin.DESIGN, "test")
        mech.bodies[name].params["gear.module"] = Value(0.002, "mm", Origin.DESIGN, "test")
    assert teeth_of(mech) == (width, "measured")


LINK = """joint g = fixed(world, base.axis_, same_way: true)
joint a = revolute(base.axis_, arm.axis_, same_way: true)
joint b = revolute(arm.far, out.axis_, same_way: true)"""


def bar(extra: str) -> str:
    """20 wide and 8 thick, with 6.2 holes 100 apart."""
    return (
        "sketch s on xy { b = slot(from: [0, 0], to: [100, 0], width: 20) - circle(d: 6.2)"
        " - circle(d: 6.2, center: [100, 0]) }\np = extrude(s, 8)\n" + extra
        + "\nframe far = place(origin: [100, 0, 0], z: [0, 0, 1])"
    )  # fmt: skip


@pytest.mark.parametrize(
    ("extra", "width", "source"),
    [
        ("", "20 mm", "measured"),
        # 20 - 14 = 6, at the middle and off it.
        ("light = hole(p.top, at: [50, 0], d: 14)", "6 mm", "measured"),
        ("light = hole(p.top, at: [43.3, 0], d: 14)", "6 mm", "measured"),
        # Half way through: all 20 mm has material, and 8 - 4 = 4 mm of depth at the least.
        ("light = hole(p.top, at: [50, 0], d: 14, depth: 4)", "20 mm", "guess"),
    ],
)
def test_net_width_of_a_bar(tmp_path, extra, width, source):
    parts = {"base": rod(), "arm": bar(extra), "out": rod()}
    draft = suggest(design(tmp_path, parts, LINK))
    assert draft.loadcase["part"]["arm"]["width"] == width
    assert note(draft, "part.arm.width") == source
    # Where a cut goes part of the way through, the bar is thinner there than it is drawn.
    assert note(draft, "part.arm.thickness") == source


@pytest.mark.parametrize(
    ("extra", "thickness"),
    [
        # A cross hole takes its own diameter from the 8 mm of depth.
        ("oil = hole(p.front, at: [50, 4], d: 1.2)", "6.8 mm"),
        ("oil = hole(p.front, at: [43.3, 4], d: 1.2)", "6.8 mm"),
        ("oil = hole(p.front, at: [50, 4], d: 3)", "5 mm"),
        # A pocket 5 mm deep in one face leaves 3 mm, and buckles out of the plane there.
        ("light = hole(p.top, at: [50, 0], d: 14, depth: 5)", "3 mm"),
    ],
)
def test_thickness_after_a_cut_part_of_the_way_through(tmp_path, extra, thickness):
    parts = {"base": rod(), "arm": bar(extra), "out": rod()}
    draft = suggest(design(tmp_path, parts, LINK))
    part = draft.loadcase["part"]["arm"]
    assert (part["width"], part["thickness"]) == ("20 mm", thickness)
    assert note(draft, "part.arm.thickness") == "guess"


def joined(thick: int, bosses: int) -> str:
    """A bar 100 between holes made of a strip `thick` mm deep and two round ends
    `bosses` mm deep, joined."""
    return (
        f"sketch s on xy {{ b = rect(100, 12, center: [50, 0]) }}\np = extrude(s, {thick})\n"
        "sketch e on xy { c = circle(d: 20) + circle(d: 20, center: [100, 0])"
        " - circle(d: 6.2) - circle(d: 6.2, center: [100, 0]) }\n"
        f"q = extrude(e, {bosses})\nframe far = place(origin: [100, 0, 0], z: [0, 0, 1])"
    )


@pytest.mark.parametrize("bosses", [8, 10])
def test_a_link_of_joined_solids_is_measured(tmp_path, bosses):
    # The strip fills the holes of the round ends, so they are drilled after.
    arm = joined(8, bosses) + "\nh = hole(q.top, at: [[0, 0], [100, 0]], d: 6.2)"
    draft = suggest(design(tmp_path, {"base": rod(), "arm": arm, "out": rod()}, LINK))
    part = draft.loadcase["part"]["arm"]
    assert (part["type"], part["width"], part["thickness"]) == ("link", "12 mm", "8 mm")
    # 10 - 3.1 past each hole, and 20 across each end, over the height of the ends.
    assert (part["eye_width"], part["edge"]) == ("20 mm", "6.9 mm")


def test_joined_solids_that_cannot_be_measured_are_listed(tmp_path):
    # A round rod between two ends: its solids lie in two directions.
    arm = (
        "sketch e on xy { c = circle(d: 20) + circle(d: 20, center: [100, 0])"
        " - circle(d: 6.2) - circle(d: 6.2, center: [100, 0]) }\nq = extrude(e, 8)\n"
        "sketch s on yz(5) { b = circle(d: 8, center: [0, 4]) }\np = extrude(s, 90)\n"
        "frame far = place(origin: [100, 0, 0], z: [0, 0, 1])"
    )
    mech = design(tmp_path, {"base": rod(), "arm": arm, "out": rod()}, LINK)
    draft = suggest(mech)
    assert "part" not in draft.loadcase
    ask = next(a for a in draft.asks if a["path"] == "part.arm.type")
    assert "eye_width and edge" in ask["question"]
    text = loadcase.template(mech, draft)
    assert f"# Not assessed. {ask['question']}\n# [part.arm]\n" in text
    assert "part" not in tomllib.loads(text)


def notches(x):
    """A notch 6 mm deep in each side of the bar at x, which leaves 20 - 2 x 6 = 8 mm."""
    return "\n".join(
        f"{name} = hole(p.top, at: [{x}, {y}], d: 6)" for name, y in (("n", 7), ("m", -7))
    )


@pytest.mark.parametrize(
    ("extra", "width", "source"),
    [
        # A neck near either end, outside the middle.
        (notches(88), "8 mm", "measured"),
        (notches(8), "8 mm", "measured"),
        # One notch 8 mm deep: 12 mm of section, all to one side of the line.
        ("n = hole(p.top, at: [88, 7], d: 10)", "12 mm", "guess"),
    ],
)
def test_net_width_near_an_end(tmp_path, extra, width, source):
    parts = {"base": rod(), "arm": bar(extra), "out": rod()}
    draft = suggest(design(tmp_path, parts, LINK))
    assert draft.loadcase["part"]["arm"]["width"] == width
    assert note(draft, "part.arm.width") == source


# The eyes of that bar are 20 mm across and 8 thick, with 10 - 3.1 = 6.9 mm past each hole.
@pytest.mark.parametrize(
    ("extra", "width", "width_from", "edge", "edge_from"),
    [
        ("", 20, "measured", 6.9, "measured"),
        # Two round notches of 14 mm leave 20 - 2 x 4 = 12 mm across the eye.
        ("n = hole(p.top, at: [0, 13], d: 14)\nm = hole(p.top, at: [0, -13], d: 14)",
         12, "measured", 6.9, "measured"),
        # A 14 mm counterbore half way through: (20 + 6.2 + 6) / 2 and (6.9 + 3) / 2.
        (
            "c = hole(p.top, at: [0, 0], d: 6.2, counterbore_d: 14, counterbore_depth: 4)",
            16.1, "guess", 4.95, "guess",
        ),
        # A 3 mm oil hole across the eye: 6.2 + 13.8 x 5 / 8.
        ("oil = hole(p.front, at: [0, 4], d: 3)", 14.825, "guess", 6.9, "measured"),
        # A 1 mm one 1.5 mm from the centre is found too: 6.2 + 13.8 x 7 / 8.
        ("oil = hole(p.front, at: [1.5, 4], d: 1)", 18.275, "guess", 6.9, "measured"),
        # A countersink to 10 mm, 1.9 deep: 20 - 1.9 x 1.9 / 8 and 6.9 - 1.9 x 1.9 / 2 / 8.
        (
            "c = hole(p.top, at: [0, 0], d: 6.2, countersink_d: 10)",
            19.55, "guess", 6.67, "guess",
        ),
        # The same at both ends, drawn as one step with two places.
        (
            "c = hole(p.top, at: [[0, 0], [100, 0]], d: 6.2, countersink_d: 10)",
            19.55, "guess", 6.67, "guess",
        ),
        # A 4 mm hole through the thickness leaves 6.9 - 4 = 2.9 mm on one side of the
        # bore: 6.2 + 2 x 2.9.
        ("h = hole(p.top, at: [100, 6.5], d: 4)", 12, "measured", 6.9, "measured"),
        # A notch in one side that leaves 1 mm beside the bore: 6.2 + 2 x 1.
        ("n = hole(p.top, at: [100, 7.1], d: 6)", 8.2, "measured", 6.9, "measured"),
        # The same 2 mm along from the centre of the hole: the outline reaches 9.8 there and
        # the notch 4.1, and 6.9 - 5.7 = 1.2 is left.
        ("n = hole(p.top, at: [102, 7.1], d: 6)", 8.6, "measured", 6.9, "measured"),
    ],
)  # fmt: skip
def test_eye_of_the_finished_solid(tmp_path, extra, width, width_from, edge, edge_from):
    parts = {"base": rod(), "arm": bar(extra), "out": rod()}
    draft = suggest(design(tmp_path, parts, LINK))
    part = draft.loadcase["part"]["arm"]
    assert units.parse(part["eye_width"], units.LENGTH).si * 1000 == pytest.approx(width, abs=0.06)
    assert units.parse(part["edge"], units.LENGTH).si * 1000 == pytest.approx(edge, abs=0.03)
    assert note(draft, "part.arm.eye_width") == width_from
    assert note(draft, "part.arm.edge") == edge_from


def test_a_notch_in_the_end_beside_the_line_of_pull(tmp_path):
    # A 3 mm notch centred 8 along and 3 across from the hole. On the line 0.9 x 3.1 = 2.79
    # across, it starts 8 - sqrt(1.5^2 - 0.21^2) = 6.515 along, and the hole ends at
    # sqrt(3.1^2 - 2.79^2) = 1.351: 5.16 mm is left.
    notch = "n = hole(p.top, at: [108, 3], d: 3)"
    parts = {"base": rod(), "arm": bar(notch), "out": rod()}
    part = suggest(design(tmp_path, parts, LINK)).loadcase["part"]["arm"]
    edge = units.parse(part["edge"], units.LENGTH).si * 1000
    assert edge == pytest.approx(5.16, abs=0.03)


def test_a_bar_with_a_pocket_is_asked_about(tmp_path):
    pocket = "sketch q on xy(8) { r = rect(20, 16, center: [50, 0]) }\nk = cut(q, depth: 4)"
    draft = suggest(design(tmp_path, {"base": rod(), "arm": bar(pocket), "out": rod()}, LINK))
    assert "part" not in draft.loadcase
    assert any(a["path"] == "part.arm.type" for a in draft.asks)


def test_holes_drawn_at_several_places_leave_a_link(tmp_path):
    # Two 8 mm holes in the bar leave 20 - 8 = 12 mm of it.
    light = "h = hole(p.top, at: [[30, 0], [70, 0]], d: 8)"
    parts = {"base": rod(), "arm": bar(light), "out": rod()}
    part = suggest(design(tmp_path, parts, LINK)).loadcase["part"]["arm"]
    assert (part["width"], part["eye_width"]) == ("12 mm", "20 mm")


def test_a_countersunk_bore_is_measured_below_its_countersink(tmp_path):
    sunk = "c = hole(p.top, at: [0, 0], d: 6.2, countersink_d: 10)"
    draft = suggest(design(tmp_path, {"base": rod(), "arm": bar(sunk), "out": rod()}, LINK))
    length = units.parse(draft.loadcase["joint"]["a"]["length"], units.LENGTH).si * 1000
    assert length == pytest.approx(8 - 1.9, abs=0.03)
    assert note(draft, "joint.a.length") == "measured"


def test_a_tapered_square_pocket_is_not_a_round_hole(tmp_path):
    pocket = (
        "sketch q on xy(8) { r = rect(4, 4, center: [50, 0]) }\nk = cut(q, depth: 4, draft: 10)"
    )
    draft = suggest(design(tmp_path, {"base": rod(), "arm": bar(pocket), "out": rod()}, LINK))
    assert "part" not in draft.loadcase


def test_an_eye_that_cannot_be_checked_is_a_guess(tmp_path, monkeypatch):
    mech = design(tmp_path, {"base": rod(), "arm": bar(""), "out": rod()}, LINK)
    monkeypatch.setattr(measure, "inside", lambda tree, points: None)
    draft = suggest(mech)
    part = draft.loadcase["part"]["arm"]
    assert (part["eye_width"], part["edge"]) == ("20 mm", "6.88 mm")
    for key in ("eye_width", "edge"):
        assert note(draft, f"part.arm.{key}") == "guess", key
        why = next(n["why"] for n in draft.notes if n["path"] == f"part.arm.{key}")
        assert "could not be checked" in why


def test_an_eye_cut_off_at_its_end_is_asked(tmp_path):
    # Two holes that together take all that lies past the bore.
    gone = "h = hole(p.top, at: [-8, 0], d: 10)"
    parts = {"base": rod(), "arm": bar(gone), "out": rod()}
    draft = suggest(design(tmp_path, parts, LINK))
    assert "edge" not in draft.loadcase["part"]["arm"]
    assert any(a["path"] == "part.arm.edge" for a in draft.asks)


def test_a_shape_that_cannot_be_checked_gives_only_guesses():
    # A mesh in the arm's tree, round the bore: whether it fills the bore is not known.
    holes = [{"op": "circle", "r": 2.6, "at": [0, 0]}]
    outline = {"op": "polygon", "points": slot(30, 20)}
    body = extrude({"op": "cut", "of": [outline, *holes]}, 8, 0)
    corners = [[-5, -5, 0], [5, -5, 0], [0, 5, 0], [0, 0, 8]]
    lump = {"op": "mesh", "vertices": corners, "triangles": [[0, 1, 2]]}
    mech = pinned([cyl(5, -2, 10, False)], [cyl(5.2, 0, 8, True)])
    mech.bodies["arm"].shape = {"op": "union", "of": [body, lump]}
    joint, draft = sizes(mech)
    assert joint["length"] == "8 mm"
    for key in ("d", "length", "clearance", "support"):
        assert note(draft, f"joint.pivot.{key}") == "guess", key
    why = next(n["why"] for n in draft.notes if n["path"] == "joint.pivot.length")
    assert "shape of arm could not be checked" in why


# The three example designs, against the load cases written for them by hand.


def example(name):
    mech = read(EXAMPLES / name / "main.asm.txt", shapes=True)
    text = (EXAMPLES / name / "loadcase.toml").read_text(encoding="utf-8")
    return mech, tomllib.loads(text)


def plain(mech, key, value):
    """A load case value as something that can be compared."""
    if isinstance(value, str) and value.startswith("="):
        body, param = value[1:].split(".", 1)
        return mech.bodies[body].params[param].nominal
    if key in ("d", "length", "side", "width", "thickness", "face_width", "eye_width", "edge"):
        return units.parse(value, units.LENGTH).si
    return value


def differences(name) -> set[str]:
    """Paths that the draft and the written load case both state, and state differently."""
    mech, written = example(name)
    draft = suggest(mech).loadcase
    tables = {("drive",): written["drive"]}
    for group in ("joint", "part"):
        tables |= {(group, n): t for n, t in written.get(group, {}).items()}
    found = set()
    for path, table in tables.items():
        mine = draft
        for key in path:
            mine = mine.get(key, {})
        for key in set(mine) & set(table):
            theirs = table[key]
            if key == "pin_fixed_to":
                joint = mech.joints[path[1]]
                theirs = {joint.parent: "parent", joint.child: "child"}.get(theirs, theirs)
            a, b = plain(mech, key, mine[key]), plain(mech, key, theirs)
            if not (math.isclose(a, b) if isinstance(a, float) else a == b):
                found.add(".".join((*path, key)))
    # A gear table may have any name, so it is found by the joints it links.
    for table in written.get("gear", {}).values():
        ends = (table["joint_a"], table["joint_b"])
        mine = next(g for g in draft["gear"].values() if (g["joint_a"], g["joint_b"]) == ends)
        for key in set(mine) & set(table):
            if plain(mech, key, mine[key]) != plain(mech, key, table[key]):
                found.add(f"gear.{key}")
    return found


# Where the written load case knows something that the design does not say.
KNOWN = {
    "slider_crank": {
        "joint.main_bearing.pin",  # the shaft is drawn as part of the PLA crank, not as steel
        "joint.rail.rail",  # a steel rail is fitted; the frame is drawn in PLA
    },
    "geared_winch": set(),
    "hinged_lid": set(),
}


@pytest.mark.parametrize("name", list(KNOWN))
def test_example_agrees_with_its_load_case(name):
    assert differences(name) == KNOWN[name]


def test_sample_sizes():
    crank = suggest(example("slider_crank")[0]).loadcase
    rail, rod = crank["joint"]["rail"], crank["part"]["rod"]
    assert (rail["width"], rail["length"]) == ("16 mm", "30 mm")
    # width 10, height 8, bosses of 10 + 4 = 14; past each hole 14/2 - 5.2/2 = 4.4 mm.
    assert rod == {
        "type": "link",
        "from": "crank_pin",
        "to": "wrist_pin",
        "thickness": "8 mm",
        "width": "10 mm",
        "eye_width": "14 mm",
        "edge": "4.4 mm",
    }
    winch = suggest(example("geared_winch")[0]).loadcase["joint"]
    # The 22 mm seat with an 8 mm shaft in it is a 608.
    assert winch["bearing"] == {"type": "rolling_bearing", "d": "8 mm"}


def test_slider_crank_runs():
    mech, _ = example("slider_crank")
    draft = suggest(mech)
    case = filled(draft, drive_answers("ram"))
    context, ranking = analyse_mechanism(mech, case, samples=100)
    assert ranking.standings


def test_bar_with_a_window_is_asked():
    outline = {"op": "polygon", "points": slot(60, 10)}
    window = {"op": "polygon", "points": [[20, -2], [40, -2], [40, 2], [20, 2]]}
    holes = [{"op": "circle", "r": 2.6, "at": [x, 0]} for x in (0, 60)]
    tree = extrude({"op": "cut", "of": [outline, window, *holes]}, 8, -4)
    bores = [cyl(5.2, -4, 4, True), cyl(5.2, -4, 4, True, x=60)]
    mech = build(
        {"base": (place(), None, []), "rod": (place(), None, bores), "end": (place(60), None, [])},
        [
            ("big_end", "revolute", "base", "rod", (0, 0, 0)),
            ("small_end", "revolute", "rod", "end", (60, 0, 0)),
        ],
        trees={"rod": tree},
    )
    draft = suggest(mech)
    assert "width" not in draft.loadcase["part"]["rod"]
    assert any(a["path"] == "part.rod.width" for a in draft.asks)


@pytest.mark.parametrize("sample", ["slider_crank", "geared_winch", "hinged_lid"])
def test_a_drafted_file_holds_what_was_found(sample):
    mech = read(EXAMPLES / sample / "main.asm.txt", shapes=True)
    draft = suggest(mech)
    text = loadcase.template(mech, draft)
    held = tomllib.loads(text)
    for note in draft.notes:
        *tables, key = note["path"].split(".")
        table, value = held, draft.loadcase
        for name in tables:
            table, value = table.get(name, {}), value[name]
        if note["from"] == "guess":
            assert key not in table, note["path"]
            assert re.search(rf"(?m)^# {key} = .+# a guess: {re.escape(note['why'])}$", text)
        else:
            assert table[key] == value[key], note["path"]
