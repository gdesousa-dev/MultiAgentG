"""One child process with a wall deadline, capped output and no survivors.

Layer: infrastructure (2). It runs a program that answers on its standard
output and ends, and it knows nothing about which program that is: the caller
brings the argument list, the exact environment, the folder and the input.

What it guarantees, whatever the child does:

- **no shell of ours**: the arguments are a list and nobody here parses them. A
  batch file is read by the system's own interpreter, which gets its path quoted;
- **no deadlock and no unbounded memory**: each output has a reader that never
  stops draining and keeps only up to its cap, and the input is written by its
  own thread, so a child that neither reads nor stops writing blocks nobody;
- **a wall**: past the deadline, or past a cap, the child is ended, and what is
  left to do after that has one short limit of its own;
- **no survivors**: all that descends from the child ends with it, on every path,
  and also when this process is killed. On Windows the tree is a job object the
  child is put in before it runs its first instruction. On Linux it is what
  descends from `linux_supervisor.py`, which a process cannot leave by opening a
  session or losing its parent. On any other system it is only the child's
  process group: what leaves the group is out of reach there.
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
from pathlib import Path

from multiagentg.infrastructure.runner.registry import register_pid, unregister_pid

#: How long, in all, what remains to be done waits once the child has to end.
_GRACE_S = 5.0

#: How often the child is looked at while it runs.
_STEP_S = 0.02

_LINUX_SUPERVISOR = Path(__file__).with_name("linux_supervisor.py")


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


def _hold(process: subprocess.Popen[bytes]) -> int | None:
    """Put the suspended child in a job object of its own and let it run.

    Whatever it launches is born inside the job, and closing the last handle of
    the job ends everything in it, so the tree does not outlive this process
    either. A child that cannot be held does not run: it raises `OSError`. Only
    Windows has jobs; elsewhere there is nothing to do and it answers None.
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
    # The one call that resumes a process by its handle: `subprocess` has already
    # closed the handle of its first thread, which `ResumeThread` would need.
    resume = ctypes.WinDLL("ntdll").NtResumeProcess
    resume.restype = ctypes.c_long
    resume.argtypes = [wintypes.HANDLE]

    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    job = kernel32.CreateJobObjectW(None, None)
    # PROCESS_SUSPEND_RESUME, PROCESS_SET_QUOTA and PROCESS_TERMINATE: the last
    # two are what a job asks for.
    child = kernel32.OpenProcess(0x0800 | 0x0100 | 0x0001, False, process.pid)
    try:
        if (
            job
            and child
            # 9 is JobObjectExtendedLimitInformation.
            and kernel32.SetInformationJobObject(
                job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            and kernel32.AssignProcessToJobObject(job, child)
            and resume(child) >= 0
        ):
            return job
    finally:
        if child:
            kernel32.CloseHandle(child)
    if job:
        kernel32.CloseHandle(job)
    raise OSError("the child could not be put in a job object")


def _end_tree(process: subprocess.Popen[bytes], job: int | None, last: float) -> None:
    """End the child and all that descends from it, whether or not it has exited.

    `last` is the moment until which a supervisor is waited for.
    """
    if sys.platform == "win32":
        if job is not None:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.TerminateJobObject(job, 1)
            kernel32.CloseHandle(job)
    elif sys.platform == "linux":
        # The supervisor ends its tree when it is told to, and has already ended
        # it when it exits by itself. Only one that does not answer is killed.
        if process.poll() is None:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(max(last - time.monotonic(), 0.0))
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


def _command(argv: Sequence[str]) -> str | list[str]:
    """The arguments as this system launches them.

    A batch file is run by `cmd.exe`, which reads the line again: an `&` or a
    parenthesis in the folder of the program would cut it there. Python quotes a
    path only when it has a space, so the program's is always quoted here.
    """
    if sys.platform == "win32" and argv[0].lower().endswith((".cmd", ".bat")):
        return f'"{argv[0]}" {subprocess.list2cmdline(argv[1:])}'
    return list(argv)


def _launch(
    argv: Sequence[str], env: Mapping[str, str], cwd: str
) -> tuple[subprocess.Popen[bytes], int | None, int | None]:
    """Start the child: the process, its job if this system has them, and where a
    supervisor says why it could not launch the program."""
    command = _command(argv)
    flags = 0
    report: int | None = None
    passed: tuple[int, ...] = ()
    if sys.platform == "win32":
        flags = (
            subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | 0x4  # CREATE_SUSPENDED: `_hold` lets it run
        )
    elif sys.platform == "linux":
        report, told = os.pipe()
        passed = (told,)
        supervisor = [sys.executable, "-I", "-S", str(_LINUX_SUPERVISOR)]
        command = [*supervisor, str(os.getpid()), str(told), *command]
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(env),
            cwd=cwd,
            shell=False,
            creationflags=flags,
            start_new_session=True,
            pass_fds=passed,
        )
    except BaseException:
        if report is not None:
            os.close(report)
        raise
    finally:
        for descriptor in passed:
            os.close(descriptor)
    try:
        return process, _hold(process), report
    except BaseException:
        _end_tree(process, None, time.monotonic() + _GRACE_S)
        process.wait()
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()
        if report is not None:
            os.close(report)
        raise


def _why_not_launched(process: subprocess.Popen[bytes], report: int) -> int:
    """The number of the error the supervisor had with the program, 0 if none."""
    try:
        if process.poll() is None:
            return 0  # it did not answer in time: nobody has closed the other end
        return int(os.read(report, 32) or 0)
    finally:
        os.close(report)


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
    it returns or raises, no process of the tree is left.
    """
    deadline = time.monotonic() + seconds
    process, job, report = _launch(argv, env, cwd)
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
    timed_out, error = False, 0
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
        last = time.monotonic() + _GRACE_S
        _end_tree(process, job, last)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(max(last - time.monotonic(), 0.0))
        unregister_pid(process.pid)
        for thread in (out, err, feeder):
            if thread.ident is not None:
                thread.join(max(last - time.monotonic(), 0.0))
        for thread, pipe in ((out, process.stdout), (err, process.stderr)):
            # Closing a pipe somebody still reads would block here instead.
            if pipe is not None and not thread.is_alive():
                pipe.close()
        if report is not None:
            error = _why_not_launched(process, report)
    if error:
        raise OSError(error, os.strerror(error))
    if overflow.is_set():
        raise OutputOverflow
    if timed_out:
        raise ProcessTimedOut
    # A child that ended by itself has answered, even if somebody out of reach
    # still holds one of its outputs open: what it wrote has been read.
    return Finished(process.returncode, bytes(out.kept), bytes(err.kept))
