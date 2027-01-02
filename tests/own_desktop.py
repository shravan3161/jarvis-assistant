"""A desktop of Windows that the owner never sees, and starting a program on it.

What is open there can't be in their taskbar or in Alt+Tab. That matters for Edge, also without a window: it tells the Explorer of Windows about each of its
tabs, and when it is ended, the Explorer goes on showing them, blank, although no process and no window is left."""
from __future__ import annotations

import _winapi
import ctypes
import os
import subprocess
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

_user = ctypes.WinDLL("user32", use_last_error=True)


class StartupInfo(ctypes.Structure):
    """Popen has one too, but in Python it leaves out the desktop."""
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                *[(name, wintypes.DWORD) for name in ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars", "dwFillAttribute", "dwFlags")],
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                *[(name, wintypes.HANDLE) for name in ("hStdInput", "hStdOutput", "hStdError")]]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


class Started:
    """A process on a desktop of its own, with those parts of a Popen that the tests need."""

    def __init__(self, info: ProcessInfo) -> None:
        self.pid, self._handle = info.dwProcessId, info.hProcess

    def poll(self) -> int | None:
        return None if _winapi.WaitForSingleObject(self._handle, 0) else _winapi.GetExitCodeProcess(self._handle)

    def wait(self, timeout: float) -> int:
        if _winapi.WaitForSingleObject(self._handle, int(timeout * 1000)):
            raise subprocess.TimeoutExpired("jarvis", timeout)
        return _winapi.GetExitCodeProcess(self._handle)


class Desktop:
    """A desktop of Windows that nobody sees. A window there is really shown, unlike one with JARVIS_HIDDEN, and doesn't disturb the owner."""

    def __init__(self) -> None:
        self.name = f"jarvis-test-{os.getpid()}"
        _user.CreateDesktopW.restype = wintypes.HANDLE
        self._handle = wintypes.HANDLE(_user.CreateDesktopW(self.name, None, None, 0, 0x10000000, None))
        assert self._handle, ctypes.WinError(ctypes.get_last_error())

    def start(self, command: list[str], folder: str, env: dict[str, str]) -> Started:
        kernel, startup, info = ctypes.WinDLL("kernel32", use_last_error=True), StartupInfo(lpDesktop=self.name), ProcessInfo()
        startup.cb = ctypes.sizeof(startup)
        block = ctypes.create_unicode_buffer("".join(f"{name}={value}\0" for name, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0")
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        assert kernel.CreateProcessW(None, line, None, None, False, 0x400, block, folder, ctypes.byref(startup), ctypes.byref(info)), ctypes.WinError(ctypes.get_last_error())
        _winapi.CloseHandle(info.hThread)
        return Started(info)

    def do(self, work: Callable[[], Any]) -> Any:
        """Does something in a thread of this desktop, because windows can be found and sent messages only from their own."""
        answers: list[Any] = []

        def run() -> None:
            assert _user.SetThreadDesktop(self._handle), ctypes.WinError(ctypes.get_last_error())
            answers.append(work())

        thread = threading.Thread(target=run)
        thread.start()
        thread.join()
        return answers[0]

    def close(self) -> None:
        _user.CloseDesktop(self._handle)
