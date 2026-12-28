"""Draws the uncertain inputs, and remembers what was drawn.

Entry 0 of every array is the nominal case, so a result's nominal value is `x[0]` and
its spread is `x[1:]`. Each input has its own random stream, seeded by its name, so
adding one input never changes the draws of another.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np

from .model import Value

Z95 = 1.6448536269514722


@dataclass(frozen=True)
class Record:
    key: str
    value: Value
    samples: np.ndarray


class NameClash(ValueError):
    """Two different inputs have one name, so one would silently get the other's value."""


class Sampler:
    def __init__(self, samples: int = 400, seed: int = 1):
        self.n = samples + 1
        self.seed = seed
        self.records: dict[str, Record] = {}

    def fresh(self) -> Sampler:
        """One like this with nothing drawn yet, for another job of the same machine."""
        return Sampler(self.n - 1, self.seed)

    def _rng(self, key: str) -> np.random.Generator:
        return np.random.default_rng([self.seed, zlib.crc32(key.encode())])

    def draw(self, key: str, value: Value) -> np.ndarray:
        """Samples of a positive quantity, shape (n,).

        The spread is lognormal on each side of the nominal, so that it passes through
        `low` and `high` at the 5th and 95th percentiles.
        """
        if key in self.records:
            old = self.records[key].value
            if (old.nominal, old.low, old.high) != (value.nominal, value.low, value.high):
                raise NameClash(
                    f"two different inputs are both called {key}. Two things in the design or "
                    "the load case share a name; rename one of them"
                )
            return self.records[key].samples
        out = np.full(self.n, float(value.nominal))
        if value.nominal > 0 and (value.low is not None or value.high is not None):
            low = value.nominal if value.low is None else value.low
            high = value.nominal if value.high is None else value.high
            if not 0 < low <= value.nominal <= high:
                raise ValueError(
                    f"{key}: the range {low}..{high} must be positive and hold "
                    f"the nominal {value.nominal}"
                )
            z = self._rng(key).standard_normal(self.n - 1)
            down, up = np.log(value.nominal / low) / Z95, np.log(high / value.nominal) / Z95
            out[1:] *= np.exp(z * np.where(z < 0, down, up))
        self.records[key] = Record(key, value, out)
        return out

    def chance(self, key: str) -> np.ndarray:
        """Uniform draws in (0, 1) for scatter that no better input could remove.

        Entry 0 is 0.5, the median.
        """
        u = self._rng("chance:" + key).uniform(1e-9, 1 - 1e-9, self.n)
        u[0] = 0.5
        return u
