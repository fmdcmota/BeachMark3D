"""Where in the setup or the design a suggested change belongs."""

from __future__ import annotations

import re

from ..model import Mechanism
from ..trial import with_lead

_TABLES = {"joint": "interfaces", "gear": "gears", "contact": "contacts", "part": "members"}


def edits(change: dict, loadcase: dict, mech: Mechanism) -> dict:
    """{"edits": [...]} that make a change from the report, or {"manual": why not}.

    An edit is {"path": [table, name, key], "value"} in the load case, or
    {"part", "param", "value"} in the design.
    """
    if change["to"] is None:
        return {"manual": ""}
    where, _, key = change["parameter"].rpartition(".")
    value = f"{change['to']:g} {change['unit']}".strip()
    if change["parameter"] in ("drive.motor_torque", "drive.motor_force"):
        return {"edits": [{"path": ["drive", key], "value": value}]}
    if key == "module":
        return {"manual": "Larger teeth need the shafts moved. Change both in the design's files."}
    if key == "lead" and with_lead(mech, where, 1.0)[1]:
        return {"manual": "The nut's travel goes with the lead. Change both in the design's files."}
    table = next((t for t, group in _TABLES.items() if where in getattr(mech, group)), None)
    given = loadcase.get(table, {}).get(where)
    if not isinstance(given, dict):
        return {"manual": "Change this in the design's files, then open them again."}
    now = given.get(key)
    size = re.fullmatch(r"=(.+)\.([\w-]+)", now.strip()) if isinstance(now, str) else None
    if size is None:
        if table == "gear" and key not in given:
            return {"manual": "Change this in the files of both gears, then open them again."}
        return {"edits": [{"path": [table, where, key], "value": value}]}
    part, param = size.groups()
    parts = [part]
    if table == "gear" and key == "face_width":
        # Teeth are only as strong as the width over which they meet.
        mesh = mech.gears[where]
        parts += [p for p in (mesh.part_a, mesh.part_b) if p and p != part]
    stuck = [p for p in parts if not _can_change(mech, p, param)]
    if stuck:
        names = " and ".join(parts)
        return {"manual": f"Change {param} in the file of {names}, then open the design again."}
    return {"edits": [{"part": p, "param": param, "value": value} for p in parts]}


def _can_change(mech: Mechanism, part: str, param: str) -> bool:
    """Only a part that the main assembly uses itself can have its sizes changed."""
    body = mech.bodies.get(part)
    return bool(body) and "." not in part and param in body.param_info
