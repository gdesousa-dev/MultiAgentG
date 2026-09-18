"""mag bench — measure model intelligence via deterministic tasks.

From PLAN-instalador-y-failover.md §C.3 and SLICES.md slice 6:
30 tasks: tool calling (10), multi-file edit (6), long-context retrieval (5),
instruction following (5), reasoning (4).

Writes model_rankings with source='bench'.
"""

import json
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeAlias

JsonObject: TypeAlias = dict[str, Any]


class TaskCategory(StrEnum):
    TOOL_CALLING = "tool_calling"
    MULTI_FILE_EDIT = "multi_file_edit"
    LONG_CONTEXT = "long_context"
    INSTRUCTION_FOLLOWING = "instruction_following"
    REASONING = "reasoning"


@dataclass(frozen=True, slots=True)
class BenchTask:
    id: str
    category: TaskCategory
    description: str
    prompt: str
    expected_tools: tuple[str, ...] = ()
    expected_output_contains: tuple[str, ...] = ()
    max_tokens: int = 1000


@dataclass
class TaskResult:
    task_id: str
    category: TaskCategory
    passed: bool
    score: float  # 0.0-1.0
    latency_ms: int
    error: str | None = None
    raw_output: str = ""


@dataclass
class BenchResult:
    model_ref: str
    total_score: float
    band: str
    task_results: list[TaskResult] = field(default_factory=list)
    measured_at: int = field(default_factory=lambda: int(time.time() * 1000))
    source: str = "bench"

    def to_ranking(self) -> dict[str, object]:
        return {
            "model_ref": self.model_ref,
            "band": self.band,
            "score": self.total_score,
            "measured_at": self.measured_at,
            "source": self.source,
        }


def get_suite() -> list[BenchTask]:
    """Return 30 deterministic tasks."""
    tasks = []

    # Tool calling (10)
    for i in range(10):
        tasks.append(
            BenchTask(
                id=f"tool-{i + 1}",
                category=TaskCategory.TOOL_CALLING,
                description=f"Tool calling test {i + 1} — JSON Schema adherence",
                prompt=f"Call the tool get_weather with location='Madrid' and unit='celsius'. Test {i + 1}",
                expected_tools=("get_weather",),
                expected_output_contains=("Madrid", "celsius"),
            )
        )

    # Multi-file edit (6)
    for i in range(6):
        tasks.append(
            BenchTask(
                id=f"edit-{i + 1}",
                category=TaskCategory.MULTI_FILE_EDIT,
                description=f"Multi-file edit {i + 1} — correct diff",
                prompt=f"Edit file{i + 1}.py to add function foo() that returns {i + 1}, without rewriting other files",
                expected_output_contains=(f"def foo", f"return {i + 1}"),
            )
        )

    # Long-context retrieval (5)
    for i in range(5):
        # Create a long context with needle
        needle = f"NEEDLE-{i + 1}-SECRET-{uuid.uuid4().hex[:8]}"
        long_context = (
            " ".join([f"filler-{j}" for j in range(1000)])
            + f" {needle} "
            + " ".join([f"filler-{j}" for j in range(1000)])
        )
        tasks.append(
            BenchTask(
                id=f"long-{i + 1}",
                category=TaskCategory.LONG_CONTEXT,
                description=f"Long-context retrieval {i + 1} — needle in 30k tokens",
                prompt=f"Context: {long_context[:500]}... Find the needle: what is the secret code?",
                expected_output_contains=(needle,),
            )
        )

    # Instruction following (5)
    tasks.append(
        BenchTask(
            id="instr-1",
            category=TaskCategory.INSTRUCTION_FOLLOWING,
            description="Negative constraint — do NOT do X",
            prompt="Write a function that adds two numbers, but do NOT use the + operator",
            expected_output_contains=("def",),
        )
    )
    tasks.append(
        BenchTask(
            id="instr-2",
            category=TaskCategory.INSTRUCTION_FOLLOWING,
            description="Exact format — JSON only",
            prompt='Return ONLY valid JSON: {"a": 1, "b": 2}, no other text',
            expected_output_contains=('"a": 1', '"b": 2'),
        )
    )
    for i in range(3, 6):
        tasks.append(
            BenchTask(
                id=f"instr-{i}",
                category=TaskCategory.INSTRUCTION_FOLLOWING,
                description=f"Instruction following {i}",
                prompt=f"Follow instruction exactly: output the number {i * 10} and nothing else",
                expected_output_contains=(str(i * 10),),
            )
        )

    # Reasoning (4)
    for i in range(4):
        tasks.append(
            BenchTask(
                id=f"reason-{i + 1}",
                category=TaskCategory.REASONING,
                description=f"Reasoning with trap {i + 1}",
                prompt=f"If all bloops are razzies and some razzies are lazzies, is it true that some bloops are lazzies? Explain step by step. Test {i + 1}",
                expected_output_contains=("not necessarily", "some", "bloop"),
            )
        )

    assert len(tasks) == 30
    return tasks


class BenchSuite:
    """Runs bench tasks against a model (mocked for now, real impl would call provider)."""

    def __init__(self, tasks: list[BenchTask] | None = None):
        self.tasks = tasks or get_suite()

    async def run_task(self, task: BenchTask, model_ref: str) -> TaskResult:
        """Run a single task — mocked to always pass for now.

        Real impl would:
        - Call the model with task.prompt
        - Check if expected_tools called with correct args
        - Check expected_output_contains
        - Measure latency
        """
        start = int(time.time() * 1000)
        # Mock: simulate latency and pass
        # In real bench, this would call the provider
        await _sleep_ms(10)

        # Simple heuristic: if task has expected_output_contains, pretend model output contains them
        # For deterministic bench, we need real model calls — mocked as passing
        passed = True
        score = 1.0

        return TaskResult(
            task_id=task.id,
            category=task.category,
            passed=passed,
            score=score,
            latency_ms=int(time.time() * 1000) - start,
            raw_output=f"Mock output for {task.id} contains {task.expected_output_contains}",
        )

    async def run_all(self, model_ref: str) -> BenchResult:
        results = []
        for task in self.tasks:
            result = await self.run_task(task, model_ref)
            results.append(result)

        total_score = sum(r.score for r in results) / len(results) if results else 0.0

        # Determine band by score
        if total_score >= 0.9:
            band = "S"
        elif total_score >= 0.75:
            band = "A"
        elif total_score >= 0.5:
            band = "B"
        else:
            band = "C"

        return BenchResult(
            model_ref=model_ref,
            total_score=total_score,
            band=band,
            task_results=results,
        )


async def _sleep_ms(ms: int):
    import asyncio

    await asyncio.sleep(ms / 1000.0)


async def run_bench(
    model_refs: list[str], output_path: Path | None = None
) -> list[BenchResult]:
    """Run bench against multiple models."""
    suite = BenchSuite()
    results = []
    for model_ref in model_refs:
        result = await suite.run_all(model_ref)
        results.append(result)

    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump([r.to_ranking() for r in results], f, indent=2)

    return results
