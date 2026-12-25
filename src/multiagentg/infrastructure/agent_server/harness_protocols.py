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
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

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


#: An answer its own wire type rejects. The validation error that says why
#: carries the answer's content, so it is never chained to this one.
_INVALID_ANSWER = "la respuesta del proveedor no cumple el tipo del protocolo pedido"


def bounded(texto: str, maximo: int = 64) -> str:
    """Caller text, or a message quoting it, cut short for a refusal."""
    return texto if len(texto) <= maximo else texto[:maximo] + "..."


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


class AnthropicMetadata(BaseModel):
    """The client metadata Anthropic documents: one user id, bounded.

    Accepted and ignored: it identifies the caller's user, and the gateway
    neither forwards nor stores it. It is validated (one string field with a
    length bound) so it cannot smuggle an unbounded payload into the process.
    """

    model_config = ConfigDict(extra="forbid")

    user_id: str | None = Field(default=None, max_length=1024)


class AnthropicOutputConfig(BaseModel):
    """The output config current clients send: one effort string, bounded.

    Accepted and ignored: it is a generation preference the r1 translator does
    not implement, and forwarding half of it would be worse than ignoring it
    whole. The effort is the locked type's own set; any other key or value is
    refused.
    """

    model_config = ConfigDict(extra="forbid")

    effort: Literal["high", "medium", "low", "xhigh", "max"] | None = None


class AnthropicBody(BaseModel):
    """The R2 top-level allow-list, closed with `extra='forbid'`.

    It is what validates at runtime: the locked `AnthropicMessagesRequest` is
    a TypedDict, so it only annotates the wire. Everything the recipes need is
    here, and everything else is a safe 400 -- never a silent drop. The two
    fields current Claude Code additionally sends (`metadata` and
    `output_config`) are accepted with their type and bounds and ignored: they
    never reach the brain request.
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
    metadata: AnthropicMetadata | None = None
    output_config: AnthropicOutputConfig | None = None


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


def translate_anthropic(body: Mapping[str, object]) -> TranslatedRequest:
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
            llamada: dict[str, object] = {
                "id": bloque.id,
                "type": "function",
                "function": {
                    "name": bloque.name,
                    "arguments": json.dumps(bloque.input, ensure_ascii=False),
                },
            }
            if bloque.cache_control is not None:
                # The marker is preserved, not dropped: it is how the provider
                # is told what to cache. Whether LiteLLM forwards it is its
                # business, but our translation does not lose it.
                llamada["cache_control"] = bloque.cache_control.model_dump(
                    exclude_none=True
                )
            llamadas.append(llamada)
        else:
            partes.append(_parte(bloque))
    # Tool results go first: each one has to follow the assistant turn that
    # asked for it, so the text of the same turn cannot come in between (a
    # strict OpenAI backend answers 400).
    salida: list[dict[str, object]] = [*resultados]
    if partes or llamadas:
        contestado: dict[str, object] = {
            "role": mensaje.role,
            "content": _content(partes) if partes else "",
        }
        if llamadas:
            contestado["tool_calls"] = llamadas
        salida.append(contestado)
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
    """A tool_result as a tool message, its cache marker preserved.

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
    mensaje: dict[str, object] = {
        "role": "tool",
        "tool_call_id": bloque.tool_use_id,
        "content": contenido,
    }
    if bloque.cache_control is not None:
        mensaje["cache_control"] = bloque.cache_control.model_dump(exclude_none=True)
    return mensaje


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
    try:
        AnthropicResponse.model_validate(cuerpo)
    except ValidationError:
        raise UpstreamProtocolError(_INVALID_ANSWER) from None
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

    The mapping is a copy, field by field, never an arithmetic one:
    `prompt_tokens` -> `input_tokens`, `completion_tokens` -> `output_tokens`,
    `cache_read_tokens` -> `cache_read_input_tokens` and `cache_write_tokens` ->
    `cache_creation_input_tokens`. OpenAI's `prompt_tokens` includes the cached
    tokens while Anthropic's `input_tokens` does not, but nothing is added or
    subtracted here: the provider's own numbers are forwarded as reported, and
    the two cache fields say separately what was served from and written to
    cache.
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


# --- the Responses subset (R3) -------------------------------------------------


class UnsupportedRequest(ValueError):
    """A request the r1 subset cannot express, refused instead of reshaped."""


class ResponsesReasoning(BaseModel):
    """The reasoning object of r1: an effort and, ignored, a summary request.

    `summary = "auto"` is what current Codex sends; it is accepted and
    ignored because r1 never fabricates reasoning output. Any other summary
    value asks for behavior the gateway does not implement, so it is refused
    instead of silently dropped.
    """

    model_config = ConfigDict(extra="forbid")

    effort: str | None = None
    summary: Literal["auto"] | None = None


class ResponsesFunctionTool(BaseModel):
    """A client function tool. Server-side tools are not in the subset."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["function"]
    name: str = Field(min_length=1)
    description: str | None = None
    parameters: dict[str, object]
    strict: bool | None = None


class ResponsesNamespaceTool(BaseModel):
    """A Codex client namespace tool. Only `message_user` is ignored.

    It is a client-side tool the harness itself would run (asking the user a
    question); the gateway cannot run it and does not forward it, so it is
    removed before the bridge. Any other namespace is refused: ignoring an
    unknown one could silently remove a capability the client relies on.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["namespace"]
    name: Literal["message_user"]
    description: str | None = None
    tools: list[dict[str, object]] | None = None


class ResponsesStreamOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_obfuscation: bool | None = None


#: Item types that carry an opaque provider payload and are refused in r1:
#: replaying them would either drop the context or pretend to have it.
_OPAQUE_ITEM_TYPES = ("compaction", "compaction_summary", "context_compaction")

#: The keys each replayable input item may carry (R3). The ones the bridge does
#: not read are what a harness sends back from an earlier answer: accepted and
#: ignored. The lists are closed because the bridge copies some other keys
#: (cache marks, provider fields) into the brain request.
_ITEM_KEYS = {
    "message": frozenset({"type", "role", "content", "id", "status", "phase"}),
    "function_call": frozenset(
        {"type", "call_id", "name", "arguments", "id", "status"}
        | {"namespace", "caller"}
    ),
    "function_call_output": frozenset(
        {"type", "call_id", "output", "id", "status", "name", "namespace", "caller"}
    ),
    "reasoning": frozenset(
        {"type", "id", "summary", "content", "encrypted_content", "status"}
    ),
}
_PART_KEYS = {
    "input_text": frozenset({"type", "text"}),
    "output_text": frozenset({"type", "text", "annotations", "logprobs"}),
    "input_image": frozenset({"type", "image_url", "detail", "file_id"}),
}
_REASONING_PART_KEYS = frozenset({"type", "text"})
#: Keys that are only accepted as null: a value would name something outside the
#: subset (a namespaced or hosted call, an uploaded file).
_NULL_ONLY_KEYS = ("namespace", "caller", "file_id")
#: The one image form of the subset, as on the Anthropic side: inline base64. A
#: URL would make the brain fetch a network resource on the caller's word.
_INLINE_IMAGE = re.compile(r"data:image/(?:jpeg|png|gif|webp);base64,.")

#: The request fields the locked bridge receives. Everything else the route
#: accepts is a hint or a refusal, and none of it reaches the bridge: the
#: client/cache hints are not forwarded (R3).
_BRIDGE_FIELDS = (
    "instructions",
    "tools",
    "tool_choice",
    "parallel_tool_calls",
    "reasoning",
    "max_output_tokens",
    "temperature",
    "top_p",
    "stream",
)


class ResponsesBody(BaseModel):
    """The closed field policy of the Responses subset Codex emits (R3)."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    input: str | list[dict[str, object]]
    instructions: str | None = None
    tools: list[ResponsesFunctionTool | ResponsesNamespaceTool] | None = None
    tool_choice: Literal["auto"] | None = None
    parallel_tool_calls: bool | None = None
    reasoning: ResponsesReasoning | None = None
    max_output_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    store: bool | None = None
    stream: bool | None = None
    # Accepted Codex hints: validated by their type, never forwarded nor
    # logged (they can name a client or a cache key, not content).
    client_metadata: dict[str, str] | None = None
    prompt_cache_key: str | None = None
    prompt_cache_options: dict[str, object] | None = None
    include: list[str] | None = None
    stream_options: ResponsesStreamOptions | None = None
    service_tier: str | None = None
    text: dict[str, object] | None = None
    # Refused explicitly: r1 is stateless.
    previous_response_id: str | None = None

    @field_validator("input")
    @classmethod
    def _history_stays_in_the_subset(cls, value):
        if isinstance(value, str):
            return value
        llamadas: set[object] = set()
        for item in value:
            _refuse_item(item)
            if item["type"] == "function_call":
                llamadas.add(item["call_id"])
            elif item["type"] == "function_call_output" and (
                item["call_id"] not in llamadas
            ):
                # Without its call here the bridge fills it from a cache shared
                # by the whole process, keyed only by the id: another key's call.
                raise ValueError(
                    "un 'function_call_output' necesita antes, en este mismo "
                    "input, la 'function_call' de su call_id"
                )
        return value

    @field_validator("include")
    @classmethod
    def _include_is_only_the_ignored_one(cls, value):
        """`include` is a hint: empty, or the encrypted-reasoning request.

        Current Codex always asks for `reasoning.encrypted_content`; r1 cannot
        return encrypted reasoning, so the value is accepted and ignored, and
        anything else is refused rather than silently dropped.
        """
        if value is None or value == [] or value == ["reasoning.encrypted_content"]:
            return value
        raise ValueError(
            "include solo se acepta vacío o con 'reasoning.encrypted_content', "
            "que r1 ignora"
        )

    @model_validator(mode="after")
    def _policy(self):
        if self.store:
            raise ValueError(
                "store=true no está en el subconjunto de r1: el gateway no guarda "
                "respuestas"
            )
        if self.previous_response_id is not None:
            raise ValueError(
                "previous_response_id no está en el subconjunto de r1: no hay "
                "respuestas guardadas que recuperar"
            )
        if self.stream_options is not None and self.stream_options.include_obfuscation:
            raise ValueError(
                "stream_options.include_obfuscation=true no está en el subconjunto "
                "de r1"
            )
        if self.service_tier is not None:
            raise ValueError("service_tier no está en el subconjunto de r1")
        if self.text is not None:
            raise ValueError("text no está en el subconjunto de r1")
        return self


def _refuse_item(item: object) -> None:
    """One input item: only the replayable subset passes (R3).

    A refusal is not a place to echo a payload: what it names of the request is
    cut short.
    """
    if not isinstance(item, dict):
        raise ValueError("cada elemento de input debe ser un objeto")
    tipo = item.get("type")
    if not isinstance(tipo, str):
        raise ValueError("cada elemento de input lleva un 'type' de texto")
    if tipo in _OPAQUE_ITEM_TYPES:
        raise ValueError(
            f"el elemento {tipo!r} de input es opaco y no se reproduce en r1"
        )
    claves = _ITEM_KEYS.get(tipo)
    if claves is None:
        raise ValueError(
            f"el elemento {bounded(repr(tipo))} de input no está en el subconjunto "
            "de r1"
        )
    _refuse_keys(item, claves, f"el elemento {tipo!r}")
    if tipo == "message":
        _refuse_message(item)
    elif tipo == "function_call":
        _require_text(item, "call_id", "name", "arguments")
        _require_call_id(item)
    elif tipo == "function_call_output":
        _require_text(item, "call_id", "output")
        _require_call_id(item)
    else:
        _refuse_reasoning(item)


def _refuse_keys(
    objeto: dict[str, object], claves: frozenset[str], nombre: str
) -> None:
    sobran = [
        clave
        for clave, valor in objeto.items()
        if clave not in claves or (clave in _NULL_ONLY_KEYS and valor is not None)
    ]
    if sobran:
        raise ValueError(
            f"{nombre} trae claves fuera del subconjunto de r1: {bounded(repr(sobran))}"
        )


def _refuse_message(item: dict[str, object]) -> None:
    rol = item.get("role")
    if rol == "user":
        permitidos = ("input_text", "input_image")
    elif rol == "assistant":
        permitidos = ("output_text",)
    elif rol in ("developer", "system"):
        # Current Codex sends its instructions as developer messages; the
        # bridge maps them to system history. Only text is replayed there.
        permitidos = ("input_text",)
    else:
        raise ValueError(
            f"el rol {bounded(repr(rol))} de un mensaje de input no está en el "
            "subconjunto de r1"
        )
    contenido = item.get("content")
    if isinstance(contenido, str):
        return
    if not isinstance(contenido, list):
        raise ValueError("el content de un mensaje de input debe ser texto o lista")
    for parte in contenido:
        tipo = parte.get("type") if isinstance(parte, dict) else None
        if tipo not in permitidos:
            raise ValueError(
                f"el bloque {bounded(repr(tipo))} no va en un mensaje {rol!r} de r1"
            )
        _refuse_keys(parte, _PART_KEYS[tipo], f"el bloque {tipo!r}")
        if tipo in ("input_text", "output_text"):
            if not isinstance(parte.get("text"), str):
                raise ValueError(f"el bloque {tipo!r} no trae su texto")
            continue
        url = parte.get("image_url")
        if not isinstance(url, str) or not _INLINE_IMAGE.match(url):
            raise ValueError(
                "el bloque 'input_image' solo admite una image_url 'data:' en "
                "base64 (jpeg, png, gif o webp)"
            )


def _require_text(item: dict[str, object], *campos: str) -> None:
    for campo in campos:
        if not isinstance(item.get(campo), str):
            raise ValueError(f"el elemento {item.get('type')!r} no trae {campo!r}")


def _require_call_id(item: dict[str, object]) -> None:
    if not item["call_id"]:
        raise ValueError(f"el elemento {item['type']!r} trae un call_id vacío")


def _refuse_reasoning(item: dict[str, object]) -> None:
    """Reasoning is replayed only when it says something readable.

    Readable `content`/`summary`, or LiteLLM's own decodable signed thinking
    blocks: anything else (an opaque `encrypted_content` included) is refused,
    because silently dropping it would change the conversation.
    """
    for campo in ("summary", "content"):
        bloques = item.get(campo)
        if bloques is None:
            continue
        if not isinstance(bloques, list):
            raise ValueError(f"el {campo!r} de un 'reasoning' debe ser una lista")
        for bloque in bloques:
            if not isinstance(bloque, dict):
                raise ValueError(f"cada bloque de {campo!r} debe ser un objeto")
            _refuse_keys(bloque, _REASONING_PART_KEYS, f"un bloque de {campo!r}")
    if _readable(item.get("summary")) or _readable(item.get("content")):
        return
    from litellm.responses.litellm_completion_transformation.reasoning_items import (
        decode_thinking_blocks,
    )

    if decode_thinking_blocks(item.get("encrypted_content")) is not None:
        return
    raise ValueError(
        "un elemento 'reasoning' sin contenido legible ni firma decodificable no "
        "se reproduce en r1"
    )


def _readable(bloques: object) -> bool:
    return isinstance(bloques, list) and any(
        isinstance(bloque, dict)
        and isinstance(bloque.get("text"), str)
        and bloque["text"]
        for bloque in bloques
    )


@dataclass(frozen=True, slots=True)
class ResponsesExchange:
    """One Responses request: what the pipeline runs and what the answer echoes.

    The bridge's answer transform needs the request it answers (instructions,
    tools, input), so the validated pieces travel with the translated call
    instead of being validated twice or read from the raw body again.
    """

    request: TranslatedRequest
    request_input: str | list[dict[str, object]]
    responses_api_request: dict[str, object]


def translate_responses(body: dict[str, object]) -> ResponsesExchange:
    """Validates the Responses subset and runs the locked bridge on it (R3).

    The bridge is LiteLLM's own
    `LiteLLMCompletionResponsesConfig.transform_responses_api_request_to_chat_completion_request`,
    called with only the fields the subset allows: the hints (client metadata,
    prompt cache key/options, the encrypted-reasoning `include`) are accepted by
    validation and never forwarded, and the `message_user` namespace tool is
    removed before the bridge because the gateway cannot run it.
    """
    from litellm.responses.litellm_completion_transformation.transformation import (
        LiteLLMCompletionResponsesConfig,
    )
    from litellm.types.llms.openai import (
        ResponseInputParam,
        ResponsesAPIOptionalRequestParams,
    )

    peticion = ResponsesBody.model_validate(body)
    parametros: dict[str, object] = {
        clave: valor
        for clave, valor in peticion.model_dump(exclude_none=True).items()
        if clave in _BRIDGE_FIELDS
    }
    if "tools" in parametros:
        # Only function tools reach the brain: the namespace one is the
        # harness's own client-side tool and is ignored here, never forwarded
        # blindly.
        funciones = [
            herramienta.model_dump(exclude_none=True)
            for herramienta in peticion.tools or []
            if isinstance(herramienta, ResponsesFunctionTool)
        ]
        if funciones:
            parametros["tools"] = funciones
        else:
            del parametros["tools"]
    # The bridge has its own runtime adapters for the input items; ours already
    # validated them, so the cast only carries that validation to the checker.
    llamada = LiteLLMCompletionResponsesConfig.transform_responses_api_request_to_chat_completion_request(
        model=peticion.model,
        input=cast(ResponseInputParam, peticion.input),
        responses_api_request=cast(ResponsesAPIOptionalRequestParams, parametros),
        stream=bool(peticion.stream),
    )
    mensajes = llamada.get("messages")
    if not isinstance(mensajes, list) or not mensajes:
        raise UnsupportedRequest(
            "la petición no produjo ningún mensaje para el cerebro"
        )
    herramientas = llamada.get("tools")
    return ResponsesExchange(
        request=TranslatedRequest(
            messages=mensajes,
            model=peticion.model,
            tools=herramientas
            if isinstance(herramientas, list) and herramientas
            else None,
            options=RequestOptions(
                max_tokens=_entero(llamada.get("max_tokens")),
                temperature=_flotante(llamada.get("temperature")),
                top_p=_flotante(llamada.get("top_p")),
                reasoning_effort=_texto(llamada.get("reasoning_effort")),
                tool_choice=llamada.get("tool_choice"),
                parallel_tool_calls=_booleano(llamada.get("parallel_tool_calls")),
            ),
            stream=bool(peticion.stream),
        ),
        request_input=peticion.input,
        responses_api_request=parametros,
    )


def _entero(valor: object) -> int | None:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _flotante(valor: object) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        return None
    return float(valor)


def _texto(valor: object) -> str | None:
    return valor if isinstance(valor, str) else None


def _booleano(valor: object) -> bool | None:
    return valor if isinstance(valor, bool) else None


#: Provider finish reason -> Responses status, with its incomplete details.
#: A reason outside the map is refused, never guessed: `completed` after a
#: truncation would lie to the harness control flow.
_RESPONSES_STATUS = {
    "stop": ("completed", None),
    "tool_calls": ("completed", None),
    "length": ("incomplete", {"reason": "max_output_tokens"}),
}


def _responses_status(finish_reason: str | None) -> tuple[str, dict | None]:
    if finish_reason not in _RESPONSES_STATUS:
        raise UpstreamProtocolError(
            "el proveedor no dio un motivo de cierre que Responses pueda "
            "expresar (finish_reason ausente o desconocido)"
        )
    return _RESPONSES_STATUS[finish_reason]


def _responses_usage(uso) -> dict[str, object] | None:
    """The provider's usage, only when all three counts are there.

    Responses publishes input, output and total tokens or nothing: a total is
    never computed from the other two, and a missing field makes the whole
    object null instead of a partial (or zero-filled) one.
    """
    if (
        uso is None
        or uso.prompt_tokens is None
        or uso.completion_tokens is None
        or uso.total_tokens is None
    ):
        return None
    return {
        "input_tokens": uso.prompt_tokens,
        # The SDK's usage type has no absent form for these containers; the
        # numbers inside them are the reported ones, or zero when the provider
        # reported nothing (which is not a computed total).
        "input_tokens_details": {
            "cached_tokens": uso.cache_read_tokens or 0,
            "cache_write_tokens": uso.cache_write_tokens or 0,
        },
        "output_tokens": uso.completion_tokens,
        "output_tokens_details": {"reasoning_tokens": uso.reasoning_tokens or 0},
        "total_tokens": uso.total_tokens,
    }


def _chat_response(result: RouterResult):
    """The answered call as the OpenAI chat shape the bridge consumes.

    Usage is deliberately left out: the final Responses usage is built from
    the RouterResult itself, so the bridge's synthetic zeros never survive.
    """
    from litellm.types.utils import ModelResponse

    mensaje: dict[str, object] = {"role": "assistant", "content": result.text or None}
    if result.tool_calls:
        mensaje["tool_calls"] = [
            {
                "id": llamada.id,
                "type": "function",
                "function": {
                    "name": llamada.name,
                    "arguments": llamada.arguments,
                },
            }
            for llamada in result.tool_calls
        ]
    return ModelResponse(
        choices=[
            {
                "index": 0,
                "message": mensaje,
                "finish_reason": result.finish_reason or "stop",
            }
        ],
        model=result.responded_model,
    )


def responses_response(
    exchange: ResponsesExchange, result: RouterResult
) -> dict[str, object]:
    """One answered call as a Responses object (R3).

    The locked bridge builds the items from the chat answer; this function then
    writes what the bridge cannot know honestly: the status from the provider
    reason (completed or incomplete/max_output_tokens), the explicit usage (or
    null), and the actual model. The final object is validated with the
    installed OpenAI SDK `Response` type before it is returned.
    """
    from openai.types.responses import Response as OpenAIResponse

    estado, detalles = _responses_status(result.finish_reason)
    try:
        cuerpo = _bridged_answer(exchange, result)
        cuerpo["status"] = estado
        cuerpo["incomplete_details"] = detalles
        cuerpo["usage"] = _responses_usage(result.usage)
        cuerpo["model"] = result.responded_model
        OpenAIResponse.model_validate(cuerpo)
    except ValidationError:
        raise UpstreamProtocolError(_INVALID_ANSWER) from None
    return cuerpo


def _bridged_answer(
    exchange: ResponsesExchange, result: RouterResult
) -> dict[str, object]:
    """The bridge's items for this answer, leaving none of them behind.

    The bridge keeps every call it renders in a process-wide cache keyed only by
    the call id, and reads it back into a later request that names that id,
    whoever sends it. Nothing awaits between the write and the removal.
    """
    from litellm.responses.litellm_completion_transformation.transformation import (
        TOOL_CALLS_CACHE,
        LiteLLMCompletionResponsesConfig,
    )
    from litellm.types.llms.openai import (
        ResponseInputParam,
        ResponsesAPIOptionalRequestParams,
    )

    chat = _chat_response(result)
    try:
        final = LiteLLMCompletionResponsesConfig.transform_chat_completion_response_to_responses_api_response(
            request_input=cast(ResponseInputParam, exchange.request_input),
            responses_api_request=cast(
                ResponsesAPIOptionalRequestParams, exchange.responses_api_request
            ),
            chat_completion_response=chat,
        )
    finally:
        for llamada in result.tool_calls:
            TOOL_CALLS_CACHE.delete_cache(llamada.id)
    return final.model_dump() if hasattr(final, "model_dump") else dict(final)


def responses_sse(exchange: ResponsesExchange, result: RouterResult) -> str:
    """The buffered Responses event sequence of one answered call (R3).

    Not incremental upstream streaming: the brain call already finished and
    this serializes a valid finite sequence from its final response --
    response.created/in_progress, item and content additions with their text or
    function-argument deltas and done events, and the terminal
    response.completed or response.incomplete. Sequence numbers start at zero
    and increase by one.
    """
    final = responses_response(exchange, result)
    eventos: list[tuple[str, dict[str, object]]] = []
    numero = 0

    def add(nombre: str, datos: dict[str, object]) -> None:
        nonlocal numero
        datos["sequence_number"] = numero
        eventos.append((nombre, datos))
        numero += 1

    en_progreso = {**final, "status": "in_progress", "output": [], "usage": None}
    add("response.created", {"type": "response.created", "response": en_progreso})
    add(
        "response.in_progress",
        {"type": "response.in_progress", "response": en_progreso},
    )
    salida = final["output"]
    assert isinstance(salida, list)
    for indice, item in enumerate(salida):
        assert isinstance(item, dict)
        ident = item.get("id") or item.get("call_id")
        if item.get("type") == "message":
            add(
                "response.output_item.added",
                {
                    "type": "response.output_item.added",
                    "output_index": indice,
                    "item": {**item, "content": [], "status": "in_progress"},
                },
            )
            contenido = item.get("content") or []
            for indice_parte, parte in enumerate(contenido):
                comun = {
                    "item_id": ident,
                    "output_index": indice,
                    "content_index": indice_parte,
                }
                add(
                    "response.content_part.added",
                    {
                        "type": "response.content_part.added",
                        **comun,
                        "part": {**parte, "text": ""},
                    },
                )
                add(
                    "response.output_text.delta",
                    {
                        "type": "response.output_text.delta",
                        **comun,
                        "delta": parte["text"],
                        "logprobs": [],
                    },
                )
                add(
                    "response.output_text.done",
                    {
                        "type": "response.output_text.done",
                        **comun,
                        "text": parte["text"],
                        "logprobs": [],
                    },
                )
                add(
                    "response.content_part.done",
                    {"type": "response.content_part.done", **comun, "part": parte},
                )
        else:
            add(
                "response.output_item.added",
                {
                    "type": "response.output_item.added",
                    "output_index": indice,
                    "item": {**item, "arguments": "", "status": "in_progress"},
                },
            )
            add(
                "response.function_call_arguments.delta",
                {
                    "type": "response.function_call_arguments.delta",
                    "item_id": ident,
                    "output_index": indice,
                    "delta": item["arguments"],
                },
            )
            add(
                "response.function_call_arguments.done",
                {
                    "type": "response.function_call_arguments.done",
                    "item_id": ident,
                    "output_index": indice,
                    "arguments": item["arguments"],
                },
            )
        add(
            "response.output_item.done",
            {
                "type": "response.output_item.done",
                "output_index": indice,
                "item": item,
            },
        )
    terminal = (
        "response.completed"
        if final["status"] == "completed"
        else "response.incomplete"
    )
    add(terminal, {"type": terminal, "response": final})
    return "".join(
        f"event: {nombre}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n"
        for nombre, datos in eventos
    )
