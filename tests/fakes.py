"""Small stand-ins, so each module can be tested without the others."""

from __future__ import annotations

import numpy as np

from beachmark3d.checks.base import Context
from beachmark3d.materials import Material, Pair
from beachmark3d.model import Body, Duty, Interface, Joint, Mechanism, Origin, Value
from beachmark3d.results import Motion
from beachmark3d.sampling import Sampler


def exact(nominal: float, unit: str = "") -> Value:
    return Value(nominal, unit, Origin.USER, "test")


def spread(nominal: float, low: float, high: float, unit: str = "") -> Value:
    return Value(nominal, unit, Origin.TABLE, "test", low, high)


def plastic(name: str = "plastic", **props: float) -> Material:
    base = dict(
        density=1240.0,
        E=3e9,
        nu=0.35,
        yield_strength=40e6,
        ultimate=50e6,
        fatigue_1e6=10e6,
        fatigue_slope=8.0,
        layer_ratio=0.5,
        max_temp=328.15,
    )
    return Material(name, "polymer", True, {k: exact(v) for k, v in (base | props).items()})


def steel(name: str = "steel", **props: float) -> Material:
    base = dict(
        density=7850.0,
        E=205e9,
        nu=0.29,
        yield_strength=350e6,
        ultimate=450e6,
        fatigue_1e6=220e6,
        fatigue_slope=10.0,
        max_temp=573.15,
    )
    return Material(name, "metal", False, {k: exact(v) for k, v in (base | props).items()})


class Library:
    """Knows `plastic` and `steel`; plastic on steel has friction 0.3, wear 2e-14 m2/N."""

    def __init__(self, *materials: Material, mu: float = 0.3, wear: float = 2e-14):
        self.materials = {m.name: m for m in (materials or (plastic(), steel()))}
        self.mu, self.wear = mu, wear

    def get(self, name):
        return self.materials.get(name)

    def pair(self, a, b, lubrication="dry"):
        if a in self.materials and b in self.materials:
            return Pair(a, b, lubrication, exact(self.mu), exact(self.wear, "mm3/N/m"))
        return None


def steady(
    joint: str,
    wrench,
    spin: float = 0.0,
    slip: float = 0.0,
    *,
    n: int = 1,
    steps: int = 72,
    period: float = 1.0,
) -> Motion:
    """One joint between `base` and `arm`, with a constant load on the child."""
    time = np.arange(steps) * period / steps
    turn = spin * time
    c, s, o, i = np.cos(turn), np.sin(turn), np.zeros(steps), np.ones(steps)
    rot = np.stack([c, -s, o, s, c, o, o, o, i], axis=-1).reshape(steps, 3, 3)
    still = np.broadcast_to(np.eye(3), (steps, 3, 3)).copy()
    pos = np.stack([o, o, slip * time], axis=-1)
    load = np.broadcast_to(np.asarray(wrench, float), (n, steps, 6)).copy()
    return Motion(
        time=time,
        period=period,
        drive=turn,
        pos={"base": np.zeros((steps, 3)), "arm": pos},
        rot={"base": still, "arm": rot},
        joint_pos={joint: pos},
        joint_rot={joint: still},
        reaction={joint: load},
        spin={joint: np.full(steps, spin)},
        slip={joint: np.full(steps, slip)},
        mesh_force={},
        effort=np.zeros((n, steps)),
        jammed=np.zeros((n, steps), bool),
        determinate={},
    )


def context(
    motion: Motion,
    *,
    life: float = 3600.0,
    samples: int = 0,
    library=None,
    interfaces: tuple[Interface, ...] = (),
) -> Context:
    """A context around `motion`, with `life` seconds wanted."""
    joints = {j: Joint(j, "revolute", "base", "arm") for j in motion.reaction}
    mech = Mechanism(
        "test",
        bodies={"base": Body("base", "plastic"), "arm": Body("arm", "plastic")},
        joints=joints,
        interfaces={i.joint: i for i in interfaces},
        duty=Duty(exact(life, "h"), exact(295.15, "degC")),
    )
    return Context(mech, motion, Sampler(samples), library or Library())


def every_mode(ranking) -> dict:
    """Every result by its id: those of whether it works, and those in the ranking."""
    checks = ranking.works.checks if ranking.works else []
    stops = [m for c in checks for m in (c.mode, *c.also)]
    return {m.id: m for m in [*stops, *(s.mode for s in ranking.standings)]}
