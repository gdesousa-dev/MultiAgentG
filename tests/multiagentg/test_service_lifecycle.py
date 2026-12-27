"""`mag service status/start/stop/restart` (spec 028, R1 to R3, R5 and R7).

Two halves. The matrix runs on a fake worker and a fake system, for both
platforms on either of them. The real half types the commands against a real
`mag server` in a state folder and on a port of its own: it never touches the
state of the user nor the default port.
"""

import asyncio
import contextlib
import dataclasses
import http.server
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.infrastructure import canal_token
from multiagentg.infrastructure.agent_server import entorno_servidor, relevo
from multiagentg.infrastructure.agent_server.agent_server import (
    _register_server_info,
    _server_info_payload,
)
from multiagentg.infrastructure.service import lifecycle, log, process, state
from multiagentg.infrastructure.service.lifecycle import Health, Service, Timing
from multiagentg.presentation import cli
from tests.multiagentg.otra_instancia import retiene_el_candado
from tests.multiagentg.plazos import PLAZO_HOLGADO_S
from tests.multiagentg.servicio_en_vivo import run_scenario
from tests.multiagentg.test_service_process import (
    FORCED,
    GRACEFUL,
    OURS,
    PID,
    RECORD,
    FakeSystem,
)


class Pipe(io.BytesIO):
    """The child's standard input: what was written, and that it was closed."""

    sent = b""

    def close(self) -> None:
        if not self.closed:
            self.sent = self.getvalue()
        super().close()


class FakeWorker:
    """`Popen` and the worker it launches, in one object."""

    def __init__(self, folder: Path, system: FakeSystem) -> None:
        self.folder = folder
        self.system = system
        self.launches: list[tuple[list[str], dict[str, Any]]] = []
        self.pid = PID
        self.code: int | None = None
        self.stdin = Pipe()
        #: Whether it gets to serve, and what the port answers meanwhile.
        self.serves = True
        self.health = Health.READY
        self.prints = b""

    def __call__(self, argv: list[str], **options: Any) -> FakeWorker:
        self.launches.append((argv, options))
        self.stdin = Pipe()
        os.write(options["stdout"].fileno(), self.prints)
        if self.serves:
            self.system.now = process.ProcessInfo("start:1", " ".join(argv))
            state.write_record(
                self.folder, dataclasses.replace(RECORD, instance=argv[-1])
            )
        return self

    def poll(self) -> int | None:
        return self.code

    def kill(self) -> None:
        self.code = -9

    def wait(self, timeout: float) -> int:
        assert timeout > 0
        self.code = -9
        return self.code

    def probe(self, _host: str, _port: int, _instance: str) -> Health:
        return self.health


RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["win32", "linux"])
def system(request: pytest.FixtureRequest) -> FakeSystem:
    return FakeSystem(request.param, now=None)


@pytest.fixture
def worker(tmp_path: Path, system: FakeSystem) -> FakeWorker:
    return FakeWorker(tmp_path, system)


@pytest.fixture
def service(
    tmp_path: Path,
    system: FakeSystem,
    worker: FakeWorker,
    monkeypatch: pytest.MonkeyPatch,
) -> Service:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(state, "PROBE_PATIENCE_S", 0.0)
    return Service(tmp_path, system=system, probe=worker.probe, popen=worker)


def _words(service: Service) -> list[str]:
    words: list[str] = []
    service.status(words.append)
    return words


def _credentials(frame: bytes) -> tuple[str, str]:
    data = json.loads(frame.decode().removeprefix(f"{canal_token.MARK} "))
    return data["token"], data["approval"]


# --- start -------------------------------------------------------------------


def test_the_worker_is_launched_with_the_exact_command(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    service.start()
    [(argv, options)] = worker.launches
    instance = argv[-1]
    assert state.is_instance(instance)
    assert argv == [
        sys.executable,
        "-m",
        "multiagentg.presentation.cli",
        "server",
        "--host",
        "127.0.0.1",
        "--port",
        "8082",
        "--data-dir",
        str(tmp_path),
        "--daemon-instance",
        instance,
    ]
    assert options["shell"] is False
    assert options["stdin"] is subprocess.PIPE
    if system.platform == "win32":
        assert options["creationflags"] == 0x8 | 0x200
        assert "start_new_session" not in options
    else:
        assert options["start_new_session"] is True
        assert "creationflags" not in options


def test_the_environment_interpreter_is_started_without_its_launcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The launcher of a virtual environment would open a window and hide the pid."""
    monkeypatch.setattr(sys, "executable", r"C:\env\Scripts\python.exe")
    monkeypatch.setattr(sys, "_base_executable", r"C:\Python\python.exe")
    options = relevo.detached_launch({"A": "1"}, "win32")
    assert options["executable"] == r"C:\Python\python.exe"
    assert options["env"] == {
        "A": "1",
        "__PYVENV_LAUNCHER__": r"C:\env\Scripts\python.exe",
    }
    assert relevo.detached_launch({"A": "1"}, "linux") == {
        "env": {"A": "1"},
        "start_new_session": True,
    }


def test_the_credentials_go_through_the_pipe_and_nowhere_else(
    service: Service,
    worker: FakeWorker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAG_AUTH_TOKEN", "an-old-transport")
    monkeypatch.setenv("MAG_RELEVO", "8082")
    frame = service.start()
    assert worker.stdin.sent == frame
    assert worker.stdin.closed
    token, approval = _credentials(frame)
    assert token
    assert approval
    assert token != approval
    [(argv, options)] = worker.launches
    environment = options["env"]
    assert "MAG_AUTH_TOKEN" not in environment
    assert "MAG_RELEVO" not in environment
    assert environment["MULTIAGENTG_HOME"] == str(tmp_path)
    written = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for secret in (token, approval):
        assert not any(secret in word for word in argv)
        assert not any(secret in value for value in environment.values())
        assert secret.encode() not in written


def test_the_worker_does_not_import_from_its_state_folder(
    service: Service, worker: FakeWorker
) -> None:
    """A028-security-05: with `-m`, a `multiagentg.py` left in that folder ran
    instead of the product and could read the credentials."""
    service.start()
    assert worker.launches[0][1]["env"]["PYTHONSAFEPATH"] == "1"


def test_a_second_start_is_rejected(service: Service, worker: FakeWorker) -> None:
    service.start()
    before = state.read_record(worker.folder)
    with pytest.raises(state.ServiceError, match="already running"):
        service.start()
    assert len(worker.launches) == 1
    assert state.read_record(worker.folder) == before


def test_start_does_not_touch_a_foreground_server(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    with (
        retiene_el_candado(tmp_path / "mag.lock"),
        pytest.raises(state.ServiceError, match="left running"),
    ):
        service.start()
    assert worker.launches == []
    assert system.signals == []


def test_start_replaces_the_record_of_a_worker_that_is_gone(
    service: Service, worker: FakeWorker, tmp_path: Path
) -> None:
    state.write_record(tmp_path, RECORD)
    service.start()
    record = state.read_record(tmp_path)
    assert record is not None
    assert record.instance == worker.launches[0][0][-1] != RECORD.instance


def test_a_slow_worker_is_waited_for(
    service: Service, worker: FakeWorker, system: FakeSystem
) -> None:
    worker.health = Health.SILENT

    def answers_at_twenty(time: float) -> None:
        if time >= 20:
            worker.health = Health.READY

    system.on_sleep = answers_at_twenty
    assert service.start().startswith(b"mag-canal-v1 ")


@pytest.mark.parametrize(
    ("health", "code", "why"),
    [
        (Health.SILENT, None, "not ready in 180 s"),
        (Health.FOREIGN, None, "port 8082 is served by another program"),
        (Health.SILENT, 3, "exited with code 3"),
        (Health.READY, None, "not ready in 180 s"),
    ],
    ids=["timeout", "occupied", "early-exit", "never-recorded"],
)
def test_a_failed_start_ends_its_child_and_leaves_nothing(
    service: Service,
    worker: FakeWorker,
    system: FakeSystem,
    health: Health,
    code: int | None,
    why: str,
) -> None:
    worker.serves, worker.health, worker.code = False, health, code
    with pytest.raises(state.ServiceError, match=f"start failed: .*{why}"):
        service.start()
    # A child that already left is not signalled; one that did not, by force.
    assert system.signals == ([] if code else [FORCED[system.platform]])
    assert worker.poll() is not None
    assert state.read_record(worker.folder) is None
    assert _words(service) == ["stopped"]


def test_a_failed_start_forgets_the_record_its_child_wrote(
    service: Service, worker: FakeWorker
) -> None:
    worker.health = Health.FOREIGN
    with pytest.raises(state.ServiceError):
        service.start()
    assert state.read_record(worker.folder) is None


def test_an_interrupted_start_ends_its_child(
    service: Service, worker: FakeWorker, system: FakeSystem
) -> None:
    worker.health = Health.SILENT

    def interrupted(_time: float) -> None:
        raise KeyboardInterrupt

    system.on_sleep = interrupted
    with pytest.raises(KeyboardInterrupt):
        service.start()
    assert system.signals == [FORCED[system.platform]]
    assert state.read_record(worker.folder) is None


def test_the_reason_of_a_failure_is_one_clean_line(
    service: Service, worker: FakeWorker
) -> None:
    worker.serves, worker.code = False, 1
    worker.prints = (
        b"INFO: starting\n"
        b"\x1b[31mERROR\x1b[0m: cannot bind\x07 the port " + b"x" * 5000 + b"\n"
        b"INFO: goodbye\n"
    )
    with pytest.raises(state.ServiceError) as failure:
        service.start()
    text = str(failure.value)
    assert "cannot bind" in text
    assert text.isprintable()
    assert len(text) < 500


def test_a_slow_start_quotes_no_unrelated_line(
    service: Service, worker: FakeWorker
) -> None:
    """A028-behaviour-06: the message ended in a fragment of the scheduler's
    log. When nothing failed there is nothing to quote."""
    worker.serves, worker.health = False, Health.SILENT
    worker.prints = b"INFO: polling every 10 seconds (batch_size=10)\n"
    with pytest.raises(state.ServiceError) as failure:
        service.start()
    assert str(failure.value) == "start failed: the server was not ready in 180 s"


def test_the_reason_of_a_failure_carries_no_credential(
    service: Service, worker: FakeWorker
) -> None:
    worker.serves, worker.code = False, 1
    key = "sk-" + "a1B2" * 10
    worker.prints = f"error: provider refused {key}\n".encode()
    with pytest.raises(state.ServiceError) as failure:
        service.start()
    assert key not in str(failure.value)
    assert "redacted" in str(failure.value)


def test_a_worker_that_dies_after_being_recorded_is_a_failed_start(
    service: Service, worker: FakeWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A028-security-01: the answer and the record were there, and the process
    was not. The frame would have gone to whoever took the port."""
    answers = iter([None])
    monkeypatch.setattr(worker, "poll", lambda: next(answers, 1))
    with pytest.raises(state.ServiceError, match="exited with code 1"):
        service.start()
    assert state.read_record(worker.folder) is None


# --- What is about to serve --------------------------------------------------

#: A replacement, or a worker that is still starting: another process.
NEXT = dataclasses.replace(RECORD, pid=77, start_identity="start:next")
NEXT_PROCESS = dataclasses.replace(OURS, start="start:next")


def _in_flight(tmp_path: Path, system: FakeSystem) -> None:
    """The predecessor is gone and its replacement has not served yet."""
    state.write_record(tmp_path, RECORD)
    state.write_record(tmp_path, NEXT, state.PENDING_NAME)
    system.now = None
    system.others[NEXT.pid] = NEXT_PROCESS


def _serves_at(second: float, tmp_path: Path) -> Callable[[float], None]:
    def publish(time: float) -> None:
        if time >= second and state.read_record(tmp_path) != NEXT:
            state.write_record(tmp_path, NEXT)

    return publish


def test_stop_waits_for_the_replacement_and_stops_it(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    """A028-security-02: `stop` said `stopped`, and the service came back."""
    _in_flight(tmp_path, system)
    system.on_sleep = _serves_at(20, tmp_path)
    system.on_signal = lambda _sent: system.others.update({NEXT.pid: None})
    service.stop()
    assert system.time >= 20
    [asked] = system.signals
    assert NEXT.pid in asked
    assert _words(service) == ["stopped"]
    assert [p.name for p in tmp_path.glob("daemon*")] == []


def test_status_and_start_wait_for_the_replacement(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    _in_flight(tmp_path, system)
    system.on_sleep = _serves_at(20, tmp_path)
    assert _words(service) == ["running"]
    assert system.time >= 20
    with pytest.raises(state.ServiceError, match="already running"):
        service.start()
    assert worker.launches == []


def test_a_replacement_that_died_is_not_waited_for(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    _in_flight(tmp_path, system)
    system.others[NEXT.pid] = None
    assert _words(service) == ["failed"]
    assert system.time == 0.0
    assert _words(service) == ["stopped"]


def test_a_replacement_that_never_serves_can_still_be_stopped(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    _in_flight(tmp_path, system)
    system.on_signal = lambda _sent: system.others.update({NEXT.pid: None})
    service.stop()
    assert len(system.signals) == 1
    assert [p.name for p in tmp_path.glob("daemon*")] == []


def test_start_says_which_process_it_launched_before_it_serves(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    """Whoever interrupts `start` leaves a worker that `stop` can find."""
    announced: list[state.ServiceRecord | None] = []

    def probe(*_address: object) -> Health:
        announced.append(state.read_record(tmp_path, state.PENDING_NAME))
        return Health.READY

    monkey = Service(tmp_path, system=system, probe=probe, popen=worker)
    monkey.start()
    assert announced[0] is not None
    assert announced[0].pid == worker.pid
    assert announced[0].instance == worker.launches[0][0][-1]
    # The worker removes it when it publishes itself; so does who comes next.
    assert _words(service) == ["running"]
    assert state.read_record(tmp_path, state.PENDING_NAME) is None


# --- status ------------------------------------------------------------------


def _with_record(folder: Path, system: FakeSystem, found: process.ProcessInfo | None):
    state.write_record(folder, RECORD)
    system.now = found


def test_nothing_started_is_stopped(service: Service) -> None:
    assert _words(service) == ["stopped"]


def test_a_recorded_worker_that_answers_is_running(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    _with_record(tmp_path, system, OURS)
    assert _words(service) == ["running"]
    assert state.read_record(tmp_path) == RECORD


@pytest.mark.parametrize(
    "found",
    [
        None,
        dataclasses.replace(OURS, start="start:2"),
        dataclasses.replace(OURS, command="notepad.exe"),
    ],
    ids=["gone", "reused", "another-command"],
)
def test_a_worker_that_died_is_failed_once(
    service: Service,
    tmp_path: Path,
    system: FakeSystem,
    found: process.ProcessInfo | None,
) -> None:
    _with_record(tmp_path, system, found)
    assert _words(service) == ["failed"]
    assert state.read_record(tmp_path) is None
    assert _words(service) == ["stopped"]
    assert system.signals == []


@pytest.mark.parametrize("health", [Health.SILENT, Health.FOREIGN])
def test_a_live_worker_that_does_not_answer_is_failed_and_can_be_stopped(
    service: Service,
    worker: FakeWorker,
    tmp_path: Path,
    system: FakeSystem,
    health: Health,
) -> None:
    _with_record(tmp_path, system, OURS)
    worker.health = health
    assert _words(service) == ["failed"]
    assert state.read_record(tmp_path) == RECORD
    system.on_signal = lambda _sent: setattr(system, "now", None)
    service.stop()
    assert _words(service) == ["stopped"]


@pytest.mark.parametrize("recorded", [True, False])
def test_a_foreground_server_is_unmanaged_and_untouched(
    service: Service, tmp_path: Path, system: FakeSystem, recorded: bool
) -> None:
    if recorded:
        _with_record(tmp_path, system, None)
    with retiene_el_candado(tmp_path / "mag.lock"):
        assert _words(service) == ["unmanaged"]
        assert state.read_record(tmp_path) is None
    assert system.signals == []


def test_the_state_is_reported_before_the_record_is_forgotten(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    _with_record(tmp_path, system, None)
    seen = []
    service.status(lambda word: seen.append((word, state.read_record(tmp_path))))
    assert seen == [("failed", RECORD)]


# --- stop and restart --------------------------------------------------------


def test_stop_asks_the_recorded_worker_to_leave(
    service: Service, tmp_path: Path, system: FakeSystem
) -> None:
    _with_record(tmp_path, system, OURS)
    system.on_signal = lambda _sent: setattr(system, "now", None)
    service.stop()
    assert system.signals == [GRACEFUL[system.platform]]
    assert state.read_record(tmp_path) is None


@pytest.mark.parametrize("recorded", [True, False])
def test_stopping_what_is_stopped_is_not_an_error(
    service: Service, tmp_path: Path, system: FakeSystem, recorded: bool
) -> None:
    if recorded:
        _with_record(tmp_path, system, None)
    service.stop()
    assert system.signals == []
    assert state.read_record(tmp_path) is None


@pytest.mark.parametrize("command", ["stop", "restart"])
def test_a_reused_pid_is_refused_and_untouched(
    service: Service,
    worker: FakeWorker,
    tmp_path: Path,
    system: FakeSystem,
    command: str,
) -> None:
    _with_record(tmp_path, system, dataclasses.replace(OURS, start="start:2"))
    with pytest.raises(state.ServiceError, match="untouched"):
        getattr(service, command)()
    assert system.signals == []
    assert worker.launches == []


@pytest.mark.parametrize("command", ["stop", "restart"])
def test_a_foreground_server_is_refused_and_untouched(
    service: Service,
    worker: FakeWorker,
    tmp_path: Path,
    system: FakeSystem,
    command: str,
) -> None:
    with (
        retiene_el_candado(tmp_path / "mag.lock"),
        pytest.raises(state.ServiceError, match="left running"),
    ):
        getattr(service, command)()
    assert system.signals == []
    assert worker.launches == []


def test_a_survivor_keeps_its_record_and_is_not_replaced(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    _with_record(tmp_path, system, OURS)
    with pytest.raises(state.ServiceError, match="still running"):
        service.restart()
    assert state.read_record(tmp_path) == RECORD
    assert worker.launches == []


def test_restart_makes_a_new_instance_with_new_credentials(
    service: Service, worker: FakeWorker, tmp_path: Path, system: FakeSystem
) -> None:
    first = service.start()
    system.on_signal = lambda _sent: setattr(system, "now", None)
    second = service.restart()
    assert set(_credentials(first)).isdisjoint(_credentials(second))
    one, other = (argv[-1] for argv, _options in worker.launches)
    assert one != other
    record = state.read_record(tmp_path)
    assert record is not None
    assert record.instance == other


def test_restart_starts_what_was_stopped(service: Service, worker: FakeWorker) -> None:
    service.restart()
    assert len(worker.launches) == 1


@pytest.mark.parametrize("command", ["start", "stop", "restart"])
def test_an_invalid_record_stops_every_command(
    service: Service,
    worker: FakeWorker,
    tmp_path: Path,
    system: FakeSystem,
    command: str,
) -> None:
    (tmp_path / "daemon.json").write_text("{", encoding="utf-8")
    with pytest.raises(state.StateError):
        getattr(service, command)()
    assert (tmp_path / "daemon.json").read_text(encoding="utf-8") == "{"
    assert system.signals == []
    assert worker.launches == []


# --- The restart by relay ----------------------------------------------------


def _managed(tmp_path: Path, system: FakeSystem) -> None:
    """A running worker, as its record and its relay record declare it."""
    _with_record(tmp_path, system, OURS)
    relevo.escribir(tmp_path, 8082, "127.0.0.1", RECORD.instance)


def _knob(service: Service, monkeypatch: pytest.MonkeyPatch, ask: Callable) -> int:
    """`mag server set env`, with `ask` in the place of the running server."""
    monkeypatch.setattr(lifecycle, "Service", lambda _folder: service)
    monkeypatch.setattr(relevo, "solicitar_reinicio", ask)
    return cli.main(["server", "set", "env", "MAG_PROBE", uuid.uuid4().hex])


def test_a_relay_ends_when_the_replacement_is_recorded(
    service: Service,
    tmp_path: Path,
    system: FakeSystem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _managed(tmp_path, system)
    busy: list[bool] = []

    def ask(carpeta: Path | None) -> relevo.Reinicio:
        # Nobody else may classify the service while it has no worker.
        with (
            pytest.raises(state.StateError, match="in progress"),
            state.operation(tmp_path, timeout_s=0.0),
        ):
            pytest.fail("the relay does not hold the operation lock")
        busy.append(True)
        return relevo.Reinicio("reiniciado")

    def recorded_at_five(time: float) -> None:
        if time >= 5:
            system.now = dataclasses.replace(OURS, start="start:2")
            state.write_record(
                tmp_path, dataclasses.replace(RECORD, start_identity="start:2")
            )

    system.on_sleep = recorded_at_five
    assert _knob(service, monkeypatch, ask) == 0
    assert busy == [True]
    assert system.time >= 5
    assert system.signals == []
    assert _words(service) == ["running"]


@pytest.mark.parametrize("how", ["refused", "never-recorded", "dead"])
def test_a_failed_relay_is_an_error_and_signals_nobody(
    service: Service,
    tmp_path: Path,
    system: FakeSystem,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    how: str,
) -> None:
    _managed(tmp_path, system)

    def ask(carpeta: Path | None) -> relevo.Reinicio:
        # The predecessor is gone and its pid is of the replacement, unrecorded.
        system.now = dataclasses.replace(OURS, start="start:2")
        if how == "dead":
            state.write_record(tmp_path, NEXT, state.PENDING_NAME)
            system.others[NEXT.pid] = None
        if how == "refused":
            raise relevo.RelevoError("the server did not answer again")
        return relevo.Reinicio("reiniciado")

    assert _knob(service, monkeypatch, ask) == 1
    assert "el cambio está guardado, pero" in capsys.readouterr().out
    assert state.read_record(tmp_path) == RECORD
    with pytest.raises(state.ServiceError, match="untouched"):
        service.stop()
    assert system.signals == []


def test_a_service_that_is_stopped_has_nothing_to_relay(
    service: Service,
    tmp_path: Path,
    system: FakeSystem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _managed(tmp_path, system)
    code = _knob(service, monkeypatch, lambda carpeta: relevo.Reinicio("sin-servidor"))
    assert (code, system.time) == (0, 0.0)


# --- The command line --------------------------------------------------------


@pytest.fixture
def typed(
    service: Service,
    monkeypatch: pytest.MonkeyPatch,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> Callable[..., tuple[int, bytes, bytes]]:
    """`mag service ...` as it is typed, with the bytes it wrote, by a user who
    says yes to the credentials."""
    monkeypatch.setattr(lifecycle, "Service", lambda _folder: service)
    monkeypatch.setattr(cli, "_user_takes_the_credentials", lambda: True)

    def run(*words: str) -> tuple[int, bytes, bytes]:
        try:
            code = cli.main(["service", *words])
        except SystemExit as leaving:
            code = int(str(leaving.code))
        written = capfdbinary.readouterr()
        return code, written.out, written.err

    return run


class _Keyboard(io.StringIO):
    def __init__(self, typed_line: str, terminal: bool) -> None:
        super().__init__(typed_line)
        self.terminal = terminal

    def isatty(self) -> bool:
        return self.terminal


@pytest.mark.parametrize("command", ["start", "restart"])
@pytest.mark.parametrize(
    ("typed_line", "from_terminal", "to_terminal"),
    [
        ("yes\n", False, True),
        ("yes\n", True, False),
        ("\n", True, True),
        ("no\n", True, True),
    ],
    ids=["piped input", "redirected output", "no answer", "refused"],
)
def test_the_credentials_go_only_to_a_terminal_where_the_user_says_yes(
    service: Service,
    worker: FakeWorker,
    monkeypatch: pytest.MonkeyPatch,
    capfdbinary: pytest.CaptureFixture[bytes],
    command: str,
    typed_line: str,
    from_terminal: bool,
    to_terminal: bool,
) -> None:
    monkeypatch.setattr(lifecycle, "Service", lambda _folder: service)
    monkeypatch.setattr(sys, "stdin", _Keyboard(typed_line, from_terminal))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: to_terminal)
    assert cli.main(["service", command]) == 1
    written = capfdbinary.readouterr()
    assert written.out == b""
    assert b"error: " in written.err
    assert worker.launches == []


def test_a_yes_at_the_terminal_prints_the_frame(
    service: Service,
    worker: FakeWorker,
    monkeypatch: pytest.MonkeyPatch,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> None:
    monkeypatch.setattr(lifecycle, "Service", lambda _folder: service)
    monkeypatch.setattr(sys, "stdin", _Keyboard("yes\n", True))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert cli.main(["service", "start"]) == 0
    written = capfdbinary.readouterr()
    assert written.out == worker.stdin.sent
    assert b"Type yes" in written.err


def test_the_four_states_are_one_word_and_exit_zero(
    typed: Callable[..., tuple[int, bytes, bytes]], tmp_path: Path, system: FakeSystem
) -> None:
    assert typed("status") == (0, b"stopped\n", b"")
    _with_record(tmp_path, system, OURS)
    assert typed("status") == (0, b"running\n", b"")
    system.now = None
    assert typed("status") == (0, b"failed\n", b"")
    with retiene_el_candado(tmp_path / "mag.lock"):
        assert typed("status") == (0, b"unmanaged\n", b"")


def test_an_untrustworthy_state_is_one_line_of_error(
    typed: Callable[..., tuple[int, bytes, bytes]], tmp_path: Path, system: FakeSystem
) -> None:
    _with_record(tmp_path, system, OURS)
    system.unreadable = True
    assert typed("status") == (1, b"", b"error: access denied\n")
    assert state.read_record(tmp_path) == RECORD
    (tmp_path / "daemon.json").write_text("{", encoding="utf-8")
    code, out, err = typed("status")
    assert (code, out) == (1, b"")
    assert err == b"error: daemon.json is not a valid service record\n"


def test_start_and_restart_print_the_frame_and_nothing_else(
    typed: Callable[..., tuple[int, bytes, bytes]],
    worker: FakeWorker,
    system: FakeSystem,
) -> None:
    code, out, err = typed("start")
    assert (code, out, err) == (0, worker.stdin.sent, b"")
    system.on_signal = lambda _sent: setattr(system, "now", None)
    code, again, err = typed("restart")
    assert (code, again, err) == (0, worker.stdin.sent, b"")
    assert again != out


def test_a_failure_prints_no_frame(
    typed: Callable[..., tuple[int, bytes, bytes]], worker: FakeWorker
) -> None:
    worker.serves, worker.code = False, 1
    code, out, err = typed("start")
    assert (code, out) == (1, b"")
    assert err == b"error: start failed: the server exited with code 1\n"


def test_stop_prints_stopped_also_when_it_was(
    typed: Callable[..., tuple[int, bytes, bytes]], tmp_path: Path, system: FakeSystem
) -> None:
    assert typed("stop") == (0, b"stopped\n", b"")
    _with_record(tmp_path, system, dataclasses.replace(OURS, start="start:2"))
    code, out, err = typed("stop")
    assert (code, out) == (1, b"")
    assert err.startswith(b"error: ")
    assert err.count(b"\n") == 1


@pytest.mark.parametrize(
    "words",
    [
        (),
        ("enable",),
        ("status", "--json"),
        ("start", "--port", "9000"),
        ("start", "--host", "0.0.0.0"),
        ("start", "--data-dir", "x"),
        ("stop", "--state-dir", "x"),
        ("restart", "now"),
    ],
    ids=" ".join,
)
def test_the_grammar_admits_nothing_else(
    typed: Callable[..., tuple[int, bytes, bytes]],
    worker: FakeWorker,
    words: tuple[str, ...],
) -> None:
    code, out, err = typed(*words)
    assert (code, out) == (2, b"")
    assert err.startswith(b"usage: ")
    assert worker.launches == []


def test_the_state_folder_is_absolute(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfdbinary: pytest.CaptureFixture[bytes],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", "relative")
    folders: list[Path] = []

    class Recorder:
        def __init__(self, folder: Path) -> None:
            folders.append(folder)

        def stop(self) -> None: ...

    monkeypatch.setattr(lifecycle, "Service", Recorder)
    assert cli.main(["service", "stop"]) == 0
    assert folders == [(tmp_path / "relative").resolve()]
    assert capfdbinary.readouterr().out == b"stopped\n"


def test_the_host_is_the_one_of_the_policy(
    service: Service, worker: FakeWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(entorno_servidor, "hostname_en_fuerza", lambda: "localhost")
    service.start()
    assert worker.launches[0][0][5] == "127.0.0.1"
    monkeypatch.setattr(entorno_servidor, "hostname_en_fuerza", lambda: "0.0.0.0")
    with pytest.raises(state.ServiceError):
        Service(
            worker.folder / "other",
            system=worker.system,
            probe=worker.probe,
            popen=worker,
        ).start()
    assert len(worker.launches) == 1


# --- The probe ---------------------------------------------------------------


@pytest.fixture
def answering() -> Iterator[Callable[[int, bytes], int]]:
    """A server on a port of its own that answers what it is told."""
    answer: list = [200, b""]

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(answer[0])
            self.end_headers()
            self.wfile.write(answer[1])

        def log_message(self, format: str, *args: object) -> None: ...

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()

    def set_answer(status: int, body: bytes) -> int:
        answer[:] = [status, body]
        return server.server_address[1]

    try:
        yield set_answer
    finally:
        server.shutdown()
        server.server_close()
        thread.join(PLAZO_HOLGADO_S)


def _info(instance: object) -> bytes:
    return json.dumps({"title": "x", "daemon_instance": instance}).encode()


def test_only_the_instance_itself_is_ready(
    answering: Callable[[int, bytes], int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    own = RECORD.instance
    port = answering(200, _info(own))
    assert lifecycle.probe("127.0.0.1", port, own) is Health.READY
    for status, body in (
        (200, _info(str(uuid.uuid4()))),
        (200, _info("")),
        (200, _info(None)),
        (200, b'{"title": "x"}'),
        (200, b"[]"),
        (200, b"not json"),
        (503, _info(own)),
        (302, _info(own)),
    ):
        answering(status, body)
        assert lifecycle.probe("127.0.0.1", port, own) is Health.FOREIGN
    answering(200, _info(""))
    assert lifecycle.probe("127.0.0.1", port, "") is Health.FOREIGN


@pytest.mark.parametrize(
    "head",
    [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 4000\r\n\r\n"],
    ids=["head", "body"],
)
def test_a_listener_that_drips_does_not_hold_the_command(
    head: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A028-security-04: each byte renewed the wait, and one question lasted as
    long as the listener wanted, with every other command waiting behind it."""
    monkeypatch.setattr(lifecycle, "_PROBE_TIMEOUT_S", 0.3)
    over = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def drip() -> None:
            connection, _address = listener.accept()
            with connection, contextlib.suppress(OSError):
                connection.sendall(head)
                while not over.wait(0.05):
                    connection.sendall(b"x")

        thread = threading.Thread(target=drip)
        thread.start()
        try:
            # It answers while the listener is still at it: that is the bound.
            port = listener.getsockname()[1]
            assert lifecycle.probe("127.0.0.1", port, RECORD.instance) is Health.SILENT
            assert thread.is_alive()
        finally:
            over.set()
            thread.join(PLAZO_HOLGADO_S)


def test_an_answer_that_is_too_long_is_not_the_worker(
    answering: Callable[[int, bytes], int],
) -> None:
    long = json.dumps({"daemon_instance": RECORD.instance, "x": "x" * 100_000})
    port = answering(200, long.encode())
    assert lifecycle.probe("127.0.0.1", port, RECORD.instance) is Health.FOREIGN


def test_a_port_nobody_serves_is_silent() -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert lifecycle.probe("127.0.0.1", port, RECORD.instance) is Health.SILENT


def test_a_foreground_server_publishes_no_instance() -> None:
    assert _server_info_payload(True)["daemon_instance"] == ""


def test_server_info_publishes_the_proof_of_its_launcher(monkeypatch):
    monkeypatch.setenv("MAG_LAUNCH_PROOF", "of-this-launch")
    app = FastAPI()
    _register_server_info(app, True)
    assert "MAG_LAUNCH_PROOF" not in os.environ
    served = TestClient(app).get("/api/server_info").json()
    assert served["launch_proof"] == "of-this-launch"


def test_server_info_has_no_proof_without_a_launcher(monkeypatch):
    monkeypatch.delenv("MAG_LAUNCH_PROOF", raising=False)
    app = FastAPI()
    _register_server_info(app, True)
    assert "launch_proof" not in TestClient(app).get("/api/server_info").json()


def test_the_worker_is_recorded_only_when_the_port_is_its_own(
    answering: Callable[[int, bytes], int], tmp_path: Path
) -> None:
    """A028-security-01: whoever took the port repeated the instance, which is
    public, and the worker recorded itself over that answer."""
    port = answering(200, _info(RECORD.instance))
    server = SimpleNamespace(started=False)
    looked = threading.Event()

    class Server:
        @property
        def started(self) -> bool:
            looked.set()
            return server.started

    with lifecycle.publication(tmp_path, RECORD.instance, "127.0.0.1", port, Server()):
        assert looked.wait(PLAZO_HOLGADO_S)
        looked.clear()
        assert looked.wait(PLAZO_HOLGADO_S)
        assert state.read_record(tmp_path) is None
        server.started = True
        limit = time.monotonic() + PLAZO_HOLGADO_S
        while (found := state.read_record(tmp_path)) is None:
            assert time.monotonic() < limit
            time.sleep(0.01)
    assert found.pid == os.getpid()


# --- The log -----------------------------------------------------------------


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_the_log_takes_whole_lines_without_credentials(tmp_path: Path) -> None:
    path = tmp_path / "service.log"
    file = log.LogFile(path)
    file.hide("the-session-token", None, "")
    sink = log.LineSink(file)
    sink.write(b"GET /ws?key=the-session-")
    assert not path.exists()
    sink.write(b"token\nkey sk-" + b"a1B2" * 10 + b"\nplain\nlast")
    sink.drain()
    lines = _read(path).splitlines()
    assert lines[0] == "GET /ws?key=[redacted]"
    assert lines[1].startswith("[redacted: ")
    assert lines[2:] == ["plain", "last"]


def test_a_line_without_end_is_left_out_whole(tmp_path: Path) -> None:
    path = tmp_path / "service.log"
    file = log.LogFile(path)
    file.hide("the-session-token")
    sink = log.LineSink(file)
    sink.write(b"x" * (log.LINE_LIMIT - 5) + b"the-session-")
    sink.write(b"token" + b"y" * 3 * log.LINE_LIMIT)
    sink.write(b"\nnext\n")
    assert _read(path) == "[a line that was too long is left out]\nnext\n"


def test_the_log_rotates_while_somebody_has_it_open(tmp_path: Path) -> None:
    path = tmp_path / "service.log"
    file = log.LogFile(path, limit=100)
    file.add(b"a")
    with open(path, "ab"):
        file.add(b"b" * 200)
    file.add(b"c")
    assert _read(path) == "c\n"
    assert _read(tmp_path / "service.log.1") == "a\n" + "b" * 200 + "\n"


# --- The foreground server ---------------------------------------------------


def _serve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run: Callable,
    home: Path | None = None,
) -> int:
    """`mag server` in this process, with `run` in the place of the network."""
    import uvicorn

    from multiagentg.infrastructure import proceso_privado
    from multiagentg.infrastructure.store.sqlite import SqliteStore

    opened: list[SqliteStore] = []
    real_start = SqliteStore.start

    async def tracked_start(store: SqliteStore) -> None:
        opened.append(store)
        await real_start(store)

    class FakeServer:
        def __init__(self, config: object) -> None:
            self.config = config

        def run(self) -> None:
            run()

    monkeypatch.setenv("MULTIAGENTG_HOME", str(home or tmp_path))
    for name in ("OH_PERSISTENCE_DIR", "OH_SECRET_KEY"):
        # Declared first, so that it is also what the test puts back.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setattr(canal_token, "read", lambda *_a, **_k: ("token", None))
    monkeypatch.setattr(proceso_privado, "no_volcable", lambda: True)
    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(SqliteStore, "start", tracked_start)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.chdir(tmp_path)
    try:
        return cli.main(["server", "--port", "18102", "--data-dir", str(tmp_path)])
    finally:
        # The process that serves ends with its store; this one goes on.
        for store in opened:
            asyncio.run(store.close())


def test_a_foreground_server_holds_the_lock_while_it_serves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[bool] = []
    code = _serve(
        tmp_path,
        monkeypatch,
        lambda: held.append(state.lifetime_lock_held(tmp_path, 0.0)),
    )
    assert (code, held) == (0, [True])
    assert state.lifetime_lock_held(tmp_path) is False


def test_a_server_that_fails_frees_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise RuntimeError("the port is taken")

    assert _serve(tmp_path, monkeypatch, broken) == 1
    assert state.lifetime_lock_held(tmp_path) is False


def test_a_server_of_another_folder_leaves_the_relay_record_of_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A028-behaviour-07: it wrote its own over the one of the service, and
    `mag server set` then found no server to tell."""
    home, other = tmp_path / "home", tmp_path / "other"
    home.mkdir()
    other.mkdir()
    service = relevo.escribir(home, 8082, "127.0.0.1", RECORD.instance)
    with retiene_el_candado(home / "mag.lock"):
        assert _serve(other, monkeypatch, lambda: None, home=home) == 0
        assert relevo.leer(home) == service
    own = relevo.leer(other)
    assert own is not None
    assert own.port == 18102
    # With nobody serving the home, it is where the commands look for a server.
    assert _serve(other, monkeypatch, lambda: None, home=home) == 0
    found = relevo.leer(home)
    assert found is not None
    assert found.port == 18102


def test_a_second_server_of_the_folder_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    served: list[bool] = []
    monkeypatch.setattr(cli, "_ESPERA_DEL_CANDADO_S", 0.0)
    with retiene_el_candado(tmp_path / "mag.lock"):
        code = _serve(tmp_path, monkeypatch, lambda: served.append(True))
    assert (code, served) == (1, [])
    assert "left running" in capsys.readouterr().out
    assert not (tmp_path / "motor.json").exists()


def test_a_second_server_is_refused_before_loading_the_first_one_again(
    tmp_path: Path,
) -> None:
    """A028-behaviour-04: the window waited up to 52 s for a server that was not
    going to start, while it loaded everything to find that out."""
    code = (
        "import sys\n"
        "from multiagentg.presentation import cli\n"
        "code = cli.main(['server', '--data-dir', sys.argv[1]])\n"
        "print('LOADED', 'multiagentg.infrastructure.agent_server' in sys.modules)\n"
        "sys.exit(code)\n"
    )
    with retiene_el_candado(tmp_path / "mag.lock"):
        done = subprocess.run(
            [sys.executable, "-c", code, str(tmp_path)],
            env=os.environ
            | {"PYTHONPATH": str(RAIZ / "src"), "MULTIAGENTG_HOME": str(tmp_path)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PLAZO_HOLGADO_S,
        )
    assert done.returncode == 1, done.stderr
    # The window shows what follows this mark (`motivo_del_cierre`).
    assert done.stdout.startswith("Error: another MultiAgentG server is using ")
    assert "LOADED False" in done.stdout


def test_an_instance_that_is_not_a_uuid_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["server", "--daemon-instance", "one"]) == 1
    assert "not a UUID" in capsys.readouterr().out


# --- The real worker ---------------------------------------------------------

SCENARIO = """
seen["before"] = mag("service", "status")
kept = folder / "conversations" / "0123" / "base_state.json"
kept.parent.mkdir(parents=True)
kept.write_text("{}", encoding="utf-8")

seen["start"] = mag("service", "start")
seen["first"] = record()
seen["command"] = system.inspect(seen["first"]["pid"]).command
seen["running"] = mag("service", "status")
seen["info"] = json.loads(get("/api/server_info")[1])
first = credentials(seen["start"][1])
seen["with_token"] = get("/api/sesion", first[0])[0]
seen["without_token"] = get("/api/sesion")[0]
seen["again"] = mag("service", "start")

foreground = subprocess.run(
    [sys.executable, "-m", "multiagentg.presentation.cli", "server",
     "--port", "0", "--data-dir", str(folder)],
    input=canal_token.frame("another-token"), capture_output=True,
)
seen["foreground"] = foreground.returncode, foreground.stdout.decode("utf-8", "replace")
seen["after_foreground"] = mag("service", "status")

seen["restart"] = mag("service", "restart")
seen["second"] = record()
second = credentials(seen["restart"][1])
seen["old_token"] = get("/api/sesion", first[0])[0]
seen["new_token"] = get("/api/sesion", second[0])[0]
seen["first_alive"] = alive(seen["first"])
seen["kept"] = kept.read_text(encoding="utf-8")

process.kill_tree(seen["second"]["pid"], system)
while alive(seen["second"]):
    system.sleep(0.1)
seen["killed"] = mag("service", "status")
seen["forgotten"] = mag("service", "status")

seen["third_start"] = mag("service", "start")
seen["third"] = record()
seen["stop"] = mag("service", "stop")
seen["third_alive"] = alive(seen["third"])
seen["record_left"] = (folder / "daemon.json").exists()
seen["after"] = mag("service", "status")
seen["stop_again"] = mag("service", "stop")

secrets_ = first + second + credentials(seen["third_start"][1])
seen["leaks"] = [
    path.name
    for path in folder.rglob("*")
    if path.is_file() and any(s.encode() in path.read_bytes() for s in secrets_)
]
"""


RELAY = """
def note(name):
    found = record()
    seen[name] = {
        **found,
        "alive": alive(found),
        "leads": WINDOWS or os.getpgid(found["pid"]) == found["pid"],
        "info": json.loads(get("/api/server_info")[1]),
        "status": mag("service", "status"),
        "token": get("/api/sesion", first[0])[0],
    }


seen["start"] = mag("service", "start")
first = credentials(seen["start"][1])
note("original")
seen["set"] = mag("server", "set", "env", "MAG_PROBE", "a-value-nobody-prints")
note("after_set")
seen["original_alive"] = alive(seen["original"])
seen["unset"] = mag("server", "unset", "env", "MAG_PROBE")
note("after_unset")
seen["restart"] = mag("service", "restart")
seen["restarted"] = record()
seen["relayed_alive"] = alive(seen["after_unset"])
seen["set_again"] = mag("server", "set", "env", "MAG_PROBE", "a-value-nobody-prints")
seen["last"] = record()
seen["stop"] = mag("service", "stop")
seen["last_alive"] = alive(seen["last"])
seen["after"] = mag("service", "status")
"""


@pytest.fixture(scope="module")
def seen(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return run_scenario(tmp_path_factory.mktemp("service"), SCENARIO)


def test_the_real_service_goes_through_its_states(seen: dict) -> None:
    assert seen["before"] == [0, "stopped\n", ""]
    assert seen["running"] == [0, "running\n", ""]
    assert seen["killed"] == [0, "failed\n", ""]
    assert seen["forgotten"] == [0, "stopped\n", ""]
    assert seen["stop"] == [0, "stopped\n", ""]
    assert seen["after"] == [0, "stopped\n", ""]
    assert seen["stop_again"] == [0, "stopped\n", ""]
    assert seen["third_alive"] is False
    assert seen["record_left"] is False


def test_the_real_start_answers_with_credentials_that_work(seen: dict) -> None:
    code, frame, errors = seen["start"]
    assert (code, errors) == (0, "")
    assert frame.startswith("mag-canal-v1 {")
    assert frame.count("\n") == 1
    assert seen["with_token"] == 200
    assert seen["without_token"] == 401
    assert seen["info"]["daemon_instance"] == seen["first"]["instance"]


def test_the_real_credentials_stay_out_of_disk_and_command_line(seen: dict) -> None:
    assert seen["leaks"] == []
    assert seen["first"]["instance"] in seen["command"]
    assert _credentials(seen["start"][1].encode())[0] not in seen["command"]


def test_the_real_worker_is_not_duplicated(seen: dict) -> None:
    code, out, errors = seen["again"]
    assert (code, out) == (1, "")
    assert "already running" in errors
    code, out = seen["foreground"]
    assert code == 1
    assert "left running" in out
    assert seen["after_foreground"] == [0, "running\n", ""]


def test_the_real_restart_renews_the_worker_and_keeps_the_conversations(
    seen: dict,
) -> None:
    assert seen["restart"][0] == 0
    first, second = seen["first"], seen["second"]
    assert first["instance"] != second["instance"]
    assert first["start_identity"] != second["start_identity"]
    assert seen["first_alive"] is False
    assert (seen["old_token"], seen["new_token"]) == (401, 200)
    assert seen["kept"] == "{}"


def test_the_real_worker_writes_its_log(seen: dict) -> None:
    assert "MultiAgentG server en http://127.0.0.1:" in seen["log"]
    # A028-behaviour-02: the stop is a request the worker answers, on Windows too.
    assert "Application shutdown complete" in seen["log"]


@pytest.fixture(scope="module")
def relayed(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return run_scenario(tmp_path_factory.mktemp("relay"), RELAY)


def test_the_real_relay_keeps_the_service_and_changes_the_process(
    relayed: dict,
) -> None:
    original = relayed["original"]
    assert relayed["original_alive"] is False
    for command, name in (("set", "after_set"), ("unset", "after_unset")):
        assert relayed[command][0] == 0, relayed[command]
        assert "servidor reiniciado" in relayed[command][1]
        now = relayed[name]
        assert now["instance"] == original["instance"] == now["info"]["daemon_instance"]
        assert now["created_at"] == original["created_at"]
        assert now["started_at"] > original["started_at"]
        assert now["start_identity"] != original["start_identity"]
        assert now["info"]["arranque"] != original["info"]["arranque"]
        assert now["alive"] is True
        assert now["leads"] is True
        assert now["status"] == [0, "running\n", ""]
        # The credentials of `start` are still the ones of the service.
        assert now["token"] == 200


def test_the_real_relayed_worker_can_be_restarted_and_stopped(relayed: dict) -> None:
    assert relayed["restart"][0] == 0, relayed["restart"]
    assert relayed["relayed_alive"] is False
    assert relayed["restarted"]["instance"] != relayed["original"]["instance"]
    assert relayed["set_again"][0] == 0, relayed["set_again"]
    assert relayed["last"]["instance"] == relayed["restarted"]["instance"]
    assert relayed["stop"] == [0, "stopped\n", ""]
    assert relayed["last_alive"] is False
    assert relayed["after"] == [0, "stopped\n", ""]


def test_the_real_relay_prints_no_value_and_keeps_one_log(relayed: dict) -> None:
    everything = json.dumps(relayed)
    assert "a-value-nobody-prints" not in everything
    assert relayed["log"].count("MultiAgentG server en http://127.0.0.1:") == 5


def test_the_waits_of_the_product_are_the_ones_of_the_spec() -> None:
    # The window waits as long for the same server (A028-behaviour-06).
    window = (RAIZ / "desktop-tauri/src/motor.rs").read_text(encoding="utf-8")
    assert f"LISTO_TIMEOUT_SEGS: u64 = {Timing().ready_s:.0f};" in window
    # A command waits for the longest one that may be in progress: a relay.
    longest = relevo.ESPERA_ARRANQUE_S + Timing().ready_s
    assert longest < state.OPERATION_WAIT_S
    assert Timing().stop_s == relevo.ESPERA_S
    assert relevo.DRENAJE_S < relevo.ESPERA_S
