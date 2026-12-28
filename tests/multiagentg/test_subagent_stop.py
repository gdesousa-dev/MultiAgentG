"""Stopping a conversation stops its subagents, on a real server.

Each test runs one scenario of `subagent_stop_probe.py` in a process of its own:
the vendored server, a scripted brain and the HTTP API the interface uses.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

ROOT = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).with_name("subagent_stop_probe.py")


def _run(tmp_path, scenario):
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "vendor")])
    for name in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
        env[name] = str(home)
    env.pop("OH_PERSISTENCE_DIR", None)
    arguments = [str(tmp_path / "data"), str(PLAZO_PROCESO_S / 10), scenario]
    process = subprocess.run(
        [sys.executable, "-c", PROBE.read_text(encoding="utf-8"), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lines = [x for x in process.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines, process.stdout[-3000:] + process.stderr[-6000:]
    return json.loads(lines[-1][len("RESULT ") :])


def _stopped(notice):
    assert notice["state"] == "error"
    assert notice["sessionID"]


def test_interrupt_stops_a_background_child(tmp_path):
    result = _run(tmp_path, "interrupt-background")
    assert result["files"] == ["f1"]
    [notice] = result["notices"]
    _stopped(notice)


def test_interrupt_stops_a_foreground_child_and_says_which_it_was(tmp_path):
    result = _run(tmp_path, "interrupt-foreground")
    assert result["files"] == ["f1"]
    # The call was cut short, so its answer comes as a notice.
    [notice] = result["notices"]
    _stopped(notice)


def test_pause_stops_a_foreground_child(tmp_path):
    result = _run(tmp_path, "pause-foreground")
    assert result["files"] == ["f1"]
    [observation] = result["observed"]
    _stopped(observation)


def test_interrupt_stops_a_child_of_the_task_tool(tmp_path):
    assert _run(tmp_path, "interrupt-task")["files"] == ["f1"]


def test_deleting_does_not_wait_for_a_foreground_childs_model(tmp_path):
    result = _run(tmp_path, "delete-foreground")
    assert result["deleted"] == 200
    assert result["model_still_held"]
    assert result["files"] == ["f1"]


@pytest.mark.parametrize("answer", ["accepted", "rejected"])
def test_a_notice_waits_for_the_result_of_the_call_being_confirmed(tmp_path, answer):
    result = _run(tmp_path, f"notice-{answer}")
    # No provider takes a message between a tool call and its result.
    assert result["broken"] == []
    assert result["early"] == []
    [notice] = result["notices"]
    assert notice["state"] == "completed"


def test_an_asking_child_does_nothing_after_its_conversation_is_deleted(tmp_path):
    assert _run(tmp_path, "delete-asking")["files"] == ["f1"]


def test_an_asking_child_has_the_iteration_limit_of_its_parent(tmp_path):
    result = _run(tmp_path, "limit-asking")
    assert result["calls_of_children"] == 5
    [observation] = result["observed"]
    assert "maximum iterations" in observation["error"]


def test_a_follow_up_of_an_asking_child_keeps_its_history_in_order(tmp_path):
    result = _run(tmp_path, "follow-up-asking")
    assert result["broken"] == []
    [notice] = result["notices"]
    assert notice["state"] == "completed"


@pytest.mark.parametrize("scenario", ["delete-background", "delete-foreground"])
def test_a_deleted_conversation_does_not_come_back_to_disk(tmp_path, scenario):
    result = _run(tmp_path, scenario)
    assert result["deleted"] == 200
    assert result["folder"] is False


def test_a_conversation_with_a_child_at_work_is_not_evicted_as_idle(tmp_path):
    result = _run(tmp_path, "eviction")
    assert result["while_working"] is False
    assert result["after"] is True


def test_the_user_is_asked_what_a_background_child_would_confirm(tmp_path):
    result = _run(tmp_path, "user-background")
    asked = result["entry"]["operacion"]
    assert "'writer'" in asked and "file_editor" in asked and "made" in asked
    # Nothing runs before the answer, and the parent goes on meanwhile.
    assert result["before"] == []
    assert result["parent_status"] == "finished"
    assert result["files"] == ["made"]
    assert result["pending"] == []
    [notice] = result["notices"]
    assert notice["state"] == "completed"


@pytest.mark.parametrize(
    ("answer", "written"), [("approves", ["made"]), ("denies", [])]
)
def test_the_user_answers_for_a_foreground_child(tmp_path, answer, written):
    result = _run(tmp_path, f"user-{answer}")
    assert result["before"] == []
    assert result["files"] == written
    assert result["pending"] == []
    [observation] = result["observed"]
    assert observation["state"] == "completed"
    assert result["broken"] == []


def test_an_approval_covers_only_that_action(tmp_path):
    assert _run(tmp_path, "user-twice")["files"] == ["f1"]


@pytest.mark.parametrize(
    "how",
    [
        "interrupt-foreground",
        "interrupt-background",
        "pause-foreground",
        "delete-foreground",
    ],
)
def test_stopping_the_parent_withdraws_the_question(tmp_path, how):
    assert _run(tmp_path, f"user-{how}")["files"] == []


def test_a_follow_up_does_not_wait_behind_a_question(tmp_path):
    result = _run(tmp_path, "user-follow-up")
    assert result["follow_up"]["state"] == "error"
    assert "waiting for the user" in result["follow_up"]["error"]
    assert result["files"] == ["made"]
    assert result["broken"] == []


def test_the_user_is_asked_for_a_child_of_the_task_tool(tmp_path):
    result = _run(tmp_path, "user-task")
    assert "'writer'" in result["entry"]["operacion"]
    assert result["files"] == ["made"]


def test_what_a_failed_gate_left_pending_never_runs(tmp_path):
    result = _run(tmp_path, "user-gate-fails")
    assert result["files"] == []
    assert result["pending"] == []


def test_waiting_children_leave_the_server_answering(tmp_path):
    result = _run(tmp_path, "user-many")
    assert result["another_was_taken"] is True
    assert len(result["files"]) == result["waiting"]


def test_an_unattended_run_asks_nobody(tmp_path):
    result = _run(tmp_path, "user-unattended")
    assert result["files"] == []
    assert result["pending"] == []
