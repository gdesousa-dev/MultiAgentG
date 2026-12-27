"""Where a diagnostic file may be written, and how it appears there.

Layer: infrastructure. A capture goes under the home folder or the state folder,
into a directory only its user can enter, through no link; and it is published
whole, under a name nothing else holds, or not at all.
"""

import os
import secrets
import stat
import sys
from collections.abc import Sequence
from pathlib import Path

from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.user_sid import current_user_sid

_REPARSE_POINT = 0x400
_SDDL_REVISION = 1
_FILE_OBJECT = 1
_DACL = 0x4
_PROTECTED_DACL = 0x80000000


class DirectoryRefused(ValueError):
    """The directory cannot receive a capture."""


class Collision(Exception):
    """The destination name is taken; its bytes are untouched."""


def default_directory() -> Path:
    return doctor.default_state_dir() / "diagnostics"


def roots() -> tuple[Path, ...]:
    return (Path.home(), doctor.default_state_dir())


def _same(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _is_link(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & _REPARSE_POINT)


def _split(requested: str, allowed: Sequence[Path]) -> tuple[Path, list[str]]:
    """`(root, names below it)` of an absolute request; refused outside the roots.

    The root is found by what an ancestor resolves to, so a root written another
    way (a short name, a linked home) is the same root. What is below it is
    taken as written: it is inspected, never followed.
    """
    path = Path(requested)
    if "\0" in requested or not path.is_absolute() or ".." in path.parts:
        raise DirectoryRefused("directory must be an absolute path")
    resolved = {_same(root) for root in allowed}
    for ancestor in (*reversed(path.parents), path):
        if _same(ancestor) in resolved:
            return ancestor, list(path.relative_to(ancestor).parts)
    raise DirectoryRefused("directory is outside the home and state folders")


def _walk(root: Path, names: list[str], *, create: bool) -> Path:
    current = Path(os.path.realpath(root))
    if create and not current.exists():
        current.mkdir(mode=0o700, parents=True, exist_ok=True)
        restrict(current)
    for name in names:
        current = current / name
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            if not create:
                raise DirectoryRefused("directory changed") from None
            current.mkdir(mode=0o700, exist_ok=True)
            restrict(current)
            info = os.lstat(current)
        if _is_link(info):
            raise DirectoryRefused("directory goes through a link")
        if not stat.S_ISDIR(info.st_mode):
            raise DirectoryRefused("directory is not a directory")
    if not owner_only(current):
        raise DirectoryRefused("directory is not owner-only")
    return current


def prepare(requested: str | None, allowed: Sequence[Path] | None = None) -> Path:
    """The directory a capture goes to, made if missing and checked."""
    wanted = str(default_directory()) if requested is None else requested
    root, names = _split(wanted, roots() if allowed is None else allowed)
    return _walk(root, names, create=True)


def publish(directory: Path, name: str, data: bytes, *, private: bool = True) -> Path:
    """`directory/name` with `data`, only if nothing is there under that name.

    The bytes are complete and closed before the name exists, and the name is
    made by a hard link, which never replaces: no rename and no overwrite stand
    in for it where the filesystem cannot link.
    """
    destination = directory / name
    temporary = directory / f".{secrets.token_hex(16)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(temporary, flags, 0o600 if private else 0o666)
    try:
        with os.fdopen(descriptor, "wb") as file:
            if private:
                restrict(temporary)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if private:
            # Checked again: what was prepared may have been swapped since.
            info = os.lstat(directory)
            if _is_link(info) or not owner_only(directory):
                raise DirectoryRefused("directory changed")
        try:
            os.link(temporary, destination)
        except FileExistsError:
            raise Collision(name) from None
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def restrict(path: Path) -> None:
    """Leave `path` to its user alone; `OSError` when that cannot be done."""
    if sys.platform != "win32":
        os.chmod(path, 0o700 if path.is_dir() else 0o600)
        return
    inherit = "OICI" if path.is_dir() else ""
    _set_dacl(path, f"D:P(A;{inherit};FA;;;{current_user_sid()})")


def owner_only(path: Path) -> bool:
    """Whether nobody but the current user is let into `path`."""
    if sys.platform != "win32":
        info = os.stat(path)
        return info.st_uid == os.getuid() and not info.st_mode & 0o077
    mine = _as_written(current_user_sid())
    entries = _dacl(path).split("(")[1:]
    allowed = [e.rstrip(")").split(";") for e in entries]
    # Only a denial or the user's own entry: any other kind of entry
    # (conditional, per object) may let somebody else in.
    return bool(allowed) and all(
        e[0] == "D" or (e[0] == "A" and e[5] == mine) for e in allowed
    )


def _as_written(sid: str) -> str:
    """`sid` as an access list shows it: a well-known one comes out as an alias
    (the built-in administrator is `LA`, not its `S-1-5-21-…-500`)."""
    sddl = _as_sddl(f"D:(A;;FA;;;{sid})")
    return sddl.rsplit(";", 1)[1].rstrip(")")


def _as_sddl(sddl: str) -> str:
    """`sddl` as Windows writes it back."""
    if sys.platform != "win32":
        raise OSError("access lists of this kind only exist on Windows")
    ctypes, advapi32, kernel32 = _advapi32()
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, _SDDL_REVISION, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return _text_of(descriptor)
    finally:
        kernel32.LocalFree(descriptor)


def _text_of(descriptor) -> str:
    """The access list of a descriptor as SDDL text."""
    if sys.platform != "win32":
        raise OSError("access lists of this kind only exist on Windows")
    ctypes, advapi32, kernel32 = _advapi32()
    text = ctypes.c_void_p()
    if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, _SDDL_REVISION, _DACL, ctypes.byref(text), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.wstring_at(text)
    finally:
        kernel32.LocalFree(text)


def _advapi32():
    if sys.platform != "win32":
        raise OSError("access lists of this kind only exist on Windows")
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    advapi32.SetFileSecurityW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return ctypes, advapi32, kernel32


def _set_dacl(path: Path, sddl: str) -> None:
    if sys.platform != "win32":
        raise OSError("access lists of this kind only exist on Windows")
    ctypes, advapi32, kernel32 = _advapi32()
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, _SDDL_REVISION, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not advapi32.SetFileSecurityW(
            str(path), _DACL | _PROTECTED_DACL, descriptor
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.LocalFree(descriptor)


def _dacl(path: Path) -> str:
    """The access list of `path` as SDDL text."""
    if sys.platform != "win32":
        raise OSError("access lists of this kind only exist on Windows")
    ctypes, advapi32, kernel32 = _advapi32()
    descriptor = ctypes.c_void_p()
    error = advapi32.GetNamedSecurityInfoW(
        str(path),
        _FILE_OBJECT,
        _DACL,
        None,
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if error:
        raise ctypes.WinError(error)
    try:
        return _text_of(descriptor)
    finally:
        kernel32.LocalFree(descriptor)
