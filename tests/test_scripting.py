"""The examples of docs/SCRIPTING.md, run as written, and the exit codes of a batch."""

import re
import shutil
from pathlib import Path

import pytest

from beachmark3d import api, cli, scripting

ROOT = Path(__file__).resolve().parents[1]
CRANK = ROOT / "examples" / "slider_crank"
PAGE = (ROOT / "docs" / "SCRIPTING.md").read_text(encoding="utf-8")
EXAMPLES = re.findall(r"```python\n(.*?)```", PAGE, re.S)


@pytest.fixture
def here(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "examples", tmp_path / "examples")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_there_are_three_examples():
    assert len(EXAMPLES) == 3


@pytest.mark.parametrize("i", range(3))
def test_example(i, here, capsys):
    exec(compile(EXAMPLES[i], f"SCRIPTING.md example {i + 1}", "exec"), {"__name__": "example"})
    assert capsys.readouterr().out.strip()


def test_a_run_from_python_is_the_run_from_the_command_line(here):
    result = scripting.open_design(CRANK).run(samples=100)
    ctx, ranking = api.analyse(CRANK / "main.asm.txt", CRANK / "loadcase.toml", samples=100)
    assert result.reserves == {s.mode.id: s.mode.reserve[0] for s in ranking.standings}


def test_a_change_of_an_unknown_thing_is_said(here):
    design = scripting.open_design(CRANK)
    with pytest.raises(api.InputError):
        design.set("load.no such load.force", "1 N")
    with pytest.raises(api.InputError):
        design.set("speed", "1 rpm")
    with pytest.raises(api.InputError):
        design.set("joint.no_such.length", "1 mm").run(samples=100)


def test_exit_codes(here, capsys):
    run = ["check", str(CRANK), "--samples", "100", "--allow-gaps"]
    assert cli.main([*run, "--at-least", "0.001"]) in (0, 1)
    assert cli.main([*run, "--at-least", "1e9"]) == 1
    assert cli.main(["check", str(here / "nothing"), "--samples", "100"]) == 2
    assert cli.main(["check", str(CRANK), "--samples", "100", "--at-least", "nan"]) == 2


def test_a_gap_is_not_a_pass(here, capsys):
    rig = ROOT / "experiments" / "bush_wear"
    run = ["check", str(rig), "--samples", "200", "--at-least", "0.1"]
    assert cli.main(run) == 3
    assert "not assessed" in capsys.readouterr().out
    table = here / "t.csv"
    assert cli.main([*run, "--allow-gaps", "--csv", str(table)]) == 0
    assert table.read_text(encoding="utf-8-sig").startswith("Design,")


def test_run_takes_the_same_question(here, capsys):
    run = ["run", str(CRANK / "main.asm.txt"), str(CRANK / "loadcase.toml"), "--samples", "100"]
    assert cli.main(run) == 0
    assert cli.main([*run, "--at-least", "1e9", "--allow-gaps"]) == 1
    assert "fails:" in capsys.readouterr().out
