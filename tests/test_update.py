"""A newer STEP file of an assembly: the person's work is kept, and what no longer fits is asked."""

import json
import tomllib

import pytest
import step_files as ws

from beachmark3d import cli
from beachmark3d.cad import update
from beachmark3d.web import service

Z, X = (0, 0, 1), (1, 0, 0)


def step(
    length=50.0, hole=4.1, arm="lever", order=(0, 1), arms=2, extra=False, moved=0.0, second=90.0
):
    """A plate that holds two headed pins, with a lever turning on each. `moved` shifts the
    second pin, its hole and its lever together; `second` is where that lever is."""
    w = ws.Writer()
    holes = [(20, 30, 4.05), (90 + moved, 30, 4.05)]
    base = ws.plate(w, "base plate", (120, 60, 10), holes)[0]
    pin = ws.shaft(w, "shaft", 4, 7, 25, 5, 0.8, 0.5)[0]
    lever = ws.lever(w, arm, length, 9, hole, 3.0, 6)[0]
    at = [(20, 30, 10), (second + moved, 30, 10)]
    uses = [(base, (0, 0, 0), Z, X)]
    uses += [(pin, (x, 30, -9), Z, X) for x in [(20, 90 + moved)[i] for i in order]]
    uses += [(lever, at[i], Z, (0, 1, 0)) for i in order if i < arms]
    if extra:
        uses.append((ws.plate(w, "cover", (20, 20, 2), [])[0], (50, 0, 10), Z, X))
    w.assembly("gripper", uses)
    return w.text()


def ask(action, payload):
    result = json.loads(json.dumps(service.handle(action, payload), allow_nan=False))
    assert result["ok"], result
    return result


def design(found):
    return json.loads(found["files"][found["main"]])


def named(found, what, x=0.02):
    """The name of the part `what` at x m: the numbers of copies follow the file."""
    for name, body in design(found)["bodies"].items():
        if name.split("[")[0] == what and abs(body["placement"]["origin"][0] - x) < 0.015:
            return name
    raise AssertionError(f"no {what} at {x}")


def state(found, a, b):
    return next(p["state"] for p in design(found)["proposals"] if set(p["parts"]) == {a, b})


@pytest.fixture(scope="module")
def done():
    """The first file, opened and worked on: PLA on the near lever, PETG on the far one."""
    found = ask("import", {"name": "gripper.step", "text": step()})
    main = found["main"]
    proposals = json.loads(found["files"][main])["proposals"]
    answers = {p["id"]: {"state": "accepted"} for p in proposals if p["kind"]}
    decided = ask(
        "decide",
        {"files": found["files"], "main": main, "ground": "base plate", "answers": answers},
    )
    assert decided["loose"] == []
    out = {"files": decided["files"], "main": main}
    case = ask("open", out)["draft"]
    near, far = named(out, "lever"), named(out, "lever", 0.09)
    drive = f"{near} on {named(out, 'shaft')}"
    case["drive"] = {"joint": drive, "speed": "20 rpm", "motor_torque": "1 N*m"}
    case["duty"] = {"life": "50 h"}
    case["load"] = [{"name": "pull", "body": far, "force": "2 N", "direction": "against_motion",
                     "at": ["40 mm", "0 mm", "3 mm"]}]  # fmt: skip
    case["part"] = {near: {"material": "PLA", "mass": "20 g"}, far: {"material": "PETG"},
                    "base plate": {"material": "PLA"}}  # fmt: skip
    case["joint"][drive]["pin"] = "stainless 304"
    return {**out, "loadcase": case}


def again(done, text, **more):
    return ask("reimport", {**done, "name": "gripper v2.step", "text": text, **more})


def said(found, status):
    return " | ".join(
        f"{c['name']}: {c['words']}" for c in found["changes"] if c["status"] == status
    )


def the(found, part="lever"):
    """(the near part, the far one, what was set on the near joint)"""
    near, far = named(found, part), named(found, part, 0.09)
    joint = f"{near} on {named(found, 'shaft')}"
    return near, far, found["loadcase"]["joint"].get(joint, {})


def kept_all(done, found, x=0.09):
    near, far = named(found, "lever"), named(found, "lever", x)
    drive = f"{near} on {named(found, 'shaft')}"
    case = found["loadcase"]
    assert case["drive"]["joint"] == drive and case["drive"]["speed"] == "20 rpm"
    assert case["duty"] == {"life": "50 h"} and case["load"][0]["body"] == far
    assert case["part"][near]["material"] == "PLA" and case["part"][far]["material"] == "PETG"
    assert case["joint"][drive]["pin"] == "stainless 304"
    mech = design(found)
    assert [p["state"] for p in mech["proposals"]] == ["accepted"] * 4
    assert mech["joints"][drive]["child"] == near and found["loose"] == []
    ask("open", {"files": found["files"], "main": found["main"]})


def test_the_same_file_again_keeps_everything(done):
    found = again(done, step())
    kept_all(done, found)
    assert not said(found, "look") and not said(found, "moved")
    assert found["loadcase"]["joint"] == done["loadcase"]["joint"]
    assert found["files"].keys() == done["files"].keys()


def test_a_longer_lever(done):
    found = again(done, step(length=70))
    kept_all(done, found)
    assert "shape of lever" in said(found, "moved")
    assert "mass 20 g was typed for the older shape" in said(found, "look")
    assert found["loadcase"]["part"][named(found, "lever")]["mass"] == "20 g"


def test_a_bigger_pin_hole_takes_the_new_play(done):
    assert done["loadcase"]["joint"][done["loadcase"]["drive"]["joint"]]["clearance"] == "0.2 mm"
    found = again(done, step(hole=4.3))
    kept_all(done, found)
    assert the(found)[2]["clearance"] == "0.6 mm"
    assert the(found)[2]["pin"] == "stainless 304"
    assert "is now 0.6 mm in the drawing (it was 0.2 mm)" in said(found, "moved")
    # One that was typed stays, and is pointed out.
    typed = json.loads(json.dumps(done["loadcase"]))
    typed["joint"][typed["drive"]["joint"]]["clearance"] = "0.35 mm"
    found = again({**done, "loadcase": typed}, step(hole=4.3))
    assert the(found)[2]["clearance"] == "0.35 mm"
    assert "You typed 0.35 mm" in said(found, "look")


def test_a_hole_that_no_longer_fits_is_asked_again(done):
    found = again(done, step(hole=6.0))
    near, far, _ = the(found)
    assert state(found, named(found, "shaft"), near) == "open"
    assert state(found, "base plate", named(found, "shaft")) == "accepted"
    assert "now 12.00 mm for the 8.00 mm pin" in said(found, "look")
    assert set(found["loose"]) == {near, far}
    assert found["changes"][0]["status"] == "look"
    # The drive still names its joint, which comes back when it is accepted.
    assert found["loadcase"]["drive"]["joint"] == f"{near} on {named(found, 'shaft')}"


def test_a_renamed_part_is_offered_and_not_taken(done):
    found = again(done, step(arm="finger"))
    near = named(found, "finger")
    assert sorted(m["new"] for m in found["matches"]) == sorted(
        [near, named(found, "finger", 0.09)]
    )
    assert state(found, named(found, "shaft"), near) == "open"
    assert state(found, "base plate", named(found, "shaft")) == "accepted"
    assert "same shape" in said(found, "look")
    assert set(found["loadcase"]["part"]) == {"base plate"}
    # One line for each part says it, and no "[1]" is shown to a person.
    assert not [c for c in found["changes"] if c["what"] == "setup" and c["status"] != "kept"]
    assert "[" not in said(found, "look")
    # Said to be the same part, all of it comes across.
    yes = {m["old"]: m["new"] for m in found["matches"]}
    found = again(done, step(arm="finger"), matches=yes)
    near, far, joint = the(found, "finger")
    assert state(found, named(found, "shaft"), near) == "accepted" and found["loose"] == []
    assert found["loadcase"]["part"][near]["mass"] == "20 g"
    assert found["loadcase"]["drive"]["joint"] == f"{near} on {named(found, 'shaft')}"
    assert found["loadcase"]["load"][0]["body"] == far and joint["pin"] == "stainless 304"


def test_a_part_removed(done):
    found = again(done, step(arms=1))
    near = named(found, "lever")
    assert "is no longer in the assembly" in said(found, "look")
    assert (
        set(found["loadcase"]["part"]) == {near, "base plate"} and found["loadcase"]["load"] == []
    )
    assert state(found, named(found, "shaft"), near) == "accepted" and found["loose"] == []


def test_a_part_added(done):
    found = again(done, step(extra=True))
    assert "cover is new" in said(found, "look")
    assert found["loose"] == ["cover"]
    assert state(found, named(found, "shaft"), named(found, "lever")) == "accepted"
    assert any("cover" in p["parts"] for p in design(found)["proposals"] if p["state"] == "open")


def test_parts_that_move_together_take_their_joints_along(done):
    found = again(done, step(moved=8))
    kept_all(done, found, 0.098)
    far = named(found, "lever", 0.098)
    assert "is 8.0 mm from where it was" in said(found, "moved")
    assert "moved with its holes to x 98.0" in said(found, "moved")
    at = next(
        p for p in design(found)["proposals"] if p["kind"] == "revolute" and far in p["parts"]
    )
    assert at["at"][0] == pytest.approx(0.098)


def test_one_part_moved_off_its_pin_is_asked_again(done):
    found = again(done, step(second=70))
    far = named(found, "lever", 0.07)
    assert state(found, named(found, "shaft", 0.09), far) == "open"
    assert state(found, named(found, "shaft"), named(found, "lever")) == "accepted"
    assert "no longer a pin in a hole" in said(found, "look")


@pytest.mark.parametrize("order", [(1, 0)])
def test_another_order_matches_copies_by_place(done, order):
    text = step(order=order)
    # The numbers do change hands, or this would show nothing.
    fresh = ask("import", {"name": "gripper.step", "text": text})
    assert named(fresh, "lever") != named(done, "lever")
    found = again(done, text)
    kept_all(done, found)
    assert design(found)["imported"]["ground"] == "base plate"


def test_a_rejected_joint_and_a_part_left_out_stay_so(done):
    far = named(done, "lever", 0.09)
    mech = design(done)
    one = next(p["id"] for p in mech["proposals"] if p["kind"] == "revolute" and far in p["parts"])
    payload = {"files": done["files"], "main": done["main"], "ground": "base plate"}
    out = ask("decide", {**payload, "answers": {one: {"state": "rejected"}}})
    found = again({**done, "files": out["files"]}, step(length=60))
    far_now = named(found, "lever", 0.09)
    assert state(found, named(found, "shaft", 0.09), far_now) == "rejected"
    out = ask("decide", {**payload, "answers": {}, "leave_out": [far]})
    found = again({**done, "files": out["files"]}, step(order=(1, 0)))
    levers = [n for n in design(found)["bodies"] if n.startswith("lever")]
    assert levers == [named(found, "lever")]


def test_the_command_line_updates_a_folder(done, tmp_path, capsys):
    from beachmark3d import loadcase

    first = tmp_path / "gripper.step"
    first.write_text(step())
    assert cli.main(["import", str(first), "-o", str(tmp_path / "out")]) == 0
    for name, text in done["files"].items():
        (tmp_path / "out" / name).write_text(text, encoding="utf-8")
    setup = tmp_path / "out" / "loadcase.toml"
    setup.write_text(loadcase.to_toml(done["loadcase"]), encoding="utf-8")
    first.write_text(step(hole=4.3))
    capsys.readouterr()
    assert cli.main(["import", str(first), "-o", str(tmp_path / "out"), "--update"]) == 0
    printed = capsys.readouterr().out
    assert "Moved or changed:" in printed and "Kept:" in printed
    data = tomllib.loads(setup.read_text(encoding="utf-8"))
    assert data["joint"][done["loadcase"]["drive"]["joint"]]["clearance"] == "0.6 mm"
    assert (tmp_path / "out" / "loadcase.toml.before").is_file()
    assert (tmp_path / "out" / "gripper.json.before").is_file()
    assert (
        cli.main(["run", str(tmp_path / "out" / "gripper.json"), str(setup), "--samples", "100"])
        == 0
    )
    assert cli.main(["import", str(first), "-o", str(tmp_path / "none"), "--update"]) == 2


def test_copies_keep_their_numbers_and_reasons_are_read_again(done):
    before = design(done)
    text = step(order=(1, 0), hole=4.3)
    found = again(done, text)
    after = design(found)
    for what in ("lever", "shaft"):
        for x in (0.02, 0.09):
            assert named(found, what, x) == named(done, what, x)
    assert set(after["bodies"]) == set(before["bodies"])
    reasons = [p["why"] for p in after["proposals"] if p["kind"] == "revolute"]
    assert reasons and all("0.60 mm" in why and "0.20 mm" not in why for why in reasons)


def test_springs_and_clutches_follow_the_new_names():
    case = {
        "spring": {"s": {"a": "old", "b": "world"}, "t": {"joint": "hinge"}},
        "clutch": {"c": {"a": "old", "b": "gone"}},
    }
    changes = []
    new = update._rename_setup(
        case, {"old": "new"}, {"hinge": "pivot"}, {"new"}, {"pivot"}, set(), changes
    )
    assert new["spring"] == {"s": {"a": "new", "b": "world"}, "t": {"joint": "pivot"}}
    assert new["clutch"] == {}
    assert [c["name"] for c in changes] == ["gone"]
