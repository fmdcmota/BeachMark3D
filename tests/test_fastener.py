import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d import api
from beachmark3d.checks.base import Context
from beachmark3d.checks.fastener import (
    POWER_SCREW,
    PRESS_FIT,
    SCREW,
    press_shaft,
    press_slip,
    press_split,
    screw_backdrive,
    screw_bending,
    screw_buckling,
    screw_core,
    screw_fatigue,
    screw_loosening,
    screw_overload,
    screw_shear_fatigue,
    screw_strip,
    thread_pressure,
    thread_wear,
)
from beachmark3d.model import Body, Drive, Duty, Interface, Joint, Load, Mechanism
from beachmark3d.results import MissingInput, NotAssessed
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve


def iface(kind, materials, options=None, **dims):
    return Interface("j", kind, {k: exact(v) for k, v in dims.items()}, materials, options or {})


def ctx_for(item, wrench, spin=0.0, slip=0.0, library=None, **kw):
    ctx = context(steady("j", wrench, spin, slip), library=library, interfaces=(item,), **kw)
    if item.kind == "power_screw":
        ctx.mech.joints["j"].kind = "cylindrical"  # turns, and passes on the axial force
    return ctx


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
    # Tightening torque 10000 * (0.16*1.5 + 0.58*0.14*9.02572) = 9729.0 N mm, ds = 8.59271 mm,
    # tau = 16 T / (pi ds^3) = 78.10 MPa; half remains, as a force 39.05 * 57.99 = 2264.5 N.
    # At reserve: (10000 + 3000 k)^2 + 3 (2000 k)^2 + 3 * 2264.5^2 = (350e6 * 57.99e-6)^2.
    assert (10000 + 3000 * k) ** 2 + 3 * (2000 * k) ** 2 + 3 * 2264.5**2 == pytest.approx(
        20296.5**2, rel=1e-3
    )
    # The base pushes the child along +z, so the child is being pressed onto it.
    away = screw(options={"pull": "positive"}, d=0.010, length=0.010)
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
    assert len(SCREW) == 6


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
    assert m.kind == "works" and m.reserve[0] < 1 and m.cycles[0] == 0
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
    # Core 7.546 mm, K = 1, L = 0.3 m: slenderness 159.0. Steel 205 GPa and Sy 350 MPa give
    # lambda = 2.09, and curve c (0.49) Phi = 3.15, chi = 0.182: 63.9 MPa on 44.7 mm2.
    ctx = ctx_for(long, [0, 0, 500, 0, 0, 0])
    assert POWER_SCREW[2](ctx, long).reserve[0] == pytest.approx(2843 / 500, rel=2e-3)


def lift(where, lead_from="load case"):
    """A 200 N nut hung on a T10 screw of 8 mm lead, with the screw interface on `where`."""
    joints = [
        Joint("turn", "revolute", "world", "screw"),
        Joint("ride", "prismatic", "world", "nut", follows="turn", ratio=0.008 / (2 * np.pi)),
    ]
    dims = {"d": 0.010, "pitch": 0.002, "length": 0.020, "friction": 0.2}
    dims = {k: exact(v) for k, v in dims.items()}
    if lead_from == "load case":
        dims["lead"] = exact(0.008)
    elif lead_from == "screw joint":
        joints[0].lead = 0.008 / (2 * np.pi)
    mats = {"screw": "steel", "nut": "plastic"}
    screw = Interface(where, "power_screw", dims, mats, {"must_hold": "yes"})
    mech = Mechanism(
        "lift",
        bodies={n: Body(n, "plastic", com=np.zeros(3)) for n in ("screw", "nut")},
        joints={j.name: j for j in joints},
        drive=Drive("turn", speed=2 * np.pi, effort=exact(0.3)),
        interfaces={where: screw},
        loads=[
            Load("weight", "nut", exact(200), direction="with_world", vector=np.array([0, 0, -1.0]))
        ],
        duty=Duty(exact(3600), exact(295.15)),
    )
    lib = Library(steel(), plastic(yield_strength=20e6))
    return Context(mech, solve(mech, Sampler(0), lib), Sampler(0), lib)


# "follows": the design only ties the nut's travel to the turn
@pytest.mark.parametrize("lead_from", ["load case", "screw joint", "follows"])
@pytest.mark.parametrize("where", ["turn", "ride"])
def test_power_screw_on_either_joint(where, lead_from):
    ctx = lift(where, lead_from)
    item = ctx.mech.interfaces[where]
    # dm = 9 mm: p = 2*200/(pi 9e-3 0.02) = 0.7074 MPa, 20/0.7074 = 28.27.
    assert thread_pressure(ctx, item).reserve[0] == pytest.approx(28.27, rel=1e-3)
    # 0.2/cos 15 = 0.20706 against 8/(9 pi) = 0.28294.
    assert screw_backdrive(ctx, item).reserve[0] == pytest.approx(0.7318, rel=1e-3)
    # The motor pays for the thread: lead angle 15.79 deg, friction angle 11.70 deg,
    # 200 x 4.5e-3 x tan 27.49 deg = 0.4684 N m.
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(0.4684, rel=1e-3)


def test_power_screw_with_no_way_to_the_axial_force_is_not_assessed():
    item = power({"must_hold": "yes"}, d=0.010, lead=0.008, length=0.02, free_length=0.3)
    ctx = context(steady("j", [0] * 6, spin=1.0), interfaces=(item,))  # only turns, untied
    for check in POWER_SCREW:
        with pytest.raises(MissingInput, match="axial force"):
            check(ctx, item)


def test_press_fit_lame_by_hand():
    pom = plastic("pom", E=2.8e9, nu=0.38)
    pin = steel(E=210e9, nu=0.3)
    lib = Library(pin, pom, mu=0.2)
    mats = {"shaft": "steel", "hub": "pom"}
    size = dict(d=0.008, hub_od=0.016, length=0.010, interference=0.05e-3)
    size |= dict(roughness_shaft=0, roughness_hub=0)  # smoothing has its own test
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
    assert len(PRESS_FIT) == 3


def test_press_fit_shaft_yields_before_the_hub():
    lib = Library(plastic("pla", E=2300e6, nu=0.36, yield_strength=51e6), steel(E=205e9, nu=0.29))
    size = dict(d=0.010, hub_od=0.020, length=0.015, interference=0.2e-3)
    item = iface("press_fit", {"shaft": "pla", "hub": "steel"}, **size)
    ctx = ctx_for(item, [0, 0, 0, 0, 0, 1], library=lib)
    # s = 5/3; p = 0.2 / (10 x ((5/3 + 0.29)/205000 + 0.64/2300)) = 69.5 MPa. The printed
    # shaft is only squeezed, so its layers do not matter: it takes 51 MPa.
    mode = press_shaft(ctx, item)
    assert mode.figures["pressure"][0] == pytest.approx(69.5e6, rel=1e-3)
    assert mode.reserve[0] == pytest.approx(51 / 69.5, rel=1e-3)
    assert mode.part == "shaft" and mode.id == "j.shaft_yield"
    # A shaft material with no yield strength is not a pass.
    del lib.materials["pla"].props["yield_strength"]
    with pytest.raises(MissingInput):
        press_shaft(ctx, item)


def test_screw_fatigue_counts_every_load_peak():
    item = screw(d=0.010, length=0.010, preload=10000)
    runs = []
    for period, peaks in ((1.0, 5), (0.2, 1)):
        motion = steady("j", [0, 0, 0, 0, 0, 0], steps=100, period=period)
        turn = 2 * np.pi * peaks * np.arange(100) / 100
        motion.reaction["j"][..., 2] = 6000 * (1 - np.cos(turn))
        ctx = context(motion, life=1e7, interfaces=(item,))
        m = screw_fatigue(ctx, item)
        runs.append((m.reserve[0], m.cycles[0] * period))
    assert runs[0] == pytest.approx(runs[1])
    assert runs[0][0] < 1


def test_tightening_torsion_yields_a_screw_that_tension_alone_would_not():
    # M8x1.25, yield 370 MPa, 11.5 kN preload and 1 kN load.
    lib = Library(steel(yield_strength=370e6))
    item = screw(d=0.008, length=0.01, preload=11500)
    ctx = ctx_for(item, [0, 0, 1000, 0, 0, 0], library=lib)
    # At = pi/4 6.827257^2 = 36.6085 mm2, sigma = 314.13 MPa. d2 = 7.188101 mm,
    # T = 11500 (0.16*1.25 + 0.58*0.14*7.188101) = 9012.2 N mm, tau = 16 T/(pi ds^3) = 144.23.
    tight = np.hypot(314.13, np.sqrt(3) * 144.23)  # 401.3 MPa
    m = screw_overload(ctx, item)
    assert m.figures["tightening stress"][0] == pytest.approx(tight * 1e6, rel=1e-4)
    assert m.reserve[0] == pytest.approx(370 / tight, rel=1e-4)
    assert m.reserve[0] < 1 and m.cycles[0] == 0
    lower = next(f for f in m.fixes if f.parameter == "j.preload")
    assert (lower.change, lower.unit) == ("decrease", "N")
    # 11500 * 0.75 * 370 / 401.34 = 7951 N, rounded down to three figures.
    assert lower.to == 7950


def test_screw_shear_fatigue_only_when_a_changing_shear_slips_the_joint():
    held = screw(d=0.010, length=0.010, preload=10000)
    # Friction 0.2 on 10 kN carries 2 kN.
    ctx = ctx_for(held, [3000, 0, 0, 0, 0, 0])
    assert screw_shear_fatigue(ctx, held) is None  # steady
    ctx.motion.reaction["j"][:, :36, 0] = 0
    assert "slips" in screw_shear_fatigue(ctx, held).reason
    ctx.motion.reaction["j"][..., 0] *= 0.5
    assert screw_shear_fatigue(ctx, held) is None  # 1.5 kN is carried by friction
    bare = screw(d=0.010, length=0.010)
    assert screw_shear_fatigue(ctx, bare).needs == ("j.preload",)


def test_power_screw_core_takes_torque_and_compression():
    item = power(d=0.010, lead=0.002, length=0.015)
    lib = Library(steel(yield_strength=370e6), mu=0.15)
    ctx = ctx_for(item, [0, 0, 13000, 0, 0, 0], library=lib)
    # mu/cos 15 = 0.15529; dm = 9 mm; T = 13000*4.5 (2 + pi*0.15529*9)/(pi*9 - 0.15529*2)
    # = 13372 N mm. Core 7.54626 mm: sigma = 290.66, tau = 158.49, von Mises 399.8 MPa.
    m = screw_core(ctx, item)
    assert m.id == "j.screw_core"
    assert m.figures["torque"][0] == pytest.approx(13.372, rel=1e-3)
    assert m.reserve[0] == pytest.approx(370 / 399.8, rel=1e-3)


def test_suggestions_round_in_the_direction_of_the_change():
    pom = plastic("pom", E=2.8e9, nu=0.38, yield_strength=5e6)
    lib = Library(steel(), pom)
    mats = {"shaft": "steel", "hub": "pom"}
    item = iface("press_fit", mats, d=0.008, hub_od=0.016, length=0.01, interference=7e-6)
    ctx = ctx_for(item, [0, 0, 1, 0, 0, 0], library=lib)
    m = press_split(ctx, item)
    (fix,) = m.fixes
    exact_size = 0.007 * m.reserve[0] / 1.5
    assert fix.to <= exact_size < fix.to * 1.01


def test_plastic_hub_on_metal_shaft_warns_about_heat():
    lib = Library(steel(), plastic("pom"))
    mats = {"shaft": "steel", "hub": "pom"}
    size = dict(d=0.008, hub_od=0.016, length=0.01)
    # 88e-6 * 8 mm * 30 K = 0.02112 mm, 42% of 0.05 mm and more than 0.02 mm.
    for interference, lost in ((0.05e-3, "42%"), (0.02e-3, "all")):
        item = iface("press_fit", mats, interference=interference, **size)
        ctx = ctx_for(item, [0, 0, 100, 0, 0, 0], library=lib)
        assert any(f"take away {lost} of" in s for s in press_slip(ctx, item).limits)


def bolted_bar(folder, mirrored, exchanged):
    """A bar screwed to the base, out along +x, with a block on its far end."""

    def part(name, **frames):
        z = "-1, 0, 0" if mirrored else "1, 0, 0"
        lines = [
            f" frame {key} = place(origin: [{at}], z: [{z}], x: [0, 1, 0])\n"
            for key, at in frames.items()
        ]
        text = f'partdown 3\npart "{name}" {{\n material "mild steel"\n{"".join(lines)}}}\n'
        (folder / f"{name}.part").write_text(text, encoding="utf-8")

    part("base", axis="0, 0, 200 mm", seat="0, 0, 0")
    part("wheel", shaft="0, 0, 0")
    part("bar", left="0, 0, 0", right="100 mm, 0, 0")
    part("block", seat="0, 0, 0")
    ends = "bar.left, base.seat" if exchanged else "base.seat, bar.left"
    lines = [f' use {n} = part("{n}.part")' for n in ("base", "wheel", "bar", "block")]
    lines += [
        " joint hub = revolute(base.axis, wheel.shaft, same_way: true, free: true)",
        f" joint fix1 = fixed({ends}, same_way: true)",
        " joint fix2 = fixed(bar.right, block.seat, same_way: true)",
    ]
    design = folder / "main.asm"
    design.write_text("\n".join(['partdown 3\nassembly "A" {', *lines, "}"]), encoding="utf-8")
    return design


def screwed(folder, pull, force, mirrored=False, exchanged=False, **load):
    # The first part named in the screwed joint is the one that stands still.
    body = "base" if exchanged else "block"
    case = dict(
        drive=dict(joint="hub", speed="60 rpm"),
        duty=dict(life="1000 h"),
        gravity=False,
        load=[dict(name="load", body=body, force=force, direction=[1, 0, 0], **load)],
        joint=dict(
            fix1=dict(
                type="screw",
                d="6 mm",
                length="10 mm",
                preload="0 N",
                pull=pull,
                screw="mild steel",
                nut="mild steel",
            )
        ),
    )
    design = api.read_design(bolted_bar(folder, mirrored, exchanged))
    _, ranking = api.analyse_mechanism(design, case, samples=0, steps=16)
    modes = {s.mode.id: s.mode for s in ranking.standings}
    return modes["fix1.screw_overload"]


@pytest.mark.parametrize("exchanged", [False, True])
@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("towards_x", [1, -1])
@pytest.mark.parametrize("pull", ["positive", "negative"])
def test_pull_is_the_way_the_second_part_is_pulled_along_the_joint_axis(
    tmp_path, pull, towards_x, mirrored, exchanged
):
    held = [[0, towards_x], [1, towards_x]]
    mode = screwed(tmp_path, pull, "800 N", mirrored, exchanged, schedule=held)
    axis = -1 if mirrored else 1
    stretched = towards_x * axis == (1 if pull == "positive" else -1)
    at = np.pi / 4 * (6e-3 - 0.938194 * 1e-3) ** 2
    assert mode.figures["stress"][0] == pytest.approx(800 / at if stretched else 0, abs=1e3)
    said = next(s for s in mode.limits if s.startswith(f'pull = "{pull}"'))
    second, first = ("base", "bar") if exchanged else ("bar", "base")
    way = axis * (1 if pull == "positive" else -1)
    assert f"while {second} is pulled from {first} along [{way}, 0, 0]" in said
    assert ("Most tension: 800 N" if stretched else "never pulls that way") in said


def test_a_reversing_load_counts_the_side_that_pull_names(tmp_path):
    swing = [[0.0, -0.4], [0.25, -0.8], [0.5, 1.0], [0.75, 0.2], [1.0, -0.4]]
    mode = screwed(tmp_path, "positive", "800 N", schedule=swing)
    assert mode.figures["stress"][0] == pytest.approx(39.76e6, rel=1e-3)


def test_starts_take_the_thread_factor_too():
    # M8, preload 5 kN (136.6 MPa on 36.6 mm2), a steady 8 kN (218.6 MPa) while running.
    # A start is preload to preload + 218.6: mean 245.9, amplitude 3 x 109.3 = 327.9 MPa.
    # 360 000 starts: allowed 220 x 0.36^-0.1 = 243.6, reserve 1 / (327.9/243.6 + 245.9/450).
    item = screw(d=0.008, length=0.010, preload=5000)
    ctx = ctx_for(item, [0, 0, 8000, 0, 0, 0], life=360000)
    ctx.mech.duty.starts = 3600.0
    assert screw_fatigue(ctx, item).reserve[0] == pytest.approx(0.528, rel=2e-3)


def test_press_fit_loses_interference_to_roughness():
    # Jönköping, shaft-hub joints: 60 mm, 23 um, Rz 4 and 6.3 um leaves 14.8 um and 650 N m
    # (DIN 7190: 0.8 times the sum). https://mechanics.ju.se/MachineElements/shaft-hub.html
    lib = Library(steel(E=210e9, nu=0.3), mu=0.15)
    mats = {"shaft": "steel", "hub": "steel"}
    size = dict(d=0.06, hub_od=0.118, length=0.04, interference=23e-6)
    item = iface("press_fit", mats, roughness_shaft=4e-6, roughness_hub=6.3e-6, **size)
    ctx = ctx_for(item, [0, 0, 0, 0, 0, 650], library=lib)
    assert press_slip(ctx, item).reserve[0] == pytest.approx(1.0, rel=2e-3)
    # not typed: it is assumed, listed among the inputs, and takes some grip away
    plain = iface("press_fit", mats, **size)
    mode = press_slip(ctx_for(plain, [0, 0, 0, 0, 0, 650], library=lib), plain)
    assert {"j.roughness_shaft", "j.roughness_hub"} <= set(mode.inputs)
    assert mode.reserve[0] == pytest.approx(1012.6 * (23 - 0.8 * 12.6) / 23 / 650, rel=2e-3)
    # all of it lost is no grip, in words, even where nothing tries to turn it
    rough = iface("press_fit", mats, roughness_shaft=20e-6, roughness_hub=20e-6, **size)
    mode = press_slip(ctx_for(rough, [0] * 6, library=lib), rough)
    assert mode.reserve[0] == 0
    assert any("no grip" in line for line in mode.limits)


def test_a_column_is_not_taken_as_straight():
    # Jönköping, buckling, example 1: a pinned S355 tube of 707.5 mm2 carries 170 kN at
    # slenderness 75 and 58 kN at 150 (Eurocode 3, curve a, 0.21; Euler gives 260 and 65).
    # https://mechanics.ju.se/SolidMechanics/Buckling.html
    lib = Library(steel(E=210e9, yield_strength=355e6))
    core = 0.012 - 1.226869 * 0.00175
    for slender, load in ((75, 170.5e3), (150, 57.9e3)):
        size = dict(d=0.012, lead=0.00175, length=0.02, free_length=slender * core / 4)
        for typed, factor in (({"imperfection": 0.21}, 1.0), ({}, 0.9)):
            item = power(**size, **typed)
            item.dims["pitch"] = exact(0.00175)
            mode = screw_buckling(ctx_for(item, [0, 0, 1000, 0, 0, 0], library=lib), item)
            stress = mode.figures["critical stress"][0]
            if typed:
                assert stress * 707.5e-6 == pytest.approx(load, rel=3e-3)
            else:  # not typed: a solid section, which is taken more carefully
                assert stress * 707.5e-6 < factor * load
