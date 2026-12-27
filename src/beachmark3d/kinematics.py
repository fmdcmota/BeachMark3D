"""Positions, velocities and accelerations through one cycle of the drive.

Bodies are in full coordinates: an origin and a rotation matrix each, with velocity
(v of the origin, angular velocity) in world axes. Bodies joined by a `fixed` joint
that has no interface move as one group. Ground is the last group.
"""

from __future__ import annotations

import math

import numpy as np

from .model import GROUND, Frame, Mechanism, Origin, Value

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
}
TOLERANCE = 1e-7  # m or rad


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


def screw_joints(mech: Mechanism, name: str) -> list[str]:
    """The joint a power screw is on, then those tied to its turn or travel by `follows`."""
    tied = [mech.joints[name].follows]
    tied += [j.name for j in mech.joints.values() if j.follows == name]
    return [name, *(t for t in tied if t in mech.joints)]


# The core of a screw is its diameter less this many pitches (ISO minor diameter).
CORE_PITCHES = 1.226869
# The longest pitch taken for granted, as a share of d. A single-start trapezoidal thread
# has about 0.25; a longer lead than this has several starts, and its pitch must be given.
LONGEST_PITCH = 0.3


def screw_hub(mech: Mechanism, name: str) -> str | None:
    """The joint that turns the screw of the power screw on joint `name`."""
    turning = (j for j in screw_joints(mech, name) if mech.joints[j].kind != "prismatic")
    return next(turning, None)


def screw_nuts(mech: Mechanism, name: str) -> list[str]:
    """The joints that pass on the axial force of the screw on joint `name`, one for each nut.

    A joint that only turns passes none of a nut's load. Every sliding joint tied to the
    screw's turn is a nut on it.
    """
    own = mech.joints[name]
    if own.kind == "cylindrical" and own.lead is not None:
        return [name]
    nuts = [name] if own.kind == "prismatic" else []
    hub = screw_hub(mech, name)
    if hub:
        nuts += [j for j in screw_joints(mech, hub) if mech.joints[j].kind == "prismatic"]
    if not nuts:
        nuts = [j for j in screw_joints(mech, name) if mech.joints[j].kind == "cylindrical"]
    return list(dict.fromkeys(nuts))


def own_nuts(mech: Mechanism, name: str, claimed) -> list[str]:
    """The nuts that the power screw on joint `name` stands for.

    `claimed` are the joints with a power screw of their own. A nut among them is worked
    out there, so that its friction is not counted twice.
    """
    return [n for n in screw_nuts(mech, name) if n == name or n not in claimed]


def design_lead(mech: Mechanism, name: str) -> tuple[float, str] | None:
    """Travel per turn that the design gives joint `name`, m, and where it says so."""
    joint = mech.joints[name]
    if joint.lead:
        return abs(joint.lead) * 2 * math.pi, joint.source
    for other in (mech.joints[j] for j in screw_joints(mech, name)[1:]):
        # A nut tied to the screw's turn (or the turn to the nut) gives the travel per rad.
        if (joint.kind == "prismatic") != (other.kind == "prismatic"):
            follower = joint if joint.follows == other.name else other
            ratio = follower.ratio
            lead = ratio if follower.kind == "prismatic" else 1 / (ratio or math.inf)
            return abs(lead) * 2 * math.pi, follower.source
    return None


def screw_lead(mech: Mechanism, name: str, iface, nut: str | None = None) -> Value | None:
    """Travel per turn of the screw at `nut`: as given, or else as the design has it."""
    if "lead" in iface.dims:
        return iface.dims["lead"]
    first = [nut] if nut else []
    for j in [*first, *screw_nuts(mech, name), *screw_joints(mech, name)]:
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


class Linkage:
    """The mechanism as constraint rows. `rows` names each row of the Jacobian."""

    def __init__(self, mech: Mechanism):
        self.mech = mech
        self.notes: list[str] = []
        merged = [
            j
            for j in mech.joints.values()
            if j.kind == "fixed" and j.name not in mech.interfaces and not j.closure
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
        for i, joint in enumerate(self.joints):
            h = self.index.get(joint.follows)
            if h is None or self.linear(i) == self.linear(h):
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
            i, h = row[1:3]
            slides = self.linear(i), self.linear(h)
            if all(slides):
                continue
            if any(slides):
                if inline(i, h, False):
                    continue  # along the axis: a screw
            elif inline(i, h, True) and abs(self.joints[i].ratio - 1) < 1e-9:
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

        The force in the tie then acts between the two, so that the screw's bearing gets
        the thrust. The screw does not travel against what holds it, so the motion is the
        same either way.
        """
        if i not in self.threads:
            return self.coordinate_row(x, i)
        _, screw, travels = self.threads[i]
        ep, _, _, pb = self._frames(x, i)
        parent = self.ends[i][0]
        thrust = self._between(x, screw, parent, ep[:, 2], self.screw_point(x, i))
        return thrust if travels else self.line(x, i, ep[:, 2], pb) - thrust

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
            z = self._frames(self.start, a)[0][:, 2]
            if abs(z @ self._frames(self.start, b)[0][:, 2]) < 0.9998:  # 1 degree
                raise SolveError(
                    f"gear mesh {mesh.name}: the two shafts are not parallel. "
                    "Only spur gears can be solved"
                )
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
        return out

    def _level(self, mesh, a, b):
        """How far along its axis from joint a the teeth meet."""
        origin, axis = self._frames(self.start, a)[3], self._frames(self.start, a)[0][:, 2]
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

    def _angles(self, x, gear):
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

    def _rows(self):
        rows = []
        coupled = {frozenset((g["a"], g["b"])) for g in self.gears}
        for i, j in enumerate(self.joints):
            translate, rotate = LOCKED[j.kind]
            rows += [("T", i, k) for k in translate] + [("R", i, k) for k in rotate]
            if j.kind == "cylindrical" and j.lead is not None:
                rows.append(("lead", i))
            if j.follows:
                h = self.index.get(j.follows)
                if h is None:
                    self.notes.append(f"joint {j.name}: follows {j.follows}, which does not move")
                elif frozenset((i, h)) not in coupled:
                    rows.append(("follows", i, h))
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
                ca, u = self._centre(x, gear)
                tangent = _cross(frames[gear["a"]][0][:, 2], u)
                jac[k] = self._between(x, gear["ga"], gear["gb"], tangent, ca + gear["ra"] * u)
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
                h = row[2]
                jac[k] = self.tie_row(x, i) - joint.ratio * self.tie_row(x, h)
                q = self._coordinate(x, i) - joint.ratio * self._coordinate(x, h)
                r[k] = q - self.const[k]
            else:  # drive
                jac[k] = self.coordinate_row(x, i)
                off = self._coordinate(x, i) - self.target
                r[k] = off if self.linear(i) else _wrap(off)
        return r, jac[:, : 6 * self.n]

    def newton(self, x, target):
        """The configuration with the drive at `target`, and its residual."""
        self.target = target
        for _ in range(40):
            r, jac = self.evaluate(x)
            if np.abs(r).max(initial=0) < 1e-12:
                break
            dx = np.linalg.lstsq(jac, -r, rcond=1e-10)[0]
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

    def assemble(self):
        x, r = self.newton(self.start, self.ref[self.driven])
        if np.abs(r).max(initial=0) > TOLERANCE:
            size: dict[str, float] = {}
            for k, row in enumerate(self.rows):
                if row[0] != "gear" and self.joints[row[1]].closure:
                    name = self.joints[row[1]].name
                    size[name] = max(size.get(name, 0.0), abs(r[k]))
            if not size:
                k = int(np.argmax(np.abs(r)))
                row = self.rows[k]
                name = self.gears[row[1]]["name"] if row[0] == "gear" else self.joints[row[1]].name
                size[name] = abs(r[k])
            worst = max(size, key=size.get)
            raise SolveError(f"the mechanism does not close: {worst} is off by {size[worst]:.3g}")
        self.accept(x)
        return x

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
            if np.abs(r).max(initial=0) <= TOLERANCE:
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
                raise SolveError(f"cannot move past {at}: the mechanism locks or comes apart")
        return x
