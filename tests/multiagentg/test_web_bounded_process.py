"""One child process with a wall, capped output and no survivors, with real children.

Whether a process is gone is read from a socket it keeps open to the test: when
it dies, the system closes it. No process list is consulted and nothing sleeps.
"""

import os
import select
import socket
import sys
import time
from types import SimpleNamespace
from typing import Any

import pytest

from multiagentg.infrastructure.web import bounded_process
from multiagentg.infrastructure.web.bounded_process import (
    OutputOverflow,
    ProcessTimedOut,
)
from tests.multiagentg.plazos import PLAZO_PROCESO_S, RETENCION_S

#: A process that connects to the test, says so and then stays for ever.
STAYS = """
import socket, sys, time
line = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
print("x", flush=True)
time.sleep(100000)
"""

#: A process that launches `STAYS` with its own error output, waits for it to be
#: up, answers, and then does what it was asked: exit, or stay too.
LAUNCHES = """
import subprocess, sys, time
nested = subprocess.Popen(
    [sys.executable, "-I", "-c", sys.argv[2], sys.argv[1]], stdout=subprocess.PIPE
)
nested.stdout.read(1)
print("answer", flush=True)
if sys.argv[3] == "stay":
    time.sleep(100000)
sys.stdout.flush()
import os
os._exit(0)
"""


def _run(code, *arguments, environment=None, **changes):
    options: dict[str, Any] = {
        "stdin": b"",
        "env": dict(os.environ) if environment is None else environment,
        "cwd": os.getcwd(),
        "seconds": PLAZO_PROCESO_S,
        "max_stdout": 1024,
        "max_stderr": 1024,
    } | changes
    return bounded_process.run(
        [sys.executable, "-I", "-c", code, *arguments], **options
    )


def test_the_input_the_folder_and_both_outputs_are_the_callers(tmp_path):
    finished = _run(
        "import os, sys\n"
        "sys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])\n"
        "sys.stderr.write(os.path.basename(os.getcwd()))\n"
        "sys.exit(7)",
        stdin=b"abc\xff",
        cwd=str(tmp_path),
    )
    assert finished.code == 7
    assert finished.stdout == b"\xffcba"
    assert finished.stderr == tmp_path.name.encode()


def test_the_child_has_the_environment_it_was_given_and_no_other(monkeypatch):
    monkeypatch.setenv("MAG_SENTINEL", "never")
    environment = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}
    finished = _run(
        "import os; print(os.environ.get('MAG_SENTINEL'), os.environ['MAG_GIVEN'])",
        environment=environment | {"MAG_GIVEN": "yes"},
    )
    assert finished.stdout.split() == [b"None", b"yes"]


def test_an_input_nobody_reads_and_full_pipes_block_nobody():
    """More than a pipe holds in the three directions at once."""
    plenty = 1024 * 1024
    finished = _run(
        f"import sys\n"
        f"sys.stderr.buffer.write(b'e' * {plenty})\n"
        f"sys.stdout.buffer.write(b'o' * {plenty})",
        stdin=b"i" * plenty,
        max_stdout=plenty,
        max_stderr=plenty,
    )
    assert finished.code == 0
    assert len(finished.stdout) == len(finished.stderr) == plenty


@pytest.mark.parametrize("output", ["stdout", "stderr"])
def test_one_byte_past_the_cap_ends_the_child(output):
    writes = (
        "import sys, time\n"
        f"sys.{output}.buffer.write(b'x' * int(sys.argv[1]))\n"
        f"sys.{output}.flush()\n"
    )
    assert getattr(_run(writes, "1024"), output) == b"x" * 1024
    with pytest.raises(OutputOverflow):
        _run(writes + "time.sleep(100000)", "1025")


def test_a_program_that_is_not_there_is_the_error_of_the_system(tmp_path):
    with pytest.raises(OSError):
        bounded_process.run(
            [str(tmp_path / "nothing")],
            stdin=b"",
            env={},
            cwd=str(tmp_path),
            seconds=PLAZO_PROCESO_S,
            max_stdout=1,
            max_stderr=1,
        )


class _Nested:
    """The connection the process launched by the child keeps open while it lives."""

    def __init__(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = str(self.server.getsockname()[1])
        self.line: socket.socket | None = None

    def is_up(self) -> bool:
        if self.line is None and select.select([self.server], [], [], 0)[0]:
            self.line, _ = self.server.accept()
            self.line.settimeout(RETENCION_S)
        return self.line is not None

    def is_gone(self) -> bool:
        assert self.is_up()
        assert self.line is not None
        try:
            return self.line.recv(1) == b""  # nothing is ever sent
        except ConnectionError:
            return True

    def close(self) -> None:
        self.server.close()
        if self.line is not None:
            self.line.close()


@pytest.fixture
def nested():
    one = _Nested()
    yield one
    one.close()


def test_what_the_child_leaves_behind_ends_with_it(nested):
    """The child answers and exits; its own child still holds its error output."""
    finished = _run(LAUNCHES, nested.port, STAYS, "exit")
    assert finished.code == 0
    assert finished.stdout.strip() == b"answer"
    assert nested.is_gone()


def test_past_the_wall_the_whole_tree_ends(nested, monkeypatch):
    """The clock jumps past the deadline once the whole tree is up."""
    started = time.monotonic()

    def clock() -> float:
        if nested.is_up() or time.monotonic() - started > PLAZO_PROCESO_S:
            return 1000.0
        return 0.0

    monkeypatch.setattr(bounded_process, "time", SimpleNamespace(monotonic=clock))
    with pytest.raises(ProcessTimedOut):
        _run(LAUNCHES, nested.port, STAYS, "stay", seconds=100.0)
    assert nested.is_gone()
