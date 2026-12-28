"""Motion from real forces: the machine followed through time.

The present solver is told how the machine moves and finds the loads. Here the loads are
given (motor, weights, friction, things that arrive) and the motion is found. The same
constraint rows are used (`kinematics.Linkage`), so joint forces come out in the same axes
and with the same signs as from the present solver.

Each step (semi-implicit Euler): the free motions are the null space of the constraint
Jacobian; the accelerations along them follow from the mass matrix and the forces;
friction and loads against the motion are impulses no larger than they can be, so that a
joint sticks until the force on it overcomes it; then the positions are put back on the
constraints. The run is repeated with half the step until the peaks stop moving.

Typical values only: the spread of the inputs is not followed through time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .checks import belt, helical, spring
from .kinematics import Linkage, SolveError, _cross, move
from .results import Applied, Motion
from .sampling import Sampler
from .solver import (
    _frictions,
    _magnitude,
    _mesh_applied,
    _pulls_of,
    _push,
    _seen,
    _thrust_on_screws,
    _weights,
    _wrench_map,
)

G = 9.80665
STUCK = 1e-6  # rad/s or m/s: slower than this is at rest
SETTLED = 0.002  # the speed has settled when two stretches differ by less than this
CLOSE = 0.02  # peaks that move by less than this on halving the step are good enough
MOST_STEPS = 24000  # in one run
SWEEPS = 30  # rounds of Gauss-Seidel over the friction impulses


class CannotRun(SolveError):
    """What is missing, so that it cannot be followed. Never a pass."""


@dataclass
class Arrival:
    """A weight that arrives on a part, along gravity, against a spring and damper.

    It pushes and never pulls. Give `height` (fallen from) or `speed`.
    """

    body: str
    mass: float  # kg
    stiffness: float  # N/m
    damping: float = 0.0  # N s/m
    height: float = 0.0  # m
    speed: float = 0.0  # m/s
    at: str = ""  # a frame of the part; "" is its centre of mass

    @property
    def meets_at(self) -> float:
        return math.hypot(self.speed, math.sqrt(2 * G * max(self.height, 0.0)))


@dataclass
class Stop:
    """An end stop: a joint that meets a spring and damper at `at` (rad or m)."""

    joint: str
    at: float
    stiffness: float  # N m/rad or N/m
    damping: float = 0.0


@dataclass
class Setting:
    kind: str = "runup"  # runup, impact, or speed (the drive held to its speed)
    time: float = 0.0  # s to follow; 0 lets it choose
    rotor: float = 0.0  # kg m2 of the motor and gearbox, seen at the driven joint
    coast: bool = True  # after the run-up, switch the motor off and let it run down
    arrival: Arrival | None = None
    stop: Stop | None = None
    motor: bool = True  # off: nothing drives the joint, as for a pendulum
    start_speed: float = 0.0  # rad/s or m/s of the driven joint at the start


def missing(mech, setting: Setting) -> list[str]:
    """What keeps this run from being made, in plain words."""
    out = []
    drive = mech.drive
    if drive is None:
        return ["Say which joint the motor drives."]
    if setting.kind == "runup" and setting.motor:
        if drive.servo:
            out.append(
                "A servo is told where to go, so it has no run-up of its own. Choose a plain "
                "motor in the setup."
            )
        elif drive.mode != "continuous":
            out.append(
                "A sweep is a commanded motion. A run-up needs a motor that turns on and on."
            )
        if drive.effort is None:
            out.append("Give the motor's stall torque (or force) in the setup.")
        if drive.no_load is None:
            out.append("Give the motor's no-load speed in the setup.")
    arrival = setting.arrival
    if setting.kind == "impact":
        if arrival is None:
            out.append("Say what arrives: its mass, on which part, and how stiff the landing is.")
        else:
            if arrival.body not in mech.bodies:
                out.append("Choose the part that the weight lands on.")
            elif arrival.at and arrival.at not in mech.bodies[arrival.body].frames:
                out.append(f"{arrival.body} has no frame called {arrival.at}.")
            if not arrival.mass > 0:
                out.append("Give the mass that arrives.")
            if not arrival.stiffness > 0:
                out.append("Give the stiffness of the landing.")
            if arrival.damping < 0 or arrival.height < 0 or arrival.speed < 0:
                out.append("Damping, height and speed cannot be less than zero.")
    if setting.stop:
        if setting.stop.joint not in mech.joints:
            out.append("Choose the joint that meets the stop.")
        if not setting.stop.stiffness > 0:
            out.append("Give the stiffness of the stop.")
    return out


class Machine:
    """One mechanism with its masses and forces, ready to be stepped."""

    def __init__(self, mech, library, setting: Setting):
        self.mech, self.setting = mech, setting
        self.link = link = Linkage(mech)
        self.x0 = link.assemble()
        link.survey(self.x0)
        self.n = link.n
        self.drive = mech.drive
        self.held = setting.kind != "runup"  # the drive row is a constraint
        self.way = math.copysign(1.0, self.drive.speed or 1.0)
        self.notes: list[str] = []
        self.g = np.asarray(mech.gravity, float)
        self.down = self.g / (np.linalg.norm(self.g) or 1.0)
        self.bodies = []  # name, group, mass, com and inertia in the group's axes
        weightless, turnless = [], []
        for name, body in mech.bodies.items():
            group = link.group[name]
            if group == self.n:
                continue
            if body.mass is None or body.mass.nominal <= 0:
                weightless.append(name)
                continue
            frame = link.within[name]
            com = frame.origin + frame.rot @ (np.zeros(3) if body.com is None else body.com)
            inertia = np.zeros((3, 3))
            if body.inertia is None:
                turnless.append(name)
            if body.inertia is not None:
                inertia = frame.rot @ body.inertia @ frame.rot.T
            self.bodies.append((name, group, body.mass.nominal, com, inertia))
        if weightless:
            self.notes.append(f"No mass for {', '.join(weightless)}: taken as weightless.")
        if turnless:
            self.notes.append(
                f"No moment of inertia for {', '.join(turnless)}: the effort of turning them "
                "faster or slower is left out."
            )
        self.s_map = _wrench_map(link)
        sampler = Sampler(0)
        self.stiffness = _weights(link, sampler)[0]
        self.friction = self._friction(library, sampler)
        crossed = [g["name"] for g in link.gears if g.get("kind") in ("bevel", "worm")]
        if crossed:  # where they touch, and a worm's friction, are not followed step by step
            raise CannotRun(
                f"{', '.join(crossed)}: bevel and worm gears cannot be followed through time yet. "
                "The test of one cycle covers them."
            )
        self.sigma = np.ones(len(link.gears))
        self.belts = {
            i: belt.solver_tension(sampler, mech.belts[g["name"]])
            for i, g in enumerate(link.gears)
            if g.get("kind") == "belt"
        }
        self.driven = link.driven
        self.drive_at_0 = link.ref[link.driven]

    def _friction(self, library, sampler):
        """The friction of each joint, read where every free part is moving a little."""
        link = self.link
        rate = np.zeros(len(link.rows))
        rate[-1] = 1.0
        jac = link.evaluate(self.x0)[1]
        v = np.linalg.lstsq(jac, rate, rcond=1e-9)[0]
        null = _null(jac[:-1])
        if null.shape[1] > 1:  # parts the drive does not settle still rub
            v = v + null @ np.random.default_rng(1).uniform(0.3, 1.0, null.shape[1])
        frames = [link._frames(self.x0, i) for i in range(len(link.joints))]
        size = 6 * self.n
        cycle = dict(v=v[None], spin=None, slip=None)
        cycle["spin"], cycle["slip"] = (rows[None] for rows in self._rates(self.x0, frames))
        assert cycle["spin"].shape[2] == size
        notes: list[str] = []
        entries = _frictions(link, cycle, sampler, library, notes)
        self.notes += [n for n in notes if "friction" in n]
        return entries

    def _rates(self, x, frames):
        """Rows giving each joint's relative speed about z, and along it."""
        link, size = self.link, 6 * self.n
        spin = np.zeros((len(link.joints), size))
        slip = np.zeros_like(spin)
        for i, (ep, _, _, pb) in enumerate(frames):
            spin[i] = link.turn(i, ep[:, 2])[:size]
            along = ep[:, 0] if link.joints[i].kind == "pin_slot" else ep[:, 2]
            slip[i] = link.line(x, i, along, pb)[:size]
        return spin, slip

    def mass(self, x, v):
        """The mass matrix, the velocity forces, and each body's (r, w, inertia)."""
        size = 6 * self.n
        out, bias, at = np.zeros((size, size)), np.zeros(size), {}
        p, rot = x
        for name, g, m, com, inertia in self.bodies:
            r = rot[g] @ com
            world = rot[g] @ inertia @ rot[g].T
            k = np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])
            a, b = 6 * g, 6 * g + 3
            out[a:b, a:b] += m * np.eye(3)
            out[a:b, b : b + 3] -= m * k
            out[b : b + 3, a:b] += m * k
            out[b : b + 3, b : b + 3] += world - m * k @ k
            w = v[b : b + 3]
            pull = m * _cross(w, _cross(w, r))
            bias[a:b] += pull
            bias[b : b + 3] += _cross(r, pull) + _cross(w, world @ w)
            at[name] = (r, p[g] + r, world)
        return out, bias, at

    def point(self, x, body, local):
        """World position of a point of a part, and the rows giving its velocity (3, 6G)."""
        link = self.link
        g, frame = link.group[body], link.within[body]
        r = x[1][g] @ (frame.origin + frame.rot @ local)
        rows = np.zeros((3, 6 * self.n))
        if g < self.n:
            rows[:, 6 * g : 6 * g + 3] = np.eye(3)
            k = np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])
            rows[:, 6 * g + 3 : 6 * g + 6] = -k
        return x[0][g] + r, rows

    def carried(self, x, jac, bound, need):
        """The force in every row that holds `need`, as the steady solver works it out.

        Teeth push along the tooth, so also apart and, on a helix, along the shaft; the two
        runs of a belt keep a pull between them that the shafts hold. Both hang on the force
        that drives, so it is found, the side and the pull set from it, and found again.
        """
        link, size = self.link, 6 * self.n
        rows = {w[1]: r for r, w in enumerate(link.rows) if w[0] == "gear"}
        across = {}  # gear -> what unit forces apart and along gear a's shaft do
        for g, gear in enumerate(link.gears):
            ca, u = link._centre(x, gear)
            point = ca + gear["ra"] * u
            shaft = link._frames(x, gear["a"])[0][:, 2]
            across[g] = tuple(
                link._between(x, gear["ga"], gear["gb"], n, point)[:size] for n in (u, shaft)
            )
        weighted = self.stiffness[bound]
        lam = np.zeros(len(link.rows))
        pull = np.zeros(size)
        for _ in range(4):
            full = jac.copy()
            for g, gear in enumerate(link.gears):
                if g not in self.belts:  # a belt's row already runs along its two runs
                    full[rows[g]] = helical.column(gear, self.sigma[g], jac[rows[g]], *across[g])
            solved = np.linalg.lstsq(full[bound].T * weighted, need + pull, rcond=1e-9)[0]
            lam[bound] = solved * weighted
            settled = True
            for g, gear in enumerate(link.gears):
                if g not in self.belts and abs(lam[rows[g]]) > 1e-9:
                    side = gear["push"] * math.copysign(1.0, lam[rows[g]])
                    settled &= side == self.sigma[g]
                    self.sigma[g] = side
            found = np.zeros(size)
            for g, tension in self.belts.items():
                one = np.full((1, 1), lam[rows[g]])
                found += belt.together(link.gears[g], across[g][0][None], one, tension)[0, 0]
            settled &= np.allclose(found, pull, rtol=1e-6, atol=1e-9)
            pull = found
            if settled:
                break
        return lam

    def takes_hold(self) -> float:
        """The time constant of the motor on what it moves, at the start."""
        link = self.link
        rate = np.zeros(len(link.rows))
        rate[-1] = 1.0
        v = np.linalg.lstsq(link.evaluate(self.x0)[1], rate, rcond=1e-9)[0]
        inertia = float(v @ self.mass(self.x0, v)[0] @ v) + self.setting.rotor
        return inertia * abs(self.drive.no_load.nominal) / self.drive.effort.nominal

    def arrival_point(self):
        a = self.setting.arrival
        body = self.mech.bodies[a.body]
        if a.at:
            return body.frames[a.at].origin
        return np.zeros(3) if body.com is None else body.com


def _split(jac, aim):
    """The smallest motion with `jac @ a = aim`, and columns spanning what `jac` leaves free."""
    if not len(jac):
        return np.zeros(jac.shape[1]), np.eye(jac.shape[1])
    u, s, vt = np.linalg.svd(jac)
    rank = int((s > 1e-9 * s.max(initial=1.0)).sum())
    return vt[:rank].T @ ((u[:, :rank].T @ aim) / s[:rank]), vt[rank:].T


def _null(jac):
    return _split(jac, np.zeros(len(jac)))[1]


@dataclass
class State:
    x: tuple
    v: np.ndarray
    fall: float = 0.0  # how far the arriving weight has moved along gravity, m
    speed: float = 0.0  # and its speed
    origin: float = 0.0  # where the point it lands on was at the start


def run(machine: Machine, h: float, duration: float, settle: bool = False, tell=None) -> dict:
    """Follow the machine for `duration` in steps of `h`. Returns arrays over the steps."""
    mech, setting, link = machine.mech, machine.setting, machine.link
    n, size = machine.n, 6 * machine.n
    drive = machine.drive
    motor_on = setting.kind == "runup" and setting.motor
    stall = no_load = 0.0
    if motor_on:
        stall, no_load = drive.effort.nominal, abs(drive.no_load.nominal)
    link.ref = dict(link.drawn)
    for gear in link.gears:
        gear["ref"] = np.zeros(3)
    x = link.assemble()
    jac = link.evaluate(x)[1]
    bound = slice(None) if machine.held else slice(0, -1)  # the rows that are constraints
    rate = np.zeros(len(link.rows))
    v = np.zeros(size)
    held_speed = drive.speed if setting.kind == "speed" else 0.0
    start = held_speed or setting.start_speed
    if start:
        rate[-1] = start
        v = np.linalg.lstsq(jac, rate, rcond=1e-9)[0]
    state = State(x, v)
    arrival = setting.arrival if setting.kind == "impact" else None
    local = machine.arrival_point() if arrival else None
    if arrival:
        state.speed = arrival.meets_at
        state.origin = float(machine.down @ machine.point(x, arrival.body, local)[0])
    stop = setting.stop
    stop_i = link.index.get(stop.joint) if stop else None
    if stop and stop_i is None:
        raise CannotRun(f"{stop.joint} does not move, so it cannot meet a stop.")
    stop_side = 0.0
    if stop:
        stop_side = math.copysign(1.0, stop.at - link.ref[stop_i] or machine.way)

    steps = max(2, int(math.ceil(duration / h)))
    fine, fine_until, jolt = h, 0.0, 0.0
    if motor_on:
        tau = machine.takes_hold()
        if tau < 8 * h:
            fine = max(h / 8, min(h, tau / 4))
            fine_until = min(12 * max(tau, fine), duration / 4)
            steps += int(math.ceil(fine_until / fine))
            if not setting.rotor:  # how hard it takes hold hangs on an inertia not given
                jolt = fine_until
    nj = len(link.joints)
    out = {
        "time": np.zeros(steps),
        "q": np.zeros(steps),
        "speed": np.zeros(steps),
        "torque": np.zeros(steps),
        "wrench": np.zeros((steps, nj, 6)),
        "mesh": np.zeros((steps, len(link.gears))),
        "contact": np.zeros(steps),
        "stop": np.zeros(steps),
        "kinetic": np.zeros(steps),
        "angles": np.zeros((steps, nj)),
        "potential": np.zeros(steps),
        "motor_work": np.zeros(steps),
        "lost": np.zeros(steps),
        "drift": np.zeros(steps),
        "lam": np.zeros((steps, len(link.rows))),
        "sigma": np.ones((steps, len(link.gears))),
        "fraction": np.zeros(steps),
        "against": {
            load.name: np.zeros((steps, 3))
            for load in mech.loads
            if load.direction == "against_motion"
        },
        "x": [],
        "acc": np.zeros((steps, size)),
        "v": np.zeros((steps, size)),
        "switched_off": None,
    }
    lam = np.zeros(len(link.rows))
    m_before = np.zeros(len(machine.friction))
    jac_before, work, lost = None, 0.0, 0.0
    speed_window = max(int(0.1 / h), 50)
    turns: list[int] = []
    end = steps
    off_from = None
    k = 0
    t, coarse = 0.0, h
    while k < end:
        if tell and k % 200 == 0:
            tell(k / end)
        x, v = state.x, state.v
        h = fine if t < fine_until else coarse
        link.accept(x)
        out["angles"][k] = [link.ref[i] for i in range(nj)]
        link.target = (
            machine.drive_at_0 + held_speed * t
            if setting.kind == "speed"
            else machine.drive_at_0
            if machine.held
            else link.ref[machine.driven]
        )
        residual, jac = link.evaluate(x)
        frames = [link._frames(x, i) for i in range(nj)]
        spin, slip = machine._rates(x, frames)
        turning = slip[machine.driven] if link.linear(machine.driven) else spin[machine.driven]
        mass, bias, at = machine.mass(x, v)

        force = -bias
        potential = 0.0
        for name, g, m, _, _ in machine.bodies:
            r, pos, _ = at[name]
            weight = m * machine.g
            force[6 * g : 6 * g + 3] += weight
            force[6 * g + 3 : 6 * g + 6] += _cross(r, weight)
            potential -= float(weight @ pos)
        angle = link.ref[machine.driven] - machine.drive_at_0
        if drive.mode == "continuous" and not link.linear(machine.driven):
            fraction = (angle * machine.way / (2 * math.pi)) % 1
        else:
            fraction = (t / drive.period) % 1 if drive.period < math.inf else 0.0
        for s in _springs(machine, x):
            force += s.force
            potential += s.energy
        resisting = []  # (row, the most it can push, the load's name, the way the row goes)
        for load in mech.loads:
            if link.group[load.body] == n:
                continue
            scale = 1.0
            if load.schedule:
                where, value = zip(*load.schedule, strict=True)
                scale = float(np.interp(fraction, where, value))
            most = load.size.nominal * scale
            _, rows = machine.point(x, load.body, load.point)
            turn = np.zeros((3, size))
            g = link.group[load.body]
            turn[:, 6 * g + 3 : 6 * g + 6] = np.eye(3)
            rows = turn if load.kind == "moment" else rows
            if load.direction == "against_motion":
                moving = rows @ v
                if np.linalg.norm(moving) < STUCK:  # at rest: the way the drive would set off
                    towards = np.zeros(len(link.rows))
                    towards[-1] = machine.way
                    moving = rows @ np.linalg.lstsq(jac, towards, rcond=1e-9)[0]
                length = np.linalg.norm(moving)
                if length > 1e-12:
                    way = moving / length
                    resisting.append((way @ rows, abs(most), load.name, way))
                continue
            direction = load.vector
            if load.direction == "with_body":
                direction = x[1][g] @ (link.within[load.body].rot @ load.vector)
            force += rows.T @ (most * direction)
            if load.kind == "force":
                potential -= float(most * direction @ machine.point(x, load.body, load.point)[0])

        row_drive = turning
        motor = slope = 0.0
        inertia = mass
        if setting.rotor:
            inertia = mass + setting.rotor * np.outer(row_drive, row_drive)
        speed_now = float(row_drive @ v)
        if motor_on and off_from is None:
            slope = stall / no_load
            motor = stall * machine.way - slope * speed_now
            if speed_now * machine.way < 0:  # driven backwards: no more than at standstill
                motor, slope = stall * machine.way, 0.0
            force += row_drive * motor
        # The motor's line is taken at the end of the step, so that a light rotor stays put.
        heavy = inertia + h * slope * np.outer(row_drive, row_drive)

        contact = 0.0
        if arrival:
            point, rows = machine.point(x, arrival.body, local)
            squeeze = state.fall - (float(machine.down @ point) - state.origin)
            closing = state.speed - float(machine.down @ rows @ v)
            if squeeze > 0 or (k == 0 and closing > 0):
                contact = max(0.0, arrival.stiffness * squeeze + arrival.damping * closing)
            force += rows.T @ (contact * machine.down)
            potential += 0.5 * arrival.stiffness * max(squeeze, 0) ** 2
            potential -= arrival.mass * float(np.linalg.norm(machine.g)) * state.fall
        stopping = 0.0
        if stop:
            line = slip if link.linear(stop_i) else spin
            past = (link.ref[stop_i] - stop.at) * stop_side
            if past > 0:
                closing = float(line[stop_i] @ v) * stop_side
                stopping = max(0.0, stop.stiffness * past + stop.damping * closing)
                force -= line[stop_i] * stop_side * stopping
                potential += 0.5 * stop.stiffness * past**2

        jc = jac[bound]
        jdv = np.zeros(len(jc))
        if jac_before is not None:
            jdv = (jc - jac_before) @ v / h
        jac_before = jc.copy()
        aim = -jdv
        particular, null = _split(jc, aim)
        reduced = null.T @ heavy @ null
        if null.shape[1]:
            values = np.linalg.eigvalsh(reduced)
            if values[0] <= 1e-12 * max(values[-1], 1e-12):
                moving = [
                    b
                    for b, g in link.group.items()
                    if g < n and np.abs(null[6 * g : 6 * g + 6]).max() > 1e-6
                ]
                raise CannotRun(
                    f"Something in {', '.join(moving)} can move and has no mass, so its motion "
                    "cannot be found."
                )
        inverse = np.linalg.inv(reduced) if null.shape[1] else reduced
        free = force - heavy @ particular
        acc = particular + null @ (inverse @ (null.T @ free))
        new = v + h * acc

        # Friction and loads against the motion: impulses that bring the joint to rest,
        # no larger than they can be.
        nf = len(machine.friction)
        m = np.zeros(nf)
        rub_rows = []
        if nf:
            own = np.zeros((6 * nj, nf))
            for f, entry in enumerate(machine.friction):
                i = entry["act"]
                line = slip if entry["row"] == "slip" else spin
                sign = math.copysign(1.0, float(line[i] @ v) or 1.0)
                along = 0 if entry["slot"] else 2
                own[6 * i + (along if entry["row"] == "slip" else 5), f] = -sign
                rub_rows.append((i, line[i], along if entry["row"] == "slip" else 5))
            seen, own_seen = _seen(link, machine.s_map, machine.friction, own[None])
            wrench = (seen @ lam + own_seen[0] @ m_before).reshape(nf, 6)
            for f, entry in enumerate(machine.friction):
                i = entry["source"]
                if "travel" in entry:
                    entry["travel"] = slip[i : i + 1] @ v
                if "part" in entry:
                    entry["spin"], entry["slide"] = spin[i : i + 1] @ v, slip[i : i + 1] @ v
                m[f] = _force_of(entry, wrench[f : f + 1])
                if abs(float(rub_rows[f][1] @ v)) < STUCK:
                    m[f] *= drive.static.nominal
        limits = [(row, m[f]) for f, (_, row, _) in enumerate(rub_rows)]
        limits += [(row, most) for row, most, _, _ in resisting]
        impulses = np.zeros(len(limits))
        if limits:
            rows = np.array([row for row, _ in limits])
            cap = h * np.array([most for _, most in limits])
            gives = null @ inverse @ (null.T @ rows.T)  # (6G, k) speed per unit impulse
            own_give = np.einsum("kj,jk->k", rows, gives)
            # Where the drive settles the speed, it rubs in full against it.
            prescribed = own_give <= 1e-12 * (rows * rows).sum(axis=1)
            moving = rows @ new
            impulses = np.where(prescribed & (np.abs(moving) > STUCK), -np.sign(moving) * cap, 0.0)
            for _ in range(SWEEPS):
                biggest = 0.0
                for j in range(len(limits)):
                    if prescribed[j]:
                        continue
                    wanted = impulses[j] - float(rows[j] @ new) / own_give[j]
                    wanted = min(max(wanted, -cap[j]), cap[j])
                    change = wanted - impulses[j]
                    if change:
                        new += gives[:, j] * change
                        impulses[j] = wanted
                        biggest = max(biggest, abs(change) / (cap[j] + 1e-30))
                if biggest < 1e-6:
                    break
        applied = sum((row * p / h for (row, _), p in zip(limits, impulses, strict=True)), 0.0)
        acc = (new - v) / h

        # The forces in the joints: what the constraints had to supply. `heavy` counts the
        # motor's fall in torque within the step, and the rotor's own inertia.
        need = heavy @ acc - force - applied
        motor -= h * slope * float(row_drive @ acc)
        lam = machine.carried(x, jac, bound, need)
        if not machine.held:
            lam[-1] = motor - setting.rotor * float(row_drive @ acc)
        for g in range(len(link.gears)):
            row = next(r for r, what in enumerate(link.rows) if what[0] == "gear" and what[1] == g)
            out["mesh"][k, g] = lam[row]
        out["lam"][k], out["sigma"][k], out["fraction"][k] = lam, machine.sigma, fraction
        for (_, _, name, way), p in zip(resisting, impulses[nf:], strict=True):
            out["against"][name][k] = way * p / h
        wrench = machine.s_map @ lam
        for f, (i, _, column) in enumerate(rub_rows):
            wrench[6 * i + column] += impulses[f] / h
        m_before = np.abs(impulses[:nf]) / h

        kinetic = 0.5 * float(v @ inertia @ v)
        if arrival:
            kinetic += 0.5 * arrival.mass * state.speed**2
        out["time"][k] = t
        out["q"][k] = link.ref[machine.driven]
        out["speed"][k] = speed_now
        out["torque"][k] = lam[-1]
        out["wrench"][k] = wrench.reshape(nj, 6)
        out["contact"][k] = contact
        out["stop"][k] = stopping
        out["kinetic"][k] = kinetic
        out["potential"][k] = potential
        out["motor_work"][k], out["lost"][k] = work, lost
        out["drift"][k] = np.abs(residual[bound]).max(initial=0)
        out["x"].append(x)
        out["v"][k], out["acc"][k] = v, acc

        work += h * lam[-1] * float(row_drive @ (v + new) / 2)
        lost -= float(
            sum(p * (row @ (v + new)) / 2 for (row, _), p in zip(limits, impulses, strict=True))
        )

        if arrival:
            down = arrival.mass * float(np.linalg.norm(machine.g)) - contact
            state.speed += h * down / arrival.mass
            state.fall += h * state.speed
        state.x, state.v = _project(link, move(x, h * new), bound), new
        k += 1
        t += h
        if t >= duration:
            end = k

        if settle and motor_on and off_from is None:
            # Settled when two turns in a row take the same time, or two stretches of time
            # average the same speed where nothing turns right round.
            steady = False
            if link.linear(machine.driven):
                if k % speed_window == 0 and k > 2 * speed_window:
                    a = out["speed"][k - speed_window : k].mean()
                    b = out["speed"][k - 2 * speed_window : k - speed_window].mean()
                    steady = abs(a - b) <= SETTLED * np.abs(out["speed"][:k]).max()
            elif abs(angle) >= 2 * math.pi * (len(turns) + 1):
                turns.append(k)
                if len(turns) > 2:
                    a, b = turns[-1] - turns[-2], turns[-2] - turns[-3]
                    steady = abs(a - b) <= max(SETTLED * a, 2)
            at_rest = (
                k > 4 * speed_window and np.abs(out["speed"][k - speed_window : k]).max() < 1e-4
            )
            if steady or at_rest:
                off_from = k
                out["switched_off"] = t
                end = min(steps, 2 * k) if setting.coast else k
        if off_from is not None and k > off_from + speed_window:
            if np.abs(out["speed"][k - speed_window : k]).max() < 0.01 * np.abs(
                out["speed"][:off_from]
            ).max(initial=1e-9):
                end = k
    for key, value in out.items():
        if isinstance(value, np.ndarray):
            out[key] = value[:k]
    out["against"] = {name: value[:k] for name, value in out["against"].items()}
    out["from"] = jolt  # peaks are looked for after this
    out["off"] = off_from
    out["h"] = coarse
    return out


def _force_of(entry, wrench):
    one = np.zeros(1, int)
    return float(_magnitude(entry, wrench, one, one)[0])


def _project(link, x, bound):
    """Put the positions back on the constraints."""
    residual, jac = link.evaluate(x)
    rows = np.arange(len(link.rows))[bound]
    keep = rows[rows != len(link.rows) - 1]  # the drive is where it got to
    if len(keep) and np.abs(residual[keep]).max() > 1e-10:
        x = move(x, np.linalg.lstsq(jac[keep], -residual[keep], rcond=1e-9)[0])
    return x


def first_step(machine: Machine, duration: float) -> float:
    """A step to start from: well inside the fastest thing that happens."""
    setting = machine.setting
    # A run-up sets its own pace from the motor: three degrees of its fastest shaft a step.
    h = 0.005 if setting.kind == "runup" and setting.motor else duration / 700
    a = setting.arrival if setting.kind == "impact" else None
    if a:
        period = 2 * math.pi * math.sqrt(a.mass / a.stiffness)
        h = min(h, period / 150)
        if a.damping:
            h = min(h, 0.2 * a.mass / a.damping)
    stop = setting.stop
    if stop:
        h = min(h, 0.001)
    drive = machine.drive
    if setting.kind == "runup" and setting.motor:
        fastest = max([1.0, *(abs(r) for r in machine.link.rates.values())])
        h = min(h, 0.08 / (abs(drive.no_load.nominal) * fastest))
    return h


def duration_for(machine: Machine) -> float:
    setting, drive = machine.setting, machine.drive
    if setting.time > 0:
        return setting.time
    a = setting.arrival
    if setting.kind == "impact" and a:
        return 3 * 2 * math.pi * math.sqrt(a.mass / a.stiffness)
    if setting.kind == "speed":
        return drive.period
    return 8.0  # a run-up stops by itself once the speed has settled


def _peaks(found: dict, until: float) -> np.ndarray:
    """The numbers that must stop moving as the step is halved."""
    some = (found["time"] < until) & (found["time"] >= found["from"])
    force = np.linalg.norm(found["wrench"][some][..., :3], axis=-1).max(axis=0)
    speed = np.abs(found["speed"][some]).max(initial=0)
    return np.concatenate([force, [speed, found["contact"][some].max(initial=0)]])


def _change(a: np.ndarray, b: np.ndarray) -> float:
    floor = 0.02 * max(a.max(initial=0), b.max(initial=0), 1e-9)
    big = np.maximum(a, b) > floor
    if not big.any():
        return 0.0
    return float((np.abs(a - b)[big] / np.maximum(a, b)[big]).max())


def follow(machine: Machine, tell=lambda share: None) -> tuple[dict, float]:
    """The run at a step small enough, and how far the peaks moved at the last halving."""
    setting = machine.setting
    duration = duration_for(machine)
    h = first_step(machine, duration)
    if duration / h > MOST_STEPS:
        h = duration / MOST_STEPS
    settle = setting.kind == "runup" and not setting.time
    best = run(machine, h, duration, settle, lambda s: tell(0.4 * s))
    change = math.inf
    for again in range(2):
        off = best["off"]
        # A run-up is compared over the powered part: the run down only loses speed.
        length = best["time"][off] if off else duration
        if length / h > MOST_STEPS:
            break
        found = run(machine, h / 2, length, False, lambda s, a=again: tell(0.4 + 0.2 * (a + s)))
        change = _change(_peaks(best, length), _peaks(found, length))
        if change <= CLOSE:
            break
        h /= 2
        best = run(machine, h, duration, settle) if off else found
    return best, change


def motion_at(machine: Machine, found: dict, steps: np.ndarray) -> Motion:
    """The chosen steps as a `Motion`, so that the usual checks can read them."""
    link, mech = machine.link, machine.mech
    T, nj, size = len(steps), len(link.joints), 6 * link.n
    origin = np.array([found["x"][k][0] for k in steps])
    rot = np.array([found["x"][k][1] for k in steps])
    frames = [[link._frames(found["x"][k], i) for i in range(nj)] for k in steps]
    joint_pos = np.array([[f[3] for f in row] for row in frames])
    joint_rot = np.array([[f[0] for f in row] for row in frames])
    v, acc = found["v"][steps], found["acc"][steps]
    pos, turned = {}, {}
    for name in mech.bodies:
        g, frame = link.group[name], link.within[name]
        pos[name] = origin[:, g] + rot[:, g] @ frame.origin
        turned[name] = rot[:, g] @ frame.rot
    applied: dict[str, list[Applied]] = {}
    none = np.zeros((1, T, 3))

    def act(body, what, at, force, couple=None):
        couple = none if couple is None else couple[None]
        applied.setdefault(body, []).append(Applied(what, (), at, force[None], couple.copy()))

    for name, g, m, com, inertia in machine.bodies:
        r = np.einsum("tij,j->ti", rot[:, g], com)
        w, alpha = v[:, 6 * g + 3 : 6 * g + 6], acc[:, 6 * g + 3 : 6 * g + 6]
        a = acc[:, 6 * g : 6 * g + 3] + np.cross(alpha, r) + np.cross(w, np.cross(w, r))
        world = rot[:, g] @ inertia @ rot[:, g].transpose(0, 2, 1)
        spun = np.einsum("tij,tj->ti", world, w)
        couple = np.einsum("tij,tj->ti", world, alpha) + np.cross(w, spun)
        act(name, "weight and inertia", origin[:, g] + r, m * (machine.g - a), -couple)
    for load in mech.loads:
        g = link.group[load.body]
        if g == link.n:
            continue
        frame = link.within[load.body]
        r = rot[:, g] @ (frame.origin + frame.rot @ load.point)
        amount = np.full(T, load.size.nominal)
        if load.schedule:
            amount = amount * np.interp(found["fraction"][steps], *zip(*load.schedule, strict=True))
        if load.direction == "against_motion":
            push = found["against"][load.name][steps]  # what it took, also where it holds still
        else:
            way = np.broadcast_to(load.vector, (T, 3))
            if load.direction == "with_body":
                way = rot[:, g] @ (frame.rot @ load.vector)
            push = amount[:, None] * way
        if load.kind == "moment":
            act(load.body, load.name, origin[:, g] + r, np.zeros((T, 3)), push)
        else:
            act(load.body, load.name, origin[:, g] + r, push)
    for t, k in enumerate(steps):
        link.ref = dict(enumerate(found["angles"][k]))
        for s in _springs(machine, found["x"][k]):
            for body, at, pushed, couple in s.acts:
                entry = _spring_entry(applied, body, s.name, T)
                entry.point[t], entry.force[0, t], entry.couple[0, t] = at, pushed, couple
    arrival = machine.setting.arrival if machine.setting.kind == "impact" else None
    if arrival:
        local = machine.arrival_point()
        at = np.array([machine.point(found["x"][k], arrival.body, local)[0] for k in steps])
        act(arrival.body, "what arrives", at, found["contact"][steps, None] * machine.down)

    cycle = {
        "joint_pos": joint_pos,
        "joint_rot": joint_rot,
        "screw_at": {i: np.zeros((T, 3)) for i in link.threads},
        "push_at": np.zeros((T, 3)),
        "pitch": np.zeros((T, len(link.gears), 3)),
        "toward": np.zeros((T, len(link.gears), 2, 3)),
        "gear_rows": {w[1]: r for r, w in enumerate(link.rows) if w[0] == "gear"},
    }
    for t, k in enumerate(steps):
        x = found["x"][k]
        for i in link.threads:
            cycle["screw_at"][i][t] = link.screw_point(x, i)
        cycle["push_at"][t] = link.push_point(x)
        for g, gear in enumerate(link.gears):
            ca, u = link._centre(x, gear)
            cycle["pitch"][t, g] = ca + gear["ra"] * u
            cycle["toward"][t, g] = np.cross(joint_rot[t, gear["a"]][:, 2], u), u
    lam = found["lam"][steps][None].copy()
    lam[0, :, -1] = found["torque"][steps]
    _mesh_applied(link, cycle, found["sigma"][steps][None], lam, machine.belts, applied)
    _thrust_on_screws(link, cycle, machine.s_map, lam, applied)
    _push(link, cycle, lam, applied)
    lam_mesh = found["mesh"][steps]

    spin, slip = np.zeros((T, nj)), np.zeros((T, nj))
    for t, k in enumerate(steps):
        rows = machine._rates(found["x"][k], frames[t])
        spin[t], slip[t] = rows[0] @ v[t], rows[1] @ v[t]
    names = [j.name for j in link.joints]
    wrench = found["wrench"][steps][None]
    thread = {link.joints[i].name: wrench[:, :, i, 2] for i in link.threads}
    return Motion(
        time=np.arange(T) / max(T, 1),
        period=1.0,
        drive=found["q"][steps],
        pos=pos,
        rot=turned,
        joint_pos={n: joint_pos[:, i] for i, n in enumerate(names)},
        joint_rot={n: joint_rot[:, i] for i, n in enumerate(names)},
        reaction={n: wrench[:, :, i] for i, n in enumerate(names)},
        spin={n: spin[:, i] for i, n in enumerate(names)},
        slip={n: slip[:, i] for i, n in enumerate(names)},
        mesh_force={g["name"]: lam_mesh[None, :, i] for i, g in enumerate(link.gears)},
        effort=found["torque"][steps][None],
        jammed=np.zeros((1, T), bool),
        determinate={},
        applied=applied,
        thread_force=thread,
        friction_power={},
        parts={"loads": found["torque"][steps]},
        mu={f["name"]: f["mu"] for f in machine.friction},
        unheld=link.unheld,
        pulls=_pulls_of(link, found["lam"][None]),
        load=np.zeros((T, size)),
        angles={n: found["angles"][steps, i] for i, n in enumerate(names)},
    )


@dataclass
class _Sprung:
    """What one spring does with the parts where they are."""

    name: str
    force: np.ndarray  # (6G,) on the moving groups
    energy: float
    acts: list  # (body, point, force, couple) on each part that moves


def _springs(machine: Machine, x) -> list[_Sprung]:
    """The springs' forces at `x`. The link's angles must be those of `x`."""
    link, mech = machine.link, machine.mech
    size, out, none = 6 * machine.n, [], np.zeros(3)
    for item in mech.springs.values():
        rate = item.dims["rate"].nominal
        force, acts = np.zeros(size), []
        if item.kind == "twist":
            i = link.index[item.joint]
            angle = link._coordinate(x, i)
            torque = spring.torque(item, rate, angle)
            axis = link._frames(x, i)[0][:, 2]
            force += link.turn(i, axis)[:size] * torque
            joint = mech.joints[item.joint]
            for body, way in ((joint.child, 1.0), (joint.parent, -1.0)):
                if link.group[body] != link.n:
                    acts.append((body, link._frames(x, i)[3], none, way * torque * axis))
            stored = spring.energy(mech, item, rate, angle)
        else:
            a = machine.point(x, item.a, item.at_a)
            b = machine.point(x, item.b, item.at_b)
            along = b[0] - a[0]
            length = float(np.linalg.norm(along))
            spring.check_length(item, length)
            pull = float(spring.tension(mech, item, rate, length)) * along / length
            for body, (at, rows), way in ((item.a, a, 1.0), (item.b, b, -1.0)):
                if link.group[body] != link.n:
                    force += way * rows.T @ pull
                    acts.append((body, at, way * pull, none))
            stored = spring.energy(mech, item, rate, length)
        out.append(_Sprung(f"spring {item.name}", force, stored, acts))
    return out


def _spring_entry(applied: dict, body: str, name: str, steps: int) -> Applied:
    found = next((a for a in applied.get(body, []) if a.name == name), None)
    if found is None:
        found = Applied(
            name, (), np.zeros((steps, 3)), np.zeros((1, steps, 3)), np.zeros((1, steps, 3))
        )
        applied.setdefault(body, []).append(found)
    return found


def standing(machine: Machine) -> np.ndarray:
    """The force in each joint with everything at rest, what arrives resting on its part."""
    setting = machine.setting
    link = machine.link
    link.ref = dict(link.drawn)
    for gear in link.gears:
        gear["ref"] = np.zeros(3)
    x = link.assemble()
    jac = link.evaluate(x)[1]
    size = 6 * machine.n
    force = np.zeros(size)
    _, _, at = machine.mass(x, np.zeros(size))
    for name, g, m, _, _ in machine.bodies:
        r = at[name][0]
        force[6 * g : 6 * g + 3] += m * machine.g
        force[6 * g + 3 : 6 * g + 6] += np.cross(r, m * machine.g)
    for load in machine.mech.loads:
        g = link.group[load.body]
        if load.direction == "against_motion" or g == machine.n:
            continue
        scale = 1.0
        if load.schedule:
            scale = float(np.interp(0.0, *zip(*load.schedule, strict=True)))
        way = load.vector
        if load.direction == "with_body":
            way = x[1][g] @ (link.within[load.body].rot @ load.vector)
        if load.kind == "moment":
            force[6 * g + 3 : 6 * g + 6] += load.size.nominal * scale * way
        else:
            rows = machine.point(x, load.body, load.point)[1]
            force += rows.T @ (load.size.nominal * scale * way)
    link.accept(x)
    for s in _springs(machine, x):
        force += s.force
    if setting.kind == "impact":
        rows = machine.point(x, setting.arrival.body, machine.arrival_point())[1]
        force += rows.T @ (setting.arrival.mass * machine.g)
    machine.sigma = np.ones(len(link.gears))
    lam = machine.carried(x, jac, slice(None), -force)
    return (machine.s_map @ lam).reshape(len(link.joints), 6)
