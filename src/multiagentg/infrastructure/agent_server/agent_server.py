# Montaje del agent-server (nuestro): loopback, auth nuestra y una sola
# base. api.py y __main__.py se leyeron y no se copian. Ver NOTICES.md.

"""Cablear el agent-server detrás de mag: loopback, auth nuestra, una sola base.

Nuestro, no es copia. Se leyó `openhands/agent_server/api.py` (710 líneas) y
`__main__.py` (el default de bind, 343 líneas) y no se corta nada de ellos:
importar el servidor vendido arrastra 421 módulos de `openhands`, 10 no parsean
en el 3.11 del taller, y copiar `api.py` dejaría un enlace al vendor (el corte
lo prohíbe) más `libtmux`. Su persistencia (1.686 líneas de almacenes de
fichero) sería una segunda base, y su auth —cabecera `X-Session-API-Key`,
cookie `oh_workspace_session_key`, lista de claves vacía deja pasar— no es la
nuestra. Aquí está la decisión que el criterio de aceptación pide. El árbol
vendido se queda vendido.

Tres decisiones, ninguna heredada:

- el bind es siempre `127.0.0.1`. En `__main__.py` del componente, si nadie pasa
  `--host` y hay auth, el default es `0.0.0.0`; un comodín explícito se
  permite. Aquí no, haya auth o no.
- la auth es la nuestra (loopback triple + bearer), siempre activa. La
  cabecera y la cookie del componente se reciben y se tiran: no autorizan.
- una sola base: el almacén que se le pasa, con su epoch y su cursor. No se
  abre otra URL, otro engine ni el directorio de persistencia del componente.
"""

import secrets
from typing import Protocol

from multiagentg.infrastructure.api.security import check_request_security

LOOPBACK_HOST = "127.0.0.1"
WILDCARD_HOSTS = ("0.0.0.0", "::", "[::]")
SESSION_API_KEY_HEADER = "X-Session-API-Key"
WORKSPACE_SESSION_COOKIE = "oh_workspace_session_key"
DEFAULT_PORT = 8082


class EpochStore(Protocol):
    """Lo único que el montaje pide del almacén: su identidad y su cursor."""

    @property
    def epoch(self) -> str: ...

    @property
    def cursor(self) -> int: ...


def resolve_bind_host(host: str | None, *, auth_enabled: bool) -> str:
    """Host de escucha. El del componente no se hereda.

    `auth_enabled` se acepta para que el llamante no pueda reintroducir el
    default del componente olvidando el argumento: True o False, el bind es el
    loopback. Un comodín o cualquier otra interfaz se rechaza.
    """
    if not isinstance(auth_enabled, bool):
        raise TypeError("auth_enabled must be a bool")
    if host in (None, "", LOOPBACK_HOST, "localhost", "::1"):
        return LOOPBACK_HOST
    kind = "wildcard" if host in WILDCARD_HOSTS else "host"
    raise ValueError(
        "The agent-server always binds 127.0.0.1 (refusing " + kind + " " + host + ")"
    )


class AgentServerMount:
    """La política con la que `mag server` arranca.

    No importa el servidor vendido. Recibe el almacén (una sola base), fija el
    bind y exige la auth nuestra. `database_url`, `engine` y `persistence_dir`
    existen para rechazar la segunda base, no para abrirla.
    """

    def __init__(
        self,
        store: EpochStore | None,
        *,
        host: str | None = None,
        port: int = DEFAULT_PORT,
        auth_token: str | None = None,
        auth_enabled: bool = True,
        database_url: str | None = None,
        engine: object | None = None,
        persistence_dir: object | None = None,
    ) -> None:
        if (
            database_url is not None
            or engine is not None
            or persistence_dir is not None
        ):
            raise ValueError(
                "una sola base de datos: epoch/cursor del almacén que se pasa, "
                "no sqlalchemy ni el almacén de ficheros del agent-server"
            )
        if store is None:
            raise ValueError("hace falta el almacén epoch/cursor")
        self.store: EpochStore = store
        self.host = resolve_bind_host(host, auth_enabled=auth_enabled)
        self.port = port
        self.auth_token = auth_token or secrets.token_urlsafe(32)
        # Siempre activa: el argumento no apaga la auth.
        self.auth_enabled = True

    @property
    def epoch(self) -> str:
        return self.store.epoch

    @property
    def cursor(self) -> int:
        return self.store.cursor

    def database_choice(self) -> str:
        """La base elegida: la nuestra, no la del componente."""
        return "epoch/cursor"

    def authorize(
        self,
        client_host: str | None,
        host_header: str | None,
        origin_header: str | None,
        authorization: str | None,
        *,
        session_api_key: str | None = None,
        workspace_cookie: str | None = None,
    ) -> None:
        """Bearer + loopback. La sesión del componente no cuenta, aunque coincida."""
        # Se reciben para que el llamante pueda pasar lo que el componente
        # aceptaba, y se tiran antes de decidir: no son credenciales aquí.
        del session_api_key, workspace_cookie
        check_request_security(
            client_host,
            host_header,
            origin_header,
            authorization,
            self.auth_token,
        )


def mount_for_mag(
    store: EpochStore,
    *,
    host: str | None,
    port: int,
    auth_token: str | None,
) -> AgentServerMount:
    """El montaje que usa `mag server`: auth siempre activa, una sola base."""
    return AgentServerMount(
        store,
        host=host,
        port=port,
        auth_token=auth_token,
        auth_enabled=True,
    )
