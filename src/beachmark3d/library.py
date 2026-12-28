"""The material table and its reader."""

from __future__ import annotations

import re
import tomllib
from importlib import resources
from pathlib import Path

from . import units
from .materials import Material, Pair
from .model import Origin, Value

_DIMS = {
    "density": units.DENSITY,
    "E": units.STRESS,
    "nu": units.NONE,
    "yield_strength": units.STRESS,
    "ultimate": units.STRESS,
    "fatigue_1e6": units.STRESS,
    "fatigue_slope": units.NONE,
    "layer_ratio": units.NONE,
    "max_temp": units.TEMPERATURE,
    "conductivity": units.parse_unit("W/m/K")[1],
    "pv_limit": units.parse_unit("MPa m/s")[1],
    "pressure_limit": units.STRESS,
    "speed_limit": units.SPEED,
    "mu": units.NONE,
    "wear_rate": units.parse_unit("mm3/N/m")[1],
}
_HEAD = ("name", "kind", "printed", "counterface", "aliases")
_LUBRICATION = {"": "dry", "none": "dry", "grease": "greased", "oil": "oiled"}


def _norm(name: str) -> str:
    return re.sub(r"[\s_-]+", "", name).casefold()


def _lubrication(text: str) -> str:
    text = text.strip().lower()
    return _LUBRICATION.get(text, text)


def _value(entry: dict, prop: str, sources: dict[str, str], where: str) -> Value:
    what = f"{where}.{prop}"
    if prop not in _DIMS:
        raise ValueError(f"{what}: unknown property")
    if not isinstance(entry, dict) or not {"low", "nominal", "high", "source"} <= entry.keys():
        raise ValueError(f"{what}: needs low, nominal, high and source")
    low, nominal, high = (
        units.parse(entry[k], _DIMS[prop], what).si for k in ("low", "nominal", "high")
    )
    if not 0 < low <= nominal <= high:
        raise ValueError(f"{what}: needs 0 < low <= nominal <= high")
    source = entry["source"]
    for key, text in sources.items():
        source = source.replace(f"{{{key}}}", text)
    unit = entry["nominal"].strip().partition(" ")[2]
    return Value(nominal, unit, Origin.TABLE, source, low, high)


class Library:
    def __init__(self) -> None:
        self._materials: dict[str, Material] = {}  # by main name
        self._names: dict[str, str] = {}  # normalised name or alias -> main name
        self._groups: dict[str, str] = {}  # main name -> counterface group
        self._pairs: dict[tuple[frozenset[str], str], Pair] = {}

    @classmethod
    def load(cls, extra: Path | None = None) -> Library:
        library = cls()
        packaged = resources.files(__package__).joinpath("data/materials.toml")
        library._add(tomllib.loads(packaged.read_text(encoding="utf-8")))
        if extra is not None:
            library._add(tomllib.loads(Path(extra).read_text(encoding="utf-8")))
        return library

    def _add(self, data: dict) -> None:
        sources = data.get("sources", {})
        for entry in data.get("material", []):
            name = self._main(entry["name"])
            old = self._materials.get(name)
            kind = entry.get("kind", old.kind if old else None)
            if kind not in ("polymer", "metal"):
                raise ValueError(f"{name}: kind must be polymer or metal")
            props = dict(old.props) if old else {}
            for prop, raw in entry.items():
                if prop not in _HEAD:
                    props[prop] = _value(raw, prop, sources, name)
            printed = entry.get("printed", old.printed if old else False)
            self._materials[name] = Material(name, kind, printed, props)
            if "counterface" in entry:
                self._groups[name] = entry["counterface"]
            for alias in (name, *entry.get("aliases", [])):
                self._names[_norm(alias)] = name
        for entry in data.get("pair", []):
            a, b = self._side(entry["a"]), self._side(entry["b"])
            lubrication = _lubrication(entry.get("lubrication", "dry"))
            key = (frozenset((a, b)), lubrication)
            old = self._pairs.get(key)
            where = f"{a} on {b}"
            mu = _value(entry["mu"], "mu", sources, where) if "mu" in entry else old and old.mu
            if mu is None:
                raise ValueError(f"{where}: a pair needs mu")
            wear = old and old.wear_rate
            if "wear_rate" in entry:
                wear = _value(entry["wear_rate"], "wear_rate", sources, where)
            pair = Pair(old.a if old else a, old.b if old else b, lubrication, mu, wear)
            self._pairs[key] = pair
            # A part that carries its own oil is in this state when nothing is added.
            if entry.get("also_dry") or (old and self._pairs.get((key[0], "dry")) is old):
                self._pairs[(key[0], "dry")] = pair

    def _main(self, name: str) -> str:
        return self._names.get(_norm(name), name)

    def _side(self, name: str) -> str:
        """One side of a pair entry: a counterface group, or else a material."""
        group = next((g for g in self._groups.values() if _norm(g) == _norm(name)), None)
        return group or self._main(name)

    def get(self, name: str) -> Material | None:
        return self._materials.get(self._names.get(_norm(name)))

    def pair(self, a: str, b: str, lubrication: str = "dry") -> Pair | None:
        lubrication = _lubrication(lubrication)
        a, b = self._main(a), self._main(b)
        group_a, group_b = self._groups.get(a), self._groups.get(b)
        for tier in ([(a, b)], [(a, group_b), (group_a, b)], [(group_a, group_b)]):
            found = [self._pairs.get((frozenset(sides), lubrication)) for sides in tier]
            found = [p for p in found if p is not None]
            if found:
                # Two steels can match two entries: take the faster wearing one, either order.
                return max(found, key=lambda p: (p.wear_rate.nominal if p.wear_rate else 0, p.a))
        return None

    def replace(self, pair: Pair) -> None:
        """Take `pair` in place of the table's one for the same two sides."""
        self._pairs[(frozenset((pair.a, pair.b)), pair.lubrication)] = pair

    def names(self) -> list[str]:
        return list(self._materials)
