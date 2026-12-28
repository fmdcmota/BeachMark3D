"""The program's window on Windows: a Win32 window filled with a WebView2."""

from __future__ import annotations

import collections
import ctypes
import json
import os
import signal
import threading
import webbrowser
from ctypes import WINFUNCTYPE, byref, c_int, c_void_p, sizeof, wintypes
from pathlib import Path
from urllib.parse import urlsplit

from . import Unavailable, choose, icon, state
from .webview2 import WebView
from .win32 import declare, kernel32, message, ole32, user32

APP_ID = "BeachMark3D.App"
# The header and the page of each theme, until the page says what its colours are.
_COLOURS = {
    "light": {"head": "#f1f1ee", "text": "#191a1b", "back": "#cfd0ce"},
    "dark": {"head": "#1c1e20", "text": "#ecebe7", "back": "#0f1011"},
}
# Hands the page the key to the server, tells the window which theme the page is in,
# and gives the page Ctrl+O, which a browser would keep for itself.
_SCRIPT = """(() => {
  if (window !== window.top) return;
  window.beachmarkKey = %s;
  const key = "beachmark-theme";
  const tell = () => {
    const root = document.documentElement, style = getComputedStyle(root);
    const colour = (name) => style.getPropertyValue(name).trim();
    window.chrome.webview.postMessage(JSON.stringify({
      theme: root.dataset.theme, chosen: localStorage.getItem(key) ?? "system",
      head: colour("--panel"), text: colour("--text"), back: colour("--bg") }));
  };
  addEventListener("load", () => {
    tell();
    const root = document.documentElement;
    new MutationObserver(tell).observe(root, { attributeFilter: ["data-theme"] });
  });
  addEventListener("keydown", (e) => {
    if (!e.ctrlKey || e.shiftKey || e.altKey || e.key.toLowerCase() !== "o") return;
    e.preventDefault();
    document.querySelector("[data-do=open]")?.click();
  });
})();"""

WM_DESTROY, WM_SIZE, WM_SETFOCUS, WM_CLOSE = 0x0002, 0x0005, 0x0007, 0x0010
WM_MOVE, WM_ENDSESSION, WM_GETMINMAXINFO, WM_SETICON = 0x0003, 0x0016, 0x0024, 0x0080
WM_TIMER, WM_DPICHANGED, WM_POSTED = 0x0113, 0x02E0, 0x8001
WNDPROC = WINFUNCTYPE(
    wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("proc", WNDPROC),
        ("extra", c_int),
        ("more", c_int),
        ("instance", wintypes.HINSTANCE),
        ("icon", wintypes.HICON),
        ("cursor", wintypes.HANDLE),
        ("brush", wintypes.HBRUSH),
        ("menu", wintypes.LPCWSTR),
        ("name", wintypes.LPCWSTR),
    ]


class PLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("show", wintypes.UINT),
        ("minimised", wintypes.POINT),
        ("maximised", wintypes.POINT),
        ("normal", wintypes.RECT),
    ]


class FLASH(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("flags", wintypes.DWORD),
        ("count", wintypes.UINT),
        ("timeout", wintypes.DWORD),
    ]


class MONITOR(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("whole", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


class SAVEAS(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("owner", wintypes.HWND),
        ("instance", c_void_p),
        ("filter", wintypes.LPCWSTR),
        ("custom", c_void_p),
        ("custom_size", wintypes.DWORD),
        ("index", wintypes.DWORD),
        ("file", c_void_p),
        ("file_size", wintypes.DWORD),
        ("title_out", c_void_p),
        ("title_size", wintypes.DWORD),
        ("folder", wintypes.LPCWSTR),
        ("title", wintypes.LPCWSTR),
        ("flags", wintypes.DWORD),
        ("name_at", wintypes.WORD),
        ("end_at", wintypes.WORD),
        ("extension", wintypes.LPCWSTR),
        ("data", wintypes.LPARAM),
        ("hook", c_void_p),
        ("template", wintypes.LPCWSTR),
        ("reserved", c_void_p),
        ("more", wintypes.DWORD),
        ("flags_more", wintypes.DWORD),
    ]


gdi32 = ctypes.WinDLL("gdi32")
dwm = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")
comdlg32 = ctypes.WinDLL("comdlg32")
H, U, B = wintypes.HWND, wintypes.UINT, wintypes.BOOL
declare(user32, "DefWindowProcW", wintypes.LPARAM, H, U, wintypes.WPARAM, wintypes.LPARAM)
declare(user32, "RegisterClassW", wintypes.ATOM, c_void_p)
declare(
    user32,
    "CreateWindowExW",
    H,
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    c_int,
    c_int,
    c_int,
    c_int,
    H,
    c_void_p,
    c_void_p,
    c_void_p,
)
declare(user32, "PostMessageW", B, H, U, wintypes.WPARAM, wintypes.LPARAM)
declare(user32, "SendMessageW", wintypes.LPARAM, H, U, wintypes.WPARAM, c_void_p)
declare(user32, "GetMessageW", B, c_void_p, H, U, U)
declare(user32, "TranslateMessage", B, c_void_p)
declare(user32, "DispatchMessageW", wintypes.LPARAM, c_void_p)
declare(user32, "ShowWindow", B, H, c_int)
declare(user32, "IsIconic", B, H)
declare(user32, "GetForegroundWindow", H)
declare(user32, "FlashWindowEx", B, c_void_p)
declare(user32, "SetForegroundWindow", B, H)
declare(user32, "DestroyWindow", B, H)
declare(user32, "SetWindowTextW", B, H, wintypes.LPCWSTR)
declare(user32, "SetWindowPos", B, H, H, c_int, c_int, c_int, c_int, U)
declare(user32, "GetClientRect", B, H, c_void_p)
declare(user32, "GetWindowRect", B, H, c_void_p)
declare(user32, "GetWindowPlacement", B, H, c_void_p)
declare(user32, "SetWindowPlacement", B, H, c_void_p)
declare(user32, "InvalidateRect", B, H, c_void_p, B)
# 32-bit Windows has no SetClassLongPtrW.
_set_class = "SetClassLongPtrW" if sizeof(c_void_p) == 8 else "SetClassLongW"
declare(user32, _set_class, c_void_p, H, c_int, c_void_p)
declare(user32, "GetFocus", H)
declare(user32, "SetTimer", c_void_p, H, c_void_p, U, c_void_p)
declare(user32, "KillTimer", B, H, c_void_p)
declare(user32, "GetDpiForWindow", U, H)
declare(user32, "GetDpiForSystem", U)
declare(user32, "GetSystemMetricsForDpi", c_int, c_int, U)
declare(user32, "LoadImageW", wintypes.HANDLE, c_void_p, wintypes.LPCWSTR, U, c_int, c_int, U)
declare(user32, "LoadCursorW", wintypes.HANDLE, c_void_p, c_void_p)
declare(user32, "EnumDisplayMonitors", B, c_void_p, c_void_p, c_void_p, wintypes.LPARAM)
declare(user32, "GetMonitorInfoW", B, c_void_p, c_void_p)
if hasattr(user32, "SetProcessDpiAwarenessContext"):  # Windows 10 1703
    declare(user32, "SetProcessDpiAwarenessContext", B, c_void_p)
declare(user32, "MonitorFromWindow", c_void_p, H, wintypes.DWORD)
declare(kernel32, "GetModuleHandleW", c_void_p, wintypes.LPCWSTR)
declare(gdi32, "CreateSolidBrush", wintypes.HBRUSH, wintypes.DWORD)
declare(gdi32, "DeleteObject", B, c_void_p)
declare(dwm, "DwmSetWindowAttribute", c_int, H, wintypes.DWORD, c_void_p, wintypes.DWORD)
declare(shell32, "SetCurrentProcessExplicitAppUserModelID", c_int, wintypes.LPCWSTR)
declare(comdlg32, "GetSaveFileNameW", B, c_void_p)


def _colorref(colour: str) -> int:
    """#rrggbb as Windows writes it, 0x00bbggrr."""
    return int(colour[5:7] + colour[3:5] + colour[1:3], 16)


def _system_theme() -> str:
    import winreg

    try:
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return "light" if winreg.QueryValueEx(opened, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"


def _screens() -> list[state.Rect]:
    """The work areas, the main screen's first."""
    found: list[tuple[bool, state.Rect]] = []

    def add(monitor, _dc, _rect, _data):
        info = MONITOR(size=sizeof(MONITOR))
        user32.GetMonitorInfoW(monitor, byref(info))
        work = info.work
        found.append((not info.flags & 1, (work.left, work.top, work.right, work.bottom)))
        return 1

    each = WINFUNCTYPE(B, c_void_p, c_void_p, c_void_p, wintypes.LPARAM)(add)
    user32.EnumDisplayMonitors(None, None, each, 0)
    return [rect for _, rect in sorted(found)] or [(0, 0, 1280, 720)]


def _monitor(hwnd: int) -> tuple[state.Rect, state.Rect]:
    """The whole area and the work area of the screen the window is on."""
    info = MONITOR(size=sizeof(MONITOR))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), byref(info))
    whole, work = info.whole, info.work
    return (
        (whole.left, whole.top, whole.right, whole.bottom),
        (work.left, work.top, work.right, work.bottom),
    )


def confirm(text: str, owner: int) -> bool:
    return user32.MessageBoxW(owner, text, "BeachMark3D", 0x04 | 0x30 | 0x100) == 6  # No first


def ask_save(owner: int, suggested: str) -> str | None:
    """The ordinary "Save as" box of Windows."""
    name = ctypes.create_unicode_buffer(Path(suggested).name, 32768)
    kind = Path(suggested).suffix.lstrip(".")
    kinds = f"{kind.upper()} file\0*.{kind}\0All files\0*.*\0" if kind else "All files\0*.*\0"
    box = SAVEAS(
        size=sizeof(SAVEAS),
        owner=owner,
        filter=kinds,
        extension=kind or None,
        file=ctypes.addressof(name),
        file_size=len(name),
        flags=0x00080000 | 0x00000002 | 0x00000008,
    )  # explorer, ask before replacing
    return name.value if comdlg32.GetSaveFileNameW(byref(box)) else None


class Window:
    def __init__(
        self,
        address: str,
        data: Path,
        failed: list[str] | None = None,
        key: str = "",
        server=None,
    ):
        self.address, self.data, self.key = address, data, key
        self.server = server
        self.server_failed = failed if failed is not None else []
        # Off the screen and without the focus, for tests on a computer that is in use.
        self.background = bool(os.environ.get("BEACHMARK3D_BACKGROUND"))
        self.saved = state.load(data)
        chosen = self.saved.get("chosen")
        theme = chosen if chosen in _COLOURS else _system_theme()
        self.theme, self.colours = theme, dict(_COLOURS[theme])
        self.hwnd = None
        self.web: WebView | None = None
        self.unavailable: str | None = None
        self.loaded = False
        self._asking = False  # whether closing waits for the page or the user
        self.gone = False  # whether there is no page left to ask
        self._posted: collections.deque = collections.deque()
        self._brush = None

    # ------------------------------------------------------------ running

    def run(self) -> None:
        """Show the window and return once it is closed."""
        dll = choose.find_webview2()
        if dll is None:
            raise Unavailable("WebView2 is not installed.")
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(c_void_p(-4))  # sharp on each screen
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        ole32.CoInitializeEx(None, 2)  # one thread for the window and everything in it
        self._create()
        interrupted = None
        if threading.current_thread() is threading.main_thread():
            interrupted = signal.signal(signal.SIGINT, lambda *_: self.post(self.close))
        try:
            folder = self.data / "WebView2"
            self.web = WebView(dll, folder, self.hwnd, self._rgb(), self._ready, self._failed)
            user32.SetTimer(self.hwnd, 1, 250, None)  # Python sees Ctrl+C between messages
            user32.SetTimer(self.hwnd, 2, 60000, None)  # a runtime that never answers
            self._loop()
        except OSError as error:
            self.unavailable = str(error)
            self.close()
            self._loop()
        finally:
            if self.hwnd:  # something failed half way
                self._destroy()
            if interrupted is not None:
                signal.signal(signal.SIGINT, interrupted)
        if self.unavailable:
            raise Unavailable(f"WebView2 does not start ({self.unavailable}).")

    def _loop(self) -> None:
        msg = wintypes.MSG()
        while self.hwnd and user32.GetMessageW(byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))

    def post(self, function) -> None:
        """Run `function` on the window's thread. May be called from any thread."""
        self._posted.append(function)
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_POSTED, 0, 0)

    def _create(self) -> None:
        instance = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._message)
        self._brush = gdi32.CreateSolidBrush(_colorref(self.colours["back"]))
        name = f"BeachMark3D.{os.getpid()}.{id(self)}"
        kind = WNDCLASS(
            proc=self._proc,
            instance=instance,
            brush=self._brush,
            name=name,
            cursor=user32.LoadCursorW(None, c_void_p(32512)),
        )
        if not user32.RegisterClassW(byref(kind)):
            raise Unavailable("Windows does not make a window.")
        screens = _screens()
        scale = user32.GetDpiForSystem() / 96
        left, top, right, bottom = state.place(self.saved, screens, scale)
        if self.background:
            width, height = right - left, bottom - top
            left, top = -32000, 0
            right, bottom = left + width, top + height
        never = 0x08000000 if self.background else 0  # cannot be given the focus at all
        # Overlapped window, and children are not painted over.
        self.hwnd = user32.CreateWindowExW(
            never,
            name,
            "BeachMark3D",
            0x00CF0000 | 0x02000000,
            left,
            top,
            right - left,
            bottom - top,
            None,
            None,
            instance,
            None,
        )
        if not self.hwnd:
            raise Unavailable("Windows does not make a window.")
        self._icons()
        self._title_bar()
        maximised = bool(self.saved.get("maximised"))
        if self.background:
            user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        else:
            user32.ShowWindow(self.hwnd, 3 if maximised else 1)

    def _icons(self) -> None:
        try:
            file = str(icon.write(self.data))
        except OSError:
            return
        dpi = user32.GetDpiForWindow(self.hwnd)
        for which, metric in ((0, 49), (1, 11)):  # small for the title bar, big for the taskbar
            side = user32.GetSystemMetricsForDpi(metric, dpi)
            picture = user32.LoadImageW(None, file, 1, side, side, 0x10)
            if picture:
                user32.SendMessageW(self.hwnd, WM_SETICON, which, picture)

    def _title_bar(self) -> None:
        for attribute, value in (
            (20, int(self.theme == "dark")),  # dark buttons and frame
            (35, _colorref(self.colours["head"])),  # Windows 11: the bar in the header's colour
            (36, _colorref(self.colours["text"])),
        ):
            given = wintypes.DWORD(value)
            dwm.DwmSetWindowAttribute(self.hwnd, attribute, byref(given), 4)

    def _rgb(self) -> int:
        return int(self.colours["back"][1:], 16)

    # ------------------------------------------------------------ the page

    def _ready(self) -> None:
        web = self.web
        web.on_navigation_starting(self._allow)
        web.on_navigation_completed(self._arrived)
        web.on_new_window(self._outside)
        web.on_title(lambda title: user32.SetWindowTextW(self.hwnd, title or "BeachMark3D"))
        web.on_message(self._told)
        web.on_process_failed(self._process_failed)
        web.on_download(self._download)
        web.refuse_permissions()
        web.before_each_page(_SCRIPT % json.dumps(self.key))
        self._fit()
        web.go(self.address)
        user32.KillTimer(self.hwnd, 2)

    def _failed(self, outcome: int) -> None:
        if self.hwnd:
            self.unavailable = f"error 0x{outcome & 0xFFFFFFFF:08X}"
            self.close()

    def _ours(self, address: str) -> bool:
        ours, asked = urlsplit(self.address), urlsplit(address.removeprefix("blob:"))
        return (asked.scheme, asked.netloc) == (ours.scheme, ours.netloc)

    def _allow(self, address: str, by_user: bool) -> bool:
        if self._ours(address):
            return True
        self._outside(address, by_user)
        return False

    def _outside(self, address: str, by_user: bool) -> None:
        """A link that leaves the app opens in the user's browser, if they clicked it."""
        if by_user and urlsplit(address).scheme in ("http", "https", "mailto"):
            webbrowser.open(address)

    def _arrived(self, good: bool) -> None:
        if self.loaded:
            return  # a navigation that was refused ends here too
        self.loaded = True
        if not good:
            self.die("The app's page could not be loaded.")
            return
        if self.server is not None:  # from now on a second start can hand over to this window
            self.server.forward = lambda design: self.post(lambda: self.come_forward(design))
        if user32.GetFocus() == self.hwnd:
            self.web.focus()

    def flash(self) -> None:
        """A test is done: flash the button in the taskbar once, if the window is not in front."""
        if self.hwnd and user32.GetForegroundWindow() != self.hwnd:
            taskbar_only = 0x2  # FLASHW_TRAY
            user32.FlashWindowEx(byref(FLASH(sizeof(FLASH), self.hwnd, taskbar_only, 1, 0)))

    def come_forward(self, design: bool) -> None:
        """A second start: show this window, and let the page open the design it brought."""
        if not self.hwnd or not self.web:
            return
        if not self.background:
            if user32.IsIconic(self.hwnd):
                user32.ShowWindow(self.hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(self.hwnd)
            self.web.focus()
        if design:
            self.web.evaluate("void globalThis.beachmarkOpenGiven?.()", lambda _: None)

    def _told(self, said: str) -> None:
        try:
            told = json.loads(said)
            if told == {"done": True}:
                self.flash()
                return
            colours = {name: told[name] for name in ("head", "text", "back")}
            theme, chosen = told["theme"], told["chosen"]
            if theme not in _COLOURS or not all(
                len(c) == 7 and c[0] == "#" and int(c[1:], 16) >= 0 for c in colours.values()
            ):
                return
        except (ValueError, KeyError, TypeError):
            return
        self.theme, self.colours = theme, colours
        self.saved["chosen"] = chosen
        self._title_bar()
        old, self._brush = self._brush, gdi32.CreateSolidBrush(_colorref(colours["back"]))
        getattr(user32, _set_class)(self.hwnd, -10, self._brush)
        gdi32.DeleteObject(old)
        user32.InvalidateRect(self.hwnd, None, True)
        self.web.paint(self._rgb())

    def _download(self, suggested: str, finish) -> None:
        # Later, because a box with its own messages must not open inside this call.
        self.post(lambda: finish(ask_save(self.hwnd, suggested)))

    def _process_failed(self, kind: int) -> None:
        if kind in (0, 1):  # the browser or the page is gone; other processes come back
            self.post(lambda: self.die("The part that draws the app has stopped."))

    def die(self, why: str) -> None:
        self.gone = True
        if self.hwnd:
            message(f"{why}\n\nStart BeachMark3D again.", error=True, owner=self.hwnd)
            self.close()

    # ------------------------------------------------------------ the window

    def _ask_to_close(self) -> None:
        """Close, but ask first if the page holds a setup that was not saved."""
        if self._asking:
            return
        self._asking = True

        def answered(value: str | None) -> None:
            if value == "true":
                self.post(self._confirm_close)
            else:
                self.post(self._destroy)

        user32.SetTimer(self.hwnd, 3, 10000, None)  # a page that does not answer
        self.web.evaluate("globalThis.beachmarkUnsaved?.() === true", answered)

    def _confirm_close(self) -> None:
        user32.KillTimer(self.hwnd, 3)
        if confirm("The setup has changes that are not saved. Close anyway?", self.hwnd):
            self._destroy()
        self._asking = False

    def _destroy(self) -> None:
        if not self.hwnd:
            return
        if self.web:
            self.web.close()
            self.web = None
        user32.DestroyWindow(self.hwnd)

    def close(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def _remember(self) -> None:
        where = PLACEMENT(length=sizeof(PLACEMENT))
        if not self.loaded or not user32.GetWindowPlacement(self.hwnd, byref(where)):
            return
        r = where.normal
        if where.show == 1:  # as on screen, also when snapped to a side
            r = wintypes.RECT()
            user32.GetWindowRect(self.hwnd, byref(r))
        else:  # counted from the work area, which a taskbar at the top or left moves
            screen, work = _monitor(self.hwnd)
            x, y = work[0] - screen[0], work[1] - screen[1]
            r = wintypes.RECT(r.left + x, r.top + y, r.right + x, r.bottom + y)
        if not self.background:
            self.saved["rect"] = [r.left, r.top, r.right, r.bottom]
        else:  # keep the size, not the place off the screen
            self.saved["rect"] = [0, 0, r.right - r.left, r.bottom - r.top]
        # Minimised from maximised comes back maximised.
        self.saved["maximised"] = where.show == 3 or (where.show == 2 and bool(where.flags & 2))
        state.save(self.data, self.saved)

    def _fit(self) -> None:
        rect = wintypes.RECT()
        if self.web and user32.GetClientRect(self.hwnd, byref(rect)):
            self.web.bounds(rect.right, rect.bottom)

    def _message(self, hwnd, msg, wparam, lparam):
        try:
            done = self._handle(hwnd, msg, wparam, lparam)
        except Exception:
            import traceback

            traceback.print_exc()
            done = None
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam) if done is None else done

    def _handle(self, hwnd, msg, wparam, lparam) -> int | None:
        """None leaves the message to Windows."""
        if msg == WM_POSTED or (msg == WM_TIMER and wparam == 1):
            while self._posted:
                self._posted.popleft()()
            if self.server_failed and self.loaded:
                why = self.server_failed.pop()
                self.die(f"The program behind the window has stopped.\n\n{why}")
        elif msg == WM_TIMER and wparam == 2:
            user32.KillTimer(hwnd, 2)
            self._failed(0x800705B4 - (1 << 32))  # timed out
        elif msg == WM_SIZE:
            if self.web and wparam != 1:  # not while minimised
                self._fit()
            if self.web and self.loaded:
                self.web.show(wparam != 1)  # no drawing while minimised
        elif msg == WM_MOVE and self.web:
            self.web.moved()
        elif msg == WM_SETFOCUS and self.web and self.loaded:
            self.web.focus()  # refused before there is a page
        elif msg == WM_TIMER and wparam == 3:
            user32.KillTimer(hwnd, 3)
            self._destroy()
        elif msg == WM_GETMINMAXINFO:
            scale = user32.GetDpiForWindow(hwnd) / 96
            points = (wintypes.POINT * 5).from_address(lparam)
            points[3].x, points[3].y = state.least(scale, _monitor(hwnd)[1])
        elif msg == WM_DPICHANGED:
            r = wintypes.RECT.from_address(lparam)
            user32.SetWindowPos(hwnd, None, r.left, r.top, r.right - r.left, r.bottom - r.top, 0x14)
            return 0
        elif msg == WM_ENDSESSION and wparam:
            self._remember()
        elif msg == WM_CLOSE:
            self._remember()
            if self.web and self.loaded and not self.server_failed and not self.gone:
                self._ask_to_close()
            else:
                self._destroy()
            return 0
        elif msg == WM_DESTROY:
            self.hwnd = None  # which ends the loop; no WM_QUIT is left for a later one
            return 0
        return None
