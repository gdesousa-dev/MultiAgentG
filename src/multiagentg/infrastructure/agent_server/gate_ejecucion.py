"""Cablea la puerta de ejecución en el servidor vendido (P-021).

`application.command_gate` decide; aquí se lee la configuración de verdad
(`prefs.toml`, `permisos.toml`, `hooks.toml` del directorio de estado) y se
corta la ejecución ANTES de que ocurra. Nada de esto toca `vendor/`: se engancha
en tiempo de ejecución al único sitio por el que pasa todo comando de la ruta
bash vendida.

Dónde se corta y por qué ahí:

- `BashEventService.start_bash_command` es lo que llaman las dos rutas REST
  (`/api/bash/execute_bash_command` y `/api/bash/start_bash_command`), las dos
  equivalentes por conversación (`/api/conversations/{id}/bash/...`) y el socket
  `/sockets/bash-events` de la interfaz. Cortar en la ruta dejaría fuera las
  otras tres vías; aquí no hay otra manera de ejecutar un comando de esa familia.

Cómo se responde:

- denegado: 403 con `{"error": "comando_denegado", "motivo": …}`.
- necesita confirmación: 409 con `{"error": "requiere_confirmacion",
  "confirmacion": <id>, "comando", "riesgo", "modo"?, "motivo", "confirmar":
  {"metodo": "POST", "ruta": "/api/confirmaciones/<id>"}}`. Quien llama
  confirma con ese POST y repite EXACTAMENTE la misma petición: la confirmación
  vale para ese comando en ese `cwd`, una sola vez y durante cinco minutos. Por
  el socket el error llega como un evento `BashError` con el mismo JSON en
  `detail`.
- Sin confirmación previa el comando no se guarda ni se lanza: no hay evento de
  bash, ni proceso.

La confirmación viaja por un POST aparte y no por un campo de la petición porque
el socket y los modelos vendidos descartan campos que no conocen, y así las
cuatro vías se confirman igual.
"""

import functools
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    Decision,
    decidir_comando,
)
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
)

#: Cuánto vale una confirmación sin usar, en segundos.
CADUCIDAD_S = 300.0
#: Cuántas confirmaciones pendientes se recuerdan como máximo.
MAXIMO_PENDIENTES = 256

_MARCA = "_mag_puerta_de_ejecucion"


def leer_contexto() -> ContextoDePuerta:
    """La configuración vigente, leída del directorio de estado en cada decisión.

    Se lee cada vez para que un cambio en `/api/modos`, `/api/permisos` o
    `/api/hooks` valga ya en la siguiente orden, sin reiniciar. Si un fichero
    está corrupto o dice algo que no existe, se falla hacia el lado que pide
    confirmar: preguntar, las reglas por defecto y el hook en `ask`.
    """
    try:
        agente_y_permiso = mag_api.leer_prefs()["agent"]
        agente = AgentMode(agente_y_permiso["mode"])
        permiso = PermissionMode(agente_y_permiso["permission"])
    except mag_api.MagApiError, KeyError, TypeError, ValueError:
        agente, permiso = AgentMode.BUILD, PermissionMode.PREGUNTAR
    try:
        reglas = tuple(Regla(**fila) for fila in mag_api.leer_permisos())
    except mag_api.MagApiError, TypeError:
        reglas = REGLAS_DEFECTO
    try:
        pre_tool = str(mag_api.modo_hook("pre_tool"))
    except mag_api.MagApiError:
        pre_tool = "ask"
    return ContextoDePuerta(
        agente=agente, permiso=permiso, reglas=reglas, pre_tool=pre_tool
    )


@dataclass(slots=True)
class _Pendiente:
    comando: str
    cwd: str
    caduca: float
    aprobada: bool = False


class Confirmaciones:
    """Las confirmaciones pedidas y aprobadas, en memoria y de un solo uso.

    Una pendiente se identifica por un id que no se adivina; aprobarla la marca y
    la siguiente petición igual (mismo comando y mismo `cwd`) la consume. Se
    pierden al reiniciar el servidor, y es lo correcto: una confirmación no debe
    sobrevivir a quien la pidió.
    """

    def __init__(
        self,
        caducidad_s: float = CADUCIDAD_S,
        maximo: int = MAXIMO_PENDIENTES,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._caducidad_s = caducidad_s
        self._maximo = maximo
        self._reloj = reloj
        self._pendientes: dict[str, _Pendiente] = {}

    def _podar(self) -> None:
        ahora = self._reloj()
        for clave in [k for k, p in self._pendientes.items() if p.caduca <= ahora]:
            del self._pendientes[clave]
        while len(self._pendientes) >= self._maximo:
            del self._pendientes[next(iter(self._pendientes))]

    def pedir(self, comando: str, cwd: str) -> str:
        """El id de la confirmación pendiente de este comando (la crea si falta)."""
        self._podar()
        for clave, pendiente in self._pendientes.items():
            mismo = (pendiente.comando, pendiente.cwd) == (comando, cwd)
            if mismo and not pendiente.aprobada:
                return clave
        clave = secrets.token_urlsafe(16)
        self._pendientes[clave] = _Pendiente(
            comando, cwd, self._reloj() + self._caducidad_s
        )
        return clave

    def aprobar(self, clave: str) -> bool:
        """Marca la confirmación como aprobada; False si no existe o caducó."""
        self._podar()
        pendiente = self._pendientes.get(clave)
        if pendiente is None:
            return False
        pendiente.aprobada = True
        pendiente.caduca = self._reloj() + self._caducidad_s
        return True

    def consumir(self, comando: str, cwd: str) -> bool:
        """Gasta una aprobación vigente de este comando en este `cwd`, si hay."""
        self._podar()
        for clave, pendiente in self._pendientes.items():
            if pendiente.aprobada and (pendiente.comando, pendiente.cwd) == (
                comando,
                cwd,
            ):
                del self._pendientes[clave]
                return True
        return False


CONFIRMACIONES = Confirmaciones()


class EjecucionNoAutorizada(HTTPException):
    """403 o 409 con un JSON en `detail`; por el socket llega como texto JSON."""

    def __init__(self, status_code: int, detalle: dict) -> None:
        super().__init__(status_code=status_code, detail=detalle)
        self.detalle = detalle

    def __str__(self) -> str:
        return json.dumps(self.detalle, ensure_ascii=False)


def _detalle(decision: Decision, contexto: ContextoDePuerta, comando: str) -> dict:
    return {
        "comando": comando,
        "riesgo": decision.riesgo.value,
        "modo": {"agente": contexto.agente.value, "permiso": contexto.permiso.value},
        "motivo": decision.motivo,
    }


def autorizar_comando(
    comando: str, cwd: str, confirmaciones: Confirmaciones | None = None
) -> None:
    """Deja pasar el comando o lanza `EjecucionNoAutorizada` sin haberlo ejecutado."""
    confirmaciones = confirmaciones if confirmaciones is not None else CONFIRMACIONES
    contexto = leer_contexto()
    decision = decidir_comando(comando, contexto)
    if decision.accion is Accion.PERMITIR:
        return
    detalle = _detalle(decision, contexto, comando)
    if decision.accion is Accion.DENEGAR:
        raise EjecucionNoAutorizada(403, {"error": "comando_denegado", **detalle})
    if confirmaciones.consumir(comando, cwd):
        return
    clave = confirmaciones.pedir(comando, cwd)
    raise EjecucionNoAutorizada(
        409,
        {
            "error": "requiere_confirmacion",
            "confirmacion": clave,
            **detalle,
            "confirmar": {"metodo": "POST", "ruta": f"/api/confirmaciones/{clave}"},
        },
    )


def _envolver_bash(servicio) -> None:
    """Hace que `start_bash_command` pase por la puerta (idempotente)."""
    original = servicio.start_bash_command
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    async def start_bash_command(self, request):
        autorizar_comando(request.command, request.cwd or "")
        return await original(self, request)

    setattr(start_bash_command, _MARCA, True)
    servicio.start_bash_command = start_bash_command


def _autenticar(request: Request, token: str) -> None:
    """Bearer nuestro o la clave de sesión del vendor, más loopback."""
    autorizacion = request.headers.get("authorization")
    if not autorizacion:
        clave = request.headers.get("x-session-api-key")
        if clave:
            autorizacion = f"Bearer {clave}"
    try:
        check_request_security(
            request.client.host if request.client else None,
            request.headers.get("host"),
            request.headers.get("origin"),
            autorizacion,
            token,
        )
    except SecurityError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e


def _registrar_rutas(app, token: str) -> None:
    @app.post("/api/confirmaciones/{confirmacion}")
    async def aprobar_confirmacion(confirmacion: str, request: Request):
        _autenticar(request, token)
        if not CONFIRMACIONES.aprobar(confirmacion):
            raise HTTPException(
                status_code=404, detail="confirmación desconocida o caducada"
            )
        return {"aprobada": True, "caduca_en_s": int(CADUCIDAD_S)}


def instalar_gate_ejecucion(app, token: str) -> None:
    """Engancha la puerta en el servidor vendido y abre la ruta de confirmación.

    Se llama una vez desde `create_app`, con el vendor ya importado. Es
    idempotente: montar dos apps en el mismo proceso no envuelve dos veces.
    """
    from openhands.agent_server.bash_service import BashEventService

    _envolver_bash(BashEventService)
    _registrar_rutas(app, token)
