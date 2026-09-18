"""Slice 6 — mag bench: medir, no opinar."""

import asyncio
import tempfile
from pathlib import Path

import pytest

from multiagentg.application.bench import BenchSuite, get_suite, run_bench
from multiagentg.application.bench.bench import TaskCategory


def test_suite_has_30_tasks():
    suite = get_suite()
    assert len(suite) == 30

    # Check distribution
    cats = [t.category for t in suite]
    assert cats.count(TaskCategory.TOOL_CALLING) == 10
    assert cats.count(TaskCategory.MULTI_FILE_EDIT) == 6
    assert cats.count(TaskCategory.LONG_CONTEXT) == 5
    assert cats.count(TaskCategory.INSTRUCTION_FOLLOWING) == 5
    assert cats.count(TaskCategory.REASONING) == 4


def test_tasks_are_deterministic():
    suite1 = get_suite()
    suite2 = get_suite()
    # IDs should be same, prompts deterministic except needle which uses uuid
    # Check at least IDs match
    assert [t.id for t in suite1] == [t.id for t in suite2]


@pytest.mark.asyncio
async def test_bench_runs_and_produces_score():
    suite = BenchSuite()
    result = await suite.run_all("test-model")

    assert result.model_ref == "test-model"
    assert 0.0 <= result.total_score <= 1.0
    assert result.band in ("S", "A", "B", "C")
    assert len(result.task_results) == 30
    assert result.source == "bench"

    ranking = result.to_ranking()
    assert ranking["model_ref"] == "test-model"
    assert ranking["source"] == "bench"


@pytest.mark.asyncio
async def test_bench_saves_to_file():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "results.json"
        results = await run_bench(["model-a", "model-b"], output_path=out)

        assert len(results) == 2
        assert out.exists()

        import json

        data = json.loads(out.read_text())
        assert len(data) == 2
        assert data[0]["model_ref"] == "model-a"
        assert data[0]["source"] == "bench"


def test_bench_measures_not_opinates():
    """Critical: bench must measure, not opinionate — source must be bench."""
    suite = BenchSuite()
    # Seed rankings have source=manual or unmeasured, bench has source=bench
    # This ensures we don't confuse opinionated ranking with measured
    import asyncio

    result = asyncio.run(suite.run_all("test-model"))
    assert result.source == "bench"
    assert result.to_ranking()["source"] == "bench"
