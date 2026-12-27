"""A notice from the product in a conversation's event stream.

Layer: infrastructure. Work that outlives the call that started it —an image being
generated, a subagent running— tells its conversation when it ends, from a thread
that is not the one running the conversation. There is one way to do it, here.

A notice is a user message, and a provider refuses a history with one between a tool
call and its result. While a call waits for its result —for a confirmation above
all— the notice is held, and it follows the result.
"""

import functools
import importlib
import inspect
from collections.abc import Callable
from typing import Any

#: Where a conversation keeps the notices that wait for a result.
_HELD = "_mag_held_notices"
_MARK = "_mag_holds_notices"


def notifier(conversation: Any) -> Callable[[str], None] | None:
    """What tells this conversation a text, or None when there is no conversation."""
    if conversation is None:
        return None

    def notify(text: str) -> None:
        emit(conversation, text)

    return notify


def emit(conversation: Any, text: str) -> None:
    """Add one environment message with this text to the conversation.

    It goes through `_on_event_with_state_lock`, the vendored door for an event
    that comes from a thread other than the run loop, and waits there while a step
    holds the state. A conversation without that door gets it in its event log.
    Once `install` has run, one with a call that has no result yet holds it.
    """
    # `importlib` and not a `from`: the vendor is the tree under `vendor/`, not a
    # dependency of the lock, and this module loads and is tested without it.
    message_event = importlib.import_module(
        "openhands.sdk.event.llm_convertible.message"
    ).MessageEvent
    sdk_llm = importlib.import_module("openhands.sdk.llm")

    event = message_event(
        source="environment",
        llm_message=sdk_llm.Message(
            role="user", content=[sdk_llm.TextContent(text=text)]
        ),
    )
    if not getattr(conversation, _MARK, False):
        _deliver(conversation, event)
        return
    with conversation.state:
        if _waits_for_results(conversation):
            setattr(conversation, _HELD, [*getattr(conversation, _HELD, ()), event])
        else:
            _deliver(conversation, event)


def _deliver(conversation: Any, event: Any) -> None:
    locked = getattr(conversation, "_on_event_with_state_lock", None)
    if callable(locked):
        locked(event)
        return
    append = getattr(getattr(conversation, "state", None), "append_event", None)
    if callable(append):
        append(event)


def _waits_for_results(conversation: Any) -> bool:
    state = importlib.import_module("openhands.sdk.conversation.state")
    events = conversation.state.events
    return bool(state.ConversationState.get_unmatched_actions(events))


def _release(conversation: Any) -> None:
    """Deliver the held notices, once every call has its result."""
    if not getattr(conversation, _HELD, None):
        return
    with conversation.state:
        if _waits_for_results(conversation):
            return
        held = getattr(conversation, _HELD)
        setattr(conversation, _HELD, [])
        for event in held:
            _deliver(conversation, event)


def _releasing(method: Callable, conversation_of: Callable) -> Callable:
    """`method`, followed by the notices its end lets through."""
    if inspect.iscoroutinefunction(method):

        async def then(*args, **kwargs):
            try:
                return await method(*args, **kwargs)
            finally:
                _release(conversation_of(args, kwargs))

    else:

        def then(*args, **kwargs):
            try:
                return method(*args, **kwargs)
            finally:
                _release(conversation_of(args, kwargs))

    return functools.wraps(method)(then)


def install() -> None:
    """Wrap where a call gets its result. The caller does it once per process.

    A step answers the calls it makes, or the ones that were confirmed; a run that
    is interrupted answers them as it ends; and a rejection answers them alone.
    """
    agent = importlib.import_module("openhands.sdk.agent").Agent
    conversation = importlib.import_module(
        "openhands.sdk.conversation.impl.local_conversation"
    ).LocalConversation

    def itself(args, kwargs):
        return args[0]

    def stepped(args, kwargs):
        return kwargs.get("conversation") or args[1]

    for name in ("run", "arun", "reject_pending_actions"):
        setattr(conversation, name, _releasing(getattr(conversation, name), itself))
    for name in ("step", "astep"):
        setattr(agent, name, _releasing(getattr(agent, name), stepped))
    setattr(conversation, _MARK, True)
