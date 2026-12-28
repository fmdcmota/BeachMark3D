"""The program against the hand calculation in docs/WORKED_EXAMPLE.md."""

from pathlib import Path

import numpy as np
import pytest
from fakes import every_mode

from beachmark3d.api import analyse

SAMPLE = Path(__file__).parent.parent / "examples" / "slider_crank"

RESERVES = {
    # 27 kg·cm at standstill and 150 rpm free, so 60% of it is left at 60 rpm.
    "drive.stall": 2.6478 * (1 - 60 / 150) / 0.6121,
    "drive.start": 2.6478 / 0.654,
    "drive.heat": 0.25 * 2.6478 / 0.3986,
    "drive.gearbox": 10 * 0.0980665 / 0.3986,
    "crank_pin.bush_wear": 3e-4 / 5.78e-10 / 720_000,
    "main_bearing.bush_wear": 3e-4 / 2.89e-10 / 720_000,
    "wrist_pin.bush_wear": 3e-4 / 9.10e-11 / 720_000,
    "rail.slider_wear": 3e-4 / 8.19e-11 / 720_000,
    "crank_pin.overheating": 25 / (0.1927 * (168.1 + 187.2) / 2),
    "main_bearing.overheating": 25 / (0.3079 * (84.06 + 62.17) / 2),
    "crank_pin.bush_pressure": 10 / 0.8842,
    "crank_pin.pin_bending": 1500 / 6.05,
    "crank_pin.pin_shear": 866.0 / 1.201,
    "rod.yield": 51 / 0.6884,
    "rod.fatigue": 11 * (1 / 0.72) ** (1 / 4.4) / 0.6884,
}


@pytest.fixture(scope="module")
def sample():
    return analyse(SAMPLE / "main.asm.txt", SAMPLE / "loadcase.toml")


def test_forces_and_torque(sample):
    motion = sample[0].motion
    force = np.linalg.norm(motion.reaction["crank_pin"][0, :, :2], axis=1)
    at = 15  # 77.5 degrees
    assert motion.time[at] * 360 == pytest.approx(77.5)
    assert force[at] == pytest.approx(35.205, rel=1e-3)
    assert abs(motion.reaction["rail"][0, at, 0]) == pytest.approx(9.645, rel=1e-3)
    assert motion.effort[0, at] == pytest.approx(0.6121, rel=1e-3)
    assert motion.effort[0].mean() == pytest.approx(0.3986, rel=2e-3)


def test_reserves(sample):
    nominal = {name: m.reserve[0] for name, m in every_mode(sample[1]).items()}
    for name, reserve in RESERVES.items():
        # Fatigue also counts the small mean stress that the hand calculation leaves out.
        rel = 0.02 if name == "rod.fatigue" else 0.005
        assert nominal[name] == pytest.approx(reserve, rel=rel), name


def test_first_place(sample):
    first, second = sample[1].standings[:2]
    assert first.mode.id == "crank_pin.overheating"
    assert 0.5 < first.lead_share < 0.75
    assert first.mode.cycles[0] == pytest.approx(262, rel=0.01)  # at 1 s a cycle
    assert second.mode.id == "crank_pin.bush_wear"
    assert second.fail_share == pytest.approx(0.61, abs=0.06)


def test_what_to_change(sample):
    (heat,) = sample[1].standings[0].mode.fixes
    assert (heat.parameter, heat.to) == ("crank_pin.length", 19)
    assert "goes from 0.73 to 1.6" in heat.result
