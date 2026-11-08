"""The private, ephemeral channel the session token travels through (P-075).

Layer: infrastructure, standard library only: it imports nothing from this
project, so the launcher side and the server side are the same decision on both
platforms.

The owner's decision of 2026-11-07 takes the session token out of disk, `.env`,
the environment, argv, page-visible scripts and logs. What is left is a channel
that only the launcher and the server share: an anonymous pipe on the server's
standard input. The launcher writes one frame and closes its end; the server
reads it once, at startup, and the channel stops existing.

Why standard input and not a descriptor number passed in argv or the
environment: the number is not a secret, but the owner's list closes argv and
the environment as transports, and a fixed, conventional handle needs no second
message at all. `Stdio::piped()` in Rust and `stdin=PIPE` in Python give the
same primitive on Windows and on Linux, and the kernel tells the two apart: a
pipe is `S_IFIFO` for `os.fstat` on both platforms (measured on Windows: mode
`0o10000` for a pipe, `0o20000` for `NUL`), while a console, `NUL` or a
redirected file is not. A frame that does not arrive on a pipe is therefore not
a frame: a token saved in a file cannot be read in by redirecting it.

The frame is one UTF-8 line, bounded:

    mag-canal-v1 {"token": "<session>", "approval": "<approval>"}

`approval` is the separate approval credential of `/api/confirmaciones` and
`/api/modos`; it may be empty. A line without the mark is read as the bare
session token, so a hand-made launcher can pipe just that. Nothing of this is
ever written to disk or to a log.
"""

import contextlib
import json
import os
import select
import stat
import sys
import time
from typing import BinaryIO

#: The frame's mark: what distinguishes a channel frame from a stray line.
MARK = "mag-canal-v1"

#: The largest frame accepted, in bytes. A session token is 43 characters in
#: base64url and the window's is 64 hexadecimal: a frame is far below this.
FRAME_LIMIT = 8192

#: How long the server waits for the launcher's frame before deciding there is
#: none. The launcher writes it the moment the child exists, so this is a
#: ceiling for a broken or absent launcher, not a wait: without it a stray pipe
#: on standard input would hang the startup forever.
WAIT_S = 5.0

#: Windows has no `select` on a pipe: the bytes are polled at this interval.
POLL_S = 0.02

#: `ERROR_BROKEN_PIPE`: the launcher closed its end without writing anything.
_BROKEN_PIPE = 109


class ChannelError(RuntimeError):
    """The channel carried something that is not one frame of this protocol."""


def is_pipe(fd: int = 0) -> bool:
    """True when `fd` is a pipe, which is what a private channel looks like."""
    try:
        return stat.S_ISFIFO(os.fstat(fd).st_mode)
    except OSError:
        return False


def frame(token: str, approval: str = "") -> bytes:
    """The bytes of the frame for these two credentials."""
    carga = json.dumps(
        {"token": token, "approval": approval},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"{MARK} {carga}\n".encode()


def write(stream: BinaryIO, token: str, approval: str = "") -> None:
    """Launcher side: write the frame and close the channel.

    Closing is what makes the channel ephemeral: the server's read ends as soon
    as the frame arrived, and nothing is left open that could be spent twice.
    """
    try:
        stream.write(frame(token, approval))
        stream.flush()
    finally:
        stream.close()


def read(fd: int = 0, wait_s: float = WAIT_S) -> tuple[str | None, str | None]:
    """Server side: read the frame once.

    Returns `(token, approval)`. `(None, None)` means there is no channel (no
    pipe on `fd`) or the launcher closed it empty; `ChannelError` means the
    bytes were not a frame of this protocol. Either way `fd` is closed
    afterwards, so the channel cannot be read again.
    """
    if not is_pipe(fd):
        return None, None
    line = _read_line(fd, time.monotonic() + wait_s)
    close(fd)
    if not line:
        return None, None
    return _parse(line)


def close(fd: int = 0) -> None:
    """The channel dies with the read: nothing else spends it."""
    with contextlib.suppress(OSError):
        os.close(fd)


def _read_line(fd: int, deadline: float) -> bytes:
    """One line from `fd`, bounded: never more than a frame, never past `deadline`."""
    buffer = b""
    while b"\n" not in buffer and len(buffer) <= FRAME_LIMIT:
        if not _bytes_available(fd, deadline):
            break
        chunk = os.read(fd, FRAME_LIMIT + 1 - len(buffer))
        if not chunk:
            break
        buffer += chunk
    if len(buffer) > FRAME_LIMIT:
        raise ChannelError(
            f"el canal trae más de {FRAME_LIMIT} bytes: no es un marco de este protocolo"
        )
    return buffer.split(b"\n", 1)[0].strip()


def _bytes_available(fd: int, deadline: float) -> bool:
    """True when something can be read from `fd` before `deadline`."""
    if sys.platform == "win32":
        return _bytes_available_windows(fd, deadline)
    while True:
        restante = deadline - time.monotonic()
        if restante <= 0:
            return False
        listo, _, _ = select.select([fd], [], [], restante)
        if listo:
            return True


def _bytes_available_windows(fd: int, deadline: float) -> bool:
    """The Windows half: `PeekNamedPipe`, the only wait on a pipe `select` lacks."""
    if sys.platform != "win32":
        # POSIX never lands here. The guard is also what tells the type checker
        # that the ctypes and msvcrt names below are the Windows ones.
        return False
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
    ]
    kernel32.PeekNamedPipe.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(fd)
    while True:
        disponibles = wintypes.DWORD()
        listo = kernel32.PeekNamedPipe(
            handle, None, 0, None, ctypes.byref(disponibles), None
        )
        if listo and disponibles.value > 0:
            return True
        if not listo and ctypes.get_last_error() == _BROKEN_PIPE:
            # The launcher closed its end: what is left to read is the EOF.
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)


def _parse(line: bytes) -> tuple[str | None, str | None]:
    """The two credentials a frame carries, or the bare token of a hand-made line."""
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ChannelError(f"el canal no trae UTF-8: {e}") from e
    approval = ""
    if text.startswith(MARK + " "):
        try:
            carga = json.loads(text[len(MARK) + 1 :])
        except ValueError as e:
            raise ChannelError(f"el marco del canal no es JSON válido: {e}") from e
        if not isinstance(carga, dict):
            raise ChannelError("el marco del canal no es un objeto JSON")
        token = str(carga.get("token", ""))
        approval = str(carga.get("approval", ""))
    else:
        token = text
    token = token.strip()
    approval = approval.strip()
    if not token:
        return None, None
    return token, approval or None
