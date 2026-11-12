"""Engram memory behind the product's configuration (P-121).

One door to the memory that survives sessions:

- `config` says WHERE Engram is (`MAG_ENGRAM_*`), never hardcoded, and maps it
  to the SDK's own `MCPServer` in one place;
- `adaptador` saves and recalls decisions through Engram's MCP tools — the same
  client stack the agent uses for any other server— refusing a memory that
  carries a credential and degrading cleanly when Engram is not there;
- `siembra` puts the server in the agent's own MCP configuration, so the agent
  can use memory like any other tool, without a second way to reach it.

Nothing here keeps a memory of its own: Engram is the store, and it is outside
the product.
"""

from multiagentg.infrastructure.engram.adaptador import (
    GUARDADA,
    NO_DISPONIBLE,
    RECHAZADA,
    RECORDADA,
    MemoriaEngram,
    ResultadoMemoria,
)
from multiagentg.infrastructure.engram.config import (
    SERVIDOR,
    ConfigEngram,
    ConfigEngramInvalida,
    activado,
)
from multiagentg.infrastructure.engram.siembra import sembrar

__all__ = [
    "GUARDADA",
    "NO_DISPONIBLE",
    "RECHAZADA",
    "RECORDADA",
    "SERVIDOR",
    "ConfigEngram",
    "ConfigEngramInvalida",
    "MemoriaEngram",
    "ResultadoMemoria",
    "activado",
    "sembrar",
]
