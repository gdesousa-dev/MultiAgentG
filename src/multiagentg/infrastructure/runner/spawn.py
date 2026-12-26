"""Starting child programs and turning what they print into harness events."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from multiagentg.domain.harness import EventSink
from multiagentg.domain.json_types import JsonObject
from multiagentg.domain.models import HarnessEvent, ItemUpdate, new_id
from multiagentg.infrastructure.runner.registry import (
    kill_pid_tree_best_effort,
    register_pid,
    unregister_pid,
)

_LOG = logging.getLogger(__name__)

_MAX_LINE_BYTES = 16 * 1024 * 1024
_CHUNK_BYTES = 64 * 1024

# The event loop holds tasks only weakly: these keep the readers alive.
_readers: set[asyncio.Task[None]] = set()


@dataclass
class SpawnConfig:
    cwd: Path
    command: list[str]
    env: dict[str, str] | None = None
    output_format: str = "stream-json"


@dataclass
class ManagedProcess:
    pid: int
    process: asyncio.subprocess.Process
    session_id: str | None = None


def build_managed_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment of a child: the base (ours by default), made unattended.

    Of the `ANTHROPIC_*` variables only the API key is passed on.
    """
    env: dict[str, str] = {}
    for name, value in (os.environ if base_env is None else base_env).items():
        # Windows does not tell upper from lower case in these names.
        known_as = name.upper() if sys.platform == "win32" else name
        if known_as.startswith("ANTHROPIC_") and known_as != "ANTHROPIC_API_KEY":
            continue
        env[name] = value
    env.update(
        TERM="dumb",
        PYTHONIOENCODING="utf-8",
        PYTHONUNBUFFERED="1",
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_AUTOUPDATER="1",
    )
    return env


async def spawn_process(
    config: SpawnConfig, sink: EventSink, generation: str
) -> ManagedProcess:
    """Starts the program and returns at once; its output goes on to `sink`.

    Standard error is discarded, so a child that writes much there never blocks.
    """
    process = await asyncio.create_subprocess_exec(
        *config.command,
        cwd=config.cwd,
        env=build_managed_env(config.env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    register_pid(process.pid)
    managed = ManagedProcess(pid=process.pid, process=process)
    reader = asyncio.create_task(_relay(managed, sink, generation))
    _readers.add(reader)
    reader.add_done_callback(_readers.discard)
    return managed


async def terminate_process(managed: ManagedProcess, timeout: float = 5.0) -> None:
    """Asks the process to end, waits, forces it, and forgets it."""
    process = managed.process
    try:
        if process.returncode is not None:
            return
        # On Windows this is already forced, and it has to reach the whole tree
        # while the parent is still there to lead to it.
        await asyncio.to_thread(kill_pid_tree_best_effort, managed.pid)
        try:
            await asyncio.wait_for(process.wait(), timeout)
        except TimeoutError:
            with suppress(ProcessLookupError):
                process.kill()
            with suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), timeout)
    finally:
        unregister_pid(managed.pid)


def spawn_sync_for_test(command: list[str], cwd: Path) -> subprocess.Popen:
    """The blocking counterpart of `spawn_process`, with both outputs in pipes."""
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=build_managed_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    register_pid(process.pid)
    return process


async def _lines(stream: asyncio.StreamReader) -> AsyncIterator[bytes | None]:
    """The lines of the stream without their ending; `None` for one over the limit.

    A line over the limit is dropped as it arrives, so it is never held whole.
    """
    pending = bytearray()
    dropping = False

    def finished() -> bytes | None:
        line = bytes(pending).removesuffix(b"\r")
        return line if len(line) <= _MAX_LINE_BYTES else None

    while chunk := await stream.read(_CHUNK_BYTES):
        first, *others = chunk.split(b"\n")
        if not dropping:
            pending += first
        # Every further piece means that the line before it has ended.
        for piece in others:
            if not dropping:
                yield finished()
            dropping = False
            pending.clear()
            pending += piece
        # One byte more than the limit may still be the `\r` of the ending.
        if not dropping and len(pending) > _MAX_LINE_BYTES + 1:
            dropping = True
            pending.clear()
            yield None
    if pending and not dropping:
        yield finished()


def _as_text(value: object) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _json_object(line: str) -> JsonObject | None:
    try:
        value = json.loads(line)
    except ValueError, RecursionError:
        return None
    return value if isinstance(value, dict) else None


def _item_of(payload: JsonObject) -> ItemUpdate:
    # An empty text says nothing, so what the object does say is shown instead.
    bodies = (payload.get("text"), payload.get("content"))
    body = next((each for each in bodies if each not in (None, "", [], {})), payload)
    return ItemUpdate(
        turn_id=_as_text(payload.get("turn_id")) or "turn-0",
        item_id=_as_text(payload.get("item_id")) or new_id(),
        kind=_as_text(payload.get("type")) or "item",
        title=_as_text(payload.get("title")),
        text=_as_text(body),
        raw=payload,
    )


async def _relay(managed: ManagedProcess, sink: EventSink, generation: str) -> None:
    """Reads the output to its end, handing each line to `sink` in order."""
    stream = managed.process.stdout
    assert stream is not None
    async for raw_line in _lines(stream):
        if raw_line == b"":
            continue
        payload = None
        if raw_line is None:
            line = "a line of output longer than 16 MiB was discarded"
        else:
            line = raw_line.decode("utf-8", errors="replace")
            payload = _json_object(line)
        if payload is not None and managed.session_id is None:
            managed.session_id = _as_text(payload.get("session_id")) or None
        if payload is None:
            event = HarnessEvent(
                generation=generation,
                thread_id=managed.session_id,
                kind="notice",
                message=line,
            )
        else:
            event = HarnessEvent(
                generation=generation,
                thread_id=managed.session_id,
                kind="item",
                item=_item_of(payload),
                raw=payload,
            )
        try:
            await sink(event)
        except Exception:
            # Reading goes on: a child left with a full pipe would hang.
            _LOG.exception("the event sink failed for process %s", managed.pid)
