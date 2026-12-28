"""A file that the program is started with, as by a double click on it."""

import base64

import pytest

from beachmark3d.api import InputError
from beachmark3d.web import opening
from beachmark3d.web.server import make_server


@pytest.mark.parametrize("name", ["gear box.step", "A.STP", "work.beach"])
def test_a_whole_file_goes_to_the_page_as_it_is(tmp_path, name):
    data = bytes(range(256))
    (tmp_path / name).write_bytes(data)
    (tmp_path / "other.part.txt").write_text("not asked for")
    with make_server(design=tmp_path / name) as server:
        assert server.start["files"] == {} and server.start["main"] is None
        assert server.start["given"]["name"] == name
        assert base64.b64decode(server.start["given"]["data"]) == data


def test_a_file_that_is_missing_or_too_large_is_refused(tmp_path, monkeypatch):
    with pytest.raises(InputError, match="cannot read none.step"):
        opening.start(tmp_path / "none.step")
    (tmp_path / "big.step").write_bytes(b"x" * 100)
    monkeypatch.setattr(opening, "MOST", 10)
    with pytest.raises(InputError, match="too large"):
        opening.start(tmp_path / "big.step")


def test_a_design_of_text_files_is_still_read_as_a_folder(tmp_path):
    (tmp_path / "main.asm.txt").write_text("x")
    (tmp_path / "a.part.txt").write_text("y")
    started = opening.start(tmp_path / "main.asm.txt")
    assert started["main"] == "main.asm.txt" and set(started["files"]) == {
        "main.asm.txt",
        "a.part.txt",
    }


@pytest.mark.parametrize("name", ["arm.mates.json", "arm.STEP.mates.json"])
def test_the_mates_beside_a_step_file_go_with_it(tmp_path, name):
    (tmp_path / "arm.STEP").write_text("x")
    assert "mates" not in opening.start(tmp_path / "arm.STEP")
    (tmp_path / name).write_text("{}")
    assert opening.start(tmp_path / "arm.STEP")["mates"]["name"] == name
