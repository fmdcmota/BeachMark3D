"""Positions, velocities and accelerations through one cycle of the drive.

Bodies are in full coordinates: an origin and a rotation matrix each, with velocity
(v of the origin, angular velocity) in world axes. Bodies joined by a `fixed` joint
that has no interface move as one group. Ground is the last group.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .checks import belt, helical, worm
from .model import GROUND, Drive, Frame, Mechanism, Origin, Value

_EYE = np.eye(3)
# Locked translation and rotation axes of the parent frame, by joint kind.
LOCKED = {
    "revolute": ((0, 1, 2), (0, 1)),
    "prismatic": ((0, 1), (0, 1, 2)),
    "cylindrical": ((0, 1), (0, 1)),
    "ball": ((0, 1, 2), ()),
    "pin_slot": ((1,), ()),
    "fixed": ((0, 1, 2), (0, 1, 2)),
    "rides": ((), ()),
    "clutch": ((), (2,)),  # an engaged clutch: it holds the turn and nothing else
}
TOLERANCE = 1e-7  # m or rad
# A loop drawn further open than this is said. Less comes of angles typed with a few digits.
OPEN_BY = 1e-4  # m
OPEN_TURNED = math.radians(0.1)


class SolveError(Exception):
    """The mechanism cannot be moved as asked, or its loads cannot be found."""


def _cross(a, b):
    return np.array(
        [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
    )


def _exp(w):
    angle = math.sqrt(w @ w)
    if angle == 0:
        return _EYE
    x, y, z = w / angle
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return _EYE + math.sin(angle) * k + (1 - math.cos(angle)) * (k @ k)


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def move(x, dx):
    """The configuration moved by the small displacement `dx`, six per moving group."""
    p, rot = x[0].copy(), x[1].copy()
    for g in range(len(dx) // 6):
        p[g] += dx[6 * g : 6 * g + 3]
        rot[g] = _exp(dx[6 * g + 3 : 6 * g + 6]) @ rot[g]
    return p, rot


def _parallel(mech: Mechanism, a, b) -> bool:
    """Whether the axes of two joints run the same way, as the design places the parts."""

    def axis(joint):
        body = mech.bodies.get(joint.parent)
        placed = body.placement if body and joint.parent != GROUND else Frame()
        return (placed @ joint.frame_parent).rot[:, 2]

    return abs(axis(a) @ axis(b)) > 0.999


def turn_tie(mech: Mechanism, name: str) -> tuple[str, float, list[str]] | None:
    """What turns sliding joint `name`: the turning joint it is tied to by `follows`.

    Returns that joint, the travel per rad, and the sliding joints passed on the way. A
    slide that follows another one along the same axis is tied to what turns that one.
    """
    here = mech.joints[name]
    if here.kind != "prismatic":
        return None
    per, via = 1.0, []
    while True:
        up = mech.joints.get(here.follows)
        if up is not None and up.kind != "prismatic":
            return up.name, per * here.ratio, via
        for turn in mech.joints.values():
            if turn.follows == here.name and turn.kind != "prismatic" and turn.ratio:
                return turn.name, per / turn.ratio, via
        if up is None or up.name in (name, *via) or not _parallel(mech, here, up):
            return None
        per *= here.ratio
        via.append(up.name)
        here = up


# The core of a screw is its diameter less this many pitches (ISO minor diameter).
CORE_PITCHES = 1.226869
# The longest pitch taken for granted, as a share of d. A single-start trapezoidal thread
# has about 0.25; a longer lead than this has several starts, and its pitch must be given.
LONGEST_PITCH = 0.3


def screw_hub(mech: Mechanism, name: str) -> str | None:
    """The joint that turns the screw of the power screw on joint `name`."""
    if mech.joints[name].kind != "prismatic":
        return name
    tie = turn_tie(mech, name)
    return tie[0] if tie else None


def screw_nuts(mech: Mechanism, name: str, iface=None) -> list[str]:
    """The joints that pass on the axial force of the screw on joint `name`, one for each nut.

    A joint that only turns passes none of a nut's load. A sliding joint tied to the
    screw's turn is a nut on it if it travels along the screw, or with the lead that is
    given for the screw. A rack on the same shaft does neither.
    """
    own = mech.joints[name]
    if own.kind == "cylindrical" and own.lead is not None:
        return [name]
    nuts = [name] if own.kind == "prismatic" else []
    hub = screw_hub(mech, name)
    if hub:
        iface = iface or mech.interfaces.get(name)
        given = getattr(iface, "dims", {}).get("lead")
        found = []
        for other in mech.joints.values():
            tie = turn_tie(mech, other.name)
            if not tie or tie[0] != hub:
                continue
            lead = abs(tie[1]) * 2 * math.pi
            as_given = given and abs(lead - given.nominal) <= 0.01 * given.nominal
            if as_given or _parallel(mech, other, mech.joints[hub]):
                found.append((len(tie[2]), other.name))
        nuts += [n for _, n in sorted(found, key=lambda f: f[0])]
    if not nuts:
        tied = [own.follows, *(j.name for j in mech.joints.values() if j.follows == name)]
        nuts = [
            t for t in (name, *tied) if t in mech.joints and mech.joints[t].kind == "cylindrical"
        ]
    return list(dict.fromkeys(nuts))


def own_nuts(mech: Mechanism, name: str, claimed, iface=None) -> list[str]:
    """The nuts that the power screw on joint `name` stands for.

    `claimed` are the joints with a power screw of their own. A nut among them is worked
    out there, so that its friction is not counted twice.
    """
    return [n for n in screw_nuts(mech, name, iface) if n == name or n not in claimed]


def design_lead(mech: Mechanism, name: str) -> tuple[float, str] | None:
    """Travel per turn that the design gives joint `name`, m, and where it says so."""
    joint = mech.joints[name]
    if joint.lead:
        return abs(joint.lead) * 2 * math.pi, joint.source
    if joint.kind == "prismatic":
        tie = turn_tie(mech, name)
        if not tie:
            return None
        source = joint.source if joint.follows else mech.joints[tie[0]].source
        return abs(tie[1]) * 2 * math.pi, source
    for nut in screw_nuts(mech, name):
        if mech.joints[nut].kind == "prismatic":
            return design_lead(mech, nut)
    return None


def screw_lead(mech: Mechanism, name: str, iface, nut: str | None = None) -> Value | None:
    """Travel per turn of the screw at `nut`: as given, or else as the design has it.

    A screw with two threads is given the lead of one. The design has that of the other.
    """
    given = iface.dims.get("lead")
    if given is not None:
        tied = design_lead(mech, nut) if nut else None
        if not tied or abs(given.nominal - tied[0]) <= 0.01 * tied[0]:
            return given
        return Value(tied[0], "mm", Origin.DESIGN, tied[1])
    first = [nut] if nut else []
    for j in [*first, *screw_nuts(mech, name, iface)]:
        found = design_lead(mech, j)
        if found and found[0]:
            return Value(found[0], "mm", Origin.DESIGN, found[1])
    return None


def nut_lead(mech: Mechanism, name: str, iface, nut: str) -> tuple[str, Value | None]:
    """The lead at one nut of the screw on joint `name`, and the sampler key for it."""
    lead, usual = screw_lead(mech, name, iface, nut), screw_lead(mech, name, iface)
    same = lead is None or lead.nominal == usual.nominal
    return (f"{name}.lead" if same else f"{name}.lead.{nut}"), lead


def thread_problem(d, lead, pitch=None) -> str | None:
    """Why the diameters of a power screw cannot be worked out, or None if they can.

    `d`, `lead` and `pitch` are samples, nominal first. Without a pitch the thread is
    taken to have one start, which only a short enough lead allows.
    """
    mm = f"{d[0] * 1000:.4g} mm"
    if pitch is None and lead[0] > LONGEST_PITCH * d[0] * (1 + 1e-9):
        return (
            f"the pitch is not given, and a lead of {lead[0] * 1000:.4g} mm is too long for a "
            f"single-start thread on a {mm} screw (over {LONGEST_PITCH} d)"
        )
    if np.any(CORE_PITCHES * (lead if pitch is None else pitch) >= d):
        return f"the pitch leaves no core in a screw of {mm}"
    return None


def open_loops(mech: Mechanism) -> list[str]:
    """`Linkage.open_loops` for a design on its own, without a load case to say what drives it.

    The first joint from the ground that turns or slides is held where it is drawn.
    """
    if not any(j.closure for j in mech.joints.values()):
        return []
    if mech.drive is None:
        moving = [j for j in mech.joints.values() if j.kind != "fixed" and not j.closure]
        grounded = [j for j in moving if GROUND in (j.parent, j.child)]
        if not moving:
            return []
        mech = replace(mech, drive=Drive((grounded or moving)[0].name))
    try:
        link = Linkage(mech)
        link.assemble()
    except SolveError as error:
        return [str(error)]
    return link.open_loops()


class Stuck(SolveError):
    """The parts do not fit together somewhere the drive is meant to take them."""


class Linkage:
    """The mechanism as constraint rows. `rows` names each row of the Jacobian."""

    def __init__(self, mech: Mechanism):
        self.used = {}  # closing joint -> (most it is left apart, m, the play, joints)
        self.mech = mech
        self.notes: list[str] = []
        # Called as the work goes on, with the share of the steps done; may raise to give it up.
        self.alive = lambda done=0.0: None
        # A fixed joint that something is said about stays: its own checks, or a gear mesh
        # that goes by its name, as for a ring gear held still.
        named = {
            *mech.interfaces,
            *(n for g in mech.gears.values() for n in (g.joint_a, g.joint_b)),
        }
        merged = [
            j
            for j in mech.joints.values()
            if j.kind == "fixed" and j.name not in named and not j.closure
        ]
        root = {b: b for b in [GROUND, *mech.bodies]}

        def find(b):
            while root[b] != b:
                b = root[b]
            return b

        for j in mech.joints.values():
            for end in (j.parent, j.child):
                if end not in root:
                    raise SolveError(f"joint {j.name} is on {end}, which is not a part")
        for j in merged:
            a, b = find(j.parent), find(j.child)
            if a != b:
                if b == GROUND:
                    a, b = b, a
                root[b] = a
        self.notes += [f"{j.child}: {j.source}" for j in merged if j.source.startswith("assumed")]
        heads = [b for b in mech.bodies if find(b) == b and b != GROUND]
        self.n = len(heads)  # moving groups
        index = {h: i for i, h in enumerate(heads)} | {GROUND: self.n}
        base = {h: mech.bodies[h].placement for h in heads} | {GROUND: Frame()}
        self.group = {b: index[find(b)] for b in root}
        self.within = {  # pose of each body in its group
            b: base[find(b)].inverse() @ (mech.bodies[b].placement if b != GROUND else Frame())
            for b in root
        }
        self.start = (
            np.array([base[h].origin for h in heads] + [np.zeros(3)], float),
            np.array([base[h].rot for h in heads] + [_EYE], float),
        )

        # A second fixed joint between parts that already move as one would be given no load,
        # and the loads everywhere else would be worked out as if it were not there.
        for j in mech.joints.values():
            if j.kind == "fixed" and j.closure and find(j.parent) == find(j.child):
                raise SolveError(
                    f"joint {j.name}: {j.parent} and {j.child} are already held rigidly "
                    "together, and how a load is shared between two such joints is not worked "
                    f"out. Remove {j.name}, or split one of the two parts in two"
                )
        self.joints = [j for j in mech.joints.values() if j not in merged]
        self.index = {j.name: i for i, j in enumerate(self.joints)}
        self.ends = []  # parent group, child group, parent frame, child frame
        for j in self.joints:
            if j.kind not in LOCKED:
                raise SolveError(f"joint {j.name}: unknown kind {j.kind!r}")
            self.ends.append(
                (
                    self.group[j.parent],
                    self.group[j.child],
                    self.within[j.parent] @ j.frame_parent,
                    self.within[j.child] @ j.frame_child,
                )
            )
            if j.kind == "rides":
                self.notes.append(f"joint {j.name}: cam contact is not supported and is left out")

        if mech.drive is None or mech.drive.joint not in self.index:
            raise SolveError("no drive is given on a moving joint")
        self.driven = self.index[mech.drive.joint]
        self.ref = {i: self.joints[i].turn for i in range(len(self.joints))}
        self.ref = {i: self._coordinate(self.start, i) for i in range(len(self.joints))}
        self.drawn = dict(self.ref)
        self.threads, self.unheld = self._threads()
        self.gears = self._gears()
        self.stride = 0.1  # rad or 2 mm, until `survey` knows how fast the parts turn
        self.rates: dict[int, float] = {}
        self.rows = self._rows()
        self.const = [0.0] * len(self.rows)
        self.target = self.ref[self.driven]
        r = self.evaluate(self.start)[0]
        for k, row in enumerate(self.rows):
            if row[0] == "follows":
                self.const[k] = r[k]

    def linear(self, i: int) -> bool:
        return self.joints[i].kind == "prismatic"

    def _ties(self):
        """(joint, the joint it moves with, ratio) for each `follows` between moving joints.

        A nut that follows another nut is tied to the screw's turn, as it sits on the thread.
        """
        out = []
        for i, joint in enumerate(self.joints):
            h = self.index.get(joint.follows)
            if h is None:
                continue
            ratio = joint.ratio
            tie = turn_tie(self.mech, joint.name)
            if tie and tie[2] and tie[0] in self.index:
                if _parallel(self.mech, joint, self.mech.joints[tie[0]]):
                    h, ratio = self.index[tie[0]], tie[1]
            out.append((i, h, ratio))
        return out

    def _rigid(self):
        """For each group, the one it is bolted or pressed to, or itself."""
        root = list(range(self.n + 1))

        def find(g):
            while root[g] != g:
                g = root[g]
            return g

        for j in self.joints:
            if j.kind == "fixed" and not j.closure:
                root[find(self.group[j.parent])] = find(self.group[j.child])
        return [find(g) for g in range(self.n + 1)]

    def _threads(self):
        """The nuts whose force goes into a screw: travel along the axis it turns about.

        {sliding joint: (turning joint, screw's group, whether the screw travels with the
        nut's joint)}, and the (turning, sliding) pairs where nothing is seen to hold the
        screw along its axis.
        """
        rigid, out, unheld = self._rigid(), {}, []
        axis = [self._frames(self.start, i)[0][:, 2] for i in range(len(self.joints))]
        for i, h, _ in self._ties():
            if self.linear(i) == self.linear(h):
                continue
            s, t = (i, h) if self.linear(i) else (h, i)
            if abs(axis[s] @ axis[t]) < 0.999:
                continue  # across the axis, as a rack runs past its pinion
            nut_side = [rigid[g] for g in self.ends[s][:2]]
            # The end of the turning joint that is the screw, and not what it turns in.
            screw, other = self.ends[t][1], self.ends[t][0]
            if screw == self.n:
                screw = other
            holders = [
                rigid[g]
                for k, ends in enumerate(self.ends)
                if self.joints[k].kind == "revolute"
                and screw in ends[:2]
                and abs(axis[k] @ axis[t]) > 0.999
                for g in ends[:2]
                if g != screw
            ]
            if rigid[screw] == nut_side[1]:
                continue
            if nut_side[0] in holders:
                out[s] = (t, screw, False)
            elif nut_side[1] in holders:
                out[s] = (t, screw, True)
            else:
                unheld.append((self.joints[t].name, self.joints[s].name))
        return out, unheld

    def pulls(self):
        """The `follows` rows that a belt, chain or rack would carry.

        (row, follower, leader, whether one of them slides, the two sides). A side is
        (joint, joints that hold that part against the pull, parts that carry it).
        """
        rigid, out = self._rigid(), []
        frames = [self._frames(self.start, i) for i in range(len(self.joints))]

        def inline(a, b, coaxial):
            z = frames[a][0][:, 2]
            off = frames[b][3] - frames[a][3]
            if abs(z @ frames[b][0][:, 2]) < 0.999:
                return False
            return not coaxial or np.linalg.norm(off - z * (z @ off)) < 1e-6

        def side(e):
            moving = self.ends[e][1] if self.ends[e][1] != self.n else self.ends[e][0]
            bolted = {rigid[moving]}
            joints = [
                j.name
                for k, j in enumerate(self.joints)
                if self.linear(k) == self.linear(e)
                and j.kind != "fixed"
                and bolted & {rigid[g] for g in self.ends[k][:2]}
                and inline(e, k, not self.linear(e))
            ]
            bodies = tuple(b for b, g in self.group.items() if rigid[g] in bolted and b != GROUND)
            return self.joints[e].name, tuple(joints), bodies

        for k, row in enumerate(self.rows):
            if row[0] != "follows":
                continue
            i, h, ratio = row[1:]
            slides = self.linear(i), self.linear(h)
            if all(slides):
                continue
            if any(slides):
                if inline(i, h, False):
                    continue  # along the axis: a screw
            elif inline(i, h, True) and abs(ratio - 1) < 1e-9:
                continue  # one shaft, or a coupling in line
            names = self.joints[i].name, self.joints[h].name
            out.append((k, *names, any(slides), (side(i), side(h))))
        return out

    def screw_point(self, x, s):
        """The point on the screw's axis level with the nut on sliding joint `s`."""
        ep, _, _, pt = self._frames(x, self.threads[s][0])
        z = ep[:, 2]
        return pt + z * (z @ (self._frames(x, s)[3] - pt))

    def tie_row(self, x, i):
        """`coordinate_row`, but a nut's travel is measured from its screw.

        The force in the tie then acts between the two on the screw's axis, so that the
        screw's bearing gets the thrust and a screw beside its guide tilts the nut. The
        screw does not travel against what holds it, so the motion is the same either way.
        """
        if i not in self.threads:
            return self.coordinate_row(x, i)
        _, screw, travels = self.threads[i]
        ep = self._frames(x, i)[0]
        parent, child = self.ends[i][:2]
        level = self.screw_point(x, i)
        if travels:
            return self._between(x, screw, parent, ep[:, 2], level)
        return self._between(x, child, screw, ep[:, 2], level)

    def _gears(self):
        out = []
        for mesh in self.mech.gears.values():
            need = ("teeth_a", "teeth_b", "module", "pressure_angle")
            missing = [n for n in need if n not in mesh.dims]
            if missing or mesh.joint_a not in self.index or mesh.joint_b not in self.index:
                self.notes.append(
                    f"gear mesh {mesh.name} is left out: "
                    f"{', '.join(missing) or 'one of its joints'} is not given"
                )
                continue
            teeth_a, teeth_b, module, alpha = (mesh.dims[n].nominal for n in need)
            a, b = self.index[mesh.joint_a], self.index[mesh.joint_b]
            # The part with the teeth may be pressed onto the one that the joint carries.
            part_a = mesh.part_a or self.joints[a].child
            part_b = mesh.part_b or self.joints[b].child
            psi = helical.nominal(mesh)
            module, alpha = helical.transverse(module, alpha, psi)
            z = self._frames(self.start, a)[0][:, 2]
            if abs(z @ self._frames(self.start, b)[0][:, 2]) < 0.9998:  # 1 degree
                sizes = teeth_a, teeth_b, module, alpha
                out.append(worm.crossed(self, mesh, a, b, *sizes))
                continue
            if "worm_diameter" in mesh.dims:
                raise SolveError(f"gear mesh {mesh.name}: a worm's shaft is square to its wheel's")
            between = self._frames(self.start, b)[3] - self._frames(self.start, a)[3]
            apart = float(np.linalg.norm(between - z * (z @ between)))
            count = abs(teeth_b - teeth_a) if mesh.internal else teeth_a + teeth_b
            made_for = module * count / 2
            if apart < 1e-9 or count == 0:
                raise SolveError(f"gear mesh {mesh.name}: both gears turn about the same axis")
            if abs(apart - made_for) > 0.05 * module:
                self.notes.append(
                    f"gear mesh {mesh.name}: the shafts are {apart * 1000:.4g} mm apart, but these "
                    f"teeth are made for {made_for * 1000:.4g} mm"
                )
            # The teeth set the ratio, so the pitch circles share the real distance between
            # the shafts, and the pressure angle changes to suit (the base circles stay).
            lean = math.cos(alpha) * made_for / apart
            gear = dict(
                name=mesh.name,
                a=a,
                b=b,
                ga=self.group[part_a],
                gb=self.group[part_b],
                part_a=part_a,
                part_b=part_b,
                ra=apart * teeth_a / count,
                rb=apart * teeth_b / count,
                alpha=math.acos(lean) if lean < 1 else 0.0,
                lean=-math.tan(psi),
                level=self._level(mesh, a, b),
                sign=-1.0 if mesh.internal else 1.0,
                # Which way the pitch point lies from a, seen towards b, and which way the
                # tooth force pushes a along that line. A ring gear is pushed outwards.
                way=-1.0 if mesh.internal and teeth_b > teeth_a else 1.0,
                push=1.0 if mesh.internal and teeth_a > teeth_b else -1.0,
            )
            ga, gb = gear["ga"], gear["gb"]
            u = np.cross(z, _EYE[np.argmin(np.abs(z))])
            gear["z"], gear["u"] = z, u / np.linalg.norm(u)
            gear["rot_a"], gear["rot_b"] = self.start[1][ga].copy(), self.start[1][gb].copy()
            gear["centre"] = self._centre(self.start, gear)[1]
            gear["ref"] = np.zeros(3)  # turn of a, turn of b, turn of the line of centres
            out.append(gear)
        belts = (belt.coupling(self, b) for b in self.mech.belts.values())
        return out + [found for found in belts if found]

    def _level(self, mesh, a, b):
        """How far along its axis from joint a the teeth meet."""
        origin, axis = self._frames(self.start, a)[3], self._frames(self.start, a)[0][:, 2]
        # Where the teeth are drawn says it best; a gear may be keyed well to one side of them.
        for part, joint in ((mesh.part_a, a), (mesh.part_b, b)):
            name = part or self.joints[joint].child
            body = self.mech.bodies.get(name)
            if body is None or body.teeth is None:
                continue
            point, normal = body.teeth
            g, held = self.group[name], self.within[name]
            turn = self.start[1][g] @ held.rot
            if abs(axis @ (turn @ normal)) > 0.999:
                world = self.start[0][g] + self.start[1][g] @ held.origin + turn @ point
                return float(axis @ (world - origin))
        at = {}
        for part, joint in ((mesh.part_a, a), (mesh.part_b, b)):
            body = self.joints[joint].child
            if part and part != body:
                on = self.mech.fixed_to(part, through_fits=True).get(body)
                if on is None:
                    raise SolveError(f"gear mesh {mesh.name}: {part} is not fixed to {body}")
                g = self.group[part]
                frame = on.frame_parent if on.parent == part else on.frame_child
                hub = (self.within[part] @ frame).origin
                at[part] = axis @ (self.start[0][g] + self.start[1][g] @ hub - origin)
        if len(at) == 2 and abs(np.ptp(list(at.values()))) > 1e-3:
            self.notes.append(
                f"gear mesh {mesh.name}: {' and '.join(at)} do not sit at the same height; "
                f"the teeth are taken to meet at {list(at)[0]}"
            )
        return next(iter(at.values()), 0.0)

    def _frames(self, x, i):
        """Parent joint axes and origin, child joint axes and origin, in the world."""
        p, rot = x
        gp, gc, fp, fc = self.ends[i]
        return (
            rot[gp] @ fp.rot,
            p[gp] + rot[gp] @ fp.origin,
            rot[gc] @ fc.rot,
            p[gc] + rot[gc] @ fc.origin,
        )

    def pushed(self) -> str:
        """The part that a sliding drive pushes: the driven joint's child, unless it is still."""
        joint = self.mech.joints[self.mech.drive.joint]
        return joint.child if self.group[joint.child] < self.n else joint.parent

    def push_point(self, x):
        """Where the drive acts: `[drive] at`, or else on the driven joint's axis."""
        at = self.mech.drive.at
        if at is None:
            return self._frames(x, self.driven)[3]
        body = self.pushed()
        g, frame = self.group[body], self.within[body]
        return x[0][g] + x[1][g] @ (frame.origin + frame.rot @ at)

    def _coordinate(self, x, i):
        ep, pa, ec, pb = self._frames(x, i)
        if self.linear(i):
            return float(ep[:, 2] @ (pb - pa))
        raw = math.atan2(ec[:, 0] @ ep[:, 1], ec[:, 0] @ ep[:, 0])
        return self.ref[i] + _wrap(raw - self.ref[i])

    def _centre(self, x, gear):
        """Gear a's centre, level with the teeth, and the way from it to the pitch point."""
        ca = self._frames(x, gear["a"])[3]
        cb = self._frames(x, gear["b"])[3]
        u = gear["way"] * (cb - ca)
        z = self._frames(x, gear["a"])[0][:, 2]
        u -= z * (z @ u)
        return ca + gear["level"] * z, u / math.sqrt(u @ u)

    def _contact(self, x, gear):
        """Pitch point, the way gear a's teeth go there, and the way from a towards b."""
        if "contact" in gear:  # bevel and worm
            return gear["contact"](self, x, gear)
        ca, u = self._centre(x, gear)
        way = _cross(self._frames(x, gear["a"])[0][:, 2], u)
        return ca + gear["ra"] * u, way, u

    def _angles(self, x, gear):
        if "angles" in gear:
            return gear["angles"](self, x, gear)
        z, u = gear["z"], gear["u"]
        v = _cross(z, u)
        out = []
        for g, rot0 in ((gear["ga"], gear["rot_a"]), (gear["gb"], gear["rot_b"])):
            turned = x[1][g] @ rot0.T @ u
            out.append(math.atan2(turned @ v, turned @ u))
        line = self._centre(x, gear)[1]
        out.append(
            math.atan2(line @ _cross(z, gear["centre"]), line @ gear["centre"]),
        )
        return gear["ref"] + _wrap(np.array(out) - gear["ref"])

    def _geared(self):
        """Tells whether the teeth alone set the ratio of two joints, and through which meshes.

        They do where the two mesh, or are linked by meshes between joints on one part. On
        a planet carrier the ratio also depends on what turns the carrier.
        """
        trains = []  # (joints, mesh names)
        for gear in self.gears:
            a, b = gear["a"], gear["b"]
            if self.joints[a].parent != self.joints[b].parent:
                continue
            joined = [t for t in trains if t[0] & {a, b}]
            trains = [t for t in trains if t not in joined]
            trains.append(
                (
                    {a, b}.union(*(t[0] for t in joined)),
                    [n for t in joined for n in t[1]] + [gear["name"]],
                )
            )

        def through(i, h):
            direct = [g["name"] for g in self.gears if {g["a"], g["b"]} == {i, h}]
            return direct or next((names for joints, names in trains if {i, h} <= joints), [])

        return through

    def check_ratios(self, spin):
        """Stop where the teeth and a `follows` give two different ratios. `spin` is (T, joints)."""
        for i, h, ratio, meshes in self.geared:
            follower, leader = spin[:, i], spin[:, h]
            said = ratio * leader
            if np.abs(follower - said).max() <= 0.01 * np.abs(said).max() + 1e-9:
                continue
            turns = follower @ leader / (leader @ leader)
            teeth = "the teeth"
            if len(meshes) == 1 and meshes[0] in self.mech.gears:
                dims = self.mech.gears[meshes[0]].dims
                teeth = f"{dims['teeth_a'].nominal:g} and {dims['teeth_b'].nominal:g} teeth"
            raise SolveError(
                f"{', '.join(f'[gear.{n}]' for n in meshes)}: {teeth} turn "
                f"{self.joints[i].name} {turns:.3g} times as fast as {self.joints[h].name}, "
                f"but the design says {ratio:.3g}; change one of them"
            )

    def _rows(self):
        rows = []
        geared, self.geared = self._geared(), []
        ties = {i: (h, ratio) for i, h, ratio in self._ties()}
        for i, j in enumerate(self.joints):
            translate, rotate = LOCKED[j.kind]
            rows += [("T", i, k) for k in translate] + [("R", i, k) for k in rotate]
            if j.kind == "cylindrical" and j.lead is not None:
                rows.append(("lead", i))
            if i in ties:
                h, ratio = ties[i]
                meshes = geared(i, h)
                if meshes:  # the teeth turn it; `check_ratios` compares the two
                    self.geared.append((i, h, ratio, meshes))
                else:
                    rows.append(("follows", i, h, ratio))
            elif j.follows:
                self.notes.append(f"joint {j.name}: follows {j.follows}, which does not move")
        rows += [("gear", g) for g in range(len(self.gears))]
        rows.append(("drive", self.driven))
        return rows

    def line(self, x, i, n, point):
        """Row for n.(v of child - v of parent) at `point`, over all groups and ground."""
        gp, gc = self.ends[i][:2]
        return self._between(x, gc, gp, n, point)

    def _between(self, x, g1, g0, n, point):
        out = np.zeros(6 * self.n + 6)
        out[6 * g1 : 6 * g1 + 3] += n
        out[6 * g1 + 3 : 6 * g1 + 6] += _cross(point - x[0][g1], n)
        out[6 * g0 : 6 * g0 + 3] -= n
        out[6 * g0 + 3 : 6 * g0 + 6] -= _cross(point - x[0][g0], n)
        return out

    def turn(self, i, n):
        """Row for n.(angular velocity of child - of parent)."""
        gp, gc = self.ends[i][:2]
        out = np.zeros(6 * self.n + 6)
        out[6 * gc + 3 : 6 * gc + 6] += n
        out[6 * gp + 3 : 6 * gp + 6] -= n
        return out

    def coordinate_row(self, x, i):
        ep, _, _, pb = self._frames(x, i)
        return self.line(x, i, ep[:, 2], pb) if self.linear(i) else self.turn(i, ep[:, 2])

    def evaluate(self, x):
        """Residual and Jacobian of every constraint row."""
        r = np.zeros(len(self.rows))
        jac = np.zeros((len(self.rows), 6 * self.n + 6))
        frames = [self._frames(x, i) for i in range(len(self.joints))]
        error = {}
        for k, row in enumerate(self.rows):
            kind = row[0]
            if kind == "gear":
                gear = self.gears[row[1]]
                point, way, _ = self._contact(x, gear)
                jac[k] = self._between(x, gear["ga"], gear["gb"], way, point)
                if gear.get("kind") == "belt":
                    jac[k] = belt.row(self, x, gear)
                a, b, line = self._angles(x, gear)
                r[k] = gear["ra"] * (a - line) + gear["sign"] * gear["rb"] * (b - line)
                continue
            i = row[1]
            ep, pa, ec, pb = frames[i]
            joint = self.joints[i]
            if kind == "T":
                axis = row[2]
                jac[k] = self.line(x, i, ep[:, axis], pb)
                r[k] = ep[:, axis] @ (pb - pa) - (joint.slide if axis == 2 else 0.0)
            elif kind == "R":
                jac[k] = self.turn(i, ep[:, row[2]])
                if i not in error:
                    if len(LOCKED[joint.kind][1]) == 2:
                        error[i] = _cross(ep[:, 2], ec[:, 2])
                    else:
                        c, s = math.cos(joint.turn), math.sin(joint.turn)
                        rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
                        e = ec @ (ep @ rz).T
                        error[i] = 0.5 * np.array(
                            [e[2, 1] - e[1, 2], e[0, 2] - e[2, 0], e[1, 0] - e[0, 1]]
                        )
                r[k] = ep[:, row[2]] @ error[i]
            elif kind == "lead":
                jac[k] = self.line(x, i, ep[:, 2], pb) - joint.lead * self.turn(i, ep[:, 2])
                angle = self._coordinate(x, i)
                r[k] = ep[:, 2] @ (pb - pa) - joint.slide - joint.lead * (angle - joint.turn)
            elif kind == "follows":
                h, ratio = row[2:]
                jac[k] = self.tie_row(x, i) - ratio * self.tie_row(x, h)
                q = self._coordinate(x, i) - ratio * self._coordinate(x, h)
                r[k] = q - self.const[k]
            else:  # drive
                if self.linear(i):
                    jac[k] = self.line(x, i, ep[:, 2], self.push_point(x))
                else:
                    jac[k] = self.turn(i, ep[:, 2])
                off = self._coordinate(x, i) - self.target
                r[k] = off if self.linear(i) else _wrap(off)
        return r, jac[:, : 6 * self.n]

    def newton(self, x, target, weight=1.0):
        """The configuration with the drive at `target`, and its residual."""
        self.target = target
        for _ in range(40):
            r, jac = self.evaluate(x)
            if np.abs(r).max(initial=0) < 1e-12:
                break
            scale = np.broadcast_to(weight, r.shape)
            dx = np.linalg.lstsq(jac * scale[:, None], -r * scale, rcond=1e-10)[0]
            size = np.abs(dx).max(initial=0)
            if size < 1e-13:
                break
            x = move(x, dx * min(1.0, 0.5 / size))
        return x, self.evaluate(x)[0]

    def accept(self, x):
        """Remember the angles here, so that they stay continuous."""
        self.ref = {i: self._coordinate(x, i) for i in range(len(self.joints))}
        for gear in self.gears:
            gear["ref"] = self._angles(x, gear)

    def _loop(self, i: int) -> list[int]:
        """The joints round the loop that joint `i` closes."""
        up = {
            gc: (gp, j)
            for j, (gp, gc) in enumerate(e[:2] for e in self.ends)
            if gp != gc and not self.joints[j].closure
        }

        def path(g):
            found = set()
            while g in up and up[g][1] not in found:
                g, j = up[g]
                found.add(j)
            return found

        a, b = self.ends[i][:2]
        return sorted((path(a) ^ path(b)) | {i})

    def _play(self, i: int) -> float:
        """How far the closing joint `i` may be apart, from the clearances round its loop."""
        total = 0.0
        for j in self._loop(i):
            iface = self.mech.interfaces.get(self.joints[j].name)
            if iface is None or iface.kind not in ("plain_pin", "slider"):
                continue
            gap = iface.dims.get("clearance") or iface.drawn_clearance
            total += gap.nominal / 2 if gap else 0.0
        return total

    def _fits(self, x, target) -> bool:
        """Whether the play takes up what is left apart at `x`. It keeps the most it took."""
        if not self.mech.slack:
            return False
        held = [1.0 if r[0] == "gear" or self.joints[r[1]].closure else 1e3 for r in self.rows]
        other, r = self.newton(x, target, np.array(held))
        apart = {}
        for k, row in enumerate(self.rows):
            closing = row[0] in ("T", "R") and self.joints[row[1]].closure
            if closing and row[0] == "T":
                axis = self._frames(other, row[1])[0][:, row[2]]
                apart[row[1]] = apart.get(row[1], 0) + r[k] * axis
            elif abs(r[k]) > 1e-4:  # no play takes up an error anywhere else
                return False
        found = {i: float(np.linalg.norm(v)) for i, v in apart.items()}
        if not found or any(size > self._play(i) + TOLERANCE for i, size in found.items()):
            return False
        for i, size in found.items():
            if size > TOLERANCE and size > self.used.get(i, (0.0,))[0]:
                names = [self.joints[j].name for j in self._loop(i)]
                self.used[i] = size, self._play(i), names
        return True

    def assemble(self):
        x, r = self.newton(self.start, self.ref[self.driven])
        if np.abs(r).max(initial=0) > TOLERANCE and not self._fits(x, self.ref[self.driven]):
            raise Stuck(f"the mechanism does not close: {self._unclosed(x)}")
        self.accept(x)
        return x

    def _unclosed(self, x):
        """Which joint is left apart, and by how much, with all the error put on the closures."""
        held = [1.0 if r[0] == "gear" or self.joints[r[1]].closure else 1e3 for r in self.rows]
        x, r = self.newton(x, self.ref[self.driven], np.array(held))
        apart, turned = {}, {}  # closing joint -> vector in the world
        for k, row in enumerate(self.rows):
            if row[0] in ("T", "R") and self.joints[row[1]].closure:
                found = apart if row[0] == "T" else turned
                axis = self._frames(x, row[1])[0][:, row[2]]
                found[row[1]] = found.get(row[1], 0) + r[k] * axis
        for found, said in (
            (apart, "two ends stay {} apart"),
            (turned, "axes stay {} out of line"),
        ):
            size = {i: np.linalg.norm(v) for i, v in found.items()}
            i = max(size, key=size.get, default=None)
            if i is None or size[i] <= TOLERANCE:
                continue
            if found is turned:
                gap = f"{math.degrees(size[i]):.3g} deg"
            else:
                gap = f"{size[i] * 1000:.3g} mm"
            along = int(np.argmax(np.abs(found[i])))
            where = f" along {'xyz'[along]}" if abs(found[i][along]) > 0.99 * size[i] else ""
            if found is turned:
                where = ""
            return (
                f"{self.joints[i].name}'s {said.format(gap)}{where}. Check the sizes and joint "
                "frames of the loop"
            )
        k = int(np.argmax(np.abs(r)))
        row = self.rows[k]
        if row[0] == "gear":
            return f"the teeth of {self.gears[row[1]]['name']} are out by {abs(r[k]) * 1000:.3g} mm"
        turning = row[0] == "R" or (row[0] in ("follows", "drive") and not self.linear(row[1]))
        gap = f"{math.degrees(abs(r[k])):.3g} deg" if turning else f"{abs(r[k]) * 1000:.3g} mm"
        return f"{self.joints[row[1]].name} is off by {gap}"

    def open_loops(self) -> list[str]:
        """The closing joints that the design draws apart, and what closing them moved."""
        opened = []
        for i, joint in enumerate(self.joints):
            if not joint.closure:
                continue
            ep, pa, ec, pb = self._frames(self.start, i)
            translate, rotate = LOCKED[joint.kind]
            apart = math.hypot(*(ep[:, k] @ (pb - pa) - joint.slide * (k == 2) for k in translate))
            angle = 0.0
            if len(rotate) == 2:
                angle = math.atan2(np.linalg.norm(_cross(ep[:, 2], ec[:, 2])), ep[:, 2] @ ec[:, 2])
            elif rotate:
                c, s = math.cos(joint.turn), math.sin(joint.turn)
                turned = ep @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
                angle = math.acos(np.clip((np.trace(ec @ turned.T) - 1) / 2, -1, 1))
            by = [f"{apart * 1000:.3g} mm"] if apart > OPEN_BY else []
            by += [f"{math.degrees(angle):.3g} deg"] if angle > OPEN_TURNED else []
            if by:
                opened.append(f"{joint.name} is drawn {' and '.join(by)} open")
        if not opened:
            return []
        moved = []
        for i, joint in enumerate(self.joints):
            if joint.closure or joint.kind in ("fixed", "ball", "rides"):
                continue
            linear = self.linear(i)
            was, now = self.drawn[i], self.ref[i]
            if abs(now - was) <= (OPEN_BY if linear else OPEN_TURNED):
                continue
            scale, unit = (1000, "mm") if linear else (180 / math.pi, "deg")
            moved.append(f"{joint.name} from {was * scale:.4g} to {now * scale:.4g} {unit}")
        closed = f"moved {', '.join(moved)}" if moved else "moved the parts"
        return [f"{', '.join(opened)}. To close it {closed}: check that this is the way meant"]

    def survey(self, x):
        """Find the joints that turn at a fixed ratio to the drive, as gears make them.

        Their speeds, for a drive speed of 1, are the same wherever the mechanism is. The
        speeds in a linkage are not.
        """
        ref, gear_refs = dict(self.ref), [g["ref"] for g in self.gears]
        turning = [i for i, j in enumerate(self.joints) if j.kind in ("revolute", "cylindrical")]

        def speeds(x):
            c = np.zeros(len(self.rows))
            c[-1] = 1
            v = np.linalg.lstsq(self.evaluate(x)[1], c, rcond=1e-9)[0]
            return {i: self.turn(i, self._frames(x, i)[0][:, 2])[: len(v)] @ v for i in turning}

        first = speeds(x)
        fastest = max([1.0, *(abs(w) for w in first.values())])
        small = 0.002 if self.linear(self.driven) else 0.1 / fastest
        self.stride, steady = small, set(turning)
        here = self.ref[self.driven]
        for step in (0.37 * small, -0.61 * small):
            try:
                other = speeds(self.advance(x, here + step))
            except SolveError:  # at the end of its travel
                continue
            finally:
                self.ref = dict(ref)
                for gear, old in zip(self.gears, gear_refs, strict=True):
                    gear["ref"] = old
            steady = {i for i in steady if abs(other[i] - first[i]) < 1e-7 * fastest}
        self.rates = {i: float(first[i]) for i in steady if abs(first[i]) > 1e-9}
        if self.linear(self.driven):
            return
        quick = max([abs(w) for i, w in self.rates.items() if i != self.driven], default=0.0)
        shaft = self.ends[self.driven][1]
        alone = sum(shaft in ends[:2] for ends in self.ends) == 1 and quick
        # No linkage may move by more than 0.1 rad in one step.
        self.stride = float(min(0.5, 0.1 / quick)) if alone else 0.1 / max(1.0, quick)

    def advance(self, x, target):
        """Follow the drive from where it is to `target`, halving the step when stuck."""
        self.alive()
        here = self.ref[self.driven]
        step = (target - here) / max(1, math.ceil(abs(target - here) / self.stride))
        least = abs(step) / 64
        while abs(target - here) > 1e-12:
            step = math.copysign(min(abs(step), abs(target - here)), step)
            self.target = here
            jac = self.evaluate(x)[1]
            c = np.zeros(len(self.rows))
            c[-1] = step
            guess = move(x, np.linalg.lstsq(jac, c, rcond=1e-10)[0])
            new, r = self.newton(guess, here + step)
            if np.abs(r).max(initial=0) <= TOLERANCE or self._fits(new, here + step):
                x, here = new, here + step
                self.accept(x)
                continue
            step /= 2
            if abs(step) < least:
                at = (
                    f"{here * 1000:.4g} mm"
                    if self.linear(self.driven)
                    else f"{math.degrees(here):.4g} deg"
                )
                raise Stuck(f"cannot move past {at}: the mechanism locks or comes apart")
        return x
