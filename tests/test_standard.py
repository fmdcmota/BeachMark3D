"""Standard parts, the bearing search and the printer's gauge."""

import collections
import math

import numpy as np
import pytest

from beachmark3d import standard
from beachmark3d.library import Library
from beachmark3d.model import Body, Frame, Joint, Mechanism, Origin, Value


def _v(x, unit):
    return Value(x, unit, Origin.USER, "test")


def test_every_part_says_what_it_fills_and_where_it_came_from():
    parts = standard.listed()
    names = [p["name"] for p in parts]
    assert len(names) == len(set(names))
    assert "608" in names and "M3" in names
    for part in parts:
        assert part["source"] and part["fits"] and part["d"] > 0


def test_608_has_the_lower_of_the_two_makers_figures():
    # NSK: C 3650 N, C0 1370 N. Koyo: C 4.1 kN, C0 1.35 kN. Read from their pages.
    fills = standard.find("608")["fits"]["rolling_bearing"]
    assert fills == {"d": "8 mm", "C": "3650 N", "C0": "1350 N", "element": "ball"}


def test_the_source_is_named_only_for_the_tables_own_figure():
    part = standard.find("608")
    same = Value(3650.0, "N", Origin.USER, "")
    other = Value(3000.0, "N", Origin.USER, "")
    assert "608" in standard.source_of(part, "rolling_bearing", "C", same)
    assert standard.source_of(part, "rolling_bearing", "C", other) is None


def test_the_gauge_is_closed_and_holds_the_volume_worked_by_hand():
    triangles = standard.gauge_triangles()
    edges = collections.Counter()
    for a, b, c in triangles:
        for p, q in ((a, b), (b, c), (c, a)):
            edges[tuple(np.round(p, 4)), tuple(np.round(q, 4))] += 1
    assert all(n == 1 and edges[q, p] == 1 for (p, q), n in edges.items())
    volume = sum(np.dot(a, np.cross(b, c)) for a, b, c in triangles) / 6
    # seven 14 mm squares 5 mm thick, a point 6 mm long, less the holes; then foot and pin.
    polygon = 96 / 2 * math.sin(2 * math.pi / 96)  # area of a 96-sided figure of radius 1
    plate = (7 * 14 * 14 + 6 * 14 / 2) * 5
    holes = sum(polygon * ((8 + over) / 2) ** 2 for over in standard.OVER) * 5
    pin = polygon * (7**2 * 3 + 4**2 * 10)
    assert math.isclose(volume, plate - holes + pin, rel_tol=1e-9)
    assert len(standard.gauge_stl()) == 84 + 50 * len(triangles)


def test_a_bearing_lasts_when_its_l10_life_reaches_the_hours():
    # A wheel on an 8 mm shaft at 600 rpm with 200 N across it. By hand, for 608:
    # L10 = (3650 / 200)^3 million turns = 6078e6 turns, at 36 000 turns an hour 168 800 h.
    mech = Mechanism(
        "wheel",
        bodies={"wheel": Body("wheel", mass=_v(1e-6, "kg"))},
        joints={"axle": Joint("axle", "revolute", "world", "wheel", Frame(), Frame())},
    )
    case = {
        "drive": {"joint": "axle", "speed": "600 rpm"},
        "duty": {"life": "1000 h"},
        "gravity": {"direction": [0, 0, -1], "strength": "0.001 m/s2"},
        "load": [
            {
                "body": "wheel",
                "at": ["0 mm", "0 mm", "0 mm"],
                "force": "200 N",
                "direction": [1, 0, 0],
            }
        ],
    }
    found = standard.search(mech, case, "axle", 100_000, bore=8)
    rows = {r["name"]: r for r in found["rows"]}
    assert rows["608"]["hours"] == pytest.approx((3650 / 200) ** 3 * 1e6 / 36000, rel=0.01)
    assert rows["608"]["lasts"]
    longer = standard.search(mech, case, "axle", 200_000, bore=8)["rows"]
    assert not {r["name"]: r for r in longer}["608"]["lasts"]


def test_an_own_material_goes_into_the_setup_that_names_it():
    kept = [{"name": "mine", "copy_of": "PLA", "printed": True, "E": "6 GPa"}]
    case = {"part": {"arm": {"material": "mine"}}}
    assert standard.with_own(case, kept)["material"] == kept
    assert standard.with_own({"part": {}}, kept) == {"part": {}}


def test_an_own_material_is_the_copied_one_with_ones_own_figures():
    library = Library.load()
    table = {"name": "mine", "copy_of": "PLA", "printed": True, "E": "6 GPa"}
    assert library.own([table]) == []
    mine, pla = library.get("mine"), library.get("PLA")
    assert mine.props["E"].nominal == 6e9
    assert mine.props["density"].nominal == pla.props["density"].nominal
    # Spread in share as PLA's: 2.2 and 2.5 about 2.3.
    assert mine.props["E"].low == pytest.approx(6e9 * 2.2 / 2.3)
    assert library.pair("mine", "1018 steel").mu == library.pair("PLA", "1018 steel").mu
    assert library.own([{**table, "name": "PETG"}])
    assert library.own([{**table, "name": "other", "printed": "yes"}])
