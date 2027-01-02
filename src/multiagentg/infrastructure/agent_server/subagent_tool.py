"""The agent's `subagent` tool, over the vendored task manager.

Layer: infrastructure (it lives with the mount of the vendored server). It imports
the SDK at its top, so it is only entered from the vendor branch of `create_app`.
The rounds —who runs, who waits, who is told, what closing means— are
`subagent_body`'s. Here are the schema, the registry entry and the `Children` the
rounds work on: the conversations the vendored `TaskManager` creates, built by the
bridge of `subagentes` from the declaration in force, each with its own brain, tools
and permissions and none of the parent's history.

The gate decides the call as `("subagent", <agent id>)` before it gets here, and the
half that denies is decided again before any child exists.
"""

import shutil
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from openhands.sdk.conversation.response_utils import get_agent_final_response
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event import MessageEvent
from openhands.sdk.tool import (
    Action,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    ToolExecutor,
)
from openhands.tools.task.manager import Task, TaskManager
from pydantic import Field, field_validator

from multiagentg.infrastructure.agent_server import (
    background_events,
    callers,
    subagentes,
)
from multiagentg.infrastructure.agent_server.subagent_body import (
    ERROR,
    TOOL_NAME,
    Answer,
    SubagentRounds,
    check_session_id,
)

#: Seconds a subagent round waits for its executor to close.
_TIMEOUT_CIERRE_S = 10.0

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

_DESCRIPTION = """Start a subagent on a task, or continue one you started.

By default it works in the background: you are answered at once with its sessionID and `running`, and when it ends a message with the same sessionID brings you its result or its error. Go on with something else meanwhile, and do not ask it whether it has finished. Use `background: false` when you can do nothing until you have the answer: the call then waits and answers with it.

A new subagent knows nothing of this conversation, so its `prompt` has to say all it needs. To continue one, pass its `sessionID` and the same `agent`: it remembers what it did. If it is still running, the prompt joins what it is doing.

It works with its own model, tools and permissions, and it cannot start other subagents. What it would have to confirm is asked to the user, and it waits for the answer; while it waits you cannot send it another prompt.

The agents you can name:
{agents}
"""


class SubagentAction(Action):
    """The arguments of the call."""

    agent: str = Field(description="The name of the agent, one of those listed.")
    description: str = Field(description="What the task is, in three to five words.")
    prompt: str = Field(description="What the subagent has to do.")
    sessionID: str | None = Field(
        default=None,
        description=(
            "The sessionID of a subagent of yours, to continue it. Leave it out to "
            "start a new one."
        ),
    )
    background: bool = Field(
        default=True,
        description="False to wait for the result instead of being told later.",
    )

    @field_validator("sessionID")
    @classmethod
    def _canonical(cls, value: str | None) -> str | None:
        return None if value is None else check_session_id(value)


class SubagentObservation(Observation):
    """What a call answers with: a round that runs, or how it ended."""

    sessionID: str
    agent: str
    state: str
    result: str | None = None
    error: str | None = None


def _observed(answer: Answer) -> SubagentObservation:
    return SubagentObservation.from_text(
        text=answer.text(), is_error=answer.state == ERROR, **answer.payload()
    )


def _usage_of(task: Task) -> str:
    """The parent's cost entry of a child: by its conversation, which nothing else
    has. The `task` tool numbers its own entries from one, as this manager does."""
    return f"subagent:{task.conversation_id}"


class SubagentTaskManager(TaskManager):
    """The children of one conversation, as `subagent_body.Children`.

    A child is named by its task id. What the vendor does in one blocking call
    —create or resume, run, close— is taken apart here, with its own pieces.
    """

    def __init__(self) -> None:
        super().__init__()
        self.rounds = SubagentRounds(self, _TIMEOUT_CIERRE_S)
        self._attaching = threading.Lock()
        #: What the closed children spent that the parent has not been told yet.
        self._unpaid: dict[str, object] = {}

    def call(
        self, action: SubagentAction, conversation: "LocalConversation | None"
    ) -> Answer:
        if conversation is None:
            raise subagentes.SubagentRefused("a subagent needs a parent conversation")
        with self._attaching:
            self._ensure_parent(conversation)
        if self.parent_conversation is not conversation:
            raise subagentes.SubagentRefused(
                "these subagents belong to another conversation"
            )
        subagentes.check_parent_rules(conversation, action.agent)
        with subagentes.context_of(conversation):
            return self.rounds.call(
                action.agent,
                action.description,
                action.prompt,
                action.sessionID,
                action.background,
            )

    def close(self) -> None:
        self.rounds.close()

    def busy(self) -> bool:
        return self.rounds.busy()

    def stop_children(self, tell: bool) -> None:
        self.rounds.stop(tell)

    # --- The conversations of the children --------------------------------------

    def create(self, agent: str, description: str) -> tuple[str, str]:
        task = self._create_task(subagent_type=agent, description=description)
        return task.id, str(task.conversation_id)

    def check(self, handle: str, agent: str) -> None:
        task = self._tasks[handle]
        if task.conversation is not None:
            tags = task.conversation.state.tags
        else:
            tags = subagentes.persisted_tags(self, task.conversation_id)
        subagentes.check_identity(tags, self.parent_conversation, agent)

    def reopen(self, handle: str, agent: str) -> None:
        """The same conversation again, with the declaration in force now.

        Not the vendor's `_resume_task`: it opens the conversation without the
        limits of a run, so a child that is continued would lose its parent's.
        """
        factory = subagentes.factory_for(agent)
        parent = self.parent_conversation
        conversation = self._get_conversation(
            description=None,
            max_iteration_per_run=parent.max_iteration_per_run,
            max_budget_per_run=parent.max_budget_per_run,
            task_id=handle,
            subagent_type=agent,
            worker_agent=self._get_sub_agent_from_factory(factory),
            conversation_id=self._tasks[handle].conversation_id,
            hook_config=factory.definition.hooks,
        )
        self._set_confirmation_policy(
            conversation, factory.definition.get_confirmation_policy()
        )
        with self._tasks_lock:
            self._tasks[handle] = self._tasks[handle].model_copy(
                update={"conversation": conversation}
            )

    def _get_conversation(self, *args, **kwargs):
        kwargs["max_budget_per_run"] = self._allowance(
            kwargs["task_id"], kwargs.get("max_budget_per_run")
        )
        return super()._get_conversation(*args, **kwargs)

    def _allowance(self, handle: str, limit: float | None) -> float | None:
        """What this child may spend in all: its limit, within what the parent has.

        The parent's limit is for everything it starts, so what it and its other
        children have spent is taken off, children at work included. A child counts
        its own spending from its first round, which is why it is not taken off.
        """
        parent = self.parent_conversation
        if parent.max_budget_per_run is None:
            return limit
        spent = {
            usage: metrics.accumulated_cost
            for usage, metrics in parent.conversation_stats.usage_to_metrics.items()
        }
        for task in list(self._tasks.values()):
            metrics = self._metrics_of(task)
            if metrics is not None:
                spent[_usage_of(task)] = metrics.accumulated_cost
        child = self._tasks.get(handle)
        own = 0.0 if child is None else spent.pop(_usage_of(child), 0.0)
        left = parent.max_budget_per_run - sum(spent.values())
        if left <= own:
            raise subagentes.SubagentRefused(
                "the budget of this conversation is spent: no subagent is started"
            )
        return left if limit is None else min(limit, left)

    def _metrics_of(self, task: Task):
        if task.conversation is not None:
            return task.conversation.conversation_stats.get_combined_metrics()
        return self._unpaid.get(task.id)

    def _open(self, handle: str) -> "LocalConversation":
        conversation = self._tasks[handle].conversation
        if conversation is None:
            raise RuntimeError(f"subagent {handle} has no conversation open")
        return conversation

    def send(self, handle: str, prompt: str) -> None:
        visualizer = getattr(self.parent_conversation, "_visualizer", None)
        conversation = self._open(handle)
        if callers.is_asking(conversation.state):
            # The child holds its state while it waits: sending would hold the
            # parent's call until the user answers.
            raise subagentes.SubagentRefused(
                "it is waiting for the user to confirm an action: send this once "
                "that is answered"
            )
        conversation.send_message(prompt, sender=getattr(visualizer, "_name", None))

    def run(self, handle: str) -> None:
        self._run_until_finished(handle, self._open(handle))

    def unanswered(self, handle: str) -> bool:
        conversation = self._open(handle)
        if conversation._budget_exceeded_detail() is not None:
            return False
        for event in reversed(conversation.state.events):
            if event.source == "agent":
                return False
            if event.source == "user" and isinstance(event, MessageEvent):
                return True
        return False

    def outcome(self, handle: str) -> tuple[bool, str]:
        conversation = self._open(handle)
        status = conversation.state.execution_status
        if status == ConversationExecutionStatus.FINISHED:
            return True, get_agent_final_response(conversation.state.events)
        return False, self._run_stop_detail(conversation, status)

    def release(self, handle: str) -> None:
        task = self._tasks[handle]
        if task.conversation is None:
            return
        self._unpaid[handle] = self._metrics_of(task)
        self._evict_task(task)

    def cancel(self, handle: str) -> None:
        subagentes.cancel_run(self._tasks[handle].conversation)

    def pause(self, handle: str) -> None:
        conversation = self._tasks[handle].conversation
        if conversation is not None:
            conversation.interrupt()

    def charge(self, handle: str) -> None:
        metrics = self._unpaid.pop(handle, None)
        if metrics is not None:
            stats = self.parent_conversation.conversation_stats
            stats.usage_to_metrics[_usage_of(self._tasks[handle])] = metrics

    def report(self, handle: str, text: str) -> None:
        parent = self.parent_conversation
        folder = parent.state.persistence_dir
        if folder and not (Path(folder) / "base_state.json").is_file():
            # The conversation was deleted while this child could not be stopped,
            # and what the child saved as it ended has made its folder again.
            shutil.rmtree(folder, ignore_errors=True)
            return
        with parent.state:
            self.charge(handle)
            background_events.emit(parent, text)

    def dispose(self) -> None:
        super().close()


class SubagentExecutor(ToolExecutor[SubagentAction, SubagentObservation]):
    """The executor: a call that starts nothing is an error the agent reads."""

    def __init__(self, manager: SubagentTaskManager, cwd: str) -> None:
        self._manager = manager
        #: The directory whose agents the tool offers.
        self.catalog_cwd = cwd

    def __call__(
        self,
        action: SubagentAction,
        conversation: "LocalConversation | None" = None,
    ) -> SubagentObservation:
        try:
            return _observed(self._manager.call(action, conversation))
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            return _observed(
                Answer(action.sessionID or "", action.agent, ERROR, error=reason)
            )

    def close(self) -> None:
        self._manager.close()


class SubagentTool(ToolDefinition[SubagentAction, SubagentObservation]):
    """The tool. Its catalog is written again each time a model is sent it."""

    # Written, not derived from the class name, like every tool of the product.
    name: ClassVar[str] = TOOL_NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState",
        **params,
    ) -> Sequence["Self"]:
        if params:
            raise ValueError("subagent does not accept parameters")
        cwd = str(conv_state.workspace.working_dir)
        return [
            cls(
                description=_described(cwd),
                action_type=SubagentAction,
                observation_type=SubagentObservation,
                annotations=ToolAnnotations(
                    title=TOOL_NAME,
                    readOnlyHint=False,
                    destructiveHint=True,
                    idempotentHint=False,
                    openWorldHint=True,
                ),
                executor=SubagentExecutor(SubagentTaskManager(), cwd),
            )
        ]

    def _current(self) -> "Self":
        """The tool with the agents that may be called now, not when it was made."""
        cwd = getattr(self.executor, "catalog_cwd", None)
        if cwd is None:
            return self
        return self.model_copy(update={"description": _described(cwd)})

    def to_openai_tool(self, *args, **kwargs):
        return super(SubagentTool, self._current()).to_openai_tool(*args, **kwargs)

    def to_responses_tool(self, *args, **kwargs):
        return super(SubagentTool, self._current()).to_responses_tool(*args, **kwargs)


def _described(cwd: str) -> str:
    with subagentes.catalog_of(cwd):
        return _DESCRIPTION.format(agents=subagentes.factory_info())


def install() -> None:
    """Register the tool in the vendor's registry, once."""
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if TOOL_NAME not in list_registered_tools():
        register_tool(TOOL_NAME, SubagentTool)
