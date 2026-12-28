"""The table of real motors, and how each is judged on a design."""

import re
import tomllib
from pathlib import Path

import pytest

from beachmark3d import motors, units
from beachmark3d.web import service

EXAMPLES = Path(__file__).parent.parent / "examples"


def design(name: str, **drive) -> dict:
    files = {p.name: p.read_text(encoding="utf-8") for p in (EXAMPLES / name).iterdir()}
    loadcase = tomllib.loads(files["loadcase.toml"])
    loadcase["drive"] |= drive
    main = next(n for n in files if n.endswith(".asm.txt"))
    return {"files": files, "main": main, "loadcase": loadcase}


def judged(name: str) -> dict:
    found = service.handle("motors", design(name))
    assert found["ok"], found
    return found


def reserves(row: dict) -> list:
    return [row["checks"][c]["reserve"] for c in ("turns", "starts", "cool", "gearbox")]


@pytest.fixture(scope="module")
def press() -> dict:
    return {row["name"]: row for row in judged("slider_crank")["rows"]}


def test_every_motor_says_where_its_figures_were_read() -> None:
    table = motors.table()
    assert len({m["name"] for m in table}) == len(table) >= 12
    for motor in table:
        assert motor["source"].startswith("https://"), motor["name"]
        assert re.fullmatch(r"20\d\d-\d\d-\d\d", motor["read"])
        assert f"{motor['volts']:g} V" in motor["name"], "the name says the volts"
        units.parse(motor["stall"], units.TORQUE)


@pytest.mark.parametrize(
    "name, stall, speed",
    [
        ("Pololu 25D HP 12 V 75:1", "22 kg*cm", "130 rpm"),
        ("Pololu 37D 70:1 12 V", "27 kg*cm", "150 rpm"),
        ("TowerPro MG996R, 6 V", "11 kg*cm", "0.15 s/60deg"),
        ("Robotis XL430-W250, 11.1 V", "1.4 N*m", "57 rpm"),
        ("Hitec HS-422, 4.8 V", "3.3 kg*cm", "0.21 s/60deg"),
    ],
)
def test_figures_as_their_makers_give_them(name: str, stall: str, speed: str) -> None:
    motor = next(m for m in motors.table() if m["name"] == name)
    assert (motor["stall"], motor["speed"]) == (stall, speed)


# Turns it, starts it, stays cool and gearbox on the slider crank press, worked by hand: at
# 60 rpm it needs 0.612 N·m at most, 0.654 to start and 0.399 on the average.
@pytest.mark.parametrize(
    "name, expected",
    [
        ("Pololu 25D LP 12 V 75:1", [0.23, 1.06, 0.44, 0.98]),
        ("Pololu 25D MP 12 V 99:1", [0.42, 1.65, 0.68, 0.98]),
        ("Pololu 25D HP 12 V 75:1", [1.90, 3.30, 1.35, 0.98]),
    ],
)
def test_reserves_on_the_press(press, name: str, expected: list) -> None:
    assert reserves(press[name]) == pytest.approx(expected, abs=0.01)


def test_those_that_do_come_first_smallest_first_and_those_that_fail_last(press) -> None:
    rows = list(press.values())
    groups = [motors._order(row)[0] for row in rows]
    assert groups == sorted(groups)
    well = [row["stall"] for row, group in zip(rows, groups, strict=True) if group == 0]
    assert well == sorted(well) and well
    assert rows[0]["name"] == "Pololu 37D 70:1 12 V"


def test_what_a_maker_does_not_give_cannot_be_said(press) -> None:
    servo = press["Robotis XL430-W250, 11.1 V"]["checks"]["gearbox"]
    assert servo["reserve"] is None and "no limit" in servo["why"]
    sg90 = press["TowerPro SG90, 4.8 V"]["checks"]["reaches"]
    assert sg90["reserve"] == 0 and "cannot turn on and on" in sg90["why"]


def test_a_servo_on_the_lid_is_judged_by_its_travel() -> None:
    rows = {row["name"]: row for row in judged("hinged_lid")["rows"]}
    reaches = rows["Robotis XL430-W250, 11.1 V"]["checks"]["reaches"]
    assert reaches["reserve"] > 1
    assert "does not give" in rows["TowerPro MG996R, 6 V"]["checks"]["reaches"]["why"]


def test_it_says_when_none_will_do() -> None:
    heavy = design("slider_crank")
    heavy["loadcase"]["load"][0]["force"] = "900 N"
    found = service.handle("motors", heavy)
    assert found["why"].startswith("None of these")
    assert "rpm" in found["why"]


def test_without_a_setup_the_table_is_data_only() -> None:
    found = service.handle("motors", {})
    assert found["ok"] and len(found["rows"]) == len(motors.table())
    assert all(c["reserve"] is None for row in found["rows"] for c in row["checks"].values())


def test_an_unfinished_setup_is_sent_as_problems_for_the_page_to_word() -> None:
    payload = design("slider_crank")
    del payload["loadcase"]["duty"]["life"]
    found = service.handle("motors", payload)
    assert found["ok"] and found["why"] == "Fill in the setup first."
    assert any("life is missing" in p for p in found["problems"])


def test_a_chosen_motor_is_what_the_test_uses(press) -> None:
    payload = design("slider_crank")
    drive = payload["loadcase"]["drive"]
    for key in motors.KEYS:
        drive.pop(key, None)
    drive |= press["Pololu 25D HP 12 V 75:1"]["set"]
    assert drive["motor_source"].startswith("https://www.pololu.com/")
    found = service.handle("run", {**payload, "samples": 100})
    assert found["ok"], found
    checks = {c["id"]: c for c in found["report"]["works"]["checks"]}
    assert 0.8 < checks["drive.gearbox"]["reserve"]["median"] < 1.3
