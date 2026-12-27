"""`mag service`: start, look at, stop and restart one worker per state folder.

The worker is the same `mag server` the desktop window launches, detached from
the terminal and named by a UUID that is not a secret. Its credentials are made
here, reach it through the private channel of its standard input and are handed
to the caller once; nothing keeps them, so stopping it later relies on who the
process is and not on a token.

Every command works while holding the operation lock, so none of them sees the
state another one is halfway through changing.
"""

import contextlib
import enum
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, cast

from multiagentg.infrastructure import canal_token, doctor
from multiagentg.infrastructure.service import log, process, state
from multiagentg.infrastructure.service.process import Identity, StopError, System
from multiagentg.infrastructure.service.state import ServiceError, ServiceRecord

#: What a worker must not inherit: the old transport of the token and the mark
#: of a relay, which would make it wait for a predecessor it does not have.
_NOT_INHERITED = ("MAG_AUTH_TOKEN", "MAG_RELEVO")

#: For the whole question, however the answer comes.
_PROBE_TIMEOUT_S = 5.0
#: The real answer has a few hundred bytes.
_PROBE_LIMIT = 16_384
_PUBLISH_POLL_S = 0.25


@dataclass(frozen=True, slots=True)
class Timing:
    """Every wait of the lifecycle, in seconds."""

    #: What the window allows the same server (`LISTO_TIMEOUT_SEGS`): a worker
    #: that dies or cannot have the port is noticed at once anyway.
    ready_s: float = 180.0
    stop_s: float = process.STOP_WAIT_S
    #: A worker that is busy for a moment is not a failed one.
    health_s: float = 10.0
    #: The system frees the lock of a dead process soon, not at once.
    release_s: float = 10.0
    poll_s: float = 0.25


class Health(enum.Enum):
    READY = "ready"
    SILENT = "silent"
    FOREIGN = "foreign"


def _ask(host: str, port: int) -> bytes:
    """The bare answer of `/api/server_info`, in `_PROBE_TIMEOUT_S` or not at all.

    By hand, because the timeout of an HTTP client is for each read: a listener
    that sends a byte now and then would keep the command waiting for days.
    """
    deadline = time.monotonic() + _PROBE_TIMEOUT_S
    request = (
        f"GET /api/server_info HTTP/1.0\r\nHost: {host}:{port}\r\n"
        "Accept: */*\r\nConnection: close\r\n\r\n"
    )
    answer = b""
    with socket.create_connection((host, port), timeout=_PROBE_TIMEOUT_S) as server:
        server.sendall(request.encode("ascii"))
        while len(answer) <= _PROBE_LIMIT:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("the answer did not end in time")
            server.settimeout(left)
            chunk = server.recv(_PROBE_LIMIT)
            if not chunk:
                break
            answer += chunk
    return answer


def probe(host: str, port: int, instance: str) -> Health:
    """What serves this address: this instance, nothing yet, or something else.

    Asked with a bare connection: neither a proxy of the environment nor a
    redirect can put another server's answer in its place.
    """
    try:
        answer = _ask(host, port)
    except OSError:
        return Health.SILENT
    head, _blank, body = answer.partition(b"\r\n\r\n")
    if len(answer) > _PROBE_LIMIT or head.split(b" ")[1:2] != [b"200"]:
        return Health.FOREIGN
    try:
        data = json.loads(body)
    except ValueError, RecursionError:
        return Health.FOREIGN
    if isinstance(data, dict) and instance and data.get("daemon_instance") == instance:
        return Health.READY
    return Health.FOREIGN


Probe = Callable[[str, int, str], Health]


class Service:
    """The service of one state folder."""

    def __init__(
        self,
        folder: Path,
        *,
        port: int | None = None,
        timing: Timing | None = None,
        system: System | None = None,
        probe: Probe = probe,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self.folder = folder
        self._port = doctor.DEFAULT_PORT if port is None else port
        self._timing = timing or Timing()
        self._system = system or System()
        self._probe = probe
        self._popen = popen

    # --- The four commands ---------------------------------------------------

    def status(self, report: Callable[[str], None]) -> None:
        """Report one word, and only then forget a record that names nobody."""
        with state.operation(self.folder):
            record = self._settled()
            identity = self._identify(record)
            if record and identity is Identity.MATCH:
                healthy = self._healthy(record)
                # A worker that is alive and does not answer keeps its record:
                # it is what lets `stop` and `restart` reach it.
                report("running" if healthy else "failed")
                return
            if state.lifetime_lock_held(self.folder):
                report("unmanaged")
            else:
                report("failed" if record else "stopped")
            if record:
                state.remove_record(self.folder, record)

    def start(self) -> bytes:
        """Launch the worker; the answer is the frame with its credentials."""
        with state.operation(self.folder):
            return self._start()

    def stop(self) -> None:
        with state.operation(self.folder):
            self._stop()

    def restart(self) -> bytes:
        with state.operation(self.folder):
            self._stop()
            return self._start()

    @contextlib.contextmanager
    def handoff(self) -> Iterator[Callable[[], None]]:
        """The block replaces the worker by relay, with no other command at work.

        The running worker launches its own replacement (`relevo`), so nothing
        is signalled here, whatever happens. What the block receives waits until
        the replacement has put itself in the record.
        """
        with state.operation(self.folder):
            previous = self._settled()
            yield lambda: self._wait_replaced(previous)

    def _wait_replaced(self, previous: ServiceRecord | None) -> None:
        deadline = self._system.clock() + self._timing.ready_s
        while True:
            # The replacement may be writing the files at this very moment.
            with contextlib.suppress(state.StateError):
                pending = state.read_record(self.folder, state.PENDING_NAME)
                record = state.read_record(self.folder)
                if (
                    record
                    and record != previous
                    and (previous is None or record.instance == previous.instance)
                    and self._identify(record) is Identity.MATCH
                    and self._probe(record.host, record.port, record.instance)
                    is Health.READY
                ):
                    return
                if pending and self._identify(pending) is not Identity.MATCH:
                    state.remove_record(self.folder, pending, state.PENDING_NAME)
                    raise ServiceError(
                        "the replacement of the service ended before it could serve"
                    )
            if self._system.clock() >= deadline:
                raise ServiceError("the replacement of the service was not recorded")
            self._system.sleep(self._timing.poll_s)

    # --- What they are made of -----------------------------------------------

    def _identify(self, record: ServiceRecord | None) -> Identity:
        if record is None:
            return Identity.ABSENT
        return process.identify(record, self._system.inspect(record.pid))

    def _settled(self) -> ServiceRecord | None:
        """The record, once nobody is on the way to replace it.

        A worker that was announced and does not serve yet will: reading the
        state now would say `stopped` of a service that comes back in a moment.
        One that is alive and never gets to serve is the answer itself, and that
        is how it can be stopped.
        """
        deadline = self._system.clock() + self._timing.ready_s
        while pending := state.read_record(self.folder, state.PENDING_NAME):
            record = self._recorded(pending.instance)
            published = record is not None and record.same_process(pending)
            if published or self._identify(pending) is not Identity.MATCH:
                state.remove_record(self.folder, pending, state.PENDING_NAME)
                break
            if self._system.clock() >= deadline:
                return pending
            self._system.sleep(self._timing.poll_s)
        return state.read_record(self.folder)

    def _forget_the_gone(self) -> None:
        """Leave no record of a process that is not the worker any more."""
        for name in (state.PENDING_NAME, state.RECORD_NAME):
            record = state.read_record(self.folder, name)
            if record and self._identify(record) is not Identity.MATCH:
                state.remove_record(self.folder, record, name)

    def _healthy(self, record: ServiceRecord) -> bool:
        deadline = self._system.clock() + self._timing.health_s
        while True:
            health = self._probe(record.host, record.port, record.instance)
            if health is not Health.SILENT:
                return health is Health.READY
            if self._system.clock() >= deadline:
                return False
            self._system.sleep(self._timing.poll_s)

    def _refuse_unmanaged(self) -> None:
        if state.lifetime_lock_held(self.folder):
            raise ServiceError(
                "a MultiAgentG server that this command did not start is using "
                "this state folder; it was left running"
            )

    def _stop(self) -> None:
        record = self._settled()
        identity = self._identify(record)
        if record and identity is Identity.MATCH:
            process.stop(record, self._system, self._timing.stop_s)
            if state.lifetime_lock_held(self.folder, self._timing.release_s):
                raise StopError("the state folder is still in use after the stop")
        elif record and identity is Identity.FOREIGN:
            raise StopError(
                f"process {record.pid} is not the service that was started; it was "
                "left untouched (`mag service status` forgets the old record)"
            )
        else:
            self._refuse_unmanaged()
        self._forget_the_gone()

    def _start(self) -> bytes:
        record = self._settled()
        if record and self._identify(record) is Identity.MATCH:
            raise ServiceError(f"the service is already running (pid {record.pid})")
        self._refuse_unmanaged()
        self._forget_the_gone()
        return self._launch()

    def _launch(self) -> bytes:
        host, options = _launch_options()
        instance = str(uuid.uuid4())
        token, approval = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        try:
            log_path = state.log_file(self.folder)
            log.rotate(log_path)
            with open(log_path, "ab") as output:
                log_start = output.seek(0, os.SEEK_END)
                child = self._popen(
                    self._command(host, instance),
                    shell=False,
                    stdin=subprocess.PIPE,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    # The caller's may be any project, or be deleted meanwhile.
                    cwd=self.folder,
                    **options(self._environment(), self._system.platform),
                )
        except OSError as exc:
            raise ServiceError(f"start failed: {exc.strerror}") from exc
        try:
            # A worker that is already gone cannot be announced, nor read its
            # credentials; the wait says so.
            with contextlib.suppress(ProcessLookupError):
                announce(
                    self.folder, instance, host, self._port, child.pid, self._system
                )
            with contextlib.suppress(OSError):
                canal_token.write(cast("BinaryIO", child.stdin), token, approval)
            problem = self._wait_ready(child, host, instance)
        except BaseException:
            self._discard(child, instance)
            raise
        if problem:
            ended = child.poll() is not None
            self._discard(child, instance)
            told = log.failure_reason(log_path, log_start, (token, approval), ended)
            raise ServiceError(f"start failed: {problem}{told and f': {told}'}")
        return canal_token.frame(token, approval)

    def _command(self, host: str, instance: str) -> list[str]:
        return [
            sys.executable,
            "-m",
            process.ENTRY_POINT,
            "server",
            "--host",
            host,
            "--port",
            str(self._port),
            "--data-dir",
            str(self.folder),
            process.INSTANCE_FLAG,
            instance,
        ]

    def _environment(self) -> dict[str, str]:
        kept = {k: v for k, v in os.environ.items() if k not in _NOT_INHERITED}
        return kept | {
            # Absolute: the worker moves to its state folder before it reads this.
            "MULTIAGENTG_HOME": str(self.folder),
            # With `-m`, modules are looked for in the current folder first, and
            # what somebody left in the state folder is not the product.
            "PYTHONSAFEPATH": "1",
        }

    def _wait_ready(self, child: Any, host: str, instance: str) -> str:
        """Wait for the worker to serve and be recorded; the answer is the problem."""
        deadline = self._system.clock() + self._timing.ready_s
        while True:
            code = child.poll()
            if code is not None:
                return f"the server exited with code {code}"
            health = self._probe(host, self._port, instance)
            if health is Health.FOREIGN:
                return f"port {self._port} is served by another program"
            if health is Health.READY and self._recorded(instance):
                # Asked again now that it says it serves: the instance is public,
                # and what answers the port may be repeating it.
                code = child.poll()
                return "" if code is None else f"the server exited with code {code}"
            if self._system.clock() >= deadline:
                return f"the server was not ready in {self._timing.ready_s:g} s"
            self._system.sleep(self._timing.poll_s)

    def _recorded(self, instance: str) -> ServiceRecord | None:
        """The record of this instance, once its worker has published it."""
        # The worker may be replacing the file at this very moment.
        with contextlib.suppress(state.StateError):
            record = state.read_record(self.folder)
            if record and record.instance == instance:
                return record
        return None

    def _discard(self, child: Any, instance: str) -> None:
        """End the child this command launched, and only it, and its record.

        Its pid cannot belong to anybody else: nobody has collected it yet.
        """
        if child.poll() is None:
            with contextlib.suppress(OSError):
                process.kill_tree(child.pid, self._system)
            with contextlib.suppress(OSError):
                child.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=process.KILL_WAIT_S)
        for name in (state.PENDING_NAME, state.RECORD_NAME):
            with contextlib.suppress(state.StateError):
                record = state.read_record(self.folder, name)
                if record and record.instance == instance:
                    state.remove_record(self.folder, record, name)


def announce(
    folder: Path,
    instance: str,
    host: str,
    port: int,
    pid: int,
    system: System | None = None,
) -> None:
    """Record that this process is about to serve, before anything depends on it."""
    found = (system or System()).inspect(pid)
    if found is None:
        raise ProcessLookupError(f"process {pid} is gone")
    now = _now()
    state.write_record(
        folder,
        ServiceRecord(
            instance=instance,
            pid=pid,
            host=host,
            port=port,
            created_at=now,
            started_at=now,
            start_identity=found.start,
        ),
        state.PENDING_NAME,
    )


def _launch_options() -> tuple[str, Callable[..., dict[str, Any]]]:
    """The host the server policy resolves, and how a detached worker is launched.

    Importing the agent server where the vendored one is importable logs to the
    terminal, and the only output of `start` is the frame.
    """
    quiet = io.StringIO()
    with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        from multiagentg.infrastructure.agent_server import (
            entorno_servidor,
            relevo,
            resolve_bind_host,
        )

        try:
            host = resolve_bind_host(
                entorno_servidor.hostname_en_fuerza(), auth_enabled=True
            )
        except ValueError as exc:
            raise ServiceError(f"start failed: {log.one_line(str(exc))}") from exc
    return host, relevo.detached_launch


# --- The worker's side -------------------------------------------------------


@contextlib.contextmanager
def publication(
    folder: Path, instance: str, host: str, port: int, server: Any
) -> Iterator[None]:
    """While the block serves, record this process as soon as it answers as `instance`.

    The worker writes its own record because it is the one that knows which
    process it is, and whether the port is its own: `server.started` is what
    uvicorn sets once it has bound it. An answer with the right instance is not
    enough, because anybody may repeat it. Nothing is written after the block:
    whoever serves next holds the lock by then.
    """
    leaving = threading.Event()
    thread = threading.Thread(
        target=_publish,
        args=(folder, instance, host, port, server, leaving),
        name="service-record",
        daemon=True,
    )
    thread.start()
    try:
        yield
    finally:
        leaving.set()
        thread.join(timeout=_PROBE_TIMEOUT_S * 2)


def _publish(
    folder: Path,
    instance: str,
    host: str,
    port: int,
    server: Any,
    leaving: threading.Event,
) -> None:
    created = _now()
    while not (server.started and probe(host, port, instance) is Health.READY):
        if leaving.wait(_PUBLISH_POLL_S):
            return
    try:
        own = System().inspect(os.getpid())
        if own is None or leaving.is_set():
            return
        # A relay keeps the service and changes the process.
        with contextlib.suppress(state.StateError):
            previous = state.read_record(folder)
            if previous and previous.instance == instance:
                created = previous.created_at
        record = ServiceRecord(
            instance=instance,
            pid=os.getpid(),
            host=host,
            port=port,
            created_at=created,
            started_at=_now(),
            start_identity=own.start,
        )
        state.write_record(folder, record)
        pending = state.read_record(folder, state.PENDING_NAME)
        if pending and pending.same_process(record):
            state.remove_record(folder, pending, state.PENDING_NAME)
    except (ServiceError, OSError) as exc:
        sys.stderr.write(f"error: the service record was not written: {exc}\n")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
