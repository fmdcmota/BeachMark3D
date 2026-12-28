from dataclasses import replace

import numpy as np
import pytest
from fakes import Library, context, exact, plastic, spread, steady, steel

from beachmark3d.checks import pin
from beachmark3d.checks.run import _geometry
from beachmark3d.materials import Pair
from beachmark3d.model import Interface, Joint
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


def conducting(**props):
    return Library(plastic(conductivity=0.13, **props), steel(conductivity=51.0))


def test_heat_from_a_metal_pin():
    # d = 6 mm, L = 8 mm, k = 0.13, h = 10, pin held 4 mm (half the bush) in plastic.
    # bush side: ln3/(2 pi 0.13 0.008) = 168.12 K/W, A = 3 pi d L + 2 pi d^2
    #   = 6.7858e-4 m2 gives 147.37 K/W, R1 = 315.49
    # pin side: ln3/(2 pi 0.13 0.004) = 336.25, A = 4.5239e-4 m2 gives 221.05, R2 = 557.30
    # R = 1/(1/R1 + 1/R2) = 201.45 K/W
    # P = 0.3/sqrt(1.09) x 30 N x 2 pi x 3 mm/s = 0.16249 W; rise = 32.733 K
    mode = run(pin.overheating, iface(d=6e-3), [30, 0, 0, 0, 0, 0], library=conducting())
    assert mode.figures["temperature rise"][0] == pytest.approx(32.733, rel=1e-4)
    assert mode.reserve[0] == pytest.approx(33 / 32.733, rel=1e-4)
    assert np.isinf(mode.cycles[0])
    # 1.5 needs 22 K: R = 135.40, so 1/R1 = 1/135.40 - 1/557.30, R1 = 178.85 K/W.
    # At L = 15.5 mm R1 = 86.78 + 91.15 = 177.93, at 15 mm 89.67 + 93.61 = 183.3.
    (fix,) = mode.fixes
    assert (fix.parameter, fix.to) == ("j.length", 15.5)
    hot = run(pin.overheating, iface(d=6e-3), [300, 0, 0, 0, 0, 0], library=conducting(), life=60.0)
    assert hot.reserve[0] < 1
    assert hot.cycles[0] < 60  # fewer than wanted, although warm-up is 600 s
    # 300 N is beyond any length: the pin side and 5 L together give too little
    (fix,) = hot.fixes
    assert (fix.change, fix.now, fix.to) == ("replace", None, None)


def test_heat_from_a_plastic_pin():
    # no heat leaves through the pin: A = 3 pi d L + 4 pi d^2 = 9.0478e-4 m2
    # R = 168.12 + 110.52 = 278.64 K/W; rise = 0.16249 x 278.64 = 45.276 K
    item = iface(d=6e-3)
    item.materials["pin"] = "plastic"
    mode = run(pin.overheating, item, [30, 0, 0, 0, 0, 0], library=conducting())
    assert mode.figures["temperature rise"][0] == pytest.approx(45.276, rel=1e-4)


def test_heat_with_an_unknown_holder():
    class Unnamed(Library):
        def get(self, name):
            return None if name == "resin" else super().get(name)

    lib = Unnamed(plastic(conductivity=0.13), steel(conductivity=51.0))
    motion = steady("j", [30, 0, 0, 0, 0, 0], spin=RPM60)
    item = iface(d=6e-3)
    ctx = context(motion, interfaces=(item,), library=lib)
    ctx.mech.bodies["arm"].material = "resin"
    mode = pin.overheating(ctx, item)
    assert mode.figures["temperature rise"][0] == pytest.approx(32.733, rel=1e-4)
    assert any("holds the pin" in text for text in mode.limits)
    with pytest.raises(MissingInput):  # no conductivity
        run(pin.overheating, iface(), [30, 0, 0, 0, 0, 0])


def test_pv_and_speed():
    with pytest.raises(MissingInput):  # this plastic has no PV limit
        run(pin.pv, iface(), [30, 0, 0, 0, 0, 0])
    lib = Library(plastic(pv_limit=1e5, speed_limit=0.3), steel())
    mode = run(pin.pv, iface(), [30, 0, 0, 0, 0, 0], library=lib)
    assert mode.reserve[0] == pytest.approx(1e5 / (30 / 4e-5 * 0.0157080), rel=1e-4)
    assert mode.limits == []
    # v = 2 pi x 2.5 mm/s = 0.0157 m/s, above a limit of 0.01
    lib = Library(plastic(pv_limit=1e5, speed_limit=0.01), steel())
    (note,) = run(pin.pv, iface(), [30, 0, 0, 0, 0, 0], library=lib).limits
    assert "0.0157 m/s" in note and "0.01 m/s" in note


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
    # P = 0.3*30*0.1 = 0.9 W; A = 8 w L + 6 w^2 = 2.2e-3 m2 gives 45.455 K/W,
    # the wall 1/(12 x 0.13 x 0.02) = 32.051 K/W; rise = 0.9 x 77.506 = 69.755 K
    ctx = context(motion, interfaces=(item,), library=conducting())
    assert pin.slider_heat(ctx, item).reserve[0] == pytest.approx(33 / 69.755, rel=1e-4)


def test_a_soft_rail_is_crushed_before_a_hard_runner():
    # The same 150 kPa on both faces: 40 MPa for the plastic rail, 350 MPa for the steel runner.
    materials = {"runner": "steel", "rail": "plastic"}
    item = Interface("j", "slider", {"width": exact(10e-3), "length": exact(20e-3)}, materials)
    ctx = context(steady("j", [30, 0, 0, 0, 0, 0], slip=0.1), interfaces=(item,))
    mode = pin.slider_pressure(ctx, item)
    assert mode.reserve[0] == pytest.approx(40e6 / 150e3)
    assert mode.title == "rail is crushed by the slider" and mode.part == "base"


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


def test_fatigue_counts_every_swing():
    # The load swings once per 1 s cycle, or 20 times in a cycle of 20 s: the same thing.
    wave = 30 * np.cos(2 * np.pi * np.arange(72) / 72)
    results = []
    for repeats in (1, 20):
        motion = steady("j", [0, 0, 0, 0, 0, 0], steps=72 * repeats, period=float(repeats))
        motion.reaction["j"][..., 0] = np.tile(wave, repeats)
        item = iface(support="single")
        results.append((pin.pin_fatigue(context(motion, interfaces=(item,)), item), repeats))
    (once, _), (many, period) = results
    # 10.267 MPa fully reversed, 3600 cycles, as in the pin stress test above
    assert many.reserve[0] == pytest.approx(386.144 / 10.2674, rel=1e-3)
    assert many.reserve[0] == pytest.approx(once.reserve[0])
    assert many.cycles[0] * period == pytest.approx(once.cycles[0])


def test_thrust_is_not_passed():
    assert run(pin.pin_thrust, iface(), [30, 0, 1.4, 0, 0, 0]) is None  # under 5% of 30 N
    assert run(pin.pin_thrust, iface(), [0, 0, 0.05, 0, 0, 0]) is None  # under 0.1 N
    found = run(pin.pin_thrust, iface(), [0, 0, 500, 0, 0, 0])
    assert found.where == "j" and "500 N" in found.reason


def test_the_weaker_surface_counts():
    # plastic pin in a steel bush: 30 N/(5 mm x 8 mm) = 0.75 MPa against 40 MPa
    item = iface()
    item.materials = {"pin": "plastic", "bush": "steel"}
    mode = run(pin.bush_pressure, item, [30, 0, 0, 0, 0, 0])
    assert mode.reserve[0] == pytest.approx(40 / 0.75)
    assert (mode.title, mode.part) == ("pin is crushed by the bush", "arm")
    usual = run(pin.bush_pressure, iface(), [30, 0, 0, 0, 0, 0])
    assert (usual.title, usual.part) == ("bush is crushed by the pin", "base")
    # the plastic's 328.15 K counts, not the steel's: room is 33 K
    hot = run(pin.overheating, item, [30, 0, 0, 0, 0, 0], library=conducting())
    assert hot.figures["highest service temperature"][0] == pytest.approx(328.15)


def test_the_plastic_side_wears():
    # plastic pin, d = L = 10 mm, 1000 N, one turn: a load still on the pin wears
    # 4 k F / L = 8e-9 m a cycle. Swept right round it, the mean of max(0, cos) is 1/pi.
    def turning(fixed_to, **materials):
        item = iface(d=10e-3, length=10e-3, pin_fixed_to=fixed_to)
        item.materials = materials
        return item

    load = [1000, 0, 0, 0, 0, 0]
    pla_pin = {"pin": "plastic", "bush": "steel"}
    still = run(pin.pin_wear, turning("parent", **pla_pin), load)
    swept = run(pin.pin_wear, turning("child", **pla_pin), load)
    assert still.figures["depth per cycle"][0] == pytest.approx(8e-9, rel=1e-6)
    ratio = still.figures["depth per cycle"][0] / swept.figures["depth per cycle"][0]
    assert ratio == pytest.approx(np.pi, rel=1e-3)
    assert (still.id, still.part) == ("j.pin_wear", "base")
    assert run(pin.bush_wear, turning("parent", **pla_pin), load) is None
    assert run(pin.pin_wear, iface(), load) is None  # steel pin in a plastic bush
    for name in ("plastic", "steel"):
        both = turning("parent", pin=name, bush=name)
        assert run(pin.pin_wear, both, load) and run(pin.bush_wear, both, load)


def sliding_pin(kind, wrench, slip):
    motion = steady("j", wrench, spin=RPM60, slip=slip)
    item = iface()
    ctx = context(motion, interfaces=(item,), library=conducting())
    ctx.mech.joints["j"].kind = kind
    return ctx, item


@pytest.mark.parametrize(
    "kind, load, speed",
    [
        # w r = 2 pi x 2.5 mm = 0.015708 m/s, sliding 0.1 m/s
        ("cylindrical", 30, np.hypot(0.015708, 0.1)),  # at right angles
        ("pin_slot", 30, 0.115708),  # on one wall of the slot they add
        ("pin_slot", -30, 0.084292),  # on the other they take away
    ],
)
def test_rubbing_of_a_pin_that_slides(kind, load, speed):
    wrench = [30, 0, 0, 0, 0, 0] if kind == "cylindrical" else [0, load, 0, 0, 0, 0]
    ctx, item = sliding_pin(kind, wrench, 0.1)
    # The library's mu is 0.3. On the round ram part of the 30 N is friction round the pin:
    # N = 30 / sqrt(1 + (0.3 x 0.015708 / speed)^2). In the slot N = 30 N.
    share = 0.015708 / speed if kind == "cylindrical" else 0.0
    power = 0.3 * 30 / np.hypot(1, 0.3 * share) * speed
    assert pin.overheating(ctx, item).figures["friction power"][0] == pytest.approx(power, rel=1e-5)
    # p0 = 4 x 30 / (pi d L) = 954.93 kPa, and the load is still on the pin's bush
    depth = pin.bush_wear(ctx, item).figures["depth per cycle"][0]
    assert depth == pytest.approx(2e-14 * 954.93e3 * speed, rel=1e-5)


def test_a_slider_in_a_slot_rubs_along_it():
    motion = steady("j", [9, 30, 0, 0, 0, 0], slip=0.5)  # 9 N along the slot is friction
    item = Interface(
        "j", "slider", {"width": exact(0.01), "length": exact(0.02)},
        {"runner": "plastic", "rail": "steel"},
    )  # fmt: skip
    ctx = context(motion, interfaces=(item,), library=conducting())
    ctx.mech.joints["j"].kind = "pin_slot"
    mode = pin.slider_heat(ctx, item)
    assert mode.figures["friction power"][0] == pytest.approx(0.3 * 30 * 0.5)


def test_slider_pressure_takes_the_weaker_face_in_every_sample():
    # Both faces nominally 40 MPa, each between 30 and 50: the lower of two draws counts.
    faces = [plastic(n) for n in ("a", "b")]
    for m in faces:
        m.props["yield_strength"] = spread(40e6, 30e6, 50e6)
    item = Interface(
        "j", "slider", {"width": exact(0.01), "length": exact(0.02)}, {"runner": "a", "rail": "b"}
    )
    motion = steady("j", [30, 0, 0, 0, 0, 0], n=2001)
    ctx = context(motion, interfaces=(item,), library=Library(*faces), samples=2000)
    mode = pin.slider_pressure(ctx, item)
    a, b = (ctx.prop(m, "yield_strength") for m in faces)
    np.testing.assert_allclose(mode.reserve, np.minimum(a, b) / 150e3)
    assert {"a.yield_strength", "b.yield_strength"} <= set(mode.inputs)


def fitted(clearance=0.1, **options):
    """A printed lever on a steel pin, the hole drawn `clearance` mm larger."""
    item = iface(**options)
    if clearance is not None:
        item.dims["clearance"] = exact(clearance * 1e-3)
    ctx = context(steady("j", [0] * 6), interfaces=(item,), samples=1000)
    ctx.mech.joints = {"j": Joint("j", "revolute", "base", "lever")}
    return ctx, item


@pytest.mark.parametrize(
    "clearance, reserve, tight, within", [(0.1, 2 / 3, 73, 4), (0.4, 8 / 3, 3, 2)]
)
def test_printed_hole_on_a_steel_pin(clearance, reserve, tight, within):
    mode = pin.fit(*fitted(clearance))
    assert mode.id == "j.fit" and mode.kind == "works" and mode.guessed
    assert mode.reserve[0] == pytest.approx(reserve)
    assert 100 * np.mean(mode.reserve < 1) == pytest.approx(tight, abs=within)


def test_tight_hole_is_said_and_fixed():
    mode = pin.fit(*fitted())
    assert (
        mode.say == "lever may not turn on its pin: 0.1 mm of play is drawn, "
        "and printing takes about 0.15 mm"
    )
    assert mode.fixes[0].to == pytest.approx(0.23)


def test_play_measured_on_the_parts_loses_nothing():
    mode = pin.fit(*fitted(clearance_of="parts"))
    assert np.all(np.isinf(mode.reserve)) and not mode.guessed
    assert pin.fit(*fitted(0.0, clearance_of="parts")).reserve[0] == 0


def test_given_print_loss_is_no_guess():
    ctx, item = fitted()
    item.dims["print_loss"] = exact(0.05e-3)
    mode = pin.fit(ctx, item)
    assert mode.reserve[0] == pytest.approx(2) and not mode.guessed


def test_drawn_play_is_used_and_said():
    ctx, item = fitted(None)
    item.drawn_clearance = exact(0.2e-3)
    mode = pin.fit(ctx, item)
    assert mode.reserve[0] == pytest.approx(4 / 3)
    assert "0.2 mm of play is drawn" in mode.say and "drawing" in mode.limits[0]


def test_no_clearance_is_one_line_that_is_minor():
    items = [replace(iface(), joint=name) for name in ("j", "k")]
    motion = steady("j", [0] * 6)
    ctx = context(motion, interfaces=items)
    ctx.mech.joints = {n: Joint(n, "revolute", "base", "lever") for n in ("j", "k")}
    modes, missed = [], []
    _geometry(ctx, modes, missed)
    (gap,) = missed
    assert not modes and gap.works and gap.minor and gap.needs == ("j.clearance", "k.clearance")


def test_the_printers_own_loss_takes_the_place_of_the_usual_one():
    ctx, item = fitted(0.4)
    ctx.mech.printer = {"one_side": spread(0.2e-3, 0.15e-3, 0.3e-3)}
    mode = pin.fit(ctx, item)
    assert mode.reserve[0] == pytest.approx(0.4 / 0.2)
    assert "gauge" in ctx.sampler.records["printing.one_side"].value.source
