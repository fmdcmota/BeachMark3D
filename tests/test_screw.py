"""A bench vice: a screw turning in the base moves a jaw, worked out by hand.

The screw is d 12 mm and the friction 0.15 on a 30 deg thread, so the friction angle is
atan(0.15 / cos 15 deg) = 8.826 deg. A drive turns it at 10 rpm with up to 10 N m.
"""

from pathlib import Path

import pytest
from fakes import every_mode

from beachmark3d import api

STEEL = 'material "1018 steel"'
PARTS = {
    "base": (STEEL, "rect(40 mm, 40 mm)", 5),
    "screw": (STEEL, "circle(d: 12 mm)", 200),
    "jaw": ('material "POM"', "rect(40 mm, 40 mm)", 30),
}
TURN = "joint turn = revolute(base.ax, screw.ax, free: true)"
NUT = "joint {0} = prismatic(base.ax, {1}.ax, at: {2} mm, follows: turn, per_turn: {3} mm)"


def vice(*joints):
    return [TURN, *joints] if joints else [TURN, NUT.format("ride", "jaw", 50, 8)]


def two_jaws(per_turn=3):
    return vice(
        NUT.format("ride", "jaw", 50, per_turn), NUT.format("ride2", "jaw2", 150, -per_turn)
    )


def design(folder: Path, joints) -> Path:
    for name, (material, sketch, length) in PARTS.items():
        text = f"{material}\n sketch s on xy {{ o = {sketch} }}\n b = extrude(s, {length} mm)\n"
        text += " frame ax = place(origin:[0,0,0], z:[0,0,1], x:[1,0,0])\n"
        text += " frame face = place(origin:[0,60 mm,0], z:[0,0,1], x:[1,0,0])"
        (folder / f"{name}.part.txt").write_text(f'partdown 3\npart "{name}" {{\n{text}\n}}\n')
    uses = [f'use {n} = part("{n}.part")' for n in PARTS] + ['use jaw2 = part("jaw.part")']
    body = "\n ".join([*uses, *joints])
    path = folder / "vice.asm.txt"
    path.write_text(f'partdown 3\nassembly "vice" {{\n {body}\n}}\n')
    return path


def thread(**over):
    table = dict(type="power_screw", d="12 mm", pitch="2 mm", length="30 mm")
    table |= dict(free_length="150 mm", friction="0.15", screw="1018 steel", nut="POM")
    table |= dict(must_hold="yes") | over
    return {k: v for k, v in table.items() if v is not None}


def clamp(body="jaw", way=-1, at="ax"):
    """1000 N against the travel of a jaw."""
    return dict(name=f"clamp_{body}", body=body, at=at, force="1000 N", direction=[0, 0, way])


def run(tmp_path, joints, threads=None, loads=None, drive=None, **more):
    case = dict(
        drive=drive or dict(joint="turn", speed="10 rpm", motor_torque="10 N*m"),
        duty=dict(life="10 h"),
        gravity=False,
        load=loads or [clamp()],
        joint=threads or {"turn": thread()},
        **more,
    )
    mech = api.read_design(design(tmp_path, joints))
    ctx, ranking = api.analyse_mechanism(mech, case, samples=0)
    modes = every_mode(ranking)
    return ctx, modes, ranking.not_assessed


def reserve(modes, name):
    return float(modes[name].reserve[0])


def effort(ctx):
    return float(ctx.motion.effort[0].max())


# 1. A lead that only the design gives -----------------------------------------------------

LAYOUTS = {
    "nut follows turn": (vice(), "turn", "jaw"),
    "power screw on the nut": (vice(), "ride", "jaw"),
    "turn follows nut": (
        [
            "joint ride = prismatic(base.ax, jaw.ax, at: 50 mm)",
            "joint turn = revolute(base.ax, screw.ax, follows: ride, per_turn: 8 mm)",
        ],
        "turn",
        "jaw",
    ),
    "turn follows nut, on the nut": (
        [
            "joint ride = prismatic(base.ax, jaw.ax, at: 50 mm)",
            "joint turn = revolute(base.ax, screw.ax, follows: ride, per_turn: 8 mm)",
        ],
        "ride",
        "jaw",
    ),
    "turning nut": (
        [
            "joint turn = revolute(base.ax, jaw.ax, free: true)",
            "joint ride = prismatic(base.ax, screw.ax, at: 50 mm, follows: turn, per_turn: 8 mm)",
        ],
        "turn",
        "screw",
    ),
    "cylindrical": (
        ["joint turn = cylindrical(base.ax, screw.ax, free: true, pitch: 8 mm)"],
        "turn",
        "screw",
    ),
}


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("typed", [None, "8 mm"])
def test_drives_back_and_its_new_lead_with_the_lead_from_the_design(tmp_path, layout, typed):
    joints, on, loaded = LAYOUTS[layout]
    _, modes, _ = run(tmp_path, joints, {on: thread(lead=typed)}, [clamp(loaded)])
    mode = modes[f"{on}.drives_back"]
    # dm = 12 - 2/2 = 11 mm: 0.15 / cos 15 = 0.15529 against 8 / (11 pi) = 0.23150.
    assert float(mode.reserve[0]) == pytest.approx(0.6708, rel=1e-3)
    (fix,) = mode.fixes
    assert fix.parameter == f"{on}.lead"
    assert fix.to < 8 and "a turn, not 8 mm" in fix.result


# 2. Threads whose pitch is not known ------------------------------------------------------

SCREW_CHECKS = (
    "Nut thread crushes",
    "Nut thread wears out",
    "Screw buckles",
    "Screw is driven back by the load",
    "Screw yields in its core",
)


@pytest.mark.parametrize("d, lead", [("8 mm", 8), ("12 mm", 25), ("8 mm", 16), ("8 mm", 20)])
def test_a_long_lead_without_a_pitch_is_not_assessed(tmp_path, d, lead):
    # Each lead is over 0.3 d, so it is not the pitch: the screw has several starts.
    joints = vice(NUT.format("ride", "jaw", 50, lead))
    ctx, modes, missed = run(tmp_path, joints, {"turn": thread(d=d, pitch=None)})
    assert not [m for m in modes if m.startswith("turn.")]
    (entry,) = [n for n in missed if n.needs == ("turn.pitch",) and n.where != "drive"]
    assert entry.title.split("; ") == list(SCREW_CHECKS)
    (note,) = [n for n in ctx.motion.notes if "pitch" in n]
    assert "thread friction at ride is left out" in note
    # Only the travel is left to drive: 1000 x lead / (2 pi).
    assert effort(ctx) == pytest.approx(lead / (2 * 3.14159265), rel=1e-6)


@pytest.mark.parametrize(
    "over, message",
    [
        # The core is d - 1.226869 pitch: 12 - 1.226869 x 10 is below zero.
        ({"pitch": "10 mm", "lead": None}, "no core"),
        ({"pitch": "30 mm", "lead": None}, "no core"),
        ({"pitch": "9 mm"}, "advance less than that"),
    ],
)
def test_an_impossible_pitch_is_an_input_error(tmp_path, over, message):
    with pytest.raises(api.InputError, match=message):
        run(tmp_path, vice(), {"turn": thread(**over)})


# 3. The force that goes through the thread ------------------------------------------------


def guided(**drive):
    """The load 60 mm off the axis, on a guide 100 mm long with friction 0.3."""
    slide = dict(type="slider", width="20 mm", length="100 mm", friction="0.3")
    slide |= dict(runner="POM", rail="1018 steel")
    return dict(
        threads={"turn": thread(pitch=None, must_hold=None), "ride": slide},
        loads=[clamp(at="face")],
    )


def test_the_thread_carries_the_load_and_the_guide_friction(tmp_path):
    ctx, modes, _ = run(tmp_path, vice(NUT.format("ride", "jaw", 50, 3)), **guided())
    # Guide friction 0.3 x 2 x 1000 x 60/100 = 360 N, so the thread carries 1360 N.
    assert ctx.motion.thread_force["ride"][0].max() == pytest.approx(1360, rel=1e-4)
    # dm = 12 - 3/2 = 10.5 mm: p = 2 x 1360 / (pi 10.5 30) = 2.749 MPa.
    assert modes["turn.thread_pressure"].figures["pressure"][0] == pytest.approx(2.749e6, rel=1e-3)
    # Lead angle atan(3 / (10.5 pi)) = 5.196 deg: 1360 x 5.25 mm x tan 14.022 = 1.783 N m.
    assert effort(ctx) == pytest.approx(1.783, rel=1e-3)
    assert modes["turn.screw_core"].figures["torque"][0] == pytest.approx(1.783, rel=1e-3)


def test_an_actuator_on_the_nut_leaves_the_thread_unloaded(tmp_path):
    drive = dict(joint="ride", sweep=["50 mm", "80 mm"], stroke_time="2 s", motor_force="5 kN")
    ctx, modes, _ = run(tmp_path, vice(NUT.format("ride", "jaw", 50, 3)), drive=drive)
    assert abs(ctx.motion.thread_force["ride"]).max() < 1e-6
    assert reserve(modes, "turn.thread_pressure") > 1e6
    assert "turn.drives_back" not in modes


# 4. Two nuts on one screw -----------------------------------------------------------------


@pytest.mark.parametrize("on", ["turn", "ride"])
def test_each_nut_of_a_self_centring_vice_takes_its_torque(tmp_path, on):
    threads = {on: thread(pitch=None)}
    # One jaw: 1000 x 5.25 mm x tan 14.022 deg = 1.311 N m, as above.
    ctx, modes, _ = run(tmp_path, two_jaws(), threads, [clamp("jaw2", 1)])
    assert effort(ctx) == pytest.approx(1.311, rel=1e-3)
    # p = 2 x 1000 / (pi 10.5 30) = 2.021 MPa, on the loaded nut though it is the second.
    assert modes[f"{on}.thread_pressure"].figures["pressure"][0] == pytest.approx(2.021e6, rel=1e-3)
    ctx, modes, _ = run(tmp_path, two_jaws(), threads, [clamp(), clamp("jaw2", 1)])
    assert effort(ctx) == pytest.approx(2.623, rel=1e-3)
    assert reserve(modes, "drive.stall") == pytest.approx(10 / 2.623, rel=1e-3)
    # The screw carries the torque of both, and at most 1000 N along it, as the two jaws
    # push opposite ways. Core 12 - 1.226869 x 3 = 8.319 mm: sigma = 18.40 MPa,
    # tau = 16 x 2.623 / (pi 8.319^3) = 23.20 MPa, von Mises 44.20 MPa.
    core = modes[f"{on}.screw_core"].figures
    assert core["torque"][0] == pytest.approx(2.623, rel=1e-3)
    assert core["stress"][0] == pytest.approx(44.20e6, rel=1e-3)


def test_two_nuts_that_push_the_same_way_both_load_the_screw(tmp_path):
    joints = vice(NUT.format("ride", "jaw", 50, 3), NUT.format("ride2", "jaw2", 150, 3))
    loads = [clamp(), clamp("jaw2")]
    _, modes, _ = run(tmp_path, joints, {"turn": thread(pitch=None)}, loads)
    # 2000 N on the core of 8.319 mm: 36.79 MPa; with tau 23.20 MPa, 54.51 MPa.
    assert modes["turn.screw_core"].figures["stress"][0] == pytest.approx(54.51e6, rel=1e-3)


def test_a_power_screw_on_each_nut_counts_each_thread_once(tmp_path):
    threads = {j: thread(pitch=None) for j in ("ride", "ride2")}
    ctx, modes, _ = run(tmp_path, two_jaws(), threads, [clamp(), clamp("jaw2", 1)])
    assert effort(ctx) == pytest.approx(2.623, rel=1e-3)
    assert modes["ride2.thread_pressure"].figures["pressure"][0] == pytest.approx(2.021e6, rel=1e-3)


# 6. A lead that contradicts the design ----------------------------------------------------


def test_a_lead_that_the_design_contradicts_is_an_input_error(tmp_path):
    joints = vice(NUT.format("ride", "jaw", 50, 3))
    with pytest.raises(api.InputError, match="is 8 mm, but the design moves ride 3 mm a turn"):
        run(tmp_path, joints, {"turn": thread(lead="8 mm")})
    # Within 1% they are the same thread.
    run(tmp_path, joints, {"turn": thread(lead="3.02 mm")})


def test_a_motor_is_not_judged_without_the_friction_of_the_thread(tmp_path):
    joints = vice(NUT.format("ride", "jaw", 50, 25))
    drive = dict(joint="turn", speed="60 rpm", motor_torque="5 N*m")
    _, modes, missed = run(tmp_path, joints, {"turn": thread(pitch=None)}, drive=drive)
    assert "drive.stall" not in modes
    (entry,) = [n for n in missed if n.title == "motor stalls"]
    assert entry.needs == ("turn.pitch",)
    assert "needs more than was found" in entry.reason
    # With the pitch the friction is known, and so is the motor's reserve.
    _, modes, _ = run(tmp_path, joints, {"turn": thread(pitch="3 mm")}, drive=drive)
    assert 0 < reserve(modes, "drive.stall") < 2
