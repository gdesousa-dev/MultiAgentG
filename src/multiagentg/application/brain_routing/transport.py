"""Puerto de transporte LLM (junto al consumidor, application)."""

from collections.abc import Iterable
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
    ) -> Iterable[TextChunk]: ...

    """Una respuesta del modelo, en chunks.

    `tools` son las herramientas que el modelo puede llamar, en el esquema de
    la API OpenAI (`[{"type": "function", "function": {...}}]`). None es "sin
    herramientas": la petición es entonces la de siempre.
    """
