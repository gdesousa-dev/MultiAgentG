"""How the worker is asked to leave on Windows, where no signal reaches it.

A worker without a window hears neither `taskkill` nor a console event, so it
waits on a named event of the system instead. The name carries the instance and
the pid, which are public; what protects it is its access list: only the user
who started the worker can open it. Nothing of it reaches the disk, and there is
no route of the server that stops it.

On POSIX there is nothing here to do: the request is `SIGTERM`.
"""

import sys
import threading
from collections.abc import Callable

_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_WAIT_OBJECT_0 = 0
_FOREVER = 0xFFFF_FFFF
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1


def _name(instance: str, pid: int) -> str:
    """`Global`: the command may be typed in another session of the same user."""
    return rf"Global\MultiAgentG.service.{instance}.{pid}"


def _kernel32():
    if sys.platform != "win32":
        raise OSError("named events only exist on Windows")
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.CreateEventW.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    kernel32.OpenEventW.restype = wintypes.HANDLE
    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    return kernel32


def _user_sid() -> str:
    """The security identifier of the user this process runs as, as text."""
    if sys.platform != "win32":
        raise OSError("security identifiers only exist on Windows")
    import ctypes
    from ctypes import wintypes

    kernel32 = _kernel32()
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # A SID has at most 68 bytes, after the pointer to it and its attributes.
        buffer = ctypes.create_string_buffer(256)
        written = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            token, _TOKEN_USER, buffer, len(buffer), ctypes.byref(written)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = ctypes.c_void_p.from_buffer(buffer)
        text = ctypes.c_void_p()
        if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.wstring_at(text)
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.CloseHandle(token)


def _create_event(name: str) -> int:
    """A new event only this user can open; an error if the name is taken."""
    if sys.platform != "win32":
        raise OSError("named events only exist on Windows")
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("descriptor", ctypes.c_void_p),
            ("inherit", wintypes.BOOL),
        ]

    kernel32 = _kernel32()
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    descriptor = ctypes.c_void_p()
    if not convert(f"D:P(A;;GA;;;{_user_sid()})", 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = SecurityAttributes(
            ctypes.sizeof(SecurityAttributes), descriptor, False
        )
        handle = kernel32.CreateEventW(ctypes.byref(attributes), True, False, name)
        error = ctypes.get_last_error()
    finally:
        kernel32.LocalFree(descriptor)
    if not handle:
        raise ctypes.WinError(error)
    if error == _ERROR_ALREADY_EXISTS:
        # Somebody made it first, with an access list that is not this one.
        kernel32.CloseHandle(handle)
        raise ctypes.WinError(error)
    return handle


def listen(instance: str, pid: int, leave: Callable[[], None]) -> None:
    """Call `leave` when the user of this process asks for it with `ask`."""
    if sys.platform != "win32":
        return
    handle = _create_event(_name(instance, pid))
    kernel32 = _kernel32()

    def wait() -> None:
        if kernel32.WaitForSingleObject(handle, _FOREVER) == _WAIT_OBJECT_0:
            leave()

    threading.Thread(target=wait, name="service-farewell", daemon=True).start()


def ask(instance: str, pid: int) -> None:
    """Ask the worker to leave; `OSError` when it is not listening."""
    if sys.platform != "win32":
        raise OSError("named events only exist on Windows")
    import ctypes

    kernel32 = _kernel32()
    handle = kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, _name(instance, pid))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel32.SetEvent(handle):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(handle)
