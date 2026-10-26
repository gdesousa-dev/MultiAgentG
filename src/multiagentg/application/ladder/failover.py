"""Failover by bands — exhaust band before dropping.

Key rules:
- Bands S/A/B/C, not flat list
- hop_policy = turn_boundary (don't switch mid-turn if tool calls executed)
- No flapping: don't return to recovered provider mid-session
- Cost guard: max_attempts_per_request = 3
"""

import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

from multiagentg.application.ladder.health import ProviderHealth
from multiagentg.application.ladder.ranking import (
    Band,
    ModelRanking,
    sort_by_intelligence,
)
from multiagentg.domain.failures import FailureKind

JsonObject: TypeAlias = dict[str, object]


# Fallos que dicen que la petición, no el cerebro, está mal (un 400, un 422, un
# modelo que no existe, un contenido vetado): saltar enviaría lo mismo a otro
# proveedor, con su coste, y taparía el error de quien llama (P-080, decisión del
# agente: la más conservadora). Para que salten, basta quitar el fallo de aquí.
NO_SALTAN = frozenset({FailureKind.INVALID_REQUEST})


class HopPolicy(StrEnum):
    TURN_BOUNDARY = "turn_boundary"
    IMMEDIATE = "immediate"


class TurnPhase(StrEnum):
    BEFORE_ANY = "before_any"
    AFTER_TEXT = "after_text"
    AFTER_TOOL_CALLS = "after_tool_calls"


@dataclass
class FailoverDecision:
    should_hop: bool
    next_model: str | None
    reason: str
    from_band: Band | None = None
    to_band: Band | None = None
    is_band_drop: bool = False


@dataclass
class Ladder:
    """Ordered list of models by intelligence, grouped in bands."""

    rankings: list[ModelRanking]
    health: dict[str, ProviderHealth]  # model_ref -> health
    hop_policy: HopPolicy = HopPolicy.TURN_BOUNDARY
    max_attempts_per_request: int = 3

    def __post_init__(self):
        # Sort rankings by intelligence
        self.rankings = sort_by_intelligence(self.rankings)

    def available_models(self, now_ms: int | None = None) -> list[ModelRanking]:
        """Return models that are currently available (healthy)."""
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        result = []
        for ranking in self.rankings:
            h = self.health.get(ranking.model_ref)
            if h is None or h.is_available(now):
                result.append(ranking)
        return result

    def next_model_after_failure(
        self,
        failed_model_ref: str,
        failure_kind: FailureKind,
        turn_phase: TurnPhase = TurnPhase.BEFORE_ANY,
        attempt: int = 1,
        now_ms: int | None = None,
    ) -> FailoverDecision:
        """Decide whether to hop and to which model.

        Implements turn_boundary policy:
        - If tool calls already executed, don't hop mid-turn
        - Otherwise, hop within same band first, then drop band
        """
        if attempt > self.max_attempts_per_request:
            return FailoverDecision(
                should_hop=False,
                next_model=None,
                reason=f"max_attempts {self.max_attempts_per_request} exceeded",
            )

        # turn_boundary: don't hop if tool calls executed
        if (
            self.hop_policy == HopPolicy.TURN_BOUNDARY
            and turn_phase == TurnPhase.AFTER_TOOL_CALLS
        ):
            return FailoverDecision(
                should_hop=False,
                next_model=None,
                reason="tool calls already executed, hop at turn boundary",
            )

        if failure_kind in NO_SALTAN:
            return FailoverDecision(
                should_hop=False,
                next_model=None,
                reason=(
                    f"{failure_kind}: la petición es la culpable, "
                    "otro cerebro recibiría lo mismo"
                ),
            )

        # CONTEXT_OVERFLOW should hop by context size, not intelligence
        if failure_kind == FailureKind.CONTEXT_WINDOW_EXCEEDED:
            # Find model with larger context window
            failed = next(
                (r for r in self.rankings if r.model_ref == failed_model_ref), None
            )
            failed_ctx = (
                failed.context_window if failed and failed.context_window else 0
            )
            available = self.available_models(now_ms)
            larger = [
                r
                for r in available
                if (r.context_window or 0) > failed_ctx
                and r.model_ref != failed_model_ref
            ]
            if larger:
                # Sort by context size desc
                larger_sorted = sorted(
                    larger, key=lambda r: r.context_window or 0, reverse=True
                )
                return FailoverDecision(
                    should_hop=True,
                    next_model=larger_sorted[0].model_ref,
                    reason=f"context overflow, hopping to larger context {larger_sorted[0].context_window}",
                )
            return FailoverDecision(
                should_hop=False,
                next_model=None,
                reason="no larger context model available",
            )

        # Normal failover: find failed model's band
        failed_ranking = next(
            (r for r in self.rankings if r.model_ref == failed_model_ref), None
        )
        failed_band = failed_ranking.band if failed_ranking else Band.B

        available = self.available_models(now_ms)
        # Exclude failed model
        available = [r for r in available if r.model_ref != failed_model_ref]

        if not available:
            return FailoverDecision(
                should_hop=False, next_model=None, reason="no available models"
            )

        # Try same band first
        same_band = [r for r in available if r.band == failed_band]
        if same_band:
            return FailoverDecision(
                should_hop=True,
                next_model=same_band[0].model_ref,
                reason=f"same band {failed_band} failover",
                from_band=failed_band,
                to_band=failed_band,
                is_band_drop=False,
            )

        # Drop to next band
        band_order = [Band.S, Band.A, Band.B, Band.C]
        try:
            failed_idx = band_order.index(failed_band)
        except ValueError:
            failed_idx = 1  # unmeasured treated as B

        for idx in range(failed_idx + 1, len(band_order)):
            next_band = band_order[idx]
            candidates = [r for r in available if r.band == next_band]
            if candidates:
                return FailoverDecision(
                    should_hop=True,
                    next_model=candidates[0].model_ref,
                    reason=f"band drop {failed_band} → {next_band}",
                    from_band=failed_band,
                    to_band=next_band,
                    is_band_drop=True,
                )

        # No band left, try any available
        return FailoverDecision(
            should_hop=True,
            next_model=available[0].model_ref,
            reason="fallback to any available",
            from_band=failed_band,
            to_band=available[0].band,
            is_band_drop=True,
        )

    def should_return_to_recovered(
        self, current_model_ref: str, recovered_model_ref: str
    ) -> bool:
        """No flapping: don't return mid-session, only at session start."""
        # Always return False mid-session — only allow at session boundary
        # Caller should check this at session start, not mid-turn
        return False
