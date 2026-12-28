import re
from pathlib import Path

import pytest

from beachmark3d import units


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("1 1/2 inch", "write 1.5 inch"),
        ("1 000 N", "write 1000 N"),
        ("1,5 N", "write 1.5 N"),
        ("1,000 N", "write 1000 N (or 1.000 N)"),
        ("5 Nm", "write 'N*m'"),
        ("5 sec", "write 's'"),
        ("40 C", "write 'degC'"),
        ("3/0 N", "divides by zero"),
        ("1e999 N", "must be a finite number"),
        ("nan N", "must be a finite number"),
        ("-inf", "must be a finite number"),
        ("5 s^-1", "cannot read the unit"),
    ],
)
def test_slips_are_refused_with_the_place_and_a_fix(text, said):
    with pytest.raises(units.UnitError) as caught:
        units.parse(text, what="[x].y")
    assert str(caught.value).startswith("[x].y: ") and said in str(caught.value)


@pytest.mark.parametrize("unit", ["mm3/N/m", "MPa m/s", "kgf-cm", "N·m", "kg/m^3", "W/m2/K"])
def test_compound_units_still_read(unit):
    units.parse(f"2 {unit}")


@pytest.mark.parametrize(
    ("text", "newton_metres"),
    [("10 kg*cm", 0.980665), ("10 kgcm", None), ("100 oz*in", 0.706155), ("100 oz-in", 0.706155)],
)
def test_torques_as_servo_makers_write_them(text, newton_metres):
    if newton_metres is None:
        with pytest.raises(units.UnitError, match="write 'kg\\*cm'"):
            units.parse(text, units.TORQUE)
    else:
        assert units.parse(text, units.TORQUE).si == pytest.approx(newton_metres, rel=1e-5)


def test_every_unit_that_is_shown_can_be_typed():
    text = (Path(units.__file__).parent / "web" / "static" / "text.js").read_text(encoding="utf-8")
    table = re.search(r"const UNITS = \{(.*?)\};", text, re.DOTALL)[1]
    found = re.findall(r'(?:"([^"]*)"|(\w+)): "([^"]*)"', table)
    pairs = [(quoted or bare, shown) for quoted, bare, shown in found]
    assert len(pairs) > 10
    for stored, shown in pairs:
        if stored:
            assert units.parse(f"2 {shown}") == units.parse(f"2 {stored}"), shown
