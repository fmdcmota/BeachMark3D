"""Writes that must happen outside the package of a Python from the Microsoft Store.

What such a Python creates below AppData goes into a private folder of its package, which the
Start menu does not read. A process started to leave the package writes where it says."""

from __future__ import annotations

import ctypes
import os
from ctypes import byref, c_size_t, c_void_p, wintypes
from pathlib import Path


class _Startup(ctypes.Structure):  # STARTUPINFOEXW
    _fields_ = [
        ("size", wintypes.DWORD),
        ("strings", c_void_p * 3),
        ("numbers", wintypes.DWORD * 8),
        ("show", wintypes.WORD),
        ("reserved_size", wintypes.WORD),
        ("handles", c_void_p * 4),
        ("attributes", c_void_p),
    ]


class _Process(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE),
        ("thread", wintypes.HANDLE),
        ("process_id", wintypes.DWORD),
        ("thread_id", wintypes.DWORD),
    ]


def private(file: Path) -> bool:
    """Whether `file` is in a package's private folder instead of where its name says."""
    mark = "\\appdata\\local\\packages\\"
    return mark in os.path.realpath(file).lower() and mark not in str(file).lower()


def copy(source: Path, target: Path) -> None:
    folder = target.parent
    _run(f'if not exist "{folder}" mkdir "{folder}" & copy /y /b "{source}" "{target}"')


def delete(file: Path) -> None:
    _run(f'del /f /q "{file}"')


def _run(line: str) -> None:
    """Run a line of cmd.exe outside the package, and wait for it."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.UpdateProcThreadAttribute.argtypes = (
        c_void_p, wintypes.DWORD, c_size_t, c_void_p, c_size_t, c_void_p, c_void_p,
    )  # fmt: skip
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    size = c_size_t()
    kernel.InitializeProcThreadAttributeList(None, 1, 0, byref(size))
    attributes = ctypes.create_string_buffer(size.value)
    policy = wintypes.DWORD(1)  # the child and its children leave the package
    startup = _Startup(size=ctypes.sizeof(_Startup), attributes=ctypes.addressof(attributes))
    made = _Process()
    shell = os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe")
    command = ctypes.create_unicode_buffer(f'"{shell}" /d /s /c "{line}"')
    if not (
        kernel.InitializeProcThreadAttributeList(attributes, 1, 0, byref(size))
        # PROC_THREAD_ATTRIBUTE_DESKTOP_APP_POLICY
        and kernel.UpdateProcThreadAttribute(attributes, 0, 0x20012, byref(policy), 4, None, None)
        # EXTENDED_STARTUPINFO_PRESENT, CREATE_NO_WINDOW
        and kernel.CreateProcessW(
            None, command, None, None, False, 0x08080000, None, None, byref(startup), byref(made)
        )
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.WaitForSingleObject(made.process, 30000)
    kernel.CloseHandle(made.thread)
    kernel.CloseHandle(made.process)
