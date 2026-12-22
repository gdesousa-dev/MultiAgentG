"""The agent's web search tool: `websearch`, registered like every other tool (B-41).

Layer: infrastructure (it lives with the mount of the vendored server). Like
`webfetch_tool` and `imagegen_tool`, this module imports the SDK at its top, so
it is only entered from the vendor branch of `create_app`, which is the one
place that installs it; nothing else imports it. Everything the tool DOES lives
in `websearch_body` (which loads and is tested without the vendor) and in
`infrastructure/web/search.py`: this module is the name, the schema and the
registry entry, and nothing else.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`, the
one mechanism the vendored tools use (`register_tool(GlobTool.name, GlobTool)`):
a `ToolDefinition` subclass whose `create` builds the executor. There is no
second registry and no second resolver: an agent that names `websearch` finds
it because `resolve_tool` looks in that one, and `herramientas_registradas()`
—the list the tolerance of unregistered tools warns with— already shows it.

**How it is gated.** Two halves, both the existing ones. The action is decided,
asked or denied by the execution gate the product installs on
`Agent._requires_user_confirmation` (`gate_ejecucion`), like the action of every
other tool: the search is not a read, so the `plan` mode denies it, `preguntar`
asks for it and `bypass` lets it through. The DENY half that needs a name —a
rule of `permisos.toml` over `websearch.use`, the identity the route already
publishes— is applied by `websearch_body.buscar` with the same decision
function and the same context the route reads. What the mode would ask for is
NOT asked a second time from here: an agent action is asked once, by the
vendor's own confirmation flow, and a tool that opened its own would ask twice.

**The policy is the registration switch.** At startup the `[websearch]`
section is read: enabled registers the tool, disabled leaves the name out of
the registry, and the existing tolerance warns only if a saved profile or
conversation still names it. The policy is read again on every call, so a
search disabled after startup answers with its reason instead of running.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, ClassVar

from openhands.sdk.tool import (
    Action,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    ToolExecutor,
)
from pydantic import Field

from multiagentg.infrastructure.agent_server import websearch_body
from multiagentg.infrastructure.agent_server.websearch_body import TOOL_NAME

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

_DESCRIPTION = """Search the web and get the results back.

Use it when you need current information from the web: `query` says what you are looking for, and the answer comes back with the results, the provider that answered, its price when the policy declares one, and whether the query reached the accounting.

The search follows the product's own policy: it can be turned off, its provider is a closed list, its rate is the shared one of the application, and an address the product does not go out to is refused. What the permission rules deny is denied before anything is asked of the provider. The key of the provider never travels in the arguments, the answer or any file: it is read from the environment of the server.
"""


class WebsearchAction(Action):
    """The arguments of the call: the query, and nothing else."""

    query: str = Field(description="What to search the web for.")


class WebsearchObservation(Observation):
    """The results of the query, or why there are none."""


def _cwd_de(conversation: "LocalConversation | None") -> str | None:
    """The working directory of the conversation, if the state says it.

    It is the same reading the media caps make of a conversation: the project a
    search belongs to is where the conversation is, so its `.mag/` layer and a
    relative protected path are decided from there.
    """
    estado = getattr(conversation, "state", None)
    espacio = getattr(estado, "workspace", None)
    ruta = getattr(espacio, "working_dir", "")
    return str(ruta) if ruta else None


class WebsearchExecutor(ToolExecutor[WebsearchAction, WebsearchObservation]):
    """The executor: the body of the tool, and its refusal as an observation.

    A disabled search, a denied rule, an unknown provider or a spent rate is an
    observation with `is_error`, not an exception: the agent reads the reason
    and keeps going, which is what the rest of the tools do. Nothing here
    decides: `websearch_body` holds every decision of a search.
    """

    def __call__(
        self,
        action: WebsearchAction,
        conversation: "LocalConversation | None" = None,
    ) -> WebsearchObservation:
        respuesta = websearch_body.buscar(action.query, cwd=_cwd_de(conversation))
        return WebsearchObservation.from_text(
            text=respuesta.texto, is_error=respuesta.error
        )


class WebsearchTool(ToolDefinition[WebsearchAction, WebsearchObservation]):
    """The tool: one name, one executor, one operand."""

    # The name is written, not derived from the class name: the vendor builds it
    # from the class (`WebsearchTool` -> `websearch_tool`) and the registry key
    # would stop being the name the model calls.
    name: ClassVar[str] = TOOL_NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor. It takes no parameters: it has nothing to
        configure —the query and the policy come in every call— and a profile
        that passes one is a profile that does not know this tool."""
        if params:
            raise ValueError("websearch does not accept parameters")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=WebsearchAction,
                observation_type=WebsearchObservation,
                annotations=ToolAnnotations(
                    title=TOOL_NAME,
                    # It goes out and may have an effect nothing here can undo:
                    # it is not a read.
                    readOnlyHint=False,
                    # It creates nothing and overwrites nothing.
                    destructiveHint=False,
                    # The same query is a new request, charged again.
                    idempotentHint=False,
                    # It talks to a third party.
                    openWorldHint=True,
                ),
                executor=WebsearchExecutor(),
            )
        ]


def install() -> bool:
    """Register the tool in the vendor's registry (idempotent), if the policy is on.

    The policy is read FIRST and it is the switch: with `websearch.enabled`
    false nothing is registered, the name is not in the registry, and an agent
    or a saved conversation that asks for it gets the tolerance's warning
    instead of a tool. Registering the same name twice only earns a duplicate
    warning from the registry, so it is checked first.

    It answers whether the tool ended up registered, so the mount can say so in
    the log without asking the vendor.
    """
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if not websearch_body.politica_de_busqueda().enabled:
        return False
    if TOOL_NAME in list_registered_tools():
        return True
    register_tool(TOOL_NAME, WebsearchTool)
    return True
