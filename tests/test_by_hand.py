"""Cases worked out by hand, on which the answer was once wrong."""

from pathlib import Path

import numpy as np
import pytest

from beachmark3d import api
from beachmark3d.checks.gear import _contact_ratios, tooth_friction


def write(folder: Path, parts: dict[str, str], joints: list[str], load: str) -> tuple[Path, Path]:
    """A design of `parts` {name: the body of its Partdown} with these joint lines."""
    for name, body in parts.items():
        (folder / f"{name}.part.txt").write_text(f'partdown 3\npart "{name}" {{\n{body}\n}}\n')
    uses = [f'  use {name} = part("{name}.part")' for name in parts]
    asm = folder / "main.asm.txt"
    asm.write_text("\n".join(["partdown 3", 'assembly "By hand" {', *uses, *joints, "}", ""]))
    case = folder / "loadcase.toml"
    case.write_text(load)
    return asm, case


def analyse(folder, parts, joints, load, samples=50):
    return api.analyse(*write(folder, parts, joints, load), samples=samples)


FRAME = "frame {0} = place(origin: [{1}], z: [{2}], x: [{3}])"


def block(material: str, size: str, frames: dict[str, str], along="0, 0, 1") -> str:
    across = "0, 1, 0" if along == "1, 0, 0" else "1, 0, 0"
    lines = [f'  material "{material}"', f"  {size}"]
    lines += ["  " + FRAME.format(n, at, along, across) for n, at in frames.items()]
    return "\n".join(lines)


# A nut on a guide, 20 mm long, turned by a screw of 8 mm lead. Friction 0.4 on the guide.
NUT = {
    "base": block(
        "mild steel",
        "sketch s on xy(-40 mm) { outline = rect(20 mm, 20 mm) }\n  body = extrude(s, 10 mm)",
        {"screw": "0, 0, 0", "rail": "0, 0, 0"},
    ),
    "nut": block(
        "SAE 841 bronze",
        "sketch s on xy(-10 mm) { outline = rect(20 mm, 20 mm) }\n  body = extrude(s, 20 mm)",
        {"guide": "0, 0, 0", "side": "40 mm, 0, 0"},
    ),
    "screw": block(
        "mild steel",
        "sketch s on xy(-10 mm) { outline = circle(d: 8 mm) }\n  body = extrude(s, 160 mm)",
        {"shaft": "0, 0, 0"},
    ),
}
TURN = "  joint turn = revolute(base.screw, screw.shaft, same_way: true, at: 0 deg, free: true)"
RAIL = (
    "  joint rail = prismatic(base.rail, nut.guide, same_way: true, at: 0 mm, "
    "follows: turn, per_turn: 8 mm)"
)
RAIL_FIRST = [
    "  joint rail = prismatic(base.rail, nut.guide, same_way: true, at: 0 mm)",
    "  joint turn = revolute(base.screw, screw.shaft, same_way: true, at: 0 deg, "
    "follows: rail, per_turn: 8 mm)",
]
NUT_LOAD = """
[gravity]
direction = [0, 0, -1]
[drive]
joint = "rail"
{at}
sweep = ["0 mm", "16 mm"]
stroke_time = "0.5 s"
motor_force = "100 N"
motor_speed = "300 mm/s"
motor_travel = "50 mm"
[duty]
life = "10 h"
[[load]]
name = "work"
moment = "0.01 N*m"
body = "screw"
direction = "against_motion"
[joint.turn]
type = "power_screw"
d = "8 mm"
lead = "8 mm"
pitch = "2 mm"
length = "12 mm"
friction = 0.04
screw = "mild steel"
nut = "SAE 841 bronze"
[joint.rail]
type = "slider"
width = "20 mm"
length = "20 mm"
clearance = "0.1 mm"
friction = 0.4
runner = "SAE 841 bronze"
rail = "mild steel"
"""


def test_the_order_of_the_guide_and_the_screw_does_not_change_the_answer(tmp_path):
    found = []
    for name, joints in (("turn", [TURN, RAIL]), ("rail", RAIL_FIRST)):
        folder = tmp_path / name
        folder.mkdir()
        ctx, ranking = analyse(folder, NUT, joints, NUT_LOAD.format(at=""))
        mu = {joint: float(value[0]) for joint, value in ctx.motion.mu.items()}
        assert mu == pytest.approx({"rail": 0.4, "turn": 0.04})
        found.append(ranking.works.verdict)
        # L / (2 mu) = 20 mm / 0.8
        assert "more than 25 mm beside rail it locks" in ranking.works.verdict
    assert found[0] == found[1]


def test_the_friction_of_a_thread_is_put_down_to_the_thread(tmp_path):
    ctx, _ = analyse(tmp_path, NUT, [TURN, RAIL], NUT_LOAD.format(at='at = "guide"'))
    parts = ctx.motion.parts
    assert {"friction at turn", "friction at rail"} <= set(parts)


CARRIAGE = {
    "base": block(
        "mild steel",
        "sketch s on xy(-5 mm) { outline = rect(200 mm, 10 mm, center: [50 mm, 0 mm]) }\n"
        "  body = extrude(s, 10 mm)",
        {"rail": "0, 0, 0"},
        "1, 0, 0",
    ),
    "carriage": block(
        "PLA",
        "sketch s on xy(-10 mm) { outline = rect(30 mm, 120 mm, center: [0 mm, 50 mm]) }\n"
        "  body = extrude(s, 20 mm)",
        {"guide": "0, 0, 0", "side": "0, 100 mm, 0", "below": "0, 0, -60 mm"},
        "1, 0, 0",
    ),
}
SLIDE = ["  joint rail = prismatic(base.rail, carriage.guide, same_way: true, at: 0 mm)"]


def slide(at: str, load_at: str, mu: float, **sizes) -> str:
    given = "".join(f'{key} = "{value}"\n' for key, value in sizes.items())
    return f"""
[gravity]
direction = [0, 0, -1]
[drive]
joint = "rail"
at = "{at}"
sweep = ["0 mm", "100 mm"]
stroke_time = "2 s"
motor_force = "30 N"
motor_speed = "500 mm/s"
[duty]
life = "10 h"
[[load]]
name = "tray"
body = "carriage"
at = "{load_at}"
force = "20 N"
direction = [0, 0, -1]
[joint.rail]
type = "slider"
friction = {mu}
clearance = "0.6 mm"
runner = "PLA"
rail = "mild steel"
{given}"""


def test_a_twist_about_the_rail_presses_the_faces_of_the_guide(tmp_path):
    # 2 N m on faces 10 mm apart is 200 N on each: 0.2 x (20 + 400) = 84 N
    load = slide("guide", "side", 0.2, width="10 mm", length="30 mm")
    ctx, ranking = analyse(tmp_path, CARRIAGE, SLIDE, load)
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(84, rel=0.002)
    assert ranking.works.state == "no"


def test_a_twist_about_a_rail_of_unknown_width_is_asked_about(tmp_path):
    load = slide("guide", "side", 0.2, length="30 mm")
    ctx, ranking = analyse(tmp_path, CARRIAGE, SLIDE, load)
    (gap,) = ctx.motion.unsized
    # 0.2 x (20 + 2 x 2 / w) = 30 N at w = 0.8 / 26
    assert gap.key == "width" and gap.locks is None
    assert gap.stalls == pytest.approx(0.8 / 26, rel=0.005)
    assert ranking.works.state == "unknown"
    assert "give rail" in ranking.works.verdict and "30.8 mm" in ranking.works.verdict


def test_a_guide_of_unknown_length_is_not_passed(tmp_path):
    # pushed 60 mm below the rail: it locks unless the guide is over 2 x 60 x 0.4 long
    load = slide("below", "guide", 0.4, width="10 mm")
    ctx, ranking = analyse(tmp_path, CARRIAGE, SLIDE, load)
    (gap,) = ctx.motion.unsized
    assert gap.key == "length" and gap.locks == pytest.approx(0.048, rel=0.005)
    assert ranking.works.state == "unknown"
    assert "under 48 mm it locks" in ranking.works.verdict


def table(post: int) -> dict:
    post_s = f"sketch p on xy(-20 mm) {{ outline = circle(d: {post} mm) }}\n  a = extrude(p, 20 mm)"
    top = "sketch t on xy { outline = circle(d: 200 mm) }\n  top = extrude(t, 6 mm)"
    return {"base": block("PLA", post_s, {"axis": "0, 0, 0"}),
            "table": block("PLA", top, {"hub": "0, 0, 0"})}  # fmt: skip


POST = ["  joint post = revolute(base.axis, table.hub, same_way: true, at: 0 deg, free: true)"]
TABLE_LOAD = """
[gravity]
direction = [0, 0, -1]
[drive]
joint = "post"
sweep = ["0 deg", "90 deg"]
stroke_time = "1 s"
motor_torque = "0.18 N*m"
[duty]
life = "20 h"
[[load]]
name = "camera and table"
body = "table"
at = "hub"
force = "60 N"
direction = [0, 0, -1]
[joint.post]
type = "plain_pin"
d = "5 mm"
length = "20 mm"
pin_fixed_to = "base"
pin = "hardened steel"
bush = "PLA"
friction = 0.45
clearance = "0.5 mm"
"""


@pytest.mark.parametrize("post, torque", [(20, 0.189), (30, 0.276)])
def test_thrust_rubs_on_the_face_that_is_drawn(tmp_path, post, torque):
    # mu F 2/3 (R^3 - r^3) / (R^2 - r^2) on the post, round a 5 mm pin
    ctx, _ = analyse(tmp_path, table(post), POST, TABLE_LOAD)
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(torque, rel=0.005)


def test_a_part_that_rests_on_the_end_of_its_pin_rubs_over_the_whole_of_it(tmp_path):
    ctx, _ = analyse(tmp_path, table(30), POST, TABLE_LOAD.replace('d = "5 mm"', 'd = "30 mm"'))
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.45 * 60 * 0.010, rel=0.005)


def test_a_thrust_face_that_is_given_wins_over_the_drawing(tmp_path):
    load = TABLE_LOAD + 'thrust_od = "12 mm"\nthrust_id = "8 mm"\n'
    ctx, _ = analyse(tmp_path, table(30), POST, load)
    mean = 2 / 3 * (6**3 - 4**3) / (6**2 - 4**2) / 1000
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.45 * 60 * mean, rel=0.005)


def test_without_a_drawn_face_thrust_is_taken_at_the_pin_and_it_is_said(tmp_path):
    parts = table(20)
    parts["base"] = parts["base"].replace("circle(d: 20 mm)", "rect(20 mm, 20 mm)")
    ctx, ranking = analyse(tmp_path, parts, POST, TABLE_LOAD)
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.45 * 60 * 0.0025, rel=0.005)
    said = " ".join(g.reason for g in ranking.not_assessed)
    assert "taken at the pin's radius, 2.5 mm" in said
    assert "thrust_od" not in said  # a key of the file means nothing on the screen


def pair(level: int, centres: str = "24 mm") -> dict:
    wheel_of = (
        "param teeth: count = {0}\n  sketch s on xy({1} mm) {{ outline = gear(teeth, module: 1 mm, "
        "pressure_angle: 20 deg) - circle(d: 4 mm) }}\n  body = extrude(s, 6 mm)"
    )
    base = "sketch b on xy(-10 mm) { outline = rect(70 mm, 40 mm, center: [13 mm, 0]) }\n"
    return {
        "frame": block("PLA", base + "  plate = extrude(b, 4 mm)",
                       {"a": "0, 0, 0", "b": f"{centres}, 0, 0"}),
        "pinion": block("PLA", wheel_of.format(12, -3), {"bore": "0, 0, 0"}),
        "wheel": block("PLA", wheel_of.format(36, level), {"bore": "0, 0, 0"}),
    }  # fmt: skip


GEARS = [
    "  joint motor = revolute(frame.a, pinion.bore, same_way: true, at: 0 deg, free: true)",
    "  joint output = revolute(frame.b, wheel.bore, same_way: true, at: 0 deg, free: true)",
]
PIN = 'type = "plain_pin"\nd = "4 mm"\nlength = "8 mm"\npin = "hardened steel"\nbush = "PLA"'
GEAR_LOAD = f"""
[gravity]
direction = [0, 0, -1]
[drive]
joint = "motor"
speed = "60 rpm"
motor_torque = "0.2 N*m"
[duty]
life = "10 h"
[[load]]
name = "drum"
body = "wheel"
moment = "0.1 N*m"
direction = "against_motion"
[gear.pair]
joint_a = "motor"
joint_b = "output"
teeth_a = 12
teeth_b = 36
module = "1 mm"
pressure_angle = "20 deg"
face_width = "6 mm"
a = "PLA"
b = "PLA"
[joint.motor]
{PIN}
[joint.output]
{PIN}
"""


def mode(ctx_ranking, ident):
    ctx, ranking = ctx_ranking
    return next(c.mode for c in ranking.works.checks if c.mode.id == ident)


def test_gears_that_are_not_side_by_side_do_not_mesh(tmp_path):
    ctx, ranking = analyse(tmp_path, pair(level=30), GEARS, GEAR_LOAD)
    assert ranking.works.state == "no"
    assert "27 mm apart along the shafts" in ranking.works.verdict


def test_teeth_that_overlap_in_part_carry_on_that_width(tmp_path):
    ctx, ranking = analyse(tmp_path, pair(level=1), GEARS, GEAR_LOAD)
    bending = next(s.mode for s in ranking.standings if s.mode.id == "pair.a_tooth_bending")
    assert mode((ctx, ranking), "pair.mesh").reserve[0] > 1
    assert any("only 2 mm of the two sets of teeth" in x for x in bending.limits)


@pytest.mark.parametrize("sun, planet, fits", [(30, 15, True), (28, 16, False)])
def test_planets_that_cannot_be_put_in_are_not_passed(tmp_path, sun, planet, fits):
    example = Path(__file__).parents[1] / "examples/planetary_gearbox"
    for file in example.iterdir():
        text = file.read_text()
        for name, teeth, now in (("sun", sun, 30), ("planet", planet, 15)):
            if file.name == f"{name}.part.txt":
                text = text.replace(f"count = {now} ", f"count = {teeth} ")
        # the pins stand at (sun + planet) x module / 2
        text = text.replace("radius = 36 mm", f"radius = {(sun + planet) * 0.8:.4g} mm")
        (tmp_path / file.name).write_text(text)
    ctx, ranking = api.analyse(tmp_path / "main.asm.txt", tmp_path / "loadcase.toml", samples=20)
    assert ("cannot be put in" in ranking.works.verdict) is not fits
    assert (ranking.works.state == "no") is not fits


def test_a_load_that_drives_the_motor_is_helped_by_the_tooth_friction(tmp_path):
    # the lift of the geared winch, lowered: 0.15 - 0.0063 at the pins - 0.0125 at the teeth
    example = Path(__file__).parents[1] / "examples/geared_winch"
    for file in example.iterdir():
        text = file.read_text()
        (tmp_path / file.name).write_text(text.replace('\nspeed = "60 rpm"', '\nspeed = "-60 rpm"'))
    args = tmp_path / "main.asm.txt", tmp_path / "loadcase.toml"
    ctx, ranking = api.analyse(*args, samples=20)
    heat = next(s.mode for s in ranking.standings if s.mode.id == "drive.heat")
    lost, _ = tooth_friction(ctx, ctx.mech.gears["reduction"], signed=False)
    held, _ = tooth_friction(ctx, ctx.mech.gears["reduction"])
    assert (lost[0] > 0).all() and held[0] == pytest.approx(-lost[0])
    mean = np.abs(ctx.motion.effort[0]).mean() - (lost[0] / (2 * np.pi)).mean()
    assert heat.figures["mean demand"][0] == pytest.approx(mean, rel=1e-3)
    assert heat.figures["mean demand"][0] < 0.14


def test_tooth_contact_is_cut_off_where_the_involute_ends():
    # 12 and 36 teeth: the wheel's tips reach past the pinion's base circle
    first, second = _contact_ratios(12, 36, 0.001, np.radians(20), False)
    assert first + second == pytest.approx(1.405, abs=0.001)


@pytest.mark.parametrize("gap, words", [("0.5 mm", "can turn"), ("0 mm", "may not turn")])
def test_a_check_that_passes_has_no_words_of_failure(tmp_path, gap, words):
    load = TABLE_LOAD.replace('clearance = "0.5 mm"', f'clearance = "{gap}"')
    load += 'clearance_of = "parts"\n'
    ctx, ranking = analyse(tmp_path, table(20), POST, load)
    (fit,) = [c.mode for c in ranking.works.checks if c.mode.id == "post.fit"]
    assert words in fit.say
