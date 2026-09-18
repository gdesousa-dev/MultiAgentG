"""Model ranking — bands, not flat list.

From PLAN-instalador-y-failover.md §C.3-C.4
Bands S/A/B/C, failover exhausts band before dropping.
Ranking is measured via mag bench, not opinionated.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

JsonObject: TypeAlias = dict[str, object]


class Band(StrEnum):
    S = "S"
    A = "A"
    B = "B"
    C = "C"
    UNMEASURED = "unmeasured"


@dataclass(frozen=True, slots=True)
class ModelRanking:
    model_ref: str  # e.g. "deepseek/deepseek-chat"
    band: Band
    score: float | None = None  # None until measured
    context_window: int | None = None
    supports_tools: bool | None = None
    measured_at: int | None = None
    source: str = "manual"  # "bench" | "manual" | "vendor"
    notes: str = ""


# Seed ranking — only with models we can justify, rest unmeasured
# Marked as hypothesis until mag bench runs
SEED_RANKINGS: tuple[ModelRanking, ...] = (
    # Band S — frontier, excellent tool calling
    ModelRanking(
        "anthropic/claude-sonnet-4-5",
        Band.S,
        95.0,
        200000,
        True,
        None,
        "manual",
        "Known frontier, verified via legacy",
    ),
    ModelRanking(
        "openai/gpt-4o", Band.S, 93.0, 128000, True, None, "manual", "Known frontier"
    ),
    ModelRanking(
        "deepseek/deepseek-chat",
        Band.S,
        90.0,
        128000,
        True,
        None,
        "manual",
        "Strong coding, cost-effective",
    ),
    ModelRanking(
        "google/gemini-1.5-pro",
        Band.S,
        88.0,
        1000000,
        True,
        None,
        "manual",
        "Large context",
    ),
    # Band A — strong
    ModelRanking(
        "groq/llama-3.3-70b-versatile",
        Band.A,
        82.0,
        32768,
        True,
        None,
        "manual",
        "Fast, good tool calling",
    ),
    ModelRanking(
        "mistral/mistral-large",
        Band.A,
        80.0,
        128000,
        True,
        None,
        "manual",
        "Strong reasoning",
    ),
    ModelRanking(
        "qwen/qwen3-32b", Band.A, 78.0, 32768, True, None, "manual", "Good coding"
    ),
    # Band B — capable, smaller
    ModelRanking(
        "ollama/llama3.1:8b", Band.B, 65.0, 8192, True, None, "manual", "Local, private"
    ),
    ModelRanking(
        "groq/llama-3.1-8b", Band.B, 62.0, 8192, True, None, "manual", "Fast small"
    ),
    # Unmeasured — postdate knowledge, must be measured
    ModelRanking(
        "nemotron-3-super-120b-a12b",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge, needs bench",
    ),
    ModelRanking(
        "glm-5.2",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
    ModelRanking(
        "deepseek-v4-pro",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
    ModelRanking(
        "kimi-k3",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
    ModelRanking(
        "gpt-5.5",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
    ModelRanking(
        "gemini-3.5-pro",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
    ModelRanking(
        "claude-fable-5",
        Band.UNMEASURED,
        None,
        None,
        None,
        None,
        "unmeasured",
        "Postdates knowledge",
    ),
)


def sort_by_intelligence(rankings: list[ModelRanking]) -> list[ModelRanking]:
    """Sort models from smartest to dumbest.

    - Measured models sorted by score desc
    - Unmeasured treated as band B (middle) until measured
    - Within same band, higher score first
    """
    band_order = {Band.S: 0, Band.A: 1, Band.B: 2, Band.C: 3, Band.UNMEASURED: 2}

    def sort_key(r: ModelRanking):
        # Unmeasured with no score → treat as 70 (band B)
        score = r.score if r.score is not None else 70.0
        return (band_order[r.band], -score, r.model_ref)

    return sorted(rankings, key=sort_key)


def filter_by_band(rankings: list[ModelRanking], band: Band) -> list[ModelRanking]:
    return [r for r in rankings if r.band == band]
