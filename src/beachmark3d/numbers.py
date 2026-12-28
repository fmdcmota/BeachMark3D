"""What the answer becomes with one input at an end of its range.

The whole machine is tested again with that one input pinned there and every other at its
typical value. Two inputs that act together are missed: the map of two values shows those.
"""

from __future__ import annotations

import math
from dataclasses import replace

from . import names
from .api import assess
from .sampling import Sampler


class Pinned(Sampler):
    """Typical values, but for one input that is held at an end of its range."""

    def __init__(self, key: str, end: str, drawn: list | None = None):
        super().__init__(0)
        self.key, self.end = key, end
        self.drawn = [] if drawn is None else drawn  # shared by the jobs of one machine

    def fresh(self) -> Pinned:
        return Pinned(self.key, self.end, self.drawn)

    def draw(self, key, value):
        if key == self.key:
            at = getattr(value, self.end)
            self.drawn.append(True)
            if at is not None:
                value = replace(value, nominal=at, low=None, high=None)
        return super().draw(key, value)


def lowest(modes) -> dict:
    """The lowest reserve of the whole machine, and what has it. No limit is None."""
    sound = [m for m in modes if not (m.guessed or math.isnan(m.reserve[0]))]
    mode = min(sound, key=lambda m: m.reserve[0], default=None)
    if mode is None or not math.isfinite(mode.reserve[0]):
        return {"reserve": None, "mode": "", "name": ""}
    name = names.of_failure(mode.where, mode.title, mode.id)
    return {"reserve": float(mode.reserve[0]), "mode": mode.id, "name": name}


def ends(design, data: dict, key: str, **given) -> dict:
    """{"low": ..., "high": ...} of `lowest` with `key` at each end of its range.

    `design()` reads the design afresh, and `given` goes to `api.assess`. "used" is false
    where no test looked the input up, so that pinning it says nothing.
    """
    out, used = {}, False
    for end in ("low", "high"):
        sampler = Pinned(key, end)
        mech = design()
        modes = assess(mech, data, sampler, compare=False, **given)[1]
        out[end] = lowest(modes)
        used = used or bool(sampler.drawn)
    return {**out, "used": used}
