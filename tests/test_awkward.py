"""Small designs and requests that could stall the app, reach outside it or mislead."""

import base64
import io
import json
import time
import zipfile
from types import SimpleNamespace

import pytest

from beachmark3d import partup
from beachmark3d.model import Body
from beachmark3d.partdown.tokens import tokens
from beachmark3d.web import server, service

PEG = """partdown 3
part "Peg" {
  material "PLA"
  sketch s on xy { outline = circle(d: 9) }
  body = extrude(s, 5)
  frame f = place(origin: [0, 0, 0])
}
"""


def asm(*lines: str) -> str:
    return "\n".join(['partdown 3\nassembly "T" {', *lines, "}\n"])


def part(*lines: str) -> str:
    return "\n".join(['partdown 3\npart "P" {', *lines, "}\n"])


ONE = asm('use b = part("b.part")')


def open_(files: dict, **more) -> dict:
    return service.handle("open", {"files": files, **more})


def quickly(files: dict, seconds: float = 5, **more) -> dict:
    start = time.process_time()  # so that a busy computer does not fail the test
    got = open_(files, **more)
    assert time.process_time() - start < seconds
    return got


def bodies(files: dict) -> dict:
    got = open_(files)
    assert got["ok"], got
    return {b["name"]: b for b in got["design"]["bodies"]}


@pytest.fixture(scope="module")
def sample() -> dict:
    found = service.handle("samples", {})["samples"]
    return next(s for s in found if s["id"] == "slider_crank")


@pytest.mark.parametrize(
    ("files", "names"),
    [
        (
            {"m.asm": asm(*(f'use a{i} = assembly("m.asm")' for i in range(4)))},
            "m.asm -> m.asm",
        ),
        (
            {"m.asm": asm('use a = assembly("n.asm")'), "n.asm": asm('use b = assembly("m.asm")')},
            "m.asm -> n.asm -> m.asm",
        ),
        (
            {"m.asm": ONE, "b.part": part(*(f'use a{i} = part("b.part")' for i in range(4)))},
            "b.part -> b.part",
        ),
        (
            {
                "m.asm": ONE,
                "b.part": part('use c = part("c.part")'),
                "c.part": part('use b = part("b.part")'),
            },
            "b.part -> c.part -> b.part",
        ),
        (
            {"m.asm": ONE, "b.part": part(*(f'x{i} = import("b.part")' for i in range(30)))},
            "b.part -> b.part",
        ),
    ],
)
def test_a_file_that_uses_itself_is_refused(files, names):
    got = quickly(files, main="m.asm")
    assert not got["ok"] and "uses itself" in got["error"] and names in got["error"]


def test_too_many_parts_are_refused():
    files = {
        "m.asm": asm(*(f'use a{i} = assembly("n.asm")' for i in range(30))),
        "n.asm": asm(*(f'use b{i} = part("b.part")' for i in range(30))),
        "b.part": PEG,
    }
    got = quickly(files, 20)
    assert not got["ok"] and "more than 500 parts" in got["error"]


def test_files_cannot_multiply_each_other():
    files = {"m.asm": ONE, "p4.part": PEG}
    for name, inner in (("b", "p1"), ("p1", "p2"), ("p2", "p3"), ("p3", "p4")):
        files[f"{name}.part"] = part(*(f'x{i} = import("{inner}.part")' for i in range(40)))
    got = quickly(files, 30)
    assert not got["ok"] and "one inside another" in got["error"]


def test_an_unclosed_quote_is_read_in_good_time():
    start = time.perf_counter()
    found = tokens('"' + '\\"' * 50_000)
    assert len(found) == 100_001
    assert quickly({"m.asm": asm(' "' + '\\"' * 20_000)})["ok"]
    assert time.perf_counter() - start < 10
    # The rest of a line is still read as before, and a comment still ends it.
    assert [t[1] for t in tokens('a = "b\\" 2')] == ["a", "=", '"', "b", "\\", '"', "2"]


def test_brackets_nested_without_end_are_refused():
    got = open_({"m.asm": asm(f"param x = {'(' * 2000}1{')' * 2000}")})
    assert not got["ok"] and "m.asm:3: brackets more than 50 deep" in got["error"]


def test_hundreds_of_copies_find_their_joints_quickly():
    files = {"m.asm": asm('use b = part("b.part", copies: 400)', "joint j = revolute(world, b.f)")}
    got = quickly({**files, "b.part": PEG}, 20)
    assert got["ok"] and len(got["design"]["bodies"]) == 400


@pytest.mark.parametrize(
    "name",
    ["/out/x.part", "\\\\out\\\\x.part", "\\\\\\\\srv\\\\share\\\\x.part", "//srv/x.part",
     "C:/x.part", "C:x.part", "../x.part"],
)  # fmt: skip
def test_a_design_reads_nothing_outside_its_folder(name):
    files = {"m.asm": asm(f'use b = part("{name}")'), "b.part": part(f'x = import("{name}")')}
    got = open_(files)
    assert got["ok"]
    assert "outside the design folder" in got["design"]["gaps"][0]["reason"]
    files["m.asm"] = ONE
    (short,) = bodies(files)["b"]["shape_gaps"]
    assert "outside the design folder" in short["effect"]


def test_partup_is_given_only_files_of_the_design(tmp_path):
    design = tmp_path / "design"
    design.mkdir()
    (design / "a.part").write_text(PEG)
    (tmp_path / "secret.part").write_text(PEG)

    def found(source: str):
        return partup._part_file(Body("x", source=source), design)

    assert found("a.part") == design / "a.part"
    assert found(str(design / "a.part")) == design / "a.part"
    for source in (str(tmp_path / "secret.part"), "../secret.part", "\\\\srv\\share\\x.part"):
        assert found(source) is None


@pytest.mark.parametrize(
    ("line", "complete"),
    [
        ("body = fillet(body, r: 1)", True),
        ("body = shell(body, t: 1)", False),
        ("x = sculpt(body)", False),
    ],
)
def test_a_part_drawn_short_is_not_weighed_as_solid(line, complete):
    body = bodies({"m.asm": ONE, "b.part": PEG.replace("frame f", f"{line}\n  frame f")})["b"]
    assert body["shape_gaps"] and body["shape_complete"] is complete
    assert body["part"] == "b.part"


def test_a_part_without_a_mass_is_listed_as_missing(sample, monkeypatch):
    monkeypatch.setattr(partup.shutil, "which", lambda name: None)
    files = dict(sample["files"])
    files["crank.part.txt"] = files["crank.part.txt"].replace("mass ", "// mass ")
    got = service.handle("run", {"files": files, "loadcase": sample["loadcase"], "samples": 100})
    assert any("no mass for crank" in n for n in got["report"]["loads"]["notes"]), got


def test_an_unrelated_toml_is_not_a_load_case(sample):
    files = {k: v for k, v in sample["files"].items() if not k.endswith(".toml")}
    plain = open_(files)
    got = open_({**files, "pyproject.toml": '[project]\nname = "robot"\n'})
    assert got["asks"] == plain["asks"] and got["draft"] == plain["draft"] != {}


@pytest.mark.parametrize(
    ("written", "value", "unit", "new"),
    [
        ("9 g", 9, "g", "12 g"),
        ("70 GPa", 70000, "MPa", "2 GPa"),
        ("2 mm * 3 mm", 6, "mm^2", "8 mm^2"),
    ],
)
def test_a_parameter_is_shown_and_changed_in_its_own_unit(written, value, unit, new):
    files = {"m.asm": ONE, "b.part": part(f'param w = {written} "W"')}
    (shown,) = bodies(files)["b"]["params"]
    assert (shown["value"], shown["unit"]) == (pytest.approx(value), unit)
    got = open_(files, params={"b": {"w": new}})
    assert got["ok"], got


def test_a_material_from_the_load_case_brings_its_density(sample):
    files = dict(sample["files"])
    crank = files["crank.part.txt"].replace("mass ", "// mass ")
    files["crank.part.txt"] = crank.replace('"PLA"', '"PLA" (density: 1000 kg/m3)')
    masses = {"crank": {"volume_mm3": 1e4, "com": [0, 0, 0], "inertia_mm5": [1e5, 0, 0] * 3}}

    def mass(material: str) -> float:
        loadcase = json.loads(json.dumps(sample["loadcase"]))
        loadcase.setdefault("part", {}).setdefault("crank", {})["material"] = material
        run = {"files": files, "loadcase": loadcase, "samples": 100, "masses": masses}
        got = service.handle("run", run)
        return next(i["value"] for i in got["report"]["inputs"] if i["key"] == "crank.mass")

    assert mass("PLA") == pytest.approx(10)
    assert mass("mild steel") > 70


def test_a_part_that_shares_a_joints_name_keeps_its_failures(sample):
    files = dict(sample["files"])
    files["main.asm.txt"] = files["main.asm.txt"].replace("joint crank_pin", "joint rod")
    loadcase = json.loads(json.dumps(sample["loadcase"]))
    del loadcase["joint"]["crank_pin"]
    loadcase["part"]["rod"]["from"] = "rod"
    got = service.handle("run", {"files": files, "loadcase": loadcase, "samples": 100})
    assert got["ok"], got
    places = [v for k, v in got["places"].items() if k.startswith("rod.")]
    assert places and all(p["kind"] == "body" and p["name"] == "rod" for p in places)


@pytest.mark.parametrize(("port", "host", "ours"), [
    (80, "localhost", True), (80, "127.0.0.1:80", True), (80, "evil.test", False),
    (8000, "localhost", False),
])  # fmt: skip
def test_a_host_without_a_port_means_port_80(port, host, ours):
    handler = SimpleNamespace(server=SimpleNamespace(server_address=("127.0.0.1", port)))
    assert (host in server._Handler._hosts(handler)) is ours


def test_a_zip_may_hold_other_files_with_odd_names():
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for name in ("m.asm", "img/aux.png", "Screen 10:30.png", "../notes.md"):
            archive.writestr(name, "x")
    got = service.handle("unpack", {"data": base64.b64encode(held.getvalue()).decode()})
    assert got["ok"] and list(got["files"]) == ["m.asm"]


def test_pin_fixed_to_given_as_a_table_is_a_problem_to_report(sample):
    loadcase = json.loads(json.dumps(sample["loadcase"]))
    loadcase["joint"]["crank_pin"]["pin_fixed_to"] = {"part": "rod"}
    got = service.handle("run", {"files": sample["files"], "loadcase": loadcase, "samples": 100})
    assert not got["ok"] and any("pin_fixed_to" in p for p in got["problems"]), got


@pytest.mark.parametrize("name", ["COM¹.part", "lpt³.part", "CONIN$", "conout$.part", "CON .part"])
def test_device_names_are_not_file_names(name):
    got = open_({"m.asm": ONE, name: PEG})
    assert not got["ok"] and "cannot be used" in got["error"]
