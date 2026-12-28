"""The agent's question tool: `pregunta`, registered like every other tool (P-123).

Layer: infrastructure (it lives with the mount of the vendored server). Like
`webfetch_tool`, this module imports the SDK at its top, so it is only entered
from the vendor branch of `create_app`, which is the one place that installs it;
nothing else imports it.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`, the
one mechanism the vendored tools use: a `ToolDefinition` subclass whose `create`
builds the executor. There is no second registry and no second resolver.

**How it travels.** Through the ONE tray of pending confirmations (P-044,
`gate_ejecucion.Confirmaciones`), not through a second channel: the question
gets the same unguessable single-use id, the same operation it is tied to
(`huella`), the same five-minute expiry and the same list the interface already
paints. Its origin is `pregunta`, and that is the only thing that tells it apart
from the rest.

**How it is answered.** With the chosen option, through the same
`POST /api/confirmaciones/<id>` the tray has always had: the body carries
`{"opcion": "..."}`, and an option that is not this question's answers nothing,
so the answer of another question cannot close this one. A question is never
approved without an option: an approval with no answer would be a silent bypass
of the choice the agent asked for. Denying it only takes it out of the tray, and
it expires on its own if nobody answers, in both cases without an automatic
answer: the tool returns an error observation and the agent decides what to do.

**How it is governed.** It is one more tool of the agent, so its action goes
through the same execution gate as the rest, where its identity is its own name
(`pregunta`, like `webfetch`'s): a rule of `permisos.toml` can deny it or allow
it by its question. Asking changes nothing in the workspace, so it declares
itself read-only.

**What it waits for.** The answer of the user. The executor blocks its worker
thread —the vendor runs each agent step in the thread pool, precisely so that
blocking tool I/O does not starve the event loop— until the option arrives, the
question is denied or the expiry it was given runs out. There is no timeout
beyond that expiry and no default answer: a question without an answer is an
error, never a yes.
"""

import time
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, ClassVar

from openhands.sdk.tool import (
    Action,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    ToolExecutor,
)
from pydantic import Field

from multiagentg.application.hooks import huella_de_operacion
from multiagentg.infrastructure.agent_server import callers, tool_set_mount
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CADUCIDAD_S,
    contexto_de_un_hijo,
)

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

    from multiagentg.infrastructure.agent_server.gate_ejecucion import Confirmaciones

#: The registry key and the name the model calls the tool by.
NAME = "pregunta"

#: A question, and every option, have a size cap: the tray shows both in a row
#: of the screen and neither is a place for a prompt.
MAX_PREGUNTA = 1000
MAX_OPCION = 200
#: Two options are the minimum (one is not a choice) and eight the maximum: a
#: screen with more buttons than that is a screen nobody reads.
MIN_OPCIONES = 2
MAX_OPCIONES = 8

#: How often the waiting executor looks at the tray again. The tray is in this
#: same process's memory, so this is about not spinning, not about polling a
#: remote service.
INTERVALO_S = 0.25

_DESCRIPTION = """Ask the user a question with options, and get the chosen one back.

Use it for a decision the user has to make —which of two approaches to take,
what to name something, whether to continue— when guessing would be worse than
asking. The question is shown in the tray of pending confirmations, the same
place every other confirmation is shown, with one button per option, and the
answer you get back is the option the user chose.

The question must carry between 2 and 8 distinct options, each a short label:
they are buttons, not paragraphs. You block until the user answers, denies the
question or the expiry of the tray runs out (five minutes); in the last two
cases the observation is an error that says which one, and there is no default
answer —never treat a denied or expired question as a yes.

Do not use it to report what you did (the normal answer of the turn is for
that), nor to ask something the repository already answers.
"""

_RESPUESTA = (
    'The user answered the question "{pregunta}" with "{opcion}". '
    "That is the answer: continue with it."
)
_NEGADA = (
    'The question "{pregunta}" was denied: it left the tray without an answer. '
    "Do not ask it again in this turn."
)
_EXPIRADA = (
    'The question "{pregunta}" expired after {segundos:.0f} s without an answer. '
    "Ask it again if you still need it."
)


class PreguntaAction(Action):
    """The arguments of the call: the question and the options to choose from."""

    pregunta: str = Field(description="The question, in one sentence.")
    opciones: list[str] = Field(
        description=(
            "The options, from 2 to 8 distinct short labels, in the order they "
            "are offered."
        ),
    )
    contexto: str = Field(
        default="",
        description=(
            "Optional: what the tray shows under the question, to tell this "
            "one apart from another with the same text."
        ),
    )


class PreguntaObservation(Observation):
    """The chosen option, or why there is no answer."""


def _opciones_validas(opciones: Sequence[str]) -> tuple[list[str], str]:
    """The options as the tray will show them, and "" if they are not valid.

    They are stripped and deduplicated in order: two options with the same label
    are one button, not a choice. Anything else —too few, too many, one empty,
    one too long— is a malformed question, and a malformed question is answered
    with the reason instead of being asked.
    """
    limpias: list[str] = []
    for opcion in opciones:
        texto = opcion.strip() if isinstance(opcion, str) else ""
        if not texto or len(texto) > MAX_OPCION:
            return [], "every option must be a short, non-empty label"
        if texto not in limpias:
            limpias.append(texto)
    if len(limpias) < MIN_OPCIONES:
        return [], f"a question needs at least {MIN_OPCIONES} distinct options"
    if len(limpias) > MAX_OPCIONES:
        return [], f"a question cannot carry more than {MAX_OPCIONES} options"
    return limpias, ""


_NOBODY = (
    "nobody can answer a question here: decide with what you know, or finish "
    "and say what you needed to ask"
)


def _nobody_answers(conversation: "LocalConversation | None") -> bool:
    """A subagent, an unattended run or an editor session: asking would hang."""
    state = getattr(conversation, "state", None)
    if state is None:
        return False
    if contexto_de_un_hijo(callers.believed_tags(state)):
        return True
    workspace = getattr(state, "workspace", None)
    cwd = str(getattr(workspace, "working_dir", "") or "")
    return not tool_set_mount.has_answerer(cwd)


class PreguntaExecutor(ToolExecutor[PreguntaAction, PreguntaObservation]):
    """The executor: asks in the tray and waits for the chosen option.

    The tray is injected so the wait can be driven by a test's clock; without
    one it is the server's single tray (`gate_ejecucion.CONFIRMACIONES`), the
    same one the routes resolve. The question is asked once: asking it again
    while it is still unanswered returns the same id, which is what the tray has
    always done with an identical request.
    """

    def __init__(
        self,
        bandeja: "Confirmaciones | None" = None,
        dormir: Callable[[float], None] = time.sleep,
        ahora: Callable[[], float] = time.monotonic,
        espera_s: float = CADUCIDAD_S,
        intervalo_s: float = INTERVALO_S,
    ) -> None:
        self._bandeja = bandeja
        self._dormir = dormir
        self._ahora = ahora
        self._espera_s = espera_s
        self._intervalo_s = intervalo_s

    def _la_bandeja(self) -> "Confirmaciones":
        if self._bandeja is None:
            from multiagentg.infrastructure.agent_server.gate_ejecucion import (
                CONFIRMACIONES,
            )

            self._bandeja = CONFIRMACIONES
        return self._bandeja

    def _contexto(
        self, action: PreguntaAction, conversation: "LocalConversation | None"
    ) -> str:
        """What the tray shows under the question: the given context, or the
        conversation that asked, so two identical questions are distinguishable
        on the screen."""
        if action.contexto.strip():
            return action.contexto.strip()
        conversacion = getattr(conversation, "id", None)
        return f"conversation {conversacion}" if conversacion else ""

    def _esperar(self, pregunta: str) -> tuple[str, str]:
        """`(state, answer)` of this question, waiting no longer than its expiry.

        The answer is consumed the moment it exists, so it is read once and by
        this asker alone. If the question leaves the tray unanswered —denied, or
        expired— the state says which, and it is never read as an approval.

        The wait stops one interval BEFORE the expiry the tray gave the
        question: at the exact same tick the tray would prune its own entry and
        its disappearance would be indistinguishable from a denial, which is
        the wrong story to tell. Giving up first makes the expiry ours.
        """
        bandeja = self._la_bandeja()
        limite = self._ahora() + max(0.0, self._espera_s - self._intervalo_s)
        while True:
            estado = self._mirar(bandeja, pregunta)
            if estado[0] != "esperando":
                return estado
            if self._ahora() >= limite:
                # Last look before giving up: an answer that landed while the
                # loop was closing still counts.
                estado = self._mirar(bandeja, pregunta)
                if estado[0] != "esperando":
                    return estado
                clave = bandeja.pregunta_pendiente(pregunta)
                if clave:
                    bandeja.rechazar(clave)
                return ("expirada", "")
            self._dormir(self._intervalo_s)

    def _mirar(self, bandeja: "Confirmaciones", pregunta: str) -> tuple[str, str]:
        respuesta = bandeja.consumir_respuesta(pregunta)
        if respuesta:
            return ("respondida", respuesta)
        if not bandeja.pregunta_pendiente(pregunta):
            return ("negada", "")
        return ("esperando", "")

    def __call__(
        self,
        action: PreguntaAction,
        conversation: "LocalConversation | None" = None,
    ) -> PreguntaObservation:
        pregunta = action.pregunta.strip()
        opciones, fallo = _opciones_validas(action.opciones)
        if not pregunta:
            fallo = "the question cannot be empty"
        elif len(pregunta) > MAX_PREGUNTA:
            fallo = f"the question cannot pass {MAX_PREGUNTA} characters"
        if fallo:
            return PreguntaObservation.from_text(text=fallo, is_error=True)
        if _nobody_answers(conversation):
            return PreguntaObservation.from_text(text=_NOBODY, is_error=True)

        bandeja = self._la_bandeja()
        huella = huella_de_operacion(NAME, {"pregunta": pregunta, "opciones": opciones})
        bandeja.pedir_pregunta(
            pregunta,
            opciones,
            contexto=self._contexto(action, conversation),
            huella=huella,
        )
        estado, respuesta = self._esperar(pregunta)
        if estado == "respondida":
            return PreguntaObservation.from_text(
                text=_RESPUESTA.format(pregunta=pregunta, opcion=respuesta)
            )
        if estado == "negada":
            return PreguntaObservation.from_text(
                text=_NEGADA.format(pregunta=pregunta), is_error=True
            )
        return PreguntaObservation.from_text(
            text=_EXPIRADA.format(pregunta=pregunta, segundos=self._espera_s),
            is_error=True,
        )


class PreguntaTool(ToolDefinition[PreguntaAction, PreguntaObservation]):
    """The tool: one name, one executor, read-only."""

    # The name is written, not derived from the class name: the vendor builds it
    # from the class (`PreguntaTool` -> `pregunta_tool`) and the registry key
    # would stop being the name the model calls.
    name: ClassVar[str] = NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor. It takes no parameters: it has nothing to
        configure —the question comes in every call— and a profile that passes
        one is a profile that does not know this tool."""
        if params:
            raise ValueError("pregunta does not accept parameters")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=PreguntaAction,
                observation_type=PreguntaObservation,
                annotations=ToolAnnotations(
                    title=NAME,
                    # Asking the user changes nothing in the workspace: it is
                    # not a write.
                    readOnlyHint=True,
                    destructiveHint=False,
                    # Asking the same question twice is a new question, not a
                    # repeated effect.
                    idempotentHint=False,
                    # Its only interlocutor is the user in front of this tray.
                    openWorldHint=False,
                ),
                executor=PreguntaExecutor(),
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
    register_tool(NAME, PreguntaTool)
