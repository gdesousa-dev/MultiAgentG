"""The rounds of a conversation's subagents (spec 025), over fake conversations.

`subagent_body` knows nothing of the vendor, so everything here is a fake child
whose run the test holds and lets go. No model, no server and no real wait: what is
awaited is an event the code under test must set. The vendored side is proved in
`test_subagent_tool.py`.
"""

import json
import threading
import time
import uuid

import pytest

from multiagentg.infrastructure.agent_server import guardia
from multiagentg.infrastructure.agent_server.subagent_body import (
    NOTICE_LIMIT,
    SubagentError,
    SubagentRounds,
    check_session_id,
)
from tests.multiagentg.plazos import PLAZO_HOLGADO_S


class _Conversation:
    def __init__(self):
        self.open = True
        self.prompts: list[str] = []
        self.read = 0
        self.finished = True
        self.text = ""


class FakeChildren:
    """The children of a parent whose state is a lock, as in the vendored server."""

    def __init__(self):
        self.log: list[tuple] = []
        self.children: dict[str, _Conversation] = {}
        self.notices: list[dict] = []
        self.runs = 0
        self.charged: list[str] = []
        self.parent_state = threading.RLock()
        self.told = threading.Semaphore(0)
        self.refused = ""
        #: What a run does besides reading its prompts; the test replaces it.
        self.while_running = lambda handle: None

    def create(self, agent, description):
        handle, session_id = f"task_{len(self.children)}", str(uuid.uuid4())
        self.children[handle] = _Conversation()
        self.log.append(("create", agent, description))
        return handle, session_id

    def check(self, handle, agent):
        self.log.append(("check", agent))
        if self.refused:
            raise SubagentError(self.refused)

    def reopen(self, handle, agent):
        child = self.children[handle]
        assert not child.open, "a conversation is never open twice"
        child.open = True
        self.log.append(("reopen", agent))

    def send(self, handle, prompt):
        child = self.children[handle]
        assert child.open, "a prompt went to a closed conversation"
        child.prompts.append(prompt)
        self.log.append(("send", prompt))

    def run(self, handle):
        self.runs += 1
        child = self.children[handle]
        child.read = len(child.prompts)
        child.text = " | ".join(child.prompts[: child.read])
        self.while_running(handle)

    def unanswered(self, handle):
        child = self.children[handle]
        return child.read < len(child.prompts)

    def outcome(self, handle):
        child = self.children[handle]
        return child.finished, child.text

    def release(self, handle):
        self.children[handle].open = False
        self.log.append(("release",))

    def cancel(self, handle):
        self.log.append(("cancel",))

    def pause(self, handle):
        self.log.append(("pause",))

    def charge(self, handle):
        self.charged.append(handle)

    def report(self, handle, text):
        with self.parent_state:
            self.charged.append(handle)
            self.notices.append(json.loads(text))
        self.told.release()

    def dispose(self):
        self.log.append(("dispose",))

    def did(self, what):
        return [entry for entry in self.log if entry[0] == what]


class Held:
    """A run the test holds: `entered` when it starts, on until `let_go`."""

    def __init__(self, children):
        self.entered = threading.Event()
        self.let_go = threading.Event()
        children.while_running = self

    def __call__(self, handle):
        self.entered.set()
        assert self.let_go.wait(PLAZO_HOLGADO_S)


@pytest.fixture
def children():
    return FakeChildren()


@pytest.fixture
def rounds(children):
    manager = SubagentRounds(children, PLAZO_HOLGADO_S)
    yield manager
    children.while_running = lambda handle: None
    manager.close()


def _told(children, times=1):
    for _ in range(times):
        assert children.told.acquire(timeout=PLAZO_HOLGADO_S)


def _in_thread(call):
    """Run a call in a thread and give back what waits for its answer."""
    answers = []
    thread = threading.Thread(target=lambda: answers.append(call()), daemon=True)
    thread.start()

    def answer():
        thread.join(PLAZO_HOLGADO_S)
        assert not thread.is_alive()
        return answers[0]

    return answer


def _until(condition):
    limit = time.monotonic() + PLAZO_HOLGADO_S
    while not condition():
        assert time.monotonic() < limit, "it never happened"
        time.sleep(0.005)


# --- A new subagent -------------------------------------------------------------


def test_a_background_call_answers_before_the_child_ends(children, rounds):
    held = Held(children)
    answer = rounds.call("aide", "look around", "find it")
    assert held.entered.wait(PLAZO_HOLGADO_S)
    assert answer.payload() == {
        "sessionID": check_session_id(answer.session_id),
        "agent": "aide",
        "state": "running",
        "result": None,
        "error": None,
    }
    assert children.notices == []
    held.let_go.set()
    _told(children)
    assert children.notices == [
        {
            "sessionID": answer.session_id,
            "agent": "aide",
            "state": "completed",
            "result": "find it",
            "error": None,
        }
    ]
    assert children.did("create") == [("create", "aide", "look around")]


def test_a_foreground_call_is_the_end_of_the_round_and_tells_nobody(children, rounds):
    runners = []
    children.while_running = lambda handle: runners.append(threading.current_thread())
    answer = rounds.call("aide", "x", "find it", background=False)
    assert (answer.state, answer.result, answer.error) == ("completed", "find it", None)
    assert runners == [threading.current_thread()]
    assert children.notices == []
    assert children.charged == ["task_0"]


def test_every_new_call_is_another_child(children, rounds):
    first = rounds.call("aide", "x", "one", background=False)
    second = rounds.call("aide", "x", "two", background=False)
    assert first.session_id != second.session_id
    assert second.result == "two"


@pytest.mark.parametrize("raised", [True, False])
def test_a_child_that_fails_is_an_error_in_both_modes(children, rounds, raised):
    def fail(handle):
        child = children.children[handle]
        child.finished, child.text = False, "it broke"
        if raised:
            raise RuntimeError("it broke")

    children.while_running = fail
    answer = rounds.call("aide", "x", "p", background=False)
    assert (answer.state, answer.result, answer.error) == ("error", None, "it broke")
    background = rounds.call("aide", "x", "p")
    _told(children)
    assert children.notices == [
        {
            "sessionID": background.session_id,
            "agent": "aide",
            "state": "error",
            "result": None,
            "error": "it broke",
        }
    ]
    assert not any(child.open for child in children.children.values())


def test_a_prompt_that_cannot_be_sent_ends_the_round_with_its_reason(
    children, rounds, monkeypatch
):
    def broken(handle, prompt):
        raise OSError("no brain")

    monkeypatch.setattr(children, "send", broken)
    rounds.call("aide", "x", "p")
    _told(children)
    assert children.notices[0]["error"] == "no brain"
    assert children.runs == 0


def test_an_empty_result_is_a_result(children, rounds):
    rounds.call("aide", "x", "")
    _told(children)
    assert children.notices[0]["result"] == ""
    assert children.notices[0]["state"] == "completed"


def test_a_notice_that_cannot_be_written_is_logged_and_frees_the_child(
    children, rounds, monkeypatch, caplog
):
    def broken(handle, text):
        children.told.release()
        raise OSError("the parent is gone")

    monkeypatch.setattr(children, "report", broken)
    answer = rounds.call("aide", "x", "p")
    _told(children)
    _until(lambda: "was not told" in caplog.text)
    again = rounds.call("aide", "x", "q", answer.session_id, background=False)
    assert again.state == "completed"


# --- What a notice carries ---------------------------------------------------------


def test_only_the_notice_is_redacted_and_cut(children, rounds):
    secret = "overlay-credential-of-one-agent-987"
    guardia.registrar_tapados([secret])
    long = secret + "ñ" * NOTICE_LIMIT
    whole = rounds.call("aide", "x", long, background=False)
    assert whole.result == long
    rounds.call("aide", "x", long, whole.session_id)
    _told(children)
    told = children.notices[0]["result"]
    assert secret not in told
    assert len(told) == NOTICE_LIMIT
    assert told.endswith("ñ…")


@pytest.mark.parametrize("extra", [0, 1])
def test_the_cut_is_counted_in_characters(children, rounds, extra):
    rounds.call("aide", "x", "é" * (NOTICE_LIMIT + extra))
    _told(children)
    expected = "é" * NOTICE_LIMIT if not extra else "é" * (NOTICE_LIMIT - 1) + "…"
    assert children.notices[0]["result"] == expected


# --- Follow-ups ----------------------------------------------------------------------

_ID = "0b9f4c1e-52ab-4a7e-9d5c-3f2a1b4c5d6e"


@pytest.mark.parametrize(
    "session_id",
    [
        "",
        "   ",
        "task_00000001",
        _ID.upper(),
        "{" + _ID + "}",
        _ID.replace("-", ""),
        f" {_ID}",
        f"{_ID}\n",
        7,
    ],
)
def test_an_id_in_any_other_form_starts_nothing(children, rounds, session_id):
    with pytest.raises(SubagentError, match="sessionID"):
        rounds.call("aide", "x", "p", session_id)
    assert children.log == []


def test_an_unknown_id_or_another_agent_starts_nothing(children, rounds):
    known = rounds.call("aide", "x", "p", background=False).session_id
    before = list(children.log)
    with pytest.raises(SubagentError, match="no subagent"):
        rounds.call("aide", "x", "p", _ID)
    with pytest.raises(SubagentError, match="'aide'"):
        rounds.call("writer", "x", "p", known)
    # Another conversation has its own children, and none of these.
    with pytest.raises(SubagentError, match="no subagent"):
        SubagentRounds(children, PLAZO_HOLGADO_S).call("aide", "x", "p", known)
    assert children.log == before


def test_a_child_whose_stored_identity_does_not_match_is_not_continued(
    children, rounds
):
    known = rounds.call("aide", "x", "p", background=False).session_id
    children.refused = "the task belongs to another conversation"
    with pytest.raises(SubagentError, match="another conversation"):
        rounds.call("aide", "x", "p", known)
    assert children.did("reopen") == []
    assert len(children.did("send")) == 1


def test_an_idle_child_is_continued_as_itself(children, rounds):
    first = rounds.call("aide", "first label", "one", background=False)
    second = rounds.call("aide", "ignored", "two", first.session_id, background=False)
    assert (second.session_id, second.result) == (first.session_id, "one | two")
    third = rounds.call("aide", "ignored", "three", first.session_id)
    assert third.state == "running"
    _told(children)
    assert children.notices[0]["result"] == "one | two | three"
    assert len(children.children) == 1
    assert children.did("create") == [("create", "aide", "first label")]


def test_a_background_prompt_joins_the_round_of_a_running_child(children, rounds):
    held = Held(children)
    first = rounds.call("aide", "x", "one")
    assert held.entered.wait(PLAZO_HOLGADO_S)
    joined = rounds.call("aide", "x", "two", first.session_id)
    assert joined == first
    held.let_go.set()
    _told(children)
    _until(lambda: not rounds._threads)
    assert len(children.notices) == 1
    assert children.notices[0]["result"] == "one | two"
    assert children.did("reopen") == []


def test_a_foreground_prompt_joins_and_waits_with_the_parents_state_held(
    children, rounds
):
    held = Held(children)
    first = rounds.call("aide", "x", "one")
    assert held.entered.wait(PLAZO_HOLGADO_S)

    def join():
        # The parent's step holds its state while its tool waits.
        with children.parent_state:
            answer = rounds.call("aide", "x", "two", first.session_id, background=False)
            return answer, list(children.notices), len(rounds._threads)

    waiting = _in_thread(join)
    _until(lambda: len(children.did("send")) == 2)
    held.let_go.set()
    answer, told_before, threads = waiting()
    assert (answer.state, answer.result) == ("completed", "one | two")
    assert told_before == []
    assert threads == 1
    _told(children)
    _until(lambda: not rounds._threads)
    assert [notice["result"] for notice in children.notices] == ["one | two"]


def test_a_background_prompt_that_joins_a_foreground_round_is_told(children, rounds):
    known = rounds.call("aide", "x", "one", background=False).session_id
    held = Held(children)

    def foreground():
        with children.parent_state:
            return rounds.call("aide", "x", "two", known, background=False)

    waiting = _in_thread(foreground)
    assert held.entered.wait(PLAZO_HOLGADO_S)
    assert rounds.call("aide", "x", "three", known).state == "running"
    held.let_go.set()
    assert waiting().result == "one | two | three"
    _told(children)
    _until(lambda: not rounds._threads)
    assert len(children.notices) == 1


def test_a_prompt_that_arrives_as_the_run_ends_is_run(children, rounds):
    known = []

    def late(handle):
        # Only the first run gets one, after it has read all it was going to.
        if children.runs == 1:
            assert rounds.call("aide", "x", "late", known[0]).state == "running"

    gate = Held(children)
    known.append(rounds.call("aide", "x", "one").session_id)
    assert gate.entered.wait(PLAZO_HOLGADO_S)
    children.while_running = late
    children.runs = 0
    gate.let_go.set()
    _told(children)
    second = rounds.call("aide", "x", "two", known[0])
    assert second.session_id == known[0]
    _told(children)
    _until(lambda: not rounds._threads)
    assert children.children["task_0"].read == 3
    assert [notice["result"] for notice in children.notices] == [
        "one",
        "one | two | late",
    ]


def test_no_prompt_is_lost_however_the_calls_cross(children, rounds):
    known = rounds.call("aide", "x", "start", background=False).session_id
    failures = []

    def many(name):
        try:
            for number in range(25):
                background = number % 3 != 0
                rounds.call("aide", "x", f"{name}{number}", known, background)
        except Exception as exc:
            failures.append(exc)

    callers = [threading.Thread(target=many, args=(name,)) for name in "abcd"]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(PLAZO_HOLGADO_S)
    _until(lambda: not rounds._threads)
    child = children.children["task_0"]
    assert failures == []
    assert len(child.prompts) == child.read == 101
    assert not child.open


# --- Closing -----------------------------------------------------------------------------


def test_closing_stops_the_children_and_takes_no_more_work(children):
    rounds = SubagentRounds(children, PLAZO_HOLGADO_S)
    held = Held(children)
    children.pause = lambda handle: held.let_go.set()
    running = rounds.call("aide", "x", "one").session_id
    assert held.entered.wait(PLAZO_HOLGADO_S)
    rounds.close()
    assert not any(child.open for child in children.children.values())
    assert len(children.notices) == 1
    assert children.log[-1] == ("dispose",)
    created = len(children.children)
    for session_id in (None, running):
        with pytest.raises(SubagentError, match="closing"):
            rounds.call("aide", "x", "p", session_id)
    assert len(children.children) == created


def test_a_child_that_does_not_stop_is_named_kept_and_closed_later(children):
    rounds = SubagentRounds(children, 0.2)
    held = Held(children)
    stuck = rounds.call("aide", "x", "one").session_id
    assert held.entered.wait(PLAZO_HOLGADO_S)
    for _ in range(2):
        with pytest.raises(TimeoutError, match=stuck):
            rounds.close()
        assert children.did("dispose") == []
        assert children.children["task_0"].open
    assert children.did("pause")
    held.let_go.set()
    _told(children)
    _until(lambda: not rounds._threads)
    rounds.close()
    assert children.did("dispose") == [("dispose",)]
    assert not children.children["task_0"].open


def test_all_the_children_share_one_deadline(children):
    timeout, many = 1.0, 8
    rounds = SubagentRounds(children, timeout)
    held = Held(children)
    ids = [rounds.call("aide", "x", "p").session_id for _ in range(many)]
    start = time.monotonic()
    with pytest.raises(TimeoutError) as raised:
        rounds.close()
    assert time.monotonic() - start < timeout * many / 2
    assert all(session_id in str(raised.value) for session_id in ids)
    held.let_go.set()
    _told(children, many)
    _until(lambda: not rounds._threads)
    rounds.close()


def test_a_child_created_while_closing_is_closed_and_never_runs(children, monkeypatch):
    rounds = SubagentRounds(children, PLAZO_HOLGADO_S)
    create = children.create

    def slow(agent, description):
        made = create(agent, description)
        rounds.close()
        return made

    monkeypatch.setattr(children, "create", slow)
    with pytest.raises(SubagentError, match="closing"):
        rounds.call("aide", "x", "p")
    assert children.runs == 0
    assert not children.children["task_0"].open


def test_closing_without_children_or_twice_is_quiet(children):
    rounds = SubagentRounds(children, PLAZO_HOLGADO_S)
    rounds.close()
    rounds.close()
    assert children.did("dispose") == [("dispose",), ("dispose",)]
