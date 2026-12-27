"""Reads Partdown designs into the neutral `Mechanism`, without a geometry kernel.

Only what a design states in numbers is taken. Anything else is listed in
`Mechanism.gaps` with what it costs.
"""

from __future__ import annotations

from pathlib import Path

from ..model import Mechanism
from .assembly import Reader, Scope
from .tokens import PartdownError, load

__all__ = ["PartdownError", "read"]


def read(path: str | Path) -> Mechanism:
    """Read an assembly file and the parts beside it."""
    path = Path(path)
    _, kind, title, statements = load(path)
    if kind != "assembly":
        raise PartdownError("this is a part; give the .asm file that uses it", path.name, 1)
    mech = Mechanism(title, source=str(path))
    reader = Reader(mech)
    reader.assembly(path, statements, Scope(), {}, 0)
    reader.place_bodies()
    return mech
