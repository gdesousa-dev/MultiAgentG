"""The record and the two locks of the per-user service (spec 028, R4 and R5).

The lock tests hold the lock from another process: it is what a second `mag`
is, and a lock another object of this same process holds proves less.
"""

import dataclasses
import json
import os
import sys
import threading
import uuid
from pathlib import Path

import pytest

from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.service import log, state
from tests.multiagentg.otra_instancia import retiene_el_candado
from tests.multiagentg.permisos_fichero import solo_del_dueno
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

RECORD = state.ServiceRecord(
    instance="0e4e2f8e-5a0f-4a53-9b5e-3f1f6d1f0a11",
    pid=4242,
    host="127.0.0.1",
    port=8082,
    created_at="2026-12-26T10:00:00+00:00",
    started_at="2026-12-26T10:00:05+00:00",
    start_identity="windows:133000000000000000",
)


def _written(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "daemon.json").read_text(encoding="utf-8"))


# --- The record --------------------------------------------------------------


def test_a_record_is_read_back_as_it_was_written(tmp_path: Path) -> None:
    state.write_record(tmp_path, RECORD)
    assert state.read_record(tmp_path) == RECORD


def test_the_record_holds_only_the_declared_fields(tmp_path: Path) -> None:
    state.write_record(tmp_path, RECORD)
    assert set(_written(tmp_path)) == {
        "version",
        "instance",
        "pid",
        "host",
        "port",
        "created_at",
        "started_at",
        "start_identity",
    }


def test_no_record_is_not_an_error(tmp_path: Path) -> None:
    assert state.read_record(tmp_path) is None


def test_the_write_is_atomic_and_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.write_record(tmp_path, RECORD)

    def broken(*_args: object) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(state.os, "replace", broken)
    with pytest.raises(OSError, match="no space"):
        state.write_record(tmp_path, dataclasses.replace(RECORD, pid=7))
    assert state.read_record(tmp_path) == RECORD
    assert [p.name for p in tmp_path.iterdir()] == ["daemon.json"]


def test_the_write_waits_for_a_reader_that_has_the_file_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses to replace a file while somebody reads it."""
    real, refusals = os.replace, [PermissionError("in use")] * 2

    def busy_twice(source: Path, target: Path) -> None:
        if refusals:
            raise refusals.pop()
        real(source, target)

    monkeypatch.setattr(state.os, "replace", busy_twice)
    state.write_record(tmp_path, RECORD)
    assert state.read_record(tmp_path) == RECORD


def test_the_record_belongs_to_its_owner_only(tmp_path: Path) -> None:
    state.write_record(tmp_path, RECORD)
    assert solo_del_dueno(tmp_path / "daemon.json")


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"version": True},
        {"instance": "not-a-uuid"},
        {"instance": RECORD.instance.upper()},
        {"pid": 0},
        {"pid": 1},
        {"pid": -5},
        {"pid": "4242"},
        {"pid": True},
        {"port": 0},
        {"port": 70000},
        {"host": "0.0.0.0"},
        {"host": "example.com"},
        {"created_at": "yesterday"},
        {"started_at": 5},
        {"start_identity": ""},
        {"token": "anything"},
    ],
    ids=str,
)
def test_an_invalid_record_is_refused_and_kept(tmp_path: Path, change: dict) -> None:
    """A pid of 0, 1 or below names a process group: it can never reach a signal."""
    state.write_record(tmp_path, RECORD)
    broken = json.dumps(_written(tmp_path) | change)
    (tmp_path / "daemon.json").write_text(broken, encoding="utf-8")
    with pytest.raises(state.StateError):
        state.read_record(tmp_path)
    assert (tmp_path / "daemon.json").read_text(encoding="utf-8") == broken


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"[]", b"\xff\xfe", b" " * 100_000],
    ids=["empty", "half", "list", "not-text", "huge"],
)
def test_a_file_that_is_not_a_record_is_refused(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "daemon.json").write_bytes(content)
    with pytest.raises(state.StateError):
        state.read_record(tmp_path)


def test_a_missing_field_is_refused(tmp_path: Path) -> None:
    state.write_record(tmp_path, RECORD)
    half = _written(tmp_path)
    del half["start_identity"]
    (tmp_path / "daemon.json").write_text(json.dumps(half), encoding="utf-8")
    with pytest.raises(state.StateError):
        state.read_record(tmp_path)


def test_the_other_accesses_wait_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two processes keep these files: a command and the worker."""
    state.write_record(tmp_path, RECORD)
    refusals = [PermissionError("in use")] * 2
    real = Path.unlink

    def busy_twice(path: Path, missing_ok: bool = False) -> None:
        if refusals:
            raise refusals.pop()
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", busy_twice)
    state.remove_record(tmp_path, RECORD)
    assert state.read_record(tmp_path) is None


def test_a_record_that_cannot_be_opened_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state, "_INSIST_S", 0.0)
    (tmp_path / "daemon.json").mkdir()
    with pytest.raises(state.StateError):
        state.read_record(tmp_path)


def test_only_the_named_record_is_removed(tmp_path: Path) -> None:
    newer = dataclasses.replace(RECORD, pid=99)
    state.write_record(tmp_path, newer)
    state.remove_record(tmp_path, RECORD)
    assert state.read_record(tmp_path) == newer
    state.remove_record(tmp_path, newer)
    assert state.read_record(tmp_path) is None
    state.remove_record(tmp_path, newer)


# --- The locks ---------------------------------------------------------------


def test_the_lifetime_lock_is_the_one_the_doctor_looks_at(tmp_path: Path) -> None:
    lock = state.lifetime_lock(tmp_path)
    assert lock.acquire()
    try:
        assert doctor.check_lock(tmp_path).status is doctor.Status.WARN
    finally:
        lock.release()
    assert doctor.check_lock(tmp_path).status is doctor.Status.OK


def test_a_lifetime_lock_of_another_process_is_seen_and_not_taken(
    tmp_path: Path,
) -> None:
    with retiene_el_candado(tmp_path / "mag.lock"):
        assert state.lifetime_lock_held(tmp_path, patience_s=0.0) is True
        assert state.lifetime_lock(tmp_path).acquire() is False
    assert state.lifetime_lock_held(tmp_path) is False


def test_asking_leaves_the_lifetime_lock_free(tmp_path: Path) -> None:
    assert state.lifetime_lock_held(tmp_path) is False
    lock = state.lifetime_lock(tmp_path)
    assert lock.acquire()
    lock.release()


def test_the_two_locks_do_not_block_each_other(tmp_path: Path) -> None:
    with retiene_el_candado(tmp_path / "mag.lock"), state.operation(tmp_path):
        assert state.lifetime_lock_held(tmp_path, patience_s=0.0) is True


def test_two_state_folders_do_not_interfere(tmp_path: Path) -> None:
    one, other = tmp_path / "one", tmp_path / "other"
    with state.operation(one), state.operation(other, timeout_s=0.0):
        assert state.lifetime_lock_held(other) is False


def test_an_operation_waits_for_the_one_in_progress(tmp_path: Path) -> None:
    order: list[str] = []
    started = threading.Event()

    def second() -> None:
        started.set()
        with state.operation(tmp_path, timeout_s=PLAZO_HOLGADO_S):
            order.append("second")

    with state.operation(tmp_path):
        thread = threading.Thread(target=second)
        thread.start()
        assert started.wait(PLAZO_HOLGADO_S)
        order.append("first")
    thread.join(PLAZO_HOLGADO_S)
    assert order == ["first", "second"]


def test_an_operation_that_never_ends_is_an_error(tmp_path: Path) -> None:
    with (
        retiene_el_candado(tmp_path / "service.lock"),
        pytest.raises(state.StateError, match="in progress"),
        state.operation(tmp_path, timeout_s=0.0),
    ):
        pytest.fail("the operation lock was taken twice")


def test_an_operation_that_fails_frees_its_lock(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError), state.operation(tmp_path):
        raise ZeroDivisionError
    with state.operation(tmp_path, timeout_s=0.0):
        pass


def test_a_lock_the_system_refuses_is_a_state_error(tmp_path: Path) -> None:
    (tmp_path / "service.lock").mkdir()
    (tmp_path / "mag.lock").mkdir()
    with pytest.raises(state.StateError), state.operation(tmp_path, timeout_s=0.0):
        pytest.fail("a folder was locked")
    with pytest.raises(state.StateError):
        state.lifetime_lock_held(tmp_path, patience_s=0.0)


def test_nobody_else_can_open_what_the_service_creates(tmp_path: Path) -> None:
    """A028-security-03: with the usual umask another account could hold the two
    locks, and no command of the owner went on; or read the log."""
    folder = tmp_path / "state"
    previous = os.umask(0o022)
    try:
        with state.operation(folder):
            assert state.lifetime_lock_held(folder) is False
        # One of an earlier version, or of the doctor.
        (folder / "mag.lock").chmod(0o644)
        lock = state.lifetime_lock(folder)
        assert lock.acquire()
        lock.release()
        file = log.LogFile(state.log_file(folder))
        file.add(b"a line")
    finally:
        os.umask(previous)
    created = [folder / "service.lock", folder / "mag.lock", file.path]
    assert all(solo_del_dueno(path) for path in created)
    if sys.platform != "win32":
        # On Windows the folder of the user is what keeps others out.
        assert folder.stat().st_mode & 0o777 == 0o700
        assert file.path.parent.stat().st_mode & 0o777 == 0o700


def test_the_platform_under_test_is_the_real_one() -> None:
    """The same module runs on Windows in CI and on Linux for the receipt."""
    assert sys.platform in ("win32", "linux")
    assert str(uuid.UUID(RECORD.instance)) == RECORD.instance
