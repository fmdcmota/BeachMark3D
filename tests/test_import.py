"""An imported assembly from the STEP file to a test, and saved and opened again.

The reader is stood in for by parts made here; what reads STEP is tested on its own.
"""

import base64
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from mesh_parts import four_bar, gripper, plate

from beachmark3d import cli
from beachmark3d.cad import design
from beachmark3d.web import service


@pytest.fixture
def reader(monkeypatch):
    """Reading any STEP file gives the machine that was set."""

    def use(uses_parts):
        uses, parts = uses_parts
        tree = SimpleNamespace(
            name="machine", writer="SolidWorks 2025", uses=uses, faces={n: 6 for n in parts},
            notes=[],
        )  # fmt: skip
        outline = lambda text, tell=None: tree  # noqa: E731
        solids = lambda tree, leave_out=(), tell=None: {  # noqa: E731
            n: p for n, p in parts.items() if n not in leave_out
        }
        monkeypatch.setattr(design, "_reader", lambda: (outline, solids))

    return use


def ask(action, payload):
    result = json.loads(json.dumps(service.handle(action, payload), allow_nan=False))
    assert result["ok"], result
    return result


def refused(action, payload):
    result = service.handle(action, payload)
    assert not result["ok"], result
    return result["error"]


def imported(**more):
    return ask("import", {"name": "gripper.STEP", "text": "ISO-10303-21;", **more})


def decide(found, ground="base", answers=None):
    files = found["files"]
    main = next(n for n in files if n.endswith(".json"))
    if answers is None:
        mech = json.loads(files[main])
        answers = {p["id"]: {"state": "accepted"} for p in mech["proposals"] if p["kind"]}
    return ask("decide", {"files": files, "main": main, "ground": ground, "answers": answers})


def test_the_parts_are_listed_before_any_shape(reader):
    reader(four_bar())
    found = ask("import_list", {"name": "bars.stp", "text": "x"})
    assert found["writer"] == "SolidWorks 2025"
    assert {"name": "short pin", "count": 2, "faces": 6} in found["parts"]


def test_solidworks_files_are_said_to_be_unreadable():
    for name in ("a.sldasm", "a.SLDPRT"):
        assert "STEP AP214" in refused("import_list", {"name": name, "text": "x"})
        assert "STEP AP214" in refused("import", {"name": name, "text": "x"})


def test_an_import_has_no_joints_until_they_are_accepted(reader):
    reader(gripper())
    found = imported()
    assert found["main"] == "gripper.json"
    assert sorted(found["files"]) == [
        "gripper.json", "parts/base.mesh", "parts/lever.mesh", "parts/pin.mesh"
    ]  # fmt: skip
    mech = json.loads(found["files"]["gripper.json"])
    assert mech["joints"] == {} and [p["state"] for p in mech["proposals"]] == ["open", "open"]
    opened = ask("open", {"files": found["files"], "main": found["main"]})
    part = opened["design"]["bodies"][0]
    assert part["imported"] and part["shape"]["op"] == "mesh" and part["shape_complete"]
    assert not part["editable"]
    assert opened["design"]["proposals"][0]["at"][:2] == [0.02, 0.02]  # m, as in the file
    assert opened["design"]["imported"]["likely_ground"] in ("base", "pin", "lever")
    assert opened["design"]["joints"] == []


def test_leaving_a_part_out(reader):
    reader(gripper())
    found = imported(leave_out=["lever"])
    assert "parts/lever.mesh" not in found["files"]
    assert [p["name"] for p in found["parts"]] == ["base", "pin"]


def test_accepted_joints_are_made_outwards_from_what_stands_still(reader):
    reader(gripper())
    done = decide(imported())
    assert done["loose"] == []
    joints = json.loads(done["files"]["gripper.json"])["joints"]
    assert joints["base stands still"]["parent"] == "world"
    assert joints["pin on base"]["parent"] == "base"
    assert joints["lever on pin"] == joints["lever on pin"] | {"parent": "pin", "child": "lever"}
    # The other way round, from the lever.
    back = json.loads(decide(imported(), "lever")["files"]["gripper.json"])["joints"]
    assert back["lever on pin"]["parent"] == "lever" and back["pin on base"]["child"] == "base"


def test_a_kind_must_be_chosen_and_a_change_is_marked(reader):
    reader(gripper(8.1, 8.1))
    found = imported()
    main = found["main"]
    payload = {"files": found["files"], "main": main, "ground": "base"}
    done = ask("decide", {**payload, "answers": {"p1": {"state": "accepted", "holder": "lever"}}})
    mech = json.loads(done["files"][main])
    held, turns = mech["proposals"]
    assert held["parts"] == ["lever", "pin"] and held["state"] == "changed"
    assert turns["parts"] == ["pin", "base"] and turns["state"] == "open"
    assert done["loose"] == ["pin", "lever"]
    again = ask("decide", {"files": done["files"], "main": main, "ground": "base",
                           "answers": {"p2": {"state": "accepted", "kind": "fixed"}}})  # fmt: skip
    assert again["loose"] == []
    assert json.loads(again["files"][main])["proposals"][1]["state"] == "changed"
    assert "no proposed joint" in refused(
        "decide", {**payload, "answers": {"p9": {"state": "open"}}}
    )
    assert "no part" in refused("decide", {**payload, "ground": "nut", "answers": {}})


def setup(found, **more):
    opened = ask("open", {"files": found["files"], "main": "bars.json"})
    drive = {"joint": "crank on pin p", "speed": "20 rpm", "motor_torque": "1 N*m"}
    case = {
        "drive": drive,
        "duty": {"life": "10 h"},
        "no_external_load": True,
        "part": {n: {"material": "PLA"} for n in ("frame", "crank", "coupler", "rocker")},
        **more,
    }
    return opened, case


@pytest.fixture
def bars(reader):
    reader(four_bar())
    return decide(ask("import", {"name": "bars.step", "text": "x"}), "frame")


def test_a_four_bar_turns_runs_and_opens_again(bars, tmp_path):
    main = "bars.json"
    assert bars["loose"] == []
    mech = json.loads(bars["files"][main])
    assert sum(j["closure"] for j in mech["joints"].values()) >= 1
    opened, case = setup(bars)
    drive = {"joint": "crank on pin p", "speed": "20 rpm"}
    moved = ask("move", {"files": bars["files"], "main": main, "drive": drive, "loadcase": {}})
    rocker = moved["motion"]["bodies"]["rocker"]["quat"]
    assert len({tuple(q) for q in rocker}) > 10
    ran = ask("run", {"files": bars["files"], "main": main, "loadcase": case, "samples": 100})
    assert ran["report"]["works"]["state"]
    assert "not confirmed" not in json.dumps(ran["report"])
    packed = ask("design_zip", {"files": bars["files"]})["data"]
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(packed))) as archive:
        archive.extractall(tmp_path)
        unpacked = ask("unpack", {"name": "bars.zip", "data": packed})["files"]
    assert unpacked == bars["files"]
    files, name = service.folder_files(tmp_path / main)
    assert name == main and files == bars["files"]
    again = ask("open", {"files": files, "main": name})
    assert again["design"] == opened["design"]


def test_a_part_that_nothing_holds_stops_the_test(reader):
    reader(four_bar())
    found = ask("import", {"name": "bars.step", "text": "x"})
    mech = json.loads(found["files"]["bars.json"])
    most = {p["id"]: {"state": "accepted"} for p in mech["proposals"] if "pin c" not in p["parts"]}
    done = decide(found, "frame", most)
    assert done["loose"] == ["pin c"]
    _, case = setup(done)
    why = refused("run", {"files": done["files"], "main": "bars.json", "loadcase": case})
    assert "nothing holds: pin c" in why


@pytest.mark.parametrize("torque", ["1 N*m", "0.0005 N*m"])
def test_with_a_joint_undecided_it_cannot_be_said_whether_it_works(bars, torque):
    """Without the joint nothing drives the output, which is no fault of the machine."""
    mech = json.loads(bars["files"]["bars.json"])
    one = next(p for p in mech["proposals"] if p["parts"] == ["pin b", "crank"])
    done = decide(bars, "frame", {one["id"]: {"state": "open"}})
    assert done["loose"] == []
    joints = json.loads(done["files"]["bars.json"])["joints"]
    output = next(j for j in joints if "pin q" in j and "frame" in j)
    pins = {n: {"material": "stainless 304"} for n in ("pin p", "pin q", "pin b", "pin c")}
    _, case = setup(done, output={"joint": output})
    case["part"] |= pins
    case["drive"] = case["drive"] | {"motor_torque": torque}
    ran = ask("run", {"files": done["files"], "main": "bars.json", "loadcase": case,
                      "samples": 100})  # fmt: skip
    works = ran["report"]["works"]
    assert works["state"] == "unknown"
    assert works["verdict"].startswith(
        "Can't say whether it works: 1 joint is undecided, so the test is without it: "
        "crank on pin b (turning). Without it, nothing drives"
    )
    assert works["change"] == "To find out, accept or refuse it in the app."
    assert works["not_assessed"][0]["needs"] == [f"proposal.{one['id']}"]
    assert "accept or refuse in the app" in ran["html"].lower()


def test_sizes_are_not_changed_here(reader):
    reader(gripper())
    found = imported()
    why = refused(
        "open",
        {"files": found["files"], "main": found["main"], "params": {"lever": {"width": "5 mm"}}},
    )
    assert "changed in SolidWorks" in why


def test_an_unread_face_means_no_weight(reader, tmp_path):
    uses, parts = gripper()
    parts["lever"].gaps = [
        ("2 faces (offset surface)", "closed with flat covers, so it is not weighed")
    ]
    reader((uses, parts))
    found = imported()
    assert found["parts"][2]["gaps"][0]["what"] == "2 faces (offset surface)"
    opened = ask("open", {"files": found["files"], "main": found["main"]})
    lever = opened["design"]["bodies"][2]
    assert not lever["shape_complete"] and lever["shape_gaps"]
    for name, text in found["files"].items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    from beachmark3d.api import read_design

    weighed = design.weigh(read_design(tmp_path / found["main"]), tmp_path)
    assert set(weighed) == {"base", "pin"}


def test_a_missing_mesh_file_is_said(reader):
    reader(gripper())
    files = imported()["files"]
    del files["parts/lever.mesh"]
    opened = ask("open", {"files": files, "main": "gripper.json"})
    assert opened["design"]["missing"][0]["file"] == "parts/lever.mesh"


def test_names_that_are_awkward_as_files(reader):
    block = plate("CON", 10, 10, 2, [0])
    other = plate('a/b: "c"', 10, 10, 2, [0])
    from mesh_parts import machine

    reader(machine(("world", block, (0, 0, 0)), ('a/b: "c"', other, (0, 0, 2))))
    found = imported()
    assert len(found["files"]) == 3
    ask("open", {"files": found["files"], "main": found["main"]})


def test_the_command_line_imports_lists_and_refuses_to_run(reader, tmp_path, capsys):
    reader(four_bar())
    step = tmp_path / "bars.STEP"
    step.write_text("x")
    assert cli.main(["show", str(step)]) == 0
    assert "Proposed joints: 8, 8 not confirmed" in capsys.readouterr().out
    assert cli.main(["import", str(step), "-o", str(tmp_path / "out")]) == 0
    assert cli.main(["show", str(tmp_path / "out" / "bars.json")]) == 0
    assert "[ask]" in capsys.readouterr().out
    assert cli.main(["init", str(tmp_path / "out" / "bars.json")]) == 0
    case = tmp_path / "case.toml"
    case.write_text('no_external_load = true\n[drive]\njoint = "x"\n')
    assert cli.main(["run", str(tmp_path / "out" / "bars.json"), str(case)]) == 2
    assert cli.main(["import", str(tmp_path / "bars.sldasm")]) == 2
    assert "STEP AP214" in capsys.readouterr().err


def test_a_joint_drawn_by_hand_and_a_part_left_out(reader):
    reader(gripper())
    found = imported()
    payload = {"files": found["files"], "main": "gripper.json", "ground": "base"}
    # As the page's "Use this joint" sends it.
    mine = {"state": "changed", "kind": "revolute", "holder": "base", "parts": ["base", "lever"],
            "at": [0.02, 0.02, 0.01], "axis": [0, 0, 1]}  # fmt: skip
    done = ask("decide", {**payload, "answers": {"u1": mine}, "leave_out": ["pin"]})
    mech = json.loads(done["files"]["gripper.json"])
    assert done["loose"] == [] and "parts/pin.mesh" not in done["files"]
    assert mech["imported"]["left_out"] == ["pin"]
    assert [p["id"] for p in mech["proposals"]] == ["u1"]
    assert mech["joints"]["lever on base"]["kind"] == "revolute"
    ask("open", {"files": done["files"], "main": "gripper.json"})
    bad = {**mine, "parts": ["base", "base"]}
    assert "two different" in refused("decide", {**payload, "answers": {"u1": bad}})


def test_copies_are_counted_as_every_assembly_here_counts_them(reader):
    from mesh_parts import slide

    reader(slide())
    mech = json.loads(imported()["files"]["gripper.json"])
    # The reader's rod[1] and rod[2] are shown as "rod 1" and "rod 2".
    assert {"rod[0]", "rod[1]"} <= set(mech["bodies"])
