import io
import json
import shutil
import sys
from pathlib import Path

import pytest

from beachmark3d.cli import main

FOLDER = Path(__file__).parent.parent / "examples" / "slider_crank"
RUN = ["run", str(FOLDER / "main.asm.txt"), str(FOLDER / "loadcase.toml")]
QUICK = ["--samples", "100", "--steps", "24"]


@pytest.mark.parametrize(
    ("option", "value", "said"),
    [("--samples", "99", "100 or more"), ("--steps", "23", "24 or more"), ("--seed", "-1", "0 or")],
)
def test_numbers_out_of_range(capsys, option, value, said):
    with pytest.raises(SystemExit) as stopped:
        main([*RUN, option, value])
    assert stopped.value.code == 2 and said in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--json", "--html"])
def test_report_is_printed_when_a_file_cannot_be_written(tmp_path, capsys, option):
    assert main([*RUN, *QUICK, option, str(tmp_path / "no" / "out")]) == 1
    seen = capsys.readouterr()
    assert "RANKING" in seen.out and "Wrote" not in seen.out
    assert seen.err.startswith("beachmark: cannot write") and seen.err.count("\n") == 1


def test_piped_json_is_utf8(monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert main([*RUN, *QUICK, "--json", "-"]) == 0
    sys.stdout.flush()
    json.loads(raw.getvalue().decode("utf-8"))


def test_init_quotes_spaces_and_reports_a_bad_path(tmp_path, capsys):
    folder = tmp_path / "a b"
    shutil.copytree(FOLDER, folder)
    design = str(folder / "main.asm.txt")
    assert main(["init", design, "-o", str(folder / "new.toml")]) == 0
    assert f'run "{design}" "{folder / "new.toml"}"' in capsys.readouterr().out
    assert main(["init", design, "-o", str(folder / "no" / "new.toml")]) == 2
    assert "cannot write" in capsys.readouterr().err


def test_too_many_samples(capsys):
    with pytest.raises(SystemExit) as stopped:
        main([*RUN, "--samples", "1000000000000"])
    assert stopped.value.code == 2 and "the largest is 20000" in capsys.readouterr().err


def test_out_of_memory_is_one_line(monkeypatch, capsys):
    def full(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr("beachmark3d.cli.analyse", full)
    assert main(RUN) == 1
    assert capsys.readouterr().err.startswith("beachmark: not enough memory")


@pytest.mark.parametrize(
    ("command", "called"),
    [(RUN, "analyse"), (["show", RUN[1]], "read_design"), (["init", RUN[1]], "read_design")],
)
def test_ctrl_c_is_one_line(monkeypatch, tmp_path, capsys, command, called):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(f"beachmark3d.cli.{called}", stop)
    if command[0] == "init":
        command = [*command, "-o", str(tmp_path / "new.toml")]
    assert main(command) == 130
    assert capsys.readouterr().err == "beachmark: stopped\n"


def test_ctrl_c_while_writing_leaves_no_half_file(monkeypatch, tmp_path, capsys):
    def stop(*args):
        raise KeyboardInterrupt

    out = tmp_path / "report.html"
    out.write_text("old", encoding="utf-8")
    monkeypatch.setattr("os.replace", stop)
    assert main([*RUN, *QUICK, "--html", str(out)]) == 130
    assert out.read_text(encoding="utf-8") == "old" and list(tmp_path.iterdir()) == [out]


def test_a_mistake_in_the_design_is_said_before_the_load_case(tmp_path, capsys):
    shutil.copytree(FOLDER, tmp_path, dirs_exist_ok=True)
    main_file = tmp_path / "main.asm.txt"
    text = main_file.read_text(encoding="utf-8").replace("rod.part", "rood.part")
    main_file.write_text(text, encoding="utf-8")
    assert main(["run", str(main_file), str(tmp_path / "loadcase.toml")]) == 2
    said = capsys.readouterr().err
    assert said.index("'rood.part' is not beside") < said.index("problems in")


def test_a_joint_that_was_not_used_is_named_when_the_mechanism_fails_to_close(tmp_path, capsys):
    """A crank and a rocker joined by a coupler, whose ball joint on the crank is not read."""
    ends = {
        "base": {"o": "0, 0, 0", "q": "0, 80 mm, 0"},
        "crank": {"s": "0, 0, 0", "tip": "20 mm, 0, 0"},
        "coupler": {"e1": "0, 0, 0", "e2": "-20 mm, 100.5212 mm, 56.3816 mm"},
        "rocker": {"p": "0, 0, 0", "tip": "60 mm, 0, 0"},
    }
    for name, frames in ends.items():
        lines = [f" frame {key} = place(origin: [{at}])\n" for key, at in frames.items()]
        text = f'partdown 3\npart "{name}" {{\n{"".join(lines)}}}\n'
        (tmp_path / f"{name}.part").write_text(text, encoding="utf-8")
    lines = [f' use {name} = part("{name}.part")' for name in ends]
    lines += [
        " joint shaft = revolute(base.o, crank.s, same_way: true)",
        " joint b1 = ball(crank.tip, coupler.e1, same_way: true)",
        " joint piv = revolute(base.q, rocker.p, same_way: true, at: 70 deg)",
        " close b2 = ball(coupler.e2, rocker.tip, same_way: true)",
    ]
    design = tmp_path / "main.asm"
    design.write_text("\n".join(['partdown 3\nassembly "A" {', *lines, "}"]), encoding="utf-8")
    loadcase = tmp_path / "loadcase.toml"
    loadcase.write_text(
        'no_external_load = true\n[drive]\njoint = "shaft"\nspeed = "60 rpm"\n'
        '[duty]\nlife = "1 h"\n',
        encoding="utf-8",
    )
    assert main(["run", str(design), str(loadcase)]) == 2
    said = capsys.readouterr().err
    assert said.index("b1: joint type 'ball' is not supported") < said.index("does not close: b2")
