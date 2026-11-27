"""El servicio de automatizaciones vendido, en modo local, dentro de `mag server`.

Ver `servicio` (qué se monta y qué no), `ejecutor` y `backend` (las corridas),
`guiones` (qué se ejecuta), `politica` (corridas sin nadie delante) y `config`
(topes y configuración derivada del servidor). El plan completo está en
`docs/specs/005-automations/tasks-r1.md`.

Este `__init__` no importa nada pesado ni lo vendido: los módulos que lo importan
se cargan al pedirlos, después de que el servidor haya importado el SDK en su orden.
"""

from multiagentg.infrastructure.automatizaciones.config import (
    ConfigAutomatizaciones,
    ConfiguracionInvalida,
    Topes,
    WarmingConfig,
    activado,
)

__all__ = [
    "ConfigAutomatizaciones",
    "ConfiguracionInvalida",
    "Topes",
    "WarmingConfig",
    "activado",
]
