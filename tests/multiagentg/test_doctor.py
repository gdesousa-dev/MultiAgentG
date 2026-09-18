"""Tests for the environment self-check."""


import os
import socket
import sys

import pytest

from multiagentg.infrastructure import doctor


@pytest.fixture
def free_port() -> int:
    """Reserve an ephemeral port and release it for the test to reuse."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def busy_port() -> int:
    """Hold an ephemeral port open for the duration of the test."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        yield holder.getsockname()[1]


def test_check_python_passes_on_a_supported_interpreter() -> None:
    result = doctor.check_python()
    assert sys.version_info[:2] >= doctor.MIN_PYTHON
    assert result.status is doctor.Status.OK
    assert str(sys.version_info[0]) in result.detail


def test_check_port_reports_a_free_port(free_port: int) -> None:
    result = doctor.check_port(free_port)
    assert result.status is doctor.Status.OK
    assert str(free_port) in result.detail


def test_check_port_reports_a_taken_port(busy_port: int) -> None:
    result = doctor.check_port(busy_port)
    assert result.status is doctor.Status.FAIL
    assert result.hint  # an actionable hint must accompany a failure


def test_check_state_dir_creates_and_probes_the_directory(tmp_path) -> None:
    target = tmp_path / "nested" / "state"
    result = doctor.check_state_dir(target)
    assert result.status is doctor.Status.OK
    assert target.is_dir()
    # The write probe must not survive the check.
    assert not (target / ".write-probe").exists()


def test_check_state_dir_fails_on_an_unwritable_parent(tmp_path) -> None:
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")
    result = doctor.check_state_dir(blocker / "child")
    assert result.status is doctor.Status.FAIL


def test_check_lock_is_available_on_a_clean_directory(tmp_path) -> None:
    result = doctor.check_lock(tmp_path)
    assert result.status is doctor.Status.OK


@pytest.mark.skipif(os.name == "nt", reason="msvcrt locking is not fd-scoped")
def test_check_lock_warns_when_another_instance_holds_it(tmp_path) -> None:
    # A second descriptor on the same file is how a real second process looks
    # from here, so this exercises the contention branch.
    path = tmp_path / "mag.lock"
    # POSIX only; the test is skipped on Windows.
    import fcntl

    holder = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = doctor.check_lock(tmp_path)
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        os.close(holder)
    assert result.status is doctor.Status.WARN
    assert "mag stop" in result.hint


def test_check_agents_never_fails(tmp_path) -> None:
    # A fresh install legitimately has no coding agent; that is a warning,
    # never a hard failure, so `doctor` stays usable in CI.
    result = doctor.check_agents()
    assert result.status in {doctor.Status.OK, doctor.Status.WARN}


def test_exit_code_is_zero_without_failures() -> None:
    checks = (
        doctor.Check("a", doctor.Status.OK, ""),
        doctor.Check("b", doctor.Status.WARN, ""),
        doctor.Check("c", doctor.Status.SKIP, ""),
    )
    assert doctor.exit_code(checks) == 0


def test_exit_code_is_one_on_any_failure() -> None:
    checks = (
        doctor.Check("a", doctor.Status.OK, ""),
        doctor.Check("b", doctor.Status.FAIL, ""),
    )
    assert doctor.exit_code(checks) == 1


def test_render_includes_the_hint_only_when_present() -> None:
    bare = doctor.Check("x", doctor.Status.OK, "detalle").render()
    assert "->" not in bare

    hinted = doctor.Check("x", doctor.Status.FAIL, "detalle", hint="arregla esto").render()
    assert "arregla esto" in hinted


def test_run_all_returns_every_check_in_order(free_port: int, tmp_path) -> None:
    checks = doctor.run_all(port=free_port, state_dir=tmp_path)
    names = [c.name for c in checks]
    assert names == ["python", "puerto", "estado", "instancia", "agentes", "ollama"]
    assert doctor.exit_code(checks) == 0
