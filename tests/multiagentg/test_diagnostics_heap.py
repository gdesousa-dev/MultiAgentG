"""The heap document: numbers and redacted labels."""

import json
import tracemalloc
from types import SimpleNamespace

import pytest

from multiagentg.infrastructure.diagnostics import heap


def statistic(filename, line, size, count):
    frame = SimpleNamespace(filename=filename, lineno=line)
    return SimpleNamespace(traceback=[frame], size=size, count=count)


@pytest.mark.parametrize(
    ("filename", "line", "expected"),
    [
        ("/home/someone/app/main.py", 3, "main.py:3"),
        ("C:\\work\\main.py", 3, "main.py:3"),
        ("<string>", 3, "<redacted>"),
        ("/x/my-file.py", 3, "<redacted>"),
        ("/x/" + "a" * 65 + ".py", 3, "<redacted>"),
        ("/x/data.json", 3, "<redacted>"),
        ("/x/main.py", 0, "<redacted>"),
    ],
)
def test_a_source_is_a_plain_basename_or_nothing(filename, line, expected):
    assert heap.label(filename, line) == expected


def test_groups_merge_after_redaction_sort_and_stop_at_25():
    entries = [
        statistic("<a>", 1, 5, 1),
        statistic("<b>", 2, 5, 1),
        statistic("z.py", 1, 7, 1),
        statistic("b.py", 1, 7, 2),
        statistic("a.py", 1, 7, 1),
        *(statistic(f"m{i}.py", 1, 1, 1) for i in range(40)),
    ]

    total_size, total_count, groups = heap.group(entries)

    assert (total_size, total_count) == (71, 46)
    assert [g["source"] for g in groups[:4]] == [
        "<redacted>",
        "b.py:1",
        "a.py:1",
        "z.py:1",
    ]
    assert groups[0] == {"size": 10, "count": 2, "source": "<redacted>"}
    assert len(groups) == heap.MAX_GROUPS


def check(document: bytes) -> dict:
    data = json.loads(document)
    assert list(data) == ["schema_version", "pid", "timestamp", "gc", "allocations"]
    assert data["schema_version"] == 1
    assert data["timestamp"] == "1970-01-01T00:00:07Z"
    assert len(data["gc"]["count"]) == 3
    for generation in data["gc"]["stats"]:
        assert list(generation) == ["collections", "collected", "uncollectable"]
    assert list(data["allocations"]) == ["total_size", "total_count", "groups"]
    for group in data["allocations"]["groups"]:
        assert list(group) == ["size", "count", "source"]
    return data


def test_a_tracer_it_starts_it_stops():
    assert not tracemalloc.is_tracing()

    check(heap.capture(lambda: 7.9))

    assert not tracemalloc.is_tracing()


def test_a_tracer_already_running_is_left_alone():
    tracemalloc.start()
    try:
        kept = [bytes(10_000) for _ in range(5)]
        sentinel = "private-" + "text"

        data = check(heap.capture(lambda: 7.0))

        assert tracemalloc.is_tracing()
        assert data["allocations"]["total_size"] >= 50_000
        assert sentinel not in json.dumps(data)
        assert kept
    finally:
        tracemalloc.stop()
