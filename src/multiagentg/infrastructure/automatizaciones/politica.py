"""Qué carpetas son de corridas sin nadie delante, y qué se hace allí.

Una corrida de automatización no tiene a nadie que conteste una confirmación: la
lanza el planificador o un botón y el agente trabaja solo. La puerta de ejecución
(`agent_server.gate_ejecucion`) decide cada acción del agente con los mismos
modos y reglas que en una conversación normal; lo único que cambia aquí es qué
pasa con lo que habría pedido confirmación:

- permitido sigue permitido y denegado sigue denegado (las mismas reglas);
- lo que pediría confirmación se **deniega** en el acto, con su motivo: el agente
  lo lee como un rechazo y sigue o termina, y la corrida no se queda esperando a
  nadie ni se salta la puerta.

Se identifica una corrida por su carpeta de trabajo: el servicio la crea bajo
`espacio/automation-runs/<id>` y la conversación del agente nace con esa carpeta
(`workspace.working_dir`), que no cambia durante la corrida. No se mira ninguna
etiqueta que ponga el cliente.
"""

import os
import threading
from pathlib import Path

#: El motivo que ve el agente (y el registro) cuando una acción se deniega.
MOTIVO_SIN_SUPERVISION = (
    "corrida de automatización sin nadie delante: esta acción pediría confirmación "
    "y no hay quien la dé, así que se deniega. Para que una automatización pueda "
    "hacerla, cambia el modo de permisos a «automatico» o añade una regla allow en "
    "permisos.toml"
)

_cerrojo = threading.Lock()
_raices: set[str] = set()


def normalizar_ruta(ruta: str | os.PathLike[str]) -> str:
    """La ruta resuelta y en minúsculas donde el sistema no distingue mayúsculas."""
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(ruta))))


def registrar_raiz_de_corridas(raiz: Path) -> None:
    """Declara una carpeta cuyo contenido son corridas sin supervisión."""
    with _cerrojo:
        _raices.add(normalizar_ruta(raiz))


def retirar_raiz_de_corridas(raiz: Path) -> None:
    with _cerrojo:
        _raices.discard(normalizar_ruta(raiz))


def es_espacio_de_corrida(ruta: str | os.PathLike[str] | None) -> bool:
    """True si `ruta` es la carpeta de una corrida (o está dentro de una raíz)."""
    if not ruta:
        return False
    with _cerrojo:
        raices = tuple(_raices)
    if not raices:
        return False
    candidata = normalizar_ruta(ruta)
    return any(
        candidata == raiz or candidata.startswith(raiz + os.sep) for raiz in raices
    )
