"""Give a new conversation its tools, however its agent reaches the server.

Layer: infrastructure. A request carries its agent (Canvas, `mag run`, ACP) or
names a profile the vendored service resolves inside the call (`mag tui`); both
go through `tool_set_mount.tools_for_conversation`. A resumed conversation and a
subagent do not come this way.
"""

import contextlib
import functools
import importlib
from collections.abc import Callable, Collection, Iterator
from contextvars import ContextVar
from typing import Any

from fastapi import HTTPException

from multiagentg.infrastructure.agent_server import tool_set_mount

_MARK = "_mag_tool_set"
_CHOOSE: ContextVar[Callable[..., list[str]] | None] = ContextVar(
    "mag_tool_choice", default=None
)
#: Set by the profile resolution of this call: whether its profile wrote a list.
_EXPLICIT: ContextVar[bool] = ContextVar("mag_tool_profile", default=False)


def _with_tools(agent: Any, choose: Callable[..., list[str]], **how: Any) -> Any:
    """The same agent with the chosen tools; one with none is left alone."""
    from openhands.sdk.tool import Tool

    tools = list(getattr(agent, "tools", None) or [])
    if not tools:
        return agent
    names = [tool.name for tool in tools]
    chosen = choose(names, **how)
    if chosen == names:
        return agent
    known = {tool.name: tool for tool in tools}
    return agent.model_copy(
        update={
            "tools": [known.get(name) or Tool(name=name, params={}) for name in chosen]
        }
    )


@contextlib.contextmanager
def creating(request: Any, cwd: str | None, declared: Collection[str]) -> Iterator[Any]:
    """The request to start, with its tools; the profile path reads them here."""
    choose = functools.partial(
        tool_set_mount.tools_for_conversation,
        cwd=cwd,
        tags=getattr(request, "tags", None),
        declared=declared,
    )
    agent = getattr(request, "agent", None)
    if agent is not None:
        try:
            chosen = _with_tools(agent, choose)
        except tool_set_mount.NoToolLeft as exc:
            raise HTTPException(
                status_code=400, detail={"error": "no_tools", "reason": str(exc)}
            ) from None
        if chosen is not agent:
            request = request.model_copy(update={"agent": chosen})
    token = _CHOOSE.set(choose)
    try:
        yield request
    finally:
        _CHOOSE.reset(token)


def install_profile_tools() -> None:
    """Apply the choice to an agent the server builds from a profile."""
    from openhands.agent_server import conversation_service

    resolver = importlib.import_module("openhands.sdk.profiles.resolver")

    original = conversation_service._resolve_agent_from_profile
    if getattr(original, _MARK, False):
        return
    resolve = resolver.resolve_agent_profile

    @functools.wraps(resolve)
    def resolve_agent_profile(profile, *args, **kwargs):
        _EXPLICIT.set(getattr(profile, "tools", None) is not None)
        return resolve(profile, *args, **kwargs)

    @functools.wraps(original)
    def resolve_from_profile(*args, **kwargs):
        agent, *rest = original(*args, **kwargs)
        choose = _CHOOSE.get()
        if choose is not None:
            agent = _with_tools(agent, choose, explicit=_EXPLICIT.get())
        return (agent, *rest)

    setattr(resolve_from_profile, _MARK, True)
    vars(resolver)["resolve_agent_profile"] = resolve_agent_profile
    conversation_service._resolve_agent_from_profile = resolve_from_profile
