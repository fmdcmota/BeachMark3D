"""What the solver and the checks hand on.

Array axes: `n` samples (entry 0 is the nominal case), then `T` steps through one cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cached_property

import numpy as np

from .model import Value


def first_peak(values) -> int:
    """Where the largest value first comes. The two ends of a cycle are the same moment, and
    rounding, which differs from one processor to the next, must not choose between them."""
    top = np.max(values)
    if not np.isfinite(top):
        return int(np.argmax(values))
    size = np.max(np.abs(np.where(np.isfinite(values), values, 0.0)))
    return int(np.argmax(values >= top - 1e-9 * size))


class MissingInput(Exception):
    """A check needs something that neither the design nor the load case gives."""

    def __init__(self, reason: str, needs: list[str]):
        super().__init__(reason)
        self.reason = reason
        self.needs = needs


@dataclass(frozen=True)
class Determinacy:
    """Whether equilibrium alone fixes a joint's reactions.

    Where it does not, the split between joints depends on their stiffness, which is
    unknown, so the solver varies it between samples. `spread` is how far that moves the
    load on this joint, as a share of its peak load, 1 at most. It is often far too small
    to matter.
    """

    radial: bool = True
    axial: bool = True
    moment: bool = True
    spread: float = 0.0

    @property
    def fixed(self) -> bool:
        """Whether statics alone gives this joint's whole load."""
        return self.radial and self.axial and self.moment

    @property
    def matters(self) -> bool:
        return self.spread > 0.02

    @property
    def moves(self) -> str:
        return "as much as all of it" if self.spread > 0.995 else f"up to {self.spread:.0%}"


@dataclass(frozen=True)
class Applied:
    """A force and couple on one body that comes from no joint: a given load, a tooth
    force, or the body's weight and inertia. All in world axes."""

    name: str
    keys: tuple[str, ...]  # sampler keys it depends on
    point: np.ndarray  # (T, 3) where it acts
    force: np.ndarray  # (n, T, 3)
    couple: np.ndarray  # (n, T, 3)


@dataclass(frozen=True)
class Side:
    """One end of a belt, chain or rack."""

    joint: str  # the tied joint on this side
    joints: tuple[str, ...]  # those that hold the same part against the pull
    bodies: tuple[str, ...]


@dataclass(frozen=True)
class Pull:
    """A `follows` that passes on a drive, as a belt or rack does. Its force is unknown."""

    follower: str
    leader: str
    rack: bool  # one side slides
    sides: tuple[Side, ...]


@dataclass(frozen=True)
class Lock:
    """How near friction is to locking the mechanism."""

    factor: float  # times every friction coefficient at which it locks
    drive: float  # where it first does, rad or m
    joint: str  # the one with most friction in the effort just short of that
    tilting: bool  # a slider whose load is mostly from tilting


@dataclass(frozen=True)
class Unsized:
    """A guide whose friction hangs on a size that is not given, and could stop the machine."""

    joint: str
    key: str  # "length" or "width"
    locks: float | None  # friction locks it with a size under this, m
    stalls: float | None  # the motor cannot drive it with a size under this, m
    twist: float | None  # for a width: the largest twist about the slide, N m


@dataclass
class Motion:
    """One cycle of motion, and the loads at every joint."""

    time: np.ndarray  # (T,) s
    period: float  # s
    drive: np.ndarray  # (T,) driven coordinate, rad or m
    pos: dict[str, np.ndarray]  # body -> (T, 3) origin in the world
    rot: dict[str, np.ndarray]  # body -> (T, 3, 3)
    joint_pos: dict[str, np.ndarray]  # joint -> (T, 3) child frame origin in the world
    joint_rot: dict[str, np.ndarray]  # joint -> (T, 3, 3) parent-side joint axes
    # Force and moment on the child at the child frame origin, in the joint's axes:
    # (n, T, 6) as Fx Fy Fz Mx My Mz. This is everything the joint passes on: Mz and Fz
    # include friction, the motor's effort at the driven joint, and a `follows` coupling.
    # Only gear tooth forces are separate, in `mesh_force`.
    reaction: dict[str, np.ndarray]
    spin: dict[str, np.ndarray]  # joint -> (T,) child relative to parent about z, rad/s
    slip: dict[
        str, np.ndarray
    ]  # joint -> (T,) child relative to parent, along z or in a slot along x, m/s
    # gear mesh -> (n, T) normal tooth force, N. The sign says which flank carries it.
    mesh_force: dict[str, np.ndarray]
    effort: np.ndarray  # (n, T) torque or force needed at the drive
    jammed: np.ndarray  # (n, T) bool: friction locks the mechanism here
    determinate: dict[str, Determinacy]
    applied: dict[str, list[Applied]] = field(default_factory=dict)  # by body
    notes: list[str] = field(default_factory=list)
    path: object = field(default=None, repr=False)  # solver.Path, to solve again with other loads
    # nut joint -> (n, T) the force along its axis through the screw thread, N. Unlike the
    # joint's own Fz it leaves out the guide friction and a drive on the sliding joint.
    # joint -> (T,) angle or travel as followed from the design, whole turns and all
    angles: dict[str, np.ndarray] = field(default_factory=dict)
    thread_force: dict[str, np.ndarray] = field(default_factory=dict)
    # (turning joint, sliding joint) of each screw that no joint is seen to hold along its
    # axis, so that the thrust is in no joint's load
    unheld: list[tuple[str, str]] = field(default_factory=list)
    pulls: list[Pull] = field(default_factory=list)
    load: np.ndarray | None = None  # (T, 6G) the nominal load on the parts, without friction
    # joint, gear mesh or "drive" -> (what, why): its peak load is not known
    unsure: dict[str, tuple[str, str]] = field(default_factory=dict)
    beyond: dict[str, str] = field(default_factory=dict)  # joint -> how it passes its limit
    # The ends of a sweep, solved by themselves: every array as above, one entry per end.
    ends: Motion | None = None
    # Where the motion sets off from rest, with the friction of rest, and the ends of a sweep
    # with the drive stopped there. Both only where the motor is checked against them.
    start: Motion | None = None
    holds: Motion | None = None
    # Why the parts carry no known load: the SolveError. Loads and effort are then all zero.
    blocked: Exception | None = None
    # Where the drive cannot go all the way: (low, high) it gets to, (from, to) asked.
    reach: tuple[float, float, float, float] | None = None
    dead: tuple[float, ...] = ()  # drive positions of the dead points that a load pushes into
    friction_power: dict[str, np.ndarray] = field(default_factory=dict)  # joint -> (T,) W
    # "weight", "inertia", "load NAME" or "friction at JOINT" -> (T,) its part of the nominal
    # effort. Together they are the effort.
    parts: dict[str, np.ndarray] = field(default_factory=dict)
    mu: dict[str, np.ndarray] = field(default_factory=dict)  # joint -> (n,) friction coefficient
    frictionless: list[str] = field(default_factory=list)  # joints that move under load without
    lock: Lock | None = None  # None where nothing locks it at 1.5 times the friction
    unsized: list[Unsized] = field(default_factory=list)

    @cached_property
    def peaks(self) -> Motion:
        """The steps with the ends of a sweep in their places, to find the largest loads in.

        Its steps are not equal, so nothing is averaged, summed or counted over it except
        the swings of a load.
        """
        ends = self.ends
        if ends is None:
            return self
        order = np.argsort(np.concatenate([self.time, ends.time]), kind="stable")

        def join(a, b, axis=0):
            return np.take(np.concatenate([a, b], axis), order, axis)

        def each(name, axis=0):
            other = getattr(ends, name)
            return {k: join(v, other[k], axis) for k, v in getattr(self, name).items()}

        angles = each("angles")
        applied = {
            body: [
                replace(
                    a,
                    point=join(a.point, b.point),
                    force=join(a.force, b.force, 1),
                    couple=join(a.couple, b.couple, 1),
                )
                for a, b in zip(acts, ends.applied[body], strict=True)
            ]
            for body, acts in self.applied.items()
        }
        return replace(
            self,
            angles=angles,
            time=join(self.time, ends.time),
            drive=join(self.drive, ends.drive),
            effort=join(self.effort, ends.effort, 1),
            jammed=join(self.jammed, ends.jammed, 1),
            applied=applied,
            **{
                n: each(n)
                for n in ("pos", "rot", "joint_pos", "joint_rot", "spin", "slip", "parts")
            },
            **{n: each(n, 1) for n in ("reaction", "mesh_force", "thread_force")},
            ends=None,
        )

    @property
    def beside(self) -> np.ndarray:
        """For each entry of `peaks`, the step it is, or for an end the step next to it."""
        steps = np.arange(len(self.time))
        if self.ends is None:
            return steps
        off = np.abs(self.ends.time[:, None] - self.time[None]) % self.period
        near = np.minimum(off, self.period - off).argmin(axis=1)
        order = np.argsort(np.concatenate([self.time, self.ends.time]), kind="stable")
        return np.concatenate([steps, near])[order]


@dataclass(frozen=True)
class Suggestion:
    """A change that would move a failure further away. Sizes are in `unit`."""

    parameter: str  # e.g. "crank_pin.length"
    change: str  # increase, decrease or replace
    now: float | None
    to: float | None
    unit: str
    why: str
    result: str = ""  # what happened when it was tried on the whole mechanism
    # The reserve before and after that trial, and what `result` says beyond the two.
    tried: tuple[float, float, str] | None = None


@dataclass
class Mode:
    """One way that one thing can fail, in every sample.

    `reserve` is the common currency: the factor by which the loads could be multiplied
    before this failure happens within the wanted life. Below 1 it fails. `cycles` is
    when: 0 means on the first cycle, inf means never at this load.
    """

    id: str  # "<where>.<mode>", unique
    where: str  # joint, body, gear mesh or contact
    part: str  # the part that gives way
    kind: str  # overload, fatigue, wear, heat, function, or works: then the machine does not work
    title: str  # "bush wears past its limit"
    reserve: np.ndarray  # (n,)
    cycles: np.ndarray  # (n,)
    method: str  # formula and where it is from
    figures: dict[str, tuple[float, str]] = field(default_factory=dict)  # name -> (SI, unit)
    limits: list[str] = field(default_factory=list)  # why the formula may not hold here
    inputs: list[str] = field(default_factory=list)  # sampler keys it used
    fixes: list[Suggestion] = field(default_factory=list)
    # What was missing from the calculation. A pass is then not reported, only this.
    partial: NotAssessed | None = None
    # For fatigue: the harm of a load goes with this power of it. It joins the jobs of a machine.
    exponent: float | np.ndarray = 0.0
    # For the kind "works" only.
    say: str = ""  # its clause in the verdict, "friction locks it at 72 deg"
    at: tuple[float, str, str] | None = None  # where in the motion: SI value, unit, joint
    guessed: bool = False  # it rests on a default nobody confirmed, so alone it cannot say no
    said: str = ""  # the finding in a sentence, where the title and figures do not say it
    doubt: str = ""  # what a guessed failure takes for granted, "if it stops there"
    note: str = ""  # a sentence that a verdict which says it works adds
    # For parts that hit: {t: share of the cycle, parts: [(body, point in it, m)], drawn}
    meet: dict | None = None
    # A cut through a part: {body, at, loops: [(k, 3)]}, in the body's own axes, m.
    cut: dict | None = None


@dataclass(frozen=True)
class NotAssessed:
    """A result, not an omission: this could fail and nobody has checked it."""

    where: str
    title: str
    reason: str
    needs: tuple[str, ...] = ()
    names: tuple[str, ...] = ()  # the parts or joints it is about, where `where` is a group
    loads_missing: bool = False  # a load is left out, so other results may be wrong too
    works: bool = False  # without it nobody can say whether the machine works
    minor: bool = False  # or only that this was not looked at, while the rest can be said
    # Set where nobody looked at whether parts run into each other: who does or could not,
    # for the first sentence of a verdict to say.
    unseen: str = ""
    lacks: str = ""  # the file of a part that the design lacks
    undecided: str = ""  # "it" or "them": joints that nobody settled, so the test is without them
    # Set where something about the motor was not given: what a verdict that says it works
    # has to take for granted, "is fast enough".
    cond: str = ""
    note: str = ""  # a sentence that the verdict adds, on what the gap is about


Range = tuple[float, float, float]  # 5th percentile, median, 95th percentile


@dataclass
class Standing:
    """Where one failure mode comes in the ranking. Shares are of all the samples."""

    mode: Mode
    # Where most samples fail: it fails first. Where most last: nothing fails, and it has the
    # lowest reserve.
    lead_share: float
    fail_share: float  # it fails within the wanted life
    reserve: Range
    life: Range  # running time until it fails, s; may be inf


@dataclass
class Influence:
    """How much one input matters to the ranking."""

    key: str
    value: Value
    shift: float  # 0 to 1: how far the outcome moves between its low and high thirds
    # In each of those thirds: the mode that leads, and the share in which something fails.
    leads_if_low: str = ""
    leads_if_high: str = ""
    fails_if_low: float = 0.0
    fails_if_high: float = 0.0


@dataclass(frozen=True)
class Check:
    """One result about whether the machine works, as the verdict sees it."""

    mode: Mode
    state: str  # fails, close or passes
    share: float  # samples in which it fails
    reserve: Range
    said: str  # why, as a clause of a sentence
    also: tuple[Mode, ...] = ()  # alike results at other places, told in the same clause


@dataclass(frozen=True)
class Works:
    state: str  # no, barely, unknown or yes
    verdict: str
    share: float  # samples in which something stops it, guessed results left out
    checks: list[Check]  # the worst first
    lead: Check | None  # the one the verdict names
    gaps: list[NotAssessed]  # what was not checked and bears on whether it works
    once: bool = False  # the ranking holds only once it has been made to move


@dataclass
class Ranking:
    verdict: str  # one or two plain sentences
    confidence: str  # clear, leaning, too close to call, or nominal values only
    survive_share: float | None  # nothing fails within the wanted life. None: not ranked
    standings: list[Standing]  # most likely first failure first
    influences: list[Influence]  # every input used, the most influential first
    not_assessed: list[NotAssessed]
    # When the failure the verdict names happens, in the samples where it is the first, s.
    # None where the verdict gives no time.
    first_after: Range | None = None
    close: bool = False  # no failure leads clearly, so the verdict names the first two
    down: str = ""  # how the answer changes if down is not where it was assumed to be
    note: str = ""  # why nothing is ranked
    works: Works | None = None
