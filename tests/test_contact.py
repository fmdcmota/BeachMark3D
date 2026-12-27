import numpy as np
import pytest
from fakes import Library, context, exact, plastic, steady, steel

from beachmark3d.checks.contact import (
    CONTACT,
    contact_fatigue,
    line_contact,
    polymer_pressure,
    surface_yield,
)
from beachmark3d.model import Contact
from beachmark3d.results import MissingInput, NotAssessed

PSI = 6894.757


def test_published_wheel_on_flat():
    """Shigley ch. 3 example: 6 in wheel, 2 in wide, on a flat, 800 lbf.

    b = 0.3084 mm, p_max = 20 980 psi = 144.7 MPa, tau_max about 0.30 p_max = 43.4 MPa.
    """
    pmax, half, tau = line_contact(
        800 * 4.448222 / 0.0508, 0.0762, np.inf, 14.5e6 * PSI, 0.211, 30e6 * PSI, 0.292
    )
    assert half == pytest.approx(0.3084e-3, rel=2e-3)
    assert pmax == pytest.approx(144.7e6, rel=2e-3)
    assert tau == pytest.approx(43.4e6, rel=2e-3)


def roller(**change):
    dims = {"force": 100.0, "r1": 0.005, "r2": -0.02, "width": 0.004} | change
    c = Contact("cam", {k: exact(v) for k, v in dims.items()}, {"a": "steel", "b": "plastic"})
    ctx = context(steady("j", [0] * 6), library=Library(steel(), plastic()))
    return ctx, c


def test_roller_in_hollow():
    # 1/R = 200 - 50 = 150 /m; compliance = (1-.29^2)/205e9 + (1-.35^2)/3e9 = 2.9697e-10
    # w = 100/0.004 = 25000 N/m; a = sqrt(4 w C/(pi 150)) = 0.25103 mm; p = 2w/(pi a) = 63.40 MPa
    ctx, c = roller()
    mode = polymer_pressure(ctx, c)
    assert mode.figures["peak contact pressure"][0] == pytest.approx(63.40e6, rel=1e-3)
    assert mode.reserve[0] == pytest.approx((40 / 63.40) ** 2, rel=2e-3)
    assert mode.cycles[0] == 0
    assert mode.fixes[0].to == 15.5  # 4 mm x 1.5 / 0.398 = 15.07, up to the next 0.5
    soft = surface_yield(ctx, c)
    assert soft.reserve[0] == pytest.approx((0.577 * 40 / (0.3 * 63.40)) ** 2, rel=2e-3)
    assert isinstance(contact_fatigue(ctx, c), NotAssessed)
    assert len(CONTACT) == 3


def test_missing_width_and_tight_hollow():
    ctx, c = roller()
    del c.dims["width"]
    with pytest.raises(MissingInput) as err:
        surface_yield(ctx, c)
    assert err.value.needs == ["cam.width"]
    ctx, c = roller(r2=-0.004)
    with pytest.raises(MissingInput):
        surface_yield(ctx, c)
