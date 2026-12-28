"""A mass stated in an example is what its drawn shape weighs, solid, in its material."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from beachmark3d.web import service

TESTS = Path(__file__).parent
EXAMPLES = sorted(p.parent for p in (TESTS.parent / "examples").glob("*/main.asm.txt"))


def stated(folder: Path) -> dict[str, tuple[float, float, dict]]:
    """Each part that states a mass: the mass in g, its density in kg/m3 and its shape."""
    files, main = service.folder_files(folder / "main.asm.txt")
    answer = service.handle("open", {"files": files, "main": main})
    assert answer["ok"], answer
    return {
        b["name"]: (b["mass_g"], b["density"], b["shape"])
        for b in answer["design"]["bodies"]
        if b["mass_g"] is not None and b["shape"] and b["shape_complete"] and b["density"]
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to draw the shapes")
@pytest.mark.parametrize("folder", EXAMPLES, ids=lambda p: p.name)
def test_stated_masses_are_those_of_the_shapes(folder):
    parts = stated(folder)
    drawn = subprocess.run(
        ["node", str(TESTS / "volumes.mjs")],
        input=json.dumps({name: shape for name, (_, _, shape) in parts.items()}),
        capture_output=True,
        text=True,
        check=True,
        timeout=600,
    )
    for name, volume in json.loads(drawn.stdout).items():
        mass, density, _ = parts[name]
        solid = volume * density * 1e-6
        assert mass == pytest.approx(solid, rel=0.03), (
            f"{name}: {mass} g stated, {solid:.3g} g drawn"
        )
