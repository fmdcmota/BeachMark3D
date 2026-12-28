"""Ball joints: a spatial four-bar against its closed form, and the checks by hand."""

import math

import numpy as np
import pytest
from fakes import exact
from rigs import body

from beachmark3d.checks import ball
from beachmark3d.checks.base import Context
from beachmark3d.checks.run import run_checks
from beachmark3d.library import Library
from beachmark3d.model import Drive, Duty, Frame, Interface, Joint, Load, Mechanism
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

CRANK, ROCKER = 0.03, 0.04
# The crank turns about z at the origin, the rocker about x at D: the planes are skew.
D = np.array([0.04, 0.1, 0.0])
B0, C0 = np.array([CRANK, 0.0, 0.0]), D + np.array([0.0, 0.0, ROCKER])
ROD = float(np.linalg.norm(C0 - B0))
ABOUT_X = np.array([[0.0, 0, 1], [1, 0, 0], [0, 1, 0]])


def four_bar(**sizes):
    mech = Mechanism("rssr")
    mech.bodies.update(crank=body("crank"), rod=body("rod", B0), rocker=body("rocker", D))
    mech.joints.update(
        a=Joint("a", "revolute", "world", "crank"),
        b=Joint("b", "ball", "crank", "rod", Frame(B0), Frame()),
        c=Joint("c", "ball", "rocker", "rod", Frame(C0 - D), Frame(C0 - B0), closure=True),
        d=Joint("d", "revolute", "world", "rocker", Frame(D, ABOUT_X), Frame(rot=ABOUT_X)),
    )
    mech.drive = Drive("a", speed=2 * np.pi)
    mech.duty = Duty(exact(3600.0), exact(295.15))
    mech.gravity = np.zeros(3)
    push = dict(kind="moment", direction="against_motion", vector=np.zeros(3))
    mech.loads = [Load("work", "rocker", exact(2.0), **push)]
    dims = {k: exact(v) for k, v in sizes.items()}
    mech.interfaces["b"] = Interface("b", "ball_joint", dims, {"ball": "steel", "socket": "PLA"})
    return mech


def rocker_angle(crank):
    """|C - B| = ROD, with C = D + ROCKER (0, -sin f, cos f), solved for f."""
    b = CRANK * np.stack([np.cos(crank), np.sin(crank), 0 * crank], axis=1)
    off = D - b
    y, z = off[:, 1], off[:, 2]
    right = (ROD**2 - np.sum(off**2, axis=1) - ROCKER**2) / (2 * ROCKER)
    # -y sin f + z cos f = right
    r, shift = np.hypot(y, z), np.arctan2(y, z)
    both = np.stack([np.arccos(right / r) - shift, -np.arccos(right / r) - shift])
    both = np.angle(np.exp(1j * both))
    return both[np.argmin(np.abs(both[:, 0])), :]


def test_the_rocker_moves_as_the_closed_form_says():
    mech = four_bar()
    motion = solve(mech, Sampler(0), Library.load(), steps=72)
    up = motion.rot["rocker"][:, :, 2]
    np.testing.assert_allclose(np.arctan2(-up[:, 1], up[:, 2]), rocker_angle(motion.drive), 1e-7)


def test_pressure_tilt_and_pull_by_hand():
    mech = four_bar(d=0.008, swing=1.0, pull_out=50.0)
    lib = Library.load()
    motion = solve(mech, Sampler(0), lib, steps=72)
    modes, missed = run_checks(Context(mech, motion, Sampler(0), lib))
    found = {m.id: m for m in modes}
    force = np.linalg.norm(motion.reaction["b"][0, :, :3], axis=1).max()
    p = found["b.pressure"].figures["peak pressure"][0]
    assert p == pytest.approx(6 * force / (math.pi * 0.008**2))
    # The crank's z and the rod's: the rod does not turn about its own line, so it only tips.
    assert found["b.swing"].figures["largest tilt"][0] == pytest.approx(
        ball.tilt(Context(mech, motion, Sampler(0), lib), "b").max()
    )
    assert "b.wear" in found
    assert any("Friction" in m.title for m in missed if m.where == "b")


def test_peak_pressure_adds_up_to_the_force():
    d, p0 = 0.01, ball.peak_pressure(100.0, 0.01)
    a = np.linspace(0, math.pi / 2, 20001)
    along = p0 * np.cos(a) * np.cos(a) * 2 * math.pi * (d / 2) ** 2 * np.sin(a)
    assert np.trapezoid(along, a) == pytest.approx(100.0, rel=1e-6)
