"""Punto de entrada del proceso de una corrida de automatización.

No se importa desde el servidor: el ejecutor lo lanza como guion
(`python lanzador.py <carpeta de la corrida>`) con el Python del propio producto y
`vendor/` en `PYTHONPATH`. Solo usa la biblioteca estándar hasta que prepara las
rutas.

Hace lo que `main.py` (el guion del producto que trae cada paquete) no puede
hacer solo:

- importa el SDK vendido en el orden que evita su ciclo de imports
  (`sdk.agent`, `sdk.event`, `sdk.llm`, `sdk.tool`); `main.py` empieza por
  `from openhands.sdk import Conversation`, que sin ese orden falla;
- da a conocer la acción de terminal del producto, que es la que el servidor
  nombra en los eventos de la conversación: sin ella la corrida no los puede
  leer y acaba en error aunque el agente termine su tarea (P-103);
- pone la carpeta de la corrida primero en `sys.path` (de ahí importa
  `finish_tool_hook`) y quita la del propio lanzador, y trabaja desde ella;
- ejecuta `main.py` como `__main__`.

Lo que sale por la salida estándar y de errores va al registro de la corrida.

Antes de ejecutar el guion, el proceso se marca como no volcable en Linux
(P-075): la corrida lleva en su entorno la clave con la que llama al servidor
(`SESSION_API_KEY`, `backend.build_env_vars`) y otro proceso del mismo usuario
—el agente, con un camino armado al ejecutar— no debería poder leerla de
`/proc/<pid>/environ`. Es la defensa que `mag server` ya aplica a sí mismo
(ADR-0046), aquí en el proceso que sí hereda esa variable.
"""

import importlib
import os
import runpy
import sys

try:  # `multiagentg` está en el path del producto; en un checkout se le añade.
    from multiagentg.infrastructure.proceso_privado import no_volcable
except ImportError:  # pragma: no cover - camino sin el paquete importable
    no_volcable = None

#: El orden que evita el ciclo del SDK vendido (medido al montar el servidor).
_ORDEN = (
    "openhands.sdk.agent",
    "openhands.sdk.event",
    "openhands.sdk.llm",
    "openhands.sdk.tool",
)


def preparar_rutas(carpeta: str) -> None:
    propia = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [
        ruta for ruta in sys.path if os.path.abspath(ruta or os.curdir) != propia
    ]
    sys.path.insert(0, carpeta)


def dar_a_conocer_la_accion_de_terminal() -> None:
    """Register the action the server writes in the events of the conversation.

    After the vendored SDK, whose class it extends. Without the package in the
    path there is nothing to register, as with `no_volcable`.
    """
    try:
        from multiagentg.infrastructure.terminal_action import extended_terminal_action
    except ImportError:  # pragma: no cover - camino sin el paquete importable
        return
    extended_terminal_action()


def principal(argumentos: list[str]) -> int:
    if len(argumentos) != 1:
        sys.stderr.write("uso: lanzador.py <carpeta de la corrida>\n")
        return 2
    carpeta = os.path.abspath(argumentos[0])
    guion = os.path.join(carpeta, "main.py")
    if not os.path.isfile(guion):
        sys.stderr.write(f"falta main.py en {carpeta}\n")
        return 2
    preparar_rutas(carpeta)
    os.chdir(carpeta)
    for modulo in _ORDEN:
        importlib.import_module(modulo)
    dar_a_conocer_la_accion_de_terminal()
    runpy.run_path(guion, run_name="__main__")
    return 0


if __name__ == "__main__":
    if no_volcable is not None:
        no_volcable()
    sys.exit(principal(sys.argv[1:]))
