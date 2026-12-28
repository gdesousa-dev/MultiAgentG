"""Cablear el agent-server vendido detrás de mag (loopback y auth propias).

Tres decisiones propias del montaje:

- bind siempre 127.0.0.1. Con el arranque por defecto del servidor vendido, si
  nadie pasa --host y hay auth, se escucha en 0.0.0.0 y se permite un comodín
  explícito. Aquí no.
- auth siempre activa, la nuestra: token único, tiempo constante, .env nunca
  commiteado. Las rutas propias (/v1/*, /api/brains, /api/prefs...) piden Bearer
  y loopback (cliente, Host y Origin). Las /api/* y /sockets/* del servidor
  vendido piden ese mismo token en X-Session-API-Key (o en el primer mensaje del
  WebSocket), comparado en tiempo constante por `guardia.ClavesDeSesion`: la
  clave no entra por la URL de un WebSocket, el init diferido del vendor queda
  apagado y el CORS de las rutas del workspace es el del resto (solo loopback).
  Host y Origin ajenos se rechazan además en HTTP y en el apretón de manos
  (`guardia.HostOriginGuard`, P-059). Sin modelo de cookies de sesión propio.
- una sola base SQL nuestra (epoch/cursor). Lo vendido persiste en ficheros
  JSON (FileStore) y convive con SqliteStore.
- la sesión viva (P-118) en un registro propio, `sesion.json`, junto a lo que el
  servidor ya guarda: la conversación en la que está el usuario y la bandeja de
  confirmaciones pendientes, que es lo que hace que cerrar la app y volver a
  abrirla continúe en el mismo sitio. El token de sesión no está ahí.
- el emparejamiento (B-37) NO es un canal nuevo: es un enlace de un solo uso,
  de cinco minutos y solo de loopback (`emparejamiento.py`), que se canjea
  contra la cookie del espacio de trabajo que el producto ya acuña, con el
  token que el canal privado entregó. Sin `emparejar` no hay ruta nueva.

Montaje completo:

- Se monta api.py + conversation_service + event_service + persistence + sockets
  del servidor vendido (openhands-agent-server) detrás de mag, con parches
  propios.
- Superficie completa Agent Canvas /api/* (conversaciones, sockets eventos,
  bash, git, files, settings, server_info) + /v1/* OpenAI-compatible.
- Transporte multi-LLM vía LiteLLM: Arena, OpenAI-compatible remoto, local
  (Ollama, LM Studio, vLLM, llama.cpp, OpenRouter). base_url + modelo, nunca
  proveedor hardcodeado; informe dice qué modelo respondió.
- Telemetría ninguna a terceros. Vendido arranca sin consent (sink apagado) y
  wiring jamás lo entrega; y el `pwsh` del agente hereda el opt-out de PowerShell 7.
- Importar vendor en el orden sdk.agent → sdk.llm → sdk.tool → sdk.event antes
  de tocar agent_server.* para evitar ciclo tool→security→event→llm→tool,
  medido 2026-09-21.
- _create_fastapi_instance pide version("openhands-agent-server") → título y
  versión propios (nuestro __version__).
- Taller 3.11 no puede importar 3.12+ (PEP 695 en sdk/utils/paging.py): integración
  real se verifica en CI 3.14, con tests fuera de tests/multiagentg/. En taller,
  módulo importable sin vendor, política verificable.
"""

import asyncio
import contextlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import Protocol

from multiagentg.infrastructure.agent_server import (
    entorno_servidor,
    relevo,
    sesion_viva,
)
from multiagentg.infrastructure.agent_server.cookie_workspace import (
    HardenedWorkspaceCookie,
)
from multiagentg.infrastructure.agent_server.guardia import (
    ClavesDeSesion,
    HostOriginGuard,
    SinClaveEnLaUrl,
    instalar_filtro_de_logs,
)
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
)
from multiagentg.infrastructure.automatizaciones import ConfigAutomatizaciones

LOOPBACK_HOST = "127.0.0.1"
WILDCARD_HOSTS = ("0.0.0.0", "::", "[::]")
SESSION_API_KEY_HEADER = "X-Session-API-Key"
DEFAULT_PORT = 8082


def resolve_bind_host(host: str | None, *, auth_enabled: bool) -> str:
    """Host de escucha. El del servidor vendido no se hereda.

    auth_enabled se acepta para que el llamante no pueda reintroducir el
    default del servidor vendido olvidando el argumento: True o False, el bind
    es el loopback. Un comodín o cualquier otra interfaz se rechaza.
    """
    if not isinstance(auth_enabled, bool):
        raise TypeError("auth_enabled must be a bool")
    if host in (None, "", LOOPBACK_HOST, "localhost", "::1"):
        return LOOPBACK_HOST
    kind = "wildcard" if host in WILDCARD_HOSTS else "host"
    raise ValueError(
        "The agent-server always binds 127.0.0.1 (refusing " + kind + " " + host + ")"
    )


class EpochStore(Protocol):
    """Lo único que el montaje pide del almacén: su identidad y su cursor."""

    @property
    def epoch(self) -> str: ...

    @property
    def cursor(self) -> int: ...


class AgentServerMount:
    """La política con la que mag server arranca.

    No importa el servidor vendido en __init__ (lazy). Recibe el almacén (una
    sola base), fija el bind y exige la auth nuestra. database_url, engine y
    persistence_dir existen para rechazar la segunda base, no para abrirla.

    Este montaje convive con FileStore del vendido (ficheros JSON)
    — SqliteStore sigue siendo la única BD SQL.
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
        self.auth_enabled = True

    @property
    def epoch(self) -> str:
        return self.store.epoch

    @property
    def cursor(self) -> int:
        return self.store.cursor

    def database_choice(self) -> str:
        """La base elegida: la nuestra, no la del servidor vendido."""
        return "epoch/cursor"


def mount_for_mag(
    store: EpochStore,
    *,
    host: str | None,
    port: int,
    auth_token: str | None,
) -> AgentServerMount:
    """El montaje que usa mag server: auth siempre activa, una sola base."""
    return AgentServerMount(
        store,
        host=host,
        port=port,
        auth_token=auth_token,
        auth_enabled=True,
    )


# LiteLLM, al importarse, descarga de GitHub el catálogo de precios de modelos y
# otras dos listas, salvo que se le pida usar las que trae. Eso es una petición a
# un tercero (con la dirección IP del usuario) cada vez que arranca el servidor:
# contra la decisión de cero telemetría. Se fuerza antes de que nada importe
# litellm (el vendor lo hace en el bloque de abajo) y no se respeta lo que haya.
for _variable in (
    "LITELLM_LOCAL_MODEL_COST_MAP",
    "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS",
):
    os.environ[_variable] = "True"

VENDOR_AVAILABLE: bool = False
_vendor_error: str | None = None

try:
    import openhands.sdk.agent
    import openhands.sdk.event
    import openhands.sdk.llm
    import openhands.sdk.tool  # noqa: F401
    from openhands.agent_server.api import (
        _add_api_routes as _vendor_add_api_routes,
    )
    from openhands.agent_server.api import (
        _add_exception_handlers as _vendor_add_exception_handlers,
    )
    from openhands.agent_server.api import (
        _get_root_path as _vendor_get_root_path,
    )
    from openhands.agent_server.api import (
        api_lifespan as _vendor_api_lifespan,
    )
    from openhands.agent_server.api import (
        create_conversation_registry as _vendor_create_registry,
    )
    from openhands.agent_server.config import Config as VendorConfig
    from openhands.agent_server.config import load_config as vendor_load_config
    from openhands.agent_server.middleware import (
        LocalhostCORSMiddleware as VendorCORS,
    )

    VENDOR_AVAILABLE = True
except Exception as exc:
    _vendor_error = f"{type(exc).__name__}: {exc}"
    VENDOR_AVAILABLE = False


def _sin_telemetria_de_powershell() -> None:
    """Apaga la telemetría de PowerShell 7 para el shell del agente (P-074).

    En Windows la terminal del agente prefiere `pwsh` a `powershell`, y PowerShell 7
    manda telemetría salvo que `POWERSHELL_TELEMETRY_OPTOUT` valga 1, true o yes
    (con «0» o vacía sigue encendida, por eso se fuerza en vez de respetar lo que
    haya). El vendor construye el entorno de su terminal y el de las órdenes de
    bash copiando el del proceso (`sanitized_env`), así que basta con fijarlo aquí:
    sin parchear más el vendor. Windows PowerShell 5.1 no tiene esa telemetría.
    """
    os.environ["POWERSHELL_TELEMETRY_OPTOUT"] = "1"


def _get_version() -> str:
    """La versión del producto: la misma que `mag version` (P-037)."""
    from multiagentg import __version__

    return __version__


def _ensure_auth_token(token: str | None) -> str:
    """The session token of this instance, always one: the given one or a new one.

    P-075: the token no longer has a fallback in the state's `.env` nor in the
    environment. It arrives by the private channel (`infrastructure/canal_token.py`),
    and an app built by hand without one mints its own rather than adopting a
    secret that is lying around somewhere.
    """
    if token and token.strip():
        return token.strip()
    return secrets.token_urlsafe(32)


def _ensure_approval_token(approval: str | None, session: str) -> str:
    """The approval credential of this instance: the given one or a new one.

    Never the session token: if the launcher offered the same string, it gets a
    fresh one instead, so the two credentials cannot collapse into one (the
    owner asked for a credential *distinct* from the general token).
    """
    credencial = approval.strip() if approval else ""
    if not credencial or credencial == session:
        return secrets.token_urlsafe(32)
    return credencial


def _invalidar_aprobacion_al_cerrar(app) -> None:
    """P-075: on close, nothing answers to the approval credential any more.

    It lives in `app.state` and nowhere else, so closing the process already
    kills it. This makes it explicit and testable: after the shutdown the state
    has no credential, and the routes and the middleware read it from there at
    request time, not from a closure.
    """

    def olvidar() -> None:
        app.state.__dict__["approval_token"] = None

    app.router.add_event_handler("shutdown", olvidar)


def _build_vendor_config(
    *,
    auth_token: str,
    conversations_path: Path | None = None,
    workspace_path: Path | None = None,
) -> "VendorConfig":
    try:
        base = vendor_load_config()
    except Exception:
        base = VendorConfig()
    data: dict = {}
    data["session_api_keys"] = [auth_token]
    try:
        from openhands.agent_server.config import TelemetrySpec

        data["telemetry"] = TelemetrySpec(exporter="none")
    except Exception:
        pass
    if conversations_path is not None:
        data["conversations_path"] = conversations_path
    if workspace_path is not None:
        data["workspace_path"] = workspace_path
    if conversations_path is not None:
        data["bash_events_dir"] = conversations_path.parent / "bash_events"
        # Los worktrees de las conversaciones con `worktree: true`: por defecto
        # el vendor usa /tmp/conversation-worktrees, fija, compartida y fuera
        # de --data-dir.
        data["conversation_worktree_root"] = conversations_path.parent / "worktrees"
    # static_files_path NO se pasa al vendido: su montaje no tiene fallback
    # SPA (html=True) y su / redirigiría. Lo montamos nosotros después.
    try:
        return base.model_copy(update=data)
    except Exception:
        return VendorConfig(session_api_keys=[auth_token])


def _blindar_config(vendor_config: "VendorConfig", token: str) -> "VendorConfig":
    """Copia de la config del vendor con la auth que `mag` garantiza (P-020).

    - `session_api_keys` pasa a `ClavesDeSesion([token])`: el `in` con que el
      vendor autentica (HTTP y WebSocket) compara en tiempo constante, y la lista
      no puede quedar vacía (vacía, el vendor deja pasar a todos).
    - `deferred_init` se apaga: con `OH_DEFERRED_INIT=true` el vendor monta
      `POST /api/init`, que sin `secret_key` (mag no la fija) acepta a cualquiera
      y puede cambiar rutas, variables de entorno y webhooks. `mag` no tiene
      orquestador que entregue esa config.
    """
    return vendor_config.model_copy(
        update={"session_api_keys": ClavesDeSesion([token]), "deferred_init": False}
    )


def _sin_precarga_de_herramientas(vendor_config: "VendorConfig") -> "VendorConfig":
    """Apaga la precarga de herramientas del vendor (P-028).

    Esa precarga arranca el navegador del agente (paquete `browser_use` y su
    Chromium), que el producto no trae. Lo demás que hace, construir los tipos de
    acción de cada herramienta, son 35 clases en 0,035 s y se repite solo al
    crear la primera conversación. Se fuerza aquí para que ni el entorno
    (`OH_PRELOAD_TOOLS`) ni el fichero de configuración del vendor la reactiven.
    """
    return vendor_config.model_copy(update={"preload_tools": False})


def _sin_servidor_vscode(vendor_config: "VendorConfig") -> "VendorConfig":
    """Apaga el servidor VS Code del vendor (P-052).

    `Config.enable_vscode` vale True por defecto. Sin su binario, cada arranque
    registraba dos advertencias de fallo; con él, el vendor lo lanza con
    `--host 0.0.0.0` y `create_subprocess_shell`, contra la decisión de escuchar
    solo en 127.0.0.1, y usa la clave de sesión como token de conexión, que
    `GET /api/vscode/url` devolvía en la URL. `mag` no ofrece editor: se fuerza
    aquí, sobre la config final, para que ni el entorno (`OH_ENABLE_VSCODE`), ni
    el fichero de configuración del vendor, ni una config que llegue ya hecha lo
    reactiven. El canvas lo trata bien: `/api/vscode/status` responde
    `enabled: false` y la interfaz oculta el botón.
    """
    return vendor_config.model_copy(update={"enable_vscode": False})


def _fijar_config_vendor(vendor_config: "VendorConfig") -> None:
    """Hace de `vendor_config` la config global del vendor (P-027).

    El vendor construye sus servicios con `get_default_config()` y no con
    `app.state.config`, y `sockets.py` los crea ya al importarse con rutas
    relativas al cwd. Se fija la global y se vacían los singletons para que el
    lifespan los reconstruya con la config de `mag`; es lo mismo que hace el
    propio vendor al recibir `POST /api/init`.
    """
    import openhands.agent_server.bash_service as bash_vendor
    import openhands.agent_server.config as config_vendor
    import openhands.agent_server.conversation_service as conversaciones_vendor
    from openhands.agent_server.persistence import reset_stores

    config_vendor._default_config = vendor_config
    conversaciones_vendor._conversation_service = None
    bash_vendor._bash_event_service = None
    reset_stores()


#: The LLM calls run in the pool of `brain_gateway` (P-057): the same pool for
#: every /v1 and /brain/v1 call, so the event loop keeps answering.


def _check_bearer_or_401(request, token) -> None:
    """Bearer + loopback nuestros o 401/403 (compartido v1 + brains)."""
    from fastapi import HTTPException

    from multiagentg.infrastructure.api import aprobacion

    auth = request.headers.get("authorization")
    presented = aprobacion.credential(request.headers)
    veredicto = aprobacion.verdict(
        presented,
        request.url.path,
        token,
        getattr(request.app.state, "approval_token", None),
    )
    if veredicto == aprobacion.OUT_OF_SCOPE:
        # P-075: una credencial válida de este servidor, usada donde no le
        # corresponde: 403 por alcance, no 401 por token equivocado.
        raise HTTPException(status_code=403, detail=aprobacion.SCOPE_MESSAGE)
    # B-35: una clave con permiso es la tercera credencial que esta puerta
    # admite, y no es un segundo token de sesión: es una de alcance menor, con
    # nombre, ámbito, fecha y presupuesto, que resuelve a una clave concreta
    # (`agent_server/puerta_de_claves.py`). Cuando la petición la trae, la
    # clave se deja en el estado de la petición: es lo que /v1 lee para saber a
    # qué identidad se atribuye el dinero de la llamada. Si la credencial no
    # lleva la marca de una clave nuestra, `autorizar` contesta None y la
    # comprobación de siempre sigue siendo la que decide.
    if veredicto == "":
        clave = _autorizar_clave(request, presented)
        if clave is not None:
            request.state.clave = clave
            return
    try:
        check_request_security(
            request.client.host if request.client else None,
            request.headers.get("host"),
            request.headers.get("origin"),
            auth,
            token,
        )
    except SecurityError as e:
        # Solo el rechazo de la comprobación es un 401/403. Cualquier otra
        # excepción es un fallo nuestro y no se vuelca como texto al cliente.
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e


def _autorizar_clave(request, presented: str | None):
    """La clave con permiso que autoriza esta petición, o None (B-35).

    El rechazo de `puerta_de_claves` ya trae su 401 o su 403 con el motivo: aquí
    solo se convierte en la respuesta HTTP que esta puerta contesta siempre. Que
    el registro se lea en cada petición es lo que hace que una clave revocada
    muera en la siguiente, no en el siguiente rearranque.
    """
    from fastapi import HTTPException

    from multiagentg.infrastructure.agent_server import puerta_de_claves

    try:
        return puerta_de_claves.autorizar(
            request.headers,
            request.client.host if request.client else None,
            request.url.path,
            request.method,
            presented,
        )
    except SecurityError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e


_METODOS_CON_CUERPO = frozenset({"POST", "PUT", "PATCH", "DELETE"})


async def _drenar_cuerpo(receive) -> None:
    """Consume raw frames without parsing them, so an early refusal is not a TCP reset."""
    while True:
        mensaje = await receive()
        if not mensaje.get("more_body", False):
            return


class _AuthAntesDelCuerpo:
    """Middleware ASGI: Bearer + loopback en las rutas propias con cuerpo.

    FastAPI valida el cuerpo JSON antes de entrar al handler, donde está
    `_check_bearer_or_401`: sin token, un cuerpo incompleto devolvía un 422 con
    el esquema de la ruta a quien no podía verla (medido: 8 de las 20 rutas
    propias con cuerpo). Aquí la misma comprobación va antes; la de dentro del
    handler sigue como segunda capa. Solo mira las rutas que se le pasan (las
    propias), nunca las del vendor, que autentican con su clave de sesión.

    La credencial de aprobación (P-075) se mira aquí para las rutas propias con
    cuerpo —es la comprobación más temprana, antes de validar el cuerpo—, y en
    los dos grupos de rutas que la admiten (`gate_ejecucion` y `/api/modos`).
    El estado del servidor se lee en cada petición, no al construir el
    middleware: la credencial se olvida al cerrar y eso tiene que notarse sin
    reiniciar nada.
    """

    def __init__(self, app, rutas: list, token: str) -> None:
        self.app = app
        # La misma lista que rellena `_registrar_rutas_propias` tras registrar:
        # el middleware se añade antes que las rutas para quedar por dentro del
        # tope de cuerpo (Starlette pone fuera el último que se añade).
        self.rutas = rutas
        self.token = token

    def _es_propia(self, scope) -> bool:
        from starlette.routing import Match

        return any(ruta.matches(scope)[0] is Match.FULL for ruta in self.rutas)

    def _aprobacion(self, scope):
        estado = scope.get("app")
        return getattr(getattr(estado, "state", None), "approval_token", None)

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") in _METODOS_CON_CUERPO
            and self._es_propia(scope)
        ):
            from fastapi.responses import JSONResponse
            from starlette.datastructures import Headers

            from multiagentg.infrastructure.api import aprobacion

            cabeceras = Headers(scope=scope)
            cliente = scope.get("client")
            ruta = scope.get("path", "")
            veredicto = aprobacion.verdict(
                aprobacion.credential(cabeceras),
                ruta,
                self.token,
                self._aprobacion(scope),
            )
            rechazo: tuple[int, str] | None = None
            if veredicto == aprobacion.OUT_OF_SCOPE:
                # The approval credential outside its routes: a refusal for
                # scope, here and not in the handler, so it cannot be reached
                # by any other route with a body.
                rechazo = (403, aprobacion.SCOPE_MESSAGE)
            elif veredicto != aprobacion.APPROVAL:
                # B-35: the same third credential the check inside the handler
                # admits, decided here too --this is the earliest check, before
                # the body is validated-- so a route with a body cannot be
                # reached with a key whose scope does not cover it. `autorizar`
                # answers None when the credential is not one of our keys, and
                # then the usual check is the one that decides. The key it
                # answers is left in the scope's state, which is where the
                # handler's `request.state` reads from.
                from multiagentg.infrastructure.agent_server import puerta_de_claves

                clave = None
                try:
                    clave = puerta_de_claves.autorizar(
                        cabeceras,
                        cliente[0] if cliente else None,
                        ruta,
                        scope.get("method", ""),
                        aprobacion.credential(cabeceras),
                    )
                except SecurityError as e:
                    rechazo = (e.status_code, e.detail)
                if rechazo is None and clave is not None:
                    scope.setdefault("state", {})["clave"] = clave
                if rechazo is None and clave is None:
                    try:
                        check_request_security(
                            cliente[0] if cliente else None,
                            cabeceras.get("host"),
                            cabeceras.get("origin"),
                            cabeceras.get("authorization"),
                            self.token,
                        )
                    except SecurityError as e:
                        rechazo = (e.status_code, e.detail)
            if rechazo is not None:
                # Do not close with unread request bytes: Windows can turn that
                # into WinError 10053/10054 instead of the intended 401/403.
                # The outer LimiteCuerpo still enforces its 32 MiB cap here.
                await _drenar_cuerpo(receive)
                respuesta = JSONResponse({"detail": rechazo[1]}, status_code=rechazo[0])
                await respuesta(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _registrar_rutas_propias(
    app,
    token: str,
    conversations_path,
    sesion=None,
    *,
    automatizaciones_montadas: bool = False,
    workspace_path=None,
) -> None:
    """/v1, cerebros, `mag_api`, la sesión, export/import, referencias y automatizaciones.

    Las primeras llevan su auth (Bearer nuestro + loopback) antes que el cuerpo;
    las de export/import (P-113), las de referencias (P-127), las de plugins
    (P-122) y las de automatizaciones (P-103) se registran al final y se
    autentican con la credencial de la superficie de conversaciones, que es la que
    tienen sus clientes.

    `automatizaciones_montadas` dice si el servicio de automatizaciones va montado
    en esta app: solo entonces cuelga su superficie propia (`/api/automatizaciones`),
    porque sin servicio no hay nada que gestionar y la respuesta honesta es la de
    no estar, no una ruta que conteste 500.
    """
    from multiagentg.infrastructure.agent_server.diagnostics_route import (
        register as register_diagnostics,
    )
    from multiagentg.infrastructure.agent_server.mag_api import register_mag_api
    from multiagentg.infrastructure.agent_server.sesion_viva import registrar_rutas

    propias: list = []
    # Primero el middleware y luego las rutas: `register_mag_api` añade el tope
    # de cuerpo, que así queda por fuera y responde 413 antes que la auth.
    app.add_middleware(_AuthAntesDelCuerpo, rutas=propias, token=token)
    antes = len(app.router.routes)
    _register_brain_v1_routes(
        app, token, _db_junto_a(conversations_path), workspace_path=workspace_path
    )
    _register_brains_routes(app, token)
    register_mag_api(app, token)
    register_diagnostics(app, token)
    if sesion is not None:
        registrar_rutas(app, token, sesion)
    propias.extend(app.router.routes[antes:])
    # P-113: export/import de una conversación. Van después de `propias` a
    # propósito: se autentican solas (clave de sesión o Bearer, como toda la
    # superficie de `/api/conversations/`) y leen el cuerpo crudo, así que el
    # middleware de Bearer-antes-del-cuerpo no debe rechazar a quien llama con
    # la clave de sesión del vendor.
    from multiagentg.infrastructure.agent_server.exportacion import (
        registrar_rutas as _registrar_exportacion,
    )

    _registrar_exportacion(app, token, conversations_path)
    # P-127: las referencias de una conversación. El mismo sitio y la misma
    # credencial que la exportación: cuelgan de `/api/conversations/`, que es
    # donde hablan los clientes de esa superficie, y leen el cuerpo crudo, así
    # que el middleware de Bearer-antes-del-cuerpo tampoco debe rechazar a
    # quien llama con la clave de sesión del vendor.
    from multiagentg.infrastructure.agent_server.references import (
        registrar_rutas as _registrar_referencias,
    )

    _registrar_referencias(app, token, conversations_path)
    # P-122: los plugins que el manifiesto declara. El mismo sitio y la misma
    # credencial que la exportación y las referencias: se autentican solas
    # (clave de sesión o Bearer, más loopback), así que el middleware de
    # Bearer-antes-del-cuerpo tampoco debe rechazar a quien llama con la clave
    # de sesión del vendor. No cuelgan de una conversación: viven en el
    # directorio de estado, así que no hace falta saber dónde están las
    # conversaciones. The session is passed for the workspace in use, whose
    # `.opencode/plugins/` is discovered too. La credencial se le pasa desde aquí porque el paquete de
    # plugins cuelga de este componente: importarla al revés cerraría un ciclo
    # entre componentes (R5 de `mag capas`).
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        autenticar_peticion,
    )
    from multiagentg.infrastructure.plugins.superficie import (
        registrar_rutas as _registrar_plugins,
    )

    _registrar_plugins(app, token, autenticar_peticion, sesion)
    # P-103: la superficie propia de las automatizaciones. El mismo sitio y la
    # misma credencial que la exportación, las referencias y los plugins: se
    # autentica sola (clave de sesión o Bearer, más loopback), así que el
    # middleware de Bearer-antes-del-cuerpo tampoco debe rechazar a quien llama
    # con la clave de sesión del vendor. No cuelga de una conversación: su proyección
    # vive en el directorio de estado, así que no hace falta saber dónde están las
    # conversaciones. Solo se cuelga con el servicio montado: sin él no hay nada
    # que gestionar y la respuesta honesta es no estar, no una ruta que falle.
    # Los helper de TOML y el directorio de estado se le pasan desde aquí porque el
    # paquete de automatizaciones cuelga de este componente: importar `mag_api` al
    # revés cerraría un ciclo entre componentes (R5 de `mag capas`).
    if automatizaciones_montadas:
        from multiagentg.infrastructure.agent_server.mag_api import (
            _base,
            _guardar_toml,
            _leer_toml,
        )
        from multiagentg.infrastructure.automatizaciones.superficie import (
            registrar_rutas as _registrar_automatizaciones,
        )

        _registrar_automatizaciones(
            app,
            token,
            autenticar_peticion,
            carpeta=_base,
            leer_toml=_leer_toml,
            guardar_toml=_guardar_toml,
        )


def _registrar_emparejamiento(app, token: str, *, emparejar: bool):
    """La superficie de emparejamiento (B-37), o None si no se pidió.

    Va en las dos ramas de `create_app` —con y sin vendor— porque es una ruta
    nuestra: no cuelga del servidor vendido y no lo necesita. El registro se
    devuelve para que quede en `app.state` y `mag pair` pueda emitir el enlace
    con el puerto por el que se sirve de verdad.
    """
    from multiagentg.infrastructure.agent_server.emparejamiento import (
        Emparejamiento,
        registrar_rutas,
    )

    if not emparejar:
        return None
    pareja = Emparejamiento()
    registrar_rutas(app, token, pareja)
    return pareja


def _db_junto_a(conversations_path) -> Path | None:
    """mag.db vive junto a conversations/; None si no se sabe dónde."""
    if conversations_path is None:
        return None
    return Path(conversations_path).parent / "mag.db"


def _register_brain_v1_routes(app, token, db_path=None, workspace_path=None):
    """Registers the own brain routes: /v1 and /brain/v1, with our auth.

    Same function in both branches of create_app (the stub without vendor and
    the full server with it): in the vendor branch it is called BEFORE
    _vendor_add_api_routes so it wins the match by registration order.
    db_path activates the persisted ledger (phase B); without it, memory only.
    workspace_path is the working directory the server started with (B-34):
    it identifies the "workspace" level of the monthly budget. A /v1 request
    is not a conversation, so it brings no cwd of its own: the workspace is
    this one, and the `.mag/` layer of a project does not apply here.

    /v1 keeps its two legacy routes with their exact contract (models and
    chat); /brain/v1 mounts the same execution pipeline for the harness
    protocols (spec 039) and model discovery with the declared context
    window. The pipeline itself lives in `brain_gateway`.
    """
    from fastapi import HTTPException, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse, Response
    from fastapi.routing import APIRoute
    from pydantic import BaseModel, Field, ValidationError

    from multiagentg.application.brain_routing.transport import RequestOptions
    from multiagentg.infrastructure.agent_server.brain_gateway import (
        BrainGateway,
        BrainRequest,
        tool_calls_v1,
    )
    from multiagentg.infrastructure.agent_server.harness_protocols import (
        UnsupportedRequest,
        UpstreamProtocolError,
        anthropic_response,
        anthropic_sse,
        bounded,
        responses_response,
        responses_sse,
        translate_anthropic,
        translate_responses,
    )

    gateway = BrainGateway(app, token, db_path, workspace_path)

    class ChatCompletionRequest(BaseModel):
        model: str | None = None
        # content admits text or OpenAI blocks (text, image_url...): they are
        # forwarded as they are to the transport (LiteLLM understands them).
        messages: list[dict[str, object]]
        # As in the OpenAI API: only `true` asks for SSE; missing or null is false.
        stream: bool | None = None
        # Tools the model may call, in the OpenAI schema (P-066). Without them
        # the request is the one of always.
        tools: list[dict[str, object]] | None = None

    class BrainChatCompletionRequest(ChatCompletionRequest):
        """The /brain/v1 chat body: the legacy fields plus generation options.

        R4: all of them optional. The requested output cap can only lower the
        profile's declared one, and omitting every field is the legacy call.
        """

        max_tokens: int | None = Field(default=None, gt=0)
        temperature: float | None = None
        top_p: float | None = None
        reasoning_effort: str | None = None
        tool_choice: object | None = None
        parallel_tool_calls: bool | None = None

    def _require_bearer(request: Request) -> None:
        _check_bearer_or_401(request, token)

    @app.get("/v1/models")
    async def v1_models(request: Request):
        _require_bearer(request)
        return gateway.modelos()

    @app.get("/brain/v1/models")
    async def brain_v1_models(request: Request):
        _require_bearer(request)
        return gateway.modelos(context_window=True)

    @app.get("/api/uso/v1")
    async def uso_de_v1(request: Request):
        """Lo que cada perfil ha contestado por `/v1` y el tope que lo acota.

        Es la contabilidad que la decisión del owner pide centralizar: con
        `/v1` como puerta única, lo que el agente gasta se lee aquí. `perfiles`
        lleva por perfil las llamadas, el último modelo, los tokens que el
        proveedor contó (campo a campo, sin sumar lo que no se contó) y el
        dinero, que solo aparece si el perfil declara un precio; `llamadas` es
        cada llamada con sus tokens, y `totales` la suma de todas. Sin tope
        escrito, `tope` es null y ninguna llamada se frena.

        La contabilidad por conversación no está aquí sino donde el servidor
        vendido la guarda ya (el `stats` de cada conversación, que la interfaz
        enseña): esta ruta es lo que la puerta `/v1` vio, por perfil.
        """
        _require_bearer(request)
        return {
            "tope": gateway.uso.maximo,
            "perfiles": gateway.uso.resumen(),
            "llamadas": gateway.uso.llamadas(),
            "totales": gateway.uso.totales(),
        }

    @app.post("/v1/chat/completions")
    async def v1_chat_completions(request: Request, body: ChatCompletionRequest):
        return await _chat(request, body)

    class _SchemaRefusalCut(APIRoute):
        """The typed body's 422, cut like every other harness refusal.

        FastAPI's own answer repeats the rejected input, whatever its size.
        """

        def get_route_handler(self):
            manejar = super().get_route_handler()

            async def acotado(request: Request):
                try:
                    return await manejar(request)
                except RequestValidationError as e:
                    return JSONResponse(
                        {"detail": _validation_detail(e)}, status_code=422
                    )

            return acotado

    async def brain_v1_chat_completions(
        request: Request, body: BrainChatCompletionRequest
    ):
        return await _chat(
            request,
            body,
            options=RequestOptions(
                max_tokens=body.max_tokens,
                temperature=body.temperature,
                top_p=body.top_p,
                reasoning_effort=body.reasoning_effort,
                tool_choice=body.tool_choice,
                parallel_tool_calls=body.parallel_tool_calls,
            ),
            harness=True,
        )

    app.router.add_api_route(
        "/brain/v1/chat/completions",
        brain_v1_chat_completions,
        methods=["POST"],
        route_class_override=_SchemaRefusalCut,
    )

    async def _chat(
        request: Request,
        body: ChatCompletionRequest,
        *,
        options: RequestOptions | None = None,
        harness: bool = False,
    ):
        _require_bearer(request)
        if options is not None and options.is_empty():
            # Nothing was requested: the legacy call, without even the argument.
            options = None
        respuesta = await gateway.ejecutar(
            request,
            BrainRequest(
                messages=body.messages,
                model=body.model,
                tools=body.tools,
                options=options,
            ),
            harness=harness,
        )
        result = respuesta.result
        routed_via = respuesta.routed_via

        completion = {
            "id": "chatcmpl-" + secrets.token_hex(8),
            "created": int(time.time()),
            "model": result.responded_model,
        }
        # P-115: el uso del proveedor viaja en la respuesta, como en la API
        # OpenAI. Lo que el proveedor no contó no se escribe: sin uso no hay
        # campo, y un campo a medio llenar vale más que una suma inventada.
        if result.usage is not None and result.usage.payload():
            completion["usage"] = result.usage.payload()
        # Las llamadas nativas viajan en `message.tool_calls`, como en la API
        # OpenAI (P-066): no como texto dentro de `content`.
        llamadas = tool_calls_v1(result.tool_calls)
        mensaje = {"role": "assistant", "content": result.text}
        if llamadas:
            mensaje["tool_calls"] = llamadas
        if not body.stream:
            return JSONResponse(
                {
                    **completion,
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": mensaje,
                            "finish_reason": "tool_calls" if llamadas else "stop",
                        }
                    ],
                },
                headers=routed_via,
            )
        delta = {"role": "assistant", "content": result.text}
        if llamadas:
            delta["tool_calls"] = llamadas
        chunk = {
            **completion,
            "object": "chat.completion.chunk",
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": "tool_calls" if llamadas else "stop",
                }
            ],
        }
        # OpenAI streaming carries usage after the finish chunk, in its own
        # choices-empty chunk. LiteLLM drops usage attached to the finish chunk
        # while rebuilding the response and otherwise estimates the tokens.
        chunk.pop("usage", None)
        eventos = [chunk]
        if "usage" in completion:
            eventos.append(
                {**completion, "object": "chat.completion.chunk", "choices": []}
            )
        sse = "".join("data: " + json.dumps(evento) + "\n\n" for evento in eventos)
        sse += "data: [DONE]\n\n"
        return Response(content=sse, media_type="text/event-stream", headers=routed_via)

    async def _json_body(request: Request) -> dict[str, object]:
        """The raw JSON object of the request, or the safe 400 of a bad body.

        The protocol routes read the body themselves so their validation --with
        its own closed field policy-- happens AFTER the session check, which is
        what R2 and R3 require; a FastAPI-typed body would validate first.
        """
        try:
            cuerpo = await request.json()
        except ValueError as e:
            raise HTTPException(status_code=400, detail="el cuerpo no es JSON") from e
        if not isinstance(cuerpo, dict):
            raise HTTPException(
                status_code=400, detail="el cuerpo no es un objeto JSON"
            )
        return cuerpo

    def _validation_detail(
        error: ValidationError | RequestValidationError,
    ) -> list[dict[str, object]]:
        """What is wrong and where, without echoing the input back.

        The input of a validation error can carry message content, image data
        or tool arguments: the location and the message are enough to fix the
        request, and the route never returns a credential or a payload. An
        unknown key or a block tag is caller text of any length, and there can
        be any number of them: both are cut, and only the first errors travel.
        """
        return [
            {
                "loc": [
                    bounded(paso) if isinstance(paso, str) else paso
                    for paso in fallo["loc"]
                ],
                "msg": bounded(fallo["msg"], 300),
            }
            for fallo in error.errors()[:20]
        ]

    @app.post("/brain/v1/messages")
    async def brain_v1_messages(request: Request):
        _require_bearer(request)
        # The session is validated before the body: an unsupported body is a
        # 400 after the session check, never before it (R2).
        gateway.session(request)
        try:
            traducida = translate_anthropic(await _json_body(request))
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=_validation_detail(e)) from e
        respuesta = await gateway.ejecutar(
            request,
            BrainRequest(
                messages=traducida.messages,
                model=traducida.model,
                tools=traducida.tools,
                options=traducida.options,
            ),
            harness=True,
        )
        try:
            if traducida.stream:
                sse = anthropic_sse(respuesta.result)
                return Response(
                    content=sse,
                    media_type="text/event-stream",
                    headers=respuesta.routed_via,
                )
            contestado = anthropic_response(respuesta.result)
        except UpstreamProtocolError as e:
            # After the one accounting entry: the call happened; what cannot
            # be done is expressing its answer without inventing fields.
            raise HTTPException(status_code=502, detail=str(e)) from e
        return JSONResponse(contestado, headers=respuesta.routed_via)

    @app.post("/brain/v1/responses")
    async def brain_v1_responses(request: Request):
        _require_bearer(request)
        # The session is validated before the body (R3, same as R2).
        gateway.session(request)
        try:
            intercambio = translate_responses(await _json_body(request))
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=_validation_detail(e)) from e
        except UnsupportedRequest as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        respuesta = await gateway.ejecutar(
            request,
            BrainRequest(
                messages=intercambio.request.messages,
                model=intercambio.request.model,
                tools=intercambio.request.tools,
                options=intercambio.request.options,
            ),
            harness=True,
        )
        try:
            if intercambio.request.stream:
                sse = responses_sse(intercambio, respuesta.result)
                return Response(
                    content=sse,
                    media_type="text/event-stream",
                    headers=respuesta.routed_via,
                )
            contestado = responses_response(intercambio, respuesta.result)
        except UpstreamProtocolError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return JSONResponse(contestado, headers=respuesta.routed_via)

    # B-43: System One, the structured-decision route of TypeSafe. It goes at
    # the end of this function on purpose: `uso_v1` and `_require_bearer`
    # already exist, and `_registrar_rutas_propias` has not taken its `propias`
    # snapshot yet, so the middleware that authenticates before the body covers
    # it too. The handler receives this very `_require_bearer` --never
    # `autenticar_peticion` nor the vendored session fallback-- and this very
    # `UsoV1`, the app's only accumulator.
    from multiagentg.infrastructure.agent_server.systemone_route import (
        registrar_ruta as _registrar_ruta_systemone,
    )

    _registrar_ruta_systemone(app, token, gateway.uso, _require_bearer)


def _register_brains_routes(app, token):
    """Gestión de cerebros para la UI: lista, catálogo, connect, toggle, use.

    La clave remota solo viaja en el body de connect y jamás se guarda.
    Misma auth que /v1 (Bearer nuestro + loopback).
    """
    from fastapi import HTTPException, Request
    from pydantic import BaseModel

    from multiagentg.domain.brain import modelos_activos
    from multiagentg.infrastructure.agent_server.limite_frecuencia import (
        CONNECT_POR_MINUTO,
        LimiteFrecuencia,
        exigir_cupo,
    )
    from multiagentg.infrastructure.brain_discovery import discovery
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        conectar_perfil,
        fijar_defecto,
        fijar_enabled,
        load_brain_profiles,
        resolve_api_key,
    )

    # Un límite por aplicación, como el de la bóveda.
    app.state.limite_connect = LimiteFrecuencia(CONNECT_POR_MINUTO)

    class ConnectBody(BaseModel):
        name: str
        base_url: str
        kind: str = "openai_compatible"
        band: str = "B"
        catalogo: str = ""
        key: str = ""

    class ToggleBody(BaseModel):
        enabled: bool

    class UseBody(BaseModel):
        perfil: str
        modelo: str

    def _clave(perfil) -> str:
        if not perfil.api_key_env:
            return "none"
        return "ok" if resolve_api_key(perfil) is not None else "missing"

    def _tienda_si_hay():
        """La tienda de perfiles, o None si aún no hay brains.toml.

        Sin brains.toml (primer arranque) la UI recibe «ninguno», no un 500:
        connect crea el fichero. Uno roto sí sigue siendo 500.
        """
        try:
            return load_brain_profiles()
        except BrainProfilesError as e:
            if isinstance(e.__cause__, FileNotFoundError):
                return None
            raise HTTPException(status_code=500, detail=str(e)) from e

    @app.get("/api/brains")
    async def brains_list(request: Request):
        _check_bearer_or_401(request, token)
        tienda = _tienda_si_hay()
        if tienda is None:
            return {"default": "", "providers": []}
        lineas: list[dict[str, object]] = []
        for nombre, perfil in tienda.profiles.items():
            activos = set(modelos_activos(perfil))
            if perfil.models:
                modelos = [
                    {
                        "id": m.id,
                        "enabled": m.id in activos,
                        "status": m.status,
                        "origen": m.origen,
                    }
                    for m in perfil.models
                ]
            else:
                modelos = [
                    {
                        "id": perfil.model,
                        "enabled": True,
                        "status": "active",
                        "origen": "único",
                    }
                ]
            lineas.append(
                {
                    "name": nombre,
                    "kind": perfil.kind,
                    "band": perfil.band,
                    "key": _clave(perfil),
                    "model": perfil.model,
                    "models": modelos,
                }
            )
        return {"default": tienda.default_profile, "providers": lineas}

    @app.get("/api/brains/providers")
    async def brains_providers(request: Request):
        _check_bearer_or_401(request, token)
        tienda = _tienda_si_hay()
        conectados = tienda.profiles if tienda is not None else {}
        texto = (request.query_params.get("q") or "").strip().lower()
        return {
            "providers": [
                {
                    "name": nombre,
                    "connected": nombre in conectados,
                    "known": len(discovery.catalogo(nombre)),
                }
                for nombre in discovery.proveedores_conocidos()
                if not texto or texto in nombre
            ],
        }

    @app.post("/api/brains/connect")
    async def brains_connect(request: Request, body: ConnectBody):
        _check_bearer_or_401(request, token)
        # Abre una conexión a la URL que le dan: el ritmo se limita (P-055).
        exigir_cupo(request.app.state.limite_connect)
        fuente = body.catalogo or body.name
        base_url = discovery.normalizar_base_url(fuente, body.base_url)

        def _evaluar_destino() -> tuple[str, str]:
            return (
                discovery.motivo_de_bloqueo(base_url),
                discovery.aviso_clave_en_claro(base_url, body.key),
            )

        # La resolución del nombre bloquea: fuera del bucle, como la consulta.
        bloqueo, aviso_clave = await asyncio.to_thread(_evaluar_destino)
        if bloqueo:
            raise HTTPException(status_code=400, detail=bloqueo)
        vivos = await asyncio.to_thread(discovery.vivo, base_url, body.key)
        modelos = discovery.fusionar(discovery.catalogo(fuente), vivos)
        if not modelos:
            detalle = "sin modelos: revisa base_url/clave"
            if aviso_clave:
                detalle += ". " + aviso_clave
            raise HTTPException(status_code=400, detail=detalle)
        env_nombre = (
            ""
            if body.kind == "local"
            else "MAG_BRAIN_"
            + "".join(c if c.isalnum() else "_" for c in body.name.upper())
            + "_API_KEY"
        )
        try:
            conectar_perfil(
                None,
                name=body.name,
                kind=body.kind,
                base_url=base_url,
                band=body.band,
                api_key_env=env_nombre,
                modelos=modelos,
                modelo_por_defecto=modelos[0].id,
            )
        except BrainProfilesError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        respuesta: dict[str, object] = {
            "name": body.name,
            "models": [m.id for m in modelos],
            "base_url": base_url,
            "vivos": len(vivos),
        }
        # El primer cerebro conectado pasa a ser el predeterminado: también es
        # el LLM del agente (P-053).
        if _es_el_predeterminado(body.name):
            respuesta["agente_llm"] = await asyncio.to_thread(
                _sincronizar_llm_del_agente, request, body.name, modelos[0].id
            )
        avisos = [aviso_clave] if aviso_clave else []
        if not vivos:
            avisos.append(discovery.aviso_sin_vivos(base_url))
        if avisos:
            respuesta["aviso"] = " ".join(avisos)
        return respuesta

    @app.patch("/api/brains/{perfil}/{modelo}")
    async def brains_toggle(
        perfil: str, modelo: str, request: Request, body: ToggleBody
    ):
        _check_bearer_or_401(request, token)
        try:
            fijar_enabled(None, perfil, modelo, body.enabled)
        except BrainProfilesError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {"perfil": perfil, "modelo": modelo, "enabled": body.enabled}

    @app.post("/api/brains/use")
    async def brains_use(request: Request, body: UseBody):
        _check_bearer_or_401(request, token)
        try:
            fijar_defecto(None, body.perfil, body.modelo)
        except BrainProfilesError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {
            "default": body.perfil,
            "model": body.modelo,
            "agente_llm": await asyncio.to_thread(
                _sincronizar_llm_del_agente, request, body.perfil, body.modelo
            ),
        }


def _es_el_predeterminado(nombre: str) -> bool:
    """¿Es `nombre` el cerebro predeterminado de `brains.toml`?"""
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        return load_brain_profiles(None).default_profile == nombre
    except BrainProfilesError:
        return False


def _destino_llm(app_state) -> tuple[int, str] | None:
    """`(puerto, token)` por los que el agente llegará a `/v1`, o None.

    Solo `mag server` lo sabe: `create_app_for_mag` fija el puerto y el token del
    montaje. Sin ellos (una app creada a mano) el LLM del agente es el perfil
    directo de siempre.
    """
    puerto = getattr(app_state, "puerto_propio", None)
    token = getattr(app_state, "auth_token", None)
    if not puerto or not token:
        return None
    return int(puerto), token


def _sincronizar_llm_del_agente(request, perfil: str, modelo: str) -> str:
    """El cerebro elegido pasa a ser el LLM del agente (P-053); solo con vendor."""
    if not getattr(request.app.state, "vendor_available", False):
        return "sin servidor de agentes"
    from multiagentg.infrastructure.agent_server import llm_agente

    return llm_agente.sincronizar(
        request.app.state.config,
        perfil,
        modelo,
        destino=_destino_llm(request.app.state),
    )


def _ui_construida(static_files_path: Path | None) -> bool:
    """True si hay un build de Canvas que servir (un `index.html` en la carpeta)."""
    return (
        static_files_path is not None and (static_files_path / "index.html").is_file()
    )


async def _raiz_hacia_la_ui():
    """`/` lleva a la interfaz. Es la misma en las dos ramas de `create_app`.

    A `/static/` y no a `/static/index.html`: el router del canvas cuelga de
    `/static` y en `/static/index.html` no reconoce ninguna ruta (404 del
    cliente y ventana vacía, medido en el navegador el 2026-10-05).
    """
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/static/", status_code=302)


def _mount_own_static(app, static_files_path: Path | None, sesion=None) -> bool:
    """Sirve el build de Canvas con fallback SPA.

    `StaticFiles(html=True)` solo resuelve índices de directorio: recargar
    una ruta cliente (/static/conversation/…) daría 404 (medido en test).
    La subclase sirve index.html ante cualquier 404 dentro del montaje.
    Registrado DESPUÉS de las rutas (propias y vendidas): solo responde a
    lo que nadie reclamó.

    Con `sesion`, la raíz de la interfaz reanuda (P-118): si hay una conversación
    viva, `/static/` lleva a su ruta en lugar de a la pantalla de inicio, que es
    lo que hace que abrir la app sea continuar donde se cerró. Sin sesión, o con
    el registro vacío, se sirve el índice de siempre.
    """
    if static_files_path is None or not _ui_construida(static_files_path):
        return False
    from fastapi.responses import RedirectResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.exceptions import HTTPException

    class SPAStaticFiles(StaticFiles):
        async def get_response(self, path, scope):
            if path == "index.html":
                # Un enlace viejo al fichero: su ruta de cliente es `/static/`.
                return RedirectResponse(url="/static/", status_code=307)
            if path in ("", ".") and sesion is not None:
                # La raíz del montaje: `/static/` entra como `""` o como `"."`
                # según cómo la normalice el montaje (las dos, medidas en test).
                conversacion = sesion.conversacion()
                if conversacion:
                    return RedirectResponse(
                        url=f"/static/conversations/{conversacion}", status_code=302
                    )
            try:
                return await super().get_response(path, scope)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                return await super().get_response("index.html", scope)

    app.mount(
        "/static",
        SPAStaticFiles(directory=str(static_files_path), html=True),
        name="static",
    )
    return True


SERVER_TITLE = "MultiAgentG Agent Server"


def _server_info_payload(
    vendor_disponible: bool, arranque: str = "", instancia: str = ""
) -> dict:
    return {
        "title": SERVER_TITLE,
        "version": _get_version(),
        "vendor_available": vendor_disponible,
        # Solo presencia, nunca el texto: el error crudo puede traer
        # rutas locales y esta ruta es pública por diseño.
        "vendor_error": bool(_vendor_error),
        "bind": LOOPBACK_HOST,
        "auth": "bearer+loopback",
        "telemetry": "none",
        "persistence": "FileStore (vendor) + SqliteStore epoch/cursor",
        # B-15: la identidad de ESTA corrida. No es una credencial ni un dato de
        # nadie: ocho hexadecimales del `secrets` del proceso, para que un
        # cliente diga «este es otro proceso» sin leer el pid de otro. Es lo
        # que mide `mag server set` cuando reinicia el servidor, y lo que la
        # interfaz puede mirar para saber que el servidor se reconstruyó.
        "arranque": arranque,
        # Spec 028: which per-user service this run belongs to, so `mag service`
        # does not take another listener of the port for its worker. Not a
        # secret, and empty in a foreground server.
        "daemon_instance": instancia,
    }


def _arranque_de(registro: object) -> str:
    """The run id of this process, or "" when there is no relay record.

    `mag server` writes the record (`relevo.Registro`) and hands it here; a test
    or an app built without one publishes no run id, which is the state the
    payload had before B-15.

    The parameter is the RECORD, not the module: the two live in the same scope
    of `create_app` under names one letter apart, and passing the module answers
    "" in silence.
    """
    return str(getattr(registro, "arranque", "") or "")


def _register_server_info(
    app, vendor_disponible: bool, arranque: str = "", instancia: str = ""
):
    """GET /api/server_info público en ambas ramas (stub y servidor completo)."""
    # Whoever launches the server can ask it to publish a value of that launch,
    # to tell it apart from anything else that answers on the port. It is taken
    # out of the environment so no child inherits it.
    proof = os.environ.pop("MAG_LAUNCH_PROOF", "")

    @app.get("/api/server_info")
    async def server_info():
        payload = _server_info_payload(vendor_disponible, arranque, instancia)
        return {**payload, "launch_proof": proof} if proof else payload


def _register_vendor_server_info(
    app, vendor_config, static_files_path: Path | None = None
) -> None:
    """`/server_info` y `/` con título y versión de mag.

    El servidor vendido los contesta con su propio título y la versión de su
    distribución: una cifra más del producto (P-037). Se registran antes que
    los suyos (gana el primero, igual que /v1) y reutilizan su constructor, así
    que el resto de campos que lee el canvas sigue siendo el suyo. Sin auth,
    como los del vendor.

    `/` lleva a la interfaz cuando está construida (P-072), igual que en la
    rama sin vendor. El vendor no recibe `static_files_path` (ver
    `_build_vendor_config`), así que su propio redirect de `/` nunca se
    registra: la interfaz la monta `_mount_own_static`. Sin interfaz construida
    (ni vendida), `/` es el JSON de `/server_info`.
    """
    from fastapi import Request
    from openhands.agent_server.server_details_router import (
        ServerInfo,
        build_server_info,
    )

    async def server_info(request: Request) -> ServerInfo:
        info = build_server_info(request.app.state.config.conversation_runtime)
        version = _get_version()
        # Las versiones de los paquetes del vendor salían «unknown» (solo trae
        # metadatos de su servidor): llevan la del producto (P-073).
        return info.model_copy(
            update={
                "title": SERVER_TITLE,
                "version": version,
                "sdk_version": version,
                "tools_version": version,
                "workspace_version": version,
            }
        )

    app.get("/server_info", tags=["Server Details"])(server_info)
    estaticos = vendor_config.static_files_path
    if estaticos and estaticos.exists() and estaticos.is_dir():
        return
    if _ui_construida(static_files_path):
        app.get("/", tags=["Server Details"])(_raiz_hacia_la_ui)
    else:
        app.get("/", tags=["Server Details"])(server_info)


def _con_automatizaciones(ciclo_del_vendor, servicio):
    """El ciclo de vida del servidor de agentes, con el de las automatizaciones dentro.

    Arranca primero el del servidor (el servicio le hace llamadas por loopback) y
    para primero el de las automatizaciones. Sin servicio, es el del vendor tal cual.
    """
    if servicio is None:
        return ciclo_del_vendor

    @contextlib.asynccontextmanager
    async def ciclo(app):
        async with ciclo_del_vendor(app), servicio.ciclo_de_vida(app):
            yield

    return ciclo


#: How long the rename of a conversation waits on the loop of the server, in
#: seconds: a bounded wait, so a name that cannot be changed is an answer and
#: not a wedged tool call.
ESPERA_DEL_RENOMBRE_S = 30.0


def _ciclo_con_bucle_del_servidor(ciclo_del_vendor):
    """The lifespan of the vendored server, which records the loop it runs on.

    The loop is recorded on the app state, where the tools of the agent can read
    it: a call an agent makes from its own thread —the rename of a conversation,
    for example— is published on THAT loop, because the services the vendor
    creates on it are not ours to drive from another one. It changes nothing
    else about the lifespan: it records and yields.
    """

    @contextlib.asynccontextmanager
    async def ciclo(app):
        app.state.__dict__["mag_bucle"] = asyncio.get_running_loop()
        async with ciclo_del_vendor(app):
            # SIGPROF and SIGUSR1, only once the conversation service is there
            # and gone before it stops.
            from multiagentg.infrastructure.agent_server import diagnostics_route

            async with diagnostics_route.listening(app):
                try:
                    yield
                finally:
                    # Spec 033: what the plugin reads asked to run is cleaned up.
                    cerrar = getattr(app.state, "cerrar_plugins", None)
                    if cerrar is not None:
                        await cerrar()

    return ciclo


def _renombre_de_conversacion(app):
    """The rename of a conversation, for the `session.rename` of Code Mode (B-24).

    It is the vendored conversation service, read from the app state on every
    call because that service is born with the vendor lifespan and not with
    `create_app`: the same one `PATCH /api/conversations/{id}` uses, so a title
    changed from a script and a title changed from the interface are the same
    change on the same record.

    The service is asynchronous and this is called from a tool's thread, so the
    work is PUBLISHED on the loop the service lives on —the one
    `_ciclo_con_bucle_del_servidor` records when the vendor lifespan starts— and
    not on a loop of its own: a service bound to another loop is not ours to
    drive, and a rename that wedges a server is worse than a rename that
    refuses. It waits a bounded time and answers False with the reason in the
    log when the loop is gone or does not take it.

    The rename of the conversation the script runs in does NOT go through
    `update_conversation`: its getter takes the per-conversation lock of the
    service, and the turn asking for the rename is what holds it while the tool
    runs —measured: the call does not return until the turn is over. What is
    written instead is the very record that route writes
    (`event_service.stored.title` plus its own `save_meta`), with the service
    read from the map it is already in, which takes no lock. A conversation not
    loaded in memory —never this one, it is running— is renamed by the route's
    own path, getter included, which is free when nothing holds it.
    """
    import asyncio
    import logging
    from uuid import UUID

    registro = logging.getLogger("multiagentg.agent_server")

    def renombrar(conversation_id: str, title: str) -> bool:
        servicio = getattr(app.state, "conversation_service", None)
        if servicio is None:
            registro.warning(
                "no conversation service on the app state: the title is not changed"
            )
            return False
        bucle = getattr(app.state, "mag_bucle", None)
        if bucle is None or not bucle.is_running():
            registro.warning(
                "no running loop of the server to rename on: the title is not changed"
            )
            return False

        async def _correr() -> bool:
            # `importlib` and not a `from`: the vendor is not a dependency of
            # the lock —it is the tree under `vendor/`, which the static
            # analyser is told to exclude— and this module must load without it.
            import importlib

            peticion = importlib.import_module("openhands.agent_server.models")
            UpdateConversationRequest = peticion.UpdateConversationRequest

            carga = UUID(conversation_id)
            vivos = getattr(servicio, "_event_services", None) or {}
            event_service = vivos.get(carga)
            if event_service is None or not event_service.is_open():
                return await servicio.update_conversation(
                    carga, UpdateConversationRequest(title=title)
                )
            event_service.stored.title = title.strip()
            fichas = getattr(servicio, "_conversation_records", None) or {}
            ficha = fichas.get(carga)
            if ficha is not None:
                ficha.stored = event_service.stored
                ficha.cached_info = None
            await event_service.save_meta()
            return True

        try:
            futuro = asyncio.run_coroutine_threadsafe(_correr(), bucle)
            return bool(futuro.result(timeout=ESPERA_DEL_RENOMBRE_S))
        except Exception as exc:
            registro.warning(
                "the conversation %s could not be renamed: %s", conversation_id, exc
            )
            return False

    return renombrar


def _servicio_de_automatizaciones(automatizaciones, token: str):
    """El servicio de automatizaciones a montar, o None si no se pidió o no puede ser."""
    if automatizaciones is None or not VENDOR_AVAILABLE:
        return None
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        autenticar_peticion,
    )
    from multiagentg.infrastructure.automatizaciones.servicio import (
        ServicioAutomatizaciones,
    )

    return ServicioAutomatizaciones(
        automatizaciones,
        autenticar=lambda peticion: autenticar_peticion(peticion, token),
    )


def create_app(
    *,
    auth_token: str | None = None,
    approval_token: str | None = None,
    conversations_path: Path | None = None,
    workspace_path: Path | None = None,
    config: object | None = None,
    static_files_path: Path | None = None,
    automatizaciones: ConfigAutomatizaciones | None = None,
    puerto_propio: int | None = None,
    emparejar: bool = False,
    registro_relevo: relevo.Registro | None = None,
):
    """Crea la app FastAPI con el servidor vendido completo detrás de mag.

    `automatizaciones` monta además el servicio de automatizaciones (rutas bajo
    `/api/automation` y sus bucles); sin ello no hay nada de eso.

    `puerto_propio` es el puerto por el que esta app se sirve, cuando se sabe
    (`mag server` lo pasa). Con él, el LLM del agente apunta a `/v1` de mag y
    sus llamadas se enrutan, se cuentan y se topan ahí (P-053); sin él, el LLM
    es el perfil directo del cerebro de siempre.

    `approval_token` es la credencial de aprobación (P-075): otra distinta del
    token de sesión, con la que `/api/confirmaciones` y `/api/modos` admiten
    además la general. Si no se da, el servidor acuña una propia por arranque:
    nunca se guarda en disco, no se reutiliza entre arranques y se olvida al
    cerrar (`infrastructure/api/aprobacion.py`).

    `emparejar` monta la superficie de emparejamiento (B-37): un enlace de un
    solo uso, de cinco minutos y solo de loopback, que se canjea en
    `/pair/{codigo}` y firma al navegador con la cookie del espacio de trabajo
    que el producto ya acuña. Sin él no hay ruta nueva de ninguna clase, que es
    el comportamiento de siempre. El registro vive en `app.state.emparejamiento`
    para que quien arranca el servidor (`mag pair`) pueda emitir el enlace con
    el puerto real.

    `registro_relevo` monta el reinicio por relevo (B-15): `POST /api/motor/reiniciar`,
    con el nonce del registro, hace que ESTE servidor lance su reemplazo con las
    credenciales que tiene en memoria (nunca a disco, P-075) y salga. sirve
    además para que `/api/server_info` publique la identidad de esta corrida
    (`arranque`), que es lo que permite decir «este ya es otro proceso». Sin él
    no hay ruta nueva, y una app de test sigue siendo exactamente la de siempre.
    """
    _sin_telemetria_de_powershell()
    token = _ensure_auth_token(auth_token)
    aprobacion = _ensure_approval_token(approval_token, token)
    # La sesión viva (P-118): se lee del disco antes de montar nada, porque dos
    # cosas del arranque la usan —la ruta que la enseña y la interfaz, que
    # reanuda en la conversación que dejó abierta— y la bandeja se rellena con
    # lo que la ejecución anterior tenía pendiente.
    sesion = sesion_viva.abrir(conversations_path)

    if not VENDOR_AVAILABLE:
        from fastapi import FastAPI

        app = FastAPI(
            title="MultiAgentG Agent Server",
            version=_get_version(),
            description="MultiAgentG Agent Server (stub, vendor no disponible en 3.11)",
        )

        _registrar_rutas_propias(
            app, token, conversations_path, sesion, workspace_path=workspace_path
        )
        # B-37: el enlace de emparejamiento, si se pidió. Va aquí y no en
        # `_registrar_rutas_propias` porque no es una ruta con credencial: es
        # la puerta de un solo uso, y su ciclo de vida lo maneja `mag pair`.
        pareja = _registrar_emparejamiento(app, token, emparejar=emparejar)
        _register_server_info(
            app,
            vendor_disponible=False,
            arranque=_arranque_de(registro_relevo),
            instancia=registro_relevo.instancia if registro_relevo else "",
        )
        relevo.instalar_ruta(app, token, aprobacion, registro_relevo)

        ui_built = _mount_own_static(app, static_files_path, sesion=sesion)
        if ui_built:
            app.get("/")(_raiz_hacia_la_ui)
        else:

            @app.get("/")
            async def root():
                return _server_info_payload(False)

        # P-059: la misma guardia de Host y Origin que la rama con vendor: HTTP
        # (y el apretón, si algún día hay sockets aquí), con la decisión única
        # de api/security.py.
        app.add_middleware(HostOriginGuard, puerto=puerto_propio)
        app.state.__dict__["auth_token"] = token
        app.state.__dict__["approval_token"] = aprobacion
        app.state.__dict__["vendor_available"] = False
        app.state.__dict__["puerto_propio"] = puerto_propio
        app.state.__dict__["emparejamiento"] = pareja
        _invalidar_aprobacion_al_cerrar(app)
        return app

    from fastapi import FastAPI

    if config is None:
        vendor_config = _build_vendor_config(
            auth_token=token,
            conversations_path=conversations_path,
            workspace_path=workspace_path,
        )
    else:
        if VENDOR_AVAILABLE and isinstance(config, VendorConfig):
            try:
                from openhands.agent_server.config import TelemetrySpec

                vendor_config = config.model_copy(
                    update={
                        "session_api_keys": [token],
                        "telemetry": TelemetrySpec(exporter="none"),
                    }
                )
            except Exception:
                vendor_config = config.model_copy(update={"session_api_keys": [token]})
        else:
            vendor_config = _build_vendor_config(
                auth_token=token,
                conversations_path=conversations_path,
                workspace_path=workspace_path,
            )

    vendor_config = _blindar_config(vendor_config, token)
    vendor_config = _sin_precarga_de_herramientas(vendor_config)
    vendor_config = _sin_servidor_vscode(vendor_config)
    _fijar_config_vendor(vendor_config)
    from multiagentg.infrastructure.agent_server import llm_agente

    llm_agente.sembrar_si_vacio(
        vendor_config, destino=(puerto_propio, token) if puerto_propio else None
    )
    # P-121: Engram, if it is configured, joins the agent's MCP servers —the
    # same door the agent already uses for every external capability— and with
    # nothing configured nothing happens. It never raises: memory is a
    # capability, not a dependency.
    from multiagentg.infrastructure.engram.siembra import sembrar

    sembrar(vendor_config)
    # The caps of `media.image` (B-26) on the vendored read and attachment
    # paths. They go BEFORE the tolerance of unregistered tools: the read hook
    # wraps each tool's executor, and the tolerance's own introspection looks
    # at what it wrapped, so the caps are installed innermost and neither hook
    # changes what the other one sees.
    from multiagentg.infrastructure.agent_server.media_limits import (
        install_media_limits,
    )

    install_media_limits()
    # The four parameters of the shell tool (B-27): `work_dir`, a timeout in
    # milliseconds, `background` and `output_file`. They go on the same hook the
    # caps use, after them and before the tolerance, so the caps wrap the
    # vendored executor innermost and the parameters decide what reaches it.
    from multiagentg.infrastructure.agent_server.terminal_params import (
        instalar_parametros_de_shell,
    )

    instalar_parametros_de_shell()
    from multiagentg.infrastructure.agent_server.codemode_tool import (
        install as install_execute,
    )
    from multiagentg.infrastructure.agent_server.herramientas import (
        instalar_tolerancia_de_herramientas,
    )
    from multiagentg.infrastructure.agent_server.imagegen_tool import (
        install as install_imagegen,
    )
    from multiagentg.infrastructure.agent_server.patch_tool import (
        install as install_patch,
    )
    from multiagentg.infrastructure.agent_server.pregunta_tool import (
        install as install_pregunta,
    )
    from multiagentg.infrastructure.agent_server.subagent_tool import (
        install as install_subagent,
    )
    from multiagentg.infrastructure.agent_server.webfetch_tool import (
        install as install_webfetch,
    )
    from multiagentg.infrastructure.agent_server.websearch_tool import (
        install as install_websearch,
    )
    from multiagentg.infrastructure.git_seguro import (
        instalar_git_sin_config_ejecutable,
    )

    # The question tool of the agent (P-123), in the vendor's registry: the
    # same way its own tools are registered. It goes before the tolerance so
    # that the list of registered tools that one consults already carries it.
    install_pregunta()
    # La herramienta web del agente (P-117), en el registro del vendor: la misma
    # vía que usan las suyas. Va antes de la tolerancia para que la lista de
    # herramientas registradas que ésta consulta ya la lleve.
    install_webfetch()
    # The web search tool of the agent (B-41), the same way and in the same
    # place: the policy decides at startup whether it registers, and it has to
    # be in the registry before the tolerance reads that list.
    install_websearch()
    # The patch tool of the agent (B-28), in the vendor's registry the same
    # way. Its name and its `patch` argument are the ones the execution gate
    # already reads, so every path of a patch is decided as an `edit` and one
    # denied path denies the whole patch (ADR 0051).
    install_patch()
    # La herramienta de generación de imágenes del agente (B-29), en el
    # registro del vendor de la misma forma, DETRÁS de la bandera experimental:
    # con `image_gen.enabled` en false —su valor por defecto— no se registra
    # nada y el agente nunca ve el nombre.
    install_imagegen()
    # The Code Mode tool of the agent (B-24), in the vendor's registry the same
    # way. It is NOT behind a flag: what a script may do is decided by the
    # execution gate like every other action, and `execute *` in `permisos.toml`
    # removes it from a profile. Its catalog, its `fetch` and its accounting are
    # wired below, where the app state and the live session already exist.
    install_execute()
    # The `subagent` tool, in the same registry. Who may be called, and with what,
    # is the gate's and `subagentes`' to say on every call.
    install_subagent()
    instalar_tolerancia_de_herramientas()
    # What `grep` and `glob` show: lines, and only of files the agent may read
    # unasked (spec 043). Outside the tolerance and inside the output caps.
    from multiagentg.infrastructure.agent_server.search_results import (
        install_search_filter,
    )

    install_search_filter()
    # `file_editor create` over a file the conversation has read (spec 043).
    from multiagentg.infrastructure.agent_server.overwrite_read import (
        install_overwrite_after_read,
    )

    install_overwrite_after_read()
    from multiagentg.infrastructure.agent_server.tool_set_hook import (
        install_profile_tools,
    )

    install_profile_tools()
    # The caps of `tool_output` (B-42), installed after the tolerance so they
    # are the outermost hook: the cap reads the observation the caps of
    # `media.image` and the shell/idle wrappers already produced. With no cap
    # configured nothing is installed at all.
    from multiagentg.infrastructure.agent_server.runtime_settings import (
        instalar_topes_de_salida,
    )

    instalar_topes_de_salida()
    instalar_git_sin_config_ejecutable()

    from multiagentg.infrastructure.agent_server.subagentes import con_subagentes

    servicio = _servicio_de_automatizaciones(automatizaciones, token)
    app = FastAPI(
        title="MultiAgentG Agent Server",
        version=_get_version(),
        description=(
            "MultiAgentG Agent Server - REST/WebSocket interface for MultiAgentG "
            "(servidor de agentes vendido: openhands.agent_server.api + "
            "conversation_service + event_service + persistence + sockets, con "
            "política loopback/auth/telemetría propia)"
        ),
        lifespan=_con_automatizaciones(
            _ciclo_con_bucle_del_servidor(con_subagentes(_vendor_api_lifespan)),
            servicio,
        ),
        root_path=_vendor_get_root_path(vendor_config),
    )
    app.state.__dict__["config"] = vendor_config
    app.state.__dict__["conversation_registry"] = _vendor_create_registry(vendor_config)

    # No client writes a reference to an agent's `request` overlay. Added first, so
    # it is inside the authentication and the size limit.
    from multiagentg.infrastructure.agent_server.request_overlay import StripReferences

    app.add_middleware(StripReferences)
    # Nuestras /v1 antes que las vendidas: FastAPI empareja por orden de
    # registro y las del vendor llegarían después con _vendor_add_api_routes.
    _registrar_rutas_propias(
        app,
        token,
        conversations_path,
        sesion,
        automatizaciones_montadas=servicio is not None,
        workspace_path=workspace_path,
    )
    # The limiter and the accounting of the web search tool (B-41) are THE
    # instances the application already has: the same window `/api/investigar`
    # uses and the same accumulator `/v1` counts with, handed over once, with no
    # second limiter and no second accumulator. They go after the routes
    # because registering them is what creates them on the app state.
    from multiagentg.infrastructure.agent_server import websearch_body

    websearch_body.fijar_limite(app.state.limite_investigar)
    websearch_body.fijar_contabilidad(app.state.uso_v1)
    # B-37: the pairing surface, when it was asked for. Here and not in
    # `_registrar_rutas_propias` because it is not a credentialed route: it is
    # the one-time door, and its lifecycle belongs to `mag pair`.
    pareja = _registrar_emparejamiento(app, token, emparejar=emparejar)
    _register_server_info(
        app,
        vendor_disponible=True,
        arranque=_arranque_de(registro_relevo),
        instancia=registro_relevo.instancia if registro_relevo else "",
    )
    relevo.instalar_ruta(app, token, aprobacion, registro_relevo)
    # The accounting of the image generation tool (B-29) is THE one above: the
    # instance the `/v1` routes count with, handed over once so a generation is
    # counted in the only accumulator the product has. It goes after the routes
    # because they are what create it on the app state, and before any
    # conversation can run a tool.
    from multiagentg.infrastructure.agent_server.imagegen_body import (
        fijar_contabilidad,
    )

    fijar_contabilidad(app.state.uso_v1)
    # The three handles of Code Mode (B-24), the same way: the SAME accounting
    # above --one executed script is one line in the only accumulator--, the
    # live session the `session.move` of the catalog moves, and the rename of a
    # conversation, which is the vendored conversation service read lazily from
    # the app state, because the service is born with the vendor lifespan and
    # not with this call. Nothing here is a second store of names.
    from multiagentg.infrastructure.agent_server import codemode_body

    codemode_body.fijar_contabilidad(app.state.uso_v1)
    codemode_body.fijar_sesion(sesion)
    codemode_body.fijar_renombre(_renombre_de_conversacion(app))
    _register_server_info(app, vendor_disponible=True)
    _register_vendor_server_info(app, vendor_config, static_files_path)
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        instalar_gate_ejecucion,
    )

    instalar_gate_ejecucion(app, token, sesion)
    # The agent's subagents come from `agents.toml`, over the vendored task
    # tool. After the gate, which every child's actions go through too.
    from multiagentg.infrastructure.agent_server import subagentes

    subagentes.instalar(
        app, (puerto_propio, token) if puerto_propio else subagentes.DIRECT
    )
    # B-11: the depth of an MCP server —its own deadline, a stable name per
    # tool, its resources, its instructions, its elicitation and the session
    # metadata of every request— through the one factory the vendor already
    # has. It goes AFTER the gate, because every opening it makes is a
    # `create_mcp_tools` call and the gate already wraps that factory
    # (`gate_superficies.py:121-134`).
    from multiagentg.infrastructure.agent_server.mcp_profundidad import (
        instalar_profundidad_mcp,
    )

    instalar_profundidad_mcp()
    _vendor_add_api_routes(app)
    if servicio is not None:
        servicio.incluir_rutas(app)
    from openhands.agent_server.api import (
        _setup_static_files as _vendor_setup_static_files,
    )

    _vendor_setup_static_files(app, vendor_config)
    _mount_own_static(app, static_files_path, sesion=sesion)
    # CORS: la política de localhost del vendor para TODAS las rutas. No su
    # CORSDispatcher, que en las del workspace (con cookie) refleja cualquier
    # origen con credenciales: una web ajena podría leer los ficheros (P-022).
    # B-15: los orígenes extra que `[server].cors` declara, sobre esa política.
    # Cada uno pasa por `security.origin_allowed` —la única decisión sobre un
    # Origin (P-059)—, así que el knob puede abrir otro puerto de loopback (el
    # servidor de desarrollo de una interfaz) y nada que no sea de esta máquina.
    app.add_middleware(
        VendorCORS,
        allow_origins=[
            *(vendor_config.allow_cors_origins or []),
            *entorno_servidor.origenes_cors(),
        ],
        allow_origin_regex=vendor_config.allow_cors_origin_regex,
    )
    # Cookie, the same idea from our own layer (P-060): the vendored server
    # sends `oh_workspace_session_key` with the session key inside, a ten-year
    # `Max-Age` and `SameSite=None` (`auth_router.py:29,84-99`), and this
    # middleware rewrites that `Set-Cookie`.
    app.add_middleware(HardenedWorkspaceCookie)
    app.add_middleware(SinClaveEnLaUrl)
    # P-059: la guardia de Host y Origin, la más afuera: rechaza antes de que el
    # vendor autentique, en HTTP y en el apretón de manos de los WebSockets.
    app.add_middleware(HostOriginGuard, puerto=puerto_propio)
    instalar_filtro_de_logs()
    _vendor_add_exception_handlers(app)

    app.state.__dict__["auth_token"] = token
    app.state.__dict__["approval_token"] = aprobacion
    app.state.__dict__["vendor_available"] = True
    app.state.__dict__["puerto_propio"] = puerto_propio
    app.state.__dict__["emparejamiento"] = pareja
    _invalidar_aprobacion_al_cerrar(app)

    return app


def _config_de_automatizaciones(mount, conversations_path: Path | None):
    """La configuración del servicio de automatizaciones para este servidor, o None.

    El servicio vive en `<estado>/automatizaciones` y habla con este mismo servidor
    por su puerto y su token reales. No se monta con `MAG_AUTOMATIZACIONES=0`, sin
    carpeta de estado conocida o con puerto 0 (el puerto elegido por el sistema no
    se conoce hasta después de arrancar). Un tope mal escrito es un error que se ve
    al arrancar.
    """
    from multiagentg.infrastructure.automatizaciones import (
        ConfigAutomatizaciones,
        Topes,
        activado,
    )

    if not activado() or conversations_path is None or not mount.port:
        return None
    return ConfigAutomatizaciones(
        carpeta=Path(conversations_path).parent / "automatizaciones",
        puerto=mount.port,
        token=mount.auth_token,
        topes=Topes.desde_entorno(),
    )


def create_app_for_mag(
    store: EpochStore,
    *,
    host: str | None,
    port: int,
    auth_token: str | None,
    approval_token: str | None = None,
    conversations_path: Path | None = None,
    workspace_path: Path | None = None,
    static_files_path: Path | None = None,
    emparejar: bool = False,
    registro_relevo: relevo.Registro | None = None,
):
    """Helper que usa mag server: valida bind y crea app con almacén epoch/cursor."""
    mount = mount_for_mag(store, host=host, port=port, auth_token=auth_token)
    app = create_app(
        auth_token=mount.auth_token,
        approval_token=approval_token,
        conversations_path=conversations_path,
        workspace_path=workspace_path,
        static_files_path=static_files_path,
        automatizaciones=_config_de_automatizaciones(mount, conversations_path),
        puerto_propio=mount.port,
        emparejar=emparejar,
        registro_relevo=registro_relevo,
    )
    app.state.__dict__["mag_mount"] = mount
    return app, mount
