"""The rounds of a conversation's subagents: one child, one round at a time.

Layer: infrastructure. A round is what a subagent does with one prompt, from the
moment it is sent until the child stops. This module decides who runs a round, who
waits for it, who is told when it ends and what closing means. It knows nothing of
the vendor: creating a child, talking to it and closing it is a `Children` port,
which `subagent_tool` implements over the vendored task manager.

What holds throughout:

- a child has one round at most. A prompt for a child that is running joins its
  round, and one for a child that is not starts another. Which of the two it is, is
  decided under the lock of that child, and the end of a round is too, so a prompt
  is never left in a conversation nobody runs;
- the result is published before anybody writes it to the parent. The parent holds
  its own state while one of its tools runs, and that tool may be waiting for this
  very result, so writing first would stop both for good;
- every round runs in a thread of its own. A background round tells the parent once.
  A foreground one answers and tells nothing, unless a background prompt joined it
  or its caller stopped waiting: those are promised a notice;
- stopping the parent stops every child at work, and a call that was being admitted
  starts nothing. A call that waits for one that is slow to stop stops waiting, so
  whatever waits for the parent's step goes on;
- closing takes no new work, stops the children and waits for them with one deadline.
  What does not stop in time is named and kept, and closing again tries again.
"""

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from multiagentg.infrastructure.agent_server.guardia import _tapar

#: The name the agent calls the tool by.
TOOL_NAME: Final = "subagent"

RUNNING: Final = "running"
COMPLETED: Final = "completed"
ERROR: Final = "error"

#: The most characters of a result or an error a notice carries, mark included.
NOTICE_LIMIT: Final = 4000

#: How often a child that is being closed is asked again to stop: a pause that
#: arrives before its run loop starts is undone by the loop.
_ASK_AGAIN_S: Final = 0.2

_SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

_LOG = logging.getLogger("multiagentg.agent_server")


class SubagentError(ValueError):
    """A call that starts nothing; the message says why."""


def check_session_id(value: object) -> str:
    """The id of a child as this product writes it, or a refusal.

    Only the canonical form: any other spelling of the same number would be a
    second name for one child.
    """
    if not isinstance(value, str) or _SESSION_ID.fullmatch(value) is None:
        raise SubagentError(
            "sessionID is the lowercase dashed id a previous call answered with; "
            "leave it out to start a new subagent"
        )
    return value


@dataclass(frozen=True, slots=True)
class Answer:
    """What a call answers with, or what a round ended with."""

    session_id: str
    agent: str
    state: str
    result: str | None = None
    error: str | None = None

    def payload(self) -> dict[str, str | None]:
        return {
            "sessionID": self.session_id,
            "agent": self.agent,
            "state": self.state,
            "result": self.result,
            "error": self.error,
        }

    def text(self) -> str:
        return json.dumps(self.payload(), ensure_ascii=False, sort_keys=True)

    def notice(self) -> str:
        """The text of the parent's notice: redacted and cut, the shape kept."""
        payload = self.payload()
        for key in ("result", "error"):
            value = payload[key]
            if value is not None:
                payload[key] = _cut(_tapar(value))
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _cut(value: str) -> str:
    if len(value) <= NOTICE_LIMIT:
        return value
    return value[: NOTICE_LIMIT - 1] + "…"


class Children(Protocol):
    """What a round needs of the conversations of the children.

    `handle` is whatever the implementation names a child with. `send`, `run`,
    `unanswered`, `outcome` and `release` are called with a conversation open.
    """

    def create(self, agent: str, description: str) -> tuple[Any, str]:
        """A new child, open: its handle and its session id."""
        ...

    def check(self, handle: Any, agent: str) -> None:
        """Refuse a follow-up the identity stored with the child does not allow."""
        ...

    def reopen(self, handle: Any, agent: str) -> None:
        """Open again the conversation of a child that ended a round."""
        ...

    def send(self, handle: Any, prompt: str) -> None: ...

    def run(self, handle: Any) -> None:
        """Run the child until it stops."""
        ...

    def unanswered(self, handle: Any) -> bool:
        """Whether a prompt is left that the child stopped without reading."""
        ...

    def outcome(self, handle: Any) -> tuple[bool, str]:
        """Whether the child finished, and its final response or why it did not."""
        ...

    def release(self, handle: Any) -> None:
        """Close the conversation of the child; its record stays."""
        ...

    def cancel(self, handle: Any) -> None:
        """Have the child do nothing more than it is doing, without waiting."""
        ...

    def pause(self, handle: Any) -> None:
        """Ask the child to stop; it may wait for the step in progress."""
        ...

    def charge(self, handle: Any) -> None:
        """Add the cost of the child to the parent, from the parent's own tool."""
        ...

    def report(self, handle: Any, text: str) -> None:
        """Add the cost and one notice to the parent, from any other thread."""
        ...

    def dispose(self) -> None:
        """Let go of what the children shared, once none is left."""
        ...


@dataclass(slots=True, eq=False)
class _Round:
    #: Somebody was answered without the end and is owed a notice.
    owed: bool
    #: The first prompt is in the conversation: a follow-up goes after it.
    sent: threading.Event = field(default_factory=threading.Event)
    #: The answer is published and the conversation is closed.
    done: threading.Event = field(default_factory=threading.Event)
    #: How many follow-ups joined this round.
    joined: int = 0
    answer: Answer | None = None
    stopping: bool = False


@dataclass(slots=True, eq=False)
class _Child:
    handle: Any
    session_id: str
    agent: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    round: _Round | None = None


class SubagentRounds:
    """The subagents of one parent conversation."""

    def __init__(
        self,
        children: Children,
        close_timeout_s: float,
    ) -> None:
        self._port = children
        self._close_timeout_s = close_timeout_s
        #: How long a call waits for a child that was told to stop.
        self._grace_s = close_timeout_s / 2
        self._lock = threading.Lock()
        self._closing = False
        #: How many times the parent was stopped; a call that saw fewer starts nothing.
        self._stops = 0
        self._children: dict[str, _Child] = {}
        #: Every live thread of this manager, with the child it works for.
        self._threads: dict[threading.Thread, str] = {}

    # --- A call ---------------------------------------------------------------

    def call(
        self,
        agent: str,
        description: str,
        prompt: str,
        session_id: str | None = None,
        background: bool = True,
    ) -> Answer:
        """Start a round, or join the one a child is in, and answer.

        In the background the answer is immediate and says `running`; otherwise it
        is the end of the round.
        """
        if session_id is not None:
            check_session_id(session_id)
        self._refuse_if_closing()
        stops = self._stops
        if session_id is None:
            handle, new_id = self._port.create(agent, description)
            child = _Child(handle, new_id, agent)
            round_ = _Round(owed=background)
            with child.lock:
                self._admit(child, round_, prompt, stops)
        else:
            child = self._known(session_id, agent)
            round_ = self._follow_up(child, prompt, background, stops)
        if background:
            return Answer(child.session_id, child.agent, RUNNING)
        return self._wait(child, round_)

    def _wait(self, child: _Child, round_: _Round) -> Answer:
        """The end of the round, for the call that waits for it in the parent's step.

        A child that was told to stop and is still in its model call is not waited
        for: it is promised a notice instead.
        """
        while not round_.done.wait(_ASK_AGAIN_S):
            if round_.stopping and not round_.done.wait(self._grace_s):
                with child.lock:
                    if not round_.done.is_set():
                        round_.owed = True
                        return Answer(child.session_id, child.agent, ERROR, error=_LEFT)
        self._charge(child)
        if round_.answer is None:
            raise SubagentError("the round ended without an answer")
        return round_.answer

    def _known(self, session_id: str, agent: str) -> _Child:
        with self._lock:
            child = self._children.get(session_id)
        if child is None:
            raise SubagentError(
                f"this conversation has no subagent {session_id}: a subagent is "
                "continued from the conversation that started it, while it is open"
            )
        if child.agent != agent:
            raise SubagentError(
                f"{session_id} runs agent {child.agent!r}: a follow-up names that "
                f"agent, not {agent!r}"
            )
        return child

    def _follow_up(
        self, child: _Child, prompt: str, background: bool, stops: int
    ) -> _Round:
        with child.lock:
            self._port.check(child.handle, child.agent)
            active = child.round
            if active is not None:
                active.sent.wait()
                self._port.send(child.handle, prompt)
                active.joined += 1
                active.owed = active.owed or background
                return active
            self._port.reopen(child.handle, child.agent)
            round_ = _Round(owed=background)
            self._admit(child, round_, prompt, stops)
            return round_

    def _admit(self, child: _Child, round_: _Round, prompt: str, stops: int) -> None:
        """Take the round on and start it, or close the child when it may not."""
        with self._lock:
            if not self._closing and stops == self._stops:
                self._children[child.session_id] = child
                child.round = round_
                self._start(child, self._work, child, round_, prompt)
                return
            why = _CLOSED if self._closing else _STOPPED
        self._port.release(child.handle)
        raise SubagentError(why)

    def _refuse_if_closing(self) -> None:
        with self._lock:
            if self._closing:
                raise SubagentError(_CLOSED)

    def _start(self, child: _Child, target: Callable[..., None], *args) -> None:
        """Start a thread this manager answers for; its lock is held by the caller."""

        def run() -> None:
            try:
                target(*args)
            finally:
                with self._lock:
                    self._threads.pop(threading.current_thread(), None)

        thread = threading.Thread(
            target=run, name=f"mag-subagent-{child.session_id}", daemon=True
        )
        self._threads[thread] = child.session_id
        thread.start()

    # --- A round --------------------------------------------------------------

    def _work(self, child: _Child, round_: _Round, prompt: str) -> None:
        try:
            answer = self._run(child, round_, prompt)
        except BaseException as exc:
            # Whoever waits for this round is let go whatever stops it.
            with child.lock:
                if not round_.done.is_set():
                    self._finish(child, round_, exc)
            raise
        if round_.owed:
            self._tell(child, answer)

    def _run(self, child: _Child, round_: _Round, prompt: str) -> Answer:
        joined, failure = 0, None
        try:
            self._port.send(child.handle, prompt)
        except Exception as exc:
            failure = exc
        finally:
            round_.sent.set()
        if failure is None and not round_.stopping:
            joined, failure = self._run_once(child, round_)
        while True:
            with child.lock:
                done = round_.stopping or round_.joined == joined
                if done or not self._left_unread(child):
                    return self._finish(child, round_, failure)
            joined, failure = self._run_once(child, round_)

    def _run_once(self, child: _Child, round_: _Round) -> tuple[int, Exception | None]:
        """Run the child, with the follow-ups it had before and why it failed."""
        joined = round_.joined
        try:
            self._port.run(child.handle)
        except Exception as exc:
            return joined, exc
        return joined, None

    def _left_unread(self, child: _Child) -> bool:
        """Whether a follow-up arrived too late for the run that just ended."""
        if self._closing:
            return False
        try:
            return self._port.unanswered(child.handle)
        except Exception:
            _LOG.exception("subagent %s: cannot read its events", child.session_id)
            return False

    def _finish(
        self, child: _Child, round_: _Round, failure: BaseException | None
    ) -> Answer:
        """Close the child and publish what the round ended with, under its lock."""
        finished, text = False, ""
        if failure is None:
            try:
                finished, text = self._port.outcome(child.handle)
            except Exception as exc:
                failure = exc
        if failure is not None:
            text = str(failure) or type(failure).__name__
        try:
            self._port.release(child.handle)
        except Exception:
            _LOG.exception("subagent %s did not close cleanly", child.session_id)
        if finished:
            answer = Answer(child.session_id, child.agent, COMPLETED, result=text)
        else:
            answer = Answer(child.session_id, child.agent, ERROR, error=text)
        round_.answer = answer
        child.round = None
        round_.done.set()
        return answer

    def _charge(self, child: _Child) -> None:
        try:
            self._port.charge(child.handle)
        except Exception:
            _LOG.exception("the cost of subagent %s was not added", child.session_id)

    def _tell(self, child: _Child, answer: Answer) -> None:
        try:
            self._port.report(child.handle, answer.notice())
        except Exception:
            _LOG.exception(
                "the parent of subagent %s was not told it ended", child.session_id
            )

    def busy(self) -> bool:
        """Whether a child is at work, or its end is still being told."""
        with self._lock:
            return bool(self._threads)

    # --- The end --------------------------------------------------------------

    def stop(self, tell: bool = False) -> None:
        """Stop every child at work, without waiting for any.

        With `tell`, whoever waits for one may never read its answer, so each of
        them also ends with a notice.
        """
        with self._lock:
            self._stops += 1
            for child in self._children.values():
                round_ = child.round
                if round_ is not None:
                    round_.owed = round_.owed or tell
                    self._stop_round(child, round_)

    def _stop_round(self, child: _Child, round_: _Round) -> None:
        """Stop this round; the manager's lock is held by the caller."""
        try:
            self._port.cancel(child.handle)
        except Exception:
            _LOG.exception("subagent %s: cannot be cancelled", child.session_id)
        if not round_.stopping:
            round_.stopping = True
            self._start(child, self._stop, child, round_)

    def close(self) -> None:
        """Stop every child and wait for them, all within one deadline.

        `TimeoutError` names the ones still running. Their records stay, no new
        work is taken, and calling again waits for them again. A child that stops
        late closes its own conversation.
        """
        deadline = time.monotonic() + self._close_timeout_s
        with self._lock:
            self._closing = True
            children = list(self._children.values())
            active = [(c, c.round) for c in children if c.round is not None]
            for child, round_ in active:
                self._stop_round(child, round_)
        for _, round_ in active:
            round_.done.wait(_left(deadline))
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(_left(deadline))
        with self._lock:
            survivors = {c.session_id for c, r in active if not r.done.is_set()}
            survivors.update(self._threads.values())
            if not survivors:
                self._children.clear()
        if survivors:
            raise TimeoutError(
                "subagents still running after "
                f"{self._close_timeout_s:g} s: {', '.join(sorted(survivors))}"
            )
        self._port.dispose()

    def _stop(self, child: _Child, round_: _Round) -> None:
        while not round_.done.is_set():
            try:
                self._port.pause(child.handle)
            except Exception:
                _LOG.exception("subagent %s: cannot be paused", child.session_id)
            round_.done.wait(_ASK_AGAIN_S)


def _left(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


_CLOSED = "the conversation is closing: no subagent is started or continued"
_STOPPED = "the conversation was stopped: no subagent is started or continued"
_LEFT = (
    "stopped while it waited for its model: it starts nothing more, and a message "
    "tells when it ends"
)
