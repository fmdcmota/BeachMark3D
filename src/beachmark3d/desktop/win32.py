"""The parts of Win32 and COM that the window and the shortcuts need."""

from __future__ import annotations

import ctypes
import uuid
from ctypes import WINFUNCTYPE, byref, c_long, c_ulong, c_void_p, wintypes
from pathlib import Path

HRESULT = c_long  # not ctypes.HRESULT, which raises before the caller can look

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")


def declare(library, name: str, result, *arguments) -> None:
    """Without these ctypes cuts handles down to 32 bits."""
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments


declare(
    user32,
    "MessageBoxW",
    ctypes.c_int,
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.UINT,
)
declare(ole32, "CoInitializeEx", HRESULT, c_void_p, wintypes.DWORD)
declare(ole32, "CoCreateInstance", HRESULT, c_void_p, c_void_p, wintypes.DWORD, c_void_p, c_void_p)
declare(ole32, "CoTaskMemFree", None, c_void_p)


def message(text: str, *, error: bool = False, owner: int | None = None) -> None:
    user32.MessageBoxW(owner, text, "BeachMark3D", 0x10 if error else 0x40)


class GUID(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]

    def __init__(self, text: str):
        super().__init__()
        self.bytes[:] = uuid.UUID(text).bytes_le


def check(result: int) -> None:
    if result < 0:
        raise OSError(f"Windows refused with 0x{result & 0xFFFFFFFF:08X}")


def com(pointer: int, index: int, *arguments, types: tuple = ()):
    """Call method number `index` of the COM object at `pointer`."""
    table = c_void_p.from_address(pointer).value
    address = c_void_p.from_address(table + index * ctypes.sizeof(c_void_p)).value
    check(WINFUNCTYPE(HRESULT, c_void_p, *types)(address)(pointer, *arguments))


def release(pointer: int | None) -> None:
    if pointer:
        table = c_void_p.from_address(pointer).value
        address = c_void_p.from_address(table + 2 * ctypes.sizeof(c_void_p)).value
        WINFUNCTYPE(c_ulong, c_void_p)(address)(pointer)


def query(pointer: int, iid: str) -> int | None:
    """Another interface of the same object, or None if this version has none."""
    other = c_void_p()
    try:
        com(pointer, 0, byref(GUID(iid)), byref(other), types=(c_void_p, c_void_p))
    except OSError:
        return None
    return other.value


def create(clsid: str, iid: str) -> int:
    made = c_void_p()
    check(ole32.CoCreateInstance(byref(GUID(clsid)), None, 1, byref(GUID(iid)), byref(made)))
    return made.value


def text(pointer: int, index: int) -> str:
    """A string that a COM method hands over, freed as COM asks."""
    given = c_void_p()
    com(pointer, index, byref(given), types=(c_void_p,))
    try:
        return ctypes.wstring_at(given.value) if given.value else ""
    finally:
        ole32.CoTaskMemFree(given)


# Kept for as long as the program runs, because COM may let go of an object after its
# window is gone, and a collected one would take the program down with it.
_alive: list = []

_UNKNOWN = uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le
_AGILE = uuid.UUID("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90").bytes_le


class Handler:
    """A COM object with one method, Invoke, which calls `function`. This is the shape of
    every event handler and completion handler of WebView2."""

    def __init__(self, function, *types):
        def invoke(_self, *arguments):
            try:
                function(*arguments)
            except Exception:
                import traceback

                traceback.print_exc()
                return -2147467259  # E_FAIL
            return 0

        def ask(_self, iid, out):
            wanted = ctypes.string_at(iid, 16)
            # Each handler has its own id, so everything is answered except the system's own
            # interfaces, which promise methods that are not here.
            ours = wanted == _UNKNOWN or (wanted[8:] != _UNKNOWN[8:] and wanted != _AGILE)
            c_void_p.from_address(out).value = self.pointer if ours else None
            return 0 if ours else -2147467262  # E_NOINTERFACE

        methods = [
            WINFUNCTYPE(HRESULT, c_void_p, c_void_p, c_void_p)(ask),
            WINFUNCTYPE(c_ulong, c_void_p)(lambda _self: 2),
            WINFUNCTYPE(c_ulong, c_void_p)(lambda _self: 1),
            WINFUNCTYPE(HRESULT, c_void_p, *types)(invoke),
        ]
        table = (c_void_p * 4)(*[ctypes.cast(m, c_void_p) for m in methods])
        itself = c_void_p(ctypes.addressof(table))
        self.pointer = ctypes.addressof(itself)
        _alive.append((methods, table, itself, self))


def known_folder(folder: str) -> Path:
    shell32 = ctypes.WinDLL("shell32")
    declare(shell32, "SHGetKnownFolderPath", HRESULT, c_void_p, wintypes.DWORD, c_void_p, c_void_p)
    found = c_void_p()
    try:
        check(shell32.SHGetKnownFolderPath(byref(GUID(folder)), 0, None, byref(found)))
        return Path(ctypes.wstring_at(found.value))
    finally:
        ole32.CoTaskMemFree(found)


class _Key(ctypes.Structure):
    _fields_ = [("set", GUID), ("number", wintypes.DWORD)]


class _Value(ctypes.Structure):  # PROPVARIANT holding a string
    _fields_ = [
        ("type", wintypes.WORD),
        ("reserved", wintypes.WORD * 3),
        ("text", wintypes.LPCWSTR),
        ("more", c_void_p),
    ]


def set_string_property(pointer: int, group: str, number: int, value: str) -> None:
    store = query(pointer, "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")  # IPropertyStore
    key, held = _Key(GUID(group), number), _Value(type=31, text=value)
    com(store, 6, byref(key), byref(held), types=(c_void_p, c_void_p))
    com(store, 7)
    release(store)
