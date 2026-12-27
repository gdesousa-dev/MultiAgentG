"""Where the threads are, as a profile of numbers and redacted labels.

Layer: infrastructure. Ten seconds of stacks in the shape a profile viewer
opens: of each frame, a plain function name, a plain basename and a line.
Nothing else of a frame is read, and no thread is named.
"""

import json
import re
import sys
import threading
import time
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from multiagentg.infrastructure.diagnostics.heap import REDACTED, basename

FORMAT = "chrome-cpuprofile-v1"
SNAPSHOTS = 200
INTERVAL_S = 0.05
DURATION_S = 10.0
#: Frames kept of one stack, from the innermost.
MAX_DEPTH = 128

_FUNCTION = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


class Cancelled(Exception):
    """The server is stopping: there is no profile."""


class _Tree:
    """The nodes of one capture; equal stacks share them, whatever the thread."""

    def __init__(self) -> None:
        self.nodes: list[dict] = []
        self.scripts: dict[str, str] = {"": "0"}
        self.children: dict[tuple[int, str, str, int], int] = {}
        self.root = self._node("(root)", "", -1)

    def _node(self, function: str, url: str, line: int) -> int:
        script = self.scripts.setdefault(url, str(len(self.scripts)))
        self.nodes.append(
            {
                "id": len(self.nodes) + 1,
                "callFrame": {
                    "functionName": function,
                    "scriptId": script,
                    "url": url,
                    "lineNumber": line,
                    "columnNumber": 0,
                },
                "hitCount": 0,
                "children": [],
            }
        )
        return len(self.nodes)

    def leaf(self, frame: Any) -> int:
        stack = []
        while frame is not None and len(stack) < MAX_DEPTH:
            code = frame.f_code
            name = code.co_name
            number = frame.f_lineno
            stack.append(
                (
                    name if _FUNCTION.fullmatch(name) else REDACTED,
                    basename(code.co_filename),
                    number - 1 if number else -1,
                )
            )
            frame = frame.f_back
        current = self.root
        for call in reversed(stack):
            key = (current, *call)
            child = self.children.get(key)
            if child is None:
                child = self.children[key] = self._node(*call)
                self.nodes[current - 1]["children"].append(child)
            current = child
        self.nodes[current - 1]["hitCount"] += 1
        return current


def capture(
    stop: threading.Event | None = None,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    frames: Callable[[], dict[int, Any]] | None = None,
) -> bytes:
    """200 snapshots, one every 50 ms, closed at ten seconds.

    A snapshot adds every thread's stack to the tree; its one sample is the
    leaf of one of them, taking turns.
    """
    stop = stop or threading.Event()
    snapshot = frames or sys._current_frames
    tree = _Tree()
    start = monotonic()

    def until(offset: float) -> int:
        delay = start + offset - monotonic()
        if delay > 0 and stop.wait(delay):
            raise Cancelled
        return round(monotonic() * 1_000_000)

    samples: list[int] = []
    times: list[int] = []
    for index in range(SNAPSHOTS):
        times.append(until(index * INTERVAL_S))
        current = snapshot()
        leaves = [tree.leaf(current[thread]) for thread in sorted(current)]
        del current
        samples.append(leaves[index % len(leaves)] if leaves else tree.root)
    end = until(DURATION_S)
    deltas = [0] + [max(0, b - a) for a, b in pairwise(times)]
    return json.dumps(
        {
            "nodes": tree.nodes,
            "startTime": round(start * 1_000_000),
            "endTime": end,
            "samples": samples,
            "timeDeltas": deltas,
        }
    ).encode("ascii")
