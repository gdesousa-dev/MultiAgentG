"""P-034: a module retired for having no production caller leaves a guard.

The owner's decision of 2026-11-07 (P-034) retires a module with no production
caller only when its function is demonstrably owned by the source of truth that
production already runs. Each test below fixes one such verdict in both
directions: the retired surface stays gone, and the live surface that owns the
function keeps owning it.

The verdicts and their measurements are recorded in
`docs/specs/013-dead-code/tasks-r1.md`.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "multiagentg"
VENDOR = REPO / "vendor" / "openhands"


# ------------------------------------------------------------ loop detector
def test_the_loop_detector_without_a_caller_stays_retired():
    """The loop detector nothing called is gone; the live one keeps the function.

    The production conversation of the vendored agent server runs the detector
    by default (`stuck_detection=True`), so loop detection has one source of
    truth and the retired copy does not come back.
    """
    assert not (SRC / "application" / "loops").exists()
    assert not (SRC / "application" / "loops.py").exists()

    live = VENDOR / "sdk" / "conversation" / "stuck_detector.py"
    assert live.exists(), "the live loop detector lost its file"

    conversation = VENDOR / "sdk" / "conversation" / "impl" / "local_conversation.py"
    assert "StuckDetector" in conversation.read_text(encoding="utf-8"), (
        "the production conversation no longer wires the live detector"
    )


# --------------------------------------------------------------- git reading
def test_the_git_reading_package_without_a_caller_stays_retired():
    """The git reading package nothing called is gone; the live surface keeps it.

    The vendored agent server serves the git routes of the canvas (`/git/*`) and
    every `git` it launches goes through the hardened wrapper
    (`infrastructure/git_seguro.py`), so git has one source of truth and the
    retired package does not come back.
    """
    assert not (SRC / "infrastructure" / "git").exists()

    live_router = VENDOR / "agent_server" / "api.py"
    assert "git_router" in live_router.read_text(encoding="utf-8"), (
        "the live git routes are no longer mounted"
    )
    assert (VENDOR / "sdk" / "git" / "utils.py").exists()

    from multiagentg.infrastructure.git_seguro import endurecer

    assert callable(endurecer), "the hardened git execution point is gone"
