"""Keeps a program and everything it launches together, on Linux.

Layer: infrastructure (2). It is the script `bounded_process` runs in between:

    python -I -S linux_supervisor.py <parent pid> <report fd> <program> <argument>...

A process that opens a session of its own leaves the group of the program, and
one whose parent exits is handed to the first process of the system: from the
outside, neither can be found again. So the program runs under this process,
which is its *subreaper*: whatever loses its parent below it becomes its own
child, wherever it went. When the program exits, or when this process is told to
end with `SIGTERM`, it ends all that is left and only then exits.

The system sends it that same signal if the thread that launched it dies, so a
`mag` that is killed leaves no search running.

The program gets the three standard streams and the exact environment this
process was given. Its exit code is this process's own (128 plus the number of
the signal that ended it). A program that cannot be launched is reported by the
number of its error in the descriptor `report fd`.

It is run by path, isolated and without site packages: it imports nothing of the
product.
"""

import ctypes
import os
import signal
import sys
import time

_PR_SET_PDEATHSIG = 1
_PR_SET_CHILD_SUBREAPER = 36

#: How long it insists on what does not end, such as a process stuck in a disk.
_INSIST_S = 3.0

#: What this process says when it is told to end: 128 plus the signal's number.
_TOLD_TO_END = 128 + signal.SIGTERM


def _given_environment() -> dict[bytes, bytes]:
    """The environment as it was given: Python may have added a locale to its own."""
    with open("/proc/self/environ", "rb") as given:
        pairs = given.read().split(b"\0")
    return {
        name: value
        for name, separator, value in (pair.partition(b"=") for pair in pairs)
        if separator
    }


def _parents() -> dict[int, int]:
    """The parent of every process there is."""
    found: dict[int, int] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as stat:
                # The name goes in parentheses and may hold spaces and parentheses.
                fields = stat.read().rpartition(b")")[2].split()
            found[int(entry)] = int(fields[1])
        except OSError, IndexError, ValueError:
            continue  # it ended while it was being read
    return found


def _descendants(root: int) -> set[int]:
    parents = _parents()
    below: set[int] = set()
    grown = True
    while grown:
        level = {
            pid
            for pid, parent in parents.items()
            if pid not in below and (parent == root or parent in below)
        }
        below |= level
        grown = bool(level)
    return below


def _collect(program: int) -> tuple[int | None, bool]:
    """Collect the children that have ended: the exit code of the program if it is
    one of them, and whether any child is left."""
    code = None
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return code, False
        if pid == 0:
            return code, True
        if pid == program:
            ended = os.waitstatus_to_exitcode(status)
            code = ended if ended >= 0 else 128 - ended


def _end_everything(program: int) -> None:
    """End every descendant. With no child left there is none: each one that lost
    its parent became a child of this process."""
    give_up = time.monotonic() + _INSIST_S
    while time.monotonic() < give_up:
        for pid in _descendants(os.getpid()):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError, PermissionError:
                continue
        if not _collect(program)[1]:
            return
        time.sleep(0.005)


def main(arguments: list[str]) -> int:
    parent, report, command = int(arguments[0]), int(arguments[1]), arguments[2:]
    awaited = {signal.SIGTERM, signal.SIGCHLD}
    for each in awaited:
        signal.signal(each, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_BLOCK, awaited)
    os.set_inheritable(report, False)
    prctl = ctypes.CDLL(None).prctl
    prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    prctl(_PR_SET_PDEATHSIG, int(signal.SIGTERM), 0, 0, 0)
    if os.getppid() != parent:
        return _TOLD_TO_END  # it died before the system was asked to say so
    try:
        program = os.posix_spawn(
            command[0],
            command,
            _given_environment(),
            setsigmask=[],
            setsigdef=[signal.SIGPIPE, signal.SIGXFSZ],
        )
    except OSError as error:
        os.write(report, str(error.errno).encode("ascii"))
        return 127
    code = None
    while code is None:
        if signal.sigwait(awaited) == signal.SIGTERM:
            code = _TOLD_TO_END
        else:
            code = _collect(program)[0]
    _end_everything(program)
    return code


if __name__ == "__main__":
    # Without the interpreter's own ending, which has nothing left to do here.
    os._exit(main(sys.argv[1:]))
