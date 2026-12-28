"""Changed sizes: in a saved setup, on the command line, and written back into the parts."""

import base64
import io
import json
import re
import shutil
import tomllib
import zipfile
from pathlib import Path

import pytest

from beachmark3d import report
from beachmark3d.api import InputError, analyse
from beachmark3d.cli import main
from beachmark3d.web import service

FOLDER = Path(__file__).parent.parent / "examples" / "slider_crank"
SIZES = {"rod": {"thick": "10 mm"}, "crank": {"throw": "19 mm"}}


def ask(action: str, payload: dict) -> dict:
    result = json.loads(json.dumps(service.handle(action, payload), allow_nan=False))
    assert result["ok"], result
    return result


@pytest.fixture(scope="module")
def design() -> dict:
    files, main_file = service.folder_files(FOLDER / "main.asm.txt")
    loadcase = tomllib.loads(files.pop("loadcase.toml"))
    return {"files": files, "main": main_file, "loadcase": loadcase}


def saved(design: dict, **more) -> str:
    run = {"main": design["main"], "name": "Press setup.toml", "samples": 100}
    return ask("toml", {"loadcase": design["loadcase"], "run": run, **more})["text"]


def test_a_saved_setup_gives_the_same_result_on_the_command_line(design, tmp_path, capsys):
    # As the app does it: the sizes go with each call, and the drawn parts give the weights.
    weighed = {
        "volume_mm3": 4000.5,
        "com": [7.25, 0.0, 0.0],
        "inertia_mm5": [1e5, 0, 0, 0, 4e5, 0, 0, 0, 4e5],
    }
    masses = {"crank": weighed}
    ran = ask("run", {**design, "params": SIZES, "masses": masses, "samples": 100})["report"]
    text = saved(design, sizes=SIZES, measured=masses)
    assert 'beachmark run "main.asm.txt" "Press setup.toml" --samples 100' in text
    assert tomllib.loads(text)["size"] == SIZES

    shutil.copytree(FOLDER, tmp_path / "design")
    (tmp_path / "design" / "Press setup.toml").write_text(text, encoding="utf-8")
    command = ["run", str(tmp_path / "design" / "main.asm.txt")]
    command += [str(tmp_path / "design" / "Press setup.toml"), "--samples", "100", "--json", "-"]
    assert main(command) == 0
    assert json.loads(capsys.readouterr().out) == ran


def test_opening_a_setup_says_which_sizes_it_changes(design):
    # The saved setup is taken, also where the load case it was made from still lies beside it.
    older = (FOLDER / "loadcase.toml").read_text(encoding="utf-8")
    files = {
        **design["files"],
        "loadcase.toml": older,
        "Press setup.toml": saved(design, sizes=SIZES),
    }
    first = ask("open", {"files": files, "main": "main.asm.txt", "sizes": True})
    assert first["sizes"] == SIZES and "size" not in first["draft"]
    (said,) = first["problems"]
    assert said.startswith("loadcase.toml was not used:") and "Press setup.toml" in said
    again = ask("open", {"files": files, "main": "main.asm.txt", "params": first["sizes"]})
    assert "sizes" not in again
    assert again["design"]["bodies"][1]["params"][0]["value"] == 19


@pytest.mark.parametrize(
    ("table", "said"),
    [
        ('[size.rood]\nthick = "10 mm"', "unknown part 'rood'. Did you mean 'rod'?"),
        ('[size.rod]\nthik = "10 mm"', "unknown size of rod 'thik'. Did you mean 'thick'?"),
        ('[size.rod]\nthick = "10 deg"', "wrong kind of value"),
        ("[size.rod]\nthick = 10", "wrong kind of value"),
        ('[size.rod]\nthick = "0 mm"', "must be above zero"),
        ('size = "10 mm"', "must be a table"),
    ],
)
def test_a_size_that_cannot_be_used_is_an_input_error(design, tmp_path, capsys, table, said):
    shutil.copytree(FOLDER, tmp_path / "design")
    setup = tmp_path / "design" / "loadcase.toml"
    top, _, rest = setup.read_text(encoding="utf-8").partition("[drive]")
    text = f"{table}\n" if table.startswith("size") else ""
    text += f"{top}[drive]{rest}"
    text += "" if table.startswith("size") else f"\n{table}\n"
    setup.write_text(text, encoding="utf-8")
    assert main(["run", str(tmp_path / "design" / "main.asm.txt"), str(setup)]) == 2
    assert said in capsys.readouterr().err
    files = {**design["files"], "loadcase.toml": text}
    opened = ask("open", {"files": files, "main": "main.asm.txt", "sizes": True})
    assert opened["sizes"] == {} and any(said in p for p in opened["problems"])


def unzipped(answer: dict) -> dict:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(answer["data"]))) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def test_changed_parts_differ_only_in_the_values(design):
    files = {name: text.replace("\n", "\r\n") for name, text in design["files"].items()}
    files["Press setup.toml"] = saved(design, sizes=SIZES)
    got = unzipped(ask("changed_parts", {"files": files, "main": "main.asm.txt", "params": SIZES}))
    assert set(got) == set(design["files"])  # the setup would change the sizes again
    assert got["rod.part.txt"] == files["rod.part.txt"].replace("thick = 8 mm", "thick = 10 mm")
    assert got["crank.part.txt"] == files["crank.part.txt"].replace("= 15 mm in", "= 19 mm in")
    for name in ("frame.part.txt", "ram.part.txt", "main.asm.txt"):
        assert got[name] == files[name]


PART = """partdown 3
part "Bar" {
  material "PLA"
  param length = 40 mm "Length" // param length = 1 mm
  param wide = length / 4 "Width"
  sketch s on xy { outline = rect(length, wide) }
  body = extrude(s, 5 mm)
}
"""


def bars(assembly: str, params: dict) -> dict:
    main_file = f'partdown 3\nassembly "Bars" {{\n{assembly}\n}}\n'
    files = {"main.asm.txt": main_file, "bar.part.txt": PART}
    return service.handle("changed_parts", {"files": files, "params": params})


def test_a_size_that_the_assembly_passes_is_changed_there():
    use = '  use a = part("bar.part", length: 30 mm)\n  use b = part("bar.part")'
    got = unzipped(bars(use, {"a": {"length": "35 mm"}}))
    assert got["bar.part.txt"] == PART
    assert 'use a = part("bar.part", length: 35 mm)' in got["main.asm.txt"]


@pytest.mark.parametrize(
    ("assembly", "params", "said"),
    [
        ('  use a = part("bar.part")', {"a": {"wide": "12 mm"}}, "not a plain number"),
        (
            '  param l = 30 mm\n  use a = part("bar.part", length: l)',
            {"a": {"length": "35 mm"}},
            "not a plain number",
        ),
        (
            '  use a = part("bar.part")\n  use b = part("bar.part")',
            {"a": {"length": "35 mm"}},
            "would come out differently",
        ),
    ],
)
def test_a_size_with_no_safe_place_is_not_guessed(assembly, params, said):
    got = bars(assembly, params)
    assert not got["ok"] and said in " ".join([got["error"], *got["problems"]])


def test_the_preview_keeps_a_ring_gear_that_is_held():
    part = 'partdown 3\npart "{}" {{\n  material "PLA"\n{}\n}}\n'
    at = "  frame {} = place(origin: [{} mm, 0, 0], z: [0, 0, 1], x: [1, 0, 0])"
    files = {
        "base.part.txt": part.format("Base", at.format("axis", 0)),
        "ring.part.txt": part.format("Ring", at.format("seat", 0)),
        "sun.part.txt": part.format("Sun", at.format("axis", 0)),
        "planet.part.txt": part.format("Planet", at.format("axis", 0)),
        "carrier.part.txt": part.format(
            "Carrier", f"{at.format('axis', 0)}\n{at.format('pin', 22.5)}"
        ),
        "main.asm.txt": """partdown 3
assembly "Planets" {
  use base = part("base.part")
  use ring = part("ring.part")
  use sun = part("sun.part")
  use carrier = part("carrier.part")
  use planet = part("planet.part")
  joint held = fixed(base.axis, ring.seat, same_way: true)
  joint in = revolute(base.axis, sun.axis, same_way: true)
  joint out = revolute(base.axis, carrier.axis, same_way: true)
  joint pin = revolute(carrier.pin, planet.axis, same_way: true)
}
""",
    }
    gear = '[gear.{}]\njoint_a = "{}"\njoint_b = "pin"\nteeth_a = {}\nteeth_b = 15\n'
    gear += 'module = "1 mm"\npressure_angle = "20 deg"\n'
    setup = '[drive]\njoint = "in"\nspeed = "60 rpm"\n'
    setup += gear.format("inner", "in", 30) + gear.format("outer", "held", 60) + "internal = true\n"
    moved = ask(
        "move",
        {
            "files": files,
            "loadcase": tomllib.loads(setup),
            "drive": {"joint": "in", "speed": "60 rpm"},
        },
    )
    joints = moved["motion"]["joints"]
    rate = {name: joints[name]["rate"][0] for name in ("in", "out", "pin")}
    assert rate["out"] == pytest.approx(rate["in"] / 3, rel=1e-4)
    assert rate["pin"] == pytest.approx(-4 * rate["out"], rel=1e-4)  # as the carrier sees it


def test_copies_share_the_size_a_setup_refers_to():
    from beachmark3d.loadcase import _Reader
    from beachmark3d.model import Body, Mechanism, Origin, Value
    from beachmark3d.units import LENGTH

    wide = Value(0.004, "mm", Origin.DESIGN, "")
    mech = Mechanism("m")
    for i in range(3):
        mech.bodies[f"planet[{i}]"] = Body(f"planet[{i}]", params={"face": wide})
    reader = _Reader(mech)
    assert reader.value("=planet.face", "x", LENGTH) is wide and not reader.errors


def test_a_weight_is_not_used_once_the_part_has_changed(design, tmp_path, capsys):
    weighed = {"volume_mm3": 4000.5, "com": [7.25, 0.0, 0.0],
               "inertia_mm5": [1e5, 0, 0, 0, 4e5, 0, 0, 0, 4e5]}  # fmt: skip
    text = saved(design, measured={"ram": weighed}, files=design["files"])
    assert "shape" in tomllib.loads(text)["measured"]["ram"]
    shutil.copytree(FOLDER, tmp_path / "design")
    setup = tmp_path / "design" / "Press setup.toml"
    setup.write_text(text, encoding="utf-8")
    command = ["run", str(tmp_path / "design" / "main.asm.txt"), str(setup)]
    command += ["--samples", "100", "--steps", "24"]
    assert main(command) == 0
    assert "was not used" not in capsys.readouterr().out
    part = tmp_path / "design" / "ram.part.txt"
    source = part.read_text(encoding="utf-8")
    part.write_text(source.replace("partdown", "// a remark\n\npartdown", 1), encoding="utf-8")
    assert main(command) == 0
    assert "was not used" not in capsys.readouterr().out
    part.write_text(re.sub(r"(param width\b[^=]*=\s*)\d+", r"\g<1>18", source), encoding="utf-8")
    assert part.read_text(encoding="utf-8") != source
    assert main(command) == 0
    assert "saved weight of ram was not used" in " ".join(capsys.readouterr().out.split())


LID = FOLDER.parent / "hinged_lid"
STAYS = "the design gives lid a mass of 116 g, which stays although its {} changed"
# What a lid drawn twice as thick could measure, as the app sends it.
MEASURED = {
    "volume_mm3": 200000,
    "com": [0, 60, 0],
    "inertia_mm5": [3e8, 0, 0, 0, 7e8, 0, 0, 0, 9e8],
}


def lid(tmp_path, *tables) -> dict:
    folder = tmp_path / "lid"
    if not folder.exists():
        shutil.copytree(LID, folder)
    text = (LID / "loadcase.toml").read_text(encoding="utf-8")
    for old, new in tables:
        assert old in text
        text = text.replace(old, new)
    (folder / "loadcase.toml").write_text(text, encoding="utf-8")
    ctx, ranking = analyse(folder / "main.asm.txt", folder / "loadcase.toml", samples=20)
    return report.to_dict(ctx, ranking)


def test_a_mass_written_in_the_design_is_said_to_stay_when_its_part_changes(tmp_path):
    assert not any("which stays" in n for n in lid(tmp_path)["loads"]["notes"])
    thicker = lid(tmp_path, ("[part.lid]", '[size.lid]\nthick = "8 mm"\n\n[part.lid]'))
    assert any(STAYS.format("size") in n for n in thicker["loads"]["notes"])
    other = lid(tmp_path, ("[part.lid]", '[part.lid]\nmaterial = "PETG"'))
    assert any(STAYS.format("material") in n for n in other["loads"]["notes"])


def test_the_drawn_shape_can_be_weighed_instead_of_the_design_mass(tmp_path):
    weighed = '[part.lid]\nmass = "shape"'
    measured = "".join(f"{k} = {v}\n" for k, v in MEASURED.items())
    changed = (
        "[part.lid]",
        f'[measured.lid]\n{measured}\n[size.lid]\nthick = "8 mm"\n\n{weighed}',
    )
    d = lid(tmp_path, changed)
    assert not any("which stays" in n for n in d["loads"]["notes"])
    (mass,) = [i for i in d["inputs"] if i["key"] == "lid.mass"]
    assert mass["value"] == pytest.approx(248, rel=0.01)  # 200 cm3 of PLA


def test_a_shape_that_nobody_weighed_does_not_become_a_part_without_weight(tmp_path):
    with pytest.raises(InputError, match="nothing here has weighed the drawn shape"):
        lid(tmp_path, ("[part.lid]", '[part.lid]\nmass = "shape"'))


def test_the_app_is_told_which_parts_were_resized():
    files, main_file = service.folder_files(LID / "main.asm.txt")
    for params, resized in (({}, False), ({"lid": {"thick": "8 mm"}}, True)):
        got = ask("open", {"files": files, "main": main_file, "params": params})
        (body,) = [b for b in got["design"]["bodies"] if b["name"] == "lid"]
        assert (body["mass_g"], body["resized"]) == (pytest.approx(116), resized)
