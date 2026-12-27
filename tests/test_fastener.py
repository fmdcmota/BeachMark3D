import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.fastener import (
    POWER_SCREW,
    PRESS_FIT,
    SCREW,
    press_slip,
    press_split,
    screw_backdrive,
    screw_bending,
    screw_fatigue,
    screw_loosening,
    screw_overload,
    screw_strip,
    thread_pressure,
    thread_wear,
)
from beachmark3d.model import Interface
from beachmark3d.results import MissingInput, NotAssessed


def iface(kind, materials, options=None, **dims):
    return Interface("j", kind, {k: exact(v) for k, v in dims.items()}, materials, options or {})


def ctx_for(item, wrench, spin=0.0, slip=0.0, library=None, **kw):
    return context(steady("j", wrench, spin, slip), library=library, interfaces=(item,), **kw)


def screw(materials=None, options=None, **dims):
    mats = materials or {"screw": "steel", "nut": "steel"}
    return iface("screw", mats, options, **dims)


def test_screw_published_stress_area_and_nasa_strip():
    # M10x1.5: At = 57.99 mm2 (Roymech thread tables), coarse pitch from the table.
    item = screw(d=0.010, length=0.010)
    ctx = ctx_for(item, [0, 0, 5000, 0, 0, 0])
    m = screw_overload(ctx, item)
    assert m.figures["stress area"][0] == pytest.approx(57.99e-6, rel=1e-4)
    assert m.reserve[0] == pytest.approx(350e6 * 57.99e-6 / 5000, rel=1e-3)
    assert "coarse pitch" in ctx.sampler.records["j.pitch"].value.source
    # NASA RP-1228: pi dm L/3 * 0.577 Sy, dm = 10 - 0.649519*1.5 = 9.02572 mm.
    strip = np.pi * 9.02572e-3 * 0.010 / 3 * 0.577 * 350e6
    assert screw_strip(ctx, item).reserve[0] == pytest.approx(strip / 5000, rel=1e-4)


def test_screw_shear_preload_and_pull():
    item = screw(d=0.010, length=0.010, preload=10000, count=2, pitch=0.0015)
    ctx = ctx_for(item, [4000, 0, 6000, 0, 0, 0])
    k = screw_overload(ctx, item).reserve[0]
    # At reserve: (10000 + 3000 k)^2 + 3 (2000 k)^2 = (350e6 * 57.99e-6)^2.
    assert np.hypot(10000 + 3000 * k, np.sqrt(3) * 2000 * k) == pytest.approx(20296.5, rel=1e-3)
    away = screw(options={"pull": "negative"}, d=0.010, length=0.010)
    assert screw_strip(ctx_for(away, [0, 0, 6000, 0, 0, 0]), away).reserve[0] == np.inf


def test_printed_nut_takes_layer_ratio_unless_layers_cross_the_axis():
    item = screw({"screw": "steel", "nut": "plastic"}, d=0.008, length=0.016)
    ctx = ctx_for(item, [0, 0, 1000, 0, 0, 0])
    # dm = 8 - 0.649519*1.25 = 7.18810 mm; 0.577 * 40 MPa * 0.5 layer ratio.
    full = np.pi * 7.18810e-3 * 0.016 / 3 * 0.577 * 40e6
    m = screw_strip(ctx, item)
    assert m.reserve[0] == pytest.approx(0.5 * full / 1000, rel=1e-4)
    assert any("layer" in s for s in m.limits)
    for body in ctx.mech.bodies.values():
        body.build_dir = np.array([0.0, 0.0, 1.0])
    assert screw_strip(ctx, item).reserve[0] == pytest.approx(full / 1000, rel=1e-4)


def test_missing_preload_unusual_size_loosening_and_bending():
    item = screw(d=0.008, length=0.01)
    ctx = ctx_for(item, [100, 0, 1000, 5, 0, 0])
    assert isinstance(screw_fatigue(ctx, item), NotAssessed)
    assert screw_loosening(ctx, item) is None  # shear is steady
    assert "bent" in screw_bending(ctx, item).reason  # 5 N m > 0.05 * 1000 N * 8 mm
    ctx.motion.reaction["j"][:, 36:, 0] = -100
    assert isinstance(screw_loosening(ctx, item), NotAssessed)
    odd = screw(d=0.0074, length=0.01)
    with pytest.raises(MissingInput) as err:
        screw_overload(ctx_for(odd, [0, 0, 1, 0, 0, 0]), odd)
    assert err.value.needs == ["j.pitch"]
    assert len(SCREW) == 5


def test_screw_fatigue_with_preload():
    item = screw(d=0.010, length=0.010, preload=10000)
    ctx = ctx_for(item, [0, 0, 0, 0, 0, 0], life=1e6)  # 1e6 cycles of 1 s
    ctx.motion.reaction["j"][:, :36, 2] = 4000
    # amp = 3 * 2000 N / At, mean = 2000 N / At, preload = 10000 N / At.
    at = 57.99e-6
    k = (1 - 10000 / at / 450e6) / (6000 / at / 220e6 + 2000 / at / 450e6)
    m = screw_fatigue(ctx, item)
    assert m.reserve[0] == pytest.approx(k, rel=1e-3)
    assert (m.reserve[0] < 1) == (m.cycles[0] < ctx.cycles_wanted)


def power(options=None, **dims):
    return iface("power_screw", {"screw": "steel", "nut": "steel"}, options, **dims)


def test_power_screw_published_thread_is_not_self_locking():
    # GCU power screw tutorial Q1: d 24, pitch 4, two starts, F 6 kN, mu 0.073.
    # Lead angle 6.60 deg exceeds the friction angle, so the thread alone runs back.
    item = power({"must_hold": "yes"}, d=0.024, pitch=0.004, lead=0.008, length=0.03)
    ctx = ctx_for(item, [0, 0, 6000, 0, 0, 0], library=Library(mu=0.073))
    m = screw_backdrive(ctx, item)
    slope = 8 / (np.pi * 22)
    assert np.degrees(np.arctan(slope)) == pytest.approx(6.60, abs=0.01)
    assert m.reserve[0] == pytest.approx(0.073 / np.cos(np.radians(15)) / slope)
    assert m.kind == "function" and m.reserve[0] < 1 and m.cycles[0] == 0
    assert screw_backdrive(ctx, power(d=0.024, lead=0.008, length=0.03)) is None


def test_power_screw_pressure_wear_and_buckling():
    item = power(d=0.010, lead=0.002, length=0.015)
    ctx = ctx_for(item, [0, 0, 500, 0, 0, 0], spin=2 * np.pi, life=1000.0)
    # dm = 9 mm; p = 2F/(pi dm L).
    area = np.pi * 0.009 * 0.015 / 2
    assert thread_pressure(ctx, item).figures["pressure"][0] == pytest.approx(500 / area)
    # One turn per cycle along the helix; k = 2e-14 m2/N; limit p/8 = 0.25 mm.
    slide = np.hypot(np.pi * 0.009, 0.002)
    depth = 2e-14 * 500 * slide / area
    m = thread_wear(ctx, item)
    assert m.cycles[0] == pytest.approx(0.25e-3 / depth)
    assert m.reserve[0] == pytest.approx(m.cycles[0] / 1000)
    # The same wear when the screw sits on the sliding joint: 2 mm of travel is one turn.
    sliding = ctx_for(item, [0, 0, 500, 0, 0, 0], slip=0.002, life=1000.0)
    assert thread_wear(sliding, item).cycles[0] == pytest.approx(m.cycles[0])
    assert isinstance(POWER_SCREW[2](ctx, item), NotAssessed)
    long = power(d=0.010, lead=0.002, length=0.015, free_length=0.3)
    # Core 7.546 mm, K = 1: Euler pi^2 E I / L^2.
    core = 0.010 - 1.226869 * 0.002
    euler = np.pi**2 * 205e9 * np.pi * core**4 / 64 / 0.3**2
    ctx = ctx_for(long, [0, 0, 500, 0, 0, 0])
    assert POWER_SCREW[2](ctx, long).reserve[0] == pytest.approx(euler / 500)


def test_press_fit_lame_by_hand():
    pom = plastic("pom", E=2.8e9, nu=0.38)
    pin = steel(E=210e9, nu=0.3)
    lib = Library(pin, pom, mu=0.2)
    mats = {"shaft": "steel", "hub": "pom"}
    size = dict(d=0.008, hub_od=0.016, length=0.010, interference=0.05e-3)
    # (do^2+d^2)/(do^2-d^2) = 5/3; p = 0.05 / (8 * ((5/3+0.38)/2800 + 0.7/210000)) = 8.51 MPa;
    # hoop 14.19 MPa; torque 1.71 N m; axial 428 N.
    item = iface("press_fit", mats, relaxation=1.0, **size)
    ctx = ctx_for(item, [0, 0, 428, 0, 0, 0], library=lib)
    slip = press_slip(ctx, item)
    assert slip.figures["pressure"][0] == pytest.approx(8.51e6, rel=1e-3)
    assert slip.reserve[0] == pytest.approx(1.0, rel=2e-3)
    torque = ctx_for(item, [0, 0, 0, 0, 0, 1.71], library=lib)
    assert press_slip(torque, item).reserve[0] == pytest.approx(1.0, rel=3e-3)
    split = press_split(ctx, item)
    assert split.figures["hoop stress"][0] == pytest.approx(14.19e6, rel=1e-3)
    mises = np.sqrt(14.19**2 + 14.19 * 8.51 + 8.51**2) * 1e6
    assert split.reserve[0] == pytest.approx(40e6 * 0.5 / mises, rel=1e-3)
    # By default a plastic hub keeps half the grip, but splits at the full pressure.
    loose = iface("press_fit", mats, **size)
    ctx = ctx_for(loose, [0, 0, 428, 0, 0, 0], library=lib)
    assert press_slip(ctx, loose).reserve[0] == pytest.approx(0.5, rel=2e-3)
    assert press_split(ctx, loose).reserve[0] == pytest.approx(split.reserve[0])
    with pytest.raises(MissingInput):
        press_slip(ctx, iface("press_fit", mats, d=0.008, hub_od=0.016, length=0.01))
    assert len(PRESS_FIT) == 2
