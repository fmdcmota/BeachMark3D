"""The hinged lid example, worked by hand.

The hinge line is world x, the hinges are at x = -a and +a, and the lid opens by the
angle q from the +y direction towards +z. Two revolute hinges hold the lid more often
than needed. For a rigid lid on two equal bushes of length L, each spread along its pin
(sideways stiffness k, tilting stiffness k L^2 / 12), a force F and a moment N about the
middle of the hinge line give, at the hinge at x = xi (y and z components):

    D = 2 (a^2 + L^2 / 12)
    R = -F / 2 - xi (N_z, -N_y) / D        force on the lid
    M = -(L^2 / 12) N / D                  tilting moment on the lid

With L = 0 this is the usual "moments about the other hinge".
"""

from pathlib import Path

import numpy as np
import pytest

from beachmark3d import report
from beachmark3d.api import analyse

EXAMPLE = Path(__file__).parents[1] / "examples" / "hinged_lid"
JOINTS = ("hinge_left", "hinge_right")

A, L, D_PIN = 0.070, 0.012, 0.003  # half the hinge spacing, bush length, pin
MASS, COM = 0.116, 0.060  # kg, m from the hinge line
HANDLE_X, HANDLE_Y = 0.060, 0.120
PULL, SIDE = 4.0, 3.0  # N, against the motion and along the hinge line
MU = 0.4  # PLA on steel, the table's nominal value
I_XX = MASS * 0.120**2 / 12  # kg m2, a slab 120 mm deep
STEPS, STROKE = 72, 2.0


def _by_hand():
    """Loads at each step: radial force and tilting moment by hinge, and drive torque."""
    w = np.pi / STROKE
    t = np.arange(STEPS) * 2 * STROKE / STEPS
    half = np.radians(100) / 2
    q = half * (1 - np.cos(w * t))
    qd, qdd = half * w * np.sin(w * t), half * w**2 * np.cos(w * t)
    way = np.sign(np.where(np.abs(qd) < 1e-9, 0.0, qd))
    zero = np.zeros(STEPS)

    radial = np.stack([zero, np.cos(q), np.sin(q)], axis=1)
    tangent = np.stack([zero, -np.sin(q), np.cos(q)], axis=1)
    com = COM * radial
    handle = HANDLE_Y * radial + [HANDLE_X, 0, 0]
    acc = COM * (qdd[:, None] * tangent - (qd**2)[:, None] * radial)
    at_com = MASS * (np.array([0, 0, -9.80665]) - acc)  # weight and inertia
    at_handle = -PULL * way[:, None] * tangent + [SIDE, 0, 0]

    force = at_com + at_handle
    moment = np.cross(com, at_com) + np.cross(handle, at_handle)
    moment[:, 0] -= I_XX * qdd

    spread = 2 * (A**2 + L**2 / 12)
    loads, friction = {}, zero.copy()
    for name, x in zip(JOINTS, (-A, A), strict=True):
        r = -force / 2 - x * np.stack([zero, moment[:, 2], -moment[:, 1]], axis=1) / spread
        r[:, 0] = 0
        m = -(L**2 / 12) * moment / spread
        m[:, 0] = 0
        loads[name] = r, m
        # A loose pin rubs on the friction circle, one force at each end of the bush.
        couple = np.cross([1, 0, 0], m) / L
        ends = sum(np.linalg.norm(r / 2 + s * couple, axis=1) for s in (-1, 1))
        friction += D_PIN / 2 * (MU / np.hypot(1, MU) * ends + MU * SIDE / 2)
    drive = -moment[:, 0] + way * friction
    return loads, drive, force, moment


@pytest.fixture(scope="module")
def run():
    return analyse(EXAMPLE / "main.asm.txt", EXAMPLE / "loadcase.toml", samples=50)


def test_radial_force_on_each_hinge(run):
    motion = run[0].motion
    loads, _, force, moment = _by_hand()
    for name, x in zip(JOINTS, (-A, A), strict=True):
        got = np.linalg.norm(motion.reaction[name][0, :, :2], axis=1)
        assert got.max() == pytest.approx(np.linalg.norm(loads[name][0], axis=1).max(), rel=2e-3)
        # Moments about the other hinge, which ignores the bushes' own tilting stiffness.
        fy = -force[:, 1] / 2 - x * moment[:, 2] / (2 * A**2)
        fz = -force[:, 2] / 2 + x * moment[:, 1] / (2 * A**2)
        assert got.max() == pytest.approx(np.hypot(fy, fz).max(), rel=0.02)
    peak = {n: np.linalg.norm(loads[n][0], axis=1).max() for n in JOINTS}
    assert peak["hinge_right"] > 1.5 * peak["hinge_left"]


def test_drive_torque_with_pin_friction(run):
    ctx = run[0]
    _, drive, _, _ = _by_hand()
    assert np.abs(ctx.motion.effort[0]).max() == pytest.approx(np.abs(drive).max(), rel=3e-3)


def test_bush_pressure(run):
    ranking = run[1]
    loads, _, _, _ = _by_hand()
    for name in JOINTS:
        r, m = loads[name]
        edge = 6 * np.cross([1, 0, 0], m) / L
        worst = max(np.linalg.norm(r + s * edge, axis=1).max() for s in (-1, 1))
        mode = next(s.mode for s in ranking.standings if s.mode.id == f"{name}.bush_pressure")
        assert mode.reserve[0] == pytest.approx(10e6 / (worst / (D_PIN * L)), rel=5e-3)


def test_what_statics_fixes_and_what_it_does_not(run):
    ctx, ranking = run
    motion = ctx.motion
    for name in JOINTS:
        det = motion.determinate[name]
        assert (det.radial, det.axial, det.moment) == (False, False, False)

    # Along the pins only the total is fixed: it equals the side pull in every sample,
    # while the share of each hinge moves with the stiffnesses.
    side = next(x for x in ctx.mech.loads if x.name == "cord side pull")
    pull = ctx.sampler.draw("load.cord side pull", side.size)
    axial = [motion.reaction[n][:, :, 2] for n in JOINTS]
    np.testing.assert_allclose(axial[0] + axial[1], -pull[:, None] * np.ones(STEPS), rtol=1e-6)
    np.testing.assert_allclose(axial[0][0], -SIDE / 2, rtol=1e-6)
    assert np.ptp(axial[0][:, 0] / pull) > 0.2

    rows = report.to_dict(ctx, ranking)["loads"]["joints"]
    shared = {row["joint"] for row in rows if not row["unique"] and "not unique" in row["note"]}
    assert shared == set(JOINTS)
    assert motion.determinate["hinge_right"].spread > 0.1
