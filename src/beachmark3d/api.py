"""The whole analysis as one call."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .checks.base import Context
from .model import Mechanism, Origin, Value
from .results import Ranking
from .sampling import NameClash, Sampler


class InputError(Exception):
    """The input cannot be used. The message is written for the user."""

    def __init__(self, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.problems = problems or []


def read_design(path: str | Path, shapes: bool = False) -> Mechanism:
    """Read a Partdown assembly, or a mechanism in the neutral JSON format.

    `shapes` also reads what each part of an assembly looks like.
    """
    from . import jsonio, partdown

    path = Path(path)
    if not path.is_file():
        raise InputError(f"there is no file {path}")
    if path.suffix == ".json":
        try:
            return jsonio.load(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError) as error:
            raise InputError(f"{path} is not a mechanism file: {error}") from error
    if ".asm" not in path.name:
        raise InputError(f"{path.name} is not an assembly. Give the .asm.txt file, or a .json file")
    try:
        return partdown.read(path, shapes=shapes)
    except partdown.PartdownError as error:
        raise InputError(str(error)) from error


def analyse(
    design: str | Path, loadcase: str | Path, *, samples: int = 1000, steps: int = 72, seed: int = 1
) -> tuple[Context, Ranking]:
    """Find the loads through one cycle, check every interface, and rank the failures."""
    return analyse_mechanism(
        read_design(design),
        Path(loadcase),
        samples=samples,
        steps=steps,
        seed=seed,
        folder=Path(design).parent,
    )


def analyse_mechanism(
    mech: Mechanism,
    loadcase: dict | Path,
    *,
    samples: int = 1000,
    steps: int = 72,
    seed: int = 1,
    folder: Path | None = None,
    masses: dict | None = None,
) -> tuple[Context, Ranking]:
    """`analyse` for a mechanism in memory. It is changed: the load case is added to it.

    `folder` holds the part files, for PartUp. `masses` is {body: {volume_mm3, com (mm),
    inertia_mm5 (9 numbers, about com, at unit density)}} measured from the drawn shapes,
    and is used only for bodies that the design and the load case give no mass.
    """
    from . import loadcase as loadcases
    from . import partup
    from .checks.run import run_checks
    from .library import Library
    from .ranking import rank
    from .solver import SolveError, solve
    from .trial import try_changes

    try:
        mech = loadcases.apply(mech, loadcase)
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    library = Library.load()
    _fill_measured(mech, masses or {}, library)
    warnings = partup.fill_mass(mech, folder, library) if folder else []
    sampler = Sampler(samples, seed)
    try:
        motion = solve(mech, sampler, library, steps)
        motion.notes.extend(warnings)
        ctx = Context(mech, motion, sampler, library)
        modes, missed = run_checks(ctx)
    except SolveError as error:
        raise InputError(f"the mechanism cannot be solved: {error}") from error
    except NameClash as error:
        raise InputError(str(error)) from error
    ranking = rank(ctx, modes, missed)
    try_changes(ctx, ranking.standings, steps)
    return ctx, ranking


def _fill_measured(mech: Mechanism, masses: dict, library) -> None:
    for name, found in masses.items():
        body = mech.bodies.get(name)
        if body is None or body.mass is not None:
            continue
        density = body.params.get("density")
        if density is None:
            material = library.get(body.material) if body.material else None
            density = material.props.get("density") if material else None
        if density is None:
            continue
        try:
            volume = float(found["volume_mm3"]) * 1e-9
            com = np.array(found["com"], float).reshape(3) * 1e-3
            inertia = np.array(found["inertia_mm5"], float).reshape(3, 3) * 1e-15
        except (KeyError, TypeError, ValueError):
            raise InputError(
                f"the measured mass of {name} needs volume_mm3, com [x, y, z] and "
                "inertia_mm5 (9 numbers)"
            ) from None
        if not (np.isfinite([volume, *com, *inertia.ravel()]).all() and volume > 0):
            continue
        low = None if density.low is None else volume * density.low
        high = None if density.high is None else volume * density.high
        source = "measured from the drawn shape"
        body.mass = Value(
            volume * density.nominal, "g", Origin.GEOMETRY, source, low, high, "volume x density"
        )
        if body.com is None:
            body.com = com
        if body.inertia is None:
            body.inertia = inertia * density.nominal
