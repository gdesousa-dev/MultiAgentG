"""El ejecutor de corridas: un proceso del producto por corrida, con topes.

En la nube cada corrida sube un paquete a un entorno aislado y lo ejecuta por la
API de bash del servidor de agentes, tras instalar el SDK de PyPI. Aquí eso
sería red y cadena de suministro en cada corrida, y un guion de shell que ni
siquiera corre en Windows. Lo que hace este ejecutor en su lugar:

- el guion es el del producto (`guiones.comprobar_y_extraer` lo verifica por
  hash) y se ejecuta con el Python del propio producto, que ya trae el SDK
  vendido: no se instala nada;
- el proceso hereda un entorno mínimo (sin las claves de los proveedores del
  modelo ni los proxies del usuario) y habla solo con el servidor, por loopback;
- lo que el agente hace dentro de la corrida pasa por la puerta de ejecución del
  servidor de agentes como en cualquier conversación (con la política de las
  corridas sin nadie delante de `politica`);
- hay topes: corridas a la vez, y duración máxima (se mata el proceso y se
  interrumpen sus conversaciones);
- una corrida cancelada, o terminada por el vigilante del servicio, también
  detiene su proceso, y al parar el servidor se paran todos.
"""

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from multiagentg.infrastructure.automatizaciones import guiones
from multiagentg.infrastructure.automatizaciones.config import (
    ConfigAutomatizaciones,
    es_id_de_corrida,
)

log = logging.getLogger("multiagentg.automatizaciones")

#: Cada cuánto mira el vigilante los plazos y las cancelaciones.
INTERVALO_DE_VIGILANCIA_S = 3.0
#: Cuánto se deja vivir un proceso cuya corrida ya figura terminada (el guion
#: manda su devolución de llamada y aún cierra la conversación al salir).
GRACIA_TRAS_TERMINAR_S = 30.0
#: Cuánto texto del final del registro se enseña al fallar una corrida.
COLA_DEL_REGISTRO = 1500
#: Variables del entorno del servidor que el proceso de la corrida sí necesita.
HEREDADAS = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USERPROFILE",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "LANG",
    "LC_ALL",
    "TZ",
    "OH_PERSISTENCE_DIR",
)

#: LiteLLM downloads its lists from GitHub unless it is told to use the ones it
#: brings. The server says so in its own process (`agent_server`), which this
#: minimal environment does not inherit, so it is said here again: a run calls
#: nobody but the server (P-103).
LISTAS_LOCALES = (
    "LITELLM_LOCAL_MODEL_COST_MAP",
    "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS",
)


class HuecoAgotado(Exception):
    """No quedó hueco para la corrida dentro del tiempo de espera."""


@dataclass
class Corrida:
    run_id: str
    proceso: asyncio.subprocess.Process
    registro: Path
    carpeta: Path
    plazo: float
    codigo: int | None = None
    motivo: str | None = None
    terminada_desde: float | None = None
    hecha: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def viva(self) -> bool:
        return self.codigo is None


@dataclass(frozen=True)
class Estado:
    """Lo que se sabe de una corrida lanzada por este servidor."""

    viva: bool
    codigo: int | None
    motivo: str | None
    cola: str


def _entorno_de_la_corrida(
    entorno_de_la_corrida: Mapping[str, str], vendor: Path
) -> dict[str, str]:
    """Entorno mínimo + lo que el despachador pone para esta corrida."""
    entorno = {k: os.environ[k] for k in HEREDADAS if k in os.environ}
    entorno["PYTHONPATH"] = str(vendor)
    entorno["PYTHONUNBUFFERED"] = "1"
    entorno["PYTHONUTF8"] = "1"
    # Solo habla con el servidor, por loopback: ningún proxy del usuario por medio.
    entorno["NO_PROXY"] = entorno["no_proxy"] = "127.0.0.1,localhost,::1"
    # P-075: el lanzador marca el proceso como no volcable en Linux, y para eso
    # necesita `multiagentg`. Instalado ya está en el path; desde un checkout de
    # fuentes, el `src` que lo contiene se añade detrás del vendor.
    raiz = Path(__file__).resolve().parents[3]
    if (raiz / "multiagentg").is_dir():
        entorno["PYTHONPATH"] = os.pathsep.join([entorno["PYTHONPATH"], str(raiz)])
    entorno.update(entorno_de_la_corrida)
    entorno.update(dict.fromkeys(LISTAS_LOCALES, "True"))
    return entorno


def _matar(proceso: asyncio.subprocess.Process) -> None:
    """Termina el proceso de la corrida y, donde se puede, a sus hijos."""
    if proceso.returncode is not None:
        return
    try:
        if sys.platform == "win32":
            proceso.kill()
        else:
            os.killpg(os.getpgid(proceso.pid), signal.SIGKILL)
    except ProcessLookupError, PermissionError:
        with contextlib.suppress(ProcessLookupError):
            proceso.kill()


class EjecutorDeCorridas:
    """Lanza, vigila y detiene los procesos de las corridas de este servidor."""

    def __init__(
        self,
        config: ConfigAutomatizaciones,
        *,
        python: str | None = None,
        lanzador: Path | None = None,
        vendor: Path | None = None,
        huellas: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        """`python`, `lanzador`, `vendor` y `huellas` solo los cambian las pruebas."""
        self._config = config
        self._python = python or sys.executable
        self._lanzador = lanzador or Path(__file__).with_name("lanzador.py")
        self._vendor = vendor
        self._huellas = huellas
        self._huecos = asyncio.Semaphore(config.topes.corridas_a_la_vez)
        self._con_hueco: set[str] = set()
        self._corridas: dict[str, Corrida] = {}
        self._tareas: set[asyncio.Task] = set()
        self._token = config.token

    # -- huecos ------------------------------------------------------------

    async def esperar_hueco(self, run_id: str) -> None:
        """Reserva uno de los huecos de corridas a la vez, o lanza `HuecoAgotado`."""
        if run_id in self._con_hueco:
            return
        try:
            await asyncio.wait_for(
                self._huecos.acquire(), timeout=self._config.topes.espera_de_hueco_s
            )
        except TimeoutError as e:
            raise HuecoAgotado(
                f"ya hay {self._config.topes.corridas_a_la_vez} corridas en marcha y "
                f"ninguna terminó en {self._config.topes.espera_de_hueco_s} s "
                "(MAG_AUTOMATIZACIONES_CORRIDAS_A_LA_VEZ)"
            ) from e
        self._con_hueco.add(run_id)

    def soltar_hueco(self, run_id: str) -> None:
        if run_id in self._con_hueco:
            self._con_hueco.discard(run_id)
            self._huecos.release()

    @property
    def en_marcha(self) -> int:
        return sum(1 for c in self._corridas.values() if c.viva)

    # -- lanzar ------------------------------------------------------------

    async def lanzar(
        self,
        *,
        run_id: str,
        paquete: bytes,
        entorno: Mapping[str, str],
        duracion_s: int,
    ) -> int:
        """Prepara la carpeta de la corrida y lanza su proceso; devuelve el pid.

        Lanza `GuionNoAdmitido` si el paquete no es un preset del producto y
        `ValueError` si el id de la corrida no es un UUID: es lo que nombra la
        carpeta, y no puede traer rutas.
        """
        if not es_id_de_corrida(run_id):
            raise ValueError(f"id de corrida no válido: {run_id!r}")
        if run_id in self._corridas and self._corridas[run_id].viva:
            raise RuntimeError(f"la corrida {run_id} ya está en marcha")
        duracion_s = min(duracion_s, self._config.topes.duracion_maxima_s)
        carpeta = self._config.raiz_de_corridas / run_id
        guiones.comprobar_y_extraer(paquete, carpeta, huellas=self._huellas)
        self._config.registros.mkdir(parents=True, exist_ok=True)
        registro = self._config.registros / f"{run_id}.log"
        vendor = self._vendor or guiones.raiz_del_vendor()
        opciones: dict = {}
        if sys.platform == "win32":
            opciones["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            opciones["start_new_session"] = True
        with registro.open("wb") as salida:
            proceso = await asyncio.create_subprocess_exec(
                self._python,
                str(self._lanzador),
                str(carpeta),
                cwd=str(carpeta),
                env=_entorno_de_la_corrida(entorno, vendor),
                stdin=subprocess.DEVNULL,
                stdout=salida,
                stderr=subprocess.STDOUT,
                **opciones,
            )
        corrida = Corrida(
            run_id=run_id,
            proceso=proceso,
            registro=registro,
            carpeta=carpeta,
            plazo=time.monotonic() + duracion_s,
        )
        self._corridas[run_id] = corrida
        tarea = asyncio.create_task(self._esperar(corrida), name=f"corrida-{run_id}")
        self._tareas.add(tarea)
        tarea.add_done_callback(self._tareas.discard)
        log.info("corrida %s lanzada (pid %s, %s s)", run_id, proceso.pid, duracion_s)
        return proceso.pid

    async def _esperar(self, corrida: Corrida) -> None:
        codigo = await corrida.proceso.wait()
        corrida.codigo = codigo
        self.soltar_hueco(corrida.run_id)
        corrida.hecha.set()
        log.info(
            "corrida %s terminó (código %s, %s)", corrida.run_id, codigo, corrida.motivo
        )

    # -- consultar ---------------------------------------------------------

    def estado(self, run_id: str) -> Estado | None:
        """El estado de la corrida, o None si este servidor no la lanzó."""
        corrida = self._corridas.get(run_id)
        if corrida is None:
            return None
        codigo = corrida.codigo
        if codigo is not None and corrida.motivo is not None:
            codigo = -1
        return Estado(
            viva=corrida.viva,
            codigo=codigo,
            motivo=corrida.motivo,
            cola=_cola(corrida.registro),
        )

    # -- detener -----------------------------------------------------------

    async def detener(self, run_id: str, motivo: str) -> None:
        """Mata la corrida (si sigue viva) e interrumpe sus conversaciones."""
        corrida = self._corridas.get(run_id)
        if corrida is None or not corrida.viva:
            return
        corrida.motivo = motivo
        _matar(corrida.proceso)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(corrida.hecha.wait(), timeout=10)
        await self._interrumpir_conversaciones(corrida)

    async def detener_todo(self, motivo: str = "el servidor se paró") -> None:
        for run_id in [c.run_id for c in self._corridas.values() if c.viva]:
            await self.detener(run_id, motivo)
        for tarea in list(self._tareas):
            tarea.cancel()
        if self._tareas:
            await asyncio.gather(*self._tareas, return_exceptions=True)

    async def _interrumpir_conversaciones(self, corrida: Corrida) -> None:
        """Interrumpe las conversaciones en marcha cuya carpeta es la de la corrida.

        El proceso de la corrida es solo el cliente: el agente corre dentro del
        servidor, y si el cliente muere, la conversación seguiría trabajando
        sola. Se busca por carpeta de trabajo, que el servidor fijó al crearla.
        """
        import httpx

        from multiagentg.infrastructure.automatizaciones.politica import normalizar_ruta

        cabeceras = {"X-Session-API-Key": self._token}
        destino = normalizar_ruta(corrida.carpeta)
        try:
            async with httpx.AsyncClient(
                base_url=self._config.url, headers=cabeceras, timeout=10.0
            ) as cliente:
                respuesta = await cliente.get(
                    "/api/conversations/search", params={"status": "running"}
                )
                respuesta.raise_for_status()
                for item in respuesta.json().get("items", []):
                    carpeta = (item.get("workspace") or {}).get("working_dir")
                    if carpeta and normalizar_ruta(carpeta) == destino:
                        await cliente.post(f"/api/conversations/{item['id']}/interrupt")
                        log.info("conversación %s interrumpida", item["id"])
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning(
                "no se pudo interrumpir la conversación de %s: %s", corrida.run_id, e
            )

    # -- vigilar -----------------------------------------------------------

    async def vigilar(self, session_factory, parada: asyncio.Event) -> None:
        """Bucle del vigilante: plazos, cancelaciones y corridas ya terminadas."""
        while not parada.is_set():
            try:
                await self._vigilar_una_vez(session_factory)
            except Exception:
                log.exception("fallo en el vigilante de corridas")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(parada.wait(), timeout=INTERVALO_DE_VIGILANCIA_S)

    async def _vigilar_una_vez(self, session_factory) -> None:
        vivas = [c for c in self._corridas.values() if c.viva]
        if not vivas:
            return
        ahora = time.monotonic()
        for corrida in vivas:
            if ahora >= corrida.plazo and corrida.motivo is None:
                await self.detener(
                    corrida.run_id, "tiempo máximo de la corrida agotado"
                )
        vivas = [c for c in vivas if c.viva]
        if not vivas:
            return
        estados = await self._estados_en_la_base(
            session_factory, [c.run_id for c in vivas]
        )
        for corrida in vivas:
            if not corrida.viva:
                continue
            estado = estados.get(corrida.run_id)
            if estado is None or estado in ("pending", "running"):
                corrida.terminada_desde = None
                continue
            if estado == "cancelled":
                await self.detener(corrida.run_id, "corrida cancelada")
            elif corrida.terminada_desde is None:
                corrida.terminada_desde = ahora
            elif ahora - corrida.terminada_desde >= GRACIA_TRAS_TERMINAR_S:
                await self.detener(corrida.run_id, "el proceso no salió tras terminar")

    @staticmethod
    async def _estados_en_la_base(session_factory, ids: list[str]) -> dict[str, str]:
        import uuid

        from openhands.automation.models import AutomationRun
        from sqlalchemy import select

        async with session_factory() as sesion:
            filas = await sesion.execute(
                select(AutomationRun.id, AutomationRun.status).where(
                    AutomationRun.id.in_([uuid.UUID(i) for i in ids])
                )
            )
            return {str(i): str(getattr(s, "value", s)).lower() for i, s in filas.all()}


def _cola(registro: Path) -> str:
    try:
        datos = registro.read_bytes()
    except OSError:
        return ""
    return datos[-COLA_DEL_REGISTRO:].decode("utf-8", errors="replace")
