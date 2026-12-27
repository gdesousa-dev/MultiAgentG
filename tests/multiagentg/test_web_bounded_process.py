"""One child process with a wall, capped output and no survivors, with real children.

Whether a process is gone is read from a socket it keeps open to the test: when
it dies, the system closes it. No process list is consulted and nothing sleeps.
"""

import os
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from multiagentg.infrastructure.web import bounded_process
from multiagentg.infrastructure.web.bounded_process import (
    OutputOverflow,
    ProcessTimedOut,
)
from tests.multiagentg.plazos import PLAZO_PROCESO_S, RETENCION_S

#: A process that connects to the test, says so and then stays until the test
#: lets go of the line: one that escapes does not outlive the test either.
STAYS = """
import socket, sys
line = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
print("x", flush=True)
line.recv(1)
"""

#: A process that launches `STAYS` with its own error output, waits for it to be
#: up, answers, and then does what it was asked: exit, or stay too. `detached`
#: gives it a session (or a console) of its own, as a helper that means to stay.
LAUNCHES = """
import subprocess, sys, time
apart = sys.argv[4] == "detached"
nested = subprocess.Popen(
    [sys.executable, "-I", "-c", sys.argv[2], sys.argv[1]],
    stdout=subprocess.PIPE,
    start_new_session=apart,
    creationflags=0x8 if apart and sys.platform == "win32" else 0,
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


@pytest.mark.parametrize("given", [{}, {"LC_ALL": "C", "ODD": "a=b\nc", "EMPTY": ""}])
def test_nothing_is_added_to_the_environment_on_the_way(given):
    """Python adds a locale to its own environment, and one may be in between."""
    system = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
    reads = (
        "import os\n"
        "print(sorted(x.decode() for x in open('/proc/self/environ', 'rb').read()"
        ".split(b'\\0') if x) if os.path.exists('/proc/self/environ') else "
        "sorted(f'{k}={v}' for k, v in os.environ.items() if k != '__PYVENV_LAUNCHER__'))"
    )
    finished = _run(reads, environment=system | given)
    assert finished.stdout.decode().strip() == str(
        sorted(f"{name}={value}" for name, value in (system | given).items())
    )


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


@pytest.fixture(params=["attached", "detached"])
def bond(request) -> str:
    return request.param


def test_what_the_child_leaves_behind_ends_with_it(nested, bond):
    """The child answers and exits; its own child still holds its error output."""
    finished = _run(LAUNCHES, nested.port, STAYS, "exit", bond)
    assert finished.code == 0
    assert finished.stdout.strip() == b"answer"
    assert nested.is_gone()


def test_the_child_runs_nothing_before_it_is_held(nested, monkeypatch):
    """However late it is held, what it launches cannot escape (A021-03)."""
    real = bounded_process._hold

    def late(process):
        if sys.platform == "win32":
            time.sleep(3)
            assert not nested.is_up()
        return real(process)

    monkeypatch.setattr(bounded_process, "_hold", late)
    finished = _run(LAUNCHES, nested.port, STAYS, "exit", "detached")
    assert finished.stdout.strip() == b"answer"
    assert nested.is_gone()


def test_a_child_that_cannot_be_held_does_not_run(tmp_path, monkeypatch):
    started = []

    def refused(process):
        started.append(process)
        raise OSError("no job")

    monkeypatch.setattr(bounded_process, "_hold", refused)
    with pytest.raises(OSError, match="no job"):
        _run("import time; time.sleep(100000)")
    assert started[0].poll() is not None


def test_what_a_killed_mag_was_running_ends_with_it(nested):
    """The process that calls `run` dies without a chance to clean up."""
    caller = (
        "import os, sys\n"
        "from multiagentg.infrastructure.web import bounded_process\n"
        "bounded_process.run([sys.executable, '-I', '-c', *sys.argv[1:]], stdin=b'',\n"
        "    env=dict(os.environ), cwd=os.getcwd(), seconds=100000.0,\n"
        "    max_stdout=9, max_stderr=9)\n"
    )
    arguments = [LAUNCHES, nested.port, STAYS, "stay", "detached"]
    source = Path(bounded_process.__file__).parents[3]
    with subprocess.Popen(
        [sys.executable, "-c", caller, *arguments],
        env=os.environ | {"PYTHONPATH": str(source)},
    ) as mag:
        until = time.monotonic() + PLAZO_PROCESO_S
        while not nested.is_up() and time.monotonic() < until:
            time.sleep(0.05)
        mag.kill()
    assert nested.is_gone()


def test_an_output_somebody_else_holds_does_not_lose_the_answer(monkeypatch):
    """Both readers share one short wait, and what was read is the answer."""
    waited: list[float] = []
    readers: list[Stuck] = []
    let_go = threading.Event()

    class Stuck(bounded_process._Reader):
        def run(self) -> None:
            readers.append(self)
            super().run()
            let_go.wait()

        def join(self, timeout: float | None = None) -> None:
            assert timeout is not None
            waited.append(timeout)
            super().join(timeout)

    monkeypatch.setattr(bounded_process, "_Reader", Stuck)
    monkeypatch.setattr(bounded_process, "_GRACE_S", 1.0)
    finished = _run("print('answer')")
    let_go.set()
    for reader in readers:
        threading.Thread.join(reader)
        reader._pipe.close()
    assert finished.stdout.strip() == b"answer"
    first, second = waited
    assert first > 0
    assert second == 0


@pytest.mark.parametrize(
    "folder", ["R&D", "a^b", "a(b)", "a b", "R & D", "50%", "a;b,c"]
)
def test_a_program_in_a_folder_with_signs_is_launched(folder, tmp_path):
    """`cmd.exe` reads the path of a batch file again (A021-07)."""
    place = tmp_path / folder
    place.mkdir()
    if sys.platform == "win32":
        program = place / "program.cmd"
        program.write_text(f'@"{sys.executable}" -I "%~dp0program.py" %*\n')
    else:
        program = place / "program"
        program.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -I "${{0%/*}}/program.py" "$@"\n'
        )
        program.chmod(0o755)
    (place / "program.py").write_text("import sys; print(sys.argv[1:])")
    arguments = ["", '{"a":true}', "two words", "mcp__*"]
    finished = bounded_process.run(
        [str(program), *arguments],
        stdin=b"",
        env=dict(os.environ),
        cwd=str(tmp_path),
        seconds=PLAZO_PROCESO_S,
        max_stdout=1024,
        max_stderr=1024,
    )
    assert finished.stdout.decode().strip() == str(arguments), finished.stderr


def test_past_the_wall_the_whole_tree_ends(nested, bond, monkeypatch):
    """The clock jumps past the deadline once the whole tree is up."""
    started = time.monotonic()

    def clock() -> float:
        if nested.is_up() or time.monotonic() - started > PLAZO_PROCESO_S:
            return 1000.0
        return 0.0

    monkeypatch.setattr(bounded_process, "time", SimpleNamespace(monotonic=clock))
    with pytest.raises(ProcessTimedOut):
        _run(LAUNCHES, nested.port, STAYS, "stay", bond, seconds=100.0)
    assert nested.is_gone()
