"""Optional: uses the `partup` program, where installed, to work out masses.

`partup info FILE --json` reports the volume, centroid and outer size of a part.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

from .model import GROUND, Body, Mechanism, Origin, Value
from .partdown.part import inside

_TIMEOUT = 60  # s


def _part_file(body: Body, design_dir: Path) -> Path | None:
    # `source` is the part file, perhaps followed by ":line".
    for name in (re.sub(r":\d+$", "", body.source), f"{body.name}.part.txt", f"{body.name}.part"):
        # A full path is taken too, where it is spelled as one inside the design folder.
        full = Path(name)
        if full.is_absolute() and full.is_relative_to(design_dir.resolve()):
            name = str(full.relative_to(design_dir.resolve()))
        path = inside(design_dir, name)
        if name and path and path.is_file():
            return path
    return None


def _measure(exe: str, path: Path) -> dict:
    """What PartUp says about one part. Raises `ValueError` with the reason if it cannot."""
    try:
        run = subprocess.run(
            [exe, "info", str(path), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT,
        )
        data = json.loads(run.stdout)
        if not data.get("ok"):
            errors = data.get("errors") or [{}]
            raise ValueError(errors[0].get("message", "it reported an error"))
        size = np.array(data["dimensions_mm"], float) / 1000
        centre = np.array(data["centroid_mm"], float) / 1000
        volume = float(data["volume_mm3"]) / 1e9
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{type(exc).__name__}: {exc}") from exc
    return {"size": size, "centre": centre, "volume": volume}


def fill_mass(mech: Mechanism, design_dir, library, exe: str | None = None) -> list[str]:
    """Give a mass, centre and inertia to bodies with no stated mass. Returns warnings."""
    still = mech.fixed_to(GROUND)  # their weight moves nothing
    wanted = [b for b in mech.bodies.values() if b.mass is None and b.name not in still]
    if not wanted:
        return []
    exe = exe or shutil.which("partup")
    if exe is None:
        names = ", ".join(b.name for b in wanted)
        return [
            f"PartUp is not installed, so the masses of {names} are missing: their weight "
            "and inertia are left out."
        ]
    warnings, measured = [], {}
    for body in wanted:
        lost = f"the weight and inertia of {body.name} are left out"
        path = _part_file(body, Path(design_dir))
        if path is None:
            warnings.append(f"No part file found for {body.name}: {lost}.")
            continue
        density = body.params.get("density")
        if density is None:
            material = library.get(body.material) if body.material else None
            density = material.props.get("density") if material else None
        if density is None:
            warnings.append(f"No density for {body.name}: {lost}.")
            continue
        try:
            if path not in measured:
                measured[path] = _measure(exe, path)
        except ValueError as exc:
            warnings.append(f"PartUp could not measure {path.name} ({exc}): {lost}.")
            continue
        found = measured[path]
        mass = found["volume"] * density.nominal
        note = (
            "solid part with its default parameters; inertia is approximate "
            "(a uniform box of the same outer size)"
        )
        low = high = None
        if density.low is not None and density.high is not None:
            low = found["volume"] * density.low
            high = found["volume"] * density.high
        body.mass = Value(mass, "g", Origin.GEOMETRY, f"PartUp, {path.name}", low, high, note)
        if body.com is None:
            body.com = found["centre"]
        if body.inertia is None:
            square = found["size"] ** 2
            body.inertia = np.diag(mass / 12 * (square.sum() - square))
    return warnings
