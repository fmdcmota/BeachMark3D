"""The service behind the app, on the shipped samples."""

import base64
import io
import json
import math
import time
import tomllib
import zipfile
from pathlib import Path

import pytest

from beachmark3d.library import Library
from beachmark3d.model import Body, Joint, Mechanism
from beachmark3d.web import service
from beachmark3d.web.edits import edits

ROOT = Path(__file__).parent.parent
SAMPLES = (
    "skateboard",
    "automatic_gearbox",
    "walking_leg",
    "planetary_gearbox",
    "scissor_lift",
    "slider_crank",
    "hinged_lid",
    "geared_winch",
)


def strict(result: dict) -> dict:
    """The result as it would arrive: no NaN and no Infinity."""
    return json.loads(json.dumps(result, allow_nan=False))


def ask(action: str, payload: dict) -> dict:
    result = strict(service.handle(action, payload))
    assert result["ok"], result
    return result


def shipped(name: str) -> dict:
    return next(s for s in ask("samples", {})["samples"] if s["id"] == name)


@pytest.fixture(scope="module")
def sample() -> dict:
    return shipped("slider_crank")


def payload(sample: dict, **more) -> dict:
    return {"files": sample["files"], "main": sample["main"], **more}


@pytest.fixture(scope="module")
def opened(sample):
    return ask("open", payload(sample))


@pytest.fixture(scope="module")
def ran(sample):
    return ask("run", payload(sample, loadcase=sample["loadcase"], samples=100))


def ram_x(throw: float, degrees: float, rod: float = 60) -> float:
    """Crank and rod in line with the slide: x = r cos a + sqrt(L^2 - r^2 sin^2 a)."""
    a = math.radians(degrees)
    return throw * math.cos(a) + math.sqrt(rod**2 - (throw * math.sin(a)) ** 2)


def assert_ram(motion: dict, throw: float) -> None:
    # Steps are midpoints of equal times, and the crank turns steadily.
    steps = len(motion["times"])
    for k in range(0, steps, 7):
        x = motion["bodies"]["ram"]["pos"][k]
        assert x == pytest.approx([ram_x(throw, (k + 0.5) * 360 / steps), 0, 0], abs=1e-3)


def test_samples(sample):
    samples = ask("samples", {})["samples"]
    assert [s["id"] for s in samples] == list(SAMPLES)
    for s in samples:
        assert set(s) == {"id", "title", "blurb", "files", "main", "loadcase"}
        assert s["main"] in s["files"] and s["loadcase"]["duty"]["life"]


@pytest.mark.parametrize("name", SAMPLES)
def test_packaged_samples_match_the_examples(name):
    def texts(folder):
        return {
            p.name: p.read_text(encoding="utf-8") for p in folder.iterdir() if p.name != "README.md"
        }

    assert texts(service.SAMPLES / name) == texts(ROOT / "examples" / name)


# Too big to be tested here every time.
_BIG = ("automatic_gearbox", "skateboard")


def test_the_gearbox_changes_gear():
    chosen = shipped("automatic_gearbox")
    for gear, ratio in (
        ("first", 5.4 / 2.2),
        ("second", 3.2 / 2.2),
        ("third", 1),
        ("reverse", 2.2),
    ):
        case = chosen["loadcase"]
        case = case | {"drive": case["drive"] | {"gear": gear}}
        drive = {"joint": "input_bearing", "speed": "20 rpm"}
        asked = {"files": chosen["files"], "main": chosen["main"], "loadcase": case, "drive": drive}
        bodies = ask("move", asked)["motion"]["bodies"]
        turned = {}
        for name in ("input", "output"):
            first, second = bodies[name]["quat"][:2]
            dot = abs(sum(a * b for a, b in zip(first, second, strict=True)))
            turned[name] = math.acos(min(dot, 1))
        assert turned["input"] / turned["output"] == pytest.approx(ratio, rel=1e-3)
    assert (service.SAMPLES.parent / "static" / "samples" / "automatic_gearbox.webp").is_file()


def test_the_skateboard_has_its_jobs_and_materials():
    chosen = shipped("skateboard")
    cases = chosen["loadcase"]["case"]
    assert len(cases) == 10
    assert sum(c["share"] for c in cases.values()) == pytest.approx(1)
    steel = Library.load().get("4140")
    assert steel.name == "4140 steel"
    assert (service.SAMPLES.parent / "static" / "samples" / "skateboard.webp").is_file()


@pytest.mark.parametrize("name", [n for n in SAMPLES if n not in _BIG])
def test_every_sample_can_be_tested(name):
    chosen = shipped(name)
    got = ask("run", payload(chosen, loadcase=chosen["loadcase"], samples=100))
    assert got["motion"]["bodies"] and got["report"]["verdict"]
    assert (service.SAMPLES.parent / "static" / "samples" / f"{name}.webp").is_file()


def test_open(sample, opened):
    assert set(opened) == {
        "ok", "design", "draft", "draft_notes", "asks", "schema", "problems"
    }  # fmt: skip
    design = opened["design"]
    assert design["name"] == "Slider crank press" and design["mains"] == ["main.asm.txt"]
    assert [b["name"] for b in design["bodies"]] == ["base", "crank", "rod", "ram"]
    rod = design["bodies"][2]
    assert rod["mass_g"] == 7.3 and rod["com"] == [30, 0, 0] and rod["editable"]
    assert rod["params"][0] == {
        "name": "span", "label": "Between pin centres", "value": 60, "unit": "mm",
        "low": 40, "high": 90,
    }  # fmt: skip
    assert {"name", "pos", "quat"} == set(rod["frames"][0])
    joints = {j["name"]: j for j in design["joints"]}
    # The crank pin is one throw along x from the shaft as designed.
    assert joints["crank_pin"]["pos"] == pytest.approx([15, 0, 0])
    assert joints["crank_pin"]["measured"] == {"d": 5, "length": 8}
    assert opened["draft"] == sample["loadcase"] and opened["problems"] == []
    assert_ram(design["motion"], 15)


def test_tooth_sizes_of_gears():
    winch = shipped("geared_winch")
    bodies = {b["name"]: b for b in ask("open", payload(winch))["design"]["bodies"]}
    # A 15 tooth pinion driving a 45 tooth wheel, both module 2.
    assert bodies["pinion"]["gear"]["teeth"] == 15 and bodies["wheel"]["gear"]["teeth"] == 45
    assert bodies["pinion"]["gear"]["module"] == 2
    assert bodies["pinion"]["gear"]["pressure_angle"] == 20
    assert bodies["drum"]["gear"] is None


def test_motion_shapes(ran):
    motion = ran["motion"]
    assert set(motion) == {"times", "period", "turns", "bodies", "joints", "drive"}
    assert motion["period"] == 1 and motion["turns"] == 1 and len(motion["times"]) == 72
    crank = motion["joints"]["main_bearing"]
    # 60 rpm is 360 deg/s, and the angle keeps counting past 180.
    assert crank["value"][-1] == pytest.approx(357.5) and crank["rate"][0] == pytest.approx(360)
    assert motion["drive"] == {"joint": "main_bearing", "value": crank["value"], "unit": "deg"}
    quats = motion["bodies"]["crank"]["quat"]
    for a, b in zip(quats, quats[1:], strict=False):
        assert sum(x * y for x, y in zip(a, b, strict=True)) > 0.9
    assert_ram(motion, 15)


def test_the_pin_pushes_against_the_press(ran):
    loads = ran["loads"]
    assert loads["unit"] == "N*m" and loads["available"] == pytest.approx(2.648, abs=1e-3)
    assert len(loads["effort"]) == 72
    on_ram = [a for a in loads["applied"] if a["body"] == "ram"]
    press = next(a for a in on_ram if a["name"] == "press force")
    pin = loads["joints"]["wrist_pin"]["force"]
    rail = loads["joints"]["rail"]["force"]
    for t in range(72):
        # 30 N, eased off a little where the ram is nearly stopped and about to turn back.
        assert 29 < abs(press["force"][t][0]) < 30.001
        assert pin[t][0] * press["force"][t][0] < 0
        # Everything on the ram adds to nothing, its weight and inertia included.
        total = [pin[t][i] + rail[t][i] + sum(a["force"][t][i] for a in on_ram) for i in range(3)]
        assert total == pytest.approx([0, 0, 0], abs=2e-3)


def test_run_report_and_places(sample, ran):
    assert set(ran) == {"ok", "report", "edits", "motion", "loads", "places", "html", "page"}
    assert ran["report"]["design"] == "Slider crank press"
    assert set(ran["places"]) == {m["mode"] for m in ran["report"]["modes"]}
    stall = ran["places"]["drive.stall"]
    assert stall["kind"] == "drive" and stall["name"] == "main_bearing" and stall["at"] == [0, 0, 0]
    wear = ran["places"]["crank_pin.bush_wear"]
    a = math.radians(2.5)  # the first step
    assert wear["at"] == pytest.approx([15 * math.cos(a), 15 * math.sin(a), 0], abs=1e-3)


def test_measured_mass_fills_only_what_the_design_lacks(sample):
    cube = {
        "volume_mm3": 1000,
        "com": [7.5, 0, 0],
        "inertia_mm5": [1e5, 0, 0, 0, 1e5, 0, 0, 0, 1e5],
    }
    got = ask(
        "run",
        payload(
            sample, loadcase=sample["loadcase"], samples=100, masses={"crank": cube, "rod": cube}
        ),
    )
    inputs = {i["key"]: i for i in got["report"]["inputs"]}
    # 1000 mm3 of PLA at 1240 kg/m3 is 1.24 g; the rod keeps its stated 7.3 g.
    assert inputs["crank.mass"]["value"] == pytest.approx(1.24, rel=0.02)
    assert inputs["crank.mass"]["origin"] == "geometry"
    assert inputs["rod.mass"]["value"] == 7.3


def test_a_parameter_change_moves_the_ram(sample):
    changed = payload(sample, params={"crank": {"throw": "19 mm"}})
    got = ask("open", changed)
    crank = got["design"]["bodies"][1]["params"][0]
    assert crank["value"] == 19
    assert_ram(got["design"]["motion"], 19)
    moved = ask("move", changed | {"drive": {"joint": "main_bearing", "speed": "30 rpm"}})
    assert moved["motion"]["period"] == 2
    assert_ram(moved["motion"], 19)


@pytest.mark.parametrize(
    ("params", "said"),
    [
        ({"crank": {"thro": "19 mm"}}, "no parameter called 'thro'"),
        ({"krank": {"throw": "19 mm"}}, "uses nothing called 'krank'"),
        ({"crank": {"throw": "19"}}, "give a length"),
        ({"crank": {"throw": "19 furlong"}}, "unknown unit"),
    ],
)
def test_bad_parameter_changes(sample, params, said):
    got = service.handle("open", payload(sample, params=params))
    assert not got["ok"] and said in got["error"] and "beachmark-" not in got["error"]


def test_sweep_move(sample):
    drive = {"joint": "main_bearing", "sweep": ["0 deg", "90 deg"], "stroke_time": "1 s"}
    motion = ask("move", payload(sample, drive=drive))["motion"]
    assert motion["period"] == 2 and motion["drive"]["unit"] == "deg"
    # Out and back with a cosine: angle = 45 - 45 cos(2 pi t / 2).
    for k, t in enumerate(motion["times"]):
        angle = 45 - 45 * math.cos(math.pi * t)
        assert motion["drive"]["value"][k] == pytest.approx(angle, abs=1e-3)
        assert motion["bodies"]["ram"]["pos"][k][0] == pytest.approx(ram_x(15, angle), abs=1e-3)


def test_move_past_what_the_linkage_allows(sample):
    drive = {"joint": "rail", "sweep": ["50 mm", "90 mm"], "stroke_time": "1 s"}
    got = service.handle("move", payload(sample, drive=drive))
    # The ram starts at the far end of its stroke and cannot drive the crank from there.
    assert not got["ok"] and "cannot move past 75 mm" in got["error"]


def test_the_load_case_file_that_is_given_is_the_draft(sample):
    files = {k: v for k, v in sample["files"].items() if k != "loadcase.toml"}
    main = sample["main"]
    text = sample["files"]["loadcase.toml"]
    one = ask("open", {"files": files | {"press.toml": text}, "main": main})
    assert one["draft"] == tomllib.loads(text) and one["problems"] == []
    named = files | {"old.toml": "x = 1", "my-loadcase.toml": text}
    assert ask("open", {"files": named})["draft"] == tomllib.loads(text)
    unclear = ask("open", {"files": files | {"a.toml": text, "b.toml": text}})
    assert "several .toml files (a.toml, b.toml)" in unclear["problems"][0]
    broken = ask("open", {"files": files | {"loadcase.toml": "[drive"}})
    assert "loadcase.toml was not used" in broken["problems"][0] and broken["design"]["bodies"]


def test_toml_action(sample):
    text = ask("toml", {"loadcase": sample["loadcase"]})["text"]
    assert tomllib.loads(text) == sample["loadcase"]


def test_the_report_page_is_of_the_run_it_comes_with(sample):
    name = "Slider crank <press> & co"
    files = dict(sample["files"])
    files["main.asm.txt"] = files["main.asm.txt"].replace("Slider crank press", name)
    asked = {"files": files, "main": sample["main"], "loadcase": sample["loadcase"]}
    got = ask("run", asked | {"samples": 150})
    page = got["html"]
    assert page.lstrip().lower().startswith("<!doctype html")
    assert got["report"]["design"] == name
    assert "&lt;press&gt; &amp; co" in page and "<press>" not in page
    assert got["report"]["samples"] == 150 and "150" in page and len(page) < 500_000


@pytest.mark.parametrize(
    ("part", "param", "value"),
    [("crank", "cheek", "-5 mm"), ("crank", "cheek", "0 mm"), ("rod", "width", "0 mm")],
)
def test_sizes_at_or_below_zero_are_refused(sample, part, param, value):
    for action in ("open", "run"):
        got = service.handle(
            action, payload(sample, params={part: {param: value}}, loadcase=sample["loadcase"])
        )
        assert not got["ok"] and "must be above zero" in got["error"]
        assert got["field"] == {"part": part, "param": param}


def test_load_case_problems_are_listed(sample):
    bad = {"duty": {"life": "5"}, "drive": {"joint": "nope", "speed": "60 rpm"}}
    got = service.handle("run", payload(sample, loadcase=bad))
    assert not got["ok"] and got["error"].endswith("in the load case")
    assert any("unknown drive joint 'nope'" in p for p in got["problems"])


def zipped(files: dict) -> str:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return base64.b64encode(out.getvalue()).decode()


def test_unpack(sample):
    files = {f"press/{k}": v for k, v in sample["files"].items()}
    data = zipped(files | {"press/photo.png": "x", "__MACOSX/a.part": "x"})
    got = ask("unpack", {"name": "press.zip", "data": data})["files"]
    assert got == files
    assert ask("open", {"files": got})["design"]["main"] == "press/main.asm.txt"


@pytest.mark.parametrize(
    ("action", "given", "said"),
    [
        ("unpack", {"data": zipped({"../evil.part": "x"})}, "cannot be used"),
        ("unpack", {"data": "not base64!"}, "not a zip file"),
        ("open", {"files": {"/etc/x.asm": "x"}}, "cannot be used"),
        ("open", {"files": {"C:\\x.asm": "x"}}, "cannot be used"),
        ("open", {"files": {"a/../../x.asm": "x"}}, "cannot be used"),
        ("open", {"files": {"a.part": "x"}}, "none of the files is an assembly"),
        ("open", {"files": {"a.asm": "rubbish"}}, "a.asm:1"),
        ("open", {"files": {}}, "no files"),
        ("run", {"files": {"a.asm": "x"}}, "no load case"),
        ("dance", {}, "no action"),
    ],
)
def test_bad_requests(action, given, said):
    got = service.handle(action, given)
    assert not got["ok"] and said in got["error"] and isinstance(got["problems"], list)


def test_an_unexpected_failure_is_a_sentence(monkeypatch, capsys):
    monkeypatch.setitem(service._ACTIONS, "samples", lambda payload: 1 / 0)
    got = service.handle("samples", {})
    assert not got["ok"] and got["error"].startswith("Something went wrong inside BeachMark3D")
    assert got["crash"]["lines"][-1].startswith("ZeroDivisionError")
    assert "Traceback" not in got["error"] and "Traceback" in capsys.readouterr().err


def test_speed(sample):
    """The best of a few, in processor time, with room for a busy machine."""
    drive = {"drive": sample["loadcase"]["drive"], "loadcase": sample["loadcase"]}
    for action, extra, most in (("open", {}, 1.5), ("move", drive, 1.2)):
        took = []
        for _ in range(3):
            start = time.process_time()
            ask(action, payload(sample, **extra))
            took.append(time.process_time() - start)
        assert min(took) < most


def test_a_change_says_where_it_belongs():
    winch = shipped("geared_winch")
    heavy = json.loads(json.dumps(winch["loadcase"]))
    heavy["load"][0]["force"], heavy["load"][1]["moment"] = "120 N", "1.8 N*m"
    result = ask("run", payload(winch, loadcase=heavy, samples=100))
    found = list(zip(result["report"]["changes"], result["edits"], strict=True))
    wider = next(e for c, e in found if c["parameter"] == "reduction.face_width")
    # The load case takes the width from the pinion, and the wheel has to be as wide.
    assert [(e["part"], e["param"]) for e in wider["edits"]] == [
        ("pinion", "face"),
        ("wheel", "face"),
    ]
    torque = next(e for c, e in found if c["parameter"] == "drive.motor_torque")
    assert torque["edits"][0]["path"] == ["drive", "motor_torque"]
    # Advice without a size, such as grease, cannot be put in by itself.
    assert all("edits" not in e for c, e in found if c["to"] is None)


def test_a_change_that_cannot_be_made_here_says_so():
    mech = Mechanism("nested")
    mech.bodies["press.rod"] = Body("press.rod")
    mech.members["press.rod"] = object()
    change = {"parameter": "press.rod.thick", "to": 6, "unit": "mm"}
    given = {"part": {"press.rod": {"thick": "=press.rod.thick"}}}
    assert "file of press.rod" in edits(change, given, mech)["manual"]
    given["part"]["press.rod"]["thick"] = "4 mm"
    place = {"path": ["part", "press.rod", "thick"], "value": "6 mm"}
    assert edits(change, given, mech) == {"edits": [place]}


def test_a_change_that_moves_other_parts_is_left_to_the_files():
    mech = Mechanism("vice")
    mech.gears["reduction"] = object()
    change = {"parameter": "reduction.module", "to": 2.5, "unit": "mm"}
    given = {"gear": {"reduction": {"module": "2 mm"}}}
    assert "shafts moved" in edits(change, given, mech)["manual"]
    mech.interfaces["nut"] = object()
    mech.joints["nut"] = Joint("nut", "cylindrical", "frame", "jaw", lead=0.001)
    change = {"parameter": "nut.lead", "to": 4, "unit": "mm"}
    given = {"joint": {"nut": {"lead": "8 mm"}}}
    assert "travel" in edits(change, given, mech)["manual"]
    mech.joints["nut"].lead = None
    assert edits(change, given, mech)["edits"][0]["value"] == "4 mm"


def test_a_file_that_is_missing_is_named_with_what_it_would_answer():
    files, main = service.folder_files(service.SAMPLES / "slider_crank" / "main.asm.txt")
    del files["rod.part.txt"]
    got = ask("open", {"files": files, "main": main})
    assert got["design"]["missing"] == [
        {"file": "rod.part.txt", "parts": ["rod"], "joints": ["crank_pin", "wrist_pin"]}
    ]


@pytest.mark.parametrize(
    "name, file, part",
    [("hinged_lid", "box", "box"), ("hinged_lid", "lid", "lid"), ("geared_winch", "frame", "base")],
)
def test_a_design_that_lacks_a_part_is_never_said_to_work(name, file, part):
    sample = shipped(name)
    files = {n: t for n, t in sample["files"].items() if n != f"{file}.part.txt"}
    loadcase = {k: sample["loadcase"][k] for k in ("drive", "duty")}
    loadcase["no_external_load"] = True
    lacking = {"files": files, "main": sample["main"], "loadcase": loadcase, "samples": 100}
    report = ask("run", lacking)["report"]
    works = report["works"]
    assert works["state"] == "unknown"
    assert works["verdict"].startswith(f"Can't say whether it works: {file}.part.txt is missing")
    gap = next(g for g in works["not_assessed"] if g["title"] == "a missing part")
    assert part in gap["names"]
    held = set(gap["names"])
    assert not [r for r in report["ranking"] if {r["where"], r["part"]} & held]


def test_a_mechanism_is_shown_moving_before_any_speed_is_typed(sample):
    name = next(n for n in sample["files"] if n.endswith(".toml"))
    text = sample["files"][name]
    bare = "\n".join(line for line in text.splitlines() if not line.startswith("speed"))
    assert bare != text
    files = sample["files"] | {name: bare}
    got = ask("open", payload(sample, files=files))
    motion = got["design"]["motion"]
    assert motion["looking"] and motion["period"] == 4  # one turn at 15 rpm
    assert "speed" not in got["draft"]["drive"]
    at_30 = ask("move", payload(sample, drive={"joint": "main_bearing", "speed": "30 rpm"}))
    for body, track in at_30["motion"]["bodies"].items():
        for key in ("pos", "quat"):
            for ours, theirs in zip(motion["bodies"][body][key], track[key], strict=True):
                assert ours == pytest.approx(theirs, abs=1e-6)
    refused = service.handle("run", payload(sample, files=files, loadcase=got["draft"]))
    assert not refused["ok"] and "speed" in json.dumps(refused)
