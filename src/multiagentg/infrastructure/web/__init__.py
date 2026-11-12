"""Puerta web: investigar en internet (solo con clave, nunca en disco) y leer una
página (la herramienta `webfetch` del agente)."""

from multiagentg.infrastructure.web.fetch import (
    TOOL_NAME,
    FetchError,
    Page,
    read,
)
from multiagentg.infrastructure.web.investigar import (
    InvestigacionError,
    investigar,
)

__all__ = [
    "TOOL_NAME",
    "FetchError",
    "InvestigacionError",
    "Page",
    "investigar",
    "read",
]
