# Puerta del paquete agent_server (nuestra). El árbol vendido no se
# importa. Ver NOTICES.md.

"""El agent-server detrás de mag: loopback, auth nuestra, una sola base.

El árbol vendido (`openhands.agent_server`) no se importa. `mag server` arranca
con la decisión de este paquete: siempre en 127.0.0.1, con la auth nuestra, y
con el almacén epoch/cursor que ya tiene el proyecto.
"""

from multiagentg.infrastructure.agent_server.agent_server import (
    DEFAULT_PORT,
    LOOPBACK_HOST,
    SESSION_API_KEY_HEADER,
    WORKSPACE_SESSION_COOKIE,
    AgentServerMount,
    EpochStore,
    mount_for_mag,
    resolve_bind_host,
)

__all__ = [
    "DEFAULT_PORT",
    "LOOPBACK_HOST",
    "SESSION_API_KEY_HEADER",
    "WORKSPACE_SESSION_COOKIE",
    "AgentServerMount",
    "EpochStore",
    "mount_for_mag",
    "resolve_bind_host",
]
