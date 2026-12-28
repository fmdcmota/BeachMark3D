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


def threads(code: str, **more: str) -> str:
    source = str(Path(beachmark3d.__file__).parent.parent)
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    code += "; import os; print(os.environ.get('OPENBLAS_NUM_THREADS'))"
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**env, "PYTHONPATH": source, **more},
        check=True,
    )
    return done.stdout.strip()


def test_the_program_keeps_numpy_to_one_thread():
    before = "import sys, beachmark3d._threads; assert 'numpy' not in sys.modules"
    assert threads(before) == "1"
    assert threads("import beachmark3d.cli") == "1"
    assert threads("import beachmark3d.desktop") == "1"


def test_a_number_already_set_stays_and_a_script_is_left_alone():
    assert threads("import beachmark3d.cli", OPENBLAS_NUM_THREADS="4") == "4"
    assert threads("import beachmark3d.api") == "None"
