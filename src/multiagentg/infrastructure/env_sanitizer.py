"""Sanitize environment variables before handing them to a subprocess.

Same contract as the vendored ``openhands.sdk.utils.command.sanitized_env``:
a copy of ``os.environ`` (or the given mapping) with credential-bearing keys
removed so an agent-driven subprocess cannot reach user secrets, and
``AI_AGENT`` defaulting to ``openhands`` for downstream tools.

Pure standard library: no vendor import, no logger, no redaction beyond
dropping the sensitive keys themselves.
"""

import os
from collections.abc import Mapping

# Env vars that should not be exposed to subprocesses (e.g. bash commands
# executed by the agent). These credentials allow access to user secrets via
# the SaaS API and/or decrypting persisted secrets, and must remain isolated
# to this process.
_SENSITIVE_ENV_VARS: frozenset[str] = frozenset({"SESSION_API_KEY", "OH_SECRET_KEY"})

# Session keys are also delivered as an indexed list OH_SESSION_API_KEYS_0,
# OH_SESSION_API_KEYS_1, ... (V1). Strip every slot by prefix so a rename or
# an added rotation key cannot silently re-expose the credential.
# ``MAG_`` covers the host product's own credentials (server token, provider
# keys, vault secrets): none of them may reach commands run by the agent.
_SENSITIVE_ENV_PREFIXES: tuple[str, ...] = ("OH_SESSION_API_KEYS_", "MAG_")

_AI_AGENT_ENV_VAR = "AI_AGENT"
_AI_AGENT_DEFAULT = "openhands"


def sanitized_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of *env* (or ``os.environ``) with credentials removed.

    Sensitive variables (``SESSION_API_KEY``, ``OH_SECRET_KEY``,
    ``OH_SESSION_API_KEYS_*``, ``MAG_*``) are dropped so an agent cannot
    read them through a terminal command. ``AI_AGENT`` is set to
    ``openhands`` when absent so downstream tools get agent-friendly output.
    PyInstaller's ``LD_LIBRARY_PATH_ORIG`` is honoured as the library path.
    """
    base_env: dict[str, str] = dict(env) if env is not None else dict(os.environ)

    # Strip sensitive env vars to prevent agent access via bash commands.
    for key in _SENSITIVE_ENV_VARS:
        base_env.pop(key, None)

    # Strip indexed / prefixed credential slots.
    for key in [k for k in base_env if k.startswith(_SENSITIVE_ENV_PREFIXES)]:
        base_env.pop(key, None)

    if not base_env.get(_AI_AGENT_ENV_VAR, "").strip():
        base_env[_AI_AGENT_ENV_VAR] = _AI_AGENT_DEFAULT

    if "LD_LIBRARY_PATH_ORIG" in base_env:
        origin = base_env["LD_LIBRARY_PATH_ORIG"]
        if origin:
            base_env["LD_LIBRARY_PATH"] = origin
        else:
            base_env.pop("LD_LIBRARY_PATH", None)
    return base_env
