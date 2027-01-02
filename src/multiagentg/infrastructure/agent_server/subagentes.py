"""The subagents of the product, mounted over the vendored task tool.

Layer: infrastructure.

The vendored task tool builds a child from a process-wide registry and hands its
factory only the parent's LLM. Here every child is built from the declaration of
`agents.toml` in force where its parent is: its own brain, model and `request`
overlay, its tools, its permission mode, and the tags the execution gate reads.
Nothing is edited in `vendor/`: the seams are wrapped when the server mounts.

Three rules hold throughout:

- the name of a subagent is literal. No `None`, `default` or alias resolves to
  something else, and a vendor entry of the same name never takes its place;
- nothing is cached. A declaration is read again on every call, so an agent
  removed, disabled or turned primary-only stops running at once;
- the parent's directory and the destination of its server travel in a context
  set around the call, never in the registry or in a process global.
"""

import contextlib
import functools
import importlib
import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Final

from multiagentg.application.command_gate import Accion
from multiagentg.domain.agent_def import (
    AgentDefinition,
    AgentDefinitionError,
    AgentInvocation,
    RequestOverlay,
    child_identity,
)
from multiagentg.domain.agent_profiles import PLAN, PURPOSE, is_builtin
from multiagentg.infrastructure.agent_server import (
    background_events,
    callers,
    gate_ejecucion,
    mag_api,
    request_overlay,
)
from multiagentg.infrastructure.agent_server.headless import TOOLS
from multiagentg.infrastructure.agent_server.llm_agente import LOOPBACK
from multiagentg.infrastructure.managed_config import ManagedConfigError

#: The destination of a server without a port of its own: there is no `/v1` to
#: route through, so a child talks to its brain's profile, as its parent does.
DIRECT: Final = "direct"

_LOG = logging.getLogger("multiagentg.agent_server")

_CWD: ContextVar[str | None] = ContextVar("mag_subagent_cwd", default=None)
_DESTINATION: ContextVar[tuple[int, str] | str | None] = ContextVar(
    "mag_subagent_destination", default=None
)
_CATALOG_CWD: ContextVar[str | None] = ContextVar("mag_catalog_cwd", default=None)
#: The conversation whose call is being made: what its child is bound by.
_PARENT: ContextVar[object] = ContextVar("mag_subagent_parent", default=None)

#: Where a server's destination is kept: on its own conversation service and on
#: each conversation that service runs, so two servers never share one.
_BOUND = "_mag_subagent_destination"
#: The directory whose catalog a `task` tool of a conversation describes.
_TOOL_CWD = "_mag_catalog_cwd"
_MARK = "_mag_subagents"
#: Where a conversation keeps the task managers that work for it.
_MANAGERS = "_mag_task_managers"

#: The tools that start another agent, by the name a model calls them. `delegate`
#: is of no tool here: it is what somebody else's factory may call its own.
DELEGATION_TOOLS: Final = frozenset({"subagent", "task", "delegate"})
#: The same as an agent asks for them: `task` comes from a set with its own name.
DELEGATION_SPECS: Final = DELEGATION_TOOLS | {"task_tool_set"}

#: The vendor's confirmation policy of every child, whatever its permission mode:
#: nobody can answer it, and the gate refuses what would be asked. A policy that
#: asks ends the run at each step, and running it again undoes a stop, restarts the
#: count of iterations and lets a follow-up in between a call and its result.
_CONFIRMATION: Final = "never_confirm"

#: A tool that only reads, and the others that do the same: a child may have it
#: when its parent's conversation was given any of them. Nothing that changes
#: something stands in for another one.
_ALSO_DONE_BY: Final = {
    "grep": ("terminal", "file_editor"),
    "glob": ("terminal", "file_editor"),
    "webfetch": ("terminal",),
    "websearch": ("terminal",),
}


class SubagentRefused(ValueError):
    """A subagent that does not run; the message says why."""


# --- The context of one invocation -------------------------------------------


@contextlib.contextmanager
def invocation_context(
    cwd: str | None,
    destination: tuple[int, str] | str | None,
    parent: object = None,
) -> Iterator[None]:
    """The parent and its directory and server's destination, for one call."""
    cwd_token = _CWD.set(cwd)
    destination_token = _DESTINATION.set(destination)
    parent_token = _PARENT.set(parent)
    try:
        yield
    finally:
        _PARENT.reset(parent_token)
        _DESTINATION.reset(destination_token)
        _CWD.reset(cwd_token)


def context_of(parent) -> contextlib.AbstractContextManager[None]:
    """The context of a call this conversation makes."""
    return invocation_context(
        _working_dir(parent), getattr(parent, _BOUND, None), parent
    )


def current_invocation() -> tuple[str, tuple[int, str] | str]:
    """The directory and destination in force, or a refusal without them."""
    cwd, destination = _CWD.get(), _DESTINATION.get()
    if not cwd or destination is None:
        raise SubagentRefused(
            "a subagent needs the directory and the server of its parent "
            "conversation: nothing runs without them"
        )
    return cwd, destination


# --- The declaration and its factory -----------------------------------------


def subagent_definition(agent_id: object, cwd: str | None) -> AgentDefinition:
    """The declaration `agent_id` names, literally, if it may be a subagent."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise SubagentRefused("a subagent call names its agent: the id is empty")
    try:
        return mag_api.eligible_agent(agent_id, AgentInvocation.SUBAGENT, cwd=cwd)
    except mag_api.MagApiError as exc:
        raise SubagentRefused(str(exc)) from None


def tools_of(defn: AgentDefinition) -> tuple[str, ...]:
    """The tools a child is built with: a subagent starts no other subagent."""
    return tuple(name for name in defn.tools or TOOLS if name not in DELEGATION_SPECS)


def _within_given(names: tuple[str, ...], conversation: object) -> tuple[str, ...]:
    """`names` within what this conversation was given, whatever its agent declares."""
    agent = getattr(conversation, "agent", None)
    if agent is None:
        return names
    only = agent.filter_tools_regex
    given = {
        tool.name for tool in agent.tools if only is None or re.match(only, tool.name)
    }
    return tuple(name for name in names if given & {name, *_ALSO_DONE_BY.get(name, ())})


def tools_within(defn: AgentDefinition, cwd: str) -> tuple[str, ...]:
    """The tools of a child, within those of everyone above it.

    Those its parent's conversation was given, which already are within the ones of
    the conversations above, and those every agent above it declares. An agent
    that declares no tools narrows nothing.
    """
    conversation = _PARENT.get()
    kept = _within_given(tools_of(defn), conversation)
    parent = getattr(conversation, "state", None)
    for launcher in callers.launchers_above(parent):
        if launcher.agent is None:
            try:
                above = gate_ejecucion.primary_in_force(cwd)
            except (mag_api.MagApiError, ManagedConfigError, KeyError, ValueError) as e:
                raise SubagentRefused(f"its parent has no agent to run as: {e}") from e
        else:
            above = subagent_definition(launcher.agent, cwd)
        if above is not None and above.tools:
            kept = tuple(name for name in kept if name in above.tools)
    return kept


def vendor_definition(defn: AgentDefinition):
    """What the vendor reads of a declaration: a fresh one, never a stored one.

    It carries no hooks, iteration cap or budget of its own: the product's hooks
    and the declaration's step cap are applied by the execution gate, and the
    run limits are the parent's.
    """
    from openhands.sdk.subagent.schema import AgentDefinition as VendorDefinition

    return VendorDefinition(
        name=defn.name,
        description=PURPOSE.get(
            defn.name, f"Subagent {defn.name!r} declared in agents.toml"
        ),
        tools=list(tools_of(defn)),
        permission_mode=_CONFIRMATION,
    )


def _builder(agent_id: str):
    """The factory function of one name: it reads everything again on each call."""

    def build(parent_llm):
        # `parent_llm` is not used: a child takes nothing of its parent's brain.
        cwd, destination = current_invocation()
        defn = subagent_definition(agent_id, cwd)
        fields = mag_api.modelo_de_agente(
            agent_id,
            None if destination == DIRECT else destination,
            cwd=cwd,
            invocation=AgentInvocation.SUBAGENT,
        )
        from openhands.sdk import LLM, Agent, AgentContext, Tool
        from openhands.sdk.context.condenser import default_condenser

        llm = LLM(usage_id=f"subagent:{agent_id}", **fields)
        summarizer = llm.model_copy(update={"usage_id": "condenser"})
        summarizer.reset_metrics()
        context = None
        if defn.name == PLAN:
            instruction = gate_ejecucion.plan_context(mag_api.plan_directory())
            context = AgentContext(
                system_message_suffix=instruction, current_datetime=None
            )
        return Agent(
            agent_context=context,
            llm=llm,
            tools=[Tool(name=name) for name in tools_within(defn, cwd)],
            condenser=default_condenser(summarizer),
        )

    return build


def ensure_registered(defn: AgentDefinition) -> None:
    """Give the vendor's registry an entry for this name, once."""
    from openhands.sdk.subagent.registry import register_agent_if_absent

    register_agent_if_absent(defn.name, _builder(defn.name), vendor_definition(defn))


def factory_for(agent_id: str | None):
    """The factory of a call, from the declaration in force for its parent.

    It takes the place of the vendor's lookup by name. The registry gets an entry
    for the name, but what is returned is built from the current declaration, so
    neither a stale entry nor a vendor one of the same name decides anything.
    """
    from openhands.sdk.subagent.registry import AgentFactory

    cwd, _ = current_invocation()
    defn = subagent_definition(agent_id, cwd)
    ensure_registered(defn)
    return AgentFactory(
        factory_func=_builder(defn.name), definition=vendor_definition(defn)
    )


# --- The catalog --------------------------------------------------------------


@contextlib.contextmanager
def catalog_of(cwd: str | None) -> Iterator[None]:
    """The catalog read inside is the one of this directory."""
    token = _CATALOG_CWD.set(cwd)
    try:
        yield
    finally:
        _CATALOG_CWD.reset(token)


def _offered() -> list[AgentDefinition]:
    try:
        return list(mag_api.listar_subagentes(cwd=_CATALOG_CWD.get()).values())
    except mag_api.MagApiError as exc:
        _LOG.warning("no subagent is offered: agents.toml does not load: %s", exc)
        return []


def registered_definitions() -> list:
    """The visible, eligible subagents, as the vendor lists definitions."""
    return [vendor_definition(defn) for defn in _offered()]


def factory_info() -> str:
    """The catalog the model reads in the `task` tool."""
    lines = [
        f"- **{defn.name}**: {defn.description} (tools: {', '.join(defn.tools)})"
        for defn in registered_definitions()
    ]
    return "\n".join(lines) or (
        "- No subagent is declared (agents.toml, mode = 'subagent' or 'all')."
    )


def _task_description() -> str:
    from openhands.tools.task import definition as task_tool

    offered = {defn.name for defn in registered_definitions()}
    return task_tool.TASK_TOOL_DESCRIPTION.format(
        agent_types_info=factory_info(),
        task_tool_examples="\n".join(
            example
            for name, example in task_tool.TASK_TOOL_EXAMPLES.items()
            if name in offered
        ),
    )


# --- What the parent may call ----------------------------------------------------


def check_parent_rules(parent, agent_id) -> None:
    """Refuse a call its parent's own agent may not make, before any factory."""
    tags = callers.believed_tags(getattr(parent, "state", None))
    if gate_ejecucion.contexto_de_un_hijo(tags):
        raise SubagentRefused("a subagent cannot start another subagent")
    decision = gate_ejecucion.decide_subagent_call(
        tags,
        _working_dir(parent),
        str(agent_id or ""),
    )
    if decision.accion is Accion.DENEGAR:
        raise SubagentRefused(decision.motivo)


# --- Follow-ups ---------------------------------------------------------------


#: The file the vendored store writes each conversation's base state to.
_BASE_STATE = "base_state.json"


def persisted_tags(manager, conversation_id) -> object:
    """The tags stored with a child, or None when it has no record to read."""
    record = Path(manager._persistence_dir) / conversation_id.hex / _BASE_STATE
    try:
        return json.loads(record.read_text(encoding="utf-8")).get("tags")
    except OSError, ValueError, AttributeError:
        return None


def check_identity(tags: object, parent, agent_id: str) -> None:
    """Refuse a follow-up to a child that is not this parent's, or not this agent."""
    try:
        identity = child_identity(tags)
    except AgentDefinitionError as exc:
        raise SubagentRefused(f"{exc}: it cannot be resumed") from None
    if identity is None:
        raise SubagentRefused("the task has no subagent record: it cannot be resumed")
    if identity.parent_id != str(parent.state.id):
        raise SubagentRefused("the task belongs to another conversation")
    if agent_id != identity.agent_id:
        raise SubagentRefused(
            f"the task runs agent {identity.agent_id!r}: a follow-up names that "
            f"agent, not {agent_id!r}"
        )


def _check_resume(manager, conversation_id, agent_id: str) -> None:
    """A follow-up goes to its own parent's child, under the same agent.

    The identity is the one persisted with the child, read before any factory,
    LLM or conversation exists, and it is never rewritten.
    """
    tags = persisted_tags(manager, conversation_id)
    check_identity(tags, manager.parent_conversation, agent_id)
    cwd, _ = current_invocation()
    subagent_definition(agent_id, cwd)


# --- The seams of the vendor --------------------------------------------------


def _working_dir(conversation) -> str | None:
    workspace = getattr(getattr(conversation, "state", None), "workspace", None)
    path = getattr(workspace, "working_dir", None)
    return str(path) if path else None


def _bind(event_service, destination) -> None:
    conversation = getattr(event_service, "_conversation", None)
    if conversation is not None and destination is not None:
        setattr(conversation, _BOUND, destination)


def bind_service(service, destination) -> None:
    """The conversations of this service call their subagents through it."""
    setattr(service, _BOUND, destination)
    for event_service in (getattr(service, "_event_services", None) or {}).values():
        _bind(event_service, destination)


def _record_opened(child, agent_id: str, parent) -> None:
    """Leave the record that makes this conversation a subagent's, while it is open."""
    cwd, destination = current_invocation()
    caller = callers.Caller(
        agent=agent_id,
        base_url=_own_v1(destination),
        overlay=subagent_definition(agent_id, cwd).request,
        child=True,
    )

    def stopped() -> bool:
        token = child.cancel_token
        return token is not None and token.is_cancelled

    callers.record_child(
        child.state,
        str(parent.state.id),
        caller,
        callers.launchers_above(parent.state),
        # A server without a port of its own (`mag run`, the editor protocol) has
        # no user who could reach the tray: nothing is asked there.
        None if destination == DIRECT else stopped,
    )


def _wrap_manager() -> None:
    from openhands.tools.task import manager as vendor_manager

    task_manager = vendor_manager.TaskManager
    vendor_manager.get_agent_factory = factory_for
    start = task_manager.start_task
    create = task_manager._get_conversation
    resume_task = task_manager._resume_task
    ensure_parent = task_manager._ensure_parent
    evict = task_manager._evict_task

    def start_task(
        self,
        prompt,
        subagent_type="default",
        resume=None,
        description=None,
        conversation=None,
    ):
        parent = self._parent_conversation or conversation
        check_parent_rules(parent, subagent_type)
        with context_of(parent):
            return start(self, prompt, subagent_type, resume, description, conversation)

    def _ensure_parent(self, conversation):
        ensure_parent(self, conversation)
        parent = self.parent_conversation
        setattr(parent, _MANAGERS, {*_managers_of(parent), self})

    def _get_conversation(self, *args, **kwargs):
        child = create(self, *args, **kwargs)
        # Without its parent's analyzer a child's actions carry no declared
        # risk, and `automatico` would treat every one of them as unknown.
        child.set_security_analyzer(self.parent_conversation.state.security_analyzer)
        agent_id = kwargs["subagent_type"]
        parent_id = str(self.parent_conversation.state.id)
        with child.state:
            child.state.tags = {
                **child.state.tags,
                **callers.tags_of_child(agent_id, parent_id),
            }
        _record_opened(child, agent_id, self.parent_conversation)
        return child

    def _evict_task(self, task):
        try:
            return evict(self, task)
        finally:
            if task.conversation is not None:
                callers.forget_child(task.conversation.state)

    def _resume_task(self, resume, subagent_type):
        task = self._tasks.get(resume)
        if task is not None:
            _check_resume(self, task.conversation_id, subagent_type)
        resumed = resume_task(self, resume, subagent_type)
        # The vendor opens it again without the limits of a run, so a child that
        # is continued would lose the ones it was created with.
        parent = self.parent_conversation
        _record_opened(resumed.conversation, subagent_type, parent)
        resumed.conversation.max_iteration_per_run = parent.max_iteration_per_run
        resumed.conversation.max_budget_per_run = parent.max_budget_per_run
        return resumed

    task_manager._ensure_parent = _ensure_parent
    task_manager.stop_children = _stop_task_children
    task_manager.start_task = start_task
    task_manager._get_conversation = _get_conversation
    task_manager._resume_task = _resume_task
    task_manager._evict_task = _evict_task


def cancel_run(conversation) -> None:
    """Have this conversation start no other tool call in the run it is in."""
    token = getattr(conversation, "cancel_token", None)
    if token is not None:
        token.cancel()


def _stop_task(manager, task_id: str, child) -> None:
    """Stop a child of the `task` tool, again while it is open: a run that had not
    started when it was asked undoes the pause."""
    while manager._tasks[task_id].conversation is child:
        try:
            cancel_run(child)
            child.interrupt()
        except Exception:
            _LOG.exception("subagent %s: cannot be stopped", task_id)
        time.sleep(0.2)


def _stop_task_children(manager, tell: bool) -> None:
    """`TaskManager.stop_children`: its call waits for the child, so it is told."""
    for task_id, task in list(manager._tasks.items()):
        if task.conversation is not None:
            cancel_run(task.conversation)
            threading.Thread(
                target=_stop_task,
                args=(manager, task_id, task.conversation),
                daemon=True,
            ).start()


def _managers_of(conversation) -> tuple:
    """The task managers that have started subagents for this conversation.

    Kept on the conversation itself: its tools may be wrapped by others.
    """
    return tuple(getattr(conversation, _MANAGERS, ()))


def _stop_children(conversation, tell: bool) -> None:
    """Stop the subagents at work for this conversation, without waiting for them.

    It goes before the vendor's own stop, which may wait for the very step that is
    waiting for one of them.
    """
    for manager in _managers_of(conversation):
        manager.stop_children(tell)


def _wrap_stop() -> None:
    """Stopping a conversation stops the subagents it has at work.

    `interrupt` drops the call in progress, so what its children ended with would
    be lost: each of them ends with a notice too.
    """
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation

    pause, interrupt = LocalConversation.pause, LocalConversation.interrupt

    @functools.wraps(pause)
    def stopping_pause(self):
        _stop_children(self, tell=False)
        return pause(self)

    @functools.wraps(interrupt)
    def stopping_interrupt(self):
        _stop_children(self, tell=True)
        return interrupt(self)

    LocalConversation.pause = stopping_pause
    LocalConversation.interrupt = stopping_interrupt


def _without_delegation(tools: list) -> list:
    """These tools without the ones that start an agent, which are closed."""
    kept = []
    for tool in tools:
        if tool.name not in DELEGATION_TOOLS:
            kept.append(tool)
            continue
        close = getattr(tool.executor, "close", None)
        if close is not None:
            close()
    return kept


def _is_child(state) -> bool:
    return gate_ejecucion.contexto_de_un_hijo(callers.believed_tags(state))


def _wrap_final_tools() -> None:
    """Take from a child the delegation tools its other tools brought with them.

    A factory of its own name may return one called `task`, so the names of a
    declaration are not enough: this looks at what they were resolved to, before
    the system prompt lists it.
    """
    from openhands.sdk.agent.base import AgentBase
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation

    initialize = AgentBase._initialize
    runtime_tools = LocalConversation._runtime_mcp_tools_for_agent

    @functools.wraps(initialize)
    def _initialize(self, state):
        first = not self._initialized
        initialize(self, state)
        if first and _is_child(state):
            kept = _without_delegation(list(self._tools.values()))
            self._tools = {tool.name: tool for tool in kept}

    @functools.wraps(runtime_tools)
    def _runtime_mcp_tools_for_agent(self):
        tools = runtime_tools(self)
        if not _is_child(self._state):
            return tools
        # Left out and not closed: the tools of an MCP server share one client.
        return [tool for tool in tools if tool.name not in DELEGATION_TOOLS]

    AgentBase._initialize = _initialize
    LocalConversation._runtime_mcp_tools_for_agent = _runtime_mcp_tools_for_agent


def _wrap_task_tool() -> None:
    from openhands.sdk import subagent as vendor_package
    from openhands.sdk.subagent import registry as vendor_registry
    from openhands.sdk.tool import register_tool
    from openhands.sdk.tool import registry as tool_registry
    from openhands.tools.task import definition as task_tool

    for module in (vendor_registry, vendor_package, task_tool):
        module.get_factory_info = factory_info
        module.get_registered_agent_definitions = registered_definitions

    create = task_tool.TaskToolSet.__dict__["create"].__func__

    def create_for(cls, conv_state, *args, **kwargs):
        cwd = str(conv_state.workspace.working_dir)
        with catalog_of(cwd):
            tools = create(cls, conv_state, *args, **kwargs)
        for tool in tools:
            setattr(tool.executor, _TOOL_CWD, cwd)
        return tools

    task_tool.TaskToolSet.create = classmethod(create_for)
    # The vendor's tool registry keeps the `create` it was given: registering
    # the set again is what makes conversations build the tool through this one.
    # The old entry goes first, so that this is not reported as a duplicate name.
    with tool_registry._LOCK:
        tool_registry._REG.pop(task_tool.TaskToolSet.name, None)
    register_tool(task_tool.TaskToolSet.name, task_tool.TaskToolSet)

    # The description is written again each time it is sent to a model, so an
    # agent removed or hidden since the tool was created is not offered.
    def current(method):
        def wrapper(self, *args, **kwargs):
            cwd = getattr(self.executor, _TOOL_CWD, None)
            if cwd is None:
                return method(self, *args, **kwargs)
            with catalog_of(cwd):
                fresh = self.model_copy(update={"description": _task_description()})
            return method(fresh, *args, **kwargs)

        return wrapper

    for name in ("to_openai_tool", "to_responses_tool"):
        setattr(task_tool.TaskTool, name, current(getattr(task_tool.TaskTool, name)))


def _own_v1(destination) -> str:
    """The `/v1` the agents of a server with this destination call, or ''."""
    if destination is None or destination == DIRECT:
        return ""
    port, _ = destination
    return f"http://{LOOPBACK}:{port}/v1"


def _caller_of(conversation) -> callers.Caller | None:
    """Who calls the brain when this conversation takes a step.

    None on a server without a port, where nobody has to be told. Without an agent
    that may run it the step stops here: the call would be nobody's.
    """
    child = callers.child_caller(getattr(conversation, "state", None))
    if child is not None:
        return child
    try:
        defn = gate_ejecucion.primary_in_force(_working_dir(conversation))
    except (mag_api.MagApiError, ManagedConfigError, KeyError, ValueError) as exc:
        raise request_overlay.OverlayRefused(
            f"this conversation has no agent to call its brain as: {exc}"
        ) from None
    base_url = _own_v1(getattr(conversation, _BOUND, None))
    if not base_url:
        return None
    overlay = RequestOverlay() if defn is None else defn.request
    request_overlay.remember(overlay)
    return callers.Caller(agent="", base_url=base_url, overlay=overlay)


def _wrap_calls() -> None:
    """Each call an agent makes to our own `/v1` says whose it is.

    The step knows the conversation and the transport knows the call, so the first
    leaves who is acting and the second takes a ticket for as long as it lasts.
    """
    from openhands.sdk.agent import Agent
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation
    from openhands.sdk.llm import LLM

    ask = LocalConversation.ask_agent
    step, astep = Agent.step, Agent.astep
    call, acall = LLM._transport_call, LLM._atransport_call

    @functools.wraps(step)
    def acting_step(self, conversation, *args, **kwargs):
        with callers.acting(_caller_of(conversation)):
            return step(self, conversation, *args, **kwargs)

    @functools.wraps(astep)
    async def acting_astep(self, conversation, *args, **kwargs):
        with callers.acting(_caller_of(conversation)):
            return await astep(self, conversation, *args, **kwargs)

    # A side question calls the brain outside any step.
    @functools.wraps(ask)
    def acting_ask(self, *args, **kwargs):
        with callers.acting(_caller_of(self)):
            return ask(self, *args, **kwargs)

    LocalConversation.ask_agent = acting_ask

    @functools.wraps(call)
    def _transport_call(self, **kwargs):
        with callers.ticket(self.base_url) as value:
            if value is not None:
                headers = callers.with_ticket(kwargs.get("extra_headers"), value)
                kwargs["extra_headers"] = headers
            return call(self, **kwargs)

    @functools.wraps(acall)
    async def _atransport_call(self, **kwargs):
        with callers.ticket(self.base_url) as value:
            if value is not None:
                headers = callers.with_ticket(kwargs.get("extra_headers"), value)
                kwargs["extra_headers"] = headers
            return await acall(self, **kwargs)

    Agent.step, Agent.astep = acting_step, acting_astep
    LLM._transport_call = _transport_call
    LLM._atransport_call = _atransport_call


#: The directory the listing in progress was asked for.
_LISTED_CWD: ContextVar[str | None] = ContextVar("mag_listed_cwd", default=None)


def _wrap_listing() -> None:
    """`POST /api/sub-agents` lists the agents that run, and no other.

    The route asks for the declared ones and then for the built-in ones, in one
    call; the project it names is needed for both, because it may override either.
    """
    from openhands.agent_server import sub_agents_router as route

    def discover_agents(project_dir=None, include_project=True, include_user=True):
        cwd = str(project_dir) if project_dir and include_project else None
        _LISTED_CWD.set(cwd)
        with catalog_of(cwd):
            declared = [d for d in registered_definitions() if not is_builtin(d.name)]
        if include_user:
            return declared
        with catalog_of(None):
            of_the_state = {d.name for d in registered_definitions()}
        return [d for d in declared if d.name not in of_the_state]

    def discover_builtin_agents(**_):
        with catalog_of(_LISTED_CWD.get()):
            shipped = [d for d in registered_definitions() if is_builtin(d.name)]
        return [d.model_copy(update={"level": "builtin"}) for d in shipped]

    route.discover_agents = discover_agents
    route.discover_builtin_agents = discover_builtin_agents


def _wrap_service() -> None:
    from openhands.agent_server.conversation_service import ConversationService

    # `importlib` here: the type check, without the vendor, does not resolve it.
    EventService = importlib.import_module(
        "openhands.agent_server.event_service"
    ).EventService

    start = ConversationService._start_event_service
    evictable = EventService.is_idle_evictable

    @functools.wraps(evictable)
    def is_idle_evictable(self):
        # Only the parent's own run is counted, and closing it stops its children.
        managers = _managers_of(getattr(self, "_conversation", None))
        if any(getattr(manager, "busy", bool)() for manager in managers):
            return False
        return evictable(self)

    EventService.is_idle_evictable = is_idle_evictable

    async def _start_event_service(self, stored, **kwargs):
        event_service = await start(self, stored, **kwargs)
        _bind(event_service, getattr(self, _BOUND, None))
        return event_service

    ConversationService._start_event_service = _start_event_service


def _register_state_layer() -> None:
    try:
        declared = mag_api.listar_subagentes()
    except (mag_api.MagApiError, ManagedConfigError) as exc:
        _LOG.warning("no subagent is registered: agents.toml does not load: %s", exc)
        return
    for defn in declared.values():
        ensure_registered(defn)


def instalar(app, destination: tuple[int, str] | str) -> None:
    """Mount the adapter for a server whose children go to `destination`.

    The seams are wrapped once per process; the destination stays with this
    application. Only what the state layer declares is registered here: a
    project's agents are registered when a conversation of that project calls.
    """
    from openhands.tools.task import manager as vendor_manager

    app.state.subagent_destination = destination
    if _own_v1(destination):
        request_overlay.own_v1(_own_v1(destination))
    if not getattr(vendor_manager.TaskManager, _MARK, False):
        _wrap_manager()
        _wrap_task_tool()
        _wrap_final_tools()
        _wrap_stop()
        background_events.install()
        request_overlay.install()
        _wrap_calls()
        _wrap_listing()
        _wrap_service()
        setattr(vendor_manager.TaskManager, _MARK, True)
    _register_state_layer()


def con_subagentes(lifespan):
    """The server's lifespan, binding its conversation service when it is born."""

    @contextlib.asynccontextmanager
    async def cycle(app):
        async with lifespan(app):
            destination = getattr(app.state, "subagent_destination", None)
            service = getattr(app.state, "conversation_service", None)
            if destination is not None and service is not None:
                bind_service(service, destination)
            yield

    return cycle
