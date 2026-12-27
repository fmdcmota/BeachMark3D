"""Reads Partdown designs into the neutral `Mechanism`, without a geometry kernel.

Only what a design states in numbers is taken. Anything else is listed in
`Mechanism.gaps` with what it costs.
"""

from __future__ import annotations

from pathlib import Path

from ..model import Mechanism
from .assembly import ParamError, Reader, Scope
from .tokens import PartdownError, load

__all__ = ["PartdownError", "read"]


def read(path: str | Path, params: dict | None = None, shapes: bool = False) -> Mechanism:
    """Read an assembly file and the parts beside it.

    `params` is {use name: {parameter: text or Quantity}} and changes the parameters of
    the parts that the assembly uses. `shapes` also reads what each part looks like.
    """
    path = Path(path)
    _, kind, title, statements = load(path)
    if kind != "assembly":
        raise PartdownError("this is a part; give the .asm file that uses it", path.name, 1)
    mech = Mechanism(title, source=str(path))
    reader = Reader(mech, params, shapes)
    scope = Scope()
    reader.assembly(path, statements, scope, {}, 0)
    unknown = sorted(set(reader.params) - reader.changed)
    if unknown:
        names = ", ".join([*scope.uses, *scope.nested]) or "none"
        raise ParamError(
            f"{path.name} uses nothing called '{unknown[0]}', so its parameters cannot be "
            f"changed. It uses: {names}"
        )
    reader.place_bodies()
    return mech
