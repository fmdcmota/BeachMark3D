"""What a verdict says of designs that a check by hand found it got wrong."""

from __future__ import annotations

from beachmark3d import api


def analysed(folder, files, loadcase, samples=20):
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    (folder / "loadcase.toml").write_text(loadcase, encoding="utf-8")
    return api.analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=samples)


def verdict(folder, files, loadcase, samples=20):
    return analysed(folder, files, loadcase, samples)[1].works


# A table on three cranks, the middle pivot a little low.
CRANKS = {
    "crank.part.txt": """partdown 3
part "crank" {
  material "PLA"
  made by print
  param span = 30 mm "Between pin centres"
  sketch s on xy(-2 mm) { outline = slot(from: [0, 0], to: [span, 0], width: 10 mm) - circle(d: 4.2 mm) - circle(d: 4.2 mm, center: [span, 0]) }
  bar = extrude(s, 4 mm)
  frame near = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame far = place(origin: [span, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "frame.part.txt": """partdown 3
part "Frame" {
  material "PLA"
  made by print
  param low = 0.02 mm "How far the middle pivot sits too low"
  sketch b on xy(-10 mm) { outline = rect(150 mm, 20 mm, center: [60 mm, 0]) }
  plate = extrude(b, 4 mm)
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame b = place(origin: [60 mm, -low, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame c = place(origin: [120 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "main.asm.txt": """partdown 3
assembly "Table on three cranks" {
  use frame_ = part("frame.part")
  use left = part("crank.part")
  use right = part("crank.part")
  use mid = part("middle.part")
  use table = part("table.part")
  joint motor = revolute(frame_.a, left.near, same_way: true, at: 90 deg, free: true)
  joint left_pin = revolute(left.far, table.a, same_way: true, at: -90 deg, free: true)
  joint right_pivot = revolute(frame_.c, right.near, same_way: true, at: 90 deg, free: true)
  close right_pin = revolute(table.c, right.far, same_way: true)
  joint mid_pivot = revolute(frame_.b, mid.near, same_way: true, at: 90 deg, free: true)
  close mid_pin = revolute(table.b, mid.far, same_way: true)
}
""",
    "middle.part.txt": """partdown 3
part "middle" {
  material "PLA"
  made by print
  param span = 30.02 mm "Between pin centres"
  sketch s on xy(-2 mm) { outline = slot(from: [0, 0], to: [span, 0], width: 10 mm) - circle(d: 4.2 mm) - circle(d: 4.2 mm, center: [span, 0]) }
  bar = extrude(s, 4 mm)
  frame near = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame far = place(origin: [span, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
    "table.part.txt": """partdown 3
part "Table" {
  material "PLA"
  made by print
  sketch s on xy(2 mm) { outline = slot(from: [0, 0], to: [120 mm, 0], width: 12 mm) }
  bar = extrude(s, 4 mm)
  frame a = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame b = place(origin: [60 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
  frame c = place(origin: [120 mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
""",
}
PIN = """type = "plain_pin"
d = "4 mm"
length = "4 mm"
clearance = "0.2 mm"
pin = "hardened steel"
bush = "PLA"
"""
CRANKS_CASE = """[gravity]
direction = [0, -1, 0]
[drive]
joint = "motor"
sweep = ["60 deg", "120 deg"]
stroke_time = "1 s"
motor_torque = "0.5 N*m"
[duty]
life = "10 h"
[[load]]
name = "tray"
body = "table"
at = "b"
force = "5 N"
direction = [0, -1, 0]
""" + "".join(
    f"[joint.{name}]\n{PIN}"
    for name in ("motor", "left_pin", "right_pivot", "right_pin", "mid_pivot", "mid_pin")
)


def test_a_misfit_smaller_than_the_play_turns_and_names_the_play_it_takes(tmp_path):
    works = verdict(tmp_path, CRANKS, CRANKS_CASE)
    assert works.state != "no"
    assert "The parts do not quite fit: they take up 0.0021 of the 0.4 mm of play" in works.verdict


def test_the_same_misfit_with_no_play_locks(tmp_path):
    tight = CRANKS_CASE.replace('clearance = "0.2 mm"', 'clearance = "0 mm"')
    works = verdict(tmp_path, CRANKS, tight)
    assert works.verdict.startswith("It won't work: the parts lock at 100 deg.")
