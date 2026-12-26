"""Process probes for the live tests, asked of the process itself.

`Get-CimInstance Win32_Process` goes through the WMI service, which on a loaded
CI machine does not answer within minutes, and a listing that comes back empty
reads as "gone". These use `ntdll` and `kernel32` on Windows and the kernel's
own interfaces elsewhere, and they raise when they cannot answer: a process
that could not be read is never reported as a clean or a dead one.
"""

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_COMMAND_LINE_INFORMATION = 60
_ERROR_INVALID_PARAMETER = 87
_WAIT_OBJECT_0 = 0x0
_WAIT_TIMEOUT = 0x102
#: A command line is at most 32767 UTF-16 units, plus its `UNICODE_STRING` header.
_BUFFER_BYTES = 70_000
#: 100 ns intervals between 1601-01-01 (FILETIME) and 1970-01-01 (`time.time`).
_FILETIME_UNIX_EPOCH = 116_444_736_000_000_000


class _UnicodeString(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", ctypes.c_void_p),
    ]


def _windows_libraries():
    if sys.platform != "win32":
        raise OSError("ntdll and kernel32 only exist on Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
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
    return kernel32, ntdll


def _windows_command_line(pid: int) -> str:
    if sys.platform != "win32":
        raise OSError("ntdll and kernel32 only exist on Windows")
    kernel32, ntdll = _windows_libraries()
    handle = kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_string_buffer(_BUFFER_BYTES)
        written = wintypes.ULONG()
        status = ntdll.NtQueryInformationProcess(
            handle,
            _COMMAND_LINE_INFORMATION,
            buffer,
            len(buffer),
            ctypes.byref(written),
        )
        if status < 0:
            raise OSError(
                f"NtQueryInformationProcess({pid}): NTSTATUS {status & 0xFFFFFFFF:#x}"
            )
        text = _UnicodeString.from_buffer(buffer)
        return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Length else ""
    finally:
        kernel32.CloseHandle(handle)


def command_line(pid: int) -> str:
    """The command line of a live process; raises if it cannot be read."""
    if sys.platform == "win32":
        line = _windows_command_line(pid)
    else:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        line = raw.replace(b"\0", b" ").decode("utf-8", errors="replace").strip()
    if not line:
        raise OSError(f"process {pid} has no readable command line")
    return line


def is_running(pid: int, born_before: float) -> bool:
    """Whether the process that had `pid` at `born_before` is still running.

    Windows hands a freed PID to the next process at once, so there a process
    created after `born_before` (a `time.time` value the watched process was
    alive at) is another one.
    """
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    kernel32, _ = _windows_libraries()
    handle = kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == _ERROR_INVALID_PARAMETER:  # no process has this PID
            return False
        raise ctypes.WinError(error)
    try:
        state = kernel32.WaitForSingleObject(handle, 0)
        if state == _WAIT_OBJECT_0:
            return False
        if state != _WAIT_TIMEOUT:
            raise ctypes.WinError(ctypes.get_last_error())
        created, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(ended),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return (ticks - _FILETIME_UNIX_EPOCH) / 10_000_000 <= born_before
    finally:
        kernel32.CloseHandle(handle)
