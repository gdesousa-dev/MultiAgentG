"""The child processes that must not outlive the interpreter.

Kept in memory, per process: whatever is still registered when the interpreter
exits is killed. Safe to use from several threads.
"""

import atexit
import os
import signal
import subprocess
import sys
import threading
from contextlib import suppress

_TASKKILL_TIMEOUT_SECONDS = 15

_pids: set[int] = set()
# Reentrant: registering arms the exit handler while holding it.
_guard = threading.RLock()
_armed = False


def ensure_atexit_registered() -> None:
    """Arranges, once, that the registered processes die with the interpreter."""
    global _armed
    with _guard:
        if not _armed:
            atexit.register(kill_all_best_effort)
            _armed = True


def register_pid(pid: int) -> None:
    with _guard:
        _pids.add(pid)
        ensure_atexit_registered()


def unregister_pid(pid: int) -> None:
    with _guard:
        _pids.discard(pid)


def kill_pid_tree_best_effort(pid: int) -> None:
    """Kills the process; on Windows, by force and with all that descends from it.

    Elsewhere it is asked with `SIGTERM`. A process that is gone is not an error.
    """
    # Zero and below name groups of processes, our own among them.
    if pid <= 0:
        return
    with suppress(OSError, subprocess.TimeoutExpired):
        if sys.platform == "win32":
            # By full path, so that a program of the same name in the current
            # folder is never run instead.
            system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
            subprocess.run(
                [
                    os.path.join(system_root, "System32", "taskkill.exe"),
                    "/F",
                    "/T",
                    "/PID",
                    str(pid),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_TASKKILL_TIMEOUT_SECONDS,
                check=False,
            )
        else:
            os.kill(pid, signal.SIGTERM)


def kill_all_best_effort() -> None:
    """Kills every registered process and forgets it."""
    with _guard:
        doomed = tuple(_pids)
        _pids.clear()
    for pid in doomed:
        kill_pid_tree_best_effort(pid)
