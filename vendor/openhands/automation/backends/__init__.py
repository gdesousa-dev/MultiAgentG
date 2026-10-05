# Copyright (c) All-Hands-AI. Licencia MIT.
# Modificado respecto al original (MAG, automatizaciones). Ver THIRD_PARTY_NOTICES.md.
"""Execution backends for automation runs.

Provides pluggable backends for getting and releasing execution contexts:
- CloudSandboxBackend: Creates fresh Cloud sandboxes per run (default)
- LocalAgentServerBackend: Uses a pre-configured local agent server

Usage:
    from openhands.automation.backends import get_backend

    backend = get_backend(run)  # Returns backend for this run
    ctx = await backend.get_execution_context(client)
    try:
        # Use ctx.agent_url and ctx.session_key
        ...
    finally:
        await backend.release_context(client, ctx)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from openhands.automation.backends.base import ExecutionBackend, ExecutionContext
from openhands.automation.backends.cloud import CloudSandboxBackend
from openhands.automation.backends.local import LocalAgentServerBackend


if TYPE_CHECKING:
    from openhands.automation.models import AutomationRun


# MAG (automatizaciones): el producto registra aquí su propio backend (corridas
# como procesos del producto, sin shell ni red). Sin registrar, `get_backend`
# se comporta como el original.
_BACKEND_FACTORY = None


def set_backend_factory(factory) -> None:
    """Register a ``factory(run) -> ExecutionBackend`` that takes precedence."""
    global _BACKEND_FACTORY
    _BACKEND_FACTORY = factory


def get_backend(run: AutomationRun) -> ExecutionBackend:
    """Get the appropriate execution backend for an automation run.

    Args:
        run: The automation run this backend will operate on.

    Returns:
        ExecutionBackend: Either CloudSandboxBackend or LocalAgentServerBackend
    """
    from openhands.automation.config import get_config

    if _BACKEND_FACTORY is not None:
        return _BACKEND_FACTORY(run)

    config = get_config()
    settings = config.service

    if settings.is_local_mode:
        return LocalAgentServerBackend(
            agent_server_url=settings.agent_server_url,
            api_key=settings.agent_server_api_key,
            run=run,
            workspace_base=settings.workspace_base,
            callback_api_key=settings.local_api_key,
            sandbox_agent_server_url=settings.sandbox_agent_server_url or None,
        )
    else:
        return CloudSandboxBackend(
            api_url=settings.openhands_api_base_url,
            run=run,
        )


__all__ = [
    "ExecutionBackend",
    "ExecutionContext",
    "CloudSandboxBackend",
    "LocalAgentServerBackend",
    "get_backend",
]
