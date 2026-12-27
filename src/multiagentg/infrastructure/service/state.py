"""What the per-user service keeps in the state folder: one record, two locks.

`daemon.json` names the worker that is serving and holds no credential. A record
that is not exactly what this module writes is an error and never a guess: the
pid in it ends in a signal, and 0, 1 or a negative one names a group of
processes that has nothing to do with this product.

`daemon.next.json` is the same record for a worker that is about to serve and
does not yet: the one `start` has just launched, or the replacement of a relay.
It is what tells the next command that somebody is on the way, also when the one
that launched it was interrupted.

What is created here is for its user only. A lock another account can open is one
it can hold, and then no command of the owner goes on.

`mag.lock` is held by whoever serves the folder, for as long as it serves it,
the service and a foreground `mag server` alike; it is the lock `mag doctor` and
`mag uninstall` already look at. `service.lock` is held by one lifecycle command
while it works, so that no other one reads or signals halfway through.
"""

import contextlib
import json
import os
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.logs import bitacora
from multiagentg.infrastructure.runner import InterprocessFileLock

RECORD_NAME = "daemon.json"
PENDING_NAME = "daemon.next.json"
LIFETIME_LOCK_NAME = "mag.lock"
OPERATION_LOCK_NAME = "service.lock"

SCHEMA_VERSION = 1

#: Far above a record, which is under 400 bytes.
_RECORD_LIMIT = 65_536

#: How long an access insists while another process has the file open: Windows
#: refuses to replace or remove it then, and to open it while it is replaced.
_INSIST_S = 5.0

#: How long a command waits for the one in progress. The longest is a restart by
#: relay: 240 s for the new server to answer and 180 s more to be recorded.
OPERATION_WAIT_S = 600.0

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

    def same_process(self, other: ServiceRecord) -> bool:
        return (self.pid, self.start_identity) == (other.pid, other.start_identity)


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


def read_record(state: Path, name: str = RECORD_NAME) -> ServiceRecord | None:
    """The record, or None when there is none; `StateError` for anything else."""

    def read() -> bytes:
        with open(state / name, "rb") as file:
            return file.read(_RECORD_LIMIT + 1)

    try:
        content = _insist(read)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"{name} cannot be read: {exc.strerror}") from exc
    record = None
    if len(content) <= _RECORD_LIMIT:
        with contextlib.suppress(ValueError, RecursionError):
            record = _parse(json.loads(content))
    if record is None:
        raise StateError(f"{name} is not a valid service record")
    return record


def write_record(state: Path, record: ServiceRecord, name: str = RECORD_NAME) -> None:
    """Publish `record` in one step.

    On POSIX its owner is the only one who may read it. On Windows it takes the
    access list of the state folder, which in a user's profile says the same.
    """
    target = state / name
    temporary = state / f"{name}.{os.getpid()}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump({"version": SCHEMA_VERSION, **asdict(record)}, file, indent=2)
        _insist(lambda: os.replace(temporary, target))
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def _insist[T](access: Callable[[], T]) -> T:
    deadline = time.monotonic() + _INSIST_S
    while True:
        try:
            return access()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def remove_record(state: Path, record: ServiceRecord, name: str = RECORD_NAME) -> None:
    """Remove the record if it is still this one: a newer one is not ours to take."""
    if read_record(state, name) != record:
        return
    try:
        _insist(lambda: (state / name).unlink(missing_ok=True))
    except OSError as exc:
        raise StateError(f"{name} cannot be removed: {exc.strerror}") from exc


def keep_private(path: Path) -> Path:
    """Create the file if it is not there, and leave it for this user only.

    Also one that was there: earlier versions left them to the usual umask.
    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if sys.platform != "win32" and os.fstat(descriptor).st_uid == os.geteuid():
            os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)
    return path


def log_file(state: Path) -> Path:
    """The log of the worker, ready to be written."""
    return keep_private(bitacora.del_servicio(state))


def lifetime_lock(state: Path) -> InterprocessFileLock:
    """The lock of the server of this folder, not taken yet."""
    return InterprocessFileLock(keep_private(state / LIFETIME_LOCK_NAME))


def lifetime_lock_held(state: Path, patience_s: float = PROBE_PATIENCE_S) -> bool:
    """Whether some process is serving this folder right now."""
    try:
        lock = lifetime_lock(state)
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
    try:
        lock = InterprocessFileLock(keep_private(state / OPERATION_LOCK_NAME))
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
