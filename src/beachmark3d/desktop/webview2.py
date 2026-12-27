"""Microsoft's WebView2 runtime, called directly. Method numbers follow the order in
WebView2.h, counted from the three of IUnknown."""

from __future__ import annotations

import ctypes
from ctypes import byref, c_double, c_int, c_uint32, c_void_p, wintypes
from pathlib import Path

from .win32 import HRESULT, Handler, check, com, query, release, text

_CONTROLLER2 = "c979903e-d4ca-4228-92eb-47ee3fa96eab"
_WEBVIEW4 = "20d02d59-6df2-42dc-bd06-f98a694b1302"
# (interface, method that sets it, value)
_SETTINGS = [
    (None, 10, False),  # status bar
    (None, 12, False),  # developer tools, F12
    (None, 14, False),  # context menu
    (None, 18, False),  # zoom with Ctrl and the wheel or keys
    ("fdb5ab74-af33-4854-84f0-0a631deb5eba", 24, False),  # reload, find, print and the like
    ("cb56846c-4168-4d53-b04f-03b6d6796ff2", 26, False),  # password saving
    ("cb56846c-4168-4d53-b04f-03b6d6796ff2", 28, False),  # form filling
    ("183e7052-1d03-43a0-ab99-98e043b66b39", 30, False),  # pinch zoom
    ("11cb3acd-9bc8-43b8-83bf-f40753714f87", 32, False),  # swipe to go back
]
_EVENT = (c_void_p, c_void_p)  # sender, arguments
_DONE = (HRESULT, c_void_p)  # outcome, what was made
_E_FAIL = -2147467259
_DOWNLOADS, _FILES = 7, 8  # kinds of permission that saving uses
_ALLOW, _DENY = 1, 2


class Color(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ubyte) for name in "argb"]


class WebView:
    """One browser inside the window `hwnd`. Everything must happen on its thread."""

    def __init__(self, dll: Path, folder: Path, hwnd: int, background: int, ready, failed):
        self.hwnd, self.ready, self.failed = hwnd, ready, failed
        self.environment = self.controller = self.view = self.settings = None
        self.background = background  # 0xRRGGBB
        self._environment_done = Handler(self._with_environment, *_DONE)
        self._controller_done = Handler(self._with_controller, *_DONE)
        library = ctypes.WinDLL(str(dll))
        start = library.CreateWebViewEnvironmentWithOptionsInternal
        start.restype = HRESULT
        start.argtypes = (wintypes.BOOL, c_int, wintypes.LPCWSTR, c_void_p, c_void_p)
        check(start(True, 0, str(folder), None, self._environment_done.pointer))

    def _with_environment(self, outcome: int, environment: int) -> None:
        try:
            self._make_controller(outcome, environment)
        except (OSError, AttributeError):  # printed by nobody: there is no console
            self.failed(_E_FAIL)

    def _with_controller(self, outcome: int, controller: int) -> None:
        try:
            self._make_view(outcome, controller)
        except (OSError, AttributeError):
            self.failed(_E_FAIL)

    def _make_controller(self, outcome: int, environment: int) -> None:
        if outcome < 0 or not self.hwnd:
            self.failed(outcome)
            return
        self.environment = environment
        com(environment, 1)  # AddRef
        com(environment, 3, self.hwnd, self._controller_done.pointer, types=(c_void_p, c_void_p))

    def _make_view(self, outcome: int, controller: int) -> None:
        if outcome < 0 or not controller or not self.hwnd:
            self.failed(outcome)
            return
        self.controller = controller
        com(controller, 1)
        view = c_void_p()
        com(controller, 25, byref(view), types=(c_void_p,))
        self.view = view.value
        settings = c_void_p()
        com(self.view, 3, byref(settings), types=(c_void_p,))
        self.settings = settings.value
        for interface, method, value in _SETTINGS:
            target = query(self.settings, interface) if interface else self.settings
            if target:  # an older runtime lacks the newest ones
                com(target, method, value, types=(wintypes.BOOL,))
                if interface:
                    release(target)
        self.paint(self.background)
        self.ready()

    def paint(self, colour: int) -> None:
        """The colour shown while there is no page to show."""
        target = self.controller and query(self.controller, _CONTROLLER2)
        if target:
            value = Color(255, colour >> 16 & 255, colour >> 8 & 255, colour & 255)
            com(target, 27, value, types=(Color,))
            release(target)

    def on(self, event: int, function) -> None:
        """Subscribe to the event whose add_ method has number `event`."""
        token = ctypes.c_int64()
        handler = Handler(function, *_EVENT)
        com(self.view, event, handler.pointer, byref(token), types=(c_void_p, c_void_p))

    def on_navigation_starting(self, allow) -> None:
        def starting(_sender, args):
            by_user = wintypes.BOOL()
            com(args, 4, byref(by_user), types=(c_void_p,))
            if not allow(text(args, 3), bool(by_user.value)):
                com(args, 8, True, types=(wintypes.BOOL,))

        self.on(7, starting)

    def on_navigation_completed(self, function) -> None:
        def completed(_sender, args):
            good = wintypes.BOOL()
            com(args, 3, byref(good), types=(c_void_p,))
            function(bool(good.value))

        self.on(15, completed)

    def on_process_failed(self, function) -> None:
        def gone(_sender, args):
            kind = c_int()
            com(args, 3, byref(kind), types=(c_void_p,))
            function(kind.value)

        self.on(25, gone)

    def refuse_permissions(self) -> None:
        """No camera, microphone, place, notices or clipboard, and no question about them."""

        def asked(_sender, args):
            kind = c_int()
            com(args, 4, byref(kind), types=(c_void_p,))
            state = _ALLOW if kind.value in (_DOWNLOADS, _FILES) else _DENY
            com(args, 7, state, types=(c_int,))

        self.on(23, asked)

    def on_message(self, function) -> None:
        self.on(34, lambda _sender, args: function(text(args, 5)))

    def on_new_window(self, function) -> None:
        def wanted(_sender, args):
            com(args, 6, True, types=(wintypes.BOOL,))  # handled: no window of the runtime's
            by_user = wintypes.BOOL()
            com(args, 8, byref(by_user), types=(c_void_p,))
            function(text(args, 3), bool(by_user.value))

        self.on(44, wanted)

    def on_title(self, function) -> None:
        self.on(46, lambda _sender, _args: function(text(self.view, 48)))

    def on_download(self, function) -> bool:
        """`function(suggested path, finish)` picks where a download goes: finish(None)
        gives it up. It may answer later. False if the runtime is too old to ask."""
        newer = query(self.view, _WEBVIEW4)
        if not newer:
            return False

        def starting(_sender, args):
            com(args, 9, True, types=(wintypes.BOOL,))  # no list of downloads of the runtime's
            deferral = c_void_p()
            com(args, 10, byref(deferral), types=(c_void_p,))
            com(args, 1)

            def finish(path: str | None) -> None:
                if path is None:
                    com(args, 5, True, types=(wintypes.BOOL,))
                else:
                    com(args, 7, path, types=(wintypes.LPCWSTR,))
                com(deferral.value, 3)
                release(deferral.value)
                release(args)

            function(text(args, 6), finish)

        token = ctypes.c_int64()
        handler = Handler(starting, *_EVENT)
        com(newer, 75, handler.pointer, byref(token), types=(c_void_p, c_void_p))
        release(newer)
        return True

    def before_each_page(self, script: str) -> None:
        done = Handler(lambda _outcome, _id: None, HRESULT, c_void_p)
        com(self.view, 27, script, done.pointer, types=(wintypes.LPCWSTR, c_void_p))

    def go(self, address: str) -> None:
        com(self.view, 5, address, types=(wintypes.LPCWSTR,))

    def evaluate(self, script: str, function) -> None:
        """Run `script` in the page and give its value, as JSON text, to `function`."""

        def done(outcome, value):
            function(ctypes.wstring_at(value) if outcome >= 0 and value else None)

        handler = Handler(done, HRESULT, c_void_p)
        com(self.view, 29, script, handler.pointer, types=(wintypes.LPCWSTR, c_void_p))

    def bounds(self, width: int, height: int) -> None:
        if self.controller:
            com(self.controller, 6, wintypes.RECT(0, 0, width, height), types=(wintypes.RECT,))

    def show(self, visible: bool) -> None:
        if self.controller:
            com(self.controller, 4, visible, types=(wintypes.BOOL,))

    def focus(self) -> None:
        if self.controller:
            com(self.controller, 12, 0, types=(c_int,))

    def moved(self) -> None:
        if self.controller:
            com(self.controller, 23)

    def zoom(self) -> float:
        factor = c_double()
        com(self.controller, 7, byref(factor), types=(c_void_p,))
        return factor.value

    def browser_process(self) -> int:
        number = c_uint32()
        com(self.view, 37, byref(number), types=(c_void_p,))
        return number.value

    def close(self) -> None:
        self.hwnd = None
        if self.controller:
            com(self.controller, 24)
        for pointer in (self.settings, self.view, self.controller, self.environment):
            release(pointer)
        self.environment = self.controller = self.view = self.settings = None
