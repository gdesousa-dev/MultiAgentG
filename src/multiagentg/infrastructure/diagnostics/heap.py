"""The heap as numbers: collector counters and allocations by source label.

Layer: infrastructure. Nothing that was allocated is read: only sizes, counts
and, for a label, the basename and line of a Python file when the name is a
plain one.
"""

import gc
import json
import os
import re
import tracemalloc
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

SCHEMA_VERSION = 1
FORMAT = "heap-json-v1"
MAX_GROUPS = 25
REDACTED = "<redacted>"

_BASENAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\.py")


def basename(filename: str) -> str:
    """The plain Python basename of a file name, or "" when it is not one."""
    name = re.split(r"[\\/]", filename)[-1]
    return name if _BASENAME.fullmatch(name) else ""


def label(filename: str, line: int) -> str:
    name = basename(filename)
    return f"{name}:{line}" if name and line > 0 else REDACTED


def group(statistics: Iterable) -> tuple[int, int, list[dict]]:
    """`(total size, total count, top groups)`: merged after redaction."""
    merged: dict[str, list[int]] = {}
    total_size = total_count = 0
    for entry in statistics:
        frame = entry.traceback[0]
        sums = merged.setdefault(label(frame.filename, frame.lineno), [0, 0])
        sums[0] += entry.size
        sums[1] += entry.count
        total_size += entry.size
        total_count += entry.count
    top = sorted(merged.items(), key=lambda i: (-i[1][0], -i[1][1], i[0]))
    return (
        total_size,
        total_count,
        [
            {"size": size, "count": count, "source": source}
            for source, (size, count) in top[:MAX_GROUPS]
        ],
    )


def capture(now: Callable[[], float]) -> bytes:
    """The heap document. A tracer somebody else started is left running."""
    started = not tracemalloc.is_tracing()
    if started:
        tracemalloc.start()
    try:
        statistics = tracemalloc.take_snapshot().statistics("lineno")
    finally:
        if started:
            tracemalloc.stop()
    total_size, total_count, groups = group(statistics)
    document = {
        "schema_version": SCHEMA_VERSION,
        "pid": os.getpid(),
        "timestamp": datetime.fromtimestamp(int(now()), UTC)
        .isoformat()
        .replace("+00:00", "Z"),
        "gc": {
            "count": list(gc.get_count()),
            "stats": [
                {
                    name: generation[name]
                    for name in ("collections", "collected", "uncollectable")
                }
                for generation in gc.get_stats()
            ],
        },
        "allocations": {
            "total_size": total_size,
            "total_count": total_count,
            "groups": groups,
        },
    }
    return json.dumps(document).encode("ascii")
