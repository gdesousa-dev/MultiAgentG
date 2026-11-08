"""Cablea la puerta de ejecución en el servidor vendido (P-021).

`application.command_gate` decide; aquí se lee la configuración de verdad
(`prefs.toml`, `permisos.toml`, `hooks.toml` del directorio de estado) y se
corta la ejecución ANTES de que ocurra. Nada de esto toca `vendor/`: se engancha
en tiempo de ejecución al único sitio por el que pasa todo comando de la ruta
bash vendida.

Dónde se corta y por qué ahí:

- Ruta bash: `BashEventService.start_bash_command` es lo que llaman las dos
  rutas REST (`/api/bash/execute_bash_command` y `/api/bash/start_bash_command`),
  las dos equivalentes por conversación (`/api/conversations/{id}/bash/...`) y
  el socket `/sockets/bash-events` de la interfaz. Cortar en la ruta dejaría
  fuera las otras tres vías; aquí no hay otra manera de ejecutar un comando de
  esa familia.
- Agente: `Agent._requires_user_confirmation` es lo único que consulta el
  vendor, para cada tanda de acciones del modelo, antes de ejecutarlas. Se
  engancha ahí y no en la política de la conversación porque esa se fija al
  crearla (y se guarda): una conversación creada con `NeverConfirm`, o creada
  antes de cambiar el modo, o rearrancada después, ignoraría el modo. Además las
  conversaciones nuevas nacen con la política mínima del modo (`preguntar` →
  `AlwaysConfirm`), para que `confirmation_policy` no mienta.

Cómo se responde en la ruta bash:

- denegado: 403 con `{"error": "comando_denegado", "motivo": …}`.
- necesita confirmación: 409 con `{"error": "requiere_confirmacion",
  "confirmacion": <id>, "comando", "riesgo", "modo", "motivo", "confirmar":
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

Los demás sitios donde el servidor vendido lanza un comando por orden de un
cliente (servidores MCP stdio, hooks de comando) se cortan en `gate_superficies`,
con esta misma decisión y estas mismas confirmaciones. Los mensajes de las
conversaciones van por `gate_mensajes`: `pre_message` antes de que salgan hacia
el agente y `post_message` cuando la respuesta ya llegó (P-043). El comando de un
agente ACP (`acp_command` de la conversación) se corta donde nace la conversación,
con la lista cerrada de `acp_permitidos` por delante: lo que el manifiesto de la
aplicación aprueba se lanza sin preguntar y lo demás pasa por esta puerta.

Cómo se responde en una conversación: lo denegado se marca como bloqueado y el
agente lo lee como un rechazo con su motivo; lo que hay que confirmar deja la
conversación en `waiting_for_confirmation`, que es lo que la interfaz pinta con
sus botones de aceptar y rechazar (`.../events/respond_to_confirmation`).
"""

import functools
import json
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    Decision,
    decidir_comando,
    decidir_entrada,
    decidir_recursos,
)
from multiagentg.application.gate_rutas import RUTAS_DE_PROCESO
from multiagentg.application.hooks import HOOKS_ANTERIORES
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.mcp import (
    NombreMcpInvalido,
    nombre_mcp,
    servidor_y_herramienta,
)
from multiagentg.domain.risk.modes import (
    AgentMode,
    PermissionMode,
    politica_minima_conversacion,
)
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
)
from multiagentg.infrastructure.automatizaciones import politica as politica_de_corridas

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
    pre_tool = modo_de_hook("pre_tool")
    protegidas, variables = _rutas_y_variables()
    return ContextoDePuerta(
        agente=agente,
        permiso=permiso,
        reglas=reglas,
        pre_tool=pre_tool,
        rutas_protegidas=protegidas,
        variables=variables,
    )


def modo_de_hook(nombre: str) -> str:
    """El modo de un hook de `hooks.toml`, leído en cada decisión.

    Si el fichero no se puede leer no se acierta: el hook anterior cae en `ask`
    (se pregunta) y el posterior en `deny` (se detiene), que es el lado que
    frena en los dos casos.
    """
    try:
        return str(mag_api.modo_hook(nombre))
    except mag_api.MagApiError:
        return "ask" if nombre in HOOKS_ANTERIORES else "deny"


def _rutas_y_variables() -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """El `.env` del estado y `/proc/*/environ`…, y las variables con que se nombran.

    El `.env` del estado lleva el token de sesión y el entorno, la línea de órdenes
    y la memoria del servidor (`/proc`, ver `RUTAS_DE_PROCESO`) lo llevan también
    (P-075). Lo protegido no depende de `permisos.toml`: quitar la regla `read
    *.env` para poder leer el `.env` de un proyecto no deja al agente leer el del
    estado.
    """
    estado = doctor.default_state_dir()
    variables = [("MULTIAGENTG_HOME", str(estado))]
    try:
        hogar = str(Path.home())
    except RuntimeError:
        hogar = ""
    if hogar:
        variables += [("HOME", hogar), ("USERPROFILE", hogar)]
    return (str(estado / ".env"), *RUTAS_DE_PROCESO), tuple(variables)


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

    def pedir_operacion(self, operacion: str) -> str:
        """El id de la confirmación pendiente de esta operación (la crea si falta).

        Una operación no es un comando: es la huella de lo que se va a aprobar
        (herramienta, argumentos y contexto, ver `application.hooks`). La
        maquinaria es la misma —id que no se adivina, un solo uso, cinco
        minutos— porque una confirmación no depende de qué es lo que se confirma.
        """
        return self.pedir(operacion, "")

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

    def consumir_operacion(self, operacion: str) -> bool:
        """Gasta una aprobación vigente de esta operación, si hay.

        La comparación es exacta: otra operación —aunque sea la misma con otros
        argumentos— no gasta esta aprobación.
        """
        return self.consumir(operacion, "")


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
    comando: str,
    cwd: str,
    confirmaciones: Confirmaciones | None = None,
    *,
    sin_supervision: bool = False,
) -> None:
    """Deja pasar el comando o lanza `EjecucionNoAutorizada` sin haberlo ejecutado.

    `sin_supervision` es para quien no tiene a nadie delante que pueda confirmar
    (una corrida de automatización): lo que pediría confirmación se deniega en el
    acto, con el motivo de la política de corridas, en vez de quedarse esperando
    una respuesta que no va a llegar.
    """
    confirmaciones = confirmaciones if confirmaciones is not None else CONFIRMACIONES
    contexto = leer_contexto()
    decision = decidir_comando(comando, contexto, cwd or None)
    if decision.accion is Accion.PERMITIR:
        return
    detalle = _detalle(decision, contexto, comando)
    if decision.accion is Accion.DENEGAR:
        raise EjecucionNoAutorizada(403, {"error": "comando_denegado", **detalle})
    if sin_supervision:
        raise EjecucionNoAutorizada(
            403,
            {
                "error": "comando_denegado",
                **detalle,
                "motivo": politica_de_corridas.MOTIVO_SIN_SUPERVISION,
            },
        )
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


def autenticar_peticion(request: Request, token: str) -> None:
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
        autenticar_peticion(request, token)
        if not CONFIRMACIONES.aprobar(confirmacion):
            raise HTTPException(
                status_code=404, detail="confirmación desconocida o caducada"
            )
        return {"aprobada": True, "caduca_en_s": int(CADUCIDAD_S)}


# --- Las acciones del agente -------------------------------------------------

#: Lo único que el vendor nunca pide confirmar cuando va solo en el turno.
_SIN_CONFIRMAR = frozenset({"finish", "think"})
#: Herramientas cuyo único efecto es escribir el plan (`PLAN.md`) o la lista de
#: tareas: lo que un agente en modo `plan` debe poder hacer. Sin esto, el modo
#: `plan` dejaría sin funcionar al planificador de la interfaz.
_HERRAMIENTAS_DE_PLAN = frozenset({"planning_file_editor", "task_tracker"})
#: Un agente cuyas herramientas son todas de esta lista no puede cambiar nada
#: fuera del plan: busca, piensa, termina y escribe `PLAN.md`. No tiene nada que
#: confirmar, y pedirlo dejaría colgado al planificador de la interfaz (que crea
#: su conversación con `NeverConfirm` y no pinta botones de confirmar) con el
#: modo por defecto. Una herramienta desconocida —una de MCP, por ejemplo— saca
#: al agente de esta lista.
_SIN_EFECTOS = frozenset({"finish", "think", "glob", "grep"}) | _HERRAMIENTAS_DE_PLAN
_TERMINAL = "terminal"
_EDITOR = "file_editor"
_BUSQUEDAS = frozenset({"grep", "glob"})
_PARCHE = "apply_patch"
#: Las rutas que nombra un parche: lo que crea, cambia, borra o mueve.
_RUTAS_DEL_PARCHE = re.compile(
    r"^\*\*\* (?:Update File|Add File|Delete File|Move to): (.+?)[ \t]*$",
    re.MULTILINE,
)
#: Las teclas con nombre que la herramienta terminal manda a un proceso en marcha
#: (`C-c`, `C-d`, `UP`, `ENTER`…): no son texto que un shell pueda ejecutar.
_TECLAS = frozenset(
    {"UP", "DOWN", "LEFT", "RIGHT", "HOME", "END", "PGUP", "PGDN"}
    | {"TAB", "ESC", "BS", "ENTER"}
)
_CONTROL = re.compile(r"C-[A-Za-z]")


def agente_sin_efectos(nombres) -> bool:
    """True si todas las herramientas de un agente son de las que no cambian nada."""
    return set(nombres) <= _SIN_EFECTOS


def es_tecla(texto: str) -> bool:
    """True si el texto es una tecla con nombre y no algo que escribir en el terminal."""
    texto = texto.strip()
    return bool(_CONTROL.fullmatch(texto)) or texto in _TECLAS


def _comando_de_terminal(accion) -> str | None:
    if accion.tool_name != _TERMINAL:
        return None
    comando = getattr(accion.action, "command", None)
    return comando if isinstance(comando, str) else None


def _recursos_de(accion) -> tuple[tuple[str, str], ...]:
    """Las rutas `(read|edit, ruta)` sobre las que actúa una acción del agente.

    El editor de ficheros lee o edita la suya; `grep` y `glob`, si traen ruta, la
    leen; `apply_patch` edita cada fichero del parche (incluidos los destinos de
    un `Move to`). El resto de las herramientas no tienen ruta.
    """
    datos = accion.action
    if accion.tool_name == _EDITOR:
        ruta = getattr(datos, "path", None)
        if not isinstance(ruta, str):
            return ()
        leer = getattr(datos, "command", None) == "view"
        return (("read" if leer else "edit", ruta),)
    if accion.tool_name in _BUSQUEDAS:
        ruta = getattr(datos, "path", None)
        return (("read", ruta),) if isinstance(ruta, str) and ruta else ()
    if accion.tool_name == _PARCHE:
        parche = getattr(datos, "patch", None)
        if not isinstance(parche, str):
            return ()
        return tuple(("edit", ruta) for ruta in _RUTAS_DEL_PARCHE.findall(parche))
    return ()


def _riesgo_declarado(accion) -> SecurityRisk:
    """El riesgo que el modelo declaró para la acción, en la escala del dominio."""
    bruto = getattr(accion, "security_risk", None)
    try:
        return SecurityRisk(str(getattr(bruto, "value", bruto)))
    except ValueError:
        return SecurityRisk.UNKNOWN


def _definicion_mcp(herramientas, tool_name):
    """The tool definition if it comes from an MCP server, or None.

    The vendor marks its MCP tools with the definition the server returned
    (`mcp_tool`, see `openhands.sdk.mcp.tool.MCPToolDefinition`); the built-in
    ones have none. It is read by attribute and not by type so that the vendor
    is not imported here: this module loads and is tested without it.
    """
    definicion = herramientas.get(tool_name) if herramientas else None
    return definicion if getattr(definicion, "mcp_tool", None) is not None else None


def _servidores_del_cliente(definicion) -> tuple[str, ...]:
    """The MCP servers that the tool's client has configured.

    The vendor opens ONE client for every server of the conversation
    (`create_mcp_tools`), and it is that client's transport which knows their
    names. If the chain breaks at any link —a client with a single transport, a
    provider of its own— there is no telling which server the tool came from,
    and without a server there is no MCP name for a rule to name.
    """
    cliente = getattr(getattr(definicion, "executor", None), "client", None)
    config = getattr(getattr(cliente, "transport", None), "config", None)
    servidores = getattr(config, "mcpServers", None) or {}
    return tuple(str(nombre) for nombre in servidores)


def identidad_mcp_de_accion(herramientas, accion) -> str | None:
    """`mcp:<server>:<tool>` of the tool of an action, if it has one.

    `domain.risk.mcp.nombre_mcp` builds it, and that is the only place where the
    format exists: a rule of `permisos.toml` names the tool with it, and the
    decision is shown with it (the reason the agent reads and the confirmation
    JSON, which is what the UI sees). If it cannot be built —the tool is not
    MCP, its server is unknown, or its name does not fit the format— None is
    returned: the action is decided the way it was decided before, without a
    rule by name, and never with a broken name.
    """
    definicion = _definicion_mcp(herramientas, getattr(accion, "tool_name", ""))
    if definicion is None:
        return None
    servidores = _servidores_del_cliente(definicion)
    if not servidores:
        return None
    partes = servidor_y_herramienta(
        str(getattr(definicion.mcp_tool, "name", "")), servidores
    )
    if partes is None:
        return None
    try:
        return nombre_mcp(*partes)
    except NombreMcpInvalido:
        return None


def _argumentos_de_mcp(accion) -> str:
    """The arguments of the call, against which the pattern is tested.

    As with `bash` (the command) and with `read`/`edit` (the path), the pattern
    of `permisos.toml` looks at the input of the tool; here those are its
    arguments, as JSON with the keys sorted, so that a pattern can talk about
    their content (the pattern `*"/etc/*` of a rule naming a file server's
    tool).
    """
    datos = getattr(accion.action, "data", None)
    if isinstance(datos, Mapping):
        return json.dumps(dict(datos), sort_keys=True, ensure_ascii=False, default=str)
    return "" if datos is None else str(datos)


def _recurso_de_mcp(herramientas, accion) -> tuple[str, str] | None:
    """`(identity, arguments)` of an MCP action, for the permission rules.

    It is the same mechanism the `read`/`edit` paths use —`(tool, input)`, the
    last matching rule winning— with the MCP identity as the tool name: there is
    no parallel mechanism for MCP.
    """
    identidad = identidad_mcp_de_accion(herramientas, accion)
    return None if identidad is None else (identidad, _argumentos_de_mcp(accion))


def decidir_accion(
    herramientas, accion, contexto: ContextoDePuerta, cwd: str | None = None
) -> Decision:
    """The decision for an action of the agent (an `ActionEvent` of the vendor).

    A command of the `terminal` tool goes through the SAME decision as the bash
    route, so a command is treated the same wherever it comes from; a keystroke
    for the running process (`is_input`) is not a command. The tools with a path
    (file editor, `grep`, `glob`, `apply_patch`) bring it to the `read`/`edit`
    rules. MCP tools bring their identity (`mcp:<server>:<tool>`, P-042), so a
    rule of `permisos.toml` can name them. The rest depend only on the modes, on
    the hook and on whether they declare themselves read-only.
    """
    comando = _comando_de_terminal(accion)
    if comando is not None:
        entrada = getattr(accion.action, "is_input", False) is True
        if entrada and es_tecla(comando):
            return decidir_entrada(contexto)
        return decidir_comando(comando, contexto, cwd)
    recursos = _recursos_de(accion)
    recurso_mcp = _recurso_de_mcp(herramientas, accion)
    if recurso_mcp is not None:
        recursos = (*recursos, recurso_mcp)
    anotaciones = getattr(herramientas.get(accion.tool_name), "annotations", None)
    solo_lectura = (
        bool(getattr(anotaciones, "readOnlyHint", False))
        or (bool(recursos) and all(tipo == "read" for tipo, _ in recursos))
        or accion.tool_name in _HERRAMIENTAS_DE_PLAN
    )
    return decidir_recursos(
        solo_lectura=solo_lectura,
        riesgo=_riesgo_declarado(accion),
        contexto=contexto,
        recursos=recursos,
        cwd=cwd,
    )


def _directorio_de_trabajo(state) -> str | None:
    """El espacio de trabajo de la conversación, si el estado lo dice.

    Es lo más cercano que hay al directorio del terminal: una acción no lleva su
    `cwd` y el agente puede haberlo cambiado con un `cd`.
    """
    espacio = getattr(state, "workspace", None)
    ruta = getattr(espacio, "working_dir", None)
    return str(ruta) if ruta else None


def pasar_por_la_puerta(herramientas, state, acciones, espera) -> bool:
    """Aplica la puerta a las acciones que el agente acaba de pedir.

    Las denegadas se marcan como bloqueadas en el estado de la conversación: el
    vendor las convierte en un rechazo que el agente lee (con el motivo) en vez
    de ejecutarlas, y eso vale también si luego se acepta el resto. Si alguna
    necesita confirmación, deja el estado en `espera` (el que pinta los botones
    de la interfaz) y devuelve True. Un agente sin efectos (ver `_SIN_EFECTOS`)
    nunca pide: solo puede ser denegado.
    """
    if not acciones:
        return False
    if len(acciones) == 1 and acciones[0].tool_name in _SIN_CONFIRMAR:
        return False
    contexto = leer_contexto()
    cwd = _directorio_de_trabajo(state)
    puede_pedir = not agente_sin_efectos(herramientas)
    sin_nadie = politica_de_corridas.es_espacio_de_corrida(cwd)
    hay_que_pedir = False
    for accion in acciones:
        decision = decidir_accion(herramientas, accion, contexto, cwd)
        if decision.accion is Accion.DENEGAR:
            state.block_action(accion.id, decision.motivo)
        elif decision.accion is Accion.CONFIRMAR and puede_pedir:
            if sin_nadie:
                # Corrida de automatización: no hay quien confirme. Lo que
                # pediría confirmación se deniega (política de las corridas sin
                # supervisión), y la conversación no se queda esperando.
                state.block_action(
                    accion.id, politica_de_corridas.MOTIVO_SIN_SUPERVISION
                )
            else:
                hay_que_pedir = True
    if hay_que_pedir:
        state.execution_status = espera
    return hay_que_pedir


def _envolver_agente(agente) -> None:
    """La puerta decide antes de que el agente ejecute, con el vendor o sin él.

    Se llama a la puerta ANTES de a la política del vendor: lo denegado queda
    bloqueado aunque el vendor pida confirmación y el usuario la acepte. Lo
    que el vendor ya pide por su política sigue pidiéndose (gana lo más
    estricto) y lo que pide la puerta se pide aunque la política de la
    conversación sea `NeverConfirm`, que es lo que traen las conversaciones de
    la API y las de la interfaz por defecto.
    """
    original = agente._requires_user_confirmation
    if getattr(original, _MARCA, False):
        return
    from openhands.sdk.conversation.state import ConversationExecutionStatus

    espera = ConversationExecutionStatus.WAITING_FOR_CONFIRMATION

    @functools.wraps(original)
    def _requires_user_confirmation(self, state, action_events):
        pide = pasar_por_la_puerta(self.tools_map, state, action_events, espera)
        return original(self, state, action_events) or pide

    setattr(_requires_user_confirmation, _MARCA, True)
    agente._requires_user_confirmation = _requires_user_confirmation


def politica_para_conversacion_nueva(
    politica, contexto: ContextoDePuerta, herramientas=None, *, sin_supervision=False
):
    """La política con la que nace una conversación: la pedida, sin rebajar el modo.

    Es lo que se ve en `confirmation_policy` al consultar la conversación. La
    decisión de cada acción la toma `pasar_por_la_puerta`; esto evita que la
    conversación diga `NeverConfirm` mientras el modo es `preguntar`. Si se
    conocen las herramientas del agente y ninguna cambia nada (el planificador),
    se respeta la política pedida: con `AlwaysConfirm` el vendor le pediría
    confirmar hasta cada búsqueda.
    """
    if sin_supervision:
        # Una corrida sin nadie delante no puede esperar una confirmación: la
        # puerta deniega lo que la pediría (`pasar_por_la_puerta`), así que la
        # conversación conserva la política con que se creó.
        return politica
    from openhands.sdk.security.confirmation_policy import AlwaysConfirm

    if herramientas is not None and agente_sin_efectos(herramientas):
        return politica
    minima = politica_minima_conversacion(contexto.permiso)
    if minima == "AlwaysConfirm" and not isinstance(politica, AlwaysConfirm):
        return AlwaysConfirm()
    return politica


def _herramientas_del_agente(request) -> list[str] | None:
    """Los nombres de las herramientas que pide la petición, o None si no se saben.

    No se saben cuando el agente se resuelve en el servidor (perfil) o trae
    servidores MCP, que añaden herramientas al arrancar.
    """
    agente = getattr(request, "agent", None)
    if agente is None or getattr(agente, "mcp_config", None):
        return None
    return [herramienta.name for herramienta in getattr(agente, "tools", None) or []]


def _envolver_conversaciones(servicio) -> None:
    """Las conversaciones nuevas heredan del modo activo la política mínima.

    Aquí se decide también el comando ACP de la petición (`acp_permitidos`).
    """
    # Import tardío: `acp_permitidos` usa esta misma puerta para todo lo que no
    # está en su lista cerrada.
    from multiagentg.infrastructure.agent_server.acp_permitidos import (
        autorizar_conversacion_acp,
    )

    for nombre in ("start_conversation", "start_acp_conversation"):
        original = getattr(servicio, nombre)
        if getattr(original, _MARCA, False):
            continue

        def envolver(original):
            @functools.wraps(original)
            async def arrancar(self, request):
                # El comando ACP de la petición se decide ANTES de crear nada: si
                # no está en la lista cerrada (`acp_permitidos`) pasa por esta
                # misma puerta y responde 403 o 409 sin lanzar el agente.
                autorizar_conversacion_acp(request)
                carpeta = getattr(
                    getattr(request, "workspace", None), "working_dir", None
                )
                politica = politica_para_conversacion_nueva(
                    request.confirmation_policy,
                    leer_contexto(),
                    _herramientas_del_agente(request),
                    sin_supervision=politica_de_corridas.es_espacio_de_corrida(carpeta),
                )
                if politica is not request.confirmation_policy:
                    request = request.model_copy(
                        update={"confirmation_policy": politica}
                    )
                return await original(self, request)

            setattr(arrancar, _MARCA, True)
            return arrancar

        setattr(servicio, nombre, envolver(original))


def instalar_gate_ejecucion(app, token: str) -> None:
    """Engancha la puerta en el servidor vendido y abre la ruta de confirmación.

    Se llama una vez desde `create_app`, con el vendor ya importado. Es
    idempotente: montar dos apps en el mismo proceso no envuelve dos veces.
    """
    from openhands.agent_server.bash_service import BashEventService
    from openhands.agent_server.conversation_service import ConversationService
    from openhands.sdk.agent import Agent

    _envolver_bash(BashEventService)
    _envolver_agente(Agent)
    _envolver_conversaciones(ConversationService)
    _registrar_rutas(app, token)

    from multiagentg.infrastructure.agent_server.gate_mensajes import (
        instalar_gate_mensajes,
    )
    from multiagentg.infrastructure.agent_server.gate_superficies import (
        instalar_gate_superficies,
    )

    instalar_gate_mensajes()
    instalar_gate_superficies()
