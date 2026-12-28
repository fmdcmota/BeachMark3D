"""The stresses of one part, as the app asks for them: the loads from the solver, the shape
from the page, the answer as a coloured surface."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .. import fe_part, infill, partup
from .. import loadcase as loadcases
from ..api import InputError, _fill_measured
from ..library import Library
from ..model import GROUND, Mechanism
from ..results import MissingInput
from ..sampling import Sampler
from ..solver import solve
from .scene import clean

MOST_TRIANGLES = 200_000


def _packed(array: np.ndarray, kind: str) -> str:
    return base64.b64encode(np.ascontiguousarray(array, kind).tobytes()).decode("ascii")


def _mesh(payload: dict) -> tuple[np.ndarray, np.ndarray]:
    given = payload.get("mesh")
    try:
        points = np.frombuffer(base64.b64decode(given["v"]), "<f4").reshape(-1, 3).astype(float)
        triangles = np.frombuffer(base64.b64decode(given["t"]), "<u4").reshape(-1, 3).astype(int)
        if not 4 <= len(triangles) <= MOST_TRIANGLES or triangles.max() >= len(points):
            raise ValueError
        if not np.isfinite(points).all():
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise InputError("the shape of the part did not arrive whole") from error
    return points, triangles


def _motion(mech: Mechanism, loadcase: dict, folder: Path | None, masses: dict, library):
    """One cycle with the loads of the nominal case, which is what the stresses come from."""
    try:
        mech = loadcases.apply(mech, loadcase)
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    library.own(mech.own_materials)
    _fill_measured(mech, masses, library)
    if folder:
        partup.fill_mass(mech, folder, library)
    return solve(mech, Sampler(100, 1), library, 72), mech


def stresses(
    mech: Mechanism,
    folder: Path | None,
    payload: dict,
    tell: Callable[[float, str], None],
) -> dict:
    part = payload.get("part")
    if not isinstance(part, str) or part not in mech.bodies or part == GROUND:
        raise InputError("choose a part of the design")
    loadcase = payload.get("loadcase")
    if not isinstance(loadcase, dict):
        raise InputError("there is no load case to work from; fill in the setup first")
    phase = payload.get("phase")
    if phase is not None and not (isinstance(phase, int | float) and 0 <= phase <= 1):
        raise InputError("phase must be a share of the cycle, 0 to 1")
    points, triangles = _mesh(payload)
    tell(0.0, "Working out the loads")
    library = Library.load()
    motion, mech = _motion(mech, loadcase, folder, payload.get("masses") or {}, library)
    motion = motion.peaks
    body = mech.bodies[part]
    if any(m.body == part and infill.hollow(m) for m in mech.members.values()):
        raise InputError(
            f"the stresses of {part} are not worked out, because it has an infill below 100% and "
            "only a solid part can be done here"
        )
    material = library.get(body.material) if body.material else None
    if material is None or "E" not in material.props or "nu" not in material.props:
        raise InputError(f"give {part} a material first: the stresses are judged against it")
    value = {k: v.nominal for k, v in material.props.items()}
    size = float(np.ptp(points, axis=0).max()) / 1000
    try:
        if phase is None:
            step = fe_part.worst_step(mech, motion, part, size, points)
        else:
            step = int(np.argmin(np.abs(motion.time - phase * motion.period)))
        if motion.jammed[0, step]:
            raise InputError("friction locks the mechanism there, so no load is known")
        down = np.asarray(mech.gravity, float)
        down = down if np.linalg.norm(down) else np.array([0.0, 0.0, -1.0])
        forces, notes, off = fe_part.part_forces(mech, motion, part, step, down, points)
        spin = fe_part.spin_at(motion, part, step)
        volume = abs(float(fe_part.fe_mesh.volume(points, triangles)))  # mm3
        mass = body.mass.nominal if body.mass else None
        density = mass * 1e-3 / volume if mass and volume else value.get("density", 0) * 1e-12
        if not density:
            density, spin = 1e-9, np.zeros(3)
            notes.append("the mass is not known, so the pull of its own spinning is left out")
        result = fe_part.analyse(
            points,
            triangles,
            forces,
            value["E"] / 1e6,
            value["nu"],
            density,
            spin,
            tell,
        )
    except MissingInput as error:
        raise InputError(error.reason) from error

    largest = max((float(np.linalg.norm(f.force)) for f in forces), default=0.0)
    if largest and off > 0.02 * largest:
        notes.append(
            f"the loads on it do not quite balance: {off:.3g} N is left over, and is shared "
            "out over its mass"
        )
    if mech.bodies[part].shape_gaps:
        notes.append("the drawn shape leaves out some features of the part; see the model tree")
    spots = [load["name"] for load in result.loads if load["on"] == "a spot on the surface"]
    if spots:
        notes.append(
            f"put on a spot of the surface, not on a fitted face: {', '.join(spots)}. "
            "The stress right there is rough"
        )
    if result.rounded is None:
        notes.append("rounded inner corners of only a few boxes in radius read too low")
    strength = value.get("yield_strength")
    strength = strength / 1e6 if strength else None
    reserve = strength / result.peak if strength and result.peak else None
    layers = None
    if material.printed and "layer_ratio" in value and strength:
        ratio = min(value["layer_ratio"], 1.0)
        if body.build_dir is None:
            layers = {"known": False, "ratio": ratio}
        else:
            n = np.asarray(body.build_dir, float)
            n = n / np.linalg.norm(n)
            s = result.tensor
            across = (
                s[:, :3] @ (n * n)
                + 2 * s[:, 3] * n[0] * n[1]
                + 2 * s[:, 4] * n[1] * n[2]
                + 2 * s[:, 5] * n[2] * n[0]
            )
            top = int(across.argmax())
            layers = {"known": True, "ratio": ratio, "stress": float(max(across[top], 0))}
            if across[top] > 0:
                layers["reserve"] = ratio * strength / float(across[top])
                layers["at"] = result.points[top]
    spin_speed = motion.time[step]
    return {
        "mesh": {
            "v": _packed(result.points, "<f4"),
            "t": _packed(result.triangles, "<u4"),
            "stress": _packed(result.stress, "<f4"),
            "bent": _packed(result.bent, "<f4"),
        },
        "stress": clean(
            {
                "part": part,
                "material": material.name,
                "step": step,
                "time": spin_speed,
                "phase": motion.time[step] / motion.period,
                "worst": phase is None,
                "peak": result.peak,
                "at": result.at,
                "where": result.where,
                "elsewhere": result.elsewhere,
                "elsewhere_at": result.elsewhere_at,
                "peaks": list(result.peaks),
                "change": result.change,
                "unsure": result.change > fe_part.UNSURE or result.rounded is not None,
                "rounded": result.rounded,
                "strength": strength,
                "reserve": reserve,
                "layers": layers,
                "boxes": result.boxes,
                "loads": result.loads,
                "bent": float(np.linalg.norm(result.bent, axis=1).max()),
                "notes": notes,
            }
        ),
    }
