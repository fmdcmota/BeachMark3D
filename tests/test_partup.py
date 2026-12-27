import json
import sys

import numpy as np
import pytest
from fakes import Library

from beachmark3d.model import Body, Mechanism, Origin
from beachmark3d.partup import fill_mass


def fake_partup(tmp_path):
    """A program that answers like `partup info FILE --json` for a 10 x 20 x 30 mm block."""
    answer = {
        "ok": True,
        "dimensions_mm": [10, 20, 30],
        "centroid_mm": [5, 0, 0],
        "volume_mm3": 6000,
    }
    script = tmp_path / "fake.py"
    script.write_text(f"print({json.dumps(answer)!r})\n")
    if sys.platform == "win32":
        exe = tmp_path / "partup.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe = tmp_path / "partup"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(0o755)
    return str(exe)


def test_mass_from_volume_and_box_inertia(tmp_path):
    (tmp_path / "block.part.txt").write_text("partdown 3\n")
    mech = Mechanism(
        "m",
        bodies={
            "a": Body("a", "plastic", source="block.part.txt:2"),
            "b": Body("b", "plastic", source="gone.part.txt"),
        },
    )
    warnings = fill_mass(mech, tmp_path, Library(), fake_partup(tmp_path))
    a = mech.bodies["a"]
    mass = 6000e-9 * 1240  # 7.44 g
    assert a.mass.nominal == pytest.approx(mass)
    assert a.mass.origin == Origin.GEOMETRY and "approximate" in a.mass.note
    assert a.com == pytest.approx([0.005, 0, 0])
    ixx = mass / 12 * (0.02**2 + 0.03**2)
    assert np.diag(a.inertia)[0] == pytest.approx(ixx)
    assert len(warnings) == 1 and "No part file found for b" in warnings[0]


def test_without_partup(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    mech = Mechanism("m", bodies={"a": Body("a", "plastic")})
    (warning,) = fill_mass(mech, tmp_path, Library())
    assert "not installed" in warning and "inertia are left out" in warning
    assert mech.bodies["a"].mass is None


def test_a_material_without_a_density_is_named_not_partup(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    mech = Mechanism("m", bodies={"crank": Body("crank", "Delrin 500P")})

    class NoDensity:
        def get(self, name):
            return None

    (warning,) = fill_mass(mech, tmp_path, NoDensity())
    assert "density of 'Delrin 500P' is not known" in warning and "PartUp" not in warning
    assert "Give mass under [part.crank]" in warning
