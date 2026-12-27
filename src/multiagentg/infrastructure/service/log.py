"""The log of the service: what its worker prints, bounded and without credentials.

A detached worker has no terminal, so its two output streams end in
`logs/service.log`, next to the runs `mag logs` reads. Nobody watches that file
and `mag logs export` packs it, hence the two limits here: it rotates at the size
of any other log of the product, and a line reaches the disk only after the
session's own credentials and any known credential shape are out of it.
"""

import atexit
import contextlib
import io
import os
import shutil
import sys
import threading
from collections.abc import Buffer, Iterable
from pathlib import Path

from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure.logs import bitacora
from multiagentg.infrastructure.service.state import keep_private

#: A line longer than this is left out whole: cutting it could leave half a
#: credential, which nothing recognises.
LINE_LIMIT = 65_536

#: What a failed start may quote of the log.
REASON_LIMIT = 300
_TAIL_BYTES = 16_384


def redacted(line: str, secrets: Iterable[str]) -> str:
    """`line` without the given values, and without anything shaped as a credential."""
    for secret in secrets:
        line = line.replace(secret, "[redacted]")
    kinds = hallazgos(line)
    return f"[redacted: {', '.join(kinds)}]" if kinds else line


def rotate(path: Path, limit: int | None = None) -> None:
    """Move an oversized log to `.log.1` by copy.

    By copy and not by name: on Windows a file that another process has open,
    here the predecessor of a relay, cannot be renamed.
    """
    top = bitacora.limites()[0] if limit is None else limit
    with contextlib.suppress(OSError):
        if path.stat().st_size > top:
            shutil.copyfile(path, keep_private(path.with_suffix(".log.1")))
            os.truncate(path, 0)


class LogFile:
    """The file both streams end in, and the values that must not reach it."""

    def __init__(self, path: Path, limit: int | None = None) -> None:
        self.path = path
        self._limit = limit
        self._secrets: set[str] = set()
        self._lock = threading.Lock()

    def hide(self, *secrets: str | None) -> None:
        with self._lock:
            self._secrets.update(secret for secret in secrets if secret)

    def add(self, line: bytes) -> None:
        text = line.decode("utf-8", errors="replace").rstrip("\r")
        # A log that cannot be written must not stop the server.
        with self._lock, contextlib.suppress(OSError):
            clean = redacted(text, self._secrets)
            with open(keep_private(self.path), "ab") as file:
                file.write(clean.encode("utf-8", errors="replace") + b"\n")
            rotate(self.path, self._limit)


class LineSink(io.BufferedIOBase):
    """The binary side of one stream: it hands over whole lines and nothing less."""

    def __init__(self, file: LogFile) -> None:
        self._file = file
        self._pending = b""
        self._dropping = False
        self._lock = threading.RLock()

    @property
    def name(self) -> str:
        return str(self._file.path)

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        """The process's own error output, for whoever hands it to a child."""
        return 2

    def write(self, data: Buffer, /) -> int:
        chunk = bytes(data)
        with self._lock:
            *lines, self._pending = (self._pending + chunk).split(b"\n")
            for line in lines:
                self._line(line)
            if len(self._pending) > LINE_LIMIT:
                self._line(self._pending)
                self._pending = b""
                self._dropping = True
        return len(chunk)

    def drain(self) -> None:
        """Hand over a last line that never got its newline."""
        with self._lock:
            if self._pending:
                self._line(self._pending)
                self._pending = b""

    def _line(self, line: bytes) -> None:
        if self._dropping:
            self._dropping = False
            return
        too_long = len(line) > LINE_LIMIT
        self._file.add(b"[a line that was too long is left out]" if too_long else line)


def redirect_output(path: Path) -> LogFile:
    """From here on, everything this process prints goes to the log at `path`.

    The two descriptors the launcher opened end in the null device: what writes
    to them directly, a child or a library, cannot be cleaned on its way.
    """
    file = LogFile(keep_private(path))
    streams = []
    for previous in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            previous.flush()
        sink = LineSink(file)
        atexit.register(sink.drain)
        streams.append(
            io.TextIOWrapper(
                sink, encoding="utf-8", errors="replace", write_through=True
            )
        )
    sys.stdout, sys.stderr = streams
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
    finally:
        os.close(null)
    return file


def failure_reason(path: Path, start: int, secrets: Iterable[str], ended: bool) -> str:
    """One clean line about why a worker failed, from what it wrote after `start`.

    The last line that speaks of an error, because a server that cannot serve
    still says goodbye politely afterwards. Without one, the last line of a
    worker that ended by itself; one that was only slow has nothing to explain.
    """
    try:
        with open(path, "rb") as file:
            size = file.seek(0, os.SEEK_END)
            begin = start if start <= size else 0
            file.seek(max(begin, size - _TAIL_BYTES))
            text = file.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    telling = [line for line in lines if "error" in line.lower()]
    if ended and not telling:
        telling = lines
    return one_line(redacted(telling[-1], secrets)) if telling else ""


def one_line(text: str) -> str:
    """`text` as one bounded line that cannot drive a terminal."""
    clean = "".join(c if c.isprintable() else " " for c in text)
    return " ".join(clean.split())[:REASON_LIMIT]
