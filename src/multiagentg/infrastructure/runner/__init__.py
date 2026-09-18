"""Runner package — subprocess lifecycle for MultiAgentG."""

from multiagentg.infrastructure.runner.lock import InterprocessFileLock
from multiagentg.infrastructure.runner.registry import (
    ensure_atexit_registered,
    kill_all_best_effort,
    kill_pid_tree_best_effort,
    register_pid,
    unregister_pid,
)
from multiagentg.infrastructure.runner.spawn import (
    ManagedProcess,
    SpawnConfig,
    build_managed_env,
    spawn_process,
    spawn_sync_for_test,
    terminate_process,
)

__all__ = [
    "InterprocessFileLock",
    "ManagedProcess",
    "SpawnConfig",
    "build_managed_env",
    "ensure_atexit_registered",
    "kill_all_best_effort",
    "kill_pid_tree_best_effort",
    "register_pid",
    "spawn_process",
    "spawn_sync_for_test",
    "terminate_process",
    "unregister_pid",
]
