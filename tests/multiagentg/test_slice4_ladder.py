"""Slice 4 — Escalera health + failover por bandas."""

import time
import tomllib
from pathlib import Path

from multiagentg.application.ladder import (
    Band,
    HealthState,
    HopPolicy,
    Ladder,
    ModelRanking,
    ProviderHealth,
    TurnPhase,
    failure_to_health_update,
    purge_expired,
    success_to_health_update,
)
from multiagentg.domain.failures import FailureKind

RAIZ = Path(__file__).resolve().parents[2]
EJEMPLO_LADDER = RAIZ / "docs" / "ladder.example.toml"


def test_health_state_transitions():
    now = int(time.time() * 1000)
    health = ProviderHealth(provider_id="groq", model_id="llama-3.3-70b")

    # RATE_LIMIT → cooling 60s
    updated = failure_to_health_update(
        health, FailureKind.RATE_LIMIT, error_message="rate limit", now_ms_val=now
    )
    assert updated.state == HealthState.COOLING
    assert updated.reset_at == now + 60_000
    assert updated.fails == 1

    # QUOTA_EXHAUSTED → exhausted 24h
    updated2 = failure_to_health_update(
        health, FailureKind.QUOTA_EXHAUSTED, now_ms_val=now
    )
    assert updated2.state == HealthState.EXHAUSTED
    assert updated2.reset_at == now + 24 * 60 * 60 * 1000

    # AUTHENTICATION → auth_dead indefinite
    updated3 = failure_to_health_update(
        health, FailureKind.AUTHENTICATION, now_ms_val=now
    )
    assert updated3.state == HealthState.AUTH_DEAD
    assert updated3.reset_at is None

    # Success → ok, fails=0
    success = success_to_health_update(updated, now_ms_val=now)
    assert success.state == HealthState.OK
    assert success.fails == 0


def test_quota_vs_rate_limit_distinction():
    """Critical: quota and rate limit must be distinct."""
    now = int(time.time() * 1000)
    health = ProviderHealth(provider_id="test", model_id="test")

    rate = failure_to_health_update(
        health, FailureKind.RATE_LIMIT, retry_after_ms=42_000, now_ms_val=now
    )
    quota = failure_to_health_update(
        health, FailureKind.QUOTA_EXHAUSTED, retry_after_ms=None, now_ms_val=now
    )

    assert rate.state == HealthState.COOLING
    assert quota.state == HealthState.EXHAUSTED
    assert rate.reset_at != quota.reset_at
    assert rate.reset_at == now + 42_000
    assert quota.reset_at == now + 24 * 60 * 60 * 1000


def test_purge_expired_makes_auto_recovery_work():
    now = int(time.time() * 1000)
    past = now - 1000
    future = now + 100_000

    health_list = [
        ProviderHealth("p1", "m1", HealthState.COOLING, reset_at=past),
        ProviderHealth("p2", "m2", HealthState.COOLING, reset_at=future),
        ProviderHealth("p3", "m3", HealthState.OK),
        ProviderHealth("p4", "m4", HealthState.AUTH_DEAD),
    ]

    purged = purge_expired(health_list, now_ms_val=now)

    # Past cooling → ok
    assert purged[0].state == HealthState.OK
    # Future cooling → still cooling
    assert purged[1].state == HealthState.COOLING
    # OK stays OK
    assert purged[2].state == HealthState.OK
    # AUTH_DEAD stays dead
    assert purged[3].state == HealthState.AUTH_DEAD


def test_ladder_exhausts_band_before_dropping():
    rankings = [
        ModelRanking("model-s1", Band.S, 95.0),
        ModelRanking("model-s2", Band.S, 94.0),
        ModelRanking("model-a1", Band.A, 85.0),
        ModelRanking("model-b1", Band.B, 75.0),
    ]
    health = {
        "model-s1": ProviderHealth(
            "p",
            "model-s1",
            HealthState.EXHAUSTED,
            reset_at=int(time.time() * 1000) + 100000,
        ),
        "model-s2": ProviderHealth("p", "model-s2", HealthState.OK),
    }

    ladder = Ladder(rankings=rankings, health=health)

    # Fail model-s1 (S band) → should go to model-s2 (same band S) before dropping to A
    decision = ladder.next_model_after_failure(
        "model-s1", FailureKind.RATE_LIMIT, TurnPhase.BEFORE_ANY
    )
    assert decision.should_hop is True
    assert decision.next_model == "model-s2"
    assert decision.from_band == Band.S
    assert decision.to_band == Band.S
    assert decision.is_band_drop is False

    # Now fail s2 also → should drop to A
    health["model-s2"] = ProviderHealth(
        "p",
        "model-s2",
        HealthState.EXHAUSTED,
        reset_at=int(time.time() * 1000) + 100000,
    )
    ladder2 = Ladder(rankings=rankings, health=health)
    decision2 = ladder2.next_model_after_failure(
        "model-s2", FailureKind.RATE_LIMIT, TurnPhase.BEFORE_ANY
    )
    assert decision2.should_hop is True
    assert decision2.next_model == "model-a1"
    assert decision2.is_band_drop is True
    assert decision2.from_band == Band.S
    assert decision2.to_band == Band.A


def test_turn_boundary_policy_no_hop_after_tool_calls():
    rankings = [
        ModelRanking("model-s1", Band.S, 95.0),
        ModelRanking("model-a1", Band.A, 85.0),
    ]
    ladder = Ladder(rankings=rankings, health={}, hop_policy=HopPolicy.TURN_BOUNDARY)

    # Before any output → hop OK
    d1 = ladder.next_model_after_failure(
        "model-s1", FailureKind.RATE_LIMIT, TurnPhase.BEFORE_ANY
    )
    assert d1.should_hop is True

    # After text, no tool calls → hop OK
    d2 = ladder.next_model_after_failure(
        "model-s1", FailureKind.RATE_LIMIT, TurnPhase.AFTER_TEXT
    )
    assert d2.should_hop is True

    # After tool calls executed → NO hop mid-turn
    d3 = ladder.next_model_after_failure(
        "model-s1", FailureKind.RATE_LIMIT, TurnPhase.AFTER_TOOL_CALLS
    )
    assert d3.should_hop is False
    assert "tool calls already executed" in d3.reason


def test_context_overflow_hops_by_context_size():
    rankings = [
        ModelRanking("model-small", Band.S, 95.0, context_window=8000),
        ModelRanking("model-large", Band.A, 85.0, context_window=128000),
        ModelRanking("model-huge", Band.B, 75.0, context_window=1000000),
    ]
    ladder = Ladder(rankings=rankings, health={})

    decision = ladder.next_model_after_failure(
        "model-small", FailureKind.CONTEXT_WINDOW_EXCEEDED, TurnPhase.BEFORE_ANY
    )
    assert decision.should_hop is True
    # Should pick largest context
    assert decision.next_model == "model-huge"


def test_no_flapping_mid_session():
    rankings = [
        ModelRanking("model-s1", Band.S, 95.0),
        ModelRanking("model-a1", Band.A, 85.0),
    ]
    ladder = Ladder(rankings=rankings, health={})

    # Should NOT return to recovered provider mid-session
    assert ladder.should_return_to_recovered("model-a1", "model-s1") is False


def test_max_attempts_guard():
    rankings = [
        ModelRanking("model-s1", Band.S, 95.0),
        ModelRanking("model-a1", Band.A, 85.0),
    ]
    ladder = Ladder(rankings=rankings, health={}, max_attempts_per_request=2)

    d = ladder.next_model_after_failure(
        "model-s1", FailureKind.RATE_LIMIT, TurnPhase.BEFORE_ANY, attempt=3
    )
    assert d.should_hop is False
    assert "max_attempts" in d.reason


def test_example_ladder_is_valid_toml():
    """`docs/ladder.example.toml` is the example ladder and
    `docs/guides/environment-and-tests.md` cites it as the design, so a copy
    of it must load. TOML has no null: an unmeasured entry simply has no
    `score` key, which `application/ladder/ranking.py` reads as "not measured
    yet" (`score: float | None = None`, sorted as if it were 70.0)."""
    with EJEMPLO_LADDER.open("rb") as f:
        datos = tomllib.load(f)

    assert len(datos["model"]) > 0
    assert {m["source"] for m in datos["model"]} <= {
        "bench",
        "vendor",
        "manual",
        "unknown",
    }
    # The bug this test guards against was `score = null`, invalid in TOML.
    assert all(
        "score" not in m
        or (isinstance(m["score"], (int, float)) and not isinstance(m["score"], bool))
        for m in datos["model"]
    )
