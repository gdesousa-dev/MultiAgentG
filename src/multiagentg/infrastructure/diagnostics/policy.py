"""Whether a capture may happen: the opt-in and the resident-secret refusal.

Layer: infrastructure. It receives what named producers found, and reads names
and presence only: no getter, resolver, serializer or secret value. The server's
own key, the session credential and the approval credential are never read.
"""

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

from multiagentg.domain.agent_def import OVERLAY_FIELD
from multiagentg.domain.diagnostics import KEY, SECTION, DiagnosticsPolicy
from multiagentg.domain.secretos import (
    ASIGNACION_DE_SECRETO,
    CLAVE_DE_PROVEEDOR,
    URL_CON_CREDENCIALES,
    hallazgos,
)
from multiagentg.infrastructure.managed_config import ManagedConfigError

#: Exempt by where it comes from: its value is never read.
SERVER_KEY = "OH_SECRET_KEY"

ENVIRONMENT = "environment"
REGISTRY = "conversation-secrets"
OVERLAY = "request-fields"
BINDING = "credential-bindings"
VAULT = "vault"

PRESENT = "secret-present"
UNKNOWN = "residency-unknown"
UNLOCKED = "vault-unlocked"

VAULT_LOCKED = "locked"
VAULT_UNLOCKED = "unlocked"

_MAX_NAMES = 10
_MAX_DEPTH = 8
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_VARIABLE = re.compile(
    r"(?i)(?:^|_)(?:(?:api_?)?keys?|pat|cookie)(?:$|_)"
    # These words are written against their prefix too: `PGPASSWORD`.
    r"|(?:token|secret|password|passwd|credentials?)(?:$|_)|_pwd(?:$|_)"
)
_FIELD = re.compile(
    r"(?i)authorization|cookie|api[-_]?key|secret|password|passwd|credential"
    r"|(?:^|[-_])token(?:$|[-_])"
    r"|(?:auth|subscription|access|private)[-_]?key"
)
_SHAPES = frozenset({CLAVE_DE_PROVEEDOR, ASIGNACION_DE_SECRETO, URL_CON_CREDENCIALES})


class DiagnosticPolicyError(Exception):
    """The opt-in cannot be told, so nothing is captured."""


class ResidencyRefused(Exception):
    """A secret is resident, or that it is not cannot be proven."""

    def __init__(self, refusals: tuple[Refusal, ...]) -> None:
        self.refusals = refusals
        super().__init__(
            "; ".join(
                f"{r.reason} in {r.store}"
                + (f" ({', '.join(r.names)})" if r.names else "")
                for r in refusals
            )
        )


@dataclass(frozen=True, slots=True)
class Refusal:
    """A bounded class of store and reason, and declared names; never a value."""

    store: str
    reason: str
    names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Binding:
    """A credential field somebody holds; `provider` when it is a model's key."""

    name: str
    provider: bool = False


@dataclass(frozen=True, slots=True)
class ResidencySnapshot:
    """What each named producer found. None is a store that could not be told."""

    environment: Mapping[str, str] | None = None
    #: The secret registries of the live conversations.
    registries: tuple[Any, ...] | None = None
    #: The names of secrets a stored conversation keeps in memory.
    stored_secrets: tuple[str, ...] | None = None
    #: Header, body and environment maps that travel with calls.
    overlays: tuple[Mapping[str, Any], ...] | None = None
    bindings: tuple[Binding, ...] | None = None
    vault: str | None = None


def enabled_in_force(
    cwd: str | None = None, *, sections: Callable[[str, str | None], Any]
) -> bool:
    """The opt-in as the layers say it, `sections` being their one reader.

    The system's `false` wins over everything; a project only turns it off.
    """
    try:
        layers = sections(SECTION, cwd)
        for declared in (layers.sistema, layers.sin_proyecto):
            DiagnosticsPolicy.from_dict(declared)
        merged = DiagnosticsPolicy.from_dict(layers.fusion)
    except (ManagedConfigError, ValueError, OSError) as exc:
        raise DiagnosticPolicyError("the diagnostics policy cannot be read") from exc
    return merged.enabled and layers.sistema.get(KEY) is not False


def _named(names: Collection[str]) -> tuple[str, ...]:
    safe = {n if _NAME.fullmatch(n) else "<redacted>" for n in names}
    return tuple(sorted(safe))[:_MAX_NAMES]


def _environment(environ: Mapping[str, str], allowed: Collection[str]) -> list[str]:
    found = []
    for name in list(environ):
        if name == SERVER_KEY or name in allowed:
            continue
        value = environ[name]
        if value and (_VARIABLE.search(name) or _SHAPES & set(hallazgos(value))):
            found.append(name)
    return found


def _fields(mapping: Mapping[str, Any], depth: int = 0) -> tuple[list[str], bool]:
    """`(names that carry a secret, whether something could not be looked into)`."""
    found: list[str] = []
    opaque = False
    for name, value in mapping.items():
        if name == OVERLAY_FIELD:
            continue
        if type(name) is not str:
            opaque = True
        elif value is None or value == "":
            continue
        elif _FIELD.search(name):
            found.append(name)
        elif isinstance(value, str):
            if _SHAPES & set(hallazgos(value)):
                found.append(name)
        elif isinstance(value, bool | int | float):
            continue
        elif depth < _MAX_DEPTH and type(value) is dict:
            inner, unknown = _fields(value, depth + 1)
            found += inner
            opaque = opaque or unknown
        elif depth < _MAX_DEPTH and type(value) in (list, tuple):
            for item in value:
                inner, unknown = _fields({name: item}, depth + 1)
                found += inner
                opaque = opaque or unknown
        else:
            opaque = True
    return found, opaque


def refusals(
    snapshot: ResidencySnapshot, *, provider_names: Collection[str] | None = None
) -> tuple[Refusal, ...]:
    """Why the capture is refused; empty admits it.

    `provider_names` is given by the log export, which keeps working with
    provider keys resident: those variables and model keys do not refuse it.
    """
    out: list[Refusal] = []

    def add(store: str, reason: str, names: Collection[str] = ()) -> None:
        out.append(Refusal(store, reason, _named(names)))

    def look(store: str, value: Any, find: Callable[[], tuple[list[str], bool]]):
        if value is None:
            add(store, UNKNOWN)
            return
        try:
            names, opaque = find()
        except Exception:
            # Whatever a detector cannot finish proves nothing.
            add(store, UNKNOWN)
            return
        if names:
            add(store, PRESENT, names)
        if opaque:
            add(store, UNKNOWN)

    allowed = provider_names or ()
    look(
        ENVIRONMENT,
        snapshot.environment,
        lambda: (_environment(snapshot.environment or {}, allowed), False),
    )
    look(
        REGISTRY,
        snapshot.registries,
        lambda: (
            [
                name
                for registry in snapshot.registries or ()
                for name in (*registry.secret_sources, *registry._exported_values)
            ],
            False,
        ),
    )
    look(
        REGISTRY,
        snapshot.stored_secrets,
        lambda: (list(snapshot.stored_secrets or ()), False),
    )

    def overlays() -> tuple[list[str], bool]:
        names: list[str] = []
        opaque = False
        for mapping in snapshot.overlays or ():
            found, unknown = _fields(mapping)
            names += found
            opaque = opaque or unknown
        return names, opaque

    look(OVERLAY, snapshot.overlays, overlays)
    look(
        BINDING,
        snapshot.bindings,
        lambda: (
            [
                b.name
                for b in snapshot.bindings or ()
                if not (b.provider and provider_names is not None)
            ],
            False,
        ),
    )
    if snapshot.vault == VAULT_UNLOCKED:
        add(VAULT, UNLOCKED)
    elif snapshot.vault != VAULT_LOCKED:
        add(VAULT, UNKNOWN)
    return tuple(dict.fromkeys(out))


def admit(
    snapshot: ResidencySnapshot, *, provider_names: Collection[str] | None = None
) -> None:
    found = refusals(snapshot, provider_names=provider_names)
    if found:
        raise ResidencyRefused(found)
