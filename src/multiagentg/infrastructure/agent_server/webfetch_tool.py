"""The agent's web tool: `webfetch`, registered like every other tool (P-117).

Layer: infrastructure (it lives with the mount of the vendored server). This
module imports the vendor at its top, so it is only entered from the vendor
branch of `create_app`, which is the one place that installs it; nothing else
imports it.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`, the
one mechanism the vendored tools use (`register_tool(GlobTool.name, GlobTool)`):
a `ToolDefinition` subclass whose `create` builds the executor. There is no
second registry and no second resolver: an agent that names `webfetch` finds it
because `resolve_tool` looks in that one, and `herramientas_registradas()` —the
list the tolerance of unregistered tools warns with— already shows it.

**How it is governed.** It is one more tool of the agent, so every action of it
goes through the execution gate that `gate_ejecucion` installs on
`Agent._requires_user_confirmation`, like the rest: no second permission
mechanism. Its name is the identity a rule of `permisos.toml` names it by —
`gate_ejecucion` pairs it with the URL, the same `(tool, input)` pair the MCP
identity uses— and it declares itself read-only (`readOnlyHint`), so it is not a
write in any mode. What it cannot reach is refused by the destination check
(`brain_health.destinos`), not here.

**What it sends.** Only the `Accept` header of `web.fetch`: no key of the
environment, no cookie, no `Authorization` of anyone. The tool reads a page; it
does not act as the user anywhere.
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

from multiagentg.infrastructure.agent_server import web_destinations
from multiagentg.infrastructure.web.fetch import TOOL_NAME as NAME
from multiagentg.infrastructure.web.fetch import FetchError, read

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

_DESCRIPTION = """Read a page from the web and get its text back.

Use it for a URL you already have —documentation, an article, an HTML answer of
an API— when you need what the page SAYS and not a search for it. It answers with
the page as markdown by default, as plain text (`format: "text"`) or with the raw
HTML (`format: "html"`).

It does not reach the services of the machine the agent runs on, nor link-local
addresses such as a cloud's metadata service. Redirects are not followed, the
answer is cut at 2 MiB and no credential of the user is sent. If the page cannot
be read, the answer says why.
"""


class WebbfetchAction(Action):
    """The arguments of the call: which page, and in what form."""

    url: str = Field(description="The address of the page, with http or https.")
    format: str = Field(
        default="markdown",
        description='The form of the answer: "markdown" (default), "text" or "html".',
    )


class WebbfetchObservation(Observation):
    """The text of the page, or why it could not be read."""


class WebbfetchExecutor(ToolExecutor[WebbfetchAction, WebbfetchObservation]):
    """The executor: `web.fetch.read`, and its failure as an observation.

    A refused destination, a page that does not answer or a scheme that is not
    http(s) is an observation with `is_error`, not an exception: the agent reads
    the reason and keeps going, which is what the rest of the tools do.
    """

    def __call__(
        self,
        action: WebbfetchAction,
        conversation: "LocalConversation | None" = None,
    ) -> WebbfetchObservation:
        try:
            page = read(
                action.url,
                format=action.format,
                allowed=web_destinations.of_the_user(),
            )
        except FetchError as exc:
            return WebbfetchObservation.from_text(text=str(exc), is_error=True)
        text = page.text
        if page.truncated:
            text += (
                "\n\n[truncated: the answer was cut at the size cap; ask for a "
                "specific part of the page if you need more]"
            )
        if not text.strip():
            text = f"(the page came back with no readable text: {page.url})"
        return WebbfetchObservation.from_text(text=text)


class WebbfetchTool(ToolDefinition[WebbfetchAction, WebbfetchObservation]):
    """The tool: one name, one executor, read-only."""

    # The name is written, not derived from the class name: the vendor builds it
    # from the class (`WebbfetchTool` -> `webbfetch`, with the double b) and the
    # registry key would stop being the name the model calls.
    name: ClassVar[str] = NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor. It takes no parameters: it has nothing to
        configure —the page comes in every call— and a profile that passes one is
        a profile that does not know this tool."""
        if params:
            raise ValueError("webfetch does not accept parameters")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=WebbfetchAction,
                observation_type=WebbfetchObservation,
                annotations=ToolAnnotations(
                    title=NAME,
                    # Reading a page changes nothing: it is not a write.
                    readOnlyHint=True,
                    destructiveHint=False,
                    idempotentHint=True,
                    openWorldHint=True,
                ),
                executor=WebbfetchExecutor(),
            )
        ]


def install() -> None:
    """Register the tool in the vendor's registry (idempotent).

    `create_app` calls it with the vendor already imported. Registering the same
    name twice only earns a duplicate warning from the registry, so it is
    checked first.
    """
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if NAME in list_registered_tools():
        return
    register_tool(NAME, WebbfetchTool)
