"""The named producers of the residency check, over the running server.

Layer: infrastructure. Each one reads names and presence from one store. The
session and approval credentials, the server's own key and the fields that hold
the session token by construction are not read. A store that cannot be told is
None, which refuses.
"""

import json
import os
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from multiagentg.infrastructure import clave_secretos
from multiagentg.infrastructure.agent_server import mag_api, request_overlay
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    NO_KEY_SENTINEL,
)
from multiagentg.infrastructure.diagnostics import policy

#: The newest settings document of the vendored server this check understands.
_SETTINGS_VERSION = 3
_CLOUD_FIELDS = ("aws_access_key_id", "aws_secret_access_key", "aws_session_token")


def environment() -> Mapping[str, str]:
    """The server's own environment; its values are read by name, never copied."""
    return os.environ


def provider_names() -> frozenset[str]:
    """The variables that hold a provider key: what was stored and what a brain reads."""
    names = set(clave_secretos.nombres_de_claves(mag_api._base()))
    try:
        profiles = mag_api._almacen_de_cerebros(None).profiles.values()
        names |= {p.api_key_env for p in profiles if p.api_key_env}
    except Exception:
        # Without the profiles fewer variables are excused, never more.
        return frozenset(names)
    return frozenset(names)


def _conversations(app) -> list[tuple[Any, Any, Any]] | None:
    """`(live conversation or None, stored record, its service or None)` of each."""
    service = getattr(app.state, "conversation_service", None)
    services = getattr(service, "_event_services", None)
    if services is None:
        return None
    pairs = [
        (event_service._conversation, event_service.stored, event_service)
        for event_service in list(services.values())
    ]
    records = getattr(service, "_conversation_records", {})
    pairs += [
        (None, record.stored, None)
        for key, record in list(records.items())
        if key not in services
    ]
    return pairs


def _agents(conversations) -> Iterator[Any]:
    for conversation, stored, _ in conversations:
        agent = getattr(conversation, "agent", None) or getattr(stored, "agent", None)
        if agent is not None:
            yield agent


def _models(agent) -> Iterator[Any]:
    every = getattr(agent, "get_all_llms", None)
    if every is not None:
        yield from every()
    elif getattr(agent, "llm", None) is not None:
        yield agent.llm


def _holds_the_session_token(
    llm, own: Collection[str], brains: Collection[str]
) -> bool:
    """Whether this model is one the product points at its own `/v1`."""
    base = str(getattr(llm, "base_url", "") or "").rstrip("/")
    if base in own:
        return True
    address = urlsplit(base)
    provider, _, name = str(getattr(llm, "model", "")).partition("/")
    return (
        address.hostname == "127.0.0.1"
        and address.path == "/v1"
        and provider == "openai"
        and name.split("/")[0] in brains
        and getattr(llm, "num_retries", None) == 0
    )


def _directories(conversations) -> set[str | None]:
    folders: set[str | None] = {None}
    for conversation, stored, _ in conversations:
        workspace = getattr(conversation, "workspace", None) or getattr(
            stored, "workspace", None
        )
        folder = getattr(workspace, "working_dir", None)
        if folder:
            folders.add(str(folder))
    return folders


def _declared_requests(conversations) -> list[Mapping[str, Any]]:
    maps: list[Mapping[str, Any]] = []
    for folder in _directories(conversations):
        for definition in mag_api.leer_agentes(cwd=folder).values():
            request = definition.request
            maps += [dict(request.headers), dict(request.body)]
    return maps


def _calls(app, conversations) -> tuple[list, list]:
    """`(maps that travel with calls, credential fields held)`."""
    maps = _declared_requests(conversations)
    bindings: list[policy.Binding] = []
    own = {address.rstrip("/") for address in request_overlay._OWN_V1}
    port = getattr(app.state, "puerto_propio", None)
    if port:
        own.add(f"http://127.0.0.1:{port}/v1")
    brains = _brains()
    for agent in _agents(conversations):
        for llm in _models(agent):
            maps.append(getattr(llm, "extra_headers", None) or {})
            maps.append(getattr(llm, "litellm_extra_body", None) or {})
            bindings += [
                policy.Binding(f"llm.{field}", provider=True)
                for field in _CLOUD_FIELDS
                if getattr(llm, field, None) is not None
            ]
            if _holds_the_session_token(llm, own, brains):
                continue
            key = getattr(llm, "api_key", None)
            if key is None:
                continue
            reveal = getattr(key, "get_secret_value", None)
            text = reveal() if reveal else key
            if text and text != NO_KEY_SENTINEL:
                bindings.append(policy.Binding("llm.api_key", provider=True))
        for name, server in (getattr(agent, "mcp_config", None) or {}).items():
            maps.append(getattr(server, "env", None) or {})
            maps.append(getattr(server, "headers", None) or {})
            if getattr(server, "auth", None):
                bindings.append(policy.Binding(f"mcp.{name}.auth"))
    for _, _, event_service in conversations:
        bindings += [
            policy.Binding(name)
            for name in getattr(event_service, "credential_bindings", None) or {}
        ]
    hooks = getattr(getattr(app.state, "config", None), "webhooks", None) or []
    maps += [getattr(hook, "headers", None) or {} for hook in hooks]
    return maps, bindings


def _brains() -> frozenset[str]:
    try:
        return frozenset(mag_api._almacen_de_cerebros(None).profiles)
    except Exception:
        return frozenset()


def _settings_understood() -> bool:
    """Whether the vendored settings on disk are of a version this check knows.

    Only the version is looked at: what is stored there stays encrypted.
    """
    folder = os.environ.get("OH_PERSISTENCE_DIR")
    if not folder:
        return True
    try:
        text = (Path(folder) / "settings.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return True
    version = json.loads(text).get("schema_version", 0)
    return type(version) is int and version <= _SETTINGS_VERSION


def _vault(app) -> str | None:
    keys = getattr(app.state, "boveda_clave", None)
    if keys is None:
        return policy.VAULT_LOCKED
    if not isinstance(keys, dict):
        return None
    active = str(mag_api._base()) in keys
    return policy.VAULT_UNLOCKED if active else policy.VAULT_LOCKED


def snapshot(app) -> policy.ResidencySnapshot:
    registries = stored = overlays = bindings = None
    try:
        conversations = _conversations(app)
    except Exception:
        conversations = None
    if conversations is not None:
        try:
            registries = tuple(
                conversation._state.secret_registry
                for conversation, _, _ in conversations
                if conversation is not None
            )
            stored = tuple(
                name
                for _, record, _ in conversations
                for name in getattr(record, "secrets", None) or {}
            )
        except Exception:
            registries = stored = None
        try:
            if _settings_understood():
                maps, held = _calls(app, conversations)
                overlays, bindings = tuple(maps), tuple(held)
        except Exception:
            # An unreadable store proves nothing about what is resident.
            overlays = bindings = None
    try:
        vault = _vault(app)
    except Exception:
        vault = None
    return policy.ResidencySnapshot(
        environment=environment(),
        registries=registries,
        stored_secrets=stored,
        overlays=overlays,
        bindings=bindings,
        vault=vault,
    )
