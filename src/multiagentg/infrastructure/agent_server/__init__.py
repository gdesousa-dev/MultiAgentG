# Puerta del paquete agent_server: batch con política propia.
# vendor_wired declarado en modules.py (C11).

"""El agent-server detrás de mag: loopback, auth nuestra, una sola base.

batch: monta openhands.agent_server.api + conversation_service +
event_service + persistence + sockets detrás de mag, con parches propios
donde hacen falta. Importa vendor a propósito (vendor_wired) y en orden
sdk.agent→llm→tool→event para evitar ciclo.

- bind siempre 127.0.0.1 (resolver host antes de ServerConfig)
- auth siempre activa (token nuestro, loopback, tiempo constante, .env nunca
  commiteado; fuera modelo cookies componente)
- sin telemetría a terceros (exporter none, jamás entregar consent)
- persistencia: FileStore del vendido (ficheros JSON) convive con nuestro
  SqliteStore epoch/cursor; store/sqlite.py sigue siendo única BD SQL
- /api/* completo (Agent Canvas) + /v1/* OpenAI-compatible (LiteLLM)
"""

from multiagentg.infrastructure.agent_server.agent_server import (
    DEFAULT_PORT,
    LOOPBACK_HOST,
    SESSION_API_KEY_HEADER,
    VENDOR_AVAILABLE,
    WORKSPACE_SESSION_COOKIE,
    AgentServerMount,
    EpochStore,
    create_app,
    create_app_for_mag,
    mount_for_mag,
    resolve_bind_host,
)

__all__ = [
    "DEFAULT_PORT",
    "LOOPBACK_HOST",
    "SESSION_API_KEY_HEADER",
    "VENDOR_AVAILABLE",
    "WORKSPACE_SESSION_COOKIE",
    "AgentServerMount",
    "EpochStore",
    "create_app",
    "create_app_for_mag",
    "mount_for_mag",
    "resolve_bind_host",
]
