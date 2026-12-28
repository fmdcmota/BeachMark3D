"""An error inside is written down, and the answer carries what can be copied."""

from beachmark3d import crash
from beachmark3d.web import server, service


def test_a_crash_is_written_and_said(tmp_path, monkeypatch):
    def broken(payload):
        raise ZeroDivisionError("on purpose")

    monkeypatch.setattr(crash, "folder", tmp_path)
    monkeypatch.setitem(service._ACTIONS, "broken", broken)
    answer = service.handle("broken", {})
    assert answer["error"] == "Something went wrong inside BeachMark3D. Your setup is kept."
    lines = answer["crash"]["lines"]
    assert lines[-1] == "ZeroDivisionError: on purpose"
    assert set(answer["crash"]) == {"version", "system", "lines"}
    assert not any(str(tmp_path.home()) in line for line in lines)
    written = (tmp_path / "errors.txt").read_text(encoding="utf-8")
    assert "pressed: broken" in written and "on purpose" in written


def test_only_the_last_200_kb_are_kept(tmp_path):
    for n in range(100):
        crash.note([f"entry {n} " + "x" * 5000], into=tmp_path)
    data = (tmp_path / "errors.txt").read_bytes()
    assert len(data) <= crash.MOST
    assert b"entry 99 " in data and b"entry 0 " not in data


def test_an_error_of_the_page_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(crash, "folder", tmp_path)
    said = server._fault({"lines": ["TypeError: no"], "pressed": ["run"]})
    assert said["version"] and said["system"]
    assert "pressed: run\nTypeError: no" in (tmp_path / "errors.txt").read_text(encoding="utf-8")
