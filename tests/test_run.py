import numpy as np
import pytest
from fakes import context, exact, steady

from beachmark3d.checks import run
from beachmark3d.model import Body, Drive, Gap, Interface, Joint, Member
from beachmark3d.results import Determinacy, MissingInput, Mode


def bore(ctx, item):
    """Pin shears."""
    ctx.dim(item, "d", "the pin diameter")


def press(ctx, item):
    """Bush crushes.

    More text.
    """
    ctx.dim(item, "d", "the pin diameter")


def fine(ctx, item):
    """Bush wears."""
    one = np.full(ctx.sampler.n, 2.0)
    return Mode(f"{item.joint}.wear", item.joint, "bush", "wear", "bush wears", one, one, "t")


def nothing(ctx, item):
    """Never happens."""


def setup(monkeypatch, checks, **kw):
    monkeypatch.setattr(run, "_tables", lambda: {"plain_pin": checks, "screw": []})
    ctx = context(steady("j", [0] * 6), interfaces=(Interface("j", "plain_pin"),), **kw)
    ctx.mech.drive = Drive("j", speed=1.0, effort=exact(3.0, "N*m"))
    return ctx


def test_missing_inputs_are_merged_and_other_errors_propagate(monkeypatch):
    ctx = setup(monkeypatch, [bore, press, fine, nothing])
    ctx.motion.determinate["j"] = Determinacy(radial=False, spread=0.3)
    modes, missed = run.run_checks(ctx)
    at_j = [m for m in missed if m.where == "j"]
    assert [(m.title, m.needs) for m in at_j] == [("Pin shears; Bush crushes", ("j.d",))]
    wear = next(m for m in modes if m.id == "j.wear")
    assert "not fixed by equilibrium" in wear.limits[0]

    def broken(ctx, item):
        raise KeyError("bug")

    with pytest.raises(KeyError):
        run.run_checks(setup(monkeypatch, [broken]))


def test_stall_and_jam(monkeypatch):
    ctx = setup(monkeypatch, [], samples=2)
    motion = ctx.motion
    motion.effort = np.zeros((3, 72))
    motion.effort[:, 10] = -2.0  # peak 2 N m against 3 N m available
    motion.jammed = np.zeros((3, 72), bool)
    modes, _ = run.run_checks(ctx)
    assert [m.id for m in modes] == ["drive.stall"]
    assert modes[0].reserve == pytest.approx([1.5, 1.5, 1.5])
    assert np.all(np.isinf(modes[0].cycles)) and modes[0].fixes == []

    motion.jammed[2, 18] = True
    motion.effort[0, 10] = 2.5
    modes, _ = run.run_checks(ctx)
    stall, jam = modes
    # The jammed sample is a jam and not also a stall, so the real cause leads.
    assert list(stall.reserve[:2]) == pytest.approx([1.2, 1.5])
    assert np.isinf(stall.reserve[2])
    assert np.all(np.isinf(stall.cycles))
    assert stall.fixes[0].to == 3.8  # 1.5 * 2.5 = 3.75, rounded up
    assert list(jam.reserve) == [np.inf, np.inf, 0.0]
    assert jam.figures["first jammed position"] == (motion.drive[18], "deg")


def test_missing_motor_torque(monkeypatch):
    ctx = setup(monkeypatch, [])
    ctx.mech.drive = Drive("j", speed=1.0)
    modes, missed = run.run_checks(ctx)
    assert modes == []
    assert ("drive.motor_torque",) in [m.needs for m in missed]


def test_a_motor_that_slides_is_asked_for_a_force(monkeypatch):
    ctx = setup(monkeypatch, [])
    ctx.mech.joints["j"].kind = "prismatic"
    ctx.mech.drive = Drive("j", speed=1.0)
    _, missed = run.run_checks(ctx)
    assert ("drive.motor_force",) in [m.needs for m in missed]


def test_gears_that_nobody_described_are_listed(monkeypatch):
    ctx = setup(monkeypatch, [])
    ctx.mech.bodies["arm"].params["gear.teeth"] = 20.0
    _, missed = run.run_checks(ctx)
    (gears,) = [m for m in missed if m.title == "gear teeth"]
    assert "arm" in gears.reason and "[gear.NAME]" in gears.needs[0]


def test_everything_unchecked_is_listed(monkeypatch):
    def missing(ctx, item):
        """Link breaks."""
        raise MissingInput("no width", [f"{item.body}.width"])

    ctx = setup(monkeypatch, [])
    monkeypatch.setattr(run, "_tables", lambda: {"plain_pin": [], "link": [missing]})
    mech = ctx.mech
    for i in range(7):
        mech.joints[f"weld{i}"] = Joint(f"weld{i}", "fixed", "base", "arm")
    mech.joints["free"] = Joint("free", "revolute", "base", "arm")
    mech.joints["cam"] = Joint("cam", "rides", "base", "arm", closure=True)
    mech.bodies["world"] = Body("world")
    mech.members["arm"] = Member("arm", "link", "j", "free")
    mech.fits = [("pressed", "base", "arm")]
    mech.gaps = [Gap("cam", "curve not read"), Gap("elsewhere", "ignored")]
    _, missed = run.run_checks(ctx)
    got = {(m.where, m.title) for m in missed}
    assert got == {
        ("arm", "Link breaks"),
        ("free", "moving joint"),
        ("cam", "cam contact"),
        ("cam", "part of the design not used"),
        ("fixed joints", "strength of fixed joints"),
        ("base / arm", "pressed fit"),
        ("bodies", "strength of the parts themselves"),
        ("moving joints", "whether they can turn or slide freely"),
        ("drive", "whether the motor is fast enough"),
        ("drive", "whether it overheats"),
    }
    fixed = next(m for m in missed if m.where == "fixed joints")
    assert fixed.reason.endswith("weld3, weld4 and 2 more") and len(fixed.names) == 7
    bodies = next(m for m in missed if m.where == "bodies")
    assert bodies.reason.endswith("given for base")
