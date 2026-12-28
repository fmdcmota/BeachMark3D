"""The program starts without its command being on the PATH."""

import os
import subprocess
import sys
from pathlib import Path

import beachmark3d


def test_it_starts_as_a_module():
    source = str(Path(beachmark3d.__file__).parent.parent)
    done = subprocess.run(
        [sys.executable, "-m", "beachmark3d", "--version"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": source},
    )
    assert done.returncode == 0, done.stderr
    assert beachmark3d.__version__ in done.stdout
