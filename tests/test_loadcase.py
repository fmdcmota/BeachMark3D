import re
import tomllib
from pathlib import Path

import numpy as np
import pytest
from fakes import exact

from beachmark3d import jsonio, loadcase
from beachmark3d.api import read_design
from beachmark3d.loadcase import (
    CONTACT_SIZES,
    GEAR_SIZES,
    INTERFACES,
    MEMBERS,
    LoadCaseError,
    apply,
    template,
)
from beachmark3d.model import Body, Frame, Joint, Mechanism, Origin, Value

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "examples" / "slider_crank" / "loadcase.toml"


def mm(x):
    return Value(x / 1000, "mm", Origin.DESIGN, "part file")


def slider_crank() -> Mechanism:
    bodies = {
        "base": Body("base", "PLA"),
        "crank": Body("crank", "PLA", params={"shaft_d": mm(8), "pin_d": mm(5)}),
        "rod": Body("rod", "PLA", params={"width": mm(10), "thick": mm(8)}),
        "ram": Body(
            "ram",
            "PLA",
            params={"width": mm(16), "length": mm(30)},
            frames={"face": Frame(np.array([0.025, 0, 0]))},
        ),
    }
    joints = {
        "main_bearing": Joint("main_bearing", "revolute", "base", "crank"),
        "crank_pin": Joint("crank_pin", "revolute", "crank", "rod"),
        "rail": Joint("rail", "prismatic", "base", "ram"),
        "wrist_pin": Joint("wrist_pin", "revolute", "rod", "ram", closure=True),
    }
    return Mechanism("press", bodies, joints)


def write(tmp_path, text):
    path = tmp_path / "loadcase.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example():
    mech = apply(slider_crank(), EXAMPLE)
    assert mech.drive.speed == pytest.approx(2 * np.pi)  # 60 rpm
    torque = 27 * 0.0980665  # kg·cm
    assert mech.drive.effort.nominal == pytest.approx(torque)
    assert (mech.drive.effort.low, mech.drive.effort.high) == pytest.approx(
        (0.9 * torque, 1.1 * torque)
    )
    assert mech.duty.life.nominal == 200 * 3600
    assert mech.duty.ambient.origin == Origin.DEFAULT
    assert mech.duty.ambient.nominal == pytest.approx(298.15)
    (load,) = mech.loads
    assert (load.body, load.direction, load.size.nominal) == ("ram", "against_motion", 30)
    assert (load.size.low, load.size.high) == pytest.approx((24, 36))
    assert load.size.origin == Origin.USER and load.size.note.startswith("spread assumed")
    assert load.point == pytest.approx([0.025, 0, 0])
    d = mech.interfaces["main_bearing"].dims["d"]
    assert (d.nominal, d.origin, d.source) == (0.008, Origin.DESIGN, "part file")
    assert mech.interfaces["rail"].materials == {"runner": "PLA", "rail": "hardened steel"}
    assert mech.interfaces["crank_pin"].options == {"support": "double", "pin_fixed_to": "parent"}
    rod = mech.members["rod"]
    assert (rod.start, rod.end, rod.dims["thickness"].nominal) == ("crank_pin", "wrist_pin", 0.008)
    assert mech.bodies["rod"].build_dir == pytest.approx([0, 0, 1])


def test_all_mistakes_are_reported_together(tmp_path):
    text = EXAMPLE.read_text()
    text = text.replace('speed = "60 rpm"', 'sped = "60 rpm"')
    text = text.replace('life = "200 h"', 'life = "200"')
    text = text.replace('body = "ram"', 'body = "rma"')
    text = text.replace('runner = "PLA"', 'bush = "PLA"')
    mech = slider_crank()
    with pytest.raises(LoadCaseError) as caught:
        apply(mech, write(tmp_path, text))
    said = str(caught.value)
    assert "[drive]: unknown key 'sped'. Did you mean 'speed'?" in said
    assert "[duty].life: '200' needs a unit" in said
    assert "Did you mean 'ram'?" in said
    assert "[joint.rail]: unknown key 'bush'" in said
    assert mech.drive is None and not mech.interfaces


def test_spread_and_param_reference(tmp_path):
    text = EXAMPLE.read_text()
    text = text.replace('"30 N"', '"30 N +/- 3 N"')
    text = text.replace(
        'wear_limit = "0.3 mm"',
        'wear_limit = { value = "0.3 mm", low = "0.2 mm", high = "0.5 mm" }\n'
        'clearance = "0.2 mm +/- 0.1 mm"',
        1,
    )
    wrong = text.replace('d = "=crank.pin_d"', 'd = "=crank.pin_dd"', 1)
    with pytest.raises(LoadCaseError, match=r"crank_pin\]\.d: unknown parameter.*'pin_d'"):
        apply(slider_crank(), write(tmp_path, wrong))
    mech = apply(slider_crank(), write(tmp_path, text))
    size = mech.loads[0].size
    assert (size.low, size.high, size.note) == (27, 33, "")
    dims = mech.interfaces["main_bearing"].dims
    assert (dims["wear_limit"].low, dims["wear_limit"].high) == pytest.approx((2e-4, 5e-4))
    assert (dims["clearance"].low, dims["clearance"].high) == pytest.approx((1e-4, 3e-4))


def test_gear_bearing_and_no_load(tmp_path):
    mech = slider_crank()
    mech.bodies["crank"].params["gear.teeth"] = Value(20, "", Origin.DESIGN, "part file")
    mech.bodies["crank"].params["gear.module"] = mm(1)
    text = """
    gravity = false
    [drive]
    joint = "rail"
    sweep = ["0 mm", "20 mm"]
    stroke_time = "1 s"
    motor_force = "10 N"
    [duty]
    life = "1 h"
    ambient = "30 degC +/- 5 degC"
    [gear.mesh]
    joint_a = "main_bearing"
    joint_b = "crank_pin"
    [joint.crank_pin]
    type = "rolling_bearing"
    element = "roller"
    C = "2 kN"
    """
    with pytest.raises(LoadCaseError, match="no_external_load"):
        apply(mech, write(tmp_path, text))
    apply(mech, write(tmp_path, "no_external_load = true\n" + text))
    assert (mech.drive.mode, mech.drive.stop, mech.drive.stroke_time) == ("sweep", 0.02, 1)
    assert (mech.duty.ambient.low, mech.duty.ambient.high) == pytest.approx((298.15, 308.15))
    assert mech.gears["mesh"].dims["teeth_a"].origin == Origin.DESIGN
    assert mech.gears["mesh"].dims["module"].nominal == 0.001
    assert mech.interfaces["crank_pin"].options == {"type": "roller"}
    assert not mech.gravity.any()


def test_template(tmp_path):
    mech = slider_crank()
    mech.fits = [("pressed", "crank", "base")]
    mech.bodies["crank"].params["pin_d"] = exact(0.005, "mm")
    text = template(mech)
    tomllib.loads(text)
    for name in mech.joints:
        assert f"[joint.{name}]" in text
    assert '# joint = "main_bearing"' in text and '# bush = "PLA"' in text
    assert "pressed, crank and base" in text
    with pytest.raises(LoadCaseError) as caught:
        apply(mech, write(tmp_path, text))
    said = str(caught.value)
    for missing in ("joint is missing", "speed", "life is missing", "no load given"):
        assert missing in said
    assert "type is" not in said  # an open type leaves the joint unassessed


def test_every_name_the_checks_read_is_accepted():
    def names(*specs, key="sizes"):
        return {name for spec in specs for name in spec[key]}

    joints = INTERFACES
    accepted = {
        "pin": [joints["plain_pin"], joints["slider"]],
        "bearing": [joints["rolling_bearing"]],
        "fastener": [joints["screw"], joints["power_screw"], joints["press_fit"]],
        "member": [*MEMBERS.values(), joints["plain_pin"], {"sizes": GEAR_SIZES, "options": {}}],
        "gear": [{"sizes": GEAR_SIZES, "options": {}, "roles": ()}],
        "contact": [{"sizes": CONTACT_SIZES, "options": {}, "roles": ("a", "b")}],
    }
    size = re.compile(
        r'(?:ctx\.dim|ctx\.optional)\(\s*\w+,\s*"(\w+)"|_size\(ctx, \w+, "(\w+)"'
        r'|\.dims(?:\.get\(|\[)"(\w+)"|"(\w+)" (?:not )?in \w+\.dims'
    )
    for module, specs in accepted.items():
        code = (ROOT / "src" / "beachmark3d" / "checks" / f"{module}.py").read_text("utf-8")
        read = {name for found in size.findall(code) for name in found if name}
        assert read and read <= names(*specs), (module, read - names(*specs))
        options = set(re.findall(r'\.options(?:\.get\(|\[)"(\w+)"', code))
        allowed = names(*specs, key="options")
        allowed |= {"type"} if module == "bearing" else {"layers"} if module == "member" else set()
        assert options <= allowed, (module, options - allowed)
        roles = set(re.findall(r'\.materials\.get\("(\w+)"', code))
        assert roles <= {r for s in specs for r in s.get("roles", ())}, (module, roles)


def refused(tmp_path, text, mech=None) -> str:
    with pytest.raises(LoadCaseError) as caught:
        apply(mech or slider_crank(), write(tmp_path, text))
    return str(caught.value)


def edited(old, new) -> str:
    text = EXAMPLE.read_text()
    assert old in text
    return text.replace(old, new, 1)


LOAD = '\n[[load]]\nname = "{}"\nbody = "ram"\nforce = "1 N"\ndirection = "against_motion"\n'


@pytest.mark.parametrize(
    ("extra", "said"),
    [
        (LOAD.format("press force"), "two loads are called press force"),
        (LOAD.format("rod"), "a part is already called rod; rename this load"),
        (LOAD.format("rail"), "a joint is already called rail; rename this load"),
        ("\n[gear.crank_pin]\n", "such as [gear.crank_pin_teeth]"),
        ("\n[contact.ram]\n", "a part is already called ram"),
        ("\n[gear.x]\n[contact.x]\n", "a gear is already called x"),
        ("\n[gear.x]\n" + LOAD.format("x"), "a gear is already called x; rename this load"),
    ],
)
def test_names_may_not_collide(tmp_path, extra, said):
    assert said in refused(tmp_path, EXAMPLE.read_text() + extra)


def test_joint_and_part_of_one_name_cannot_both_be_sized(tmp_path):
    mech = slider_crank()
    mech.joints["rod"] = Joint("rod", "revolute", "base", "crank")
    text = EXAMPLE.read_text() + '\n[joint.rod]\ntype = "plain_pin"\n'
    assert "the joint and the part are both called rod" in refused(tmp_path, text, mech)


def test_default_load_names_stay_unique(tmp_path):
    second = LOAD.replace('name = "{}"\n', "")
    mech = apply(slider_crank(), write(tmp_path, edited('"press force"', '"load 2"') + second))
    assert [load.name for load in mech.loads] == ["load 2", "load 3"]


@pytest.mark.parametrize(
    ("joint", "kind", "said"),
    [
        (
            "rail",
            "plain_pin",
            'needs a joint that turns, but rail only slides; use type = "slider"',
        ),
        ("crank_pin", "slider", "needs a joint that slides, but crank_pin only turns"),
        ("rail", "rolling_bearing", "needs a joint that turns"),
        ("crank_pin", "press_fit", "a press_fit needs a fixed joint"),
        ("rail", "screw", "a screw needs a fixed joint"),
    ],
)
def test_interface_type_must_suit_the_joint(tmp_path, joint, kind, said):
    text = f'no_external_load = true\n[joint.{joint}]\ntype = "{kind}"\n'
    assert said in refused(tmp_path, text)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ('speed = "60 rpm"', 'speed = "60 rpm"\nstroke_time = "1 s"', "not both"),
        ('life = "200 h"', 'life = "200 h +/- 10 h"', "life is a target and takes one value"),
        ("[drive]", 'no_external_load = "yes"\n[drive]', "must be true or false"),
        ("[drive]", "no_external_load = true\n[drive]", "is true, but loads are given too"),
        ('support = "double"', 'support = ""', 'support: write "single" or "double"'),
        ('"30 N"', '"nan N"', "[[load]] 1 (press force).force: 'nan N' must be a finite number"),
        ('"30 N"', "inf", "must be a finite number"),
        ('"30 N"', '"30 N"\nschedule = [[0, nan]]', "every number must be finite"),
        ('"30 N"', '"3/0 N"', "divides by zero"),
        ('"60 rpm"', '"1 sec"', "[drive].speed: '1 sec': unknown unit 'sec' (write 's')"),
    ],
)
def test_input_is_refused_and_not_ignored(tmp_path, old, new, said):
    assert said in refused(tmp_path, edited(old, new))


@pytest.mark.parametrize(
    ("joint", "kind", "key"),
    [
        ("crank_pin", "rolling_bearing", "wear_rate"),
        ("crank_pin", "rolling_bearing", "wear_limit"),
        ("crank_pin", "rolling_bearing", "lubrication"),
        ("weld", "press_fit", "wear_limit"),
        ("weld", "screw", "friction"),
    ],
)
def test_sizes_no_check_reads_are_refused(tmp_path, joint, kind, key):
    mech = slider_crank()
    mech.joints["weld"] = Joint("weld", "fixed", "base", "crank")
    text = f'no_external_load = true\n[joint.{joint}]\ntype = "{kind}"\n{key} = "1"\n'
    assert f"{key}: is not used for a {kind}" in refused(tmp_path, text, mech)


def test_load_on_the_base_does_nothing(tmp_path):
    mech = slider_crank()
    mech.joints["ground"] = Joint("ground", "fixed", "world", "base")
    text = edited('body = "ram"\nat = "face"', 'body = "base"')
    assert "a load on base does nothing: the base cannot move" in refused(tmp_path, text, mech)
    # Through a screwed joint the same load is what the screws carry.
    apply(mech, write(tmp_path, text + '\n[joint.ground]\ntype = "screw"\n'))


def test_percent_spread_is_relative(tmp_path):
    text = edited('"30 N"', '"30 N +/- 10%"')
    text = text.replace('wear_limit = "0.3 mm"', 'friction = "0.3 +/- 10%"', 1)
    mech = apply(slider_crank(), write(tmp_path, text))
    size = mech.loads[0].size
    assert (size.low, size.high) == pytest.approx((27, 33))
    mu = mech.interfaces["main_bearing"].dims["friction"]
    assert (mu.low, mu.high) == pytest.approx((0.27, 0.33))


def test_load_without_at_is_stated(tmp_path):
    mech = apply(slider_crank(), write(tmp_path, edited('at = "face"\n', "")))
    (gap,) = mech.gaps
    assert f"{gap.where}: {gap.reason}" == (
        "load 'press force': no `at`, so it is taken to act at the origin of ram"
    )


def test_winch_draft_has_a_gear_table_that_works(tmp_path):
    folder = ROOT / "examples" / "geared_winch"
    draft = template(read_design(folder / "main.asm.txt"))
    assert "# These parts have teeth: wheel, pinion." in draft
    for line in ("[gear.mesh]", '# joint_a = "motor"', '# joint_b = "bush"', '# face_width = ""'):
        assert line in draft
    assert "teeth_a" not in draft
    filled = tomllib.loads((folder / "loadcase.toml").read_text())["gear"]["reduction"]
    block = draft[draft.index("[gear.mesh]") :]
    block = block[: block.index("\n\n")]
    for key, value in filled.items():
        block = re.sub(rf"(?m)^# {key} = .*$", f'{key} = "{value}"', block)
    text = (folder / "loadcase.toml").read_text()
    text = (
        text[: text.index("[gear.reduction]")] + block + "\n\n" + text[text.index("[joint.bush]") :]
    )
    mech = apply(read_design(folder / "main.asm.txt"), write(tmp_path, text))
    assert mech.gears["mesh"].joint_a == "motor" and mech.gears["mesh"].dims["teeth_b"].nominal > 0


@pytest.mark.parametrize("name", sorted(p.name for p in (ROOT / "examples").iterdir()))
def test_toml_written_reads_back_the_same(name):
    folder = ROOT / "examples" / name
    data = tomllib.loads((folder / "loadcase.toml").read_text(encoding="utf-8"))
    assert tomllib.loads(loadcase.to_toml(data)) == data
    design = folder / "main.asm.txt"
    from_dict = loadcase.apply(read_design(design), data)
    from_file = loadcase.apply(read_design(design), folder / "loadcase.toml")
    assert jsonio.dump(from_dict) == jsonio.dump(from_file)


def test_toml_of_awkward_text():
    data = {
        "no_external_load": True,
        "gravity": False,
        "load": [{"name": 'a "b"\\\n\x7f é', "direction": {"part": [1, 0, 0]}}],
        "joint": {"bolt[0]": {"type": "screw", "d": {"value": "3 mm", "low": "2.9 mm"}}, "x.y": {}},
    }
    assert tomllib.loads(loadcase.to_toml(data)) == data


def test_a_dict_is_checked_like_a_file():
    with pytest.raises(loadcase.LoadCaseError) as refusal:
        loadcase.apply(slider_crank(), {"drive": {"joint": "nope", "speed": "1 rpm"}})
    assert "in the load case" in str(refusal.value)
    assert any("unknown drive joint" in e for e in refusal.value.errors)


def test_the_form_covers_the_reader():
    form = loadcase.schema()
    for group, table in (("interfaces", loadcase.INTERFACES), ("members", loadcase.MEMBERS)):
        for kind, spec in table.items():
            assert set(form[group][kind]["dims"]) == set(spec["sizes"])
            assert set(form[group][kind]["options"]) == set(spec["options"])
            assert all(f["label"] for f in form[group][kind]["dims"].values())
    assert set(form["gears"]["dims"]) == set(loadcase.GEAR_SIZES)
    assert set(form["contacts"]["dims"]) == set(loadcase.CONTACT_SIZES)
    assert form["interfaces"]["plain_pin"]["dims"]["d"] == {
        "label": "Diameter",
        "unit": "mm",
        "required": True,
        "default": None,
        "sign": "+",
    }
    assert {"name": "PLA", "family": "polymer", "density": 1240} in form["materials"]


@pytest.mark.parametrize("value", ['"0.8"', '"3 +/- 2.5"'])
@pytest.mark.parametrize(
    ("table", "key"),
    [
        ('[joint.weld]\ntype = "screw"', "thread_factor"),
        ('[part.rod]\ntype = "link"\nfrom = "crank_pin"\nto = "wrist_pin"', "eye_stress_factor"),
        ('[gear.mesh]\njoint_a = "main_bearing"\njoint_b = "crank_pin"', "fillet_factor"),
    ],
)
def test_a_stress_factor_cannot_lower_the_stress(tmp_path, table, key, value):
    mech = slider_crank()
    mech.joints["weld"] = Joint("weld", "fixed", "base", "crank")
    said = refused(tmp_path, f"no_external_load = true\n{table}\n{key} = {value}\n", mech)
    assert f"{key}: must be 1 or more" in said


def test_the_form_gives_no_default_for_pull():
    pull = loadcase.schema()["interfaces"]["screw"]["options"]["pull"]
    assert pull["default"] is None and "either" in pull["label"]


@pytest.mark.parametrize(
    ("teeth", "said"),
    [("20.5", "teeth, not 20.5"), ('"20 +/- 1"', "without a spread")],
)
def test_gear_teeth_are_whole(tmp_path, teeth, said):
    gear = f'[gear.mesh]\njoint_a = "main_bearing"\njoint_b = "crank_pin"\nteeth_a = {teeth}\n'
    assert said in refused(tmp_path, "no_external_load = true\n" + gear)


@pytest.mark.parametrize(
    "speed", ['"60 rpm ± 5 rpm"', '"60 rpm +/- 5%"', '{value = "60 rpm", low = "55 rpm"}']
)
def test_a_spread_on_the_speed_is_refused_with_the_reason(tmp_path, speed):
    said = refused(tmp_path, edited('speed = "60 rpm"', f"speed = {speed}"))
    assert "[drive].speed: the motion is worked out once" in said
    assert "cannot read" not in said


def test_a_spread_on_the_stroke_time_is_not_dropped(tmp_path):
    sweep = 'sweep = ["0 deg", "90 deg"]\nstroke_time = "1 s +/- 10%"'
    said = refused(tmp_path, edited('speed = "60 rpm"', sweep))
    assert "[drive].stroke_time: the motion is worked out once" in said


@pytest.mark.parametrize("force", ['"1e300 N"', '"2e9 N"', '"30 N +/- 1e300 N"'])
def test_a_force_past_the_largest_is_refused(tmp_path, force):
    said = refused(tmp_path, edited('"30 N"', force))
    assert "the largest that can be used is 1e+09 N" in said


def test_schedule_is_explained():
    text = (Path(__file__).parent.parent / "docs" / "CHECKS.md").read_text(encoding="utf-8")
    assert "**Load schedules.**" in text


def test_the_draft_says_which_part_pull_is_about():
    draft = template(read_design(ROOT / "examples" / "geared_winch" / "main.asm.txt"))
    assert "# Fixed joints: drum_key, wheel_key." in draft
    assert "# The screws of drum_key are stretched when drum is pulled from shaft:" in draft
    assert "+z of the first frame in the joint" in draft


def test_gravity_takes_a_strength_with_its_direction():
    crank = {"joint": "main_bearing", "speed": "1 rpm"}
    case = {"drive": crank, "duty": {"life": "1 h"}, "no_external_load": True}
    moon = {"direction": [0, -2, 0], "strength": "1.62 m/s2"}
    mech = loadcase.apply(slider_crank(), {**case, "gravity": moon})
    assert mech.gravity.tolist() == [0, -1.62, 0] and mech.down_given
    with pytest.raises(loadcase.LoadCaseError, match="no direction"):
        loadcase.apply(slider_crank(), {**case, "gravity": {"strength": "1.62 m/s2"}})


def test_a_load_that_was_clicked_on_the_model_reads_back_the_same():
    clicked = dict(name="push", body="rocker", at=["46 mm", "0 mm", "2.5 mm"], force="10 N")
    data = dict(load=[clicked | dict(direction=dict(part=[-1, 0, 0]))])
    text = loadcase.to_toml(data)
    assert tomllib.loads(text) == data
    assert loadcase.to_toml(tomllib.loads(text)) == text
