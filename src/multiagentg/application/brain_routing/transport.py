"""Puerto de transporte LLM (junto al consumidor, application)."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind


@dataclass(frozen=True, slots=True)
class TextChunk:
    text: str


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
    ) -> Iterable[TextChunk]: ...
