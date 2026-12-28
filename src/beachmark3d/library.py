"""The material table and its reader."""

from __future__ import annotations

import re
import tomllib
from dataclasses import replace as _with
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
# What a material of one's own may give for itself; the rest comes from the one it copies.
OWN_PROPS = (
    "density",
    "E",
    "yield_strength",
    "ultimate",
    "fatigue_1e6",
    "layer_ratio",
    "max_temp",
    "pressure_limit",
    "speed_limit",
    "pv_limit",
)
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
        self._copied: dict[str, str] = {}  # material of one's own -> the one it copies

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
            if kind not in ("polymer", "metal", "wood"):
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

    def own(self, tables) -> list[str]:
        """Add the [[material]] tables of a setup: copies of a material of the table with some
        figures of one's own. Returns what is wrong with them."""
        if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
            return ["[[material]]: must be a list of tables"]
        errors = []
        for table in tables:
            try:
                self._copy(table)
            except ValueError as error:
                errors.append(f"[[material]] {table.get('name', '')}: {error}")
        return errors

    def _copy(self, table: dict) -> None:
        name = table.get("name")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 40:
            raise ValueError("give it a name of up to 40 letters")
        taken = self._names.get(_norm(name))
        if taken is not None and taken not in self._copied:
            raise ValueError("the table already has that name; choose another")
        base = self.get(str(table.get("copy_of", "")))
        if base is None or base.name in self._copied:
            raise ValueError("copy_of must name a material of the table")
        if not isinstance(table.get("printed"), bool):
            raise ValueError("say whether it is printed: printed = true or false")
        unknown = set(table) - {"name", "copy_of", "printed", *OWN_PROPS}
        if unknown:
            raise ValueError(f"unknown key {sorted(unknown)[0]!r}")
        props = {
            prop: _with(value, source=f"copied from {base.name}: {value.source}")
            for prop, value in base.props.items()
        }
        for prop in OWN_PROPS:
            if prop in table:
                props[prop] = self._typed(table[prop], prop, base)
        self._materials[name] = Material(name, base.kind, table["printed"], props)
        self._names[_norm(name)] = name
        self._copied[name] = base.name
        if base.name in self._groups:
            self._groups[name] = self._groups[base.name]

    def _typed(self, raw, prop: str, base: Material) -> Value:
        """A figure of one's own. Without limits of its own it is as uncertain, in share, as
        the figure it replaces."""
        given = raw if isinstance(raw, dict) else {"value": raw}
        read = {
            key: units.parse(str(given[key]), _DIMS[prop], prop).si
            for key in ("value", "low", "high")
            if key in given
        }
        if "value" not in read:
            raise ValueError(f"{prop}: needs a value")
        value = read["value"]
        old = base.props.get(prop)
        shares = (old.low / old.nominal, old.high / old.nominal) if old else (0.8, 1.2)
        low = read.get("low", value * shares[0])
        high = read.get("high", value * shares[1])
        if not 0 < low <= value <= high:
            raise ValueError(f"{prop}: needs 0 < low <= value <= high")
        if "low" in read and "high" in read:
            spread = "your limits"
        elif old:
            spread = f"spread as of {base.name}"
        else:
            spread = "20% either way assumed"
        unit = str(given["value"]).strip().partition(" ")[2]
        return Value(value, unit, Origin.USER, f"your figure, {spread}", low, high)

    def pair(self, a: str, b: str, lubrication: str = "dry") -> Pair | None:
        lubrication = _lubrication(lubrication)
        a, b = self._main(a), self._main(b)
        found = self._pair(a, b, lubrication)
        if found is None:  # a copy slides as what it was copied from does
            was_a, was_b = self._copied.get(a, a), self._copied.get(b, b)
            if (was_a, was_b) != (a, b):
                found = self._pair(was_a, was_b, lubrication)
        return found

    def _pair(self, a: str, b: str, lubrication: str) -> Pair | None:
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
