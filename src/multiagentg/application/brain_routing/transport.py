"""Puerto de transporte LLM (junto al consumidor, application)."""

from dataclasses import dataclass
from typing import Protocol

from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind


@dataclass(frozen=True, slots=True)
class ToolCall:
    """Una llamada a herramienta de la respuesta, tal y como la da la API.

    `arguments` llega sin parsear: la API OpenAI manda un JSON en texto, y
    parsearlo es cosa de quien consume la llamada, no del transporte.
    """

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class TextChunk:
    """Lo que devuelve una elección del modelo: texto y llamadas a herramienta.

    Las llamadas viajan junto al texto porque una misma respuesta puede traer
    los dos (P-066): el campo nativo `tool_calls` de la API, no un JSON dentro
    del texto. Un chunk sin llamadas es el comportamiento de siempre.
    """

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class Usage:
    """What the provider reported for one answered call, field by field.

    A field the provider did not report stays `None`, and that is the whole
    point: `total_tokens` is NOT computed from the other two, and a zero is
    NOT written where the provider said nothing, because a zero reads as "the
    provider reported zero" and a sum reads as a measurement. A provider that
    reports nothing gives a `Usage` with every field `None`, which is the same
    as reporting no usage at all.

    The names are the ones the OpenAI chat-completions API uses, in their flat
    form, so that the same shape travels in the `/v1` response and in the
    accounting without being translated twice. `cache_read_tokens` and
    `cache_write_tokens` are the prompt tokens the provider served from cache
    and the ones it wrote to cache (`prompt_tokens_details.cached_tokens` and
    `prompt_tokens_details.cache_creation_tokens`); `reasoning_tokens` are the
    completion tokens a reasoning model spent thinking
    (`completion_tokens_details.reasoning_tokens`). Only a provider that
    reports them has them: the local brain reports none of the three.
    """

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    reasoning_tokens: int | None = None

    def payload(self) -> dict[str, int]:
        """The fields the provider reported, as a JSON body answers them.

        `None` is never written: what the provider did not say is absent from
        the body rather than guessed at, so a client can tell "the provider
        said nothing" from "the provider said zero".
        """
        return {
            campo: valor
            for campo, valor in (
                ("prompt_tokens", self.prompt_tokens),
                ("completion_tokens", self.completion_tokens),
                ("total_tokens", self.total_tokens),
                ("cache_read_tokens", self.cache_read_tokens),
                ("cache_write_tokens", self.cache_write_tokens),
                ("reasoning_tokens", self.reasoning_tokens),
            )
            if valor is not None
        }


@dataclass(frozen=True, slots=True)
class Completion:
    """One answered call: the chunks the model returned, and its usage.

    Usage belongs to the response and not to a choice (one response with `n`
    choices still carries one usage), so it cannot ride on `TextChunk`: it
    travels beside the chunks, and a transport that has no usage to report
    says so with `usage=None`.
    """

    chunks: tuple[TextChunk, ...]
    usage: Usage | None = None


class TransportFailure(Exception):
    def __init__(
        self, kind: FailureKind, message: str = "", retry_after_ms: int | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after_ms = retry_after_ms


class LLMTransport(Protocol):
    def complete(
        self,
        profile: BrainProfile,
        messages: list[dict[str, str]],
        api_key: str | None,
        *,
        tools: list[dict[str, object]] | None = None,
    ) -> Completion: ...

    """Una respuesta del modelo, en chunks, con lo que el proveedor contó de ella.

    `tools` son las herramientas que el modelo puede llamar, en el esquema de
    la API OpenAI (`[{"type": "function", "function": {...}}]`). None es "sin
    herramientas": la petición es entonces la de siempre.

    `Completion.chunks` es de donde sale el texto y las llamadas, como antes;
    `Completion.usage` es lo que el proveedor dijo de esa llamada (P-115), o
    None si no dijo nada. Ningún transporte está obligado a tenerlo, y ninguno
    lo calcula: se copia del proveedor o se deja ausente.
    """
