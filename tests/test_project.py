"""The project file: all of it comes back, and a file from somebody else does no harm."""

import base64
import io
import json
import zipfile

import pytest

from beachmark3d import project
from beachmark3d.web import server, service

FILES = {"main.asm.txt": "assembly", "parts/arm.part.txt": "part"}


def sample():
    page = (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><style>td{x:0}</style></head>'
        '<body><h1>A &amp; B</h1><!--picture--><table><tr><td colspan="2">&lt;3</td></tr></table>'
        "</body></html>"
    )
    return {
        "name": "press",
        "main": "main.asm.txt",
        "loadcase": {"duty": {"life": "100 h"}},
        "views": [{"name": "front"}],
        "tests": [{"n": 1, "result": {"report": {"x": 1.5}, "html": page}}],
        "meshes": {"arm": {"data": base64.b64encode(bytes(36)).decode(), "key": "k"}},
    }


def test_what_is_saved_comes_back():
    held, files = project.unpack(project.pack(sample(), FILES), service._safe)
    assert files == FILES
    assert held["loadcase"] == {"duty": {"life": "100 h"}}
    assert held["views"] == [{"name": "front"}]
    assert held["meshes"] == sample()["meshes"]
    page = held["tests"][0]["result"]["html"]
    assert page == sample()["tests"][0]["result"]["html"]


def test_only_the_last_ten_tests_are_kept():
    given = sample()
    given["tests"] = [{"n": n, "result": {}} for n in range(14)]
    held, _ = project.unpack(project.pack(given, FILES), service._safe)
    assert [t["n"] for t in held["tests"]] == list(range(4, 14))


def test_a_report_from_a_file_runs_and_fetches_nothing():
    bad = (
        '<body onload="x()"><script>alert(1)</script><a href="http://x">go</a>'
        '<img src="http://x/a.png" onerror="y()"><iframe src="x"></iframe>'
        '<div style="background:url(http://x)">t</div><style>@import "http://x";</style>'
        '<meta http-equiv="refresh" content="0;url=http://x"><!--x--!><script>z()</script>-->'
        "<svg><foreignObject><math><style><img src=x onerror=q()></style></math></svg></body>"
    )
    page = project.clean_report(bad)
    for word in ("script", "onload", "onerror", "http", "iframe", "alert", "z()", "http-equiv"):
        assert word not in page, word


@pytest.mark.parametrize(
    "bad",
    [
        '<svg><style>@&#105;mport "https://e.example/a.css";</style></svg>',
        '<svg><rect fill="url(https://e.example/a.svg#p)"/></svg>',
        "<p style=\"background:image-set('https://e.example/a.png' 1x)\">x</p>",
        '<style>p{background:image-set("https:e.example/a.png" 1x)}</style>',
    ],
)
def test_no_spelling_of_an_address_gets_through(bad):
    assert "e.example" not in project.clean_report(bad)


def test_the_report_s_own_style_is_kept():
    from beachmark3d.report import _CSS

    assert _CSS in project.clean_report(f"<style>{_CSS}</style>")


def zipped(entries):
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in entries.items():
            archive.writestr(name, text)
    return held.getvalue()


HEAD = json.dumps({"format": 1})


@pytest.mark.parametrize(
    "data, said",
    [
        (b"not a zip", "not a project file"),
        (zipped({"a.txt": "x"}), "cannot be read"),
        (zipped({"project.json": '{"format": 9}', "files/a": "x"}), "newer"),
        (zipped({"project.json": HEAD}), "no design"),
        (zipped({"project.json": "[" * 100_000, "files/a": "x"}), "cannot be read"),
    ],
)
def test_a_file_that_is_not_right_is_refused_in_words(data, said):
    with pytest.raises(project.ProjectError, match=said):
        project.unpack(data, service._safe)


def test_no_name_leaves_the_design():
    for name in ("files/../x.part.txt", "files//etc/passwd", "files/c:/x"):
        data = zipped({"project.json": HEAD, name: "x"})
        answer = service.handle("project_open", {"data": base64.b64encode(data).decode()})
        assert not answer["ok"] and "cannot be used" in answer["error"]


def test_a_zip_that_unpacks_to_too_much_is_refused(monkeypatch):
    monkeypatch.setattr(project, "MOST_OPEN", 1000)
    data = zipped({"project.json": HEAD, "files/a": "x" * 5000})
    with pytest.raises(project.ProjectError, match="too much"):
        project.unpack(data, service._safe)


def test_a_project_named_on_the_command_line_is_handed_to_the_app(tmp_path):
    path = tmp_path / "press.beach"
    path.write_bytes(project.pack(sample(), FILES))
    with server.make_server(0, path) as made:
        given = made.start["given"]
        assert given["name"] == "press.beach"
        assert base64.b64decode(given["data"]) == path.read_bytes()


def test_each_window_keeps_its_own_copy_of_unsaved_work(tmp_path):
    def ask(window, **what):
        return project.recovery(tmp_path, {"id": window, **what})

    one, two, later = "windowone1", "windowtwo2", "windowlater"
    data = base64.b64encode(b"abc").decode()
    assert ask(two, find=True) == {"kept": False}
    assert ask(one, data=data, name="press", at=5) == {"kept": True}
    # Neither its own nor that of a window that is still open is offered.
    assert ask(one, find=True) == {"kept": False}
    assert ask(two, find=True) == {"kept": False}
    ask(two, data=data, name="other", at=6)
    ask(two, clear=True)
    assert ask(one, alive=True) == {"kept": True}
    # Once the window is gone its copy is offered, and stays until it is thrown away.
    ask(one, gone=True)
    for window in (two, later):
        found = ask(window, find=True)
        assert (found["name"], found["at"], found["data"], found["id"]) == ("press", 5, data, one)
    project.recovery(tmp_path, {"id": one, "clear": True})
    assert ask(later, find=True) == {"kept": False}
    assert ask(one, alive=True) == {"kept": False}
    assert project.recovery(tmp_path, {"id": "../elsewhere", "data": data}) == {"kept": False}
    assert project.recovery(tmp_path, {"data": data}) == {"kept": False}
