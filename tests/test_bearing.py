import numpy as np
import pytest
from fakes import context, exact, steady

from beachmark3d.checks.bearing import fatigue_life, static_load
from beachmark3d.model import Interface
from beachmark3d.results import MissingInput

RPM800 = 800 * 2 * np.pi / 60


def bearing(**options):
    # 6308: Cr = 50.9 kN, C0r = 24.0 kN, f0 = 13.2 (Koyo's example)
    dims = {"C": exact(50900), "C0": exact(24000), "f0": exact(13.2)}
    return Interface("j", "rolling_bearing", dims, options=options)


def ctx_for(item, wrench, spin=RPM800, **kw):
    motion = steady("j", wrench, spin=spin, period=60 / 800)
    return context(motion, interfaces=(item,), **kw)


def test_published_combined_load_example():
    # Koyo: Fr = 3.5 kN, Fa = 1 kN, n = 800 gives P = 3.78 kN and about 50 900 h
    item = bearing(type="ball")
    ctx = ctx_for(item, [3500, 0, 1000, 0, 0, 0], samples=4000)
    mode = fatigue_life(ctx, item)
    assert mode.figures["equivalent load"][0] == pytest.approx(3780, rel=2e-3)
    assert mode.figures["L10 life"][0] / 3600 == pytest.approx(50900, rel=5e-3)
    # sample 0 is the median of the scatter; one in ten falls short of L10
    l10_cycles = 50900 * 3600 / (60 / 800)
    median = (np.log(2) / np.log(1 / 0.9)) ** (1 / 1.5)
    assert mode.cycles[0] == pytest.approx(median * l10_cycles, rel=5e-3)
    assert np.mean(mode.cycles[1:] < l10_cycles) == pytest.approx(0.1, abs=0.02)


def test_static_and_roller():
    item = bearing()
    mode = static_load(ctx_for(item, [3500, 0, 1000, 0, 0, 0]), item)
    assert mode.reserve[0] == pytest.approx(24000 / 3500)  # 0.6 Fr + 0.5 Fa < Fr
    roller = bearing(type="roller")
    with pytest.raises(MissingInput):
        fatigue_life(ctx_for(roller, [3500, 0, 1000, 0, 0, 0]), roller)


def test_missing_rating_and_still_bearing():
    item = bearing()
    assert fatigue_life(ctx_for(item, [100, 0, 0, 0, 0, 0], spin=0.0), item) is None
    del item.dims["C"]
    with pytest.raises(MissingInput) as err:
        fatigue_life(ctx_for(item, [100, 0, 0, 0, 0, 0]), item)
    assert err.value.needs == ["j.C"]
