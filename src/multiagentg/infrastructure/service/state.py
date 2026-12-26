"""What the per-user service keeps in the state folder: one record, two locks.

`daemon.json` names the worker that is serving and holds no credential. A record
that is not exactly what this module writes is an error and never a guess: the
pid in it ends in a signal, and 0, 1 or a negative one names a group of
processes that has nothing to do with this product.

`mag.lock` is held by whoever serves the folder, for as long as it serves it,
the service and a foreground `mag server` alike; it is the lock `mag doctor` and
`mag uninstall` already look at. `service.lock` is held by one lifecycle command
while it works, so that no other one reads or signals halfway through.
"""

import contextlib
import json
import os
import time
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.runner import InterprocessFileLock

RECORD_NAME = "daemon.json"
LIFETIME_LOCK_NAME = "mag.lock"
OPERATION_LOCK_NAME = "service.lock"

SCHEMA_VERSION = 1

#: Far above a record, which is under 400 bytes.
_RECORD_LIMIT = 65_536

#: How long a write insists while a reader has the file open: Windows refuses to
#: replace it then.
_REPLACE_WAIT_S = 5.0

#: How long a command waits for the one in progress. The longest is a restart by
#: relay: 60 s for the predecessor, plus the boot of a whole server.
OPERATION_WAIT_S = 300.0

#: `mag doctor` takes `mag.lock` for an instant to look at it. A holder that
#: outlasts this wait is a server.
PROBE_PATIENCE_S = 1.0


class ServiceError(RuntimeError):
    """A lifecycle command that could not do its job; the text is for the user."""


class StateError(ServiceError):
    """The state on disk cannot be read, or cannot be trusted."""


@dataclass(frozen=True, slots=True)
class ServiceRecord:
    """The worker that serves a state folder.

    `instance` is the logical service, which a restart by relay keeps;
    `start_identity` is what tells this process from a later one with its pid.
    """

    instance: str
    pid: int
    host: str
    port: int
    created_at: str
    started_at: str
    start_identity: str


_FIELDS = {"version", *ServiceRecord.__dataclass_fields__}


def is_instance(value: object) -> bool:
    """Whether `value` is the canonical text of a UUID, as `start` writes it."""
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _is_loopback(value: object) -> bool:
    try:
        return isinstance(value, str) and ip_address(value).is_loopback
    except ValueError:
        return False


def _is_timestamp(value: object) -> bool:
    try:
        return isinstance(value, str) and bool(datetime.fromisoformat(value))
    except ValueError:
        return False


def _whole(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _parse(data: Any) -> ServiceRecord | None:
    if not isinstance(data, dict) or set(data) != _FIELDS:
        return None
    valid = (
        _whole(data["version"], SCHEMA_VERSION, SCHEMA_VERSION)
        and is_instance(data["instance"])
        and _whole(data["pid"], 2, 2**32 - 1)
        and _is_loopback(data["host"])
        and _whole(data["port"], 1, 65535)
        and _is_timestamp(data["created_at"])
        and _is_timestamp(data["started_at"])
        and isinstance(data["start_identity"], str)
        and bool(data["start_identity"])
    )
    if not valid:
        return None
    return ServiceRecord(**{key: data[key] for key in data if key != "version"})


def read_record(state: Path) -> ServiceRecord | None:
    """The record, or None when there is none; `StateError` for anything else."""
    try:
        with open(state / RECORD_NAME, "rb") as file:
            content = file.read(_RECORD_LIMIT + 1)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"{RECORD_NAME} cannot be read: {exc.strerror}") from exc
    record = None
    if len(content) <= _RECORD_LIMIT:
        with contextlib.suppress(ValueError, RecursionError):
            record = _parse(json.loads(content))
    if record is None:
        raise StateError(f"{RECORD_NAME} is not a valid service record")
    return record


def write_record(state: Path, record: ServiceRecord) -> None:
    """Publish `record` in one step, readable by its owner only."""
    target = state / RECORD_NAME
    temporary = state / f"{RECORD_NAME}.{os.getpid()}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump({"version": SCHEMA_VERSION, **asdict(record)}, file, indent=2)
        _replace(temporary, target)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def _replace(source: Path, target: Path) -> None:
    deadline = time.monotonic() + _REPLACE_WAIT_S
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def remove_record(state: Path, record: ServiceRecord) -> None:
    """Remove the record if it is still this one: a newer one is not ours to take."""
    if read_record(state) != record:
        return
    try:
        (state / RECORD_NAME).unlink(missing_ok=True)
    except OSError as exc:
        raise StateError(f"{RECORD_NAME} cannot be removed: {exc.strerror}") from exc


def lifetime_lock(state: Path) -> InterprocessFileLock:
    """The lock of the server of this folder, not taken yet."""
    return InterprocessFileLock(state / LIFETIME_LOCK_NAME)


def lifetime_lock_held(state: Path, patience_s: float = PROBE_PATIENCE_S) -> bool:
    """Whether some process is serving this folder right now."""
    lock = lifetime_lock(state)
    try:
        if not lock.acquire(wait=True, timeout=patience_s):
            return True
        lock.release()
    except OSError as exc:
        raise StateError(
            f"{LIFETIME_LOCK_NAME} cannot be checked: {exc.strerror}"
        ) from exc
    return False


@contextlib.contextmanager
def operation(state: Path, timeout_s: float = OPERATION_WAIT_S) -> Iterator[None]:
    """The block runs with no other lifecycle command of this folder at work."""
    lock = InterprocessFileLock(state / OPERATION_LOCK_NAME)
    try:
        taken = lock.acquire(wait=True, timeout=timeout_s)
    except OSError as exc:
        raise StateError(
            f"{OPERATION_LOCK_NAME} cannot be taken: {exc.strerror}"
        ) from exc
    if not taken:
        raise StateError("another service command is still in progress")
    try:
        yield
    finally:
        lock.release()
