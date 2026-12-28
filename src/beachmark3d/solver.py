"""Motion through one cycle, the reaction at every joint and the effort at the drive.

The equations of motion are J^T lam = M a + gyroscopic - external - friction, where lam
is what each constraint row puts on the child. Where equilibrium does not fix lam, it is
the one of least complementary energy: the answer for rigid parts on elastic joints.
"""

from __future__ import annotations

import math
import zlib
from copy import copy
from dataclasses import dataclass, replace
from fractions import Fraction

import numpy as np

from .checks import belt, helical, spring, worm
from .checks.base import SLIDING, drawn_face, end_forces, face_radius
from .checks.base import friction as friction_of
from .kinematics import (
    Linkage,
    SolveError,
    Stuck,
    move,
    nut_lead,
    own_nuts,
    screw_hub,
    screw_nuts,
    thread_problem,
)
from .model import GROUND, Mechanism, Origin, Value
from .results import (
    Applied,
    Determinacy,
    Lock,
    MissingInput,
    Motion,
    Pull,
    Side,
    Unsized,
    first_peak,
)
from .sampling import Sampler

__all__ = ["Path", "SolveError", "Stuck", "Undriven", "blocked", "solve", "trace"]

DRAWS = 16  # stiffness draws besides the nominal equal one
MOST_TURNS = 200  # of the drive, in one cycle of a geared mechanism
PER_TURN = 24  # steps for each turn of the fastest shaft, where that is not too many
MOST_STEPS = 4  # times the steps asked for
SHARPEST = 1000  # steps a cycle that may be taken to follow a schedule, or 4 times those asked
NEAR_PEAK = 0.02  # of a schedule's largest value: how near a step comes to each peak and dip
NEAR_MEAN = 0.05  # and how near the mean over the steps comes to that of the schedule
LENGTH = 0.01  # m, engaged length of a joint that gives none
LIKELY = 0.02  # m, what a guide of unknown length is taken to be to size up a twist
SMALL_TWIST = 0.1  # of the side load: a twist that adds less than this is not asked about
PLAIN = 30  # plain steps tried on the friction before following it up from zero
STILL = 1e-9  # m/s or rad/s: slower than this is rounding, not motion
LOCK = 1e4  # friction this many times the frictionless loads means it has locked
DEAD = 1e-3  # a balance this near to singular, against its usual, is a dead point
SCREEN = 64  # samples that pick the worst places to start from, for all the others
ROUGHER = 1.5  # times the friction: how far above it a lock is looked for
HANGS = 0.2  # a peak that changes by this share with the steps half a step on depends on them
SHIFT = 0.49  # of a step: half, but not so as to land right on a round angle
CREEP = 1e-3  # speed at an end of a sweep, of the largest: it only says which way
BEARING_MU = Value(0.002, "", Origin.DEFAULT, "rolling bearing friction", 0.0015, 0.003)
ROLES = {
    "plain_pin": ("pin", "bush"),
    "slider": ("runner", "rail"),
    "power_screw": ("screw", "nut"),
}


class Undriven(SolveError):
    """Nothing drives the output, or nothing holds a part that carries a load."""

    def __init__(self, message: str, parts: str = ""):
        super().__init__(message)
        self.parts = parts  # those that carry the load
        self.path: Path | None = None


@dataclass
class Path:
    """How the parts move, which the loads and most sizes have no part in."""

    link: Linkage
    cycle: dict
    svd: tuple
    rank: np.ndarray
    dead: list  # (step nearest, drive coordinate, row multipliers, motion) at each dead point
    ends: Path | None = None  # the ends of a sweep, which no step falls on
    starts: Path | None = None  # where the motion sets off from rest, once it is wanted
    holds: Path | None = None  # the ends of a sweep with the drive stopped there
    shifted: Path | None = None  # the same cycle half a step on, once it is wanted

    def of(self, mech: Mechanism) -> Path:
        """The same motion for a mechanism that differs only in what does not move it."""
        link = copy(self.link)
        link.mech, link.notes = mech, list(link.notes)
        return replace(self, link=link)


def trace(
    mech: Mechanism, steps: int = 72, shift: float = 0.0, alive=lambda done=0.0: None
) -> Path:
    """One full cycle, until every part is back where it began.

    `shift` moves the steps on by that share of a step, to see what hangs on where they fall.
    """
    link = Linkage(mech)
    link.alive = alive
    _check_drive_limit(mech)
    x = link.assemble()
    link.notes += link.open_loops()  # before anything moves the angles on from the closed design
    link.survey(x)
    turns = _turns(link)
    cycle = _cycle(link, _steps(link, steps, turns), turns, shift)
    # Tilting the teeth does not change which motions or self-stresses are possible.
    svd = np.linalg.svd(_tilted(link, cycle, np.ones(len(link.gears))))
    rank = (svd[1] > 1e-9 * svd[1][:, :1]).sum(axis=1)
    path = Path(link, cycle, svd, rank, [] if shift else _dead_points(link, cycle, rank))
    if not shift:
        path.ends = _ends(path)
    return path


def solve(
    mech: Mechanism,
    sampler: Sampler,
    library,
    steps: int = 72,
    path: Path | None = None,
    compare: bool = True,
    tell=None,
) -> Motion:
    """The motion through one cycle, with the loads for every sample.

    `path` is the motion of the same mechanism with other loads or sizes, if it is known.
    `compare` also solves half a step on, at nominal values, and says which peaks moved.
    """
    tell = tell or (lambda done: None)

    def alive(done=0.0):
        tell(0.45 * done)  # following the parts takes about as long as their loads

    path = path or trace(mech, steps, alive=alive)
    path.link.alive = alive  # the path may be that of an earlier solve
    try:
        if mech.output and mech.output.joint in loose_joints(path):
            raise Undriven(f"nothing drives {mech.output.joint}")
        part = 0.35 / (2 if path.ends else 1)  # the rest of the work is at rest, locks and steps
        loads = lambda done: tell(0.45 + part * done)  # noqa: E731
        motion = _solve(mech, sampler, library, path, tell=loads, whole=True)
        if path.ends:
            ends = lambda done: tell(0.45 + part * (1 + done))  # noqa: E731
            motion.ends = _solve(mech, sampler, library, path.ends, tell=ends)
    except Undriven as error:
        error.path = path
        raise
    _at_rest(motion, path, mech, sampler, library, lambda done: tell(0.8 + 0.15 * done))
    tell(0.95)
    motion.lock = _lock(mech, library, path) if motion.mu else None
    motion.unsized = _unsized(mech, library, path, motion)
    _past_limits(motion, path, mech)
    _at_dead_points(motion, path, mech)
    if compare:  # a trial of another size needs none of what follows
        _out_of_plane(motion, path.link)
        path.shifted = path.shifted or trace(mech, steps, SHIFT, alive)
        # The schedules are read as before: their peaks are on the steps already.
        path.shifted.cycle["fraction"] = path.cycle["fraction"]
        path.shifted.dead = path.dead
        _between_steps(motion, _solve(mech, Sampler(0), library, path.shifted), mech)
    return motion


def _at_rest(motion: Motion, path: Path, mech: Mechanism, sampler: Sampler, library, tell) -> None:
    """The loads to break away from rest and to stand at the ends, where the motor needs them."""
    drive = mech.drive
    if drive.effort is None:
        return
    path.starts = path.starts or _starts(path)
    if path.starts:
        starts = path.starts
        if drive.mode == "continuous" and sampler.n > SCREEN + 1:
            starts = _worst_places(mech, sampler.seed, library, starts)
        factor = sampler.draw("drive.static_friction", drive.static)
        start = lambda done: tell(done / 2)  # noqa: E731
        motion.start = _solve(mech, sampler, library, starts, factor, start)
    if drive.rated and drive.mode != "continuous":
        path.holds = path.holds or _holds(path)
        if path.holds:
            hold = lambda done: tell((1 + done) / 2)  # noqa: E731
            motion.holds = _solve(mech, sampler, library, path.holds, tell=hold)


def _worst_places(mech: Mechanism, seed: int, library, path: Path) -> Path:
    """The steps of `path` at which starting takes most, or friction locks, in a few samples.

    Solving every sample at every step would take as long again as the whole motion, and the
    samples agree on where the worst places are.
    """
    few = Sampler(SCREEN, seed)
    factor = few.draw("drive.static_friction", mech.drive.static)
    run = _solve(mech, few, library, path, factor)
    demand = np.where(run.jammed, np.inf, np.abs(run.effort))
    return _only(path, np.unique(np.argmax(demand, axis=1)))


def _only(path: Path, steps: np.ndarray) -> Path:
    """`path` at those steps alone."""
    cycle = path.cycle
    part = {k: v[steps] if isinstance(v, np.ndarray) else v for k, v in cycle.items()}
    part["refs"] = [cycle["refs"][t] for t in steps]
    part["screw_at"] = {i: at[steps] for i, at in cycle["screw_at"].items()}
    svd = tuple(x[steps] for x in path.svd)
    return Path(path.link, part, svd, path.rank[steps], path.dead)


def _lock(mech: Mechanism, library, path: Path) -> Lock | None:
    """How much rougher every joint could be before friction locks the mechanism."""

    def at(factor, smooth=None):
        held = mech
        if smooth in mech.interfaces:
            item = mech.interfaces[smooth]
            none = Value(0.0, "", Origin.DEFAULT, "made smooth to see what locks")
            item = replace(item, dims={**item.dims, "friction": none})
            held = replace(mech, interfaces={**mech.interfaces, smooth: item})
        run = _solve(held, Sampler(0), library, path, factor)
        if path.ends:
            run.ends = _solve(held, Sampler(0), library, path.ends, factor)
        return run.peaks

    locked = at(ROUGHER)
    if not locked.jammed.any():
        return None
    low, high, free = 0.0, ROUGHER, None
    while high - low > 0.01 * high and high > 0.01:
        factor = (low + high) / 2
        run = at(factor)
        if run.jammed.any():
            high, locked = factor, run
        else:
            low, free = factor, run
    if free is None:  # it locks however smooth the joints are: friction is not the cause
        return None
    t = first_peak(np.abs(free.effort[0]))
    rubbed = {
        k.removeprefix("friction at "): abs(v[t])
        for k, v in free.parts.items()
        if k.startswith("friction at ")
    }
    if not rubbed:
        return None
    # Just short of it, friction is large wherever the load has grown. The joint to blame is the
    # one that lets it go when it alone is made smooth.
    most = sorted(rubbed, key=rubbed.get, reverse=True)
    joint = next((n for n in most[:4] if not at(high, n).jammed.any()), most[0])
    tilting = False
    iface = mech.interfaces.get(joint)  # none where it is the nut of a screw elsewhere
    if iface and iface.kind == "slider" and "length" in iface.dims:
        wrench = free.reaction[joint][0, t]
        ends = end_forces(wrench[None, None], iface.dims["length"].nominal)
        total = sum(float(np.linalg.norm(end)) for end in ends)
        tilting = float(np.hypot(*wrench[:2])) < 0.5 * total
    first = int(np.argmax(locked.jammed[0]))
    return Lock((low + high) / 2, float(locked.drive[first]), joint, tilting)


def _unsized(mech: Mechanism, library, path: Path, motion: Motion) -> list[Unsized]:
    """Guides whose friction hangs on a size that is not given, and the sizes that matter.

    Without a length a tilting load adds no friction, and without a width a twist about the
    slide adds none. Where either could stop the machine, the size under which it does is
    found by trying sizes on the whole motion.
    """
    out = []
    for name, item in mech.interfaces.items():
        joint = mech.joints.get(name)
        if item.kind != "slider" or joint is None or name not in motion.mu:
            continue
        wrench = motion.peaks.reaction[name][0]
        given = item.dims.get("length")
        if given is None:
            side = np.hypot(wrench[:, 0], wrench[:, 1])
        else:
            ends = end_forces(wrench[None], given.nominal)
            side = sum(np.linalg.norm(end, axis=-1) for end in ends)[0]
        twist = np.abs(wrench[:, 5]).max() if joint.kind == "prismatic" else 0.0
        matters = {
            "length": given is None and np.hypot(wrench[:, 3], wrench[:, 4]).max() > 1e-6,
            "width": "width" not in item.dims
            and twist > 1e-6
            and 2 * twist / (given.nominal if given else LIKELY) > SMALL_TWIST * side.max(),
        }
        for key, needed in matters.items():
            if not needed:
                continue
            locks, stalls = (_smallest(mech, library, path, name, key, f) for f in _STOPS)
            if locks or stalls:
                size = float(twist) if key == "width" else None
                out.append(Unsized(name, key, locks, stalls, size))
    return out


def _locks(mech: Mechanism, run: Motion) -> bool:
    return bool(run.jammed.any())


def _stalls(mech: Mechanism, run: Motion) -> bool:
    drive = mech.drive
    if drive.effort is None:
        return False
    return bool(run.jammed.any() or np.abs(run.effort).max() > drive.effort.nominal)


_STOPS = (_locks, _stalls)


def _smallest(mech, library, path: Path, name: str, key: str, stops) -> float | None:
    """The size of `key` at joint `name` under which `stops` is true of the machine, m.

    None if no size from 1 mm to 1 m makes the difference.
    """

    def stopped(size):
        item = mech.interfaces[name]
        value = Value(size, "mm", Origin.DEFAULT, "tried")
        items = mech.interfaces | {name: replace(item, dims=item.dims | {key: value})}
        other = replace(mech, interfaces=items)
        run = _solve(other, Sampler(0), library, path)
        if path.ends:
            run.ends = _solve(other, Sampler(0), library, path.ends)
        return stops(other, run.peaks)

    low, high = 0.001, 1.0
    if stopped(high) or not stopped(low):
        return None
    while high > 1.002 * low:
        middle = math.sqrt(low * high)
        low, high = (middle, high) if stopped(middle) else (low, middle)
    return math.sqrt(low * high)


def _solve(
    mech: Mechanism,
    sampler: Sampler,
    library,
    path: Path,
    rougher: np.ndarray | float = 1.0,
    tell=None,
    whole: bool = False,
) -> Motion:
    """The loads along `path`, with every friction coefficient `rougher` times as large.

    `whole` also says which loads statics fixes, which is only asked of the motion itself.
    """
    tell = tell or (lambda done: path.link.alive())
    here = path.of(mech)
    link, cycle, svd, rank = here.link, here.cycle, here.svd, here.rank
    steps, notes = len(cycle["time"]), link.notes
    vectors, coefficients, applied, named = _loads(link, cycle, sampler, notes)
    # At a dead point a step may fall where a motion is free. It is reported as that.
    usual = np.full(steps, rank.max()) if path.dead else rank
    _check_driven(link, cycle, vectors, svd[2], usual)
    _check_directions(link, cycle)
    b = np.zeros((sampler.n, steps, 6 * link.n))
    for c, v in zip(coefficients, vectors, strict=True):
        b += c[:, :, None] * v
    friction = _frictions(link, cycle, sampler, library, notes)
    missing = None
    for gear in link.gears:
        if gear.get("kind") == "worm":
            missing = worm.set_friction(link, gear, sampler, library) or missing
            gear["mu"] *= float(np.ravel(rougher)[0])  # one figure; the nominal is first
    friction = [entry | {"mu": entry["mu"] * rougher} for entry in friction]
    tell(0)
    motion = _dynamics(
        link, cycle, sampler, b, friction, svd, rank, applied, named, notes, tell, whole
    )
    motion.frictionless = _frictionless(link, motion, friction)
    if missing:
        motion.unsure["drive"] = ("worm friction", missing)
    motion.path, motion.load = path, b[0]
    angle = here.cycle["coordinate"]
    motion.angles = {j.name: angle[:, i] for i, j in enumerate(link.joints)}
    return motion


def _free(path: Path):
    """At each step, the motions (6G, k) that the drive does not settle."""
    usual = np.full(len(path.rank), path.rank.max()) if path.dead else path.rank
    for t, r in enumerate(usual):
        yield t, path.svd[2][t, r:].T


def loose_joints(path: Path) -> set[str]:
    """Joints whose turn or slide the drive does not settle."""
    link, out = path.link, set()
    for t, null in _free(path):
        for i, joint in enumerate(link.joints):
            row = path.cycle["slip" if link.linear(i) else "spin"][t, i]
            if np.abs(row @ null).max(initial=0) > 1e-6:
                out.add(joint.name)
    return out


def loose_parts(path: Path) -> list[str]:
    """Parts that can move with the drive held.

    One that can only spin about the line through its own ball joints is as good as held.
    """
    link, loose = path.link, set()
    for t, null in _free(path):
        for g in range(link.n):
            block = null[6 * g : 6 * g + 6]
            if np.abs(block).max(initial=0) <= 1e-6:
                continue
            own = [i for i, ends in enumerate(link.ends) if g in ends[:2]]
            if own and all(link.joints[i].kind == "ball" for i in own):
                at = path.cycle["joint_pos"][t, own] - path.cycle["origin"][t, g]
                line = at[-1] - at[0]
                if np.linalg.norm(line) > 1e-6:
                    line /= np.linalg.norm(line)
                    v, w = block[:3], block[3:]
                    across = w - np.outer(line, line @ w)
                    moved = v + np.cross(w.T, at[0]).T
                    if max(np.abs(across).max(), np.abs(moved).max()) <= 1e-6:
                        continue
            loose.add(g)
    return [b for b, g in link.group.items() if g in loose and b != GROUND]


def reach_asked(drive, drawn: float, turns: int = 1) -> tuple[float, float]:
    """(from, to) that the drive is meant to cover."""
    if drive.mode != "continuous":
        return tuple(sorted((drive.start, drive.stop)))
    span = abs(drive.speed) * turns * drive.period
    return drawn - span, drawn + span


def reach(link: Linkage) -> tuple[float, float, float, float]:
    """How far the drive gets each way from where it is drawn, and what is asked of it.

    Returns (low, high, from, to): to the ends of a sweep, or a whole turn each way of the
    slowest shaft for a drive that goes on and on.
    """
    x = link.assemble()
    link.survey(x)
    drive, drawn = link.mech.drive, link.ref[link.driven]
    first, last = reach_asked(drive, drawn, _turns(link))
    kept = dict(link.ref), [g["ref"] for g in link.gears]
    got = []
    for end in (min(first, drawn), max(last, drawn)):
        link.ref = dict(kept[0])
        for gear, ref in zip(link.gears, kept[1], strict=True):
            gear["ref"] = ref
        try:
            link.advance(x, end)
        except Stuck:
            pass
        got.append(link.ref[link.driven])
    return got[0], got[1], first, last


def blocked(mech: Mechanism, sampler: Sampler, steps: int, error: SolveError) -> Motion:
    """The motion as far as it goes, with no loads, for a mechanism that cannot be loaded.

    Raises `error` again if the drive turns out to get all the way after all.
    """
    if isinstance(error, Undriven):
        motion = still(error.path.link, error.path.cycle, sampler.n)
        motion.path = error.path
    else:
        # A design that does not fit together even as drawn raises from here again.
        low, high, first, last = reach(Linkage(mech))
        if low <= first + 1e-6 and high >= last - 1e-6:
            raise error
        drive = replace(
            mech.drive, mode="sweep", start=low, stop=high, stroke_time=mech.drive.period / 2
        )
        link = Linkage(replace(mech, drive=drive))
        link.survey(link.assemble())
        motion = still(link, _cycle(link, steps, 1), sampler.n)
        motion.reach = low, high, first, last
    motion.blocked = error
    return motion


def _at_position(joint, q: float) -> str:
    return f"{q * 1000:.4g} mm" if joint.kind == "prismatic" else f"{math.degrees(q):.4g} deg"


def _slack(joint) -> float:
    """How far past a limit is rounding: 0.01 mm or 0.01 deg."""
    return 1e-5 if joint.kind == "prismatic" else math.radians(0.01)


def _allowed(joint) -> str:
    low, high = sorted(joint.limit)
    return f"{_at_position(joint, low)} to {_at_position(joint, high)}"


def _check_drive_limit(mech: Mechanism) -> None:
    """Refuse a drive that takes its joint past the limit in the design.

    It is known before anything is solved, and the loads of a motion that the machine cannot
    make would be no use. That holds for a drive that turns round and round as well.
    """
    drive = mech.drive
    joint = mech.joints[drive.joint]
    if joint.limit is None:
        return
    if drive.mode == "continuous":
        raise SolveError(
            f"{joint.name} is driven on and on, but the design allows only {_allowed(joint)}. "
            "Give a sweep within that, or take the limit off the joint in the design"
        )
    low, high = sorted(joint.limit)
    for q, when in ((drive.start, "at the start of the cycle"), (drive.stop, "half way through")):
        if not low - _slack(joint) <= q <= high + _slack(joint):
            raise SolveError(
                f"{joint.name} is swept to {_at_position(joint, q)} {when}, but the design "
                f"allows {_allowed(joint)}. Sweep within that, or change the limit"
            )


def _past_limits(motion: Motion, path: Path, mech: Mechanism) -> None:
    """Say which of the other joints the motion takes past their limits, and where."""
    driven = mech.joints[mech.drive.joint]
    # A sweep goes furthest at its ends, which no step falls on.
    states = [path.cycle] + ([path.ends.cycle] if path.ends else [])
    coordinates, time, drive = (
        np.concatenate([s[k] for s in states]) for k in ("coordinate", "time", "q")
    )
    for i, moved in enumerate(path.link.joints):
        joint = mech.joints[moved.name]
        if joint is driven or joint.limit is None or joint.kind == "fixed":
            continue
        low, high = sorted(joint.limit)
        coordinate = coordinates[:, i]
        over = np.maximum(coordinate - high, low - coordinate)
        t = first_peak(over)
        if over[t] <= _slack(joint):
            continue
        motion.beyond[joint.name] = (
            f"{joint.name} goes to {_at_position(joint, coordinate[t])}, "
            f"{time[t] / motion.period:.0%} into the cycle ({driven.name} at "
            f"{_at_position(driven, drive[t])}), but the design allows {_allowed(joint)}. "
            "The stop is not in the loads: change the drive, the linkage or the limit"
        )


def _out_of_plane(motion: Motion, link: Linkage) -> None:
    """Say when the joints of a flat linkage are not in one plane, and what that costs.

    Loads then tilt the pins, which changes the answer a great deal.
    """
    if not any(j.closure and j.kind != "clutch" for j in link.joints):
        return
    frames = [link._frames(link.start, i) for i in range(len(link.joints))]
    turning = [i for i, j in enumerate(link.joints) if j.kind == "revolute"]
    if len(turning) < 4:
        return
    axis = frames[turning[0]][0][:, 2]
    if any(abs(axis @ frames[i][0][:, 2]) < 0.999 for i in turning):
        return
    levels = [axis @ frames[i][3] for i in turning]
    apart = max(levels) - min(levels)
    share, at = 0.0, None
    for i in turning:
        name = link.joints[i].name
        wrench = motion.reaction[name][0]
        ends = end_forces(wrench[:, None], _length(link, i))
        tilted = 2 * max(np.linalg.norm(end, axis=-1).max() for end in ends)
        across = np.linalg.norm(wrench[:, :2], axis=1).max()
        if tilted > 0 and 1 - across / tilted > share:
            share, at = 1 - across / tilted, name
    if apart > 5e-4 and share > 0.05:
        motion.notes.append(
            f"the joints of this flat linkage are up to {apart * 1000:.3g} mm apart along their "
            f"axes, so the pins carry tilting moments: they make up {share:.0%} of the load that "
            f"the checks take at {at}. For a flat linkage, put the joint frames in one plane and "
            "give how far each pin overhangs as `gap` under [joint.NAME]"
        )


def _balance(link: Linkage, jac: np.ndarray, size: float) -> np.ndarray:
    """`jac` (..., rows, 6G) with lengths in units of `size`, so that all entries compare."""
    turning = [
        row[0] == "R" or row[0] in ("follows", "drive") and not link.linear(row[1])
        for row in link.rows
    ]
    by_row = np.where(turning, size, 1.0)
    by_column = np.tile([1.0, 1.0, 1.0, size, size, size], link.n)
    return jac * by_row[:, None] / by_column


def _dead_points(link: Linkage, cycle: dict, rank: np.ndarray) -> list:
    """Where the balance of forces becomes singular between or at the steps.

    There the loads that would be needed grow without limit. The smallest singular value is
    followed down from each step where it dips, moving the drive between the neighbours.
    """
    steps, usual = len(cycle["time"]), int(rank.max(initial=0))
    if not usual:
        return []
    pivots = cycle["joint_pos"][0]
    size = max(float(np.sqrt(((pivots - pivots.mean(axis=0)) ** 2).sum(axis=1).mean())), 0.01)

    def least(jac):
        return np.linalg.svd(_balance(link, jac, size), compute_uv=False)[..., usual - 1]

    value = least(cycle["jac"])
    dips = (value <= np.roll(value, 1)) & (value < np.roll(value, -1)) & (value < 0.5 * value.max())
    q, drive = cycle["q"], link.mech.drive
    kept = dict(link.ref), [g["ref"] for g in link.gears]
    out = []
    for k in sorted(np.flatnonzero(dips), key=lambda k: q[k] % (2 * math.pi)):
        near = q[[k - 1, k, (k + 1) % steps]]
        if drive.mode == "continuous":
            low, high = q[k] - (step := drive.speed * cycle["period"] / steps), q[k] + step
            low, high = min(low, high), max(low, high)
        else:
            low, high = near.min(), near.max()
            # Next to an end of the sweep, the dead point may be at the end itself.
            ends = sorted((drive.start, drive.stop))
            low = ends[0] if q[k] == low else low
            high = ends[1] if q[k] == high else high

        def at(target, k=k):
            link.ref, refs = dict(cycle["refs"][k][0]), cycle["refs"][k][1]
            for gear, ref in zip(link.gears, refs, strict=True):
                gear["ref"] = ref
            try:
                x = link.advance((cycle["origin"][k].copy(), cycle["rot"][k].copy()), target)
            except SolveError:
                return None
            link.target = target
            return link.evaluate(x)[1]

        def height(target):
            jac = at(target)
            return np.inf if jac is None else float(least(jac))

        a, b, gold = low, high, (math.sqrt(5) - 1) / 2
        inner = [b - gold * (b - a), a + gold * (b - a)]
        heights = [height(x) for x in inner]
        for _ in range(22):
            if heights[0] < heights[1]:
                b, inner[1], heights[1] = inner[1], inner[0], heights[0]
                inner[0] = b - gold * (b - a)
                heights[0] = height(inner[0])
            else:
                a, inner[0], heights[0] = inner[0], inner[1], heights[1]
                inner[1] = a + gold * (b - a)
                heights[1] = height(inner[1])
        bottom, depth = (a + b) / 2, min(heights)
        # The search comes near an end of the sweep but does not reach it.
        for end in (drive.start, drive.stop) if drive.mode != "continuous" else ():
            if low <= end <= high and (there := height(end)) < depth:
                bottom, depth = end, there
        if depth > DEAD * np.median(value):
            continue
        # Just beside it, where the direction that gives way is still a single one.
        beside = 0.01 * (high - low)
        if drive.mode != "continuous" and bottom + beside > max(drive.start, drive.stop):
            beside = -beside
        jac = at(bottom + beside)
        if jac is None:
            continue
        u, _, vt = np.linalg.svd(jac)
        out.append((int(k), float(bottom), u[:, usual - 1], vt[usual - 1]))
    link.ref = kept[0]
    for gear, ref in zip(link.gears, kept[1], strict=True):
        gear["ref"] = ref
    return out


def _where(mech: Mechanism, q: float) -> str:
    drive = mech.drive
    if mech.joints[drive.joint].kind == "prismatic":
        return f"{q * 1000:.4g} mm"
    degrees = math.degrees(q) % 360 if drive.mode == "continuous" else math.degrees(q)
    degrees = 0.0 if abs(degrees - 360) < 0.05 or abs(degrees) < 0.05 else degrees
    return f"{degrees:.4g} deg"


def _at_dead_points(motion: Motion, path: Path, mech: Mechanism) -> None:
    """Name the loads that grow without limit at a dead point."""
    link, found, hit = path.link, {}, []
    s_map = _wrench_map(link)
    length = np.array([_length(link, i) for i in range(len(link.joints))])
    for k, q, rows, moves in path.dead:
        push = motion.load[k]
        if abs(moves @ push) <= 1e-6 * np.linalg.norm(push):
            continue  # nothing pushes the way that gives, so the loads stay finite
        wrench = (s_map @ rows).reshape(-1, 6)
        wrench[:, 3:] /= length[:, None]
        carried = np.linalg.norm(wrench, axis=1)
        names = [j.name for i, j in enumerate(link.joints) if carried[i] > 0.01 * carried.max()]
        names += [
            gear["name"]
            for g, gear in enumerate(link.gears)
            if abs(rows[link.rows.index(("gear", g))]) > 0.01
        ]
        names += ["drive"] if abs(rows[-1]) > 0.01 else []
        for name in names:
            found.setdefault(name, []).append(_where(mech, q))
        hit += [q] if names else []
    motion.dead = tuple(hit)
    if not found:
        return
    for name, places in found.items():
        places.sort(key=lambda place: float(place.split()[0]))
        motion.unsure[name] = (
            "the load at a dead point",
            f"the linkage passes a dead point at {mech.drive.joint} = "
            f"{' and '.join(dict.fromkeys(places))}, where statics cannot give this load: it "
            "grows without limit. A real machine gets over it by inertia or a second linkage "
            "out of step. Results here that pass are left out",
        )
    places = sorted({p for some in found.values() for p in some}, key=lambda p: float(p.split()[0]))
    motion.notes.append(
        f"the linkage passes a dead point at {mech.drive.joint} = {' and '.join(places)}: the "
        f"loads on {', '.join(found)} grow without limit there, and the figures for them only "
        "show how near a step came"
    )


def _between_steps(motion: Motion, other: Motion, mech: Mechanism) -> None:
    """Name the peak loads that change much with the steps half a step on."""

    ends = motion.ends

    def peaks(m, part):
        out = {}
        for name, w in m.reaction.items():
            most = np.linalg.norm(w[0, :, part], axis=0).max()
            if ends:
                most = max(
                    most, np.linalg.norm(ends.reaction[name][0, :, part], axis=0).max(initial=0)
                )
            out[name] = most
        return out

    forces, moments = slice(0, 3), slice(3, 6)
    moved = {}
    for part, unit in ((forces, "N"), (moments, "N m")):
        here, there = peaks(motion, part), peaks(other, part)
        floor = 1e-3 * max([*here.values(), *there.values(), 1e-3])
        for name, a in here.items():
            b = there[name]
            if abs(a - b) > max(HANGS * max(a, b), floor):
                moved.setdefault(name, f"{a:.3g} {unit}, or {b:.3g} {unit} half a step on")
    at_ends = np.abs(ends.effort[0][~ends.jammed[0]]).max(initial=0) if ends else 0.0
    a, b = (max(np.abs(m.effort[0][~m.jammed[0]]).max(initial=0), at_ends) for m in (motion, other))
    if abs(a - b) > max(HANGS * max(a, b), 1e-6):
        unit = "N" if mech.joints[mech.drive.joint].kind == "prismatic" else "N m"
        moved["drive"] = f"{a:.3g} {unit}, or {b:.3g} {unit} half a step on"
    moved = {name: said for name, said in moved.items() if name not in motion.unsure}
    for name, said in moved.items():
        motion.unsure[name] = (
            "the load between the steps",
            f"the peak depends on where the steps fall ({said}), so results here that pass "
            "are left out. Run with more steps",
        )
    if moved:
        motion.notes.append(
            f"the peak load on {', '.join(moved)} depends on the number of steps. Run with more"
        )


def _smooth(v):
    """v / sqrt(v^2 + eps^2) for velocities (T,) or (T, 3), eps 1% of the rms."""
    size = np.abs(v) if v.ndim == 1 else np.linalg.norm(v, axis=1)
    rms = math.sqrt(np.mean(size**2))
    if rms < 1e-9:
        return np.zeros_like(v)
    under = np.sqrt(size**2 + (0.01 * rms) ** 2)
    return v / (under if v.ndim == 1 else under[:, None])


def _turns(link: Linkage) -> int:
    """Whole turns of the drive until the mechanism is back where it began.

    Where the gears need a great many, it is enough that the slowest shaft turns once.
    """
    ratios = [Fraction(abs(r)).limit_denominator(100_000) for r in link.rates.values()]
    if link.mech.drive.mode != "continuous" or len(ratios) < 2:
        return 1
    back = math.lcm(*(r.denominator for r in ratios))
    whole = math.ceil(1 / min(ratios))
    turns = min(back if back <= max(whole, 12) else whole, MOST_TURNS)
    if turns > 1:
        link.notes.append(f"one cycle is {turns} turns of the drive")
    return turns


def _steps(link: Linkage, steps: int, turns: int) -> int:
    """Enough steps to follow the fastest shaft, at a different angle on each of its turns,
    and to apply every peak and dip of every load's schedule.

    The steps stay equal, as averages and sums over the cycle rest on that. With no common
    factor between the steps and the turns of a shaft, the steps fall at evenly spaced
    angles of it, however fast it is.
    """
    drive = link.mech.drive
    sweep = drive.mode != "continuous"
    travel = 2 * abs(drive.stop - drive.start) if sweep else 2 * math.pi * turns
    spins = [abs(r) * travel / (2 * math.pi) for r in link.rates.values()]
    fastest = max(spins, default=0.0)
    sharp = []
    most = MOST_STEPS * steps
    sharpest = max(SHARPEST, most)
    steps = min(max(steps, math.ceil(PER_TURN * fastest)), most)
    if fastest > most / 8:  # fewer than eight steps a turn
        link.notes.append(
            f"the fastest shaft turns {fastest:.0f} times in one cycle, too often to follow "
            "each turn; loads are right, but stress cycles on parts it moves may be undercounted"
        )
    whole = [round(s) for s in spins if s > 0.5 and abs(s - round(s)) < 1e-6]
    while True:
        if sweep or all(math.gcd(steps, s) == 1 for s in whole):
            missed = _missed(link.mech, steps, turns)
            if not missed:
                break
            if steps >= sharpest:
                raise SolveError(
                    f"the schedule of load '{missed[0]}' is too sharp to follow with "
                    f"{sharpest} steps a cycle. Make its peaks wider or flat at the top, "
                    "or ask for more steps"
                )
            sharp = missed
        steps += 1
    if sharp:
        link.notes.append(f"{steps} steps a cycle, to follow the schedule of {', '.join(sharp)}")
    return steps


def _missed(mech: Mechanism, steps: int, turns: int) -> list[str]:
    """The loads whose schedule this many equal steps would cut short or weigh wrongly."""
    fraction = (np.arange(steps) + 0.5) * turns / steps % 1  # as `_cycle` places them
    out = []
    for load in mech.loads:
        if not load.schedule:
            continue
        at, value = np.array(load.schedule, float).T
        # The ends hold their value out to the start and end of the cycle.
        at, value = np.r_[0.0, at, 1.0], np.r_[value[0], value, value[-1]]
        top = np.abs(value).max()
        if top == 0:
            continue
        scale = np.interp(fraction, at, value)
        # The corners of the repeating cycle, each once: a ramp that runs on over the end of
        # one cycle into the next has no peak there.
        new = np.r_[True, (np.diff(at) != 0) | (np.diff(value) != 0)]
        when, size = at[new], value[new]
        if len(size) > 1 and size[-1] == size[0]:
            when, size = when[:-1], size[:-1]
        peak = (size - np.roll(size, 1)) * (size - np.roll(size, -1)) >= 0  # or a dip
        off = np.abs(fraction[None] - when[peak, None])
        near = np.minimum(off, 1 - off) <= turns / steps
        hit = near & (np.abs(scale[None] - size[peak, None]) <= NEAR_PEAK * top)
        widths = np.diff(at)
        mean = widths @ (value[1:] + value[:-1]) / 2
        area = widths @ (np.abs(value[1:]) + np.abs(value[:-1])) / 2
        if not hit.any(axis=1).all() or abs(scale.mean() - mean) > NEAR_MEAN * area:
            out.append(load.name)
    return out


def _cycle(link: Linkage, steps: int, turns: int, shift: float = 0.0) -> dict:
    """Configuration, Jacobians, velocity and acceleration at every step."""
    drive = link.mech.drive
    designed = link.ref[link.driven]
    # The middle of each step. Many mechanisms stop and reverse exactly at the start or half way,
    # where friction and loads against the motion have no direction.
    period = turns * drive.period
    time = (np.arange(steps) + 0.5 + shift) * period / steps
    if drive.mode == "continuous":
        if drive.speed == 0:
            raise SolveError("the drive speed is zero")
        q = designed + drive.speed * time
        qd, qdd = np.full(steps, drive.speed), np.zeros(steps)
    else:
        if drive.stroke_time <= 0:
            raise SolveError("a sweep needs a stroke time")
        w, half = 2 * np.pi / drive.period, (drive.stop - drive.start) / 2
        q = drive.start + half * (1 - np.cos(w * time))
        qd, qdd = half * w * np.sin(w * time), half * w**2 * np.cos(w * time)

    fraction = time / drive.period % 1  # of one cycle of the drive, for the schedules
    return _states(link, time, period, q, qd, qdd, fraction)


def _ends(path: Path) -> Path | None:
    """Both ends of a sweep, each as the drive arrives and as it leaves."""
    drive = path.link.mech.drive
    if drive.mode == "continuous":
        return None
    period = drive.period
    return _creeping(
        path,
        [  # time, position, which way, acceleration (of the largest), fraction of the cycle
            (0.0, drive.start, 1, 1, 1e-9),
            (period / 2, drive.stop, 1, -1, 0.5 - 1e-9),
            (period / 2, drive.stop, -1, -1, 0.5 + 1e-9),
            (period, drive.start, -1, 1, 1 - 1e-9),
        ],
    )


def _starts(path: Path) -> Path | None:
    """Where the motion sets off: both ends of a sweep, and for a drive that turns on and on
    every step, as it may have stopped at any of them."""
    drive = path.link.mech.drive
    if drive.mode == "continuous":
        cycle = path.cycle
        dead = [q for _, q, _, _ in path.dead]
        clear = [t for t, q in enumerate(cycle["q"]) if all(abs(q - d) >= 1e-6 for d in dead)]
        # The same places, barely moving: only which way friction acts is left of the speed.
        still = dict(cycle, v=CREEP * cycle["v"], a=np.zeros_like(cycle["a"]))
        everywhere = Path(path.link, still, path.svd, path.rank, path.dead)
        return _only(everywhere, np.array(clear)) if clear else None
    far = (drive.period / 2, drive.stop, -1, -1, 0.5 + 1e-9)
    return _creeping(path, [(0.0, drive.start, 1, 1, 1e-9), far])


def _holds(path: Path) -> Path | None:
    """Both ends of a sweep standing still, approached from each side."""
    drive = path.link.mech.drive
    ends = ((0.0, drive.start, 1e-9), (drive.period / 2, drive.stop, 0.5))
    return _creeping(path, [(t, q, way, 0, f) for t, q, f in ends for way in (1, -1)])


def _creeping(path: Path, states: list[tuple]) -> Path | None:
    """The path through `states`, with the drive barely moving.

    Friction and loads against the motion need a direction there. A state at a dead point
    has no finite load, and is left to be named as one.
    """
    link, drive = path.link, path.link.mech.drive
    if drive.mode == "continuous":
        top, rise, near = abs(drive.speed), 0.0, 1e-6
    else:
        half, w = (drive.stop - drive.start) / 2, 2 * np.pi / drive.period
        top, rise, near = half * w, half * w**2, 1e-6 * abs(half)
    dead = [q for _, q, _, _ in path.dead]
    states = [state for state in states if not any(abs(state[1] - d) < near for d in dead)]
    if not states:
        return None
    time, q, way, acc, fraction = (np.array(x, float) for x in zip(*states, strict=True))
    cycle = _states(link, time, drive.period, q, CREEP * top * way, rise * acc, fraction)
    svd = np.linalg.svd(_tilted(link, cycle, np.ones(len(link.gears))))
    rank = (svd[1] > 1e-9 * svd[1][:, :1]).sum(axis=1)
    return Path(link, cycle, svd, rank, path.dead)


def _states(link: Linkage, time, period, q, qd, qdd, fraction) -> dict:
    """The same at each given position, speed and acceleration of the drive."""
    drive = link.mech.drive
    steps = len(time)
    x = link.assemble()
    size = 6 * link.n
    nj, ng, nr = len(link.joints), len(link.gears), len(link.rows)
    out = dict(
        time=time,
        period=period,
        q=q,
        fraction=fraction,
        refs=[],  # the angles that keep each step continuous
        jac=np.zeros((steps, nr, size)),
        v=np.zeros((steps, size)),
        a=np.zeros((steps, size)),
        origin=np.zeros((steps, link.n + 1, 3)),
        rot=np.zeros((steps, link.n + 1, 3, 3)),
        joint_pos=np.zeros((steps, nj, 3)),
        joint_rot=np.zeros((steps, nj, 3, 3)),
        screw_at={i: np.zeros((steps, 3)) for i in link.threads},  # on the screw, per nut
        push_at=np.zeros((steps, 3)),  # where the drive acts
        coordinate=np.zeros((steps, nj)),  # each joint's angle or travel, as the limits are
        spin=np.zeros((steps, nj, size)),  # rows giving the relative velocity about z
        slip=np.zeros((steps, nj, size)),  # and along z
        radial=np.zeros((steps, ng, size)),  # rows along each gear's line of centres
        axial=np.zeros((steps, ng, size)),  # and along gear a's shaft
        pitch=np.zeros((steps, ng, 3)),  # where the teeth meet
        toward=np.zeros((steps, ng, 2, 3)),  # unit vectors along the pitch line and centres
    )
    gear_rows = [k for k, row in enumerate(link.rows) if row[0] == "gear"]
    for t in range(steps):
        link.alive(t / steps)
        x = link.advance(x, q[t])
        link.target = q[t]
        jac = link.evaluate(x)[1]
        c = np.zeros(nr)
        c[-1] = qd[t]
        v = np.linalg.lstsq(jac, c, rcond=1e-9)[0]
        h = 1e-6 / (np.linalg.norm(v) + 1)
        jdot_v = (link.evaluate(move(x, h * v))[1] - link.evaluate(move(x, -h * v))[1]) @ v
        c[-1] = qdd[t]
        a = np.linalg.lstsq(jac, c - jdot_v / (2 * h), rcond=1e-9)[0]
        out["jac"][t], out["v"][t], out["a"][t] = jac, v, a
        out["origin"][t], out["rot"][t] = x
        out["coordinate"][t] = [link.ref[i] for i in range(nj)]
        out["refs"].append((dict(link.ref), [g["ref"] for g in link.gears]))
        for i in range(nj):
            ep, _, _, pb = link._frames(x, i)
            out["joint_pos"][t, i], out["joint_rot"][t, i] = pb, ep
            out["spin"][t, i] = link.turn(i, ep[:, 2])[:size]
            # Along z, except in a slot, which runs along x.
            along = ep[:, 0] if link.joints[i].kind == "pin_slot" else ep[:, 2]
            out["slip"][t, i] = link.line(x, i, along, pb)[:size]
        for i in link.threads:
            out["screw_at"][i][t] = link.screw_point(x, i)
        out["push_at"][t] = link.push_point(x)
        for g, gear in enumerate(link.gears):
            point, way, u = link._contact(x, gear)
            out["pitch"][t, g] = point
            out["toward"][t, g] = way, u
            out["radial"][t, g] = link._between(x, gear["ga"], gear["gb"], u, point)[:size]
            shaft = out["joint_rot"][t, gear["a"]][:, 2]
            out["axial"][t, g] = link._between(x, gear["ga"], gear["gb"], shaft, point)[:size]
    if drive.mode == "continuous" and steps > 1:
        x = link.advance(x, q[0] + drive.speed * period)
        gap = [np.abs(a - out[k][0]).max() for k, a in zip(("origin", "rot"), x, strict=True)]
        if max(gap) > 1e-5:
            link.notes.append(
                "the parts are not quite back where they began at the end of this cycle, and a "
                "later one could be a little worse"
            )
    out["tangent"] = out["jac"][:, gear_rows]
    out["gear_rows"] = gear_rows
    return out


def still(link: Linkage, cycle: dict, n: int = 1) -> Motion:
    """The motion alone, with every load zero."""
    steps, names = len(cycle["time"]), [j.name for j in link.joints]
    pos, rot = {}, {}
    for name in link.mech.bodies:
        g, frame = link.group[name], link.within[name]
        pos[name] = cycle["origin"][:, g] + cycle["rot"][:, g] @ frame.origin
        rot[name] = cycle["rot"][:, g] @ frame.rot
    spin = np.einsum("tij,tj->ti", cycle["spin"], cycle["v"])
    slip = np.einsum("tij,tj->ti", cycle["slip"], cycle["v"])
    return Motion(
        time=cycle["time"],
        period=cycle["period"],
        drive=cycle["q"],
        pos=pos,
        rot=rot,
        joint_pos={k: cycle["joint_pos"][:, i] for i, k in enumerate(names)},
        joint_rot={k: cycle["joint_rot"][:, i] for i, k in enumerate(names)},
        reaction={k: np.zeros((n, steps, 6)) for k in names},
        spin={k: spin[:, i] for i, k in enumerate(names)},
        slip={k: slip[:, i] for i, k in enumerate(names)},
        mesh_force={g["name"]: np.zeros((n, steps)) for g in link.gears},
        effort=np.zeros((n, steps)),
        jammed=np.zeros((n, steps), bool),
        determinate={},
        notes=link.notes,
    )


def _point(link, cycle, body, local):
    """World position and velocity of a point of a body, (T, 3) each."""
    g = link.group[body]
    frame = link.within[body]
    r = cycle["rot"][:, g] @ (frame.origin + frame.rot @ local)
    pos = cycle["origin"][:, g] + r
    if g == link.n:
        return pos, np.zeros_like(pos)
    v, w = cycle["v"][:, 6 * g : 6 * g + 3], cycle["v"][:, 6 * g + 3 : 6 * g + 6]
    return pos, v + np.cross(w, r)


def _loads(link, cycle, sampler, notes):
    """b as vectors (T, 6G), one per body and load, with coefficients (n, T).

    The same forces come back by body as well, at the points where they act, and at their
    nominal size under the name of what each is.
    """
    mech = link.mech
    steps = len(cycle["time"])
    vectors, coefficients = [], []
    applied: dict[str, list[Applied]] = {}
    named = []
    massless, centreless, turnless = [], [], []

    def act(body, name, key, point, force, couple, scale):
        scale = scale[:, :, None]
        applied.setdefault(body, []).append(
            Applied(name, (key,), point, scale * force, scale * couple)
        )

    for name, body in mech.bodies.items():
        g = link.group[name]
        if name == GROUND or g == link.n:
            continue
        if body.mass is None or body.mass.nominal <= 0:
            massless.append(name)
            continue
        if body.com is None:
            centreless.append(name)
        if body.inertia is None:
            turnless.append(name)
        mass = body.mass.nominal
        frame = link.within[name]
        rot = cycle["rot"][:, g] @ frame.rot
        com = np.zeros(3) if body.com is None else body.com
        pos = _point(link, cycle, name, com)[0]
        r = pos - cycle["origin"][:, g]
        w = cycle["v"][:, 6 * g + 3 : 6 * g + 6]
        alpha = cycle["a"][:, 6 * g + 3 : 6 * g + 6]
        acc = cycle["a"][:, 6 * g : 6 * g + 3] + np.cross(alpha, r) + np.cross(w, np.cross(w, r))
        force = mass * (acc - mech.gravity)
        couple = np.zeros((steps, 3))
        if body.inertia is not None:
            world = rot @ body.inertia @ rot.transpose(0, 2, 1)
            spin = np.einsum("tij,tj->ti", world, w)
            couple = np.einsum("tij,tj->ti", world, alpha) + np.cross(w, spin)
        vector = np.zeros((steps, 6 * link.n))
        vector[:, 6 * g : 6 * g + 6] = np.hstack([force, np.cross(r, force) + couple])
        vectors.append(vector)
        scale = sampler.draw(f"{name}.mass", body.mass) / mass
        coefficients.append(np.repeat(scale[:, None], steps, axis=1))
        weight = -mass * np.broadcast_to(mech.gravity, (steps, 3))
        still = np.zeros_like(vector)
        still[:, 6 * g : 6 * g + 6] = np.hstack([weight, np.cross(r, weight)])
        named += [("weight", still * scale[0]), ("inertia", (vector - still) * scale[0])]
        act(name, "weight and inertia", f"{name}.mass", pos, -force, -couple, coefficients[-1])
    if massless:
        notes.append(f"no mass for {', '.join(massless)}, so no weight or inertia there")
    if centreless:
        notes.append(
            f"no centre of mass for {', '.join(centreless)}: it is taken at the part's origin"
        )
    if turnless:
        notes.append(
            f"no moment of inertia for {', '.join(turnless)}: the effort of turning them "
            "faster or slower is left out"
        )

    for load in mech.loads:
        g = link.group[load.body]
        pos, vel = _point(link, cycle, load.body, load.point)
        if load.direction == "against_motion":
            if load.kind == "moment":
                vel = cycle["v"][:, 6 * g + 3 : 6 * g + 6] if g < link.n else np.zeros((steps, 3))
            direction = -_smooth(vel)
        elif load.direction == "with_world":
            direction = np.broadcast_to(load.vector, (steps, 3))
        else:
            direction = cycle["rot"][:, g] @ (link.within[load.body].rot @ load.vector)
        key = f"load.{load.name}"
        size = sampler.draw(key, load.size)
        scale = np.ones(steps)
        if load.schedule:
            at, value = zip(*load.schedule, strict=True)
            scale = np.interp(cycle["fraction"], at, value)
        if g == link.n:
            continue
        vector = np.zeros((steps, 6 * link.n))
        if load.kind == "moment":
            vector[:, 6 * g + 3 : 6 * g + 6] = -direction
        else:
            r = pos - cycle["origin"][:, g]
            vector[:, 6 * g : 6 * g + 6] = -np.hstack([direction, np.cross(r, direction)])
        vectors.append(vector)
        coefficients.append(size[:, None] * scale[None])
        named.append((f"load {load.name}", vector * coefficients[-1][0][:, None]))
        nothing = np.zeros((steps, 3))
        force, couple = (nothing, direction) if load.kind == "moment" else (direction, nothing)
        act(load.body, load.name, key, pos, force, couple, coefficients[-1])
    for item in mech.springs.values():
        vector, scale = _spring(link, cycle, sampler, item, act)
        vectors.append(vector)
        coefficients.append(scale)
        named.append((f"spring {item.name}", vector * scale[0][:, None]))
    if not vectors:
        vectors = [np.zeros((steps, 6 * link.n))]
        coefficients = [np.zeros((sampler.n, steps))]
    return vectors, coefficients, applied, named


def _spring(link, cycle, sampler, item, act):
    """What a spring puts on its two parts: b per unit of its force (T, 6G), and (n, T)."""
    steps, size = len(cycle["time"]), 6 * link.n
    key = spring.key(item)
    rate = sampler.draw(key, item.dims["rate"])[:, None]
    vector = np.zeros((steps, size))
    nothing = np.zeros((steps, 3))
    if item.kind == "twist":
        i = link.index.get(item.joint)
        if i is None:
            raise SolveError(f"spring {item.name}: {item.joint} does not move")
        vector = -cycle["spin"][:, i]
        scale = spring.torque(item, rate, cycle["coordinate"][:, i])
        axis = cycle["joint_rot"][:, i, :, 2]
        joint = link.mech.joints[item.joint]
        for body, way in ((joint.child, 1.0), (joint.parent, -1.0)):
            if link.group[body] != link.n:
                at = cycle["joint_pos"][:, i]
                act(body, f"spring {item.name}", key, at, nothing, way * axis, scale)
        return vector, scale
    ends = [_point(link, cycle, *end)[0] for end in ((item.a, item.at_a), (item.b, item.at_b))]
    along = ends[1] - ends[0]
    length = np.linalg.norm(along, axis=1)
    spring.check_length(item, length)
    along = along / length[:, None]
    scale = spring.tension(link.mech, item, rate, length) * np.ones((sampler.n, steps))
    for body, pos, way in ((item.a, ends[0], 1.0), (item.b, ends[1], -1.0)):
        g = link.group[body]
        if g == link.n:
            continue
        r = pos - cycle["origin"][:, g]
        vector[:, 6 * g : 6 * g + 6] -= way * np.hstack([along, np.cross(r, along)])
        act(body, f"spring {item.name}", key, pos, way * along, nothing, scale)
    return vector, scale


def _frictionless(link, motion, friction) -> list[str]:
    """The joints that move under load and have no friction."""
    rubbed = {link.joints[f[end]].name for f in friction for end in ("source", "act")}
    return [
        name
        for name, wrench in motion.reaction.items()
        if name not in rubbed
        and max(np.abs(motion.spin[name]).max(), np.abs(motion.slip[name]).max()) > 1e-9
        and np.abs(wrench[0]).max() > 1e-6
    ]


def _effort_parts(link, friction, named, inverse, sigma, m) -> dict[str, np.ndarray]:
    """What each load and each joint's friction puts into the nominal effort, (T,) each.

    The effort is linear in the loads and in the friction, so they add up to it.
    """
    solved = [inverse(tuple(pattern)) for pattern in sigma]
    per_load = np.stack([p[0, t, -1] for t, (p, _) in enumerate(solved)])
    per_friction = np.stack([change[0, t, -1] for t, (_, change) in enumerate(solved)])
    parts: dict[str, np.ndarray] = {}
    for name, vector in named:
        parts[name] = parts.get(name, 0) + np.einsum("tj,tj->t", per_load, vector)
    for f, entry in enumerate(friction):
        name = f"friction at {entry['name']}"
        parts[name] = parts.get(name, 0) + per_friction[:, f] * m[:, f]
    return parts


def _push(link, cycle, lam, applied):
    """A drive that pushes beside the joint's axis, as the part it pushes sees it.

    The joint reports the force at its own frame, so it is moved to where it acts.
    """
    if link.mech.drive.at is None:
        return
    body = link.pushed()
    way = 1.0 if body == link.mech.joints[link.mech.drive.joint].child else -1.0
    force = way * lam[:, :, -1, None] * cycle["joint_rot"][:, link.driven, :, 2]
    none = np.zeros_like(force)
    acts = [(cycle["push_at"], force), (cycle["joint_pos"][:, link.driven], -force)]
    applied.setdefault(body, []).extend(Applied("drive", (), at, f, none) for at, f in acts)


def _check_driven(link, cycle, vectors, vt, rank):
    """Refuse a motion that nothing drives if a load or inertia can act on it."""
    size = 6 * link.n
    loose, harmed = set(), set()
    for t in range(len(cycle["time"])):
        if rank[t] == size:
            continue
        null = vt[t, rank[t] :].T  # (6G, k)
        moving = [g for g in range(link.n) if np.linalg.norm(null[6 * g : 6 * g + 6]) > 1e-6]
        loose.update(moving)
        harm = any(
            np.linalg.norm(null.T @ v[t]) > 1e-6 * np.linalg.norm(v[t]) + 1e-12 for v in vectors
        )
        for load in link.mech.loads:
            # A load against the motion has no direction on a part that nothing moves.
            g = link.group[load.body]
            if load.direction != "against_motion" or g == link.n:
                continue
            w = null[6 * g + 3 : 6 * g + 6]
            if load.kind == "moment":
                harm |= np.linalg.norm(w) > 1e-6
            else:
                pos = _point(link, cycle, load.body, load.point)[0][t]
                at = null[6 * g : 6 * g + 3] + np.cross(w.T, pos - cycle["origin"][t, g]).T
                harm |= np.linalg.norm(at) > 1e-6
        if harm:
            harmed.update(moving)

    def names(groups):
        return ", ".join(b for b, g in link.group.items() if g in groups and b != GROUND)

    if harmed:
        left = [n for n in link.notes if n.startswith("gear mesh") and "left out" in n]
        why = "".join(f". The {n}" for n in left)
        toothed = link.mech.unmeshed_gears()
        if toothed:
            why += (
                f". {', '.join(toothed)} have gear teeth, but no [gear.NAME] table in the load "
                "case says which gears run together"
            )
        raise Undriven(
            f"nothing drives or holds {names(harmed)}, and loads act on it{why}", names(harmed)
        )
    if loose:
        link.notes.append(f"{names(loose)} can move freely; no load or inertia depends on it")


def _check_directions(link, cycle):
    """Refuse a load against the motion that has no motion to be against, all cycle long.

    It would have no direction, and so would be dropped from every result.
    """
    for load in link.mech.loads:
        if load.direction != "against_motion" or load.size.nominal == 0:
            continue
        g = link.group[load.body]
        if load.kind == "moment":
            if g < link.n and np.abs(cycle["v"][:, 6 * g + 3 : 6 * g + 6]).max() > STILL:
                continue
            raise SolveError(
                f"load '{load.name}' acts against the motion of {load.body}, which never turns, "
                "so it has no direction. Give a direction"
            )
        if np.abs(_point(link, cycle, load.body, load.point)[1]).max() > STILL:
            continue
        raise SolveError(
            f"load '{load.name}' on {load.body}: this point stands still, so nothing can push "
            "against its motion. Choose a place further from the pivot, or a direction."
        )


def _frictions(link, cycle, sampler, library, notes):
    """One entry for each joint with friction: where it is sized and where it acts."""
    mech = link.mech
    spin = np.einsum("tij,tj->ti", cycle["spin"], cycle["v"])
    slip = np.einsum("tij,tj->ti", cycle["slip"], cycle["v"])
    bare = [
        j.name
        for i, j in enumerate(link.joints)
        if j.name not in mech.interfaces
        and max(np.abs(spin[:, i]).max(), np.abs(slip[:, i]).max()) > 1e-9
    ]
    if bare:
        notes.append(f"no interface at {', '.join(bare)}: no friction there")
    out = []
    for i, joint in enumerate(link.joints):
        iface = mech.interfaces.get(joint.name)
        if iface is None or iface.kind not in (*ROLES, "rolling_bearing"):
            continue
        name = joint.name

        def dim(key, iface=iface, name=name):
            value = iface.dims.get(key)
            return None if value is None else sampler.draw(f"{name}.{key}", value)

        if iface.kind == "rolling_bearing":
            mu = sampler.draw(f"{name}.friction", iface.dims.get("friction", BEARING_MU))
        else:
            a, b = (iface.materials.get(role) for role in ROLES[iface.kind])
            try:
                mu, _ = friction_of(sampler, library, iface, a, b)
            except MissingInput as error:
                notes.append(f"joint {name}: {error.reason}, so no friction there")
                continue
        if iface.kind == "power_screw":
            out += _screw_friction(link, sampler, iface, mu, spin, slip, notes)
            continue
        entry = dict(name=name, kind=iface.kind, source=i, act=i, mu=mu)
        need = {"plain_pin": ("d",), "rolling_bearing": ("d",)}
        sizes = {key: dim(key) for key in need.get(iface.kind, ())}
        if any(v is None for v in sizes.values()):
            missing = ", ".join(k for k, v in sizes.items() if v is None)
            notes.append(f"joint {name}: no {missing}, so no friction there")
            continue
        entry |= sizes
        if iface.kind == "plain_pin":
            entry["thrust"] = _thrust_radii(sampler, iface, sizes["d"])
        if iface.kind in ("plain_pin", "slider"):
            entry["length"] = dim("length")
            if entry["length"] is None:
                notes.append(f"joint {name}: no length, so tilting adds no friction")
        if iface.kind == "slider":
            entry["width"] = dim("width")
        entry["travel"] = slip[:, entry["source"]]
        entry["slot"] = iface.kind == "slider" and joint.kind == "pin_slot"
        if (
            iface.kind == "plain_pin"
            and joint.kind in ("cylindrical", "pin_slot")
            and np.abs(slip[:, i]).max() > SLIDING
        ):
            out += _sliding_pin(joint, iface, entry, spin[:, i], slip[:, i], notes)
            continue
        velocity = slip if iface.kind == "slider" else spin
        entry["sign"] = _smooth(velocity[:, entry["act"]])
        entry["row"] = "slip" if iface.kind == "slider" else "spin"
        out.append(entry)
    return out


def _thrust_radii(sampler, iface, d):
    """Where a thrust along the pin rubs, (n,) each for a push along -z and along +z.

    It is the face that the load case gives, or else a wider one that is drawn, or else
    the pin's own radius.
    """
    outer = iface.dims.get("thrust_od")
    if outer is not None:
        inner = iface.dims.get("thrust_id")
        inner = d if inner is None else sampler.draw(f"{iface.joint}.thrust_id", inner)
        r = face_radius(inner, sampler.draw(f"{iface.joint}.thrust_od", outer))
        return r, r
    out = []
    for way in (-1, 1):
        face = drawn_face(iface, iface.dims["d"].nominal, way)
        out.append(d / 2 if face is None else np.full_like(d, face_radius(*face)))
    return tuple(out)


def _screws(mech):
    """Joints that have a power screw."""
    return {n for n, i in mech.interfaces.items() if i.kind == "power_screw" and n in mech.joints}


def _screw_friction(link, sampler, iface, mu, spin, slip, notes):
    """One friction entry for each nut of a screw: rubbed by its force, felt at the turn."""
    mech, name = link.mech, iface.joint
    if "d" not in iface.dims:
        notes.append(f"joint {name}: no d, so no friction there")
        return []
    d = sampler.draw(f"{name}.d", iface.dims["d"])
    hub = screw_hub(mech, name)
    if hub not in link.index:
        notes.append(f"joint {name}: no turning joint for the screw, so no friction there")
        return []
    nuts = own_nuts(mech, name, _screws(mech))
    if not screw_nuts(mech, name):
        notes.append(
            f"joint {name}: no sliding joint is tied to the screw, so thread friction "
            "comes only from the axial load on this joint"
        )
        nuts = [name]
    elif len(nuts) > 1:
        notes.append(f"joint {name}: {', '.join(nuts)} are all taken as nuts on this screw")
    act, out = link.index[hub], []
    for nut in nuts:
        source = link.index.get(nut)
        key, value = nut_lead(mech, name, iface, nut)
        if value is None or source is None:
            notes.append(f"joint {name}: no lead, so no friction there")
            continue
        lead = sampler.draw(key, value)
        given = iface.dims.get("pitch")
        pitch = None if given is None else sampler.draw(f"{name}.pitch", given)
        problem = thread_problem(d, lead, pitch)
        if problem:
            notes.append(
                f"joint {name}: {problem}, so the thread friction at {nut} is left out of the "
                "drive effort and of every load. Give the pitch"
            )
            continue
        out.append(
            dict(
                name=name,  # the joint that describes the thread, not the nut's guide
                kind=iface.kind,
                source=source,
                act=act,
                mu=mu,
                d=d,
                lead=lead,
                mean=d - (lead if pitch is None else pitch) / 2,
                travel=slip[:, source],
                slot=False,
                sign=_smooth(spin[:, act]),
                row="spin",
            )
        )
    return out


def _thread_rows(link, nut, hub):
    """The rows that are the thread between joint `nut` and the joint `hub` that turns it."""
    return [
        k
        for k, row in enumerate(link.rows)
        if row == ("lead", nut) or row[0] == "follows" and set(row[1:3]) == {nut, hub}
    ]


def _thread_forces(link, s_map, lam):
    """Force along each nut's axis that goes through its thread, (n, T).

    The nut's sliding joint also carries its guide friction, and the drive if it is there,
    so only the thread's own rows are read. Without such a row the drive on that joint
    stands for the screw, and failing that the whole force along the joint is taken.
    """
    mech, out = link.mech, {}
    for name in _screws(mech):
        hub = link.index.get(screw_hub(mech, name))
        for nut in screw_nuts(mech, name):
            i = link.index.get(nut)
            if i is None:
                continue
            along = s_map[6 * i + 2]
            drive = [len(link.rows) - 1]
            for rows in (_thread_rows(link, i, hub), drive, range(len(link.rows))):
                rows = [k for k in rows if along[k]]
                if rows:
                    break
            out[nut] = lam[:, :, rows] @ along[rows]
    return out


def _sliding_pin(joint, iface, entry, spin, slip, notes):
    """A pin that slides as it turns: a friction moment, and a friction force along the slide.

    The two share one rubbing speed, so each gets the part of the friction that opposes it.
    """
    slot = joint.kind == "pin_slot"
    if slot and np.abs(spin).max() > 0:
        notes.append(
            f"joint {joint.name}: the pin turns and slides in a slot. For the loads, its "
            "friction is taken to oppose only the faster of the two at each step"
        )
    rubbing = np.hypot(spin * iface.dims["d"].nominal / 2, slip)
    entry |= dict(slot=slot, spin=spin, slide=slip, eased=0.01 * math.sqrt(np.mean(rubbing**2)))
    return [
        entry | dict(part="turn", sign=_smooth(spin), row="spin"),
        entry | dict(part="slide", sign=_smooth(slip), row="slip"),
    ]


def _magnitude(f, wrench, sample, step):
    """Friction torque or force for the joint wrench (P, 6) at points (P,)."""
    mu = f["mu"][sample]
    if f.get("slot"):  # friction along the slot is no force on its walls
        wrench = wrench * [0.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    if f["kind"] == "rolling_bearing":
        return mu * np.hypot(wrench[:, 0], wrench[:, 1]) * f["d"][sample] / 2
    if f["kind"] == "power_screw":
        dm = f["mean"][sample]
        lead_angle = np.arctan(f["lead"][sample] / (np.pi * dm))
        phi = np.arctan(mu / math.cos(math.radians(15)))
        # Raising unless the joint is seen to move the way the load pushes.
        lowering = wrench[:, 2] * f["travel"][step] < 0
        extra = np.where(
            lowering,
            np.tan(phi - lead_angle) + np.tan(lead_angle),
            np.where(
                phi + lead_angle < np.pi / 2, np.tan(phi + lead_angle) - np.tan(lead_angle), 1e12
            ),
        )
        return np.abs(wrench[:, 2]) * dm / 2 * extra
    if f["length"] is None:
        radial = np.hypot(wrench[:, 0], wrench[:, 1])
    else:  # the sizes of the two `end_forces`, written out as this is where the time goes
        length = f["length"][sample]
        x, y = wrench[:, 0] / 2, wrench[:, 1] / 2
        u, v = wrench[:, 4] / length, wrench[:, 3] / length
        radial = np.sqrt((x + u) ** 2 + (y - v) ** 2) + np.sqrt((x - u) ** 2 + (y + v) ** 2)
    if f["kind"] == "slider":
        # A twist about the slide is a pair of forces on faces `width` apart, on top of the
        # side load. A slot turns freely, and a guide without a width is asked about in
        # `_unsized`.
        if f["width"] is not None:
            radial = radial + 2 * np.abs(wrench[:, 5]) / f["width"][sample]
        return mu * radial
    if "part" in f:
        r = f["d"][sample] / 2
        around = np.abs(f["spin"][step]) * r
        along = np.abs(f["slide"][step])
        if f["slot"]:
            turn = (around > along).astype(float)
            slide = 1.0 - turn
        else:
            speed = np.sqrt(around**2 + along**2 + f["eased"] ** 2)
            turn, slide = around / speed, along / speed
            # The radial force is what is left of the normal force and the friction round the pin.
            radial = radial / np.sqrt(1 + (mu * turn) ** 2)
        return mu * radial * (turn * r if f["part"] == "turn" else slide)
    r = f["d"][sample] / 2  # friction circle of a loose pin
    down, up = f["thrust"]
    out = np.where(wrench[:, 2] > 0, up[sample], down[sample])
    return r * mu / np.sqrt(1 + mu**2) * radial + mu * np.abs(wrench[:, 2]) * out


def _friction_forces(friction, w0, a, key, tell=lambda done: None):
    """Solve m = g(m) at every point. Returns m (P, nf) and which points have locked.

    w0 (P, nf, 6) is each source joint's wrench without friction and a[key] (P, nf, 6,
    nf) its change per unit of friction.

    There can be more than one balance. The one that happens is the one reached as the
    friction rises from zero, so where plain steps do not settle at once, m = s g(m) is
    followed from s = 0 to s = 1. If that path runs away before s = 1, it has locked.
    """
    points, nf = w0.shape[:2]
    sample, step = key[0], key[1]

    def g(m, at):
        out = np.empty((len(at), nf))
        for i, f in enumerate(friction):
            wrench = w0[at, i] + np.einsum("pkl,pl->pk", a[key[2][at], i], m)
            out[:, i] = _magnitude(f, wrench, sample[at], step[at])
        return out

    everything = np.arange(points)
    m = np.zeros((points, nf))
    locked = np.zeros(points, bool)
    first = g(m, everything)
    steps = step.max() + 1
    ref = np.repeat(first.reshape(-1, steps, nf).max(axis=(1, 2)), steps) + 1e-30
    active = everything[first.max(axis=1) > 0]
    value = first[active]
    with np.errstate(over="ignore", invalid="ignore"):
        for i in range(PLAIN):  # cheap, and enough for mild friction
            tell(0.3 * i / PLAIN)
            settled = np.abs(value - m[active]).max(axis=1) <= 1e-10 * ref[active]
            m[active] = value
            active, value = active[~settled], value[~settled]
            if not len(active):
                break
            value = g(value, active)
    if len(active):
        m[active], locked[active] = _follow(g, active, ref[active], nf, tell)
        m[locked] = 0.0
    return m, locked


def _follow(g, points, ref, nf, tell):
    """Follow m = s g(m) from s = 0 to 1 at each of `points`: m, and which have locked."""
    m = np.zeros((len(points), nf))
    s, step = np.zeros(len(points)), np.ones(len(points))
    locked = np.zeros(len(points), bool)
    left = np.arange(len(points))
    while len(left):
        tell(0.3 + 0.7 * float(np.where(locked, 1.0, s).mean()))
        goal = np.minimum(s[left] + step[left], 1.0)
        new, good = _newton(g, points[left], m[left], goal, ref[left])
        m[left[good]], s[left[good]] = new[good], goal[good]
        step[left] *= np.where(good, 2.0, 0.25)
        locked[left] = step[left] < 1e-3
        left = left[~locked[left] & (s[left] < 1)]
    return m, locked


def _newton(g, points, m, s, ref):
    """The root of m = s g(m) near `m`, and whether it is on the branch that m = 0 starts.

    The determinant of I - s g' is 1 at s = 0. It passes through zero where the path runs
    away or turns back, so a root where it is negative belongs to another branch.
    """
    nf = m.shape[1]
    good = np.zeros(len(points), bool)
    left = np.arange(len(points))
    for _ in range(10):
        at, now, most = points[left], m[left], LOCK * ref[left, None]
        value = g(now, at)
        rest = s[left, None] * value - now
        size = ref[left] + now.max(axis=1)
        slope = np.empty((len(left), nf, nf))
        for j in range(nf):
            bumped = now.copy()
            bumped[:, j] += 1e-7 * size
            slope[:, :, j] = (g(bumped, at) - value) / (1e-7 * size)[:, None]
        system = np.eye(nf) - s[left, None, None] * slope
        det = np.linalg.det(system)
        found = np.abs(rest).max(axis=1) <= 1e-9 * size
        good[left] = found & (det > 0)
        go = ~found
        if not go.any():
            break
        system[np.abs(det) < 1e-12] = np.eye(nf)
        step = np.linalg.solve(system[go], rest[go][:, :, None])[:, :, 0]
        left = left[go]
        m[left] = np.clip(now[go] + step, 0.0, most[go])
    return m, good


def _wrench_map(link):
    """S, taking the row multipliers to each joint's (Fx Fy Fz Mx My Mz)."""
    s = np.zeros((6 * len(link.joints), len(link.rows)))
    for k, row in enumerate(link.rows):
        if row[0] == "gear":
            continue
        i = row[1]
        z = 6 * i + (2 if link.linear(i) else 5)
        if row[0] in "TR":
            s[6 * i + row[2] + (3 if row[0] == "R" else 0), k] = 1
        elif row[0] == "lead":
            s[6 * i + 2, k], s[6 * i + 5, k] = 1, -link.joints[i].lead
        elif row[0] == "follows":
            h, ratio = row[2:]
            s[z, k] += 1
            s[6 * h + (2 if link.linear(h) else 5), k] -= ratio
        else:
            s[z, k] = 1
    return s


def _seen(link, s_map, friction, own):
    """What each friction's load depends on: the row multipliers, and other friction.

    It is the whole load of the joint, except that a screw thread rubs under the force the
    thread itself passes on. The nut's guide may carry the drive as well.
    """
    nf = len(friction)
    seen = np.zeros((6 * nf, len(link.rows)))
    own_seen = np.zeros((own.shape[0], 6 * nf, nf))
    for f, entry in enumerate(friction):
        here, there = slice(6 * f, 6 * f + 6), slice(6 * entry["source"], 6 * entry["source"] + 6)
        thread = []
        if entry["kind"] == "power_screw":
            thread = _thread_rows(link, entry["source"], entry["act"])
        if thread:
            seen[6 * f + 2, thread] = s_map[6 * entry["source"] + 2, thread]
        else:
            seen[here] = s_map[there]
            own_seen[:, here] = own[:, there]
    return seen, own_seen


def _length(link, i):
    """Nominal engaged length of joint `i`."""
    iface = link.mech.interfaces.get(link.joints[i].name)
    length = iface.dims.get("length") if iface else None
    return length.nominal if length else LENGTH


def _weights(link, sampler):
    """sqrt of each row's stiffness, (draws, rows). Draw 0 has all joints alike."""
    names = [f"joint {j.name}" for j in link.joints] + [f"gear {g['name']}" for g in link.gears]
    k = np.ones((DRAWS + 1, len(names)))
    for c, name in enumerate(names):  # a stream each, so that adding a joint changes no other
        rng = np.random.default_rng([sampler.seed, zlib.crc32(f"stiffness {name}".encode())])
        k[1:, c] = 3.0 ** rng.uniform(-1, 1, DRAWS)
    out = np.zeros((DRAWS + 1, len(link.rows)))
    for r, row in enumerate(link.rows):
        kind = row[0]
        if kind == "gear":
            out[:, r] = np.sqrt(k[:, len(link.joints) + row[1]])
            continue
        i = row[1]
        angular = kind == "R" or (kind in ("follows", "drive") and not link.linear(i))
        out[:, r] = np.sqrt(k[:, i]) * (_length(link, i) / math.sqrt(12) if angular else 1.0)
    return out


def _tilted(link, cycle, sigma):
    """The Jacobian with each gear row along the tooth normal, tilted by `sigma`."""
    jac = cycle["jac"].copy()
    for g, gear in enumerate(link.gears):
        column = worm.column if gear.get("kind") == "worm" else helical.column
        jac[:, cycle["gear_rows"][g]] = column(
            gear, sigma[g], *(cycle[k][:, g] for k in ("tangent", "radial", "axial"))
        )
    return jac


def _determinacy(link, s_map, u, rank, p, b):
    """Which joint reactions equilibrium alone fixes, and how much the others can move.

    `p` (draws, T, rows, 6G) gives the constraint loads for each draw of the joint
    stiffnesses, and `b` (T, 6G) is the nominal load, without friction.
    """
    nj = len(link.joints)
    worst = np.zeros((nj, 3))
    for t, r in enumerate(rank):
        null = u[t, :, r:]
        if null.shape[1]:
            w = (s_map @ null).reshape(nj, 6, -1)
            for c, part in enumerate((slice(0, 2), slice(2, 3), slice(3, 6))):
                worst[:, c] = np.maximum(worst[:, c], np.linalg.norm(w[:, part], axis=(1, 2)))
    wrench = (np.einsum("dtij,tj->dti", p, b) @ s_map.T).reshape(len(p), len(b), nj, 6)
    wrench[..., 3:] /= np.array([_length(link, i) for i in range(nj)])[:, None]
    peak = np.linalg.norm(wrench[0], axis=-1).max(axis=0)
    off = np.linalg.norm(wrench - wrench[0], axis=-1).max(axis=(0, 1))
    # A joint that carries nothing when all are alike can still carry load when they are not.
    off[off < 1e-9 * peak.max(initial=0)] = 0
    spread = off / np.maximum(np.maximum(peak, off), 1e-30)
    return {
        j.name: Determinacy(*(bool(x <= 1e-6) for x in worst[i]), float(spread[i]))
        for i, j in enumerate(link.joints)
    }


def _dynamics(
    link, cycle, sampler, b, friction, svd, rank, applied, named, notes, tell, whole
) -> Motion:
    n, steps = sampler.n, len(cycle["time"])
    nj, nr, ng, nf = len(link.joints), len(link.rows), len(link.gears), len(friction)
    draws = DRAWS + 1 if whole else min(DRAWS + 1, n)  # else only those that samples have
    draw = np.zeros(n, int)
    draw[1:] = 1 + np.arange(n - 1) % DRAWS
    weights = _weights(link, sampler)[:draws]
    s_map = _wrench_map(link)
    # Friction magnitude m puts -sign * m on the child about or along z.
    onto = np.zeros((steps, 6 * link.n, nf))  # its share of b, per unit magnitude
    own = np.zeros((steps, 6 * nj, nf))  # its share of the wrench of the joint it acts at
    for f, entry in enumerate(friction):
        i = entry["act"]
        onto[:, :, f] = cycle[entry["row"]][:, i] * entry["sign"][:, None]
        along = 0 if entry["slot"] else 2  # Fx in a slot, otherwise Fz
        own[:, 6 * i + (along if entry["row"] == "slip" else 5), f] = -entry["sign"]
    seen, own_seen = _seen(link, s_map, friction, own)
    gear_rows = cycle["gear_rows"]
    cache: dict[tuple, tuple] = {}
    # Projector on the free motions, which makes J^T J invertible for the pseudo-inverse.
    loose = np.arange(6 * link.n)[None] >= rank[:, None]
    free = svd[2].transpose(0, 2, 1) @ (loose[:, :, None] * svd[2])

    def inverse(pattern):
        """lam per unit b (draws, T, rows, 6G), and per unit friction."""
        if pattern not in cache:
            jt = _tilted(link, cycle, pattern).transpose(0, 2, 1)  # (T, 6G, rows)
            w = weights[:, None, :]  # (draws, 1, rows)
            scaled = jt[None] * w[:, :, None, :]  # (draws, T, 6G, rows)
            gram = scaled @ scaled.swapaxes(-1, -2)
            level = np.trace(gram, axis1=-1, axis2=-2)[..., None, None] / gram.shape[-1]
            p = np.linalg.solve(gram + level * free, scaled).swapaxes(-1, -2)
            p = p * w[:, :, :, None]
            cache[pattern] = (p, p @ onto[None])
        return cache[pattern]

    sigma = np.ones((n, steps, ng))
    # The pull that the two runs of a belt share loads its shafts, and grows with what it drives.
    belts = {
        i: belt.solver_tension(sampler, link.mech.belts[g["name"]])
        for i, g in enumerate(link.gears)
        if g.get("kind") == "belt"
    }
    given = b
    worms = [g for g in link.gears if g.get("kind") == "worm"]
    for gear in worms:  # friction goes against the way the worm turns
        turning = np.einsum("tij,tj->ti", cycle["spin"], cycle["v"])[:, gear["a"]]
        gear["slide"] = np.sign(np.where(np.abs(turning) > 1e-9, turning, 0.0))[:, None]
    squeeze = sum(
        belt.together(link.gears[i], cycle["radial"][:, i], np.zeros((n, steps)), tension)
        for i, tension in belts.items()
    )
    share = 0.5 if ng else 1.0  # teeth mostly take a second round, once their sides are known
    for attempt in range(4):
        done = min(attempt * share, 1 - share / 4)

        def within(part, done=done):
            tell(min(done + share * part, 1.0))

        within(0)
        b = given + squeeze
        flat = sigma.reshape(n * steps, ng)
        patterns, which = np.unique(flat, axis=0, return_inverse=True)
        which = which.reshape(n, steps)
        lam = np.zeros((n, steps, nr))
        change = np.zeros((len(patterns), draws, steps, nr, nf))
        for k, pattern in enumerate(patterns):
            p, per_friction = inverse(tuple(pattern))
            change[k] = per_friction
            for d in range(draws):
                some = np.flatnonzero(draw == d)
                got = np.einsum("tij,ntj->nti", p[d], b[some])
                lam[some] = np.where(which[some, :, None] == k, got, lam[some])

        wrench = lam @ s_map.T  # (n, T, 6 nj)
        grow = s_map @ change + own  # (patterns, draws, T, 6 nj, nf)
        m = np.zeros((n, steps, nf))
        jammed = np.zeros((n, steps), bool)
        if nf:
            sample = np.repeat(np.arange(n), steps)
            step = np.tile(np.arange(steps), n)
            at = which.ravel() * draws * steps + draw[sample] * steps + step
            a = (seen @ change + own_seen).reshape(-1, nf, 6, nf)
            w0 = (lam @ seen.T).reshape(n * steps, nf, 6)
            m, jammed = _friction_forces(friction, w0, a, (sample, step, at), within)
            m, jammed = m.reshape(n, steps, nf), jammed.reshape(n, steps)
            pick_at = which, draw[:, None], np.arange(steps)
            total = wrench + np.einsum("ntwf,ntf->ntw", grow[pick_at], m)
            limit = LOCK * np.abs(wrench).max(axis=(1, 2), keepdims=True)
            jammed |= (np.abs(total) > limit + 1e-30).any(axis=2) & (m > 0).any(axis=2)
            # A locked step keeps its frictionless reactions.
            m[jammed] = 0
            lam = lam + np.einsum("ntrf,ntf->ntr", change[pick_at], m)
            wrench = np.where(jammed[:, :, None], wrench, total)
        tooth = lam[:, :, gear_rows]
        push = np.array([g["push"] for g in link.gears])
        wanted = np.where(np.abs(tooth) > 1e-12, push * np.sign(tooth), sigma)
        settled = True
        if belts:
            found = sum(
                belt.together(link.gears[i], cycle["radial"][:, i], tooth[:, :, i], tension)
                for i, tension in belts.items()
            )
            settled = np.allclose(found, squeeze, rtol=1e-6, atol=1e-9)
            squeeze = found
        if attempt == 3 or (settled and np.array_equal(wanted, sigma)):
            break
        sigma = wanted

    _mesh_applied(link, cycle, sigma, lam, belts, applied)

    for gear in worms:
        gear.pop("slide")
    _thrust_on_screws(link, cycle, s_map, lam, applied)
    _push(link, cycle, lam, applied)

    effort = np.where(jammed, np.inf, lam[:, :, -1])
    rubbed: dict[str, np.ndarray] = {}
    for f, entry in enumerate(friction):
        speed = np.einsum("tj,tj->t", cycle[entry["row"]][:, entry["act"]], cycle["v"])
        name = entry["name"]
        rubbed[name] = rubbed.get(name, 0) + m[0, :, f] * entry["sign"] * speed
    wrench = wrench.reshape(n, steps, nj, 6)
    mech = link.mech
    pos, rot = {}, {}
    for name in mech.bodies:
        g, frame = link.group[name], link.within[name]
        pos[name] = cycle["origin"][:, g] + cycle["rot"][:, g] @ frame.origin
        rot[name] = cycle["rot"][:, g] @ frame.rot
    spin = np.einsum("tij,tj->ti", cycle["spin"], cycle["v"])
    link.check_ratios(spin)
    slip = np.einsum("tij,tj->ti", cycle["slip"], cycle["v"])
    names = [j.name for j in link.joints]
    if jammed.any():
        notes.append("friction locks the mechanism at some steps: the effort there is infinite")
    return Motion(
        time=cycle["time"],
        period=cycle["period"],
        drive=cycle["q"],
        pos=pos,
        rot=rot,
        joint_pos={k: cycle["joint_pos"][:, i] for i, k in enumerate(names)},
        joint_rot={k: cycle["joint_rot"][:, i] for i, k in enumerate(names)},
        reaction={k: wrench[:, :, i] for i, k in enumerate(names)},
        spin={k: spin[:, i] for i, k in enumerate(names)},
        slip={k: slip[:, i] for i, k in enumerate(names)},
        mesh_force={g["name"]: lam[:, :, gear_rows[i]] for i, g in enumerate(link.gears)},
        effort=effort,
        jammed=jammed,
        determinate=(
            _determinacy(link, s_map, svd[0], rank, inverse(tuple(sigma[0, 0]))[0], b[0])
            if whole
            else {}
        ),
        applied=applied,
        notes=notes,
        thread_force=_thread_forces(link, s_map, lam),
        friction_power=rubbed,
        parts=_effort_parts(link, friction, named, inverse, sigma[0], m[0]),
        mu={f["name"]: f["mu"] for f in friction},
        unheld=link.unheld,
        pulls=_pulls_of(link, lam),
    )


def _mesh_applied(link, cycle, sigma, lam, belts, applied) -> None:
    """The force of each belt and pair of teeth on the parts it presses, added to `applied`.

    `sigma` (n, T, G) is the flank that carries, `belts` the pull in each belt's runs at rest.
    """
    gear_rows = cycle["gear_rows"]
    for i, gear in enumerate(link.gears):
        if i in belts:
            across, towards = cycle["toward"][:, i, 0], cycle["toward"][:, i, 1]
            found = belt.forces(
                gear, cycle["pitch"][:, i], across, towards, lam[:, :, gear_rows[i]], belts[i]
            )
            for point, force in found:
                for part, joint, way in (("part_a", "a", force), ("part_b", "b", -force)):
                    shaft = link.joints[gear[joint]].child
                    pressed = link.group[gear[part]] != link.group[shaft]
                    applied.setdefault(gear[part] if pressed else shaft, []).append(
                        Applied(gear["name"], (), point, way, np.zeros_like(way))
                    )
            continue
        along, centres = cycle["toward"][:, i, 0], cycle["toward"][:, i, 1]
        shaft = cycle["joint_rot"][:, gear["a"], :, 2]
        column = worm.column if gear.get("kind") == "worm" else helical.column
        normal = column(gear, sigma[:, :, i, None], along, centres, shaft)
        force = lam[:, :, gear_rows[i], None] * normal
        for joint, part, way in ((gear["a"], "part_a", force), (gear["b"], "part_b", -force)):
            shaft = link.joints[joint].child
            pressed = link.group[gear[part]] != link.group[shaft]
            applied.setdefault(gear[part] if pressed else shaft, []).append(
                Applied(gear["name"], (), cycle["pitch"][:, i], way, np.zeros_like(way))
            )


def _pulls_of(link, lam) -> list[Pull]:
    """The belts and racks that carry a drive but whose force is not known."""
    return [
        Pull(follower, leader, rack, tuple(Side(*s) for s in sides))
        for k, follower, leader, rack, sides in link.pulls()
        if np.abs(lam[0, :, k]).max() > 1e-9
    ]


def _thrust_on_screws(link, cycle, s_map, lam, applied):
    """The thread's force on each screw and nut, where it acts, as a body sees it.

    The nut's joint reports it at its own frame, between its own two parts. In truth it acts
    on the screw's axis, between the nut and the screw, so the parts need both to balance.
    """
    for i, (turn, screw, travels) in link.threads.items():
        nut, hub = link.joints[i], link.joints[turn]
        rows = [
            k
            for k, row in enumerate(link.rows)
            if row[0] == "follows" and set(row[1:3]) == {i, turn}
        ]
        along = cycle["joint_rot"][:, i, :, 2]
        force = (lam[:, :, rows] @ s_map[6 * i + 2, rows])[:, :, None] * along
        body = hub.child if link.group[hub.child] == screw else hub.parent
        frame, axis = cycle["joint_pos"][:, i], cycle["screw_at"][i]
        # Where the screw travels, it is pushed off a nut that stays.
        ends = (body, nut.parent) if travels else (nut.child, body)
        for part, point, f in (
            (nut.child, frame, -force),
            (nut.parent, frame, force),
            (ends[0], axis, force),
            (ends[1], axis, -force),
        ):
            applied.setdefault(part, []).append(
                Applied(f"thread at {nut.name}", (), point, f, np.zeros_like(f))
            )
