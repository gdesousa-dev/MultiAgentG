"""Formato tras una escritura del agente, reutilizando `mag formato` (P-116).

`mag formato` era manual (`cli._run_formato`): tras cada edición el agente dejaba
el repo sucio y nadie lo formateaba hasta que alguien lo pidiera a mano. Aquí el
mismo formateador —`infrastructure.formato`, el que llama `mag formato`— corre
dentro del bucle, justo después de que una herramienta del agente escriba, sin
ninguna orden adicional.

Dónde se engancha y por qué ahí:

- El punto posterior del turno, `post_tool`, ya está modelado en
  `application.hooks` (`HOOKS`, `sentido_de_hook`) y lo decide hoy
  `gate_superficies` sobre los hooks de comando (`modo_de_hook("post_tool")`).
  El formato es una acción posterior más, así que se gobierna igual: en `allow`
  formatea y en `deny`, en `ask` o con un modo que no existe NO formatea —la
  escritura ya ocurrió y no se puede deshacer—. El modo por defecto de cada hook
  es `allow` (`mag_api.leer_hooks`), así que formatea salvo que alguien lo pare.
- El sitio real donde enganchar NO es el evento `PostToolUse` del vendido
  (`conversation_hooks.HookEventProcessor`): ese camino solo existe si la
  conversación trae una configuración de hooks —`local_conversation` crea el
  procesador solo con `final_hook_config`—, y aun con ella `_handle_post_tool_use`
  vuelve antes si no hay hooks `POST_TOOL_USE` configurados. Un formato colgado
  allí no correría en las conversaciones sin hooks, que son la mayoría. El sitio
  que corre SIEMPRE, con hooks o sin ellos, es `Agent._execute_action_event`: la
  puerta ya envuelve esta misma clase para `pre_tool`
  (`gate_ejecucion._envolver_agente`), y aquí se ejecuta cada herramienta del
  agente y se devuelve su observación. Se envuelve el original —la escritura ya
  pasó— y se formatea lo que cambió.

Qué se formatea:

- Solo lo que la edición tocó. Las rutas las saca `gate_ejecucion.rutas_editadas`
  (que es `_recursos_de`, lo que la puerta ya usa para decidir un `edit`): no hay
  una segunda lista de ficheros. El editor de ficheros y `apply_patch` escriben;
  `view`, `grep` y `glob` solo leen y no se formatean.
- Solo dentro de la carpeta de la conversación, y las rutas relativas son de ella
  (las de un parche siempre lo son), no de la carpeta en la que corre el servidor.
- Con `formato.formatear`, el mismo formateador de `mag formato`, que salta lo
  que no tiene herramienta y lo que está ignorado. Nunca se escribe un segundo
  formateador.

El formateo es silencioso y best-effort: no cambia la observación que el agente
recibe, y un fallo al formatear —un fichero que ruff no puede parsear, o una
ruta que el parche borró— se anota y se sigue: romper el bucle del agente sería
peor que dejarlo sin formatear.
"""

import functools
import logging
import os
from collections.abc import Iterator
from pathlib import Path

from multiagentg.application.command_gate import is_plan_file
from multiagentg.application.hooks import Efecto, sentido_de_hook
from multiagentg.infrastructure import formato
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    _directorio_de_trabajo,
    modo_de_hook,
    rutas_editadas,
)

logger = logging.getLogger(__name__)

_MARCA = "_mag_formato_tras_escritura"


def _in_the_plan_folder(path: str) -> bool:
    """Whether a written path is, or lands, in the folder of the `plan` profile.

    That profile may write any file there, and a formatter runs the configuration it
    finds next to the file it formats: formatting one would run what `plan` wrote.
    """
    folder = mag_api.plan_directory()
    named = (os.path.abspath(path), os.path.realpath(path))
    return any(is_plan_file(Path(name).as_posix(), folder) for name in named)


def _ficheros_escritos(action_event, carpeta: str | None) -> Iterator[Path]:
    """Where the paths of the action lead, inside the folder of the conversation.

    A relative path belongs to that folder: the server runs in another one, which
    may hold a file with the same name. Links are followed before deciding, and a
    file outside, or a conversation without a folder, gives nothing.
    """
    if not carpeta:
        return
    raiz = Path(carpeta).resolve()
    for ruta in rutas_editadas(action_event):
        try:
            fichero = (raiz / ruta).resolve()
        except OSError, ValueError:
            # A text that is no path: whoever wrote it has already said so.
            continue
        if fichero.is_relative_to(raiz):
            yield fichero


def _formatear_editadas(action_event, carpeta: str | None) -> None:
    """Formatea, una a una y en silencio, las rutas que esta acción escribió."""
    for ruta in _ficheros_escritos(action_event, carpeta):
        if not ruta.is_file() or _in_the_plan_folder(str(ruta)):
            # Un parche que borra o mueve deja la ruta sin fichero: no hay nada
            # que formatear, y avisar sería ruido.
            continue
        try:
            estado, detalle = formato.formatear(ruta)
        except Exception:
            # El formateo nunca rompe el bucle del agente (P-116).
            logger.exception("no se pudo formatear %s", ruta)
        else:
            if estado == "error":
                logger.warning("formato de %s: %s", ruta, detalle)


def _envolver_ejecucion(clase) -> None:
    """`_execute_action_event` formatea lo escrito tras ejecutar (idempotente)."""
    original = clase._execute_action_event
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _execute_action_event(self, conversation, action_event):
        eventos = original(self, conversation, action_event)
        sentido = sentido_de_hook("post_tool", modo_de_hook("post_tool"))
        if sentido.efecto is Efecto.PERMITIR:
            carpeta = _directorio_de_trabajo(getattr(conversation, "state", None))
            _formatear_editadas(action_event, carpeta)
        return eventos

    setattr(_execute_action_event, _MARCA, True)
    clase._execute_action_event = _execute_action_event


def instalar_formato_tras_escritura() -> None:
    """Engancha el formato tras la escritura en el agente vendido (idempotente).

    Se llama una vez desde `instalar_gate_ejecucion`. El vendor se importa aquí,
    igual que en `gate_superficies`, para que el módulo cargue y se pruebe sin
    tener el vendor delante.
    """
    from openhands.sdk.agent import Agent

    _envolver_ejecucion(Agent)
