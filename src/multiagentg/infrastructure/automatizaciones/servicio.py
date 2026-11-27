"""El servicio de automatizaciones vendido, montado dentro de `mag server`.

El servicio vendido es una aplicación FastAPI con su propio ciclo de vida: abre
su base de datos, aplica sus migraciones y arranca tres bucles (el planificador,
que crea las corridas de las automatizaciones con horario; el despachador, que
lanza las pendientes; y el vigilante, que cierra las que se quedaron colgadas).
Aquí no se arranca esa aplicación (abriría otro puerto, o un `Mount` que no
ejecuta el ciclo de vida del sub-app): se incluyen sus rutas en la aplicación del
servidor, bajo `/api/automation`, y su ciclo de vida se compone con el del
servidor de agentes.

Lo que se monta y lo que no:

- SÍ: las rutas de automatizaciones, de plantillas (preset), de borradores y de
  capacidades, y el consentimiento de telemetría (que solo se guarda: no se envía
  nada, ver `telemetry.py` vendido), todas detrás de la guardia con el token de
  sesión del servidor.
- NO: webhooks entrantes, eventos de proveedores, sincronización con git, el
  almacén de claves y valores, subida de paquetes propios y sus buses de eventos
  (Slack). Son de la nube o de redes ajenas; sin montar sus rutas ni arrancar sus
  bucles no hay manera de activarlos por configuración.

Si el servicio no puede arrancar (base de datos ilegible, migración rota), el
servidor sigue sirviendo todo lo demás y las rutas de automatizaciones responden
503 con el motivo.
"""

import asyncio
import contextlib
import logging
import os
import re
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request

from multiagentg.infrastructure.automatizaciones import politica
from multiagentg.infrastructure.automatizaciones.config import (
    DIRECCION_NULA,
    LOOPBACK,
    ConfigAutomatizaciones,
)

log = logging.getLogger("multiagentg.automatizaciones")

PREFIJO_DE_RUTAS = "/api/automation"
#: Los registros ruidosos de SQLAlchemy y alembic: el servicio también los baja.
_RUIDOSOS = ("sqlalchemy", "alembic", "httpx", "httpcore")
PLAZO_DE_PARADA_S = 5.0

_CREAR = re.compile(r"^/v1(?:/preset/(?:prompt|plugin))?$|^/v1/drafts/[^/]+/dispatch$")
_EDITAR = re.compile(r"^/v1/([0-9a-fA-F-]{32,36})$")


def preparar_vendor() -> None:
    """Importa el SDK vendido en el orden que evita su ciclo de imports.

    `sdk.agent`, `sdk.event`, `sdk.llm` y `sdk.tool`, en ese orden, antes de tocar
    nada que dependa del SDK (el servicio vendido empieza por ahí).
    """
    import importlib

    for modulo in (
        "openhands.sdk.agent",
        "openhands.sdk.event",
        "openhands.sdk.llm",
        "openhands.sdk.tool",
    ):
        importlib.import_module(modulo)


@contextlib.contextmanager
def _entorno_temporal(**valores: str) -> Iterator[None]:
    """Variables de entorno solo mientras dura el bloque (las lee `migrations/env.py`)."""
    antes = {k: os.environ.get(k) for k in valores}
    os.environ.update(valores)
    try:
        yield
    finally:
        for clave, valor in antes.items():
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor


def sembrar_configuracion(config: ConfigAutomatizaciones) -> None:
    """Deja en el servicio vendido la configuración derivada del servidor real.

    Los modelos de configuración del servicio (`pydantic-settings`) leen el
    entorno; sus argumentos de constructor ganan al entorno, así que lo que
    importa se pasa por ahí y el token no pasa por `os.environ` (que heredan los
    procesos que el servidor lanza). Todo lo que podría llevar fuera de la
    máquina —la API de la nube, la analítica, los secretos de webhooks, el
    almacén de claves y valores, la sincronización con git, los bucles de Slack— se
    fija aquí vacío o apuntando a una dirección que no responde, gane lo que gane
    en el entorno del usuario.
    """
    import openhands.automation.config as c

    topes = config.topes
    c.clear_config_cache()
    ajustes = c.get_config()
    ajustes.__dict__.update(
        service=c.ServiceSettings(
            db_url=config.url_de_base_de_datos(),
            agent_server_url=config.url,
            agent_server_api_key=config.token,
            sandbox_agent_server_url="",
            workspace_base=str(config.espacio),
            local_api_key=config.token,
            openhands_api_base_url=DIRECCION_NULA,
            base_url=config.url,
            host=LOOPBACK,
            server_port=config.puerto,
            cors_origins=config.url,
            service_key="",
            webhook_secret="",
            posthog_api_key="",
            posthog_host=DIRECCION_NULA,
            failure_disable_threshold=topes.fallos_seguidos,
            consecutive_failure_disable_threshold=topes.fallos_seguidos,
            consecutive_failure_disable_window_hours=topes.ventana_de_fallos_h,
            workspace_retention_seconds=topes.retencion_del_espacio_s,
            gcp_db_instance=None,
        ),
        sandbox=c.SandboxSettings(
            default_run_duration=topes.duracion_defecto_s,
            max_run_duration=topes.duracion_maxima_s,
        ),
        storage=c.StorageSettings(
            file_store="local",
            local_storage_path=config.almacen,
            gcs_bucket_name=None,
            aws_s3_bucket=None,
        ),
        kv=c.KVSettings(kv_secret=""),
        git_sync=c.GitSyncSettings(
            git_sync_repo_url="", git_sync_token="", git_sync_encryption_key=""
        ),
        streams=c.StreamSettings(streams_enabled=False, slack_apps=[]),
    )
    # Con el servicio montado en el producto, el aviso de «uso obsoleto» de sus
    # accesores antiguos solo mete ruido en el registro del servidor.
    c._warned_functions.update(
        {"get_settings", "get_storage_settings", "get_log_settings"}
    )


def _migrar(config: ConfigAutomatizaciones) -> None:
    """Aplica las migraciones de la base SQLite (bloqueante: se llama en un hilo)."""
    import openhands.automation as automatizaciones
    from alembic import command
    from alembic.config import Config

    migraciones = Path(automatizaciones.__file__).resolve().parent / "migrations"
    if not migraciones.is_dir():
        raise RuntimeError(f"no están las migraciones del servicio en {migraciones}")
    url = config.url_de_base_de_datos()
    sincrona = url.replace("sqlite+aiosqlite", "sqlite", 1)
    alembic = Config()
    alembic.set_main_option("script_location", str(migraciones))
    alembic.set_main_option("sqlalchemy.url", sincrona.replace("%", "%%"))
    with _entorno_temporal(AUTOMATION_DB_URL=url):
        command.upgrade(alembic, "head")


class ServicioAutomatizaciones:
    """Lo que `create_app` monta: sus rutas y su ciclo de vida."""

    def __init__(
        self,
        config: ConfigAutomatizaciones,
        *,
        autenticar: Callable[[Request], None],
        ejecutor=None,
        calentador=None,
    ) -> None:
        """`ejecutor` solo lo pasan las pruebas (uno con un lanzador de juguete).

        `calentador` igual: el calentador de `warming` que las pruebas inyectan
        cuando no quieren el de `del_estado`. Sin él se arma el del estado, y
        si el calentamiento está apagado no se arma ninguno.
        """
        self.config = config
        self._autenticar = autenticar
        self._ejecutor_dado = ejecutor
        self._calentador_dado = calentador
        self.ejecutor = None

    # -- rutas -------------------------------------------------------------

    def incluir_rutas(self, app: FastAPI) -> None:
        """Incluye las rutas del servicio bajo `/api/automation`, tras la guardia."""
        preparar_vendor()
        from openhands.automation.capabilities_router import (
            router as capacidades,
        )
        from openhands.automation.draft_router import router as borradores
        from openhands.automation.preset_router import router as plantillas
        from openhands.automation.router import router as automatizaciones
        from openhands.automation.telemetry_router import router as consentimiento

        guardia = self._guardia
        cupo = self._cupo_de_automatizaciones
        dependencias = [Depends(guardia), Depends(cupo)]
        # Los específicos antes que el principal: `/v1/{automation_id}` casaría
        # con cualquier `/v1/<ruta>` y fallaría al validar el UUID.
        for ruta in (capacidades, plantillas, borradores, consentimiento):
            app.include_router(ruta, prefix=PREFIJO_DE_RUTAS, dependencies=dependencias)
        app.include_router(
            automatizaciones, prefix=PREFIJO_DE_RUTAS, dependencies=dependencias
        )
        self._rutas_de_estado(app)

    def _rutas_de_estado(self, app: FastAPI) -> None:
        guardia = [Depends(self._guardia)]

        @app.get(f"{PREFIJO_DE_RUTAS}/health", dependencies=guardia)
        async def salud():
            return {"status": "ok"}

        @app.get(f"{PREFIJO_DE_RUTAS}/ready", dependencies=guardia)
        async def preparado(request: Request):
            from sqlalchemy import text

            try:
                async with request.app.state.engine.connect() as conexion:
                    await conexion.execute(text("SELECT 1"))
            except Exception as e:
                raise HTTPException(503, "base de datos no disponible") from e
            return {"status": "ready"}

        @app.get(f"{PREFIJO_DE_RUTAS}/sdk-version", dependencies=guardia)
        async def version_del_sdk():
            from multiagentg import __version__

            return {"version": __version__}

        @app.get(f"{PREFIJO_DE_RUTAS}/server_info", dependencies=guardia)
        async def informacion():
            from multiagentg import __version__

            return {"package_version": __version__, "sdk_version": __version__}

    async def _guardia(self, request: Request) -> None:
        """El token de sesión, obligatorio; y un 503 con motivo si no arrancó."""
        self._autenticar(request)
        estado = request.app.state
        if not getattr(estado, "automatizaciones_listo", False):
            motivo = getattr(estado, "automatizaciones_error", None)
            raise HTTPException(
                503,
                "El servicio de automatizaciones no está disponible"
                + (f": {motivo}" if motivo else ""),
            )

    async def _cupo_de_automatizaciones(self, request: Request) -> None:
        """No deja crear ni activar más automatizaciones que el tope de activas."""
        ruta = request.url.path.removeprefix(PREFIJO_DE_RUTAS)
        excluida = None
        if request.method == "POST" and _CREAR.fullmatch(ruta):
            pass
        elif request.method == "PATCH" and (m := _EDITAR.fullmatch(ruta)):
            try:
                cuerpo = await request.json()
            except ValueError:
                return
            activa = isinstance(cuerpo, dict) and (
                cuerpo.get("enabled") is True or cuerpo.get("state") == "ACTIVE"
            )
            if not activa:
                return
            excluida = m.group(1)
        else:
            return
        activas = await self._contar_activas(request, excluida)
        maximo = self.config.topes.automatizaciones_activas
        if activas >= maximo:
            raise HTTPException(
                409,
                f"Hay {activas} automatizaciones activas y el tope es {maximo}: "
                "desactiva o borra alguna antes de crear o activar otra "
                "(MAG_AUTOMATIZACIONES_ACTIVAS cambia el tope)",
            )

    @staticmethod
    async def _contar_activas(request: Request, excluida: str | None) -> int:
        import uuid

        from openhands.automation.models import Automation
        from sqlalchemy import func, select

        consulta = (
            select(func.count())
            .select_from(Automation)
            .where(Automation.deleted_at.is_(None), Automation.enabled.is_(True))
        )
        if excluida is not None:
            with contextlib.suppress(ValueError):
                consulta = consulta.where(Automation.id != uuid.UUID(excluida))
        async with request.app.state.session_factory() as sesion:
            return int(await sesion.scalar(consulta) or 0)

    # -- ciclo de vida -----------------------------------------------------

    @contextlib.asynccontextmanager
    async def ciclo_de_vida(self, app: FastAPI) -> AsyncIterator[None]:
        """Base, migraciones y bucles mientras el servidor esté arriba."""
        app.state.automatizaciones_listo = False
        app.state.automatizaciones_error = None
        # La dirección por la que el producto habla con el servicio (P-103): este
        # mismo servidor, en este mismo puerto, con este mismo token. La superficie
        # propia (`superficie.py`) la lee de aquí, y así nadie la deduce ni la
        # duplica: no hay sidecar que descubrir.
        app.state.automatizaciones_url = self.config.url
        try:
            tareas = await self._arrancar(app)
        except Exception as e:
            log.exception("el servicio de automatizaciones no pudo arrancar")
            app.state.automatizaciones_error = f"{type(e).__name__}: {e}"
            await self._parar(app, [], parada=None)
            yield
            return
        app.state.automatizaciones_listo = True
        try:
            yield
        finally:
            app.state.automatizaciones_listo = False
            await self._parar(app, tareas[0], parada=tareas[1])

    async def _arrancar(self, app: FastAPI):
        preparar_vendor()
        config = self.config
        for nombre in _RUIDOSOS:
            logging.getLogger(nombre).setLevel(logging.WARNING)
        for carpeta in (
            config.carpeta,
            config.almacen,
            config.espacio,
            config.raiz_de_corridas,
            config.registros,
        ):
            carpeta.mkdir(parents=True, exist_ok=True)
        sembrar_configuracion(config)
        # El servicio abre su base con aiosqlite y resuelve zonas horarias con
        # tzdata: sin ellos falla tarde y lejos del motivo (en Windows no hay base
        # de zonas horarias del sistema). Mejor decirlo aquí.
        try:
            import aiosqlite
            import tzdata
        except ImportError as e:
            raise RuntimeError(
                f"falta un paquete del servicio de automatizaciones: {e}"
            ) from e
        log.info(
            "automatizaciones: aiosqlite %s, zonas horarias %s",
            aiosqlite.__version__,
            tzdata.IANA_VERSION,
        )

        import openhands.automation.backends as backends
        import openhands.automation.config as c
        from openhands.automation.auth import create_http_client
        from openhands.automation.db import (
            create_engine,
            create_session_factory,
            set_sqlite_mode,
        )
        from openhands.automation.dispatcher import dispatcher_loop
        from openhands.automation.scheduler import scheduler_loop
        from openhands.automation.watchdog import watchdog_loop

        from multiagentg.infrastructure.automatizaciones.backend import (
            BackendDeProcesos,
        )
        from multiagentg.infrastructure.automatizaciones.ejecutor import (
            EjecutorDeCorridas,
        )

        settings = c.get_config().service
        await asyncio.to_thread(_migrar, config)
        app.state.http_client = create_http_client()
        resultado = await create_engine(settings)
        app.state.engine_result = resultado
        app.state.engine = resultado.engine
        app.state.session_factory = create_session_factory(resultado.engine)
        set_sqlite_mode(resultado.is_sqlite)

        ejecutor = self._ejecutor_dado or EjecutorDeCorridas(config)
        self.ejecutor = ejecutor
        backends.set_backend_factory(
            lambda run: BackendDeProcesos(run, config, ejecutor)
        )
        politica.registrar_raiz_de_corridas(config.raiz_de_corridas)

        parada = asyncio.Event()
        fabrica = app.state.session_factory
        tareas = [
            asyncio.create_task(
                scheduler_loop(
                    fabrica,
                    interval_seconds=settings.scheduler_interval_seconds,
                    shutdown_event=parada,
                ),
                name="automatizaciones-planificador",
            ),
            asyncio.create_task(
                dispatcher_loop(
                    fabrica,
                    settings=settings,
                    interval_seconds=settings.dispatcher_interval_seconds,
                    shutdown_event=parada,
                ),
                name="automatizaciones-despachador",
            ),
            asyncio.create_task(
                watchdog_loop(fabrica, settings=settings, shutdown_event=parada),
                name="automatizaciones-vigilante",
            ),
            asyncio.create_task(
                ejecutor.vigilar(fabrica, parada), name="automatizaciones-procesos"
            ),
        ]
        # The warming loop (B-16), beside the scheduler as the audit asks: off
        # by default, so without the switch no loop exists and no keep-alive
        # request can be made.
        calentador = self._calentador_dado
        if calentador is None:
            from multiagentg.infrastructure.automatizaciones import warming

            calentador = warming.del_estado(app)
        if calentador is not None:
            tareas.append(
                asyncio.create_task(
                    calentador.vigilar(parada), name="automatizaciones-calentamiento"
                )
            )
        return tareas, parada

    async def _parar(self, app: FastAPI, tareas, *, parada) -> None:
        """Para los bucles, las corridas en marcha, el cliente y la base."""
        if parada is not None:
            parada.set()
        for tarea in tareas:
            try:
                await asyncio.wait_for(tarea, timeout=PLAZO_DE_PARADA_S)
            except TimeoutError:
                tarea.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await tarea
            except Exception:
                log.exception("un bucle de automatizaciones terminó con error")
        if self.ejecutor is not None:
            await self.ejecutor.detener_todo()
            self.ejecutor = None
        try:
            import openhands.automation.backends as backends

            backends.set_backend_factory(None)
        except ImportError:
            pass
        politica.retirar_raiz_de_corridas(self.config.raiz_de_corridas)
        cliente = getattr(app.state, "http_client", None)
        if cliente is not None:
            await cliente.aclose()
        resultado = getattr(app.state, "engine_result", None)
        if resultado is not None:
            await resultado.dispose()
