"""El agent-server detrás de mag: loopback, auth nuestra, una sola base.

Monta openhands.agent_server.api + conversation_service +
event_service + persistence + sockets del servidor de agentes vendido
(vendor/) detrás de mag, con parches propios donde hacen falta. Importa el
vendor a propósito y en orden sdk.agent→llm→tool→event para evitar ciclo.

- bind siempre 127.0.0.1 (resolver host antes de ServerConfig)
- auth siempre activa (token nuestro, loopback, tiempo constante, .env nunca
  commiteado; sin modelo de cookies de sesión)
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
    AgentServerMount,
    EpochStore,
    create_app,
    create_app_for_mag,
    mount_for_mag,
    resolve_bind_host,
)
from multiagentg.infrastructure.agent_server.cookie_workspace import (
    WORKSPACE_SESSION_COOKIE,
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
