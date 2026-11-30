"""The agent's Code Mode tool: `execute`, registered like every other tool (B-24).

Layer: infrastructure (it lives with the mount of the vendored server). Like
`imagegen_tool` (B-29) and `webfetch_tool` (P-117), this module imports the SDK
at its top, so it is only entered from the vendor branch of `create_app`, which
is the one place that installs it; nothing else imports it. Everything the tool
DOES lives in `codemode_body` (which loads and is tested without the vendor):
this module is the name, the schema and the registry entry, and nothing else.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`, the
one mechanism the vendored tools use (`register_tool(GlobTool.name, GlobTool)`):
a `ToolDefinition` subclass whose `create` builds the executor. There is no
second registry and no second resolver: an agent that names `execute` finds it
because `resolve_tool` looks in that one, and `herramientas_registradas()` —the
list the tolerance of unregistered tools warns with— already shows it.

**How it is gated.** Two halves, both the existing ones. The action is decided,
asked or denied by the execution gate the product installs on
`Agent._requires_user_confirmation` (`gate_ejecucion`), like the action of every
other tool: the tool runs code and declares itself neither read-only nor
idempotent, so `plan` denies it, `preguntar` asks for it and `bypass` lets it
through. The DENY half that needs a name —a rule of `permisos.toml`, a protected
path (P-075)— is applied by `codemode_body.autorizar` over the identity this
tool has with the gate, `("execute", "*")`, so a rule `execute * deny` removes
Code Mode from a profile the same way the reference product documents it. What
the mode would ask for is NOT asked a second time from here: an agent action is
asked once, by the vendor's own confirmation flow, and a tool that opened its
own confirmation would ask twice and leave a second answer nobody gives.

**What it runs.** The JavaScript the model writes, in a runtime with no
filesystem, no module import and no timer, with the catalog of the agent's own
tools and the product's `fetch` on the other end of a line protocol. Every call
the script makes is decided by the same gate the agent's actions go through,
before it runs; a refusal is an error the script can read. One executed script
is one line in the ONE accounting, with the price the policy declares or with
none. The whole decision lives in `codemode_body`; nothing here decides.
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

from multiagentg.infrastructure.agent_server import codemode_body

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

_DESCRIPTION = """Run JavaScript in Code Mode, and call the agent's own tools from inside it.

Use it to call and combine tools of the catalog in one step —parallel reads, a
search whose result decides the next call, results filtered before they reach
you— instead of spending a turn per intermediate value.

The runtime has no filesystem, no module import and no timers: there is no
`require`, no `import`, no `process` and no `setTimeout`. What the script can
reach is in its scope: `tools` (one async function per tool the agent has,
`await tools.glob({pattern: "**/*.py"})`), `session` (`rename` and `move`) and
`fetch` (a URL, answered with the page as text, subject to the same destination
rules and caps as the web tool of the agent). `console.log` goes to stderr and
comes back in the answer.

Every call the script makes is decided by the execution gate, exactly like the
tool you would call directly: what is denied is an error the script can catch,
and what would need a confirmation is refused here because a running action
cannot open one. One executed script is counted in the product's accounting.

Return the result with `return`: the answer carries what the script returned,
what it wrote to the console, and whether the run was counted.
"""


class CodeModeAction(Action):
    """The arguments of the call: the script, and nothing else."""

    code: str = Field(
        description=(
            "The JavaScript to run, as one async expression or block. Use "
            "`return` to hand a value back to the caller."
        ),
    )


class CodeModeObservation(Observation):
    """What the script returned, or why there was no run."""


def _cwd_de(conversation: "LocalConversation | None") -> str | None:
    """The working directory of the conversation, if the state says it.

    It is the same reading the media caps and the gate make of a conversation:
    the project a run belongs to is where the conversation is, so the project's
    `.mag/` layer and the boundary of the permissions are decided from there.
    """
    estado = getattr(conversation, "state", None)
    espacio = getattr(estado, "workspace", None)
    ruta = getattr(espacio, "working_dir", "")
    return str(ruta) if ruta else None


class CodeModeExecutor(ToolExecutor[CodeModeAction, CodeModeObservation]):
    """The executor: the body of the tool, and its refusal as an observation.

    A refused surface, a denied rule, a script over the cap or a machine with no
    JavaScript runtime is an observation with `is_error`, not an exception: the
    agent reads the reason and keeps going, which is what the rest of the tools
    do. Nothing here decides: `codemode_body` holds every decision of a run.
    """

    def __call__(
        self,
        action: CodeModeAction,
        conversation: "LocalConversation | None" = None,
    ) -> CodeModeObservation:
        respuesta = codemode_body.ejecutar(
            action.code,
            cwd=_cwd_de(conversation),
            conversacion=conversation,
        )
        return CodeModeObservation.from_text(
            text=respuesta.texto, is_error=respuesta.error
        )


class CodeModeTool(ToolDefinition[CodeModeAction, CodeModeObservation]):
    """The tool: one name, one executor, and it runs code."""

    # The name is written, not derived from the class name: the vendor builds it
    # from the class (`CodeModeTool` -> `code_mode_tool`) and the registry key
    # would stop being the name the model calls.
    name: ClassVar[str] = codemode_body.TOOL_NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor. It takes no parameters: it has nothing to
        configure —the script comes in every call and the caps live in the
        policy— and a profile that passes one is a profile that does not know
        this tool."""
        if params:
            raise ValueError("execute does not accept parameters")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=CodeModeAction,
                observation_type=CodeModeObservation,
                annotations=ToolAnnotations(
                    title=codemode_body.TOOL_NAME,
                    # It runs code that can write, move or delete through the
                    # catalog: it is not a read.
                    readOnlyHint=False,
                    # A script can call `apply_patch` or the editor.
                    destructiveHint=True,
                    # The same script is a different run: not a repeated effect.
                    idempotentHint=False,
                    # `fetch` and the catalog reach out of the machine.
                    openWorldHint=True,
                ),
                executor=CodeModeExecutor(),
            )
        ]


def install() -> None:
    """Register the tool in the vendor's registry (idempotent).

    `create_app` calls it with the vendor already imported. Registering the
    same name twice only earns a duplicate warning from the registry, so it is
    checked first.
    """
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if codemode_body.TOOL_NAME in list_registered_tools():
        return
    register_tool(codemode_body.TOOL_NAME, CodeModeTool)
