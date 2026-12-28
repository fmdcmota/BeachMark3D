"""Suggested changes are tried on the whole mechanism before they are given."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fakes import every_mode

from beachmark3d.api import analyse
from beachmark3d.checks.base import Context
from beachmark3d.checks.run import run_checks
from beachmark3d.library import Library
from beachmark3d.model import (
    Body,
    Drive,
    Duty,
    Frame,
    GearMesh,
    Interface,
    Joint,
    Load,
    Mechanism,
    Member,
    Origin,
    Value,
)
from beachmark3d.ranking import rank
from beachmark3d.results import Mode, Standing, Suggestion
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve
from beachmark3d.trial import _away, _meshes_with, _same_shafts, _Trials, try_changes

SAMPLE = Path(__file__).parent.parent / "examples" / "slider_crank"


@pytest.fixture(scope="module")
def sample():
    return analyse(SAMPLE / "main.asm.txt", SAMPLE / "loadcase.toml", samples=100)


def trial(sample, mode_id, *fixes):
    """What is left of `fixes` for one failure of the sample."""
    ctx, ranking = sample
    standings = []
    for s in ranking.standings:
        m = s.mode
        mine = list(fixes) if m.id == mode_id else []
        mode = Mode(m.id, m.where, m.part, m.kind, m.title, m.reserve, m.cycles, "", fixes=mine)
        standings.append(Standing(mode, 0.0, 0.0, s.reserve, s.life))
    standings.sort(key=lambda s: s.mode.id != mode_id)
    stops = [
        replace(c.mode, fixes=list(fixes) if c.mode.id == mode_id else [])
        for c in ranking.works.checks
    ]
    try_changes(ctx, standings, 72, stops)
    return next(m.fixes for m in [*stops, *(s.mode for s in standings)] if m.id == mode_id)


def longer(to, now=8.0):
    return Suggestion("crank_pin.length", "increase", now, to, "mm", "lowers the pressure")


def test_a_change_that_works_is_kept_with_its_result(sample):
    # Wear falls in proportion to the length: 0.72 x 17/8 = 1.53.
    (fix,) = trial(sample, "crank_pin.bush_wear", longer(17.0))
    assert fix.to == 17
    assert "goes from 0.72 to 1.5" in fix.result
    before, after, note = fix.tried
    assert (round(before, 2), round(after, 1), note) == (0.72, 1.5, "")


def test_a_change_is_taken_as_far_as_it_needs_and_no_further(sample):
    # 1.5/0.72 x 8 = 16.7 mm is what it takes.
    (short,) = trial(sample, "crank_pin.bush_wear", longer(12.0))
    (long,) = trial(sample, "crank_pin.bush_wear", longer(60.0))
    assert 16 <= short.to <= 20
    assert 16 <= long.to <= 20


def test_a_change_that_does_not_help_is_dropped(sample):
    shorter = Suggestion("crank_pin.length", "decrease", 8.0, 6.0, "mm", "wrong way")
    unknown = Suggestion("nowhere.length", "increase", 8.0, 9.0, "mm", "no such joint")
    grease = Suggestion("crank_pin.bush", "replace", None, None, "", "a bush that wears less")
    assert trial(sample, "crank_pin.bush_wear", shorter, unknown, grease) == [grease]


def test_a_change_that_harms_the_weakest_place_is_dropped(sample):
    # A thicker pin bends less, but it rubs faster and further out, so it runs hotter, and
    # overheating is already the lowest reserve but one.
    thicker = Suggestion("crank_pin.d", "increase", 5.0, 10.0, "mm", "a thicker pin")
    assert trial(sample, "crank_pin.pin_bending", thicker) == []


def test_a_change_of_size_is_tried_on_the_motion_already_found(sample, monkeypatch):
    ctx, ranking = sample
    quick = _Trials(ctx, list(every_mode(ranking).values()), 72).with_size(longer(14), 14)
    monkeypatch.setattr(ctx.motion, "path", None)
    fresh = _Trials(ctx, list(every_mode(ranking).values()), 72).with_size(longer(14), 14)
    assert quick.keys() == fresh.keys()
    for name, mode in quick.items():
        assert mode.reserve[0] == pytest.approx(fresh[name].reserve[0], rel=1e-12), name


def test_rounding_goes_away_from_the_present_size():
    assert _away(16.01, 8.0) == 17
    assert _away(0.00683, 0.007) == 0.0068
    assert _away(17.0, 8.0) == 17


@pytest.mark.parametrize("size", [-776676.0, 0.0, np.inf, np.nan])
def test_a_size_that_is_not_positive_and_finite_is_never_suggested(sample, size):
    assert trial(sample, "crank_pin.bush_wear", longer(size)) == []


def value(x, unit=""):
    return Value(float(x), unit, Origin.USER, "test")


def part(name, material="PLA", x=0.0):
    nothing = dict(com=np.zeros(3), inertia=np.zeros((3, 3)), placement=at(x))
    return Body(name, material=material, **nothing)


def at(x=0.0):
    return Frame(np.array([x, 0.0, 0.0]), np.eye(3))


def worked(mech):
    """The mechanism as `analyse` works it out, at nominal values, and its trials."""
    sampler, library = Sampler(0), Library.load()
    ctx = Context(mech, solve(mech, sampler, library, 72), sampler, library)
    ranking = rank(ctx, *run_checks(ctx))
    return ctx, ranking, _Trials(ctx, list(every_mode(ranking).values()), 72)


def gears(module=1.0):
    """20 teeth driving 40 of PLA, 0.6 N m on the wheel, with the shafts where they belong."""
    apart = module * 30e-3
    dims = dict(teeth_a=value(20), teeth_b=value(40), module=value(module * 1e-3, "mm"))
    dims |= dict(pressure_angle=value(np.radians(20), "deg"), face_width=value(0.008, "mm"))
    mesh = GearMesh("mesh", "in", "out", dims, {"a": "PLA", "b": "PLA"})
    return Mechanism(
        "gears",
        bodies={"pinion": part("pinion"), "wheel": part("wheel", x=apart)},
        joints={
            "in": Joint("in", "revolute", "world", "pinion"),
            "out": Joint("out", "revolute", "world", "wheel", at(apart)),
        },
        gears={"mesh": mesh},
        drive=Drive("in", speed=2 * np.pi),
        loads=[Load("torque", "wheel", value(0.6, "N*m"), kind="moment")],
        duty=Duty(value(20 * 3600, "h"), value(298.15, "degC")),
        gravity=np.zeros(3),
    )


def test_larger_teeth_are_tried_with_the_shafts_moved_apart():
    ctx, ranking, trials = worked(gears())
    fix = Suggestion("mesh.module", "increase", 1.0, 1.75, "mm", "larger teeth")
    after = trials.with_size(fix, 1.75)
    # The same as the gears drawn with their shafts 1.75 x (20 + 40) / 2 = 52.5 mm apart.
    real = worked(gears(1.75))[1]
    for s in real.standings:
        if "tooth" in s.mode.id:
            assert after[s.mode.id].reserve[0] == pytest.approx(s.mode.reserve[0], rel=1e-6)
    # Root stress goes as 1/module^2: 0.573 x 1.75^2 = 1.755.
    assert after["mesh.a_tooth_fatigue"].reserve[0] == pytest.approx(1.755, rel=1e-3)
    mode = next(s.mode for s in ranking.standings if s.mode.id == "mesh.a_tooth_fatigue")
    done = trials.of(mode, fix)
    assert "shafts of mesh must then be 52.5 mm apart, not 30 mm." in done.result


def test_wheels_that_share_a_gear_get_the_same_teeth():
    joints = {n: Joint(n, "revolute", "world", f"{n}_shaft") for n in "abcd"}
    meshes = [GearMesh("ab", "a", "b"), GearMesh("bc", "b", "c"), GearMesh("dd", "d", "a")]
    meshes[2].part_b = "other_wheel"  # beside the first wheel on shaft a
    mech = Mechanism("train", joints=joints, gears={m.name: m for m in meshes})
    assert _meshes_with(mech, "ab") == ["ab", "bc"]
    assert _meshes_with(mech, "dd") == ["dd"]


def lift(lead=8.0, pitch=2.0):
    """A screw turning in a nut that lifts 200 N."""
    dims = dict(d=0.010, length=0.02, lead=lead * 1e-3, pitch=pitch * 1e-3)
    dims = {k: value(v, "mm") for k, v in dims.items()} | {"friction": value(0.2)}
    thread = Interface(
        "ride", "power_screw", dims, {"screw": "1018 steel", "nut": "POM"}, {"must_hold": "yes"}
    )
    ride = Joint("ride", "prismatic", "world", "nut", follows="turn", ratio=lead * 1e-3 / 2 / np.pi)
    return Mechanism(
        "lift",
        bodies={"screw": part("screw", "1018 steel"), "nut": part("nut", "POM")},
        joints={"turn": Joint("turn", "revolute", "world", "screw"), "ride": ride},
        interfaces={"ride": thread},
        drive=Drive("turn", "sweep", stop=20 * np.pi, stroke_time=10.0, effort=value(0.7, "N*m")),
        loads=[
            Load("w", "nut", value(200, "N"), direction="with_world", vector=np.array([0, 0, -1.0]))
        ],
        duty=Duty(value(20 * 3600, "h"), value(298.15, "degC")),
        gravity=np.zeros(3),
    )


def finer(to=3.9):
    return Suggestion("ride.lead", "decrease", 8.0, to, "mm", "a finer lead holds better")


def test_a_finer_lead_is_tried_with_the_nut_moving_less_each_turn():
    ctx, ranking, trials = worked(lift())
    after = trials.with_size(finer(), 3.9)
    # dm = 10 - 2/2 = 9 mm; lead angle atan(3.9 / 9 pi) = 7.854 deg; friction angle
    # atan(0.2 / cos 15) = 11.70 deg. T = 200 x 4.5 mm x tan(19.55 deg) = 0.3196 N m.
    assert after["drive.stall"].figures["peak demand"][0] == pytest.approx(0.3196, rel=1e-3)
    mode = next(s.mode for s in ranking.standings if s.mode.id == "ride.drives_back")
    result = trials.of(mode, finer()).result
    assert "3.9 mm a turn, not 8 mm" in result and "2.1 times as many turns" in result
    assert "single-start" not in result


def test_a_lead_finer_than_the_pitch_is_tried_as_a_single_start_thread():
    ctx, ranking, trials = worked(lift(pitch=8.0))
    mode = next(s.mode for s in ranking.standings if s.mode.id == "ride.drives_back")
    assert "single-start" in trials.of(mode, finer()).result


def test_a_change_that_would_clash_with_another_of_that_name_is_dropped():
    # A joint and a part both called rod, each 5 mm: one can't change without the other.
    joints = {"rod": Joint("rod", "revolute", "world", "rod")}
    pin = Interface(
        "rod",
        "plain_pin",
        {"d": value(0.005, "mm"), "length": value(0.02, "mm")},
        {"pin": "PLA", "bush": "PLA"},
    )
    mech = Mechanism(
        "clash",
        bodies={"rod": part("rod")},
        joints=joints | {"end": Joint("end", "revolute", "rod", "tip", at(0.06))},
        interfaces={"rod": pin},
        members={"rod": Member("rod", "link", "rod", "end", {"d": value(0.005, "mm")})},
        drive=Drive("rod", speed=2 * np.pi),
        loads=[
            Load("w", "rod", value(5, "N"), point=np.array([0.06, 0, 0]), direction="with_world",
                 vector=np.array([0, 1.0, 0]))
        ],
        duty=Duty(value(10 * 3600, "h"), value(298.15, "degC")),
        gravity=np.zeros(3),
    )  # fmt: skip
    mech.bodies["tip"] = part("tip", x=0.06)
    ctx, ranking, trials = worked(mech)
    thicker = Suggestion("rod.d", "increase", 5.0, 8.0, "mm", "a thicker pin")
    assert trials.with_size(thicker, 8.0) is None


def test_a_mesh_beside_the_changed_one_on_the_same_shafts_is_named():
    mech = gears()
    mech.gears["mesh_1"] = replace(mech.gears["mesh"], name="mesh_1", part_a="low", part_b="big")
    assert _same_shafts(mech, ["mesh"]) == [
        "mesh_1 is on the same shafts, so its gears need the same distance."
    ]
    assert _same_shafts(mech, ["mesh", "mesh_1"]) == []


def test_a_size_nobody_would_make_is_not_offered(sample):
    # The pin is 5 mm across, so a bush over 4 x 5 = 20 mm long is not offered.
    (fix,) = trial(sample, "crank_pin.bush_wear", longer(167.0))
    assert 16 <= fix.to <= 20  # the formula asked for too much; 17 mm already does it
    fix = Suggestion("crank_pin.length", "increase", 8.0, 167.0, "mm", "lowers the pressure")
    ctx, ranking = sample
    mode = next(s.mode for s in ranking.standings if s.mode.id == "crank_pin.bush_wear")
    # A bush that wears thirty times as fast needs more than 20 mm by the trial too.
    worn = replace(mode, reserve=mode.reserve / 30)
    trials = _Trials(ctx, list(every_mode(ranking).values()), 72)
    trials.before[mode.id] = float(worn.reserve[0])
    trials.with_size = lambda f, size: {mode.id: replace(worn, reserve=worn.reserve * size / 8)}
    told = trials.of(worn, fix)
    assert (told.now, told.to, told.unit) == (None, None, "")
    assert told.why.startswith(
        "no size alone is enough (about 167 mm would be needed, more than the 20 mm"
    )


def test_a_tried_change_says_that_the_design_mass_was_kept():
    arm = Body("arm", mass=Value(0.13, "g", Origin.DESIGN))
    ctx = SimpleNamespace(mech=Mechanism("m", bodies={"arm": arm}))
    said = _Trials._kept(SimpleNamespace(ctx=ctx), "arm.thickness")
    assert said == "The 130 g that the design gives arm was kept."
    arm.mass = Value(0.13, "g", Origin.USER)
    assert _Trials._kept(SimpleNamespace(ctx=ctx), "arm.thickness") == ""
