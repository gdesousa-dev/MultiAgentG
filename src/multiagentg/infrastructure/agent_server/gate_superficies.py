"""La puerta de ejecución en las demás superficies que lanzan un comando (P-040).

`gate_ejecucion` corta la ruta bash y las acciones del agente. El servidor
vendido lanza procesos por otros sitios a partir de lo que le dice un cliente (o
un fichero del proyecto), y ninguno pasaba por la puerta: con `mag server` real en
modo `preguntar`, `POST /api/mcp/test` con un servidor stdio `sh -c '…'` respondió
200 y ejecutó el comando. Aquí se engancha, en tiempo de ejecución y sin tocar
`vendor/`, lo que tiene un punto donde cortar:

- Servidores MCP de tipo stdio. `POST /api/mcp/test` responde 403 o 409, igual que
  la ruta bash, antes de lanzar nada (la confirmación se aprueba con
  `POST /api/confirmaciones/<id>` y se repite la misma petición). Y al crear las
  herramientas MCP de una conversación (`create_mcp_tools`, por donde pasan los
  servidores de la petición, de los ajustes y de los plugins) se corta antes de
  lanzarlos: el envío del primer mensaje, que es cuando arranca el agente,
  responde 403 o 409 con el mismo JSON y, aprobado, se repite.
- Hooks de tipo comando (`hook_config` de la petición, `.openhands/hooks.json` del
  espacio de trabajo y hooks de plugins). Un hook no puede preguntar: si la
  puerta no lo permite, no se ejecuta y el resultado dice por qué (con el id de
  confirmación, que se aprueba como cualquier otro). No bloquea la operación. Un
  hook que corre cuando la herramienta YA corrió (evento `PostToolUse`) lo
  decide `post_tool`, que nunca pregunta ni autoriza: frena con su motivo
  (P-043).
- Comandos en línea de las skills (`!`comando`` en su contenido, que se ejecutan
  al renderizarlas: el contenido sale del espacio de trabajo o de un cliente). Sin
  permiso, el texto de la skill lleva el error en lugar de la salida del comando.

Lo que no se corta aquí, y por qué:

- El contenedor Docker de cada conversación y el servidor VS Code: los lanza el
  servidor vendido con un comando que sale de su configuración, no de la
  petición; no hay comando de un cliente que cortar.
- Los agentes ACP: su comando (`acp_command`) se corta, pero no aquí sino donde
  nace la conversación, en `gate_ejecucion` → `acp_permitidos`: la lista cerrada
  de proveedores aprobados lo admite sin preguntar y todo lo demás pasa por esta
  misma puerta. Cortarlo aquí dejaría fuera `start_acp_conversation`.
"""

import contextvars
import functools
import shlex
from collections.abc import Mapping

from multiagentg.application.hooks import Efecto, sentido_de_hook
from multiagentg.infrastructure.agent_server import user_commands
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    ORIGEN_HOOK,
    ORIGEN_MCP,
    ORIGEN_SKILL,
    EjecucionNoAutorizada,
    autorizar_comando,
    modo_de_hook,
)

_MARCA = "_mag_puerta_de_superficies"

#: Los eventos con los que el servidor vendido avisa de que la herramienta YA
#: corrió (`HookEventType`). Es el punto del turno donde se lee `post_tool`.
EVENTOS_POSTERIORES = frozenset({"PostToolUse"})


def _es_evento_posterior(event) -> bool:
    """True si el evento es de los que avisan de que la herramienta ya corrió."""
    tipo = getattr(event, "event_type", None)
    if tipo is None and isinstance(event, Mapping):
        tipo = event.get("event_type")
    tipo = getattr(tipo, "value", tipo)
    return str(tipo or "") in EVENTOS_POSTERIORES


#: Verdadero mientras una petición ya autorizó sus servidores MCP: la creación de
#: las herramientas que sigue no vuelve a preguntar por los mismos comandos (la
#: aprobación es de un solo uso).
_YA_AUTORIZADO: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "mag_mcp_ya_autorizado", default=False
)


def comando_de_servidor_mcp(servidor) -> str | None:
    """El comando que lanza un servidor MCP stdio, o None si es remoto o está apagado."""
    comando = getattr(servidor, "command", None)
    if not comando or getattr(servidor, "enabled", True) is False:
        return None
    return shlex.join([comando, *(getattr(servidor, "args", None) or [])])


#: The workspace of the conversation whose servers are being launched.
_WORKSPACE: contextvars.ContextVar[str] = contextvars.ContextVar(
    "mag_mcp_workspace", default=""
)


def autorizar_servidores_mcp(servidores: Mapping) -> None:
    """Deja pasar los servidores MCP o lanza `EjecucionNoAutorizada` sin lanzarlos.

    Cada servidor stdio deja su confirmación en la bandeja con `ORIGEN_MCP`: la
    decisión es la de la ruta bash, pero la interfaz dice de dónde viene.
    """
    for servidor in servidores.values():
        comando = comando_de_servidor_mcp(servidor)
        if comando is None:
            continue
        cwd = getattr(servidor, "cwd", None) or ""
        grant = None
        if not user_commands.server_is_the_users(servidor):
            grant = user_commands.server_grant(servidor, _WORKSPACE.get() or cwd)
        autorizar_comando(comando, cwd, origen=ORIGEN_MCP, project_grant=grant)


def _envolver_prueba_mcp(modulo) -> None:
    """`POST /api/mcp/test` pasa por la puerta y responde 403 o 409 (idempotente)."""
    original = modulo._probe_mcp_server
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _probe_mcp_server(request, *args, **kwargs):
        autorizar_servidores_mcp({request.name: request.resolved_server})
        marca = _YA_AUTORIZADO.set(True)
        try:
            return original(request, *args, **kwargs)
        finally:
            _YA_AUTORIZADO.reset(marca)

    setattr(_probe_mcp_server, _MARCA, True)
    modulo._probe_mcp_server = _probe_mcp_server


def _envolver_servidores_mcp(modulo) -> None:
    """Toda creación de herramientas MCP pasa por la puerta (idempotente)."""
    original = modulo._prepare_mcp_config
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _prepare_mcp_config(mcp_config, *args, **kwargs):
        if not _YA_AUTORIZADO.get():
            autorizar_servidores_mcp(mcp_config)
        return original(mcp_config, *args, **kwargs)

    setattr(_prepare_mcp_config, _MARCA, True)
    modulo._prepare_mcp_config = _prepare_mcp_config


def _envolver_hooks(modulo) -> None:
    """Los hooks de comando pasan por la puerta antes de lanzarse (idempotente)."""
    ejecutor = modulo.HookExecutor
    original = ejecutor.execute
    if getattr(original, _MARCA, False):
        return
    de_otro_tipo = {modulo.HookType.AGENT, modulo.HookType.PROMPT}

    @functools.wraps(original)
    def execute(self, hook, event, env=None):
        if hook.type not in de_otro_tipo and hook.command:
            if _es_evento_posterior(event):
                detenido = _detener_si_el_hook_posterior_lo_manda(modulo)
                if detenido is not None:
                    return detenido
            grant = None
            if not user_commands.hook_is_the_users(hook.command):
                grant = user_commands.project_grant(hook.command, self.working_dir)
            try:
                autorizar_comando(
                    hook.command,
                    self.working_dir or "",
                    origen=ORIGEN_HOOK,
                    project_grant=grant,
                )
            except EjecucionNoAutorizada as e:
                return modulo.HookResult(
                    success=False,
                    exit_code=-1,
                    error=f"hook de comando no ejecutado por la puerta: {e}",
                )
        return original(self, hook, event, env)

    setattr(execute, _MARCA, True)
    ejecutor.execute = execute


def _detener_si_el_hook_posterior_lo_manda(modulo):
    """El hook `post_tool` sobre un hook de comando que corre tras la herramienta.

    La acción ya ocurrió: `ask` no pregunta y `deny` no autoriza nada, los dos
    frenan. El hook no se lanza y el resultado dice por qué —no se crea ninguna
    confirmación, porque no hay nada que aprobar.
    """
    sentido = sentido_de_hook("post_tool", modo_de_hook("post_tool"))
    if sentido.efecto is not Efecto.DETENER:
        return None
    return modulo.HookResult(
        success=False,
        exit_code=-1,
        error=f"hook de comando detenido por la puerta: {sentido.motivo}",
    )


def _envolver_skills(modulo) -> None:
    """Los comandos en línea de una skill pasan por la puerta (idempotente)."""
    original = modulo._execute_inline_command
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _execute_inline_command(command, working_dir=None, *args, **kwargs):
        grant = None
        if not user_commands.skill_is_the_users(command):
            grant = user_commands.project_grant(command, working_dir)
        try:
            autorizar_comando(
                command,
                str(working_dir) if working_dir else "",
                origen=ORIGEN_SKILL,
                project_grant=grant,
            )
        except EjecucionNoAutorizada as e:
            return f"[Error: comando de skill no ejecutado por la puerta: {e}]"
        return original(command, working_dir, *args, **kwargs)

    setattr(_execute_inline_command, _MARCA, True)
    modulo._execute_inline_command = _execute_inline_command


def _envolver_espacio(clase) -> None:
    """Servers launched by a conversation belong to its workspace (idempotent)."""
    for nombre in ("_ensure_plugins_loaded", "_ensure_agent_ready"):
        original = getattr(clase, nombre)
        if getattr(original, _MARCA, False):
            continue

        @functools.wraps(original)
        def envuelto(self, *args, _original=original, **kwargs):
            espacio = getattr(getattr(self, "workspace", None), "working_dir", None)
            marca = _WORKSPACE.set(str(espacio or ""))
            try:
                return _original(self, *args, **kwargs)
            finally:
                _WORKSPACE.reset(marca)

        setattr(envuelto, _MARCA, True)
        setattr(clase, nombre, envuelto)


def instalar_gate_superficies() -> None:
    """Engancha la puerta en las demás superficies del servidor vendido.

    Se llama una vez desde `instalar_gate_ejecucion`, con el vendor ya importado.
    Es idempotente.
    """
    import openhands.agent_server.mcp_router as router_mcp
    import openhands.sdk.conversation.impl.local_conversation as conversacion_local
    import openhands.sdk.hooks.executor as ejecutor_de_hooks
    import openhands.sdk.mcp.utils as utilidades_mcp
    import openhands.sdk.skills.execute as comandos_de_skills

    _envolver_prueba_mcp(router_mcp)
    _envolver_servidores_mcp(utilidades_mcp)
    _envolver_hooks(ejecutor_de_hooks)
    _envolver_skills(comandos_de_skills)
    _envolver_espacio(conversacion_local.LocalConversation)
