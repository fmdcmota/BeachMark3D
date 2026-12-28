"""Which way up to print each part: its checks done again with the layers across each axis."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from . import names
from .checks.base import Context
from .checks.member import LINK, SHAFT, SHAPE
from .results import MissingInput, Mode

_CHECKS = {"link": LINK, "shaft": SHAFT, "shape": SHAPE}


def ways(ctx: Context) -> list[dict]:
    """[{part, ways: [{up, reserve, limit}], best}] for each printed part whose strength is
    checked. `up` is the part's own axis that points away from the bed, `reserve` the median
    of the lowest of its checks (None where nothing loads it), `limit` what that check is.
    `best` is the axes that do as well as any, none where the way up makes no difference."""
    if ctx.motion.blocked:
        return []
    out = []
    for member in ctx.mech.members.values():
        body = ctx.mech.bodies[member.body]
        material = ctx.library.get(body.material) if body.material else None
        if not (material and material.printed):
            continue
        found = []
        given = body.build_dir
        try:
            for i, up in enumerate("xyz"):
                body.build_dir = np.eye(3)[i]
                turned = replace(member, options={**member.options, "layers": up})
                least, limit = np.inf, ""
                for check in _CHECKS[member.kind]:
                    try:
                        mode = check(ctx, turned)
                    except MissingInput:
                        continue
                    if isinstance(mode, Mode):
                        middle = float(np.median(mode.reserve))
                        if middle <= least:
                            least, limit = middle, names.cap(mode.title)
                if limit:
                    reserve = float(f"{least:.4g}") if np.isfinite(least) else None
                    found.append({"up": up, "reserve": reserve, "limit": limit})
        finally:
            body.build_dir = given
        if len(found) < 3:
            continue
        values = [np.inf if w["reserve"] is None else w["reserve"] for w in found]
        best = [w["up"] for w, v in zip(found, values, strict=True) if v >= 0.99 * max(values)]
        out.append({"part": member.body, "ways": found, "best": [] if len(best) == 3 else best})
    return out
