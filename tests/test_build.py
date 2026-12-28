"""Mechanisms drawn in the plane: their motion, their layers and the files written from them.

The answers come from hand sums: a slider-crank strokes twice its throw, two gears turn in the
ratio of their teeth, and Grashof's rule says which four-bar can turn right round.
"""

import math

import pytest

from beachmark3d import build
from beachmark3d.api import InputError
from beachmark3d.web import service

STARTERS = build.starters()


def files_of(key: str) -> tuple[dict, str]:
    out = build.write(STARTERS[key][2], STARTERS[key][0])
    return out["files"], out["main"]


def opened(key: str) -> dict:
    files, main = files_of(key)
    answer = service.handle("open", {"files": files, "main": main})
    assert answer["ok"], answer
    return answer | {"files": files, "main": main}


def test_a_slider_crank_strokes_twice_its_throw():
    moved = build.movement(STARTERS["slider_crank"][2])
    assert moved["moves"] and moved["full"]
    x = [frame["points"]["C"][0] for frame in moved["frames"]]
    assert max(x) - min(x) == pytest.approx(2 * 15, abs=0.05)
    assert all(abs(frame["points"]["C"][1]) < 1e-6 for frame in moved["frames"])


def test_a_slotted_lever_comes_back_faster_than_it_goes():
    plan = STARTERS["quick_return"][2]
    frames = build.movement(plan)["frames"]
    angles = [
        math.degrees(math.atan2(f["points"]["D"][1] + 50, f["points"]["D"][0])) for f in frames
    ]
    half = math.degrees(math.asin(12 / 50))  # the lever touches the crank pin's circle
    assert max(angles) - min(angles) == pytest.approx(2 * half, abs=0.1)
    one = (angles.index(min(angles)) - angles.index(max(angles))) % len(angles) * 360 / len(angles)
    assert max(one, 360 - one) == pytest.approx(180 + 2 * half, abs=6)
    text = build.write(plan)["files"]["main.asm.txt"]
    assert "slide_1 = prismatic(" in text and "link_2.slide_1" in text


def test_gears_turn_in_the_ratio_of_their_teeth():
    moved = build.movement(STARTERS["gear_train"][2])
    assert moved["meshes"] == [["1", "2"], ["3", "4"]]
    first, second = moved["frames"][0]["gears"], moved["frames"][1]["gears"]
    step = second["1"] - first["1"]
    assert second["2"] - first["2"] == pytest.approx(-step * 14 / 42, abs=1e-3)
    assert second["4"] - first["4"] == pytest.approx(step / 9, abs=1e-3)


def test_grashof_in_words_when_a_crank_cannot_turn_round():
    plan = build.starters()["four_bar"][2]
    assert "can turn right round" in build.grashof(plan)
    # Bars 60 (frame), 40 (crank), 45 and 30: 30 + 60 is more than 40 + 45.
    plan["points"]["B"].update(x=0.0, y=40.0)
    rocker = build._meet((0, 40), 45, (60, 0), 30)
    plan["points"]["C"].update(x=rocker[0], y=rocker[1])
    moved = build.movement(plan)
    assert moved["moves"] and not moved["full"]
    said = " ".join(moved["said"])
    assert "cannot go right round" in said and "30.0 + longest 60.0 = 90.0 mm" in said
    out = build.write(plan)
    assert "sweep = [" in out["files"]["loadcase.toml"]
    assert any("swing" in line for line in out["said"])


def test_a_link_that_nothing_holds_is_named():
    plan = build.starters()["four_bar"][2]
    plan["links"] = plan["links"][:2]
    moved = build.movement(plan)
    assert not moved["moves"]
    assert moved["said"][0].startswith("Not held")
    with pytest.raises(InputError, match="Not held"):
        build.write(plan)


def test_nonsense_is_refused_in_words():
    for bad in (
        None,
        {"points": {"A": {"x": "1", "y": 0}}},
        {"points": {"A": {"x": 0, "y": 0}}, "links": [{"id": "1", "points": ["A", "Z"]}]},
        {"points": {}, "settings": {"material": "steel\n[drive]"}},
    ):
        answer = service.handle("build_motion", {"plan": bad})
        assert not answer["ok"] and "crash" not in answer, answer


def test_what_is_left_blank_stays_blank():
    plan = build.starters()["four_bar"][2]
    plan["settings"].update(torque=None, life=None)
    plan["loads"] = []
    text = build.write(plan)["files"]["loadcase.toml"]
    assert (
        "motor_torque" not in text and "[duty]" not in text and "load" not in text.split("\n", 2)[2]
    )


@pytest.mark.parametrize("key", list(STARTERS))
def test_each_starter_opens_and_moves_as_drawn(key):
    answer = opened(key)
    design = answer["design"]
    assert answer["problems"] == [] and design["motion"], design.get("gaps")
    assert not [g for g in design.get("gaps", []) if g["where"] == "motion"]
    assert design["motion"]["drive"]["joint"] == "motor"


@pytest.mark.parametrize("key", list(STARTERS))
def test_the_drawing_comes_back_from_the_files(key):
    files, main = files_of(key)
    assert build.reopen(files[main]) == build.checked(STARTERS[key][2])


def test_the_written_slider_strokes_as_far_as_drawn():
    answer = opened("slider_crank")
    x = [p[0] for p in answer["design"]["motion"]["bodies"]["block_1"]["pos"]]
    assert max(x) - min(x) == pytest.approx(30, abs=0.1)


@pytest.mark.parametrize("key", ["four_bar", "gear_train"])
def test_a_starter_can_be_tested(key):
    answer = opened(key)
    payload = {"files": answer["files"], "main": answer["main"], "loadcase": answer["draft"]}
    run = service.handle("run", payload | {"samples": 100})
    assert run["ok"], run
    assert run["report"]["verdict"].startswith(("It works", "It runs at first"))


@pytest.mark.parametrize("key", list(STARTERS))
def test_no_pin_or_part_of_a_layer_runs_into_another(key):
    """The layers are searched for; here the written ones are looked at again, pose by pose."""
    machine = build._Machine(build.checked(STARTERS[key][2]))
    layout = build._Layout(build.Motion(machine))
    layout.arrange()
    meshed = {frozenset(pair) for pair in machine.meshes}
    links = [b for b in machine.bodies if b.kind != "block"]
    for i, a in enumerate(links):
        for b in links[i + 1 :]:
            if a.layer != b.layer or frozenset((a, b)) in meshed:
                continue
            for host_a, p, q, ra in layout.shapes[a]:
                for host_b, r, s, rb in layout.shapes[b]:
                    far = build._apart(
                        layout.motion.place(host_a, p),
                        layout.motion.place(host_a, q),
                        layout.motion.place(host_b, r),
                        layout.motion.place(host_b, s),
                    )
                    assert far.min() >= ra + rb, (a.name, b.name)


def test_a_mesh_is_snapped_only_at_its_true_distance():
    plan = build.starters()["gear_train"][2]
    plan["points"]["B"]["x"] += 1
    moved = build.movement(plan)
    assert ["1", "2"] not in moved["meshes"]
    assert math.isclose(build.checked(plan)["points"]["B"]["x"], 43.0)


@pytest.mark.parametrize(
    "plan", ['"[" * 100_000', {"points": 5}, {"links": 5}, {"points": {"A": 5}}]
)
def test_a_stranger_s_drawing_is_refused_in_words(plan):
    with pytest.raises(build.InputError, match="cannot be read"):
        if isinstance(plan, str):
            build.reopen(build._MARK + "[" * 100_000)
        else:
            build.checked(plan)
