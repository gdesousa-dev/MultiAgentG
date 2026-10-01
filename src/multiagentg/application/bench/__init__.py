"""Bench package — measure intelligence, don't opinionate."""

from multiagentg.application.bench.bench import (
    BenchResult,
    BenchSuite,
    BenchTarget,
    TaskResult,
    UnknownTargetError,
    band_for,
    get_suite,
    max_tokens_suite,
    resolve_targets,
    run_bench,
    save_results,
)
from multiagentg.application.bench.ejecutor import EjecutorPython, ResultadoEjecucion

__all__ = [
    "BenchResult",
    "BenchSuite",
    "BenchTarget",
    "EjecutorPython",
    "ResultadoEjecucion",
    "TaskResult",
    "UnknownTargetError",
    "band_for",
    "get_suite",
    "max_tokens_suite",
    "resolve_targets",
    "run_bench",
    "save_results",
]
