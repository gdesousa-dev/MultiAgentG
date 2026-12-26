"""An exclusive advisory lock on a file, between processes and between objects.

What is on disk is shared with other installed versions: on Windows the lock covers
the first byte of the file and an empty file gets one NUL byte; elsewhere it is an
exclusive `flock` on the file. The operating system frees it if the holder dies,
and the file itself stays.
"""

import os
import sys
import time
from pathlib import Path
from types import TracebackType
from typing import Self

if sys.platform == "win32":
    import msvcrt

    def _try_lock(descriptor: int) -> bool:
        try:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        except PermissionError:
            return False
        # Only now: the byte cannot be written while another program holds it,
        # even when the file is still empty.
        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\0")
        return True

    def _unlock(descriptor: int) -> None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(descriptor: int) -> bool:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


class InterprocessFileLock:
    """The lock of one file. As a context manager, it waits until it has it."""

    def __init__(self, path: Path) -> None:
        self._path = path
        #: Open exactly while the lock is held.
        self._descriptor: int | None = None

    def acquire(
        self,
        *,
        wait: bool = False,
        timeout: float | None = None,
        poll_interval: float = 0.05,
    ) -> bool:
        """Takes the lock and says whether it is held.

        With `wait`, keeps trying until it succeeds or `timeout` seconds pass.
        """
        if timeout is not None and timeout < 0:
            raise ValueError(f"timeout must not be negative: {timeout}")
        if self._descriptor is not None:
            return True
        self._path.parent.mkdir(parents=True, exist_ok=True)
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._attempt():
            if not wait:
                return False
            pause = poll_interval
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                pause = min(pause, left)
            time.sleep(pause)
        return True

    def release(self) -> None:
        descriptor, self._descriptor = self._descriptor, None
        if descriptor is None:
            return
        try:
            _unlock(descriptor)
        finally:
            os.close(descriptor)

    def _attempt(self) -> bool:
        descriptor = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o666)
        try:
            locked = _try_lock(descriptor)
        except BaseException:
            os.close(descriptor)
            raise
        if locked:
            self._descriptor = descriptor
        else:
            os.close(descriptor)
        return locked

    def __enter__(self) -> Self:
        self.acquire(wait=True)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()
