import pytest

from beachmark3d.library import Library
from beachmark3d.model import Origin


@pytest.fixture(scope="module")
def library():
    return Library.load()


def test_every_value_has_a_spread_and_an_honest_source(library):
    values = [v for name in library.names() for v in library.get(name).props.values()]
    pairs = library._pairs.values()
    values += [v for p in pairs for v in (p.mu, p.wear_rate) if v is not None]
    for v in values:
        assert 0 < v.low <= v.nominal <= v.high, v
        assert v.origin is Origin.TABLE
        assert "http" in v.source or v.source.startswith("judgement"), v.source
        assert "{" not in v.source, v.source


def test_spellings_and_aliases_give_one_name(library):
    for spelling in ("6061-T6", "6061 t6", "6061_T6", "Aluminum", "aluminium   6061"):
        assert library.get(spelling).name == "6061-T6"
    assert library.get("steel").name == "1018 steel"
    assert library.get("PA12").name == "PA12 SLS"
    for vague in ("plastic", "metal", "nylon", "unobtainium"):
        assert library.get(vague) is None


def test_pair_is_the_same_both_ways_and_falls_back_to_the_counterface(library):
    pla = library.pair("PLA", "1018")
    assert (pla.a, pla.b) == ("PLA", "steel")
    for other in ("steel", "hardened steel", "stainless steel"):
        assert library.pair("PLA", other) == pla
        assert library.pair(other, "pla") == pla
    # Two steels match two entries; the order must not choose between them.
    assert library.pair("304", "1018") == library.pair("1018", "304")
    assert library.pair("hardened steel", "hardened steel").a == "hardened steel"
    assert library.pair("PLA", "steel", "grease").lubrication == "greased"
    assert library.pair("PLA", "steel", "greased").wear_rate is None
    # The oil is in the bush.
    assert library.pair("oilite", "steel").lubrication == "oiled"


def test_unknown_pairs_are_not_invented(library):
    assert library.pair("PLA", "PETG") is None
    assert library.pair("brass", "brass") is None
    assert library.pair("PETG", "steel", "greased") is None
    assert library.pair("PLA", "unobtainium") is None


def test_values_are_stored_in_si(library):
    assert library.pair("PLA", "steel").wear_rate.nominal == pytest.approx(7e-14)  # 7e-5 mm3/N/m
    assert library.get("PLA").props["E"].nominal == pytest.approx(2.3e9)  # 2.3 GPa
    hot = library.get("PLA").props["max_temp"]
    assert (hot.nominal, hot.unit) == (pytest.approx(323.15), "degC")  # 50 + 273.15


def test_extra_file_overrides_one_value_and_adds_a_material(tmp_path):
    extra = tmp_path / "mine.toml"
    extra.write_text(
        """
[[material]]
name = "pla"
E = { low = "3 GPa", nominal = "3 GPa", high = "3 GPa", source = "judgement, my coupon" }

[[material]]
name = "ASA"
kind = "polymer"

[[pair]]
a = "asa"
b = "steel"
mu = { low = "0.3", nominal = "0.4", high = "0.5", source = "judgement" }
""",
        encoding="utf-8",
    )
    library = Library.load(extra)
    assert library.get("PLA").props["E"].nominal == 3e9
    assert library.get("PLA").props["ultimate"].nominal == pytest.approx(54.9e6)
    assert library.pair("ASA", "hardened steel").mu.nominal == 0.4


def test_no_material_breaks_before_it_yields():
    library = Library.load()
    for name in library.names():
        props = library.get(name).props
        for end in ("low", "nominal", "high"):
            assert getattr(props["ultimate"], end) >= getattr(props["yield_strength"], end), name
        assert "conductivity" in props, name
