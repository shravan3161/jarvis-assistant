"""Keeps a run of the tests from taking the owner's PC with it.

On 25 December one test made a process grow to 14 GB, until Windows had no memory left for anybody. Since then every run is in a job of Windows that can't have
more than its share, together with everything that it starts. It also takes its processes along when it ends, and lets the owner's own programs go first. Only a test
that measures real time has the priority of an ordinary program, as Jarvis has it, and only while nobody touches the PC."""
from __future__ import annotations

import ctypes
import faulthandler
import os
import threading
import time
from ctypes import wintypes

MB = 1024 * 1024
SMALLER = os.environ.get("SMALLER_LIMITS", "2560 4096").split()          # in MB, for the tests of the limits themselves
ONE_PROCESS, ALL_TOGETHER = min(2560, int(SMALLER[0])) * MB, min(4096, int(SMALLER[1])) * MB
ENOUGH = 0.9                # Near the limit nothing is certain to work any more, so a run ends itself a little earlier and says what it was doing.
# On a PC that is busy with other things everything takes longer, also what is right. TEST_PATIENCE=3 gives every wait and every limit three times as long.
PATIENCE = max(1.0, float(os.environ.get("TEST_PATIENCE") or 1))
MINUTES = 10 * PATIENCE     # for one test, unless its mark `minutes` says otherwise

# Whisper sets 1 GB aside and NumPy 0.2 GB that they never use, unless they are told not to. Neither gets slower by it. They read this when they are imported.
SPARING = {"CT2_PACKED_GEMM": "0", "OPENBLAS_NUM_THREADS": "1"}
os.environ.update(SPARING)

PROCESS_MEMORY, JOB_MEMORY, PRIORITY, KILL_ON_CLOSE = 0x100, 0x200, 0x20, 0x2000
BELOW_NORMAL, NORMAL, EXTENDED_LIMITS = 0x4000, 0x20, 9
AWAY = 60                   # seconds after which the owner isn't at the PC any more


class _Limits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION"""
    _fields_ = [("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("least_working_set", ctypes.c_size_t),
                ("most_working_set", ctypes.c_size_t), ("most_processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("at", wintypes.DWORD)]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateJobObjectW.restype = _kernel.GetCurrentProcess.restype = wintypes.HANDLE
_kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
_kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_job: int | None = None


def _checked(worked: int) -> int:
    if not worked:
        raise ctypes.WinError(ctypes.get_last_error())
    return worked


def hold() -> None:
    """Puts this process, and with it everything that it starts from now on, under the limits. They can't be taken off again."""
    global _job
    if _job:
        return
    job = _checked(_kernel.CreateJobObjectW(None, None))
    _let_others_go_first(job, True)
    _checked(_kernel.AssignProcessToJobObject(job, _kernel.GetCurrentProcess()))
    _job = job


class Family:
    """A program with everything that it starts. Windows ends all of them with end(), and by itself when this process is gone, however that happened."""

    def __init__(self, process: int) -> None:
        """process: its handle, as Popen has it."""
        self._job: int | None = _checked(_kernel.CreateJobObjectW(None, None))
        rules = _Limits(flags=KILL_ON_CLOSE)
        try:
            _checked(_kernel.SetInformationJobObject(self._job, EXTENDED_LIMITS, ctypes.byref(rules), ctypes.sizeof(rules)))
            _checked(_kernel.AssignProcessToJobObject(self._job, process))
        except OSError:
            self.end()
            raise

    def end(self) -> None:
        if self._job:
            _kernel.TerminateJobObject(self._job, 1)
            _kernel.CloseHandle(self._job)
            self._job = None


def _let_others_go_first(job: int, on: bool) -> None:
    """Without it, this process is an ordinary one, and a thread of it may even go before others."""
    limits = _Limits(flags=PROCESS_MEMORY | JOB_MEMORY | KILL_ON_CLOSE | (PRIORITY if on else 0), priority=BELOW_NORMAL if on else 0, process_memory=ONE_PROCESS,
                     job_memory=ALL_TOGETHER)
    _checked(_kernel.SetInformationJobObject(job, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))
    if not on:
        _checked(_kernel.SetPriorityClass(_kernel.GetCurrentProcess(), NORMAL))


def away() -> float:
    """For how many seconds nobody has touched the PC."""
    last = _LastInput(ctypes.sizeof(_LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    return ((_kernel.GetTickCount() - last.at) & 0xFFFFFFFF) / 1000


def peaks() -> tuple[int, int]:
    """The most memory that one process has had so far, and all together, in MB."""
    now = _Limits()
    _checked(_kernel.QueryInformationJobObject(_job, EXTENDED_LIMITS, ctypes.byref(now), ctypes.sizeof(now), None))
    return now.peak_process // MB, now.peak_job // MB


class Watch:
    """Ends the run when a test never ends or needs too much memory, and writes down what every thread was doing."""

    def __init__(self, output: int) -> None:
        self._output = output
        self._test, self._in_real_time, self._is_ordinary = "", False, False
        threading.Thread(target=self._look, name="limits", daemon=True).start()

    def begin(self, test: str, minutes: float, in_real_time: bool = False) -> None:
        self._test, self._in_real_time = test, in_real_time
        faulthandler.dump_traceback_later(minutes * 60, file=self._output, exit=True)

    def end(self) -> None:
        faulthandler.cancel_dump_traceback_later()

    def _look(self) -> None:
        while True:
            time.sleep(0.5)
            may_be = self._in_real_time and away() > AWAY
            if may_be != self._is_ordinary:
                _let_others_go_first(_job, not may_be)
                self._is_ordinary = may_be
            one, together = peaks()
            if one * MB > ENOUGH * ONE_PROCESS or together * MB > ENOUGH * ALL_TOGETHER:
                os.write(self._output, f"\n{self._test} has brought this run to {one:,} MB in one process and {together:,} MB together. That is too much.\n".encode())
                faulthandler.dump_traceback(file=self._output)
                os._exit(3)
