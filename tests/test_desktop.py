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


def test_the_next_way_is_taken_when_one_does_not_work(monkeypatch, tmp_path):
    tried = []

    def app_window(way, address, why, data):
        tried.append((way, why))
        raise desktop.Unavailable("No browser.")

    monkeypatch.setattr(choose, "ways", lambda on, webview2: ["browser", "tab"])
    monkeypatch.setattr(desktop, "_app_window", app_window)
    monkeypatch.setattr(desktop, "_tab", lambda address, why, shown: tried.append(("tab", why)))
    desktop._show("http://127.0.0.1:1/", [], tmp_path)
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
        lambda port, open_browser, design, settings: seen.append(("serve", open_browser)),
    )
    assert main(argv) == 0 and seen == [opened]


def test_the_program_reports_a_missing_design(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BEACHMARK3D_HOME", str(tmp_path / "home"))  # not the user's own folder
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


@pytest.mark.parametrize("error", [AttributeError("no such function"), OSError("no such file")])
def test_a_missing_function_or_file_leads_to_the_next_way(monkeypatch, tmp_path, error):
    tried = []

    def app_window(way, address, why, data):
        raise error

    monkeypatch.setattr(choose, "ways", lambda on, webview2: ["browser", "tab"])
    monkeypatch.setattr(desktop, "_app_window", app_window)
    monkeypatch.setattr(desktop, "_tab", lambda address, why, shown: tried.append(why))
    desktop._show("http://127.0.0.1:1/", [], tmp_path)
    assert str(error) in tried[0]


def test_a_browser_that_ends_at_once_is_said_to_have_failed(tmp_path):
    # Python does not know the options of a browser and ends with an error.
    failure = choose.run_browser(sys.executable, "http://127.0.0.1:1/", tmp_path, least=60)
    assert failure.startswith("ended at once with code 2")
    assert choose.run_browser(sys.executable, "http://127.0.0.1:1/", tmp_path, least=0) is None


def test_wsl_reads_the_windows_folder_as_utf16(monkeypatch):
    def run(command, **options):
        assert "/u" in command
        out = "C:\\Users\\Jo\u00e3o\\AppData\\Local\r\n".encode("utf-16-le")
        return subprocess.CompletedProcess(command, 0, out)

    monkeypatch.setattr(subprocess, "run", run)
    assert choose._windows_data() == "C:\\Users\\Jo\u00e3o\\AppData\\Local\\BeachMark3D"

    def fail(command, **options):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(OSError):
        choose._windows_data()


def test_a_folder_that_cannot_be_made_is_replaced(tmp_path):
    (tmp_path / "file").write_text("")
    folder, temporary = state.usable_folder({"BEACHMARK3D_HOME": str(tmp_path / "file" / "below")})
    assert temporary and folder.is_dir()
    folder.rmdir()
    assert state.usable_folder({"BEACHMARK3D_HOME": str(tmp_path)}) == (tmp_path, False)


@pytest.mark.parametrize("chosen", ["[]", "{}", '"pink"', "3"])
def test_a_damaged_theme_is_ignored(tmp_path, chosen):
    (tmp_path / "window.json").write_text(f'{{"chosen": {chosen}, "maximised": true}}')
    assert state.load(tmp_path) == {"maximised": True}


def test_the_window_fits_the_screen_it_is_on():
    large = [100, 100, 3500, 1900]
    assert state.place({"rect": large}, SCREEN, 1.0) == (-10, -10, 1930, 1050)
    assert state.place({"rect": [1500, 600, 2500, 1300]}, SCREEN, 1.0) == (930, 350, 1930, 1050)
    assert state.least(1.0, SCREEN[0]) == (960, 620)
    assert state.least(1.75, SCREEN[0]) == (1680, 1040)


@pytest.mark.parametrize("arrives", [True, False])
def test_a_link_kept_private_is_copied_out_or_reported(tmp_path, monkeypatch, arrives):
    from beachmark3d.desktop import outside

    link = tmp_path / "menu" / "BeachMark3D.lnk"
    hidden = tmp_path / "package" / "BeachMark3D.lnk"
    for file in (link, hidden):
        file.parent.mkdir()
    hidden.write_text("link")
    real = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda p: str(hidden) if Path(p) == link else real(p))
    monkeypatch.setattr(outside, "private", lambda file: not link.is_file())
    copy = lambda source, target: target.write_bytes(source.read_bytes())  # noqa: E731
    monkeypatch.setattr(outside, "copy", copy if arrives else lambda source, target: None)
    assert shortcut._brought_out(link) is arrives
    assert link.is_file() is arrives and not hidden.exists()


# Run apart from the tests, because a window changes how its whole process draws.
_SMOKE = """
import sys, threading, time
from beachmark3d.desktop import Unavailable, state
from beachmark3d.desktop.window import Window
from beachmark3d.web.server import make_server

server = make_server()
threading.Thread(target=server.serve_forever, daemon=True).start()
address = f"http://127.0.0.1:{server.server_address[1]}/"
window = Window(address, state.data_folder(), key=server.key)
seen = []

def look():
    end = time.time() + 120
    while time.time() < end and not window.loaded:
        time.sleep(0.05)
    # The samples are only there if the page was let in.
    script = "document.querySelectorAll('.sample').length > 0"
    while time.time() < end and "true" not in seen:
        window.post(lambda: window.web.evaluate(script, seen.append))
        time.sleep(0.2)
    window.post(window.close)

threading.Thread(target=look, daemon=True).start()
try:
    window.run()
except Unavailable as reason:
    print(reason)
    sys.exit(3)
assert "true" in seen, seen[-3:]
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


def test_the_address_is_the_same_next_time(tmp_path):
    with desktop._serve_from(0, None, tmp_path) as first:
        port = first.server_address[1]
        with desktop._serve_from(0, None, tmp_path) as second:  # while the first is open
            assert second.server_address[1] != port
    with desktop._serve_from(0, None, tmp_path) as again:
        assert again.server_address[1] == port


@pytest.mark.parametrize("saved", ["8080", True, -1, 80, 70000])
def test_a_damaged_port_is_ignored(tmp_path, saved):
    state.save(tmp_path, {"port": saved})
    with desktop._serve_from(0, None, tmp_path) as server:
        assert server.server_address[1] != saved


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_done_test_flashes_the_taskbar_only_behind(tmp_path, monkeypatch):
    from beachmark3d.desktop import window

    flashed = []
    front = [1]
    monkeypatch.setattr(window.user32, "GetForegroundWindow", lambda: front[0])
    monkeypatch.setattr(window.user32, "FlashWindowEx", flashed.append)
    shown = window.Window("http://127.0.0.1:1/", tmp_path)
    shown.hwnd = 1
    shown._told('{"done": true}')
    assert flashed == []
    front[0] = 2
    shown._told('{"done": true}')
    assert len(flashed) == 1
