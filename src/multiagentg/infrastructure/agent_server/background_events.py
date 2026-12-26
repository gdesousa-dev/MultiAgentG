"""A notice from the product in a conversation's event stream.

Layer: infrastructure. Work that outlives the call that started it —an image being
generated, a subagent running— tells its conversation when it ends, from a thread
that is not the one running the conversation. There is one way to do it, here.
"""

import importlib
from collections.abc import Callable
from typing import Any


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
    locked = getattr(conversation, "_on_event_with_state_lock", None)
    if callable(locked):
        locked(event)
        return
    append = getattr(getattr(conversation, "state", None), "append_event", None)
    if callable(append):
        append(event)
