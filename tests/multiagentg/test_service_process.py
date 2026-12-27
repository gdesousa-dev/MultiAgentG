"""Who a pid is, and the only sequence that may stop it (spec 028, R6 and R7).

The matrix runs on a fake system, for both platforms on either of them; the
real half asks and stops short-lived children this file starts.
"""

import dataclasses
import os
import signal
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from multiagentg.infrastructure.agent_server import relevo
from multiagentg.infrastructure.service import farewell, process, state
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

RAIZ = Path(__file__).resolve().parents[2]
INSTANCE = "0e4e2f8e-5a0f-4a53-9b5e-3f1f6d1f0a11"
PID = 4242
COMMAND = (
    "python -m multiagentg.presentation.cli server --host 127.0.0.1 "
    f"--port 8082 --data-dir /state --daemon-instance {INSTANCE}"
)
OURS = process.ProcessInfo(start="start:1", command=COMMAND)
RECORD = state.ServiceRecord(
    instance=INSTANCE,
    pid=PID,
    host="127.0.0.1",
    port=8082,
    created_at="2026-12-26T10:00:00+00:00",
    started_at="2026-12-26T10:00:05+00:00",
    start_identity="start:1",
)

GRACEFUL = {
    "win32": ("farewell", INSTANCE, 4242),
    "linux": ("killpg", 4242, 15),
}
FORCED = {
    "win32": ("taskkill", "/PID", "4242", "/T", "/F"),
    "linux": ("killpg", 4242, 9),
}


class FakeSystem(process.System):
    """A system whose only process is `now`, with a clock that `sleep` moves."""

    def __init__(self, platform: str, now: process.ProcessInfo | None = OURS) -> None:
        super().__init__(platform)
        self.now = now
        self.time = 0.0
        self.signals: list[tuple] = []
        self.signal_times: list[float] = []
        self.on_signal: Callable[[tuple], None] = lambda _signal: None
        self.on_sleep: Callable[[float], None] = lambda _time: None
        self.unreadable = False
        #: The processes with another pid.
        self.others: dict[int, process.ProcessInfo | None] = {}

    def inspect(self, pid: int) -> process.ProcessInfo | None:
        if pid in self.others:
            return self.others[pid]
        assert pid == PID
        if self.unreadable:
            raise process.IdentityError("access denied")
        return self.now

    def _signal(self, sent: tuple) -> None:
        self.signals.append(sent)
        self.signal_times.append(self.time)
        self.on_signal(sent)

    def taskkill(self, *arguments: str) -> None:
        self._signal(("taskkill", *arguments))

    def farewell(self, instance: str, pid: int) -> None:
        self._signal(("farewell", instance, pid))

    def killpg(self, pid: int, number: int) -> None:
        self._signal(("killpg", pid, number))

    def clock(self) -> float:
        return self.time

    def sleep(self, seconds: float) -> None:
        self.time += seconds
        self.on_sleep(self.time)


@pytest.fixture(params=["win32", "linux"])
def system(request: pytest.FixtureRequest) -> FakeSystem:
    return FakeSystem(request.param)


# --- Identity ----------------------------------------------------------------


def test_the_recorded_process_is_recognised() -> None:
    assert process.identify(RECORD, OURS) is process.Identity.MATCH


def test_no_process_is_absent() -> None:
    assert process.identify(RECORD, None) is process.Identity.ABSENT


@pytest.mark.parametrize(
    "found",
    [
        dataclasses.replace(OURS, start="start:2"),
        dataclasses.replace(OURS, command="notepad.exe"),
        dataclasses.replace(OURS, command=COMMAND.replace("0e4e2f8e", "ffffffff")),
        dataclasses.replace(OURS, command=COMMAND.replace("--daemon-instance ", "")),
        dataclasses.replace(OURS, command=f"grep --daemon-instance {INSTANCE}"),
        dataclasses.replace(OURS, command=COMMAND + "0"),
    ],
    ids=["start", "command", "uuid", "no-flag", "another-program", "longer-uuid"],
)
def test_a_live_pid_alone_is_never_the_worker(found: process.ProcessInfo) -> None:
    assert process.identify(RECORD, found) is process.Identity.FOREIGN


def test_a_process_that_only_shows_its_start_is_told_apart_by_it() -> None:
    """A028-behaviour-05: a pid that a system process has now. Its start is
    enough to say it is not the worker, and not enough to say it is."""
    other = process.ProcessInfo("start:2", None)
    assert process.identify(RECORD, other) is process.Identity.FOREIGN
    with pytest.raises(process.IdentityError):
        process.identify(RECORD, dataclasses.replace(OURS, command=None))


# --- The stop sequence -------------------------------------------------------


def test_the_wait_is_the_one_of_the_relay() -> None:
    assert process.STOP_WAIT_S == relevo.ESPERA_S == 60.0


@pytest.mark.parametrize(
    "found", [None, dataclasses.replace(OURS, start="start:2")], ids=["gone", "reused"]
)
def test_a_mismatch_sends_no_signal(
    system: FakeSystem, found: process.ProcessInfo | None
) -> None:
    system.now = found
    with pytest.raises(process.StopError):
        process.stop(RECORD, system)
    assert system.signals == []


def test_an_unreadable_process_sends_no_signal(system: FakeSystem) -> None:
    system.unreadable = True
    with pytest.raises(process.IdentityError):
        process.stop(RECORD, system)
    assert system.signals == []


def test_a_graceful_exit_needs_no_force(system: FakeSystem) -> None:
    def leaves_at_ten(time: float) -> None:
        if time >= 10:
            system.now = None

    system.on_sleep = leaves_at_ten
    process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform]]


def test_force_comes_only_after_the_whole_wait(system: FakeSystem) -> None:
    def dies_by_force(sent: tuple) -> None:
        if sent == FORCED[system.platform]:
            system.now = None

    system.on_signal = dies_by_force
    process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform], FORCED[system.platform]]
    assert system.signal_times[1] - system.signal_times[0] >= 60.0


def test_the_wait_can_be_shortened(system: FakeSystem) -> None:
    system.on_signal = lambda sent: (
        setattr(system, "now", None) if sent == FORCED[system.platform] else None
    )
    process.stop(RECORD, system, wait_s=1.0)
    assert 1.0 <= system.signal_times[1] < 2.0


def test_a_pid_reused_during_the_wait_is_not_forced(system: FakeSystem) -> None:
    """The recorded process left, and its number belongs to somebody else now."""
    system.on_signal = lambda _sent: setattr(
        system, "now", process.ProcessInfo("start:2", "notepad.exe")
    )
    process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform]]


def test_an_identity_that_stops_matching_is_not_forced(system: FakeSystem) -> None:
    """The same process under another command: nobody can say it left."""
    system.on_signal = lambda _sent: setattr(
        system, "now", dataclasses.replace(OURS, command="something else")
    )
    with pytest.raises(process.StopError):
        process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform]]


def test_an_identity_that_cannot_be_read_again_is_not_forced(
    system: FakeSystem,
) -> None:
    system.on_signal = lambda _sent: setattr(system, "unreadable", True)
    with pytest.raises(process.IdentityError):
        process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform]]


def test_a_refused_request_is_not_a_success(system: FakeSystem) -> None:
    def refused(sent: tuple) -> None:
        if sent == GRACEFUL[system.platform]:
            raise OSError("refused")
        system.now = None

    system.on_signal = refused
    process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform], FORCED[system.platform]]
    assert system.signal_times[1] >= 60.0


def test_a_survivor_is_an_error(system: FakeSystem) -> None:
    with pytest.raises(process.StopError, match="still running"):
        process.stop(RECORD, system)
    assert system.signals == [GRACEFUL[system.platform], FORCED[system.platform]]


# --- The real system ---------------------------------------------------------

#: A child that answers nothing: its arguments are the ones of a worker.
SLEEPER = "import sys, time; print('up', flush=True); time.sleep(600)"


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    options: dict = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    started = subprocess.Popen(
        [
            getattr(sys, "_base_executable", sys.executable),
            "-c",
            SLEEPER,
            "multiagentg.presentation.cli",
            "--daemon-instance",
            INSTANCE,
        ],
        stdout=subprocess.PIPE,
        **options,
    )
    try:
        assert started.stdout is not None
        assert started.stdout.readline().strip() == b"up"
        yield started
    finally:
        started.kill()
        started.communicate(timeout=PLAZO_HOLGADO_S)


def _record_of(pid: int) -> state.ServiceRecord:
    info = process.System().inspect(pid)
    assert info is not None
    return dataclasses.replace(RECORD, pid=pid, start_identity=info.start)


def test_a_real_process_keeps_its_identity(child: subprocess.Popen[bytes]) -> None:
    record = _record_of(child.pid)
    again = process.System().inspect(child.pid)
    assert process.identify(record, again) is process.Identity.MATCH
    other = dataclasses.replace(record, instance=str(uuid.uuid4()))
    assert process.identify(other, again) is process.Identity.FOREIGN


def test_the_query_of_a_system_without_proc_also_tells_them_apart(
    child: subprocess.Popen[bytes],
) -> None:
    query = process._inspect_windows if sys.platform == "win32" else process._ask_ps
    found = query(child.pid)
    assert found is not None
    record = dataclasses.replace(RECORD, pid=child.pid, start_identity=found.start)
    assert process.identify(record, query(child.pid)) is process.Identity.MATCH


def test_every_process_of_the_system_can_be_told_from_the_worker() -> None:
    """Those of other users and of the system included: after a reboot any of
    them may have the recorded pid."""
    system = process.System()
    if sys.platform == "win32":
        pids = [entry.pid for entry in process._windows_processes()]
        assert 4 in pids
    else:
        pids = [int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit()]
        assert 1 in pids
    recorded = {
        process.identify(dataclasses.replace(RECORD, pid=pid), system.inspect(pid))
        for pid in pids
        if pid > 1 or sys.platform != "win32"
    }
    assert process.Identity.MATCH not in recorded
    assert process.Identity.FOREIGN in recorded


def test_the_two_ways_of_reading_a_start_agree(
    child: subprocess.Popen[bytes],
) -> None:
    if sys.platform != "win32":
        # There the start is readable for every process: there is one way only.
        found = process.from_proc(1, Path("/proc"))
        assert found is not None
        assert found.start.startswith("proc:")
        return
    found = process.System().inspect(child.pid)
    assert found is not None
    starts = {entry.pid: entry.start for entry in process._windows_processes()}
    assert starts[child.pid] == found.start


def test_a_command_line_the_system_refuses_is_not_the_whole_answer(
    child: subprocess.Popen[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With rights to open it, a process may still not give its command line. Its
    start alone says it is another one; only the recorded start needs the line."""
    if sys.platform != "win32":
        # There an unreadable command line is the ps and /proc tests' matter.
        assert process.System().inspect(child.pid) is not None
        return
    readable = process.System().inspect(child.pid)
    assert readable is not None
    # A query the system does not know is refused like that one.
    monkeypatch.setattr(process, "_COMMAND_LINE_INFORMATION", 0x7FFF)
    found = process.System().inspect(child.pid)
    assert found == process.ProcessInfo(start=readable.start, command=None)
    other = dataclasses.replace(RECORD, pid=child.pid)
    assert process.identify(other, found) is process.Identity.FOREIGN
    with pytest.raises(process.IdentityError):
        process.identify(
            dataclasses.replace(other, start_identity=readable.start), found
        )


def test_two_real_processes_have_different_identities(
    child: subprocess.Popen[bytes],
) -> None:
    own, other = (process.System().inspect(pid) for pid in (os.getpid(), child.pid))
    assert own is not None
    assert other is not None
    assert own.start != other.start


def test_a_real_process_that_ended_is_absent(child: subprocess.Popen[bytes]) -> None:
    """Also before its parent collects it: a zombie holds nothing."""
    record = _record_of(child.pid)
    child.kill()
    system = process.System()
    limit = system.clock() + PLAZO_HOLGADO_S
    while system.inspect(child.pid) is not None and system.clock() < limit:
        system.sleep(0.05)
    assert process.identify(record, system.inspect(child.pid)) is (
        process.Identity.ABSENT
    )


def test_a_process_that_is_ending_can_always_be_asked_about() -> None:
    """Windows refuses its command line for a moment before it is over, and that
    is the moment in which `stop` asks whether it is gone."""
    system = process.System()
    for _ in range(10):
        # Memory to give back makes the end last longer than one query.
        ending = subprocess.Popen(
            [
                getattr(sys, "_base_executable", sys.executable),
                "-c",
                "x = b'x' * 50_000_000; print('up', flush=True); input()",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        try:
            assert ending.stdout is not None
            assert ending.stdout.readline().strip() == b"up"
            ending.kill()
            limit = system.clock() + PLAZO_HOLGADO_S
            while system.inspect(ending.pid) is not None:
                assert system.clock() < limit
        finally:
            ending.kill()
            ending.communicate(timeout=PLAZO_HOLGADO_S)


def test_a_real_process_is_stopped(child: subprocess.Popen[bytes]) -> None:
    process.stop(_record_of(child.pid), process.System(), wait_s=2.0)
    assert child.wait(timeout=PLAZO_HOLGADO_S) != 0


def test_a_real_process_of_another_instance_survives(
    child: subprocess.Popen[bytes],
) -> None:
    foreign = dataclasses.replace(_record_of(child.pid), instance=str(uuid.uuid4()))
    with pytest.raises(process.StopError):
        process.stop(foreign, process.System(), wait_s=0.0)
    assert child.poll() is None


# --- The request to leave ----------------------------------------------------

#: A worker that only knows how to be asked to leave, and says how it did.
POLITE = """
import os, signal, sys, threading
from multiagentg.infrastructure.service import farewell

asked = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: asked.set())
farewell.listen(sys.argv[-1], os.getpid(), asked.set)
print("up", flush=True)
while not asked.wait(0.1):
    pass
print("asked", flush=True)
sys.exit(7)
"""


@pytest.fixture
def polite() -> Iterator[subprocess.Popen[bytes]]:
    options: dict = {} if sys.platform == "win32" else {"start_new_session": True}
    environment = os.environ | {"PYTHONPATH": str(RAIZ / "src")}
    options |= relevo.detached_launch(environment)
    started = subprocess.Popen(
        [
            sys.executable,
            "-c",
            POLITE,
            "multiagentg.presentation.cli",
            "--daemon-instance",
            INSTANCE,
        ],
        stdout=subprocess.PIPE,
        **options,
    )
    try:
        assert started.stdout is not None
        assert started.stdout.readline().strip() == b"up"
        yield started
    finally:
        started.kill()
        started.communicate(timeout=PLAZO_HOLGADO_S)


def test_a_real_worker_leaves_on_its_own_when_it_is_asked(
    polite: subprocess.Popen[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    forced: list[int] = []
    monkeypatch.setattr(process, "kill_tree", lambda pid, _system: forced.append(pid))
    process.stop(_record_of(polite.pid), process.System())
    assert polite.wait(timeout=PLAZO_HOLGADO_S) == 7
    assert forced == []


def test_only_the_user_of_the_worker_may_ask_it() -> None:
    """The access list names one user and nobody else: neither everyone, nor the
    administrators, nor the other sessions."""
    if sys.platform != "win32":
        # There the request is a signal, and the kernel makes the same check.
        with pytest.raises(OSError, match="only exist on Windows"):
            farewell.ask(INSTANCE, os.getpid())
        return
    name = farewell._name(INSTANCE, os.getpid())
    handle = farewell._create_event(name)
    try:
        only_this_user = f"D:P(A;;0x1f0003;;;{farewell._user_sid()})"
        assert _access_list_of(handle) == _as_the_system_writes(only_this_user)
        with pytest.raises(OSError, match=r"."):
            farewell._create_event(name)
    finally:
        farewell._kernel32().CloseHandle(handle)
    with pytest.raises(OSError, match=r"."):
        farewell.ask(INSTANCE, os.getpid())


def _access_list_of(handle: int) -> str:
    """The access list the system keeps for an object, in its own notation."""
    if sys.platform != "win32":
        raise OSError("access lists only exist on Windows")
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel_object, dacl = 6, 4
    descriptor, text = ctypes.c_void_p(), ctypes.c_wchar_p()
    advapi32.GetSecurityInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.DWORD,
        *[ctypes.c_void_p] * 4,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    failed = advapi32.GetSecurityInfo(
        handle, kernel_object, dacl, None, None, None, None, ctypes.byref(descriptor)
    )
    assert not failed
    assert advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, 1, dacl, ctypes.byref(text), None
    )
    assert text.value is not None
    return text.value


def _as_the_system_writes(access_list: str) -> str:
    """The same list as the system spells it: some accounts have a short name,
    such as `LA` for the built-in administrator."""
    if sys.platform != "win32":
        raise OSError("access lists only exist on Windows")
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    descriptor, text = ctypes.c_void_p(), ctypes.c_wchar_p()
    assert advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        ctypes.c_wchar_p(access_list), 1, ctypes.byref(descriptor), None
    )
    dacl = wintypes.DWORD(4)
    assert advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, 1, dacl, ctypes.byref(text), None
    )
    assert text.value is not None
    return text.value


# --- The two POSIX queries, on text ------------------------------------------


def _proc(tmp_path: Path, stat: str, cmdline: bytes) -> Path:
    folder = tmp_path / "proc"
    (folder / "sys/kernel/random").mkdir(parents=True)
    (folder / "sys/kernel/random/boot_id").write_text("boot-1\n")
    (folder / str(PID)).mkdir()
    (folder / str(PID) / "stat").write_text(stat)
    (folder / str(PID) / "cmdline").write_bytes(cmdline)
    return folder


def _stat(state_letter: str = "S") -> str:
    """The 52 fields of `stat`; the 22nd is the start, and a name may hold `) S`."""
    return f"{PID} (py) S thon) {state_letter} " + " ".join(map(str, range(4, 53)))


def test_the_kernel_answers_with_boot_and_ticks(tmp_path: Path) -> None:
    folder = _proc(tmp_path, _stat(), b"python\0-m\0multiagentg.presentation.cli\0")
    assert process.from_proc(PID, folder) == process.ProcessInfo(
        start="proc:boot-1:22", command="python -m multiagentg.presentation.cli"
    )


def test_the_kernel_answers_a_zombie_as_absent(tmp_path: Path) -> None:
    assert process.from_proc(PID, _proc(tmp_path, _stat("Z"), b"")) is None
    assert process.from_proc(PID + 1, tmp_path / "proc") is None


def test_ps_answers_where_there_is_no_proc() -> None:
    line = f"Ss   Sat Dec 26 10:00:00 2026 {COMMAND}\n"
    assert process.from_ps(0, line, "") == process.ProcessInfo(
        start="ps:Sat Dec 26 10:00:00 2026", command=COMMAND
    )
    assert process.from_ps(0, "Z+ Sat Dec 26 10:00:00 2026 <defunct>\n", "") is None
    assert process.from_ps(1, "", "") is None


@pytest.mark.parametrize("answer", [(1, "", "ps: denied"), (0, "S garbage", "")])
def test_an_answer_of_ps_that_says_nothing_is_an_error(
    answer: tuple[int, str, str],
) -> None:
    with pytest.raises(process.IdentityError):
        process.from_ps(*answer)


def test_the_signals_are_the_ones_of_posix() -> None:
    assert getattr(signal, "SIGKILL", 9) == process.SIGKILL
