"""Starts an Edge that nobody is to see on a desktop of Windows of its own, and never one that the owner looks at.

Also without a window Edge tells the Explorer of Windows about its tabs. When it is ended, they can stay in Alt+Tab, blank,
although no process is left. On another desktop the Explorer doesn't hear of them.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes
from functools import cache
from typing import TYPE_CHECKING

from jarvis import log
from jarvis.pc.child import CREATE_SUSPENDED

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from jarvis.pc.child import Job

ALL_RIGHTS = 0x10000000
UNICODE_ENVIRONMENT, MORE_ABOUT_START = 0x400, 0x80000
HANDLE_LIST = 0x20002
WAIT_TIMEOUT = 0x102


class _Startup(ctypes.Structure):
    """STARTUPINFOEXW. Popen fills one in too, but leaves out the desktop."""

    _fields_ = [
        ("size", wintypes.DWORD),
        ("reserved", wintypes.LPWSTR),
        ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR),
        ("numbers", wintypes.DWORD * 8),
        ("show", wintypes.WORD),
        ("more", wintypes.WORD),
        ("more_at", ctypes.c_void_p),
        ("streams", wintypes.HANDLE * 3),
        ("attributes", ctypes.c_void_p),
    ]


class _Started(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE),
        ("thread", wintypes.HANDLE),
        ("process_id", wintypes.DWORD),
        ("thread_id", wintypes.DWORD),
    ]


class Unseen:
    """The process, as far as somebody needs it whose job ends it."""

    def __init__(self, handle: int) -> None:
        # It closes by itself when nobody needs it any more.
        self._handle = subprocess.Handle(handle)  # type: ignore[attr-defined]

    def wait(self, seconds: float) -> None:
        """Raises TimeoutExpired."""
        if _kernel().WaitForSingleObject(int(self._handle), int(seconds * 1000)) == WAIT_TIMEOUT:
            raise subprocess.TimeoutExpired("Edge", seconds)


def start_unseen(
    args: Sequence[str],
    job: Job,
    folder: Path | None = None,
    environment: Mapping[str, str] | None = None,
    handles: Sequence[int] = (),
    priority: int = 0,
) -> Unseen:
    """Starts a program in the job. handles: the only ones of Jarvis that it gets. Raises OSError."""
    kernel = _kernel()
    startup, started = _Startup(size=ctypes.sizeof(_Startup), desktop=_desktop()), _Started()
    given = (wintypes.HANDLE * len(handles))(*handles)
    room = ctypes.c_size_t()
    kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(room))
    attributes = ctypes.create_string_buffer(room.value)
    _check(kernel.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(room)))
    try:
        if handles:
            size = ctypes.sizeof(given)
            _check(kernel.UpdateProcThreadAttribute(attributes, 0, HANDLE_LIST, given, size, None, None))
        startup.attributes = ctypes.addressof(attributes)
        _check(
            kernel.CreateProcessW(
                None,
                ctypes.create_unicode_buffer(subprocess.list2cmdline(args)),
                None,
                None,
                bool(handles),
                # Suspended until it is in the job, so that it can't start a child outside of it.
                CREATE_SUSPENDED | UNICODE_ENVIRONMENT | MORE_ABOUT_START | subprocess.CREATE_NO_WINDOW | priority,
                _as_block(os.environ if environment is None else environment),
                str(folder) if folder else None,
                ctypes.byref(startup),
                ctypes.byref(started),
            )
        )
    finally:
        kernel.DeleteProcThreadAttributeList(attributes)
    process = Unseen(started.process)
    try:
        if not job.add(started.process):
            kernel.TerminateProcess(started.process, 1)
            raise OSError("it couldn't be put into its job")
        kernel.ResumeThread(started.thread)
    finally:
        kernel.CloseHandle(started.thread)
    return process


@cache
def _desktop() -> str | None:
    """Its name. It is there until Jarvis ends. None: there is none, so the program starts where Jarvis is."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID
    ]  # fmt: skip
    name = f"Jarvis-unseen-{os.getpid()}"
    if user.CreateDesktopW(name, None, None, 0, ALL_RIGHTS, None):
        return name
    log.event("problem", where="unseen", text=f"no desktop of its own: {ctypes.get_last_error()}")
    return None


def _as_block(environment: Mapping[str, str]) -> ctypes.Array[ctypes.c_wchar]:
    lines = sorted((f"{name}={value}\0" for name, value in environment.items()), key=str.upper)
    return ctypes.create_unicode_buffer("".join(lines) + "\0")


def _check(worked: int) -> None:
    if not worked:
        raise ctypes.WinError(ctypes.get_last_error())


@cache
def _kernel() -> ctypes.WinDLL:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle, number, place = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p
    kernel.InitializeProcThreadAttributeList.argtypes = [place, number, number, place]
    kernel.UpdateProcThreadAttribute.argtypes = [place, number, ctypes.c_size_t, place, ctypes.c_size_t, place, place]
    kernel.DeleteProcThreadAttributeList.argtypes = [place]
    kernel.DeleteProcThreadAttributeList.restype = None
    kernel.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, place, place, wintypes.BOOL, number, place, wintypes.LPCWSTR, place, place
    ]  # fmt: skip
    kernel.WaitForSingleObject.argtypes = [handle, number]
    kernel.WaitForSingleObject.restype = number
    kernel.TerminateProcess.argtypes = [handle, wintypes.UINT]
    kernel.ResumeThread.argtypes = kernel.CloseHandle.argtypes = [handle]
    return kernel
