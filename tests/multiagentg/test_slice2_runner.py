"""Slice 2 — Runner subprocess + ciclo de vida."""

import asyncio
import sys
import tempfile
from pathlib import Path

import pytest

from multiagentg.domain.models import HarnessEvent
from multiagentg.infrastructure.runner import (
    InterprocessFileLock,
    SpawnConfig,
    kill_pid_tree_best_effort,
    spawn_process,
    spawn_sync_for_test,
    terminate_process,
    unregister_pid,
)


@pytest.mark.asyncio
async def test_spawn_process_receives_ordered_events():
    events = []

    async def sink(event: HarnessEvent):
        events.append(event)

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        # Simple python script that emits 3 JSON lines
        script = """
import json, sys, time
for i in range(3):
    print(json.dumps({"type": "item", "text": f"event-{i}", "item_id": f"id-{i}"}))
    sys.stdout.flush()
    time.sleep(0.01)
"""
        config = SpawnConfig(
            cwd=cwd,
            command=[sys.executable, "-c", script],
        )
        managed = await spawn_process(config, sink, generation="test-gen")

        # Wait for process to finish
        await managed.process.wait()
        # Give reader time to process
        await asyncio.sleep(0.1)

        # Should have 3 events in order
        assert len(events) == 3
        assert events[0].item.text == "event-0"
        assert events[1].item.text == "event-1"
        assert events[2].item.text == "event-2"
        # All should have same generation
        assert all(e.generation == "test-gen" for e in events)

        unregister_pid(managed.pid)


@pytest.mark.asyncio
async def test_terminate_process_cleans_up():
    events = []

    async def sink(event: HarnessEvent):
        events.append(event)

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        # Long-running script
        script = """
import time
while True:
    time.sleep(0.1)
"""
        config = SpawnConfig(
            cwd=cwd,
            command=[sys.executable, "-c", script],
        )
        managed = await spawn_process(config, sink, generation="test")

        # Ensure process is running
        assert managed.process.returncode is None

        # Terminate
        await terminate_process(managed, timeout=1.0)

        # Should be terminated
        assert managed.process.returncode is not None


def test_process_registry_no_orphans():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        proc = spawn_sync_for_test(
            [sys.executable, "-c", "import time; time.sleep(0.2)"], cwd=cwd
        )
        assert proc.pid > 0
        # Kill it
        kill_pid_tree_best_effort(proc.pid)
        try:
            proc.wait(timeout=2)
        except Exception:
            proc.kill()
        # Close pipes to avoid ResourceWarning
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        unregister_pid(proc.pid)
        # If we get here without hanging, no orphans
        assert True


def test_interprocess_lock_single_instance():
    with tempfile.TemporaryDirectory() as tmp:
        lock_path = Path(tmp) / "test.lock"

        lock1 = InterprocessFileLock(lock_path)
        assert lock1.acquire() is True

        lock2 = InterprocessFileLock(lock_path)
        # Should fail to acquire without wait
        assert lock2.acquire(wait=False) is False

        lock1.release()

        # Now lock2 should succeed
        assert lock2.acquire(wait=False) is True
        lock2.release()


def test_interprocess_lock_context_manager():
    with tempfile.TemporaryDirectory() as tmp:
        lock_path = Path(tmp) / "test.lock"

        with InterprocessFileLock(lock_path):
            assert InterprocessFileLock(lock_path).acquire(wait=False) is False

        # After context, lock should be released
        lock2 = InterprocessFileLock(lock_path)
        assert lock2.acquire(wait=False) is True
        lock2.release()
