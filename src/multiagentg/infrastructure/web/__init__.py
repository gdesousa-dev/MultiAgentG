"""Puerta web: investigar en internet (solo con clave, nunca en disco) y leer una
página (la herramienta `webfetch` del agente).

La búsqueda tiene su política (B-41): `domain.websearch.WebsearchPolicy` dice
qué proveedor la responde, cada cuánto puede salir, si está apagada y cuánto
cuesta una consulta; `infrastructure/web/search.py` la aplica en ese orden y
`infrastructure/web/providers.py` es la lista cerrada de proveedores que una
política puede nombrar. El cliente de cada proveedor sigue siendo el que era
(`investigar` para Tavily): la política no reescribe ningún proveedor.
"""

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
from multiagentg.infrastructure.web.providers import (
    PROVIDERS,
    TAVILY,
    ask_of,
    names,
    provider_of,
)
from multiagentg.infrastructure.web.search import (
    SearchAnswer,
    SearchBlocked,
    SearchOff,
    UnknownProvider,
    destination_reason,
    key_of,
    provider_for,
    reason_if_off,
    run,
)

__all__ = [
    "PROVIDERS",
    "TAVILY",
    "TOOL_NAME",
    "FetchError",
    "InvestigacionError",
    "Page",
    "SearchAnswer",
    "SearchBlocked",
    "SearchOff",
    "UnknownProvider",
    "ask_of",
    "destination_reason",
    "investigar",
    "key_of",
    "names",
    "provider_for",
    "provider_of",
    "read",
    "reason_if_off",
    "run",
]
