"""What the runner package promises beyond `test_slice2_runner.py`."""

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from multiagentg.domain.models import HarnessEvent
from multiagentg.infrastructure.runner import (
    InterprocessFileLock,
    ManagedProcess,
    SpawnConfig,
    build_managed_env,
    ensure_atexit_registered,
    kill_all_best_effort,
    kill_pid_tree_best_effort,
    register_pid,
    spawn_process,
    terminate_process,
    unregister_pid,
)
from tests.multiagentg.plazos import MARGEN_S, PLAZO_PROCESO_S

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]

# Another program that takes the same lock with the operating system's own call: the
# first byte of the file on Windows, the whole file (`flock`) elsewhere.
FOREIGN_HOLDER = """
import os, sys
handle = open(sys.argv[1], "a+b")
if os.name == "nt":
    import msvcrt
    handle.seek(0)
    take = lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    take = lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
try:
    take()
except OSError:
    print("busy", flush=True)
else:
    print("held", flush=True)
    sys.stdin.read()
"""


def _foreign(path: Path) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", FOREIGN_HOLDER, str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        errors="replace",
    )


def _said(process: subprocess.Popen[str]) -> str:
    assert process.stdout is not None
    return process.stdout.readline().strip()


# ------------------------------------------------------------------------ lock
def test_the_lock_creates_its_folder_and_leaves_its_file(tmp_path: Path):
    path = tmp_path / "a" / "b" / "state.lock"
    lock = InterprocessFileLock(path)
    assert not path.parent.exists()
    assert lock.acquire() is True
    lock.release()
    assert path.is_file()


def test_the_lock_keeps_what_the_file_already_said(tmp_path: Path):
    path = tmp_path / "state.lock"
    path.write_bytes(b"content")
    with InterprocessFileLock(path):
        pass
    assert path.read_bytes() == b"content"


def test_acquiring_twice_and_releasing_twice_is_harmless(tmp_path: Path):
    path = tmp_path / "state.lock"
    lock, other = InterprocessFileLock(path), InterprocessFileLock(path)
    lock.release()
    assert lock.acquire() is True
    assert lock.acquire() is True
    lock.release()
    assert other.acquire() is True
    lock.release()
    assert lock.acquire() is False
    other.release()


def test_waiting_ends_at_the_timeout(tmp_path: Path):
    path = tmp_path / "state.lock"
    with InterprocessFileLock(path):
        start = time.monotonic()
        waiting = InterprocessFileLock(path)
        assert waiting.acquire(wait=True, timeout=0.2, poll_interval=0.02) is False
        assert 0.2 <= time.monotonic() - start < 0.2 + MARGEN_S


def test_a_negative_timeout_is_an_error(tmp_path: Path):
    path = tmp_path / "state.lock"
    with pytest.raises(ValueError, match="timeout"):
        InterprocessFileLock(path).acquire(wait=True, timeout=-1)


def test_the_lock_is_released_when_the_block_raises(tmp_path: Path):
    path = tmp_path / "state.lock"
    with pytest.raises(KeyError), InterprocessFileLock(path):
        raise KeyError
    with InterprocessFileLock(path) as lock:
        assert isinstance(lock, InterprocessFileLock)


def test_another_program_holding_the_region_keeps_us_out_until_it_dies(tmp_path: Path):
    path = tmp_path / "state.lock"
    path.write_bytes(b"\0")
    lock = InterprocessFileLock(path)
    with _foreign(path) as holder:
        try:
            assert _said(holder) == "held"
            assert lock.acquire() is False
        finally:
            holder.kill()
    assert lock.acquire(wait=True, timeout=10) is True
    lock.release()


def test_our_lock_keeps_another_program_out(tmp_path: Path):
    path = tmp_path / "state.lock"
    with InterprocessFileLock(path), _foreign(path) as other:
        assert _said(other) == "busy"


# -------------------------------------------------------------------- registry
def test_the_registered_processes_die_together():
    children = [subprocess.Popen(SLEEPER) for _ in range(3)]
    try:
        for child in children:
            register_pid(child.pid)
        unregister_pid(children[2].pid)
        kill_all_best_effort()
        for child in children[:2]:
            assert child.wait(timeout=20) != 0
        assert children[2].poll() is None
    finally:
        for child in children:
            child.kill()
            child.wait(timeout=20)


def test_the_registry_shrugs_at_what_is_not_there():
    finished = subprocess.Popen([sys.executable, "-c", ""])
    finished.wait(timeout=20)
    register_pid(0)
    unregister_pid(0)
    unregister_pid(finished.pid)
    kill_pid_tree_best_effort(0)
    kill_pid_tree_best_effort(finished.pid)
    kill_all_best_effort()
    ensure_atexit_registered()
    ensure_atexit_registered()


def test_the_registered_processes_die_when_the_interpreter_exits():
    source = (
        "import subprocess, sys\n"
        "from multiagentg.infrastructure.runner import register_pid\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; print(1, flush=True); "
        f"time.sleep({PLAZO_PROCESO_S})'])\n"
        "register_pid(child.pid)\n"
    )
    # The grandchild shares our pipe, so reading it ends only when the child is dead:
    # one left alive sleeps past the timeout.
    done = subprocess.run(
        [sys.executable, "-c", source],
        stdout=subprocess.PIPE,
        timeout=PLAZO_PROCESO_S,
        check=True,
    )
    assert done.returncode == 0


# ----------------------------------------------------------------------- spawn
def test_the_managed_environment():
    base = {
        "KEPT": "1",
        "TERM": "xterm",
        "ANTHROPIC_API_KEY": "k",
        "ANTHROPIC_BASE_URL": "u",
        "ANTHROPIC_MODEL": "m",
    }
    copy = dict(base)
    assert build_managed_env(base) == {
        "KEPT": "1",
        "TERM": "dumb",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "DISABLE_AUTOUPDATER": "1",
        "ANTHROPIC_API_KEY": "k",
    }
    assert base == copy


def test_without_a_base_the_environment_is_ours(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAG_CONTRACT_PROBE", "here")
    assert build_managed_env()["MAG_CONTRACT_PROBE"] == "here"


async def _events(tmp_path: Path, source: str, expected: int) -> list[HarnessEvent]:
    events: list[HarnessEvent] = []
    arrived = asyncio.Event()

    async def sink(event: HarnessEvent) -> None:
        events.append(event)
        if len(events) == expected:
            arrived.set()

    config = SpawnConfig(cwd=tmp_path, command=[sys.executable, "-c", source])
    managed = await spawn_process(config, sink, generation="g")
    try:
        assert isinstance(managed, ManagedProcess)
        assert managed.pid == managed.process.pid
        await asyncio.wait_for(arrived.wait(), timeout=30)
        assert await asyncio.wait_for(managed.process.wait(), timeout=30) == 0
    finally:
        unregister_pid(managed.pid)
    assert len(events) == expected
    return events


@pytest.mark.asyncio
async def test_each_line_becomes_an_event_in_order(tmp_path: Path):
    lines = [
        json.dumps({"type": "item", "text": "before"}),
        "plain text",
        "",
        json.dumps({"session_id": "s1", "type": "message", "content": "body"}),
        json.dumps({"session_id": "s2", "turn_id": "t", "item_id": "i", "title": "T"}),
    ]
    source = f"import os; print(os.getcwd()); print({chr(10).join(lines)!r})"
    where, first, notice, message, last = await _events(tmp_path, source, 5)
    assert where.message is not None and Path(where.message).samefile(tmp_path)
    assert {e.generation for e in (first, notice, message, last)} == {"g"}
    # The first session id seen is the thread of that event and of the later ones.
    assert [e.thread_id for e in (first, notice, message, last)] == [
        None,
        None,
        "s1",
        "s1",
    ]
    assert (notice.kind, notice.message, notice.item) == ("notice", "plain text", None)
    assert first.item is not None and message.item is not None and last.item is not None
    assert first.kind == message.kind == last.kind == "item"
    assert (first.item.turn_id, first.item.kind, first.item.text) == (
        "turn-0",
        "item",
        "before",
    )
    assert first.item.item_id
    assert (message.item.kind, message.item.text) == ("message", "body")
    assert (last.item.turn_id, last.item.item_id, last.item.title) == ("t", "i", "T")
    # Without a text of its own, the item shows the whole object.
    assert json.loads(last.item.text) == last.raw == last.item.raw


@pytest.mark.asyncio
async def test_a_child_receives_the_managed_environment(tmp_path: Path):
    source = "import os; print(os.environ['TERM'], os.environ['DISABLE_TELEMETRY'])"
    (event,) = await _events(tmp_path, source, 1)
    assert event.message == "dumb 1"


@pytest.mark.asyncio
async def test_a_program_that_does_not_exist_raises(tmp_path: Path):
    async def sink(event: HarnessEvent) -> None:
        raise AssertionError(event)

    config = SpawnConfig(cwd=tmp_path, command=[str(tmp_path / "missing-program")])
    with pytest.raises(FileNotFoundError):
        await spawn_process(config, sink, generation="g")


# ------------------------------------------------------------ what must not break
@pytest.mark.asyncio
async def test_json_that_is_not_an_object_is_a_notice(tmp_path: Path):
    deep = "[" * 100_000  # too nested to parse, and too long for a command line
    lines = ["5", "[1]", '"word"', "null", deep, '{"text": "after"}']
    short = [line for line in lines if line != deep]
    source = (
        f"lines = {short!r}; lines.insert(4, '[' * 100_000); print(*lines, sep=chr(10))"
    )
    *notices, after = await _events(tmp_path, source, len(lines))
    assert [e.kind for e in notices] == ["notice"] * len(notices)
    assert [e.message for e in notices] == lines[:-1]
    assert after.item is not None and after.item.text == "after"


@pytest.mark.asyncio
async def test_a_child_that_fills_standard_error_does_not_hang(tmp_path: Path):
    source = "import sys; sys.stderr.write('e' * 3_000_000); print('done')"
    (event,) = await _events(tmp_path, source, 1)
    assert event.message == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("length", [200_000, 16 * 1024 * 1024])
async def test_a_long_line_arrives_whole(tmp_path: Path, length: int):
    source = f"print('x' * {length}); print('after')"
    long, after = await _events(tmp_path, source, 2)
    assert long.message is not None and len(long.message) == length
    assert after.message == "after"


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["\\n", ""])
async def test_a_line_over_the_limit_is_one_notice(tmp_path: Path, ending: str):
    over = 16 * 1024 * 1024 + 1
    after = "print('after')" if ending else "pass"
    source = f"import sys; sys.stdout.write('x' * {over} + '{ending}'); {after}"
    events = await _events(tmp_path, source, 2 if ending else 1)
    assert [e.kind for e in events] == ["notice"] * len(events)
    message = events[0].message
    assert message is not None and "16 MiB" in message and len(message) < 200
    assert [e.message for e in events[1:]] == ["after"] * (len(events) - 1)


@pytest.mark.asyncio
async def test_terminating_a_finished_process_is_harmless(tmp_path: Path):
    async def sink(event: HarnessEvent) -> None:
        raise AssertionError(event)

    config = SpawnConfig(cwd=tmp_path, command=[sys.executable, "-c", ""])
    managed = await spawn_process(config, sink, generation="g")
    await asyncio.wait_for(managed.process.wait(), timeout=30)
    await terminate_process(managed)
    await terminate_process(managed)
    assert managed.process.returncode == 0


def test_a_foreign_hold_on_an_empty_file_keeps_us_out(tmp_path: Path):
    path = tmp_path / "state.lock"
    path.write_bytes(b"")
    lock = InterprocessFileLock(path)
    with _foreign(path) as holder:
        try:
            assert _said(holder) == "held"
            assert lock.acquire() is False
            assert lock.acquire(wait=True, timeout=0.1, poll_interval=0.02) is False
        finally:
            holder.kill()
    assert lock.acquire(wait=True, timeout=10) is True
    lock.release()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "text"),
    [
        ({"text": "", "content": "body"}, "body"),
        ({"text": None, "content": "body"}, "body"),
        ({"text": "body", "content": "other"}, "body"),
        ({"text": 0, "content": "other"}, "0"),
        ({"text": "", "content": ""}, None),
        ({"text": "", "type": "x"}, None),
        ({"content": []}, None),
    ],
)
async def test_an_empty_text_does_not_hide_the_rest(
    tmp_path: Path, payload: dict, text: str | None
):
    (event,) = await _events(tmp_path, f"print({json.dumps(payload)!r})", 1)
    assert event.item is not None
    # `None`: the object itself, because nothing in it says more.
    assert event.item.text == (json.dumps(payload) if text is None else text)


@pytest.mark.asyncio
async def test_a_line_of_blanks_is_a_notice(tmp_path: Path):
    (event,) = await _events(tmp_path, "print('   ')", 1)
    assert (event.kind, event.message) == ("notice", "   ")


def test_an_empty_base_environment_is_taken_as_it_is():
    assert set(build_managed_env({})) == {
        "TERM",
        "PYTHONIOENCODING",
        "PYTHONUNBUFFERED",
        "DISABLE_TELEMETRY",
        "DISABLE_ERROR_REPORTING",
        "DISABLE_AUTOUPDATER",
    }


@pytest.mark.asyncio
async def test_a_child_has_an_empty_standard_input(tmp_path: Path):
    source = "import sys; print('read', repr(sys.stdin.read()))"
    (event,) = await _events(tmp_path, source, 1)
    assert event.message == "read ''"
