"""The probes of `process_probe` see what they are asked to watch.

The live tests assert that a secret is NOT on a server's command line: that only
means something if a value that IS there is found, and if a process that cannot
be read is an error instead of an empty, clean answer.
"""

import subprocess
import sys
import time

import pytest

from tests.multiagentg.process_probe import command_line, is_running

MARKER = "magpk_marker-that-must-be-seen"


def _waiting_child(*arguments: str) -> subprocess.Popen:
    """A child that lives until its standard input is closed."""
    return subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()", *arguments],
        stdin=subprocess.PIPE,
    )


def test_a_value_on_the_command_line_of_another_process_is_seen() -> None:
    with _waiting_child("--leaked", MARKER) as child:
        line = command_line(child.pid)
    assert MARKER in line
    assert "--leaked" in line


def test_a_process_that_cannot_be_read_is_an_error() -> None:
    with _waiting_child() as child:
        pass
    with pytest.raises(OSError):
        command_line(child.pid)


def test_a_live_process_is_running_until_it_exits() -> None:
    with _waiting_child() as child:
        assert is_running(child.pid, time.time())
    assert not is_running(child.pid, time.time())


def test_a_process_born_later_is_not_the_one_watched() -> None:
    with _waiting_child() as child:
        seen = is_running(child.pid, time.time() - 3600)
    # POSIX does not hand a freed PID out again at once, so it goes by the PID.
    assert seen is (sys.platform != "win32")
