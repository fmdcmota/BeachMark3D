import re
import tomllib
from pathlib import Path

import numpy as np
import pytest
from fakes import exact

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
    assert mech.drive.effort.nominal == 0.7
    assert (mech.drive.effort.low, mech.drive.effort.high) == pytest.approx((0.63, 0.77))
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
    assert said.count("type is missing") == 4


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
