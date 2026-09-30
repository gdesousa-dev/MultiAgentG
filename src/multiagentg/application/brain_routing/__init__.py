"""Brain routing package — puerto LLM + router con failover por bandas."""

from multiagentg.application.brain_routing.router import (
    BrainRouter,
    RouterResult,
    UnknownProfileError,
)
from multiagentg.application.brain_routing.transport import (
    LLMTransport,
    TextChunk,
    TransportFailure,
)

__all__ = [
    "BrainRouter",
    "LLMTransport",
    "RouterResult",
    "TextChunk",
    "TransportFailure",
    "UnknownProfileError",
]
