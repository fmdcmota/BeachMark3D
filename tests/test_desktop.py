"""The desktop program. Only the last test opens a window, off the screen."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import beachmark3d.desktop as desktop
import beachmark3d.web.server
from beachmark3d.cli import main
from beachmark3d.desktop import choose, icon, shortcut, state

SCREEN = [(0, 0, 1920, 1040)]


def runtime(tmp_path, arch):
    dll = tmp_path / "EBWebView" / arch / "EmbeddedBrowserWebView.dll"
    dll.parent.mkdir(parents=True, exist_ok=True)
    dll.write_bytes(b"")
    return dll


@pytest.mark.parametrize(
    ("built_for", "arch"), [("win-amd64", "x64"), ("win-arm64", "arm64"), ("win32", "x86")]
)
def test_the_runtime_is_the_one_made_for_this_python(tmp_path, built_for, arch):
    dll = runtime(tmp_path, arch)
    assert choose.find_webview2(lambda hive, key: str(tmp_path), built_for) == dll


def test_the_runtime_may_be_installed_for_one_user_only(tmp_path):
    dll = runtime(tmp_path, "x64")
    read = lambda hive, key: str(tmp_path) if hive == "HKCU" else None  # noqa: E731
    assert choose.find_webview2(read, "win-amd64") == dll
    assert choose.find_webview2(lambda hive, key: None, "win-amd64") is None
    assert choose.find_webview2(read, "win-arm64") is None  # registered, but not there


@pytest.mark.parametrize(
    ("on", "webview2", "env", "expected"),
    [
        ("windows", True, {}, ["webview2", "browser", "tab"]),
        ("windows", False, {}, ["browser", "tab"]),
        ("wsl", False, {"DISPLAY": ":0"}, ["windows-edge", "tab"]),
        ("linux", False, {"DISPLAY": ":0"}, ["gtk", "browser", "tab"]),
        ("linux", False, {"WAYLAND_DISPLAY": "wayland-0"}, ["gtk", "browser", "tab"]),
        ("linux", False, {}, ["tab"]),
        ("other", False, {}, ["tab"]),
    ],
)
def test_the_ways_of_showing_the_app(on, webview2, env, expected):
    assert choose.ways(on, webview2, env) == expected


def test_finding_a_browser(tmp_path):
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    env = {"ProgramFiles": str(tmp_path)}
    assert choose.find_browser("windows", env) is None
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"")
    if sys.platform == "win32":
        assert choose.find_browser("windows", env) == str(edge)
    there = tmp_path / "Program Files" / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    there.parent.mkdir(parents=True)
    there.write_bytes(b"")
    assert choose.find_browser("wsl", {}, mounted=str(tmp_path)) == str(there)
    which = {"google-chrome": "/usr/bin/google-chrome"}.get
    assert choose.find_browser("linux", {}, which) == "/usr/bin/google-chrome"
    assert choose.find_browser("linux", {}, lambda name: None) is None


def test_a_browser_window_has_no_tabs_and_its_own_profile():
    command = choose.browser_command("msedge", "http://127.0.0.1:1/", "profile")
    assert command[:3] == ["msedge", "--app=http://127.0.0.1:1/", "--user-data-dir=profile"]


def test_two_copies_use_two_profiles(tmp_path):
    with choose._slot(tmp_path) as one, choose._slot(tmp_path) as two:
        assert one != two
    with choose._slot(tmp_path) as again:
        assert again == one


def test_the_next_way_is_taken_when_one_does_not_work(monkeypatch, capsys):
    tried = []

    def app_window(way, address, why):
        tried.append((way, why))
        raise desktop.Unavailable("No browser.")

    monkeypatch.setattr(choose, "ways", lambda on, webview2: ["browser", "tab"])
    monkeypatch.setattr(desktop, "_app_window", app_window)
    monkeypatch.setattr(desktop, "_tab", lambda address, why: tried.append(("tab", why)))
    desktop._show("http://127.0.0.1:1/", [])
    assert tried == [("browser", "WebView2 is not installed."), ("tab", "No browser.")]


@pytest.mark.parametrize(
    ("argv", "opened"),
    [
        (["ui"], ("window", None, 0)),
        (["app", "x.asm.txt", "--port", "5"], ("window", "x.asm.txt", 5)),
        (["ui", "--browser"], ("serve", True)),
        (["app", "--no-browser"], ("serve", False)),
    ],
)
def test_what_the_ui_command_opens(monkeypatch, argv, opened):
    seen = []
    monkeypatch.setattr(desktop, "open_app", lambda d, p: seen.append(("window", d, p)))
    monkeypatch.setattr(
        beachmark3d.web.server,
        "serve",
        lambda port, open_browser, design: seen.append(("serve", open_browser)),
    )
    assert main(argv) == 0 and seen == [opened]


def test_the_program_reports_a_missing_design(tmp_path, capsys):
    assert desktop.main([str(tmp_path / "none.asm.txt")]) == 2
    assert "none.asm.txt" in capsys.readouterr().err


def test_the_window_is_remembered(tmp_path):
    assert state.load(tmp_path) == {}
    state.save(tmp_path, {"rect": [1, 2, 3, 4], "maximised": True})
    assert state.load(tmp_path) == {"rect": [1, 2, 3, 4], "maximised": True}
    (tmp_path / "window.json").write_text("[not", encoding="utf-8")
    assert state.load(tmp_path) == {}
    assert state.data_folder({"BEACHMARK3D_HOME": str(tmp_path)}) == tmp_path


def test_where_the_window_goes():
    assert state.place({}, SCREEN, 1.0) == (280, 90, 1640, 950)
    assert state.place({}, SCREEN, 1.5) == (0, 0, 1920, 1040)  # no larger than the screen
    kept = [100, 50, 1100, 700]
    assert state.place({"rect": kept}, SCREEN, 1.0) == tuple(kept)
    # The screen it was on is gone, or the file is nonsense.
    for saved in ([3000, 50, 4000, 700], [100, -500, 1100, 100], [1, 2], "x", [1.5, 2, 3, 4]):
        assert state.place({"rect": saved}, SCREEN, 1.0) == state.place({}, SCREEN, 1.0)


def test_the_icon_holds_every_size():
    data = icon.ico()
    assert data[:6] == bytes([0, 0, 1, 0, len(icon.SIZES), 0])
    assert len(data) < 40_000
    pixels = icon.draw(32)
    assert pixels[0, 0, 3] == 0 and pixels[16, 16, 3] == 255


def test_menu_entry_text():
    text = shortcut.desktop_entry(["/opt/my apps/Beach$Mark"], Path("/x/icon.png"))
    assert 'Exec="/opt/my apps/Beach\\\\$Mark" %f\n' in text
    assert "Terminal=false\n" in text and "Icon=" in text


@pytest.mark.parametrize("on", ["windows", "linux"])
def test_shortcuts_are_made_and_removed(tmp_path, monkeypatch, on):
    if on == "windows" and sys.platform != "win32":
        pytest.skip("a .lnk is written by Windows")
    monkeypatch.setenv("BEACHMARK3D_HOME", str(tmp_path / "data"))
    where = {"menu": tmp_path / "menu", "desktop": tmp_path / "desktop"}
    made = shortcut.install(on, where)
    assert [f.parent.name for f in made] == ["menu"] and made[0].stat().st_size > 0
    made = shortcut.install(on, where, desktop=True)
    assert all(f.is_file() for f in made) and len(made) == 2
    assert shortcut.remove(on, where) == made and not any(f.exists() for f in made)
    assert shortcut.remove(on, where) == []


def test_the_shortcut_command(monkeypatch, capsys):
    monkeypatch.setattr(shortcut, "install", lambda desktop: [Path(f"made-{desktop}")])
    monkeypatch.setattr(shortcut, "remove", lambda: [])
    assert main(["shortcut", "--desktop"]) == 0 and "made-True" in capsys.readouterr().out
    assert main(["shortcut", "--remove"]) == 0
    assert "no shortcut" in capsys.readouterr().out


# Run apart from the tests, because a window changes how its whole process draws.
_SMOKE = """
import sys, threading, time
from beachmark3d.desktop import Unavailable, state
from beachmark3d.desktop.window import Window
from beachmark3d.web.server import make_server

server = make_server()
threading.Thread(target=server.serve_forever, daemon=True).start()
window = Window(f"http://127.0.0.1:{server.server_address[1]}/", state.data_folder())
seen = []

def look():
    end = time.time() + 120
    while time.time() < end and not window.loaded:
        time.sleep(0.05)
    time.sleep(0.5)
    script = "document.querySelector('.head') !== null"
    window.post(lambda: window.web.evaluate(script, seen.append))
    while time.time() < end and not seen:
        time.sleep(0.05)
    window.post(window.close)

threading.Thread(target=look, daemon=True).start()
try:
    window.run()
except Unavailable as reason:
    print(reason)
    sys.exit(3)
assert seen == ["true"], seen
"""


@pytest.mark.skipif(
    sys.platform != "win32" or choose.find_webview2() is None, reason="needs Windows and WebView2"
)
def test_a_window_opens_and_closes(tmp_path):
    root = Path(desktop.__file__).parents[2]
    env = {
        **os.environ,
        "BEACHMARK3D_BACKGROUND": "1",
        "BEACHMARK3D_HOME": str(tmp_path),
        "PYTHONPATH": str(root),
    }
    done = subprocess.run(
        [sys.executable, "-c", _SMOKE], env=env, capture_output=True, text=True, timeout=180
    )
    if done.returncode == 3:
        pytest.skip(done.stdout.strip())
    assert done.returncode == 0, done.stderr
    assert "rect" in state.load(tmp_path)
