"""Brain routing package — puerto LLM + router con failover por bandas."""

from multiagentg.application.brain_routing.router import (
    BrainRouter,
    HookDenegado,
    RouterResult,
    UnknownProfileError,
)
from multiagentg.application.brain_routing.transport import (
    LLMTransport,
    TextChunk,
    ToolCall,
    TransportFailure,
)

__all__ = [
    "BrainRouter",
    "HookDenegado",
    "LLMTransport",
    "RouterResult",
    "TextChunk",
    "ToolCall",
    "TransportFailure",
    "UnknownProfileError",
]
