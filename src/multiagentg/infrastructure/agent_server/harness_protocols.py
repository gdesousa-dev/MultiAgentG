"""The local harness protocols behind /brain/v1 (spec 039, infrastructure).

What lives here: the one session-affinity contract all three protocols share
(R5), the bounded translations between each harness wire format and the brain
pipeline's message/tool model (R2, R3), and the adapters that express one
answered call in each harness's response and buffered SSE shapes. What does
not live here: the execution pipeline itself (`brain_gateway.py`), the routes
(`agent_server.py`) or any upstream call.

The translations are deliberately closed: a field or a block outside the
documented subset is refused with a validation error -- which the routes turn
into a safe 400 -- instead of being dropped on the floor. The locked LiteLLM
wire types are used where they can be: the request one is a TypedDict (static
annotation only), the response one is a Pydantic model and validates the JSON
this module emits.
"""

import json
import re
import secrets
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from multiagentg.application.brain_routing.router import RouterResult
from multiagentg.application.brain_routing.transport import RequestOptions

#: The session headers, in precedence order (R5). `x-opencode-session` is the
#: explicit common one (Hermes configures it; Pi's `opencode` provider emits
#: it natively), then Claude Code's, then Codex's stable thread id and its
#: session id. `x-client-request-id` is deliberately absent: it duplicates
#: Codex's thread id and is not a separate identity.
SESSION_HEADERS = (
    "x-opencode-session",
    "x-claude-code-session-id",
    "thread-id",
    "session-id",
)

#: 8-128 ASCII letters, digits, `_` or `-` (R5). Nothing else: the value is an
#: opaque affinity token, not free text.
SESSION_VALUE = re.compile(r"[A-Za-z0-9_-]{8,128}\Z")


class InvalidSessionId(ValueError):
    """The selected session header carries a value outside the contract.

    Its message never repeats the value: the session id is opaque affinity
    data, and a refusal is not a place to echo it.
    """


def session_from_headers(headers) -> str | None:
    """The selected session id of this request, or None when none came.

    Case-insensitive header names, the documented precedence, and the first
    present header decides: when it is invalid the request is refused, never
    silently re-read from the next one. The value is returned untouched --
    it is opaque -- and None means no header arrived, which is not an error
    and never becomes an invented id.
    """
    valores = {}
    for clave, valor in headers.items():
        valores.setdefault(str(clave).lower(), valor)
    for nombre in SESSION_HEADERS:
        valor = valores.get(nombre)
        if valor is None:
            continue
        if not isinstance(valor, str) or not SESSION_VALUE.fullmatch(valor):
            raise InvalidSessionId(
                f"la cabecera de sesión {nombre!r} no es válida: "
                "se aceptan de 8 a 128 letras ASCII, dígitos, '_' o '-'"
            )
        return valor
    return None


class UpstreamProtocolError(Exception):
    """The provider's answer cannot be expressed honestly in this protocol.

    Raised after the one accounting entry: the call happened and was counted,
    and what cannot be done is inventing the field the protocol requires (a
    zero usage, an `end_turn` that the provider never said).
    """


# --- the Anthropic Messages subset (R2) ---------------------------------------


class AnthropicCacheControl(BaseModel):
    """A prompt-cache marker: `ephemeral`, with its optional lifetime."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["ephemeral"]
    ttl: Literal["5m", "1h"] | None = None


class AnthropicTextBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"]
    text: str
    cache_control: AnthropicCacheControl | None = None


class AnthropicImageSource(BaseModel):
    """A base64 image, which is the only image form this boundary accepts.

    A URL image would make the brain fetch a network resource nobody asked
    for; the base64 data becomes a data URL and never leaves the request.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["base64"]
    media_type: Literal["image/jpeg", "image/png", "image/gif", "image/webp"]
    data: str = Field(min_length=1)


class AnthropicImageBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["image"]
    source: AnthropicImageSource
    cache_control: AnthropicCacheControl | None = None


class AnthropicToolUseBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_use"]
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    input: dict[str, object]
    cache_control: AnthropicCacheControl | None = None


class AnthropicToolResultBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_result"]
    tool_use_id: str = Field(min_length=1)
    content: str | list[AnthropicTextBlock | AnthropicImageBlock] | None = None
    is_error: bool | None = None
    cache_control: AnthropicCacheControl | None = None


AnthropicContentBlock = Annotated[
    AnthropicTextBlock
    | AnthropicImageBlock
    | AnthropicToolUseBlock
    | AnthropicToolResultBlock,
    Field(discriminator="type"),
]


class AnthropicMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str | list[AnthropicContentBlock]

    @model_validator(mode="after")
    def _blocks_fit_the_role(self):
        """The blocks each role can carry, as the Messages API defines them."""
        if isinstance(self.content, str):
            return self
        permitidos = {
            "user": {"text", "image", "tool_result"},
            "assistant": {"text", "tool_use"},
        }[self.role]
        for bloque in self.content:
            if bloque.type not in permitidos:
                raise ValueError(
                    f"el bloque {bloque.type!r} no va en un mensaje de rol "
                    f"{self.role!r}"
                )
        return self


class AnthropicTool(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str | None = None
    input_schema: dict[str, object]


class AnthropicBody(BaseModel):
    """The R2 top-level allow-list, closed with `extra='forbid'`.

    It is what validates at runtime: the locked `AnthropicMessagesRequest` is
    a TypedDict, so it only annotates the wire. Everything the recipes need is
    here, and everything else is a safe 400 -- never a silent drop.
    """

    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    messages: list[AnthropicMessage] = Field(min_length=1)
    system: str | list[AnthropicTextBlock] | None = None
    tools: list[AnthropicTool] | None = None
    max_tokens: int = Field(gt=0)
    temperature: float | None = Field(default=None, ge=0, le=1)
    top_p: float | None = Field(default=None, ge=0, le=1)
    stream: bool | None = None


@dataclass(frozen=True, slots=True)
class TranslatedRequest:
    """One harness body, already validated and expressed in the internal model.

    `stream` is the harness's own choice of answer encoding: the brain call is
    the same buffered one either way.
    """

    messages: list[dict[str, object]]
    model: str
    tools: list[dict[str, object]] | None
    options: RequestOptions
    stream: bool


def translate_anthropic(body: dict[str, object]) -> TranslatedRequest:
    """Validates the Anthropic Messages subset and translates it (R2).

    `system` becomes system history; text and base64 image blocks keep their
    structure and their `cache_control` markers; tool_use/tool_result become
    assistant/tool history; client tools become OpenAI function tools. A field
    or a block outside the subset raises `pydantic.ValidationError`.
    """
    peticion = AnthropicBody.model_validate(body)
    mensajes: list[dict[str, object]] = []
    if peticion.system is not None:
        mensajes.append({"role": "system", "content": _system_content(peticion.system)})
    for mensaje in peticion.messages:
        mensajes.extend(_history(mensaje))
    return TranslatedRequest(
        messages=mensajes,
        model=peticion.model,
        tools=_tools(peticion.tools),
        options=RequestOptions(
            max_tokens=peticion.max_tokens,
            temperature=peticion.temperature,
            top_p=peticion.top_p,
        ),
        stream=bool(peticion.stream),
    )


def _system_content(system) -> object:
    if isinstance(system, str):
        return system
    return [bloque.model_dump(exclude_none=True) for bloque in system]


def _history(mensaje: AnthropicMessage) -> list[dict[str, object]]:
    """One Anthropic message as one or more internal chat messages."""
    if isinstance(mensaje.content, str):
        return [{"role": mensaje.role, "content": mensaje.content}]
    partes: list[dict[str, object]] = []
    llamadas: list[dict[str, object]] = []
    resultados: list[dict[str, object]] = []
    for bloque in mensaje.content:
        if bloque.type == "tool_result":
            resultados.append(_tool_message(bloque))
        elif bloque.type == "tool_use":
            llamadas.append(
                {
                    "id": bloque.id,
                    "type": "function",
                    "function": {
                        "name": bloque.name,
                        "arguments": json.dumps(bloque.input, ensure_ascii=False),
                    },
                }
            )
        else:
            partes.append(_parte(bloque))
    salida: list[dict[str, object]] = []
    if partes or llamadas:
        contestado: dict[str, object] = {
            "role": mensaje.role,
            "content": _content(partes) if partes else "",
        }
        if llamadas:
            contestado["tool_calls"] = llamadas
        salida.append(contestado)
    salida.extend(resultados)
    return salida


def _parte(bloque) -> dict[str, object]:
    """A text or image block in the internal OpenAI-shaped form."""
    if bloque.type == "text":
        parte: dict[str, object] = {"type": "text", "text": bloque.text}
    else:
        parte = {
            "type": "image_url",
            "image_url": {
                "url": (f"data:{bloque.source.media_type};base64,{bloque.source.data}")
            },
        }
    if bloque.cache_control is not None:
        # The marker stays structured: it is how the provider is told what to
        # cache, and flattening it into text would lose it.
        parte["cache_control"] = bloque.cache_control.model_dump(exclude_none=True)
    return parte


def _tool_message(bloque: AnthropicToolResultBlock) -> dict[str, object]:
    """A tool_result as a tool message.

    `is_error` is accepted because the wire carries it, but the internal chat
    model has no error flag for a tool message: the content is what the model
    reads, and no field is invented for it.
    """
    if bloque.content is None:
        contenido: object = ""
    elif isinstance(bloque.content, str):
        contenido = bloque.content
    else:
        contenido = _content([_parte(parte) for parte in bloque.content])
    return {"role": "tool", "tool_call_id": bloque.tool_use_id, "content": contenido}


def _content(partes: list[dict[str, object]]) -> object:
    """A single plain text part as a string; anything else stays structured."""
    if (
        len(partes) == 1
        and partes[0].get("type") == "text"
        and "cache_control" not in partes[0]
    ):
        return partes[0]["text"]
    return partes


def _tools(tools: list[AnthropicTool] | None) -> list[dict[str, object]] | None:
    if not tools:
        return None
    salida: list[dict[str, object]] = []
    for herramienta in tools:
        funcion: dict[str, object] = {
            "name": herramienta.name,
            "parameters": herramienta.input_schema,
        }
        if herramienta.description is not None:
            funcion["description"] = herramienta.description
        salida.append({"type": "function", "function": funcion})
    return salida


#: Provider finish reason -> Anthropic stop reason (R2). A reason outside the
#: map is refused, never guessed: `end_turn` after a truncation would lie.
_ANTHROPIC_STOP = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "length": "max_tokens",
}


def anthropic_response(result: RouterResult) -> dict[str, object]:
    """One answered call as an Anthropic `message` (R2).

    Validated with the locked `AnthropicResponse` before it is returned, so a
    missing required field fails here and not in a harness.
    """
    from litellm.types.llms.anthropic import AnthropicResponse

    cuerpo: dict[str, object] = {
        "id": "msg_" + secrets.token_hex(12),
        "type": "message",
        "role": "assistant",
        "model": result.responded_model,
        "content": _anthropic_blocks(result),
        "stop_reason": _anthropic_stop(result.finish_reason),
        "stop_sequence": None,
        "usage": _anthropic_usage(result),
    }
    AnthropicResponse.model_validate(cuerpo)
    return cuerpo


def _anthropic_blocks(result: RouterResult) -> list[dict[str, object]]:
    bloques: list[dict[str, object]] = []
    if result.text:
        bloques.append({"type": "text", "text": result.text})
    bloques.extend(
        {
            "type": "tool_use",
            "id": llamada.id,
            "name": llamada.name,
            "input": _input_of(llamada.arguments),
        }
        for llamada in result.tool_calls
    )
    return bloques


def _input_of(arguments: str) -> dict[str, object]:
    """The tool arguments as the object Anthropic requires."""
    if not arguments.strip():
        return {}
    try:
        valor = json.loads(arguments)
    except ValueError as e:
        raise UpstreamProtocolError(
            "el proveedor devolvió argumentos de herramienta que no son JSON"
        ) from e
    if not isinstance(valor, dict):
        raise UpstreamProtocolError(
            "el proveedor devolvió argumentos de herramienta que no son un objeto"
        )
    return valor


def _anthropic_stop(finish_reason: str | None) -> str:
    if finish_reason not in _ANTHROPIC_STOP:
        raise UpstreamProtocolError(
            "el proveedor no dio un motivo de cierre que Anthropic pueda "
            "expresar (finish_reason ausente o desconocido)"
        )
    return _ANTHROPIC_STOP[finish_reason]


def _anthropic_usage(result: RouterResult) -> dict[str, object]:
    """The provider's counts, both mandatory, plus the cache ones if reported.

    Anthropic requires input and output tokens. If the provider did not report
    both, a zero would read as a measurement, so the answer is the bounded
    upstream-protocol error instead.
    """
    uso = result.usage
    if uso is None or uso.prompt_tokens is None or uso.completion_tokens is None:
        raise UpstreamProtocolError(
            "el proveedor no informó los tokens de entrada y salida: la "
            "respuesta Anthropic no se puede construir sin inventarlos"
        )
    bloque: dict[str, object] = {
        "input_tokens": uso.prompt_tokens,
        "output_tokens": uso.completion_tokens,
    }
    if uso.cache_read_tokens is not None:
        bloque["cache_read_input_tokens"] = uso.cache_read_tokens
    if uso.cache_write_tokens is not None:
        bloque["cache_creation_input_tokens"] = uso.cache_write_tokens
    return bloque


def anthropic_sse(result: RouterResult) -> str:
    """The buffered Anthropic event sequence of one answered call (R2).

    Not incremental upstream streaming: the brain call already finished and
    this serializes a valid finite sequence from its result -- message_start,
    one start/deltas/stop sequence per block, message_delta with the final stop
    reason and usage, message_stop.
    """
    cuerpo = anthropic_response(result)
    bloques = _anthropic_blocks(result)
    stop = _anthropic_stop(result.finish_reason)
    uso = _anthropic_usage(result)
    eventos: list[tuple[str, dict[str, object]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    **cuerpo,
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": uso["input_tokens"], "output_tokens": 0},
                },
            },
        )
    ]
    for indice, bloque in enumerate(bloques):
        if bloque["type"] == "text":
            eventos.append(
                (
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": indice,
                        "content_block": {"type": "text", "text": ""},
                    },
                )
            )
            eventos.append(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": indice,
                        "delta": {"type": "text_delta", "text": bloque["text"]},
                    },
                )
            )
        else:
            eventos.append(
                (
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": indice,
                        "content_block": {
                            "type": "tool_use",
                            "id": bloque["id"],
                            "name": bloque["name"],
                            "input": {},
                        },
                    },
                )
            )
            eventos.append(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": indice,
                        "delta": {
                            "type": "input_json_delta",
                            "partial_json": json.dumps(
                                bloque["input"], ensure_ascii=False
                            ),
                        },
                    },
                )
            )
        eventos.append(
            (
                "content_block_stop",
                {"type": "content_block_stop", "index": indice},
            )
        )
    eventos.append(
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {
                    "stop_reason": stop,
                    "stop_sequence": None,
                },
                "usage": {"output_tokens": uso["output_tokens"]},
            },
        )
    )
    eventos.append(("message_stop", {"type": "message_stop"}))
    return "".join(
        f"event: {nombre}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n"
        for nombre, datos in eventos
    )
