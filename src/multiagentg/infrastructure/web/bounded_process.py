"""One child process with a wall deadline, capped output and no survivors.

Layer: infrastructure (2). It runs a program that answers on its standard
output and ends, and it knows nothing about which program that is: the caller
brings the argument list, the exact environment, the folder and the input.

What it guarantees, whatever the child does:

- **no shell**: the arguments are a list and nobody parses them;
- **no deadlock and no unbounded memory**: each output has a reader that never
  stops draining and keeps only up to its cap, and the input is written by its
  own thread, so a child that neither reads nor stops writing blocks nobody;
- **a wall**: past the deadline, or past a cap, the child is ended;
- **no survivors**: the whole tree ends with the child, on every path. On
  Windows the tree is a job object, because a process whose parent has already
  exited is reachable by no other means; elsewhere it is a session of its own.
"""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from multiagentg.infrastructure.runner.registry import (
    kill_pid_tree_best_effort,
    register_pid,
    unregister_pid,
)

#: How long the threads of a child are waited for once its tree has ended.
_GRACE_S = 10.0

#: How often the child is looked at while it runs.
_STEP_S = 0.02


class ProcessTimedOut(Exception):
    """The child did not end before the deadline."""


class OutputOverflow(Exception):
    """The child wrote more than it was allowed to."""


@dataclass(frozen=True, slots=True)
class Finished:
    """What a child that ended by itself left: its exit code and its output."""

    code: int
    stdout: bytes
    stderr: bytes


def _job_of(process: subprocess.Popen[bytes]) -> int | None:
    """The job object that holds `process` and what it launches, or None.

    Closing the last handle of the job ends everything in it, so the tree does
    not outlive this process either.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basic),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    # 0x0100 | 0x0001: PROCESS_SET_QUOTA and PROCESS_TERMINATE, what a job asks for.
    child = kernel32.OpenProcess(0x0101, False, process.pid)
    held = bool(
        child
        # 9 is JobObjectExtendedLimitInformation.
        and kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        and kernel32.AssignProcessToJobObject(job, child)
    )
    if child:
        kernel32.CloseHandle(child)
    if held:
        return job
    kernel32.CloseHandle(job)
    return None


def _end_tree(process: subprocess.Popen[bytes], job: int | None) -> None:
    """End the child and all that descends from it, whether or not it has exited."""
    if sys.platform == "win32":
        if process.poll() is None:
            kill_pid_tree_best_effort(process.pid)
        if job is not None:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle(job)
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()


class _Reader(threading.Thread):
    """Drains one output to its end and keeps at most `cap` bytes of it."""

    def __init__(self, pipe, cap: int, overflow: threading.Event) -> None:
        super().__init__(name="bounded-process-output", daemon=True)
        self._pipe = pipe
        self._cap = cap
        self._overflow = overflow
        self.kept = bytearray()

    def run(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            while chunk := self._pipe.read1(65536):
                room = self._cap - len(self.kept)
                self.kept += chunk[:room]
                if len(chunk) > room:
                    self._overflow.set()


def _feed(pipe, data: bytes) -> None:
    """Write the whole input and close it; a child that does not read it is free to."""
    with contextlib.suppress(OSError, ValueError):
        pipe.write(data)
    with contextlib.suppress(OSError, ValueError):
        pipe.close()


def run(
    argv: Sequence[str],
    *,
    stdin: bytes,
    env: Mapping[str, str],
    cwd: str,
    seconds: float,
    max_stdout: int,
    max_stderr: int,
) -> Finished:
    """Run `argv` to its end and answer what it left.

    Raises `ProcessTimedOut` past `seconds`, `OutputOverflow` past a cap, and
    the `OSError` or `ValueError` of a program that could not be launched. When
    it returns or raises, no process of the tree is left and nobody reads.
    """
    deadline = time.monotonic() + seconds
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(
        list(argv),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(env),
        cwd=cwd,
        shell=False,
        creationflags=flags,
        start_new_session=True,
    )
    job = _job_of(process)
    register_pid(process.pid)
    overflow = threading.Event()
    out = _Reader(process.stdout, max_stdout, overflow)
    err = _Reader(process.stderr, max_stderr, overflow)
    feeder = threading.Thread(
        target=_feed,
        args=(process.stdin, stdin),
        name="bounded-process-input",
        daemon=True,
    )
    timed_out = False
    try:
        for thread in (out, err, feeder):
            thread.start()
        while process.poll() is None and not overflow.is_set():
            if time.monotonic() >= deadline:
                timed_out = True
                break
            overflow.wait(_STEP_S)
    finally:
        # What the child already wrote stays in the pipe: ending what it left
        # behind loses no answer, and without it a reader could wait for ever.
        _end_tree(process, job)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(_GRACE_S)
        unregister_pid(process.pid)
        for thread in (out, err, feeder):
            if thread.ident is not None:
                thread.join(_GRACE_S)
        for thread, pipe in ((out, process.stdout), (err, process.stderr)):
            # Closing a pipe somebody still reads would block here instead.
            if pipe is not None and not thread.is_alive():
                pipe.close()
    if overflow.is_set():
        raise OutputOverflow
    if timed_out or out.is_alive() or err.is_alive():
        raise ProcessTimedOut
    return Finished(process.returncode, bytes(out.kept), bytes(err.kept))
