"""Subprocess spawn pattern for MultiAgentG.

sobre legacy.cli.managed.claude but made agnostic:
- No assumption of Claude Code CLI
- Generic event parser interface
- Pattern: env injection + stream-json + session_id extraction + --resume

For slice 2, implements minimal runner that:
- Launches a process
- Reads its stdout line-by-line (stream-json)
- Emits ordered events via EventSink
- Tracks PID via registry
- Supports SIGTERM cleanup
"""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TypeAlias

from multiagentg.core.harness import EventSink
from multiagentg.core.models import HarnessEvent, ItemUpdate
from multiagentg.runner.registry import register_pid, unregister_pid

JsonObject: TypeAlias = dict[str, Any]


@dataclass
class SpawnConfig:
    """Configuration for spawning a local agent process."""

    cwd: Path
    command: list[str]
    env: dict[str, str] | None = None
    # For stream-json parsing
    output_format: str = "stream-json"


@dataclass
class ManagedProcess:
    """A running managed process with lifecycle handling."""

    pid: int
    process: asyncio.subprocess.Process
    session_id: str | None = None


def build_managed_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build clean env for managed process — no telemetry, dumb terminal."""
    env = dict(base_env or os.environ)
    env.update(
        {
            "TERM": "dumb",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "DISABLE_TELEMETRY": "1",
            "DISABLE_ERROR_REPORTING": "1",
            "DISABLE_AUTOUPDATER": "1",
        }
    )
    # Remove potentially conflicting Anthropic keys if present
    for key in list(env.keys()):
        if key.startswith("ANTHROPIC_"):
            # Keep only if explicitly needed — for now strip to avoid leaking
            if key not in ("ANTHROPIC_API_KEY",):
                env.pop(key, None)
    return env


async def spawn_process(
    config: SpawnConfig,
    sink: EventSink,
    generation: str,
) -> ManagedProcess:
    """Spawn a process and stream its output as HarnessEvents.

    Preserves wire order by awaiting each sink call.
    """
    env = build_managed_env(config.env)

    proc = await asyncio.create_subprocess_exec(
        *config.command,
        cwd=str(config.cwd),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    assert proc.pid is not None
    register_pid(proc.pid)

    session_id: str | None = None

    async def _read_stream():
        nonlocal session_id
        assert proc.stdout is not None
        async for line in proc.stdout:
            line = line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                # Non-JSON line → emit as notice
                await sink(
                    HarnessEvent(
                        generation=generation,
                        thread_id=session_id,
                        kind="notice",
                        message=line,
                    )
                )
                continue

            # Extract session_id if present (legacy pattern)
            if "session_id" in data and session_id is None:
                session_id = data["session_id"]

            # Generic event translation
            # Expect data to have type/kind
            kind = data.get("type", "item")
            text = data.get("text", "") or data.get("content", "") or json.dumps(data)

            # Map to ItemUpdate
            item = ItemUpdate(
                turn_id=data.get("turn_id", "turn-0"),
                item_id=data.get("item_id", f"item-{hash(line) % 10000}"),
                kind=kind,
                text=text,
                title=data.get("title", ""),
                raw=data,
            )

            await sink(
                HarnessEvent(
                    generation=generation,
                    thread_id=session_id,
                    kind="item",
                    item=item,
                    raw=data,
                )
            )

    # Start reader task
    reader_task = asyncio.create_task(_read_stream())

    # Wait a bit for process to start, but don't block forever
    # Caller is responsible for awaiting process completion

    return ManagedProcess(pid=proc.pid, process=proc, session_id=session_id)


async def terminate_process(managed: ManagedProcess, timeout: float = 5.0) -> None:
    """Terminate a managed process with SIGTERM, then SIGKILL if needed."""
    proc = managed.process
    try:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
    finally:
        unregister_pid(managed.pid)


def spawn_sync_for_test(command: list[str], cwd: Path) -> subprocess.Popen:
    """Sync version for simple tests — launches and returns Popen.

    Used in slice 2 tests to verify no orphaned children.
    """
    env = build_managed_env()
    popen = subprocess.Popen(
        command,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    register_pid(popen.pid)
    return popen
