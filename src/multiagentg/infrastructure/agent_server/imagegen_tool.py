"""The agent's image generation tool: `image_gen`, registered like every other tool (B-29).

Layer: infrastructure (it lives with the mount of the vendored server). Like
`webfetch_tool` and `pregunta_tool`, this module imports the SDK at its top, so
it is only entered from the vendor branch of `create_app`, which is the one
place that installs it; nothing else imports it. Everything the tool DOES lives
in `imagegen_body` (which loads and is tested without the vendor) and in
`infrastructure/web/imagegen.py`: this module is the name, the schema and the
registry entry, and nothing else.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`, the
one mechanism the vendored tools use (`register_tool(GlobTool.name, GlobTool)`):
a `ToolDefinition` subclass whose `create` builds the executor. There is no
second registry and no second resolver: an agent that names `image_gen` finds
it because `resolve_tool` looks in that one, and `herramientas_registradas()`
—the list the tolerance of unregistered tools warns with— already shows it.

**How it is gated.** Two halves, both the existing ones. The action is decided,
asked or denied by the execution gate the product installs on
`Agent._requires_user_confirmation` (`gate_ejecucion`), like the action of every
other tool: the surface writes a file and it is not a read, so the `plan` mode
denies it, `preguntar` asks for it and `bypass` lets it through —and the
`pre_tool` hook in `deny` denies it like any other. The DENY half that needs a
name —a rule of `permisos.toml`, a protected path (P-075)— is applied by
`imagegen_body.autorizar_generacion` over the tool's own name and the save path,
with the same decision function and the same context the routes read. What the
mode would ask for is NOT asked a second time from here: an agent action is
asked once, by the vendor's own confirmation flow, and a tool that opened its
own confirmation would ask twice and leave a second answer nobody gives.

**What it writes.** The file the prompt declares: the image goes to the save
path with its parent directory created, and the answer names the path that
received it. With `background` the work goes to a thread, the answer comes back
with a job key and the state "running", and the same tool called with that key
returns the finished generation.

**Why it is experimental.** The flag is off by default and `install` returns
without registering when it is: with no flag, the name is not in the registry,
the tolerance warns about it if a saved conversation asks for it, and the agent
never gets the tool. No half-enabled functionality rides on the default.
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

from multiagentg.infrastructure.agent_server import imagegen_body
from multiagentg.infrastructure.web.imagegen import TOOL_NAME as NAME

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

_DESCRIPTION = """Generate an image from a prompt, optionally editing images you already have, and write it to a file.

Use it when you need an image FILE on disk: `prompt` says what the image is, `output_path` is the file it is written to, and `reference_images` are the images the generation EDITS —pass their paths when you are changing an existing image instead of creating one from scratch.

The generation is slow. With `background: true` it goes to a thread, the answer comes back with a job key and the state "running", and calling this tool again with that key in `job_id` returns the finished generation with its file, its price and whether it reached the accounting.

The surface is experimental and off by default: with it off the answer says which knob to turn on. The key of the provider never travels in the arguments, in the answer or in any file: it is read from the environment of the server. What the permission rules deny is denied before anything is asked of the provider, and a refused generation writes nothing and costs nothing.
"""


class ImagegenAction(Action):
    """The arguments of the call: the prompt, where the image goes and what it edits."""

    prompt: str = Field(description="What the image is, in one or two sentences.")
    output_path: str = Field(
        description=(
            "The file the image is written to, absolute or relative to the "
            "conversation's working directory."
        ),
    )
    reference_images: list[str] = Field(
        default_factory=list,
        description=(
            "Paths of the images this generation EDITS, when it is not one "
            "from scratch. At most as many as the policy allows."
        ),
    )
    background: bool = Field(
        default=False,
        description=(
            "True to let the generation continue in the background: the "
            "answer comes back with a job key instead of waiting for it."
        ),
    )
    job_id: str = Field(
        default="",
        description=(
            "The key of a background generation, to collect its result. With "
            "it the call is that collection and the other fields are ignored."
        ),
    )


class ImagegenObservation(Observation):
    """The file that received the image, or why there is none."""


def _cwd_de(conversation: "LocalConversation | None") -> str | None:
    """The working directory of the conversation, if the state says it.

    It is the same reading the media caps make of a conversation: the project a
    generation belongs to is where the conversation is, so a relative save path
    and the project's `.mag/` layer are decided from there.
    """
    estado = getattr(conversation, "state", None)
    espacio = getattr(estado, "workspace", None)
    ruta = getattr(espacio, "working_dir", "")
    return str(ruta) if ruta else None


class ImagegenExecutor(ToolExecutor[ImagegenAction, ImagegenObservation]):
    """The executor: the body of the tool, and its refusal as an observation.

    A refused surface, a denied rule, a malformed prompt or an unknown provider
    is an observation with `is_error`, not an exception: the agent reads the
    reason and keeps going, which is what the rest of the tools do. Nothing
    here decides: `imagegen_body` holds every decision of a generation.
    """

    def __call__(
        self,
        action: ImagegenAction,
        conversation: "LocalConversation | None" = None,
    ) -> ImagegenObservation:
        respuesta = imagegen_body.generar(
            action.prompt,
            action.reference_images,
            action.output_path,
            fondo=action.background,
            trabajo=action.job_id,
            cwd=_cwd_de(conversation),
            conversacion=conversation,
        )
        return ImagegenObservation.from_text(
            text=respuesta.texto, is_error=respuesta.error
        )


class ImagegenTool(ToolDefinition[ImagegenAction, ImagegenObservation]):
    """The tool: one name, one executor, and it writes a file."""

    # The name is written, not derived from the class name: the vendor builds it
    # from the class (`ImagegenTool` -> `imagegen_tool`) and the registry key
    # would stop being the name the model calls.
    name: ClassVar[str] = NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor. It takes no parameters: it has nothing to
        configure —the prompt, the path and the policy come in every call— and
        a profile that passes one is a profile that does not know this tool."""
        if params:
            raise ValueError("image_gen does not accept parameters")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=ImagegenAction,
                observation_type=ImagegenObservation,
                annotations=ToolAnnotations(
                    title=NAME,
                    # It writes the image to the declared file: it is not a read.
                    readOnlyHint=False,
                    # It can overwrite the file its save path names.
                    destructiveHint=True,
                    # The same prompt is a different image: not a repeated effect.
                    idempotentHint=False,
                    # With no approved provider it would talk to a third party.
                    openWorldHint=True,
                ),
                executor=ImagegenExecutor(),
            )
        ]


def install() -> bool:
    """Register the tool in the vendor's registry (idempotent), if the flag is on.

    The experimental flag is read FIRST and it is the off switch: with
    `image_gen.enabled` false —its default— nothing is registered, the name is
    not in the registry, and an agent that asks for it gets the tolerance's
    warning instead of a tool. Registering the same name twice only earns a
    duplicate warning from the registry, so it is checked first.

    It answers whether the tool ended up registered, so the mount can say so in
    the log without asking the vendor.
    """
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if not imagegen_body.politica_de_generacion().enabled:
        return False
    if NAME in list_registered_tools():
        return True
    register_tool(NAME, ImagegenTool)
    return True
