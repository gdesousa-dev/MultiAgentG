"""Who is calling, as this server knows it and not as anybody tells it.

Layer: infrastructure. Two questions are answered here, both from what the process
itself holds:

- **Is this conversation a subagent's?** Its tags say so, but tags are a field of the
  API that any client writes. What counts is the record this server makes when it
  opens a child (`record_child`), tied to the very state object of that conversation
  and dropped when it closes. A conversation that carries the tags without a record
  is neither a child nor a primary: it runs nothing.
- **Whose call has reached our own `/v1`?** An agent of a server with a port talks to
  its brain through `/v1`, where all of them look the same. While a call is in
  flight, and only then, it holds a ticket: a random value sent in a header, that
  says which agent it is and what its `request` overlay carries. It is never stored
  with the conversation, and once the call returns it names nobody.
"""

import contextlib
import secrets
import threading
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Final

from multiagentg.domain.agent_def import (
    TAG_AGENT,
    TAG_INVOCATION,
    TAG_PARENT,
    AgentInvocation,
    RequestOverlay,
)

#: The tags only this server writes. The API refuses them.
RESERVED_TAGS: Final = frozenset({TAG_INVOCATION, TAG_AGENT, TAG_PARENT})

#: What a conversation that claims to be a child, and is not, is decided with. It is
#: an identity with parts missing, which every reader of the tags refuses.
UNRECORDED: Final = {TAG_INVOCATION: "unrecorded"}

#: The header a call to our own `/v1` carries its ticket in.
TICKET_HEADER: Final = "X-Mag-Agent"


# --- The conversations of the subagents -----------------------------------------


@dataclass(frozen=True, slots=True)
class Caller:
    """An agent that calls its brain."""

    agent: str
    #: The `/v1` its calls go to; a call to anywhere else gets no ticket.
    base_url: str = ""
    overlay: RequestOverlay = field(default_factory=RequestOverlay)
    #: A subagent, which pays from its own monthly budget.
    child: bool = False


@dataclass(frozen=True, slots=True)
class Launcher:
    """One of the conversations a subagent comes from: what bounds it."""

    #: The subagent that conversation runs as; None for a primary one, which runs
    #: as the agent in force.
    agent: str | None = None
    #: Its state, for the confirmation policy it runs under.
    state: Any = None


#: Who launched a conversation this server has no record of launching: the primary.
_THE_PRIMARY: Final = (Launcher(),)


class _RecordedTags(dict[str, str]):
    """The tags of a record, which also knows who launched the child. That is of the
    record only: it is never written with the conversation nor read from one."""

    def __init__(self, tags: dict[str, str], launchers: tuple[Launcher, ...]) -> None:
        super().__init__(tags)
        self.launchers = launchers


@dataclass(frozen=True, slots=True)
class _Child:
    state: Any
    tags: _RecordedTags
    caller: Caller
    #: Whether its run was told to stop; None when no user can be asked for it.
    stopped: Callable[[], bool] | None = None


_LOCK = threading.Lock()
#: By the identity of the state object, which each entry keeps alive: an id of
#: conversation can be chosen by a client, and the object cannot.
_CHILDREN: dict[int, _Child] = {}
#: The children that wait for the user to answer.
_ASKING: set[int] = set()


def tags_of_child(agent_id: str, parent_id: str) -> dict[str, str]:
    """The three tags the conversation of a subagent carries."""
    return {
        TAG_INVOCATION: AgentInvocation.SUBAGENT.value,
        TAG_AGENT: agent_id,
        TAG_PARENT: parent_id,
    }


def record_child(
    state: Any,
    parent_id: str,
    caller: Caller,
    launchers: tuple[Launcher, ...] = _THE_PRIMARY,
    stopped: Callable[[], bool] | None = None,
) -> None:
    """This server opened this conversation as a subagent of another.

    `launchers` is the whole chain above it, from the primary down.
    """
    tags = _RecordedTags(tags_of_child(caller.agent, parent_id), launchers)
    with _LOCK:
        _CHILDREN[id(state)] = _Child(state, tags, caller, stopped)


def forget_child(state: Any) -> None:
    """The conversation of this subagent is closed."""
    with _LOCK:
        _CHILDREN.pop(id(state), None)


def _child_of(state: Any) -> _Child | None:
    with _LOCK:
        child = _CHILDREN.get(id(state))
    return child if child is not None and child.state is state else None


def stop_signal(state: Any) -> Callable[[], bool] | None:
    """What says this child was stopped, or None when no user can be asked for it."""
    child = _child_of(state)
    return None if child is None else child.stopped


@contextlib.contextmanager
def asking(state: Any) -> Iterator[None]:
    """This child waits for the user while the block runs."""
    with _LOCK:
        _ASKING.add(id(state))
    try:
        yield
    finally:
        with _LOCK:
            _ASKING.discard(id(state))


def is_asking(state: Any) -> bool:
    with _LOCK:
        return id(state) in _ASKING


def launchers_above(parent: Any) -> tuple[Launcher, ...]:
    """The chain above a child that the conversation with this state opens."""
    record = _child_of(parent)
    if record is None:
        return (Launcher(state=parent),)
    above = launchers_of(record.tags)
    return (*above, Launcher(record.caller.agent, parent))


def launchers_of(tags: object) -> tuple[Launcher, ...]:
    """Who launched the child with these believed tags."""
    return tags.launchers if isinstance(tags, _RecordedTags) else _THE_PRIMARY


def believed_tags(state: Any) -> object:
    """The tags to decide this conversation with.

    Those of the record for a child, whatever it carries now; its own for any other,
    unless they claim an identity, and then the ones that run nothing.
    """
    child = _child_of(state)
    if child is not None:
        return child.tags
    tags = getattr(state, "tags", None)
    if isinstance(tags, dict) and claims_identity(tags):
        return UNRECORDED
    return tags


def claims_identity(tags: object) -> bool:
    """Whether these tags name any of the ones only this server writes."""
    return isinstance(tags, dict) and not RESERVED_TAGS.isdisjoint(tags)


def child_caller(state: Any) -> Caller | None:
    """The caller a subagent's conversation is, or None for any other."""
    child = _child_of(state)
    return None if child is None else child.caller


# --- The calls to our own /v1 ------------------------------------------------------

_ACTING: ContextVar[Caller | None] = ContextVar("mag_acting_caller", default=None)
_TICKETS: dict[str, Caller] = {}


@contextlib.contextmanager
def acting(caller: Caller | None) -> Iterator[None]:
    """The brain calls made inside are this agent's."""
    token = _ACTING.set(caller)
    try:
        yield
    finally:
        _ACTING.reset(token)


@contextlib.contextmanager
def ticket(base_url: str | None) -> Iterator[str | None]:
    """A ticket for one call to this address, or None when it needs none.

    It is good until the call returns. The address must be the `/v1` of the caller's
    own server: what names an agent here is not sent to a provider.
    """
    caller = _ACTING.get()
    if caller is None or not caller.base_url or not base_url:
        yield None
        return
    if base_url.rstrip("/") != caller.base_url.rstrip("/"):
        yield None
        return
    value = secrets.token_urlsafe(32)
    with _LOCK:
        _TICKETS[value] = caller
    try:
        yield value
    finally:
        with _LOCK:
            _TICKETS.pop(value, None)


def holder(value: str | None) -> Caller | None:
    """The agent whose call holds this ticket now, or None."""
    if not value:
        return None
    with _LOCK:
        return _TICKETS.get(value)


def with_ticket(headers: dict[str, str] | None, value: str) -> dict[str, str]:
    """These headers with the ticket, and without another one by the same name."""
    kept = {
        name: header
        for name, header in (headers or {}).items()
        if name.lower() != TICKET_HEADER.lower()
    }
    return {**kept, TICKET_HEADER: value}
