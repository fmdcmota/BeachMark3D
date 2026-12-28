"""Eyes measured on an imported part's triangles, against sizes that can be read by hand."""

import tempfile
from pathlib import Path

import numpy as np
import pytest
from mesh_parts import four_bar, plate, screw
from test_import import ask, decide, reader, setup  # noqa: F401  (reader is a fixture)
from test_strength_from_shape import DIRECTIONS, prism

from beachmark3d import eyes
from beachmark3d.cad.cuts import Solid

Z = np.array([0, 0, 1.0])


def link(turn=None):
    """A bar 12 wide and 5 thick with holes of 4 and 4.2 at x = 12.5 and 37.5."""
    turn = np.eye(3) if turn is None else turn
    part = plate("bar", 25, 12, 5, [4.0, 4.2])
    a, b = np.array([12.5, 6, 0]) * 1e-3, np.array([37.5, 6, 0]) * 1e-3
    return Solid(part.points @ turn.T * 1e-3, part.triangles), turn @ a, turn @ b, turn @ Z


@pytest.mark.parametrize("turn", [*DIRECTIONS, np.diag([1.0, 1, -1]) @ DIRECTIONS[2]])
def test_the_eyes_of_a_plain_bar_however_it_lies(turn):
    solid, a, b, z = link(turn)
    if np.linalg.det(turn) < 0:  # a mirror image turns every triangle inside out
        solid.triangles = solid.triangles[:, ::-1]
    near = eyes.measure(solid, a, z, b, 0.002)
    far = eyes.measure(solid, b, z, a, 0.0021)
    # Beside: 6 to the side less the radius. Beyond: 30 degrees off the end, the side 6 away
    # is at 12 and the end 12.5 away at 14.4, so 12 along the ray, less the radius.
    assert (near.beside, near.thickness) == pytest.approx((0.004, 0.005), rel=0.01)
    assert (far.beside, far.thickness) == pytest.approx((0.0039, 0.005), rel=0.01)
    assert near.edge == pytest.approx(0.010, rel=0.01)


def test_a_hole_off_the_middle_gives_the_smaller_side():
    part = plate("bar", 25, 12, 5, [4.0])
    points = part.points.copy()
    points[points[:, 1] < 1e-6, 1] = 1.0  # one long side moved 1 mm towards the hole
    a, b = np.array([12.5, 6, 0]) * 1e-3, np.array([80, 6, 0]) * 1e-3
    found = eyes.measure(Solid(points * 1e-3, part.triangles), a, Z, b, 0.002)
    assert found.beside == pytest.approx(0.003, rel=0.01)


def test_an_open_hook_is_not_measured():
    hook = prism([(-6, -6), (30, -6), (30, -2), (2, -2), (2, 2), (30, 2), (30, 6), (-6, 6)], 0, 5)
    solid = Solid(hook[0] * 1e-3, hook[1])
    with pytest.raises(eyes.CannotSay, match="no material"):
        eyes.measure(solid, np.zeros(3), Z, np.array([-0.05, 0, 0]), 0.002)


def test_a_boss_on_one_side_takes_the_thin_part():
    from beachmark3d.cad.cuts import chords

    step = np.array([(2.0, 0), (6, 0), (6, 3), (4, 3), (4, 8), (2, 8)])  # (along the ray, z)
    assert chords([step], np.array([3.0, 5.0])) == pytest.approx([8, 3])
    assert eyes._least(np.array([2.0, 4, 6]), [step], 2.2, 5.6) == pytest.approx(3)


def bars(reader, tall=False):  # noqa: F811
    """The four-bar of mesh parts, imported, and run with a load on the rocker."""
    parts = four_bar()
    reader(parts)
    done = decide(ask("import", {"name": "bars.step", "text": "x"}), "frame")
    files = done["files"]
    draft = ask("open", {"files": files, "main": "bars.json"})["draft"]
    return done, files, draft


def test_the_bars_of_an_imported_four_bar_need_no_size_typed(reader):  # noqa: F811
    done, files, draft = bars(reader)
    for name in ("crank", "coupler", "rocker"):
        part = draft["part"][name]
        assert (part["thickness"], part["eye_width"]) == ("5 mm", "12 mm")
        assert float(part["edge"].split()[0]) == pytest.approx(
            {"crank": 4, "coupler": 4, "rocker": 4}[name], abs=8
        )
    _, case = setup(done)
    case["no_external_load"] = False
    case["load"] = [
        {"body": "rocker", "force": "20 N", "at": ["60 mm", "6 mm", "2.5 mm"],
         "direction": "against_motion"}
    ]  # fmt: skip
    case["part"]["coupler"] |= draft["part"]["coupler"] | {"layers": "z"}
    for joint in draft["part"]["coupler"]["from"], draft["part"]["coupler"]["to"]:
        table = case.setdefault("joint", {})
        table[joint] = table.get(joint, {"type": "plain_pin"}) | {"d": "3.9 mm"}
    ran = ask("run", {"files": files, "main": "bars.json", "loadcase": case, "samples": 100})
    text = str(ran)
    assert "an eye of coupler tears" in text
    assert "eyes were not checked" not in str(ran.get("not_assessed", ""))
    assert "Tearing of the eyes" not in str(ran["report"]["not_assessed"])


def test_a_pins_head_resting_on_a_bar_is_the_face_that_takes_the_thrust(reader):  # noqa: F811
    from beachmark3d import measure
    from beachmark3d.api import sized

    uses, parts = four_bar()
    for name, length in (("short pin", 10), ("long pin", 10)):
        parts[name] = screw(name, 3.9, length, head=9, thick=2)
    reader((uses, parts))
    done = decide(ask("import", {"name": "bars.step", "text": "x"}), "frame")
    with tempfile.TemporaryDirectory() as folder:
        for name, text in done["files"].items():
            path = Path(folder) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        mech = sized(Path(folder) / "bars.json", None, shapes=True)
        found = measure.thrust_faces(mech, list(mech.joints))
    print(found)
    rings = [ring for faces in found.values() for ring in faces]
    # The head is 9 across, the holes 4 and 4.2, and the bars 12 wide.
    assert rings
    assert all(r[1] in (0.004, 0.0042) and r[2] == pytest.approx(0.009) for r in rings)


def test_the_hole_and_not_the_pin_is_missing_from_an_eye():
    from test_member import axial, exact

    from beachmark3d.checks.member import link_eye
    from beachmark3d.model import Interface
    from beachmark3d.partdown.shape import Cylinder

    ctx, member = axial(1000.0)
    member.dims |= {"eye_width": exact(0.011, "mm"), "edge": exact(0.01, "mm")}
    for joint in "ab":
        ctx.mech.interfaces[joint] = Interface(joint, "plain_pin", {"d": exact(0.0061, "mm")})
    ctx.mech.bodies["arm"].cylinders = [
        Cylinder(np.array([x, 0.0, 0.0]), Z, 0.0035, -0.0025, 0.0025, True, "imported")
        for x in (0.0, ctx.motion.joint_pos["b"][0][0])
    ]
    # 1000 N on (11 - 7) x 5 mm is 50 MPa; with the pin taken from it, it would read 40.8.
    mode = link_eye(ctx, member)
    assert mode.figures["net tension"][0] == pytest.approx(50e6)
    assert mode.reserve[0] == pytest.approx(7.0)
