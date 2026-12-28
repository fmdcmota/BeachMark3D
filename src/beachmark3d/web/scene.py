"""A mechanism, its motion and its loads in the form the app draws.

World axes with z up, mm, degrees, quaternions [x, y, z, w]. Forces N, moments N*m, times s.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from pathlib import PurePosixPath

import numpy as np

from .. import solver, units
from ..kinematics import Linkage
from ..model import GROUND, Frame, Interface, Mechanism
from ..results import Motion

MM = 1000.0
_SCALE = {"mm": 1e-3, "deg": math.pi / 180, "": 1.0}


def clean(x):
    """`x` as strict JSON: numbers to 6 significant figures, and null where not finite."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [clean(v) for v in x]
    if isinstance(x, np.ndarray | np.generic):
        return clean(x.tolist())
    if x is None or isinstance(x, bool | int | str):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return 0.0 if abs(x) < 1e-9 else float(f"{x:.6g}")
    return str(x)


def quats(rot: np.ndarray) -> np.ndarray:
    """(T, 3, 3) rotations as (T, 4) quaternions, with no sign flips from step to step."""
    m = np.asarray(rot, float).reshape(-1, 3, 3)
    a, b, c = m[:, 0, 0], m[:, 1, 1], m[:, 2, 2]
    x, y = m[:, 2, 1] - m[:, 1, 2], m[:, 0, 2] - m[:, 2, 0]
    z = m[:, 1, 0] - m[:, 0, 1]
    xy, xz = m[:, 0, 1] + m[:, 1, 0], m[:, 0, 2] + m[:, 2, 0]
    yz = m[:, 1, 2] + m[:, 2, 1]
    # Four ways to the same quaternion. The one with the largest divisor is the accurate one.
    ways = np.array(
        [
            [1 + a - b - c, xy, xz, x],
            [xy, 1 - a + b - c, yz, y],
            [xz, yz, 1 - a - b + c, z],
            [x, y, z, 1 + a + b + c],
        ]
    ).transpose(2, 0, 1)
    best = np.argmax(np.einsum("tii->ti", ways), axis=1)
    out = ways[np.arange(len(m)), best]
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    flips = np.where((out[1:] * out[:-1]).sum(axis=1) < 0, -1.0, 1.0)
    out[1:] *= np.cumprod(flips)[:, None]
    return out


def _pose(frame: Frame) -> dict:
    return {"pos": frame.origin * MM, "quat": quats(frame.rot)[0]}


def design(mech: Mechanism, main: str, mains: list[str], library) -> dict:
    """The parts and joints as designed."""
    return {
        "name": mech.name,
        "main": main,
        "mains": mains,
        "bodies": [_body(b, library) | _end_joints(mech, b) for b in mech.bodies.values()],
        "joints": [_joint(mech, j) for j in mech.joints.values()],
        "meshes": [
            {
                "name": g.name,
                "joint_a": g.joint_a,
                "joint_b": g.joint_b,
                "part_a": g.part_a,
                "part_b": g.part_b,
                "internal": g.internal,
            }
            for g in mech.gears.values()
        ],
        "gaps": [{"where": g.where, "reason": g.reason, "effect": g.effect} for g in mech.gaps],
    }


def imported(mech: Mechanism) -> dict:
    """What the page needs of an imported design besides its parts. A proposal's point stays
    in m, as in the file, and goes back that way in an answer."""
    proposals = [
        {
            "id": p.id,
            "parts": p.parts,
            "kind": p.kind,
            "trust": p.trust,
            "why": p.why,
            "state": p.state,
            "at": p.at,
            "axis": p.axis,
            "holder": p.holder,
            "holders": p.holders,
            "like": p.like,
        }
        for p in mech.proposals
    ]
    return {"imported": mech.imported, "proposals": proposals}


def _end_joints(mech: Mechanism, body) -> dict:
    """For an imported part, the joints that a check from its shape may run between: its
    own moving joints and those of what is fixed to it."""
    if not body.drawing:
        return {}
    group = {body.name, *mech.fixed_to(body.name)}
    return {
        "end_joints": [
            j.name
            for j in mech.joints.values()
            if j.kind != "fixed" and (j.parent in group) != (j.child in group)
        ]
    }


def _body(body, library) -> dict:
    density = body.params.get("density")
    if density is None and body.material:
        material = library.get(body.material)
        density = material.props.get("density") if material else None
    params = []
    for name, (label, low, high) in body.param_info.items():
        value = body.params.get(name)
        if value is None:
            continue
        params.append(
            {
                "name": name,
                "label": label or name,
                "value": _in_unit(value.nominal, value.unit),
                "unit": value.unit,
                "low": None if low is None else _in_unit(low, value.unit),
                "high": None if high is None else _in_unit(high, value.unit),
            }
        )
    return {
        "name": body.name,
        "part": _part_name(body.source),
        "material": body.material,
        "made_by": body.made_by,
        "color": body.color,
        "density": density.nominal if density else None,
        "mass_g": body.mass.nominal * 1000 if body.mass else None,
        "resized": body.resized,
        "imported": bool(body.drawing),
        "com": None if body.com is None else body.com * MM,
        "build_dir": body.build_dir,
        "placement": _pose(body.placement),
        "frames": [{"name": n, **_pose(f)} for n, f in body.frames.items()],
        "params": params,
        "gear": _gear(body),
        "shape": body.shape,
        "shape_complete": _complete(body),
        "shape_gaps": [
            {"what": g.what, "line": g.line, "effect": g.effect} for g in body.shape_gaps
        ],
        # Only a part that the main assembly uses itself can have its parameters changed.
        "editable": bool(params) and "." not in body.name,
    }


def _in_unit(number: float, unit: str) -> float:
    """The SI `number` in `unit`."""
    if unit == "degC":
        return number - 273.15
    try:
        return number / units.parse_unit(unit)[0] if unit else number
    except units.UnitError:  # a .json design may name any unit
        return number


def _part_name(source: str) -> str | None:
    """The part file that a body comes from, without its folder."""
    name = PurePosixPath(re.sub(r":\d+$", "", source).replace("\\", "/")).name
    return name if re.search(r"\.part(\.txt)?$", name, re.IGNORECASE) else None


def _complete(body) -> bool:
    """Whether the drawn solid is the real one, so that it can be weighed."""
    # Sharp edges for rounded or bevelled ones is the only gap that leaves it so.
    return body.shape is not None and all(
        g.effect.endswith("drawn with sharp edges") for g in body.shape_gaps
    )


def _gear(body) -> dict | None:
    """The tooth sizes that the part states: module in mm, pressure angle in degrees."""
    found = {}
    for key in ("teeth", "module", "pressure_angle"):
        value = body.params.get(f"gear.{key}")
        found[key] = value.nominal / _SCALE.get(value.unit, 1.0) if value else None
    return found if any(v is not None for v in found.values()) else None


def _joint(mech: Mechanism, joint) -> dict:
    placement = Frame() if joint.parent == GROUND else mech.bodies[joint.parent].placement
    limit = joint.limit
    if limit is not None:
        scale = _SCALE["mm" if joint.kind == "prismatic" else "deg"]
        limit = [v / scale for v in limit]
    return {
        "name": joint.name,
        "kind": joint.kind,
        "parent": joint.parent,
        "child": joint.child,
        "closure": joint.closure,
        "follows": joint.follows,
        "ratio": joint.ratio,
        "limit": limit,
        **_pose(placement @ joint.frame_parent),
    }


def kinematics(mech: Mechanism, steps: int = 72) -> tuple[Motion, int]:
    """One cycle of motion without loads, and the turns of the drive that it takes."""
    # A gear that is held still has a fixed joint that only its mesh names. It must not be
    # merged into the base, or the mesh goes with it and the other gears turn wrongly.
    held = {
        name
        for mesh in mech.gears.values()
        for name in (mesh.joint_a, mesh.joint_b)
        if name in mech.joints and mech.joints[name].kind == "fixed" and name not in mech.interfaces
    }
    if held:
        kept = {name: Interface(name, "screw", {}, {}, {}, "preview") for name in held}
        mech = replace(mech, interfaces=mech.interfaces | kept)
    link = Linkage(mech)
    link.survey(link.assemble())
    turns = solver._turns(link)
    cycle = solver._cycle(link, solver._steps(link, steps, turns), turns)
    motion = solver.still(link, cycle)
    return motion, turns


def _carried(motion: Motion, body: str, frame: Frame) -> tuple[np.ndarray, np.ndarray]:
    """World position (T, 3) and axes (T, 3, 3) of a frame fixed to `body`."""
    steps = len(motion.time)
    if body == GROUND:
        return np.tile(frame.origin, (steps, 1)), np.tile(frame.rot, (steps, 1, 1))
    rot = motion.rot[body]
    return motion.pos[body] + rot @ frame.origin, rot @ frame.rot


def _coordinate(motion: Motion, joint) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Where a joint is, its axes, its unwrapped coordinate (deg or mm) and its rate."""
    origin, axes = _carried(motion, joint.parent, joint.frame_parent)
    at, child = _carried(motion, joint.child, joint.frame_child)
    still = np.zeros(len(motion.time))
    if joint.kind == "prismatic":
        value = np.einsum("ti,ti->t", axes[:, :, 2], at - origin) * MM
        return at, axes, value, motion.slip.get(joint.name, still) * MM
    x = child[:, :, 0]
    angle = np.arctan2((x * axes[:, :, 1]).sum(axis=1), (x * axes[:, :, 0]).sum(axis=1))
    spin = motion.spin.get(joint.name, still)
    # The rate says about where the next angle is, so fast shafts keep their whole turns.
    guess = joint.turn + spin[0] * motion.time[0]
    for t in range(len(angle)):
        if t:
            step = motion.time[t] - motion.time[t - 1]
            guess = angle[t - 1] + (spin[t] + spin[t - 1]) / 2 * step
        angle[t] += 2 * math.pi * round((guess - angle[t]) / (2 * math.pi))
    return at, axes, np.degrees(angle), np.degrees(spin)


def motion_json(mech: Mechanism, motion: Motion, turns: int) -> dict:
    drive = mech.drive
    linear = mech.joints[drive.joint].kind == "prismatic"
    joints = {}
    for name, joint in mech.joints.items():
        at, axes, value, rate = _coordinate(motion, joint)
        joints[name] = {"pos": at * MM, "quat": quats(axes), "value": value, "rate": rate}
    return {
        "times": motion.time,
        "period": motion.period,
        "turns": turns,
        "bodies": {
            name: {"pos": motion.pos[name] * MM, "quat": quats(motion.rot[name])}
            for name in mech.bodies
        },
        "joints": joints,
        "drive": {
            "joint": drive.joint,
            "value": motion.drive * MM if linear else np.degrees(motion.drive),
            "unit": "mm" if linear else "deg",
        },
    }


def loads_json(mech: Mechanism, motion: Motion) -> dict:
    """The loads of the nominal case, in world axes."""
    drive = mech.drive
    linear = mech.joints[drive.joint].kind == "prismatic"
    joints = {}
    for name, reaction in motion.reaction.items():
        r, axes = reaction[0], motion.joint_rot[name]
        joints[name] = {
            "force": np.einsum("tij,tj->ti", axes, r[:, :3]),
            "moment": np.einsum("tij,tj->ti", axes, r[:, 3:]),
            "radial": np.hypot(r[:, 0], r[:, 1]),
            "axial": np.abs(r[:, 2]),
            "tilting": np.hypot(r[:, 3], r[:, 4]),
        }
    applied = [
        {
            "name": a.name,
            "body": body,
            "at": a.point * MM,
            "force": a.force[0],
            "moment": a.couple[0],
        }
        for body, entries in motion.applied.items()
        for a in entries
        if a.name not in mech.gears
    ]
    meshes = {}
    for name in mech.gears:
        tooth = _tooth(mech, motion, name)
        if tooth:
            force = tooth.force[0]
            meshes[name] = {
                "at": tooth.point * MM,
                "force": force,
                "size": np.linalg.norm(force, axis=1),
            }
    return {
        "effort": motion.effort[0],
        "available": drive.effort.nominal if drive.effort else None,
        "unit": "N" if linear else "N*m",
        "joints": joints,
        "applied": applied,
        "meshes": meshes,
    }


def _tooth(mech: Mechanism, motion: Motion, name: str):
    """The force of mesh `name` on its first gear."""
    mesh = mech.gears[name]
    for part in (mesh.part_a, mech.joints[mesh.joint_a].child):
        for entry in motion.applied.get(part, []):
            if entry.name == name:
                return entry
    return None


def places(mech: Mechanism, motion: Motion, modes) -> dict:
    """Where on the model each failure mode is, at the first step."""
    out = {}
    for mode in modes:
        if mode.meet:
            out[mode.id] = _meeting(motion, mode)
            continue
        found = _place(mech, motion, mode)
        if found:
            kind, name, body, at, on = found
            out[mode.id] = {"kind": kind, "name": name, "body": body, "at": at * MM, "on": on}
        if mode.cut and mode.id in out:
            _add_cut(motion, mode.cut, out[mode.id])
    return out


def _add_cut(motion: Motion, cut: dict, place: dict) -> None:
    """The cut that a result was found at: its outlines, and its middle as the place."""
    rot, pos = motion.rot[cut["body"]][0], motion.pos[cut["body"]][0]
    place["at"] = (pos + rot @ cut["at"]) * MM
    place["cut"] = [(pos + loop @ rot.T) * MM for loop in cut["loops"]]


def _meeting(motion: Motion, mode) -> dict:
    """Where two parts hit: the point in each of them, as they stand at the first step."""
    meet = [(n, _carried(motion, n, Frame(p))[0][0] * MM) for n, p in mode.meet["parts"]]
    body, at = meet[0]
    where = {"kind": "clash", "name": mode.id, "body": body, "at": at, "on": body}
    return {**where, "meet": meet, "t": mode.meet["t"]}


def _place(mech: Mechanism, motion: Motion, mode):
    where = mode.where
    # A pair of gears may be called drive too.
    motor = where in ("drive", "motion") and mode.part in ("motor", "mechanism")
    # A joint may share a part's name. A bar has no joint checks of that name.
    if where in mech.members and where not in mech.interfaces:
        return "body", where, where, _middle(mech, motion, where), where
    if motor or where in mech.joints:
        joint = mech.joints[mech.drive.joint if motor else where]
        body = mode.part if mode.part in mech.bodies else joint.child
        at = _carried(motion, joint.child, joint.frame_child)[0][0]
        kind = "drive" if motor else "joint"
        return kind, joint.name, body, at, joint.child
    if where in mech.gears:
        tooth = _tooth(mech, motion, where)
        driver = mech.joints[mech.gears[where].joint_a].child
        body = mode.part if mode.part in mech.bodies else driver
        return None if tooth is None else ("mesh", where, body, tooth.point[0], body)
    if where in mech.bodies:
        return "body", where, where, _middle(mech, motion, where), where
    return None


def _middle(mech: Mechanism, motion: Motion, name: str) -> np.ndarray:
    """Half way along a bar, or else the centre of mass."""
    member, body = mech.members.get(name), mech.bodies[name]
    if member:
        ends = [mech.joints[j] for j in (member.start, member.end)]
        points = [_carried(motion, j.child, j.frame_child)[0][0] for j in ends]
        return (points[0] + points[1]) / 2
    com = np.zeros(3) if body.com is None else body.com
    return _carried(motion, name, Frame(com))[0][0]
