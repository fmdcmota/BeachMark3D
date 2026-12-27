"""The whole analysis as one call."""

from __future__ import annotations

import json
from pathlib import Path

from .checks.base import Context
from .model import Mechanism
from .results import Ranking
from .sampling import NameClash, Sampler


class InputError(Exception):
    """The input cannot be used. The message is written for the user."""


def read_design(path: str | Path) -> Mechanism:
    """Read a Partdown assembly, or a mechanism in the neutral JSON format."""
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
        return partdown.read(path)
    except partdown.PartdownError as error:
        raise InputError(str(error)) from error


def analyse(
    design: str | Path, loadcase: str | Path, *, samples: int = 1000, steps: int = 72, seed: int = 1
) -> tuple[Context, Ranking]:
    """Find the loads through one cycle, check every interface, and rank the failures."""
    from . import loadcase as loadcases
    from . import partup
    from .checks.run import run_checks
    from .library import Library
    from .ranking import rank
    from .solver import SolveError, solve
    from .trial import try_changes

    mech = read_design(design)
    try:
        mech = loadcases.apply(mech, Path(loadcase))
    except loadcases.LoadCaseError as error:
        raise InputError(str(error)) from error
    library = Library.load()
    warnings = partup.fill_mass(mech, Path(design).parent, library)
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
