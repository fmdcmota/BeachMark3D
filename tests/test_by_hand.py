"""Cases worked out by hand, on which the answer was once wrong."""

from pathlib import Path

import numpy as np
import pytest

from beachmark3d import api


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
