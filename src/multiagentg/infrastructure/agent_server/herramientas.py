"""Una herramienta que el servidor no registra no rompe la conversación (P-051).

Capa: infrastructure (vive con el montaje del servidor vendido). El vendor se
importa de forma perezosa, así que el módulo se carga y se prueba sin él.

La API de conversaciones no valida los nombres de herramienta al crearla: una
conversación con `tools=[terminal, browser_tool_set]` responde 201 y el agente,
al resolver sus herramientas con el primer mensaje, lanza
`KeyError "ToolDefinition 'browser_tool_set' is not registered"`. El producto
retiró el navegador del agente (P-028, decisión del dueño), pero los perfiles y
las conversaciones guardadas que ya lo nombraban siguen ahí.

Decisión: se ignora la herramienta no registrada y se avisa en el log; no se
rechaza la petición con un 422. Rechazar dejaría inservibles los perfiles y las
conversaciones guardadas con el navegador, y la interfaz no da forma de
arreglarlos. Ignorarla los deja funcionando sin esa herramienta, que es lo que
el producto ofrece hoy. El aviso dice el nombre y las herramientas que hay, para
que un nombre mal escrito no pase en silencio.

Dónde se engancha: `resolve_tool`, el punto único por el que el agente convierte
cada `Tool` de su lista en una herramienta (lo llama `Agent._initialize` con el
primer mensaje). Filtrar la petición de `start_conversation` no bastaría: el
vendor resuelve un perfil guardado (`agent_profile_id`) ya dentro de esa llamada,
y una conversación que se reanuda desde disco no pasa por ella. Por `resolve_tool`
pasan las tres. La lista `tools` que devuelve `GET /api/conversations/{id}`
sigue mostrando lo que se pidió; lo que corre es lo registrado.
"""

import functools
import logging

_MARCA = "_mag_tolera_herramientas_no_registradas"
_REGISTRO = logging.getLogger("multiagentg.agent_server")


def herramientas_registradas() -> set[str]:
    """Los nombres que el agente sabe resolver: el registro y las integradas."""
    from openhands.sdk.tool import BUILT_IN_TOOL_CLASSES, list_registered_tools

    return set(list_registered_tools()) | set(BUILT_IN_TOOL_CLASSES)


def _tolerante(original):
    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        disponibles = herramientas_registradas()
        if tool_spec.name not in disponibles:
            _REGISTRO.warning(
                "La herramienta %r no está registrada en este servidor: se ignora "
                "y el agente arranca sin ella. Herramientas disponibles: %s",
                tool_spec.name,
                ", ".join(sorted(disponibles)),
            )
            return []
        return original(tool_spec, conv_state)

    setattr(resolve_tool, _MARCA, True)
    return resolve_tool


def instalar_tolerancia_de_herramientas() -> None:
    """Engancha `resolve_tool` del agente vendido (idempotente).

    El agente lo importa por nombre, así que se sustituye en el módulo donde se
    usa (`openhands.sdk.agent.base`) y no en el registro.
    """
    from openhands.sdk.agent import base

    if getattr(base.resolve_tool, _MARCA, False):
        return
    base.resolve_tool = _tolerante(base.resolve_tool)
