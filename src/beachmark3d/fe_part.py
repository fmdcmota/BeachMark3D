"""The stresses of one part of a mechanism, under the loads the mechanism puts on it.

The loads are those of the solver at one moment: the force and moment at each joint, each
gear tooth force and each given load, spread over the face that would carry it. The part's
own weight and acceleration balance them. `fe` does the elasticity.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import fe, fe_mesh
from .cad.cuts import Solid
from .model import GROUND, Mechanism
from .results import MissingInput, Motion

FIRST_BOXES = 6_000  # about this many boxes of material in the first grid
MOST_MATERIAL = 12_000  # and no more than this
FINER = 1.35  # the second grid's boxes are this much shorter
UNSURE = 0.15  # a peak that moves by more than this between the grids is not settled
MOST_SHOWN = 80_000  # triangles sent to the page
ROUNDED = 3.0  # boxes to the radius of a rounded inner corner, below which it reads low
COUNTS = 0.3  # such a corner matters if it already shows this share of the peak
NEAR = 1.6  # box lengths: a peak this near a loaded face or a sharp corner is at it
WEIGHT = "weight and inertia"


@dataclass
class Force:
    """One load on the part, in its own axes: N, N mm and mm."""

    name: str
    kind: str  # "joint", "teeth", "load", "support"
    point: np.ndarray
    axis: np.ndarray | None
    force: np.ndarray
    moment: np.ndarray
    diameter: float | None = None
    width: float | None = None  # how far a face without a pin reaches from the point, mm


def _wrench(mech: Mechanism, motion: Motion, joint, side: str, t: int):
    """(point, force, moment) in the world that `joint` puts on the body `side`, m and N."""
    sense = 1.0 if joint.child == side else -1.0
    axes, load = motion.joint_rot[joint.name][t], motion.reaction[joint.name][0, t]
    return motion.joint_pos[joint.name][t], sense * axes @ load[:3], sense * axes @ load[3:]


def _on_body(mech: Mechanism, motion: Motion, name: str, t: int, own: bool):
    """Every load on one body as (label, kind, joint or None, point, force, moment)."""
    for joint in mech.joints.values():
        if joint.name in motion.reaction and name in (joint.child, joint.parent):
            yield (joint.name, "joint", joint, *_wrench(mech, motion, joint, name, t))
    for act in motion.applied.get(name, []):
        if own or act.name != WEIGHT:
            kind = "teeth" if act.name in mech.gears else "load"
            yield (act.name, kind, None, act.point[t], act.force[0, t], act.couple[0, t])


def _fixed_beyond(mech: Mechanism, motion: Motion, part: str):
    """For each fixed joint on `part` whose load the solver does not work out: the joint,
    the parts beyond it, and whether they stand on the ground."""
    links = [j for j in mech.joints.values() if j.kind == "fixed" and j.name not in motion.reaction]
    for joint in links:
        if part not in (joint.parent, joint.child):
            continue
        first = joint.child if joint.parent == part else joint.parent
        found, queue, ground = [], [first], first == GROUND
        while queue:
            here = queue.pop()
            if here == GROUND:
                ground = True
                continue
            if here in found or here == part:
                continue
            found.append(here)
            for other in links:
                if here in (other.parent, other.child):
                    queue.append(other.child if other.parent == here else other.parent)
        yield joint, found, ground


def _teeth_are_on(
    mech: Mechanism, motion: Motion, part: str, body: str, act, t: int, points
) -> bool:
    """Whether a tooth load that is booked on `body` acts on the teeth of `part`. A gear pair
    may name only its joints, and the teeth are then on whichever part, rigidly joined to
    the one that the joint carries, reaches out to where they meet."""
    mesh = mech.gears[act.name]
    ring = False
    for named, name in ((mesh.part_a, mesh.joint_a), (mesh.part_b, mesh.joint_b)):
        if mech.joints[name].child == body:
            if named and named != body:
                return named == part
            joint, ring = mech.joints[name], mesh.internal and name == mesh.joint_b
            break
    else:
        return body == part
    if points is None:
        return body == part
    pos, rot = motion.pos[part][t], motion.rot[part][t]
    centre = motion.pos[body][t] + motion.rot[body][t] @ joint.frame_child.origin
    centre = rot.T @ (centre - pos) * 1000
    axis = rot.T @ motion.joint_rot[joint.name][t][:, 2]

    def split(p):
        along = (p - centre) @ axis
        return along, np.linalg.norm(p - centre - np.multiply.outer(along, axis), axis=-1)

    height, radius = split(rot.T @ (act.point[t] - pos) * 1000)
    heights, radii = split(points)
    tooth = mesh.dims["module"].nominal * 1000
    if not heights.min() - tooth <= height <= heights.max() + tooth:
        return False
    if ring:  # inward teeth: the rim goes on past them
        return radii.min() <= radius + 1.5 * tooth and radii.max() >= radius
    return radius - 1.5 * tooth <= radii.max() <= radius + 2.5 * tooth


def part_forces(mech: Mechanism, motion: Motion, part: str, t: int, down: np.ndarray, points=None):
    """The loads on `part` at step `t`, in its own axes; what had to be assumed; and how far
    the joint loads and the part's weight and acceleration are from balancing, N."""
    pos, rot = motion.pos[part][t], motion.rot[part][t]
    notes: list[str] = []

    def local(label, kind, point, force, moment, joint=None):
        out = Force(
            label,
            kind,
            rot.T @ (point - pos) * 1000,
            None,
            rot.T @ force,
            rot.T @ moment * 1000,
        )
        if joint is not None:
            out.axis = rot.T @ motion.joint_rot[joint.name][t][:, 2]
            interface = mech.interfaces.get(joint.name)
            if interface:
                size = interface.dims.get("d")
                out.diameter = size.nominal * 1000 if size else None
                length = interface.dims.get("length")
                out.width = length.nominal * 500 if length else None
        return out

    fixed = list(_fixed_beyond(mech, motion, part))

    def mine(body, label):
        act = next(a for a in motion.applied[body] if a.name == label)
        return _teeth_are_on(mech, motion, part, body, act, t, points)

    forces, own = [], []
    for label, kind, joint, point, force, moment in _on_body(mech, motion, part, t, True):
        if label == WEIGHT:
            own.append((point, force, moment))  # the elements make this one themselves
        elif kind == "teeth" and fixed and not mine(part, label):
            # The teeth are on a part fixed to this one: their load comes in at that joint.
            hubs = []
            for held, _, _ in fixed:
                frame = held.frame_parent if held.parent == part else held.frame_child
                hubs.append((pos + rot @ frame.origin, held))
            hub, held = min(hubs, key=lambda h: np.linalg.norm(h[0] - point))
            moved = local(label, "joint", hub, force, moment + np.cross(point - hub, force))
            frame = held.frame_parent if held.parent == part else held.frame_child
            moved.axis = frame.rot[:, 2]
            forces.append(moved)
        else:
            forces.append(local(label, kind, point, force, moment, joint))
    for body in {name for _, beyond, _ in fixed for name in beyond}:
        for label, kind, _, point, force, moment in _on_body(mech, motion, body, t, True):
            if kind == "teeth" and mine(body, label):
                forces.append(local(label, kind, point, force, moment))

    unknown = []
    for joint, beyond, ground in fixed:
        frame = joint.frame_parent if joint.parent == part else joint.frame_child
        hub = pos + rot @ frame.origin
        axis = rot @ frame.rot[:, 2]
        if ground:
            unknown.append((joint, hub, axis))
            continue
        force, moment = np.zeros(3), np.zeros(3)
        for name in beyond:
            for label, kind, other, point, f, m in _on_body(mech, motion, name, t, True):
                if other is not None and part in (other.parent, other.child):
                    continue  # it acts on the part itself and is counted there
                if kind == "teeth" and mine(name, label):
                    continue  # likewise
                force += f
                moment += m + np.cross(point - hub, f)
        held = local(joint.name, "joint", hub, force, moment)
        held.axis = rot.T @ axis
        forces.append(held)

    def total(about):
        force, moment = np.zeros(3), np.zeros(3)
        for load in forces:
            f, m = load.force, load.moment
            force += f
            moment += m + np.cross(load.point - about, f)
        for point, f, m in own:
            force += rot.T @ f
            moment += rot.T @ m * 1000 + np.cross(rot.T @ (point - pos) * 1000 - about, rot.T @ f)
        return force, moment

    off = 0.0
    if unknown:
        joint, hub, axis = unknown[0]
        about = rot.T @ (hub - pos) * 1000
        force, moment = total(about)
        if joint.parent == GROUND or joint.child == GROUND:
            held = Force("the ground", "support", about, None, -force, -moment)
            held.axis = rot.T @ (down / np.linalg.norm(down))
            notes.append("it stands on the ground: that is taken to hold it by its lowest face")
        else:
            held = Force(joint.name, "joint", about, rot.T @ axis, -force, -moment)
        forces.append(held)
        if len(unknown) > 1:
            notes.append(
                f"it is held by {len(unknown)} fixed joints that lead to the ground, and all "
                f"their load is put on {joint.name}"
            )
    else:
        off = float(np.linalg.norm(total(np.zeros(3))[0]))
    return forces, notes, off


def worst_step(mech: Mechanism, motion: Motion, part: str, size: float, points=None) -> int:
    """The step at which the loads on the part are largest. `size` in m turns moments into
    forces for this."""
    down = np.array([0.0, 0.0, -1.0])
    score = []
    for t in range(len(motion.time)):
        if motion.jammed[0, t]:
            score.append(-1.0)
            continue
        loads = part_forces(mech, motion, part, t, down, points)[0]
        score.append(
            sum(np.linalg.norm(f.force) + np.linalg.norm(f.moment) / size / 1000 for f in loads)
        )
    return int(np.argmax(score))


def spin_at(motion: Motion, part: str, t: int) -> np.ndarray:
    """The part's angular velocity in its own axes, rad/s."""
    n = len(motion.time)
    if n < 3:
        return np.zeros(3)
    a, b = max(t - 1, 0), min(t + 1, n - 1)
    rot = motion.rot[part]
    turn = rot[t].T @ (rot[b] - rot[a]) / (motion.time[b] - motion.time[a])
    return np.array([turn[2, 1] - turn[1, 2], turn[0, 2] - turn[2, 0], turn[1, 0] - turn[0, 1]]) / 2


def _place(faces: fe_mesh.Faces, load: Force, h: float, size: float):
    """The faces that carry a load, and a word for them."""
    if load.kind == "load" and not np.any(load.force) and np.any(load.moment):
        # A twist on its own goes into the hole or pin that it turns about, if there is one.
        axis = load.moment / np.linalg.norm(load.moment)
        patch = fe_mesh.cylinder(faces, load.point, axis)
        if patch is not None:
            word = "hole" if patch.hole else "pin"
            return patch, f"the {word} of {2 * patch.radius:.3g} mm"
    if load.kind == "support":
        low = faces.at @ load.axis  # how far down each face lies
        flat = faces.normal @ load.axis > 0.9
        which = np.flatnonzero(flat & (low > low[flat].max() - h)) if flat.any() else []
        if len(which):
            return fe_mesh.Patch(which, None), "its lowest face"
        return fe_mesh.spot(faces, load.point, max(2 * h, 0.2 * size)), "the faces nearest"
    if load.kind == "joint" and load.axis is not None:
        patch = fe_mesh.cylinder(faces, load.point, load.axis, load.diameter)
        if patch is None and load.diameter:
            patch = fe_mesh.cylinder(faces, load.point, load.axis)
        if patch is not None:
            word = "hole" if patch.hole else "pin"
            return patch, f"the {word} of {2 * patch.radius:.3g} mm"
    force = np.linalg.norm(load.force)
    reach = max(1.5 * h, 1.0)
    if force > 0:
        lever = np.linalg.norm(load.moment) / force
        reach = max(reach, min(lever, 0.3 * size))
    elif np.linalg.norm(load.moment) > 0:
        reach = max(reach, 0.2 * size)
    if load.kind == "joint":
        reach = max(reach, load.width or 0.1 * size)
    patch = fe_mesh.spot(faces, load.point, reach)
    if force > 0:
        # A push lands on faces that it presses into, where there are any.
        facing = faces.normal[patch.which] @ load.force / force < -0.2
        if facing.any():
            patch = fe_mesh.Patch(patch.which[facing], None)
    return patch, "a spot on the surface"


def check_shape(points: np.ndarray, triangles: np.ndarray):
    """The mesh welded and facing out, or a refusal in words."""
    points, triangles = fe_mesh.weld(points, triangles)
    gap = Solid(points / 1000, triangles).gap()
    if gap:
        raise MissingInput(f"the shape of this part cannot be used: {gap}", ["shape"])
    if fe_mesh.volume(points, triangles) < 0:
        triangles = triangles[:, ::-1]
    return points, triangles


def first_box(points, triangles, holes: list[float]) -> float:
    """The box length of the first grid, mm: fine enough for walls and holes, and no more
    boxes than can be worked out in about a minute."""
    volume = fe_mesh.volume(points, triangles)
    area = fe_mesh.normals_areas(points, triangles)[1].sum()
    size = (volume / FIRST_BOXES) ** (1 / 3)
    least = max(
        (volume / MOST_MATERIAL) ** (1 / 3),
        (np.prod(np.ptp(points, axis=0)) / (fe.MOST_BOXES / FINER**3 * 0.8)) ** (1 / 3),
    )
    wall = 2 * volume / area  # of a plate or shell, roughly
    size = min(size, wall / 2.5, *[r / 4 for r in holes])
    return float(max(size, least))


@dataclass
class Result:
    points: np.ndarray  # (m, 3) mm, the surface, fine enough to colour
    triangles: np.ndarray
    stress: np.ndarray  # (m,) von Mises, MPa
    bent: np.ndarray  # (m, 3) mm
    tensor: np.ndarray  # (m, 6) MPa
    peak: float
    at: np.ndarray
    where: list[str]  # "at a point of loading", "at a sharp inner corner"
    elsewhere: float | None  # the peak away from both, when the peak is at one
    elsewhere_at: np.ndarray | None
    peaks: tuple[float, float]  # on the first and on the finer grid
    boxes: float  # mm, of the finer grid
    loads: list[dict]
    residual: float
    rounded: float | None = None  # mm, of a rounded inner corner too small for the boxes

    @property
    def change(self) -> float:
        return abs(self.peaks[1] - self.peaks[0]) / self.peaks[1] if self.peaks[1] else 0.0


def analyse(
    points,
    triangles,
    forces: list[Force],
    e: float,
    nu: float,
    density: float = 1e-9,
    spin: np.ndarray | None = None,
    tell: Callable[[float, str], None] = lambda share, words: None,
    finest: float | None = None,
) -> Result:
    """`points` in mm, `e` in MPa, `density` in t/mm3, `spin` in rad/s. `finest` sets the
    first grid's box length where the program's own choice is not wanted."""
    points, triangles = check_shape(points, triangles)
    size = float(np.ptp(points, axis=0).max())
    coarse = fe_mesh.faces(points, triangles)
    holes = []
    for load in forces:
        if load.kind == "joint" and load.axis is not None:
            found = fe_mesh.cylinder(coarse, load.point, load.axis, load.diameter)
            if found is not None:
                holes.append(found.radius)
    h1 = finest or first_box(points, triangles, holes)
    solved = []
    for turn, h in enumerate((h1, h1 / FINER)):
        words = "Working out the stresses" if turn == 0 else "Again, on a finer grid"
        start, end = (0.0, 0.3) if turn == 0 else (0.3, 0.95)
        tell(start, words)
        try:
            grid = fe.grid(points, triangles, h)
        except fe.TooFine as error:
            raise MissingInput(str(error), ["shape"]) from error
        fine, ftri = fe_mesh.refine(points, triangles, float(grid.h.min()))
        faces = fe_mesh.faces(fine, ftri)
        at, push, inward, used, loaded = [], [], [], [], []
        for load in forces:
            if not (np.any(load.force) or np.any(load.moment)):
                continue
            patch, word = _place(faces, load, float(grid.h.max()), size)
            each = fe_mesh.spread(faces, patch, load.point, load.axis, load.force, load.moment)
            at.append(faces.at[patch.which])
            push.append(each)
            inward.append(-faces.normal[patch.which])
            loaded.append(faces.at[patch.which])
            used.append(
                {
                    "name": load.name,
                    "kind": load.kind,
                    "on": word,
                    "at": faces.area[patch.which]
                    @ faces.at[patch.which]
                    / faces.area[patch.which].sum(),
                    "force": load.force,
                    "moment": load.moment / 1000,
                }
            )
        if not at:
            raise MissingInput("nothing pushes on this part", ["load"])
        load_set = fe.Load(np.concatenate(at), np.concatenate(push), np.concatenate(inward))
        sol = fe.solve(
            grid,
            e,
            nu,
            load_set,
            spin,
            None,
            density,
            lambda s, a=start, b=end, w=words: tell(a + (b - a) * s, w),
        )
        if sol.residual > 1e-3:
            raise MissingInput("the equations for this shape would not settle", ["shape"])
        longest = max(1.3 * float(grid.h.min()), size / 120)
        shown, stri = fe_mesh.refine(points, triangles, longest, MOST_SHOWN)
        tensor = sol.stress_at(shown)
        stress = fe.von_mises(tensor)
        solved.append((sol, shown, stri, tensor, stress, used, np.concatenate(loaded), grid))
    tell(0.97, "Reading off the stresses")
    sol, shown, stri, tensor, stress, used, loaded, grid = solved[1]
    peaks = (float(solved[0][4].max()), float(stress.max()))
    reach = NEAR * float(grid.h.max())
    at_load = fe_mesh.near(shown, loaded, reach)
    at_corner = fe_mesh.near(shown, fe_mesh.inner_corners(points, triangles), reach)
    top = int(stress.argmax())
    where = ["at a point of loading"] * bool(at_load[top])
    where += ["at a sharp inner corner"] * bool(at_corner[top])
    elsewhere = elsewhere_at = None
    clear = ~(at_load | at_corner)
    if where and clear.any():
        other = int(np.flatnonzero(clear)[stress[clear].argmax()])
        elsewhere, elsewhere_at = float(stress[other]), shown[other]
    # A fillet of only a few boxes is smoothed over by both grids alike.
    rounded = None
    curve, radius = fe_mesh.rounded_corners(points, triangles)
    small = radius < ROUNDED * float(grid.h.max())
    if small.any():
        by = fe_mesh.near(shown, curve[small], reach)
        level = elsewhere if at_load[top] and elsewhere is not None else peaks[1]
        if by.any() and stress[by].max() >= COUNTS * level:
            here = int(np.flatnonzero(by)[stress[by].argmax()])
            close = np.linalg.norm(curve[small] - shown[here], axis=1)
            rounded = float(radius[small][close.argmin()])
    return Result(
        shown,
        stri,
        stress,
        sol.displacement_at(shown),
        tensor,
        peaks[1],
        shown[top],
        where,
        elsewhere,
        elsewhere_at,
        peaks,
        float(grid.h.max()),
        used,
        sol.residual,
        rounded,
    )
