"""The CPU profile: ten seconds of stacks as numbers and redacted labels."""

import json
import threading
from types import SimpleNamespace
from typing import cast

import pytest

from multiagentg.infrastructure.diagnostics import cpu


class Clock:
    """Time that only passes while somebody waits."""

    def __init__(self) -> None:
        self.now = 100.0
        self.stopped = False

    def monotonic(self) -> float:
        return self.now

    def wait(self, delay: float) -> bool:
        self.now += delay
        return self.stopped


def frame(function, filename, line, back=None):
    code = SimpleNamespace(co_name=function, co_filename=filename)
    return SimpleNamespace(
        f_code=code, f_lineno=line, f_back=back, f_locals="secret-local"
    )


def threads():
    outer = frame("main", "/home/private-dir/app.py", 3)
    return {
        2: frame("<lambda>", "<string>", None, outer),
        1: frame("work", "/home/private-dir/app.py", 9, outer),
    }


def profile(clock, frames=threads):
    stop = cast(threading.Event, clock)
    return json.loads(cpu.capture(stop, monotonic=clock.monotonic, frames=frames))


def test_two_hundred_snapshots_close_at_ten_seconds():
    clock = Clock()
    taken = []

    def frames():
        taken.append(round((clock.now - 100.0) * 1000))
        return threads()

    data = profile(clock, frames)

    assert taken == list(range(0, 10_000, 50))
    assert list(data) == ["nodes", "startTime", "endTime", "samples", "timeDeltas"]
    assert data["startTime"] == 100_000_000
    assert data["endTime"] - data["startTime"] == 10_000_000
    assert len(data["samples"]) == len(data["timeDeltas"]) == 200
    assert data["timeDeltas"][:3] == [0, 50_000, 50_000]


def test_the_nodes_form_a_tree_of_every_thread():
    data = profile(Clock())

    nodes = {node["id"]: node for node in data["nodes"]}
    for node in nodes.values():
        assert list(node) == ["id", "callFrame", "hitCount", "children"]
        assert list(node["callFrame"]) == [
            "functionName",
            "scriptId",
            "url",
            "lineNumber",
            "columnNumber",
        ]
        assert node["callFrame"]["scriptId"].isdigit()
        assert set(node["children"]) <= set(nodes)
    assert set(data["samples"]) <= set(nodes)
    calls = {
        (n["callFrame"]["functionName"], n["callFrame"]["url"]): n["hitCount"]
        for n in nodes.values()
    }
    assert calls == {
        ("(root)", ""): 0,
        ("main", "app.py"): 0,
        ("work", "app.py"): 200,
        ("<redacted>", ""): 200,
    }
    assert nodes[1]["callFrame"]["lineNumber"] == -1
    assert {nodes[s]["callFrame"]["functionName"] for s in data["samples"]} == {
        "work",
        "<redacted>",
    }
    text = json.dumps(data)
    assert "private-dir" not in text and "secret-local" not in text


def test_real_threads_are_sampled():
    release = threading.Event()
    other = threading.Thread(target=release.wait, daemon=True)
    other.start()
    clock = Clock()
    try:
        stop = cast(threading.Event, clock)
        data = json.loads(cpu.capture(stop, monotonic=clock.monotonic))
    finally:
        release.set()
        other.join()

    names = {node["callFrame"]["functionName"] for node in data["nodes"]}
    assert {"wait", "test_real_threads_are_sampled"} <= names


def test_a_stopping_server_or_a_frame_error_gives_no_profile():
    clock = Clock()
    clock.stopped = True
    with pytest.raises(cpu.Cancelled):
        profile(clock)

    def broken():
        raise RuntimeError("no frames")

    with pytest.raises(RuntimeError):
        profile(Clock(), broken)
