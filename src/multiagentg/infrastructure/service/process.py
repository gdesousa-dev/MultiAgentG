"""Which process a pid is, and the only sequence that may stop the worker.

A pid is reused, so it never authorizes a signal by itself. The worker is the
process that has the recorded pid, started at the recorded instant and carries
the instance UUID in its own command line; the three are asked of the operating
system again right before each signal.

An answer that could not be obtained is an `IdentityError`, which is neither
"gone" nor "somebody else": whoever asked stops there. A process of somebody else
does not show its command line, but the system tells its start to anybody, and
another start is enough to know that it is not the worker.
"""

import contextlib
import enum
import itertools
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from multiagentg.infrastructure.service import farewell
from multiagentg.infrastructure.service.state import ServiceError, ServiceRecord

#: How long a worker has to leave on its own: `relevo.ESPERA_S`. Repeated because
#: importing that package loads the whole agent server; a test compares the two.
STOP_WAIT_S = 60.0

#: How long the system has to end a process it was told to kill.
KILL_WAIT_S = 15.0

_POLL_S = 0.25
_QUERY_TIMEOUT_S = 30.0

#: Its POSIX number: Windows, where the sequence is also tested, has no name for it.
SIGKILL = 9

ENTRY_POINT = "multiagentg.presentation.cli"
INSTANCE_FLAG = "--daemon-instance"


class IdentityError(ServiceError):
    """The system did not say which process a pid is."""


class StopError(ServiceError):
    """The worker was not stopped; the record still says what it was."""


class Identity(enum.Enum):
    MATCH = "match"
    ABSENT = "absent"
    FOREIGN = "foreign"


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    """`start` is opaque: it only means something compared with another one.

    `command` is None when this user may not read it.
    """

    start: str
    command: str | None


class System:
    """What is asked of the operating system, in one place a test can replace."""

    def __init__(self, platform: str = sys.platform) -> None:
        self.platform = platform

    def inspect(self, pid: int) -> ProcessInfo | None:
        """The live process with this pid; None when there is none."""
        if self.platform == "win32":
            return _inspect_windows(pid)
        if Path("/proc/self/stat").is_file():
            return from_proc(pid, Path("/proc"))
        return _ask_ps(pid)

    def taskkill(self, *arguments: str) -> None:
        """`taskkill` by full path: one in the current folder is not ours."""
        root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        try:
            subprocess.run(
                [os.path.join(root, "System32", "taskkill.exe"), *arguments],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=_QUERY_TIMEOUT_S,
                check=True,
            )
        except subprocess.SubprocessError as exc:
            raise OSError("taskkill did not do it") from exc

    def farewell(self, instance: str, pid: int) -> None:
        farewell.ask(instance, pid)

    def killpg(self, pid: int, number: int) -> None:
        if sys.platform != "win32":
            os.killpg(pid, number)

    def clock(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def identify(record: ServiceRecord, found: ProcessInfo | None) -> Identity:
    """Whether the process found under the recorded pid is the recorded worker."""
    if found is None:
        return Identity.ABSENT
    if found.start != record.start_identity:
        return Identity.FOREIGN
    if found.command is None:
        raise IdentityError(f"process {record.pid} does not show its command line")
    words = found.command.split()
    named = any(
        flag == INSTANCE_FLAG and value == record.instance
        for flag, value in itertools.pairwise(words)
    )
    return Identity.MATCH if named and ENTRY_POINT in words else Identity.FOREIGN


def stop(record: ServiceRecord, system: System, wait_s: float = STOP_WAIT_S) -> None:
    """End the recorded worker: ask, wait, check again who it is, and only then force.

    Returns once the worker is gone. On POSIX the worker leads its own process
    group and the signals are for the group. On Windows the request is the event
    the worker listens to (`farewell`), and `taskkill /T` covers the tree.
    """
    _require_match(record, system)
    with contextlib.suppress(OSError):
        _request_exit(record, system)
    if _gone_within(record, system, wait_s):
        return
    _require_match(record, system)
    with contextlib.suppress(OSError):
        kill_tree(record.pid, system)
    if not _gone_within(record, system, KILL_WAIT_S):
        raise StopError(f"the service (pid {record.pid}) is still running")


def kill_tree(pid: int, system: System) -> None:
    """Force one process and what it started. The caller knows whose pid it is."""
    if system.platform == "win32":
        system.taskkill("/PID", str(pid), "/T", "/F")
    else:
        system.killpg(pid, SIGKILL)


def _request_exit(record: ServiceRecord, system: System) -> None:
    if system.platform == "win32":
        system.farewell(record.instance, record.pid)
    else:
        system.killpg(record.pid, signal.SIGTERM)


def _require_match(record: ServiceRecord, system: System) -> None:
    if identify(record, system.inspect(record.pid)) is not Identity.MATCH:
        raise StopError(
            f"process {record.pid} is not the service that was started: "
            "it was left untouched"
        )


def _gone_within(record: ServiceRecord, system: System, wait_s: float) -> bool:
    """Whether the worker left. Another start under its pid also says it did."""
    deadline = system.clock() + wait_s
    while True:
        found = system.inspect(record.pid)
        if found is None or found.start != record.start_identity:
            return True
        if system.clock() >= deadline:
            return False
        system.sleep(_POLL_S)


def give_children_a_hidden_console() -> None:
    """Keep what a detached worker runs from opening windows on Windows.

    A process without a console gives each console program it starts a new and
    visible one: a window for every `git` the agent runs. A console without a
    window, which they inherit, avoids it. Systems older than Windows 11 24H2
    cannot make one, and there the windows remain.
    """
    if sys.platform != "win32":
        return
    import ctypes

    class Options(ctypes.Structure):
        _fields_ = [
            ("mode", ctypes.c_int),
            ("use_show_window", ctypes.c_int),
            ("show_window", ctypes.c_ushort),
        ]

    no_window = 2
    result = ctypes.c_int()
    with contextlib.suppress(AttributeError, OSError):
        ctypes.WinDLL("kernel32").AllocConsoleWithOptions(
            ctypes.byref(Options(no_window, 0, 0)), ctypes.byref(result)
        )


# --- POSIX -------------------------------------------------------------------


def from_proc(pid: int, proc: Path) -> ProcessInfo | None:
    """The kernel's own answer: the start in ticks since a boot that has a name.

    Preferred to `ps` where it exists, because `ps` turns those ticks into a
    date with the wall clock, and a clock adjustment then moves the start.
    """
    try:
        stat = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
        command = (proc / str(pid) / "cmdline").read_bytes()
        boot = (proc / "sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except FileNotFoundError, ProcessLookupError:
        return None
    except OSError as exc:
        raise IdentityError(f"process {pid} cannot be read: {exc.strerror}") from exc
    # The second field is the program name in parentheses, and it may hold both
    # spaces and parentheses: what follows the last one is what can be split.
    fields = stat.rpartition(")")[2].split()
    if len(fields) < 20:
        raise IdentityError(f"process {pid} has no readable start time")
    if fields[0] in ("Z", "X"):
        return None
    words = command.replace(b"\0", b" ").decode("utf-8", errors="replace")
    return ProcessInfo(start=f"proc:{boot}:{fields[19]}", command=words.strip())


def _ask_ps(pid: int) -> ProcessInfo | None:
    query = ["ps", "-ww", "-o", "stat=", "-o", "lstart=", "-o", "command=", "-p"]
    try:
        answer = subprocess.run(
            [*query, str(pid)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            # The date is text: the same process must read the same from any shell.
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
            encoding="utf-8",
            errors="replace",
            timeout=_QUERY_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise IdentityError(f"process {pid} cannot be queried with ps") from exc
    return from_ps(answer.returncode, answer.stdout, answer.stderr)


def from_ps(code: int, output: str, errors: str) -> ProcessInfo | None:
    """Read `ps -o stat= -o lstart= -o command=`: a state, five words of date, the rest."""
    if not output.strip():
        if code and not errors.strip():
            return None
        raise IdentityError("ps did not answer about the process")
    if output.lstrip().startswith("Z"):
        return None
    words = output.split(None, 6)
    if code or len(words) < 7:
        raise IdentityError("ps did not answer about the process")
    return ProcessInfo(start=f"ps:{' '.join(words[1:6])}", command=words[6].strip())


# --- Windows -----------------------------------------------------------------

_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x0010_0000
_COMMAND_LINE_INFORMATION = 60
_PROCESS_INFORMATION = 5
_INFO_LENGTH_MISMATCH = 0xC000_0004
_ERROR_INVALID_PARAMETER = 87
_WAIT_OBJECT_0 = 0x0
_WAIT_TIMEOUT = 0x102
_ENDING_MS = 10_000
#: A command line has at most 32767 UTF-16 units, after its header.
_COMMAND_LINE_BYTES = 70_000


@dataclass(frozen=True, slots=True)
class _Entry:
    pid: int
    start: str


def _windows_processes() -> list[_Entry]:
    """The pid and the start of every process, which needs no permission on them."""
    if sys.platform != "win32":
        raise IdentityError("this query only exists on Windows")
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        # SYSTEM_PROCESS_INFORMATION, up to the last field that is used here.
        _fields_ = [
            ("next_entry", wintypes.ULONG),
            ("threads", wintypes.ULONG),
            ("private_working_set", ctypes.c_longlong),
            ("hard_faults", wintypes.ULONG),
            ("threads_peak", wintypes.ULONG),
            ("cycles", ctypes.c_ulonglong),
            ("created", ctypes.c_longlong),
            ("user", ctypes.c_longlong),
            ("kernel", ctypes.c_longlong),
            ("name_length", wintypes.USHORT),
            ("name_maximum", wintypes.USHORT),
            ("name", ctypes.c_void_p),
            ("priority", ctypes.c_long),
            ("pid", ctypes.c_void_p),
        ]

    query = ctypes.WinDLL("ntdll").NtQuerySystemInformation
    query.restype = wintypes.LONG
    query.argtypes = [
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]
    size, status = wintypes.ULONG(1_000_000), _INFO_LENGTH_MISMATCH
    buffer = ctypes.create_string_buffer(0)
    for _ in range(10):
        # The list grows between the question about its size and the list itself.
        buffer = ctypes.create_string_buffer(size.value + 100_000)
        status = query(_PROCESS_INFORMATION, buffer, len(buffer), ctypes.byref(size))
        if status & 0xFFFF_FFFF != _INFO_LENGTH_MISMATCH:
            break
    if status:
        raise IdentityError("the system did not list its processes")
    entries, offset = [], 0
    while True:
        entry = Entry.from_buffer(buffer, offset)
        entries.append(_Entry(entry.pid or 0, f"windows:{entry.created}"))
        if not entry.next_entry:
            return entries
        offset += entry.next_entry


def _inspect_windows(pid: int) -> ProcessInfo | None:
    """Creation time and command line, read from one handle to the process.

    `os.kill(pid, 0)` is not a question on Windows: it ends the process. The
    handle only allows queries, and while it is open the pid cannot be reused,
    so both answers are about the same process.
    """
    if sys.platform != "win32":
        raise IdentityError("this query only exists on Windows")
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.USHORT),
            ("MaximumLength", wintypes.USHORT),
            ("Buffer", ctypes.c_void_p),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        *[ctypes.POINTER(wintypes.FILETIME)] * 4,
    ]
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtQueryInformationProcess.restype = wintypes.LONG
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]

    handle = kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid)
    if not handle:
        if ctypes.get_last_error() == _ERROR_INVALID_PARAMETER:
            return None
        # A process of the system or of another user.
        return next(
            (
                ProcessInfo(start=entry.start, command=None)
                for entry in _windows_processes()
                if entry.pid == pid
            ),
            None,
        )
    try:
        # A process that ended keeps its pid while anybody holds a handle to it.
        waited = kernel32.WaitForSingleObject(handle, 0)
        if waited == _WAIT_OBJECT_0:
            return None
        created, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if waited != _WAIT_TIMEOUT or not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(ended),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            raise IdentityError(f"process {pid} has no readable start time")
        buffer = ctypes.create_string_buffer(_COMMAND_LINE_BYTES)
        written = wintypes.ULONG()
        status = ntdll.NtQueryInformationProcess(
            handle,
            _COMMAND_LINE_INFORMATION,
            buffer,
            len(buffer),
            ctypes.byref(written),
        )
        if status < 0:
            # A process that is ending refuses this query before it is over.
            if kernel32.WaitForSingleObject(handle, _ENDING_MS) == _WAIT_OBJECT_0:
                return None
            # Some processes of the system refuse it even to who may open them.
            command = None
        else:
            text = UnicodeString.from_buffer(buffer)
            command = (
                ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Length else ""
            )
    finally:
        kernel32.CloseHandle(handle)
    ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
    return ProcessInfo(start=f"windows:{ticks}", command=command)
