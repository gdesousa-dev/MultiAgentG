"""Provider health tracking for failover.

Implements provider_health table with states ok|cooling|exhausted|auth_dead
and reset_at handling.
"""

import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, TypeAlias

from multiagentg.domain.failures import FailureKind


class HealthStore(Protocol):
    """Puerto de salud persistida: el router lee al nacer y escribe al fallar.

    `guardar` dice si la entrada quedó persistida (False si no pudo); ni ella ni
    `cargar` tumban al llamador si el almacén falla.
    """

    def cargar(self) -> dict[str, ProviderHealth]: ...
    def guardar(self, salud: ProviderHealth) -> bool: ...


JsonObject: TypeAlias = dict[str, object]


class HealthState(StrEnum):
    OK = "ok"
    COOLING = "cooling"
    EXHAUSTED = "exhausted"
    AUTH_DEAD = "auth_dead"


@dataclass
class ProviderHealth:
    provider_id: str
    model_id: str
    state: HealthState = HealthState.OK
    reset_at: int | None = None  # epoch ms, None = indefinite
    fails: int = 0
    last_error: str | None = None
    last_seen_at: int | None = None

    def is_available(self, now_ms: int | None = None) -> bool:
        """Check if provider is available at given time."""
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        if self.state == HealthState.OK:
            return True
        if self.state in (HealthState.COOLING, HealthState.EXHAUSTED):
            if self.reset_at is None:
                return False
            return now >= self.reset_at
        if self.state == HealthState.AUTH_DEAD:
            return False
        return False


def failure_to_health_update(
    health: ProviderHealth,
    failure_kind: FailureKind,
    retry_after_ms: int | None = None,
    error_message: str | None = None,
    now_ms_val: int | None = None,
) -> ProviderHealth:
    """Map a FailureKind to a health state update.

    Rules:
    - RATE_LIMIT → cooling, reset_at = now + Retry-After (or 60s)
    - QUOTA_EXHAUSTED → exhausted, reset_at from provider or +24h
    - AUTHENTICATION → auth_dead, no reset_at
    - 3 UPSTREAM fails → cooling 5min
    - Success → ok, fails=0
    """
    now = now_ms_val if now_ms_val is not None else int(time.time() * 1000)

    if failure_kind == FailureKind.RATE_LIMIT:
        reset = now + (retry_after_ms if retry_after_ms is not None else 60_000)
        return ProviderHealth(
            provider_id=health.provider_id,
            model_id=health.model_id,
            state=HealthState.COOLING,
            reset_at=reset,
            fails=health.fails + 1,
            last_error=error_message,
            last_seen_at=now,
        )

    if failure_kind == FailureKind.QUOTA_EXHAUSTED:
        reset = now + (
            retry_after_ms if retry_after_ms is not None else 24 * 60 * 60 * 1000
        )
        return ProviderHealth(
            provider_id=health.provider_id,
            model_id=health.model_id,
            state=HealthState.EXHAUSTED,
            reset_at=reset,
            fails=health.fails + 1,
            last_error=error_message,
            last_seen_at=now,
        )

    if failure_kind == FailureKind.AUTHENTICATION:
        return ProviderHealth(
            provider_id=health.provider_id,
            model_id=health.model_id,
            state=HealthState.AUTH_DEAD,
            reset_at=None,
            fails=health.fails + 1,
            last_error=error_message,
            last_seen_at=now,
        )

    if failure_kind == FailureKind.UPSTREAM:
        new_fails = health.fails + 1
        if new_fails >= 3:
            return ProviderHealth(
                provider_id=health.provider_id,
                model_id=health.model_id,
                state=HealthState.COOLING,
                reset_at=now + 5 * 60 * 1000,
                fails=new_fails,
                last_error=error_message,
                last_seen_at=now,
            )
        return ProviderHealth(
            provider_id=health.provider_id,
            model_id=health.model_id,
            state=health.state,
            reset_at=health.reset_at,
            fails=new_fails,
            last_error=error_message,
            last_seen_at=now,
        )

    if failure_kind in (FailureKind.OVERLOADED, FailureKind.TIMEOUT):
        reset = now + (retry_after_ms if retry_after_ms is not None else 30_000)
        return ProviderHealth(
            provider_id=health.provider_id,
            model_id=health.model_id,
            state=HealthState.COOLING,
            reset_at=reset,
            fails=health.fails + 1,
            last_error=error_message,
            last_seen_at=now,
        )

    # For other failures, keep current state but increment fails
    return ProviderHealth(
        provider_id=health.provider_id,
        model_id=health.model_id,
        state=health.state,
        reset_at=health.reset_at,
        fails=health.fails + 1,
        last_error=error_message,
        last_seen_at=now,
    )


def success_to_health_update(
    health: ProviderHealth, now_ms_val: int | None = None
) -> ProviderHealth:
    """On success, reset to ok."""
    now = now_ms_val if now_ms_val is not None else int(time.time() * 1000)
    return ProviderHealth(
        provider_id=health.provider_id,
        model_id=health.model_id,
        state=HealthState.OK,
        reset_at=None,
        fails=0,
        last_error=None,
        last_seen_at=now,
    )


def purge_expired(
    health_list: list[ProviderHealth], now_ms_val: int | None = None
) -> list[ProviderHealth]:
    """Purge expired cooling/exhausted entries — makes auto-recovery work."""
    now = now_ms_val if now_ms_val is not None else int(time.time() * 1000)
    result = []
    for h in health_list:
        if h.state in (HealthState.COOLING, HealthState.EXHAUSTED):
            if h.reset_at is not None and now >= h.reset_at:
                # Expired → back to ok
                result.append(
                    ProviderHealth(
                        provider_id=h.provider_id,
                        model_id=h.model_id,
                        state=HealthState.OK,
                        reset_at=None,
                        fails=0,
                        last_error=None,
                        last_seen_at=now,
                    )
                )
            else:
                result.append(h)
        else:
            result.append(h)
    return result
