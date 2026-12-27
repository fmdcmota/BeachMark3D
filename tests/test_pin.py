from dataclasses import replace

import numpy as np
import pytest
from fakes import Library, context, exact, plastic, spread, steady, steel

from beachmark3d.checks import pin
from beachmark3d.materials import Pair
from beachmark3d.model import Interface
from beachmark3d.results import MissingInput

RPM60 = 2 * np.pi  # rad/s, one turn per 1 s period


def iface(d=5e-3, length=8e-3, **options):
    return Interface(
        "j",
        "plain_pin",
        {"d": exact(d), "length": exact(length), "wear_limit": exact(0.5e-3)},
        {"pin": "steel", "bush": "plastic"},
        options,
    )


def run(check, item, wrench, **kw):
    motion = steady("j", wrench, spin=RPM60)
    return check(context(motion, interfaces=(item,), **kw), item)


def test_wear_of_a_load_fixed_in_the_bush():
    # pin on the child, so the bush is the parent and sees a still 30 N
    # p0 = 4*30/(pi*5e-3*8e-3) = 954.93 kPa; v = 2 pi * 2.5e-3 = 0.015708 m/s
    # depth per 1 s cycle = 2e-14 * p0 * v = 4 k F / L = 3.0e-10 m
    item = iface(pin_fixed_to="child")
    mode = run(pin.bush_wear, item, [30, 0, 0, 0, 0, 0])
    assert mode.figures["depth per cycle"][0] == pytest.approx(3.0e-10, rel=1e-6)
    assert mode.cycles[0] == pytest.approx(0.5e-3 / 3.0e-10, rel=1e-6)
    assert mode.reserve[0] == pytest.approx(mode.cycles[0] / 3600)


def test_wear_of_a_load_turning_in_the_bush_is_spread():
    # pin on the parent: the bush is the child and sees the load go round once a cycle.
    # A point on the bush gets the mean of max(0, cos) over a turn, which is 1/pi.
    item = iface(pin_fixed_to="parent")
    mode = run(pin.bush_wear, item, [30, 0, 0, 0, 0, 0])
    assert mode.figures["depth per cycle"][0] == pytest.approx(3.0e-10 / np.pi, rel=1e-3)


def test_pin_stresses_held_at_one_end():
    # F = 30 N, d = 5 mm: tau = 4*30/(3*pi*6.25e-6) = 2.0372 MPa
    # M = 30 * (4 mm + 0.2 mm) = 0.126 Nm; sigma = 32 M/(pi d^3) = 10.267 MPa
    item = iface(support="single")
    load = [30, 0, 0, 0, 0, 0]
    shear = run(pin.pin_shear, item, load)
    assert shear.reserve[0] == pytest.approx(0.577 * 350e6 / 2.03718e6, rel=1e-4)
    bend = run(pin.pin_bending, item, load)
    assert bend.reserve[0] == pytest.approx(350e6 / 10.2674e6, rel=1e-4)
    # pin turns under a still load: fully reversed, so reserve = strength/amplitude
    tired = run(pin.pin_fatigue, item, load)
    # 3600 cycles: allowed = 220 * (3600/1e6)^-0.1 = 386.1 MPa, below the ultimate
    assert tired.reserve[0] == pytest.approx(386.144 / 10.2674, rel=1e-3)
    # held by the parent, the same pin sees a steady stress and no amplitude
    still = run(pin.pin_fatigue, iface(support="single", pin_fixed_to="parent"), load)
    assert still.figures["stress amplitude"][0] == pytest.approx(0, abs=1)


def test_overhung_load():
    # 30 N with 0.6 Nm of tilt on L = 8 mm: end forces 90 N and -60 N
    # p = F/(dL) + 6M/(dL^2) = 0.75 + 11.25 = 12 MPa against 40 MPa
    mode = run(pin.bush_pressure, iface(), [30, 0, 0, 0, 0.6, 0])
    assert mode.figures["edge pressure"][0] == pytest.approx(12e6)
    assert mode.reserve[0] == pytest.approx(40 / 12)
    # shear then uses twice the larger end force, 180 N
    shear = run(pin.pin_shear, iface(support="double"), [30, 0, 0, 0, 0.6, 0])
    assert shear.figures["force"][0] == pytest.approx(180)


def test_heat_and_pv():
    # P = mu / sqrt(1 + mu^2) F v = 0.28735 * 30 * 0.015708 = 0.13541 W
    # The steel pin also warms the part that holds it, taken as 4 mm thick:
    # A = 3 pi d (8 + 4 mm) + 4 pi d^2 = 8.7965e-4 m2; rise = P/(10 A) = 15.393 K
    # room: 328.15 - 295.15 = 33 K
    mode = run(pin.overheating, iface(), [30, 0, 0, 0, 0, 0])
    assert mode.reserve[0] == pytest.approx(33 / 15.3934, rel=1e-4)
    assert mode.figures["temperature rise"][0] == pytest.approx(15.3934, rel=1e-4)
    assert np.isinf(mode.cycles[0])
    hot = run(pin.overheating, iface(), [300, 0, 0, 0, 0, 0], life=60.0)
    assert hot.reserve[0] < 1
    assert hot.cycles[0] < 60  # fewer than wanted, although warm-up is 600 s
    with pytest.raises(MissingInput):  # this plastic has no PV limit
        run(pin.pv, iface(), [30, 0, 0, 0, 0, 0])
    lib = Library(plastic(pv_limit=1e5), steel())
    mode = run(pin.pv, iface(), [30, 0, 0, 0, 0, 0], library=lib)
    assert mode.reserve[0] == pytest.approx(1e5 / (30 / 4e-5 * 0.0157080), rel=1e-4)


def test_missing_wear_rate_and_default_limit():
    class NoWear(Library):
        def pair(self, a, b, lubrication="dry"):
            return Pair(a, b, lubrication, exact(0.3), None)

    with pytest.raises(MissingInput) as err:
        run(pin.bush_wear, iface(), [30, 0, 0, 0, 0, 0], library=NoWear())
    assert err.value.needs == ["j.wear_rate"]
    item = iface()
    del item.dims["wear_limit"]
    mode = run(pin.bush_wear, item, [30, 0, 0, 0, 0, 0])
    assert mode.figures["wear limit"][0] == pytest.approx(0.5e-3)


def test_slider():
    # 30 N along x, L = 20 mm, w = 10 mm, sliding at 0.1 m/s for 1 s
    # p = 30/(2e-4) = 150 kPa; depth = 2e-14 * 150e3 * 0.1 = 3e-10 m
    item = Interface(
        "j",
        "slider",
        {"width": exact(10e-3), "length": exact(20e-3)},
        {"runner": "plastic", "rail": "steel"},
    )
    motion = steady("j", [30, 0, 0, 0, 0, 0], slip=0.1)
    ctx = context(motion, interfaces=(item,))
    wear = pin.slider_wear(ctx, item)
    assert wear.figures["depth per cycle"][0] == pytest.approx(3e-10)
    assert wear.cycles[0] == pytest.approx(0.2e-3 / 3e-10)
    assert pin.slider_pressure(ctx, item).reserve[0] == pytest.approx(40e6 / 150e3)
    # P = 0.3*30*0.1 = 0.9 W; A = 8 w L + 6 w^2 = 2.2e-3 m2; rise = 40.91 K
    assert pin.slider_heat(ctx, item).reserve[0] == pytest.approx(33 / 40.909, rel=1e-4)


def test_joints_with_the_same_materials_share_the_wear_rate():
    load = steady("j", [100, 0, 0, 0, 0, 0], spin=2 * np.pi, n=401)
    lib = Library()
    table = lib.pair
    tenfold = spread(2e-14, 2e-15, 2e-13)
    lib.pair = lambda a, b, how="dry": replace(table(a, b, how), wear_rate=tenfold)
    ctx = context(load, samples=400, library=lib)
    first, key = ctx.wear_rate(iface(), "steel", "plastic")
    other = replace(iface(), joint="k")
    second, same = ctx.wear_rate(other, "steel", "plastic")
    assert key == same == "steel on plastic.wear_rate"
    assert first[0] == second[0] == 2e-14
    ratio = np.quantile(second / first, [0.05, 0.95])
    # Two independent scatters of 1.5 each.
    assert ratio == pytest.approx([1.5 ** -(2**0.5), 1.5 ** (2**0.5)], rel=0.1)
