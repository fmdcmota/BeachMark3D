"""Material properties and sliding pairs, each with a spread and a source."""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Value


@dataclass(frozen=True)
class Material:
    """`props` may hold: density, E, nu, yield_strength, ultimate, fatigue_1e6 (stress
    amplitude at 1e6 fully reversed cycles), fatigue_slope (m in N ~ S^-m), layer_ratio
    (strength across layers over strength along them), max_temp, pv_limit,
    pressure_limit, speed_limit. A property that is not known is absent.
    """

    name: str
    kind: str  # polymer or metal
    printed: bool = False
    props: dict[str, Value] = field(default_factory=dict)


@dataclass(frozen=True)
class Pair:
    """Dry sliding unless `lubrication` says otherwise. `wear_rate` is in m2/N, volume
    lost per force and distance, for both surfaces together."""

    a: str
    b: str
    lubrication: str
    mu: Value
    wear_rate: Value | None

    @property
    def key(self) -> str:
        """Names the pair in the sampler, so that every joint with it shares one draw."""
        suffix = "" if self.lubrication == "dry" else f", {self.lubrication}"
        return f"{self.a} on {self.b}{suffix}"
