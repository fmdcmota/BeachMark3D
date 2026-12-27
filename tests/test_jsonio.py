import json
import re
from pathlib import Path

import pytest
from test_loadcase import slider_crank

from beachmark3d.jsonio import dump, load
from beachmark3d.loadcase import apply
from beachmark3d.model import Gap

EXAMPLE = Path(__file__).parent.parent / "examples" / "slider_crank" / "loadcase.toml"


def test_round_trip():
    mech = apply(slider_crank(), EXAMPLE)
    mech.joints["rail"].limit = (0.0, 0.1)
    mech.loads[0].schedule = [(0.0, 1.0), (0.5, 0.2)]
    mech.gaps = [Gap("ram", "no mass")]
    mech.fits = [("pressed", "crank", "base")]

    first = json.loads(json.dumps(dump(mech)))
    back = load(first)

    assert first["schema"] == 1
    assert dump(back) == first
    assert back.joints["rail"].limit == (0.0, 0.1)
    assert back.loads[0].schedule == [(0.0, 1.0), (0.5, 0.2)]
    assert back.loads[0].size == mech.loads[0].size
    assert back.bodies["ram"].frames["face"].origin.shape == (3,)
    assert back.bodies["base"].mass is None


def test_other_version_and_unknown_key():
    data = dump(slider_crank())
    with pytest.raises(ValueError, match="schema 2"):
        load(data | {"schema": 2})
    data["bodies"]["ram"]["colour"] = "red"
    with pytest.raises(ValueError, match="bodies.ram: unknown key 'colour'"):
        load(data)


def changed(path, value) -> dict:
    data = dump(slider_crank())
    *keys, last = path.split(".")
    here = data
    for key in keys:
        here = here[key]
    here[last] = value
    return data


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ([], "holds one object"),
        (None, "holds one object"),
        ("x", "holds one object"),
        ({"schema": 1}, "'name' is missing"),
        (changed("bodies", []), "mechanism.bodies: must be an object"),
        (changed("loads", {}), "mechanism.loads: must be a list"),
        (changed("joints.rail.parent", "zz"), "joints.rail.parent: there is no body called 'zz'"),
        (changed("joints.rail.kind", 3), "joints.rail.kind: must be a piece of text"),
        (changed("joints.rail.turn", "x"), "joints.rail.turn: must be a number"),
        (changed("gravity", "down"), "gravity: must be a list of numbers"),
    ],
)
def test_wrong_shapes_raise_value_error(data, said):
    with pytest.raises(ValueError, match=re.escape(said)):
        load(data)
