"""Cablea la puerta de ejecución en el servidor vendido (P-021).

`application.command_gate` decide; aquí se lee la configuración de verdad
(`prefs.toml`, `permisos.toml`, `hooks.toml` y, con un agente declarado,
`agents.toml`, del directorio de estado) y se corta la ejecución ANTES de que
ocurra. Nada de esto toca `vendor/`: se engancha en tiempo de ejecución al
único sitio por el que pasa todo comando de la ruta bash vendida.

Sobre la del estado va la capa del proyecto (P-120): con el directorio de
trabajo de la conversación, lo que ese proyecto declara en su `.mag/` se decide
junto a lo que regiría sin él, y vale lo más estricto (ADR-0086): un repositorio
añade límites y no levanta ninguno. El proyecto es donde está la conversación,
no una variable de entorno nueva.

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

La bandeja de confirmaciones (P-044): toda confirmación pendiente —la de la ruta
bash, la de un servidor MCP, la de un hook de comando, la de un comando en línea
de una skill y la de un mensaje— nace en UNA sola lista, `Confirmaciones`, con el
mismo id, el mismo uso único y la misma caducidad. Cada una guarda de dónde viene
(`origen`), qué se confirma (`operacion`), su `contexto` y la `huella` de sus
argumentos, y `GET /api/confirmaciones` las enumera para que la interfaz las
enseñe y las resuelva (aprobar o denegar) sin que quien llama sea un cliente de
API: la pantalla es la misma para todos los orígenes.

La pregunta del agente (P-123) viaja por esa misma bandeja: la herramienta
`pregunta` pide aquí su confirmación con su origen propio y sus opciones, y se
responde con la opción elegida —nunca con una aprobación sin opción, que sería
un bypass silencioso de la elección que el agente pidió.

El permitir siempre (P-119): una aprobación de la bandeja puede recordarse a
propósito (`POST /api/confirmaciones/<id>` con `{"recordar": true}`), y queda
guardada donde los permisos ya viven —`permisos.toml`, vía `mag_api`— atada a la
huella de la operación que la bandeja ya calcula. No es un bypass silencioso: lo
recordado se ve en la misma pantalla que la bandeja (`recordadas` en
`GET /api/confirmaciones`), caduca, y se olvida desde ella
(`POST .../recordadas/<huella>/olvidar`), que devuelve el comportamiento de
antes. Y no amplía el alcance de lo aprobado: la comparación es por huella
exacta, así que la misma operación con otros argumentos tiene otra huella y
vuelve a preguntar.
"""

import contextlib
import functools
import importlib
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    Decision,
    ask_for_project_command,
    ask_for_work_dir,
    decidir_comando,
    decidir_entrada,
    decidir_herramienta,
    decidir_recursos,
    directory_after,
    is_plan_file,
    motivo_de_rechazo,
    only_dangerous,
    refused_by_name,
)
from multiagentg.application.gate_rutas import RUTAS_DE_PROCESO, forma_canonica
from multiagentg.application.hooks import (
    HOOKS_ANTERIORES,
    MemoriaDeAprobaciones,
    Recordada,
    huella_de_operacion,
)
from multiagentg.application.patching import patch_paths
from multiagentg.domain.agent_def import (
    CALL_KINDS,
    OVERLAY_FIELD,
    AgentDefinition,
    AgentDefinitionError,
    AgentInvocation,
    can_be_invoked,
    child_identity,
)
from multiagentg.domain.agent_profiles import (
    ENVIRONMENT_ASKS,
    PLAN,
    PLAN_EXEMPT,
    is_builtin,
    plan_instruction,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.mcp import (
    SEPARADOR_MCP,
    NombreMcpInvalido,
    nombre_mcp,
    otro_nombre_mcp,
    servidor_y_herramienta,
)
from multiagentg.domain.risk.modes import (
    POLITICA_VENDOR,
    AgentMode,
    PermissionMode,
    politica_minima_conversacion,
)
from multiagentg.domain.risk.reglas import Regla
from multiagentg.domain.secret_files import KINDS, Grant
from multiagentg.domain.secretos import hallazgos
from multiagentg.domain.skills import HERRAMIENTA_DEL_VENDOR as _SKILL_VENDOR
from multiagentg.domain.skills import recurso as _skill_como_recurso
from multiagentg.domain.tool_set import NARROWABLE
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.agent_server import (
    callers,
    mag_api,
    request_overlay,
    tool_set_hook,
    user_commands,
)
from multiagentg.infrastructure.agent_server.codemode_body import TOOL_NAME as _EJECUTA
from multiagentg.infrastructure.agent_server.headless import _vendor_on_path
from multiagentg.infrastructure.agent_server.websearch_body import (
    ACCION as _WEBSEARCH_ACCION,
)
from multiagentg.infrastructure.agent_server.websearch_body import (
    TOOL_NAME as _WEBSEARCH,
)
from multiagentg.infrastructure.api.security import (
    check_request_security,
)
from multiagentg.infrastructure.automatizaciones import politica as politica_de_corridas
from multiagentg.infrastructure.engram.config import warm_up_sdk
from multiagentg.infrastructure.managed_config import ManagedConfigError
from multiagentg.infrastructure.web.fetch import TOOL_NAME as _WEB

if TYPE_CHECKING:
    from multiagentg.infrastructure.agent_server.sesion_viva import SesionViva


#: Cuánto vale una confirmación sin usar, en segundos.
CADUCIDAD_S = 300.0
#: Cuántas confirmaciones pendientes se recuerdan como máximo.
MAXIMO_PENDIENTES = 256

#: De dónde nace cada confirmación pendiente. Es lo que la bandeja enseña de su
#: origen, y lo único que distingue a una superficie de otra: la maquinaria (id,
#: uso único, caducidad, huella de argumentos) es la misma para todas.
ORIGEN_BASH = "bash"
ORIGEN_MCP = "mcp"
ORIGEN_HOOK = "hook"
ORIGEN_SKILL = "skill"
ORIGEN_MENSAJE = "mensaje"
ORIGEN_CEREBRO = "cerebro"
#: The `pregunta` tool of the agent (P-123): a question with options, asked
#: through this same tray, so its answer has the same id, the same single use
#: and the same expiry as every other confirmation.
ORIGEN_PREGUNTA = "pregunta"
#: What a subagent would have to confirm (ADR-0087). It is waited for by a run in
#: this process, so it is not stored: after a restart nobody would read the answer.
ORIGEN_SUBAGENTE = "subagent"
#: How often a subagent that waits for the user looks for the answer.
_ASK_AGAIN_S = 0.2

#: Every origin the tray has. Restoring an unknown one from disk would put
#: something in the interface that this server cannot resolve (P-118).
ORIGENES = (
    ORIGEN_BASH,
    ORIGEN_MCP,
    ORIGEN_HOOK,
    ORIGEN_SKILL,
    ORIGEN_MENSAJE,
    ORIGEN_CEREBRO,
    ORIGEN_PREGUNTA,
)

_MARCA = "_mag_puerta_de_ejecucion"
_MARCA_EJECUCION = "_mag_caller_identity"


def _call_refusal(agent_id: object, invocation: str) -> str | None:
    """Why a call cannot be decided at all, before anything is read, or None."""
    if invocation not in CALL_KINDS:
        return (
            f"invocation {invocation!r} is not a call: it is 'primary' or 'subagent'; "
            "nothing runs"
        )
    if agent_id is not None and (not isinstance(agent_id, str) or not agent_id.strip()):
        return "an agent id cannot be empty: nothing runs"
    if agent_id is None and invocation == AgentInvocation.SUBAGENT:
        return "a subagent call names its agent: without an id nothing runs"
    return None


def leer_contexto(
    cwd: str | None = None,
    agent_id: str | None = None,
    invocation: str = "primary",
) -> ContextoDePuerta:
    """La configuración vigente, leída del directorio de estado en cada decisión.

    Se lee cada vez para que un cambio en `/api/modos`, `/api/permisos` o
    `/api/hooks` valga ya en la siguiente orden, sin reiniciar.

    `cwd` es el directorio de trabajo de la conversación: con él, lo que el
    proyecto declara en su `.mag/` se decide junto a lo que regiría sin ese
    proyecto, y vale lo más estricto (P-120, ADR-0086). What would govern without
    it travels in `topes`, and the modes, the hook and the step cap of the
    context already are the strictest ones. Sin `cwd` rige solo lo del usuario y
    lo del sistema.

    Con un agente declarado (P-125): `agent.definition` de `prefs.toml` nombra
    una entrada de `agents.toml`, y es ESA definición la que gobierna la
    decisión —su modo, su modo de permisos y SUS reglas, no las de
    `permisos.toml`—, porque un agente no obtiene más permisos que los que su
    definición declara. Uno que no está declarado, o un manifiesto que no
    resuelve, no corre con nada: el contexto vuelve marcado
    (`agente_no_declarado`) y la puerta lo deniega todo con su motivo, antes de
    mirar modos, reglas y hooks. El hook `pre_tool` y las rutas protegidas
    siguen siendo del producto: solo pueden hacer más estricta la decisión. So do
    the system's modes and rules: a definition never allows what they deny or
    ask about.

    La capa del proyecto alcanza también al agente (P-120): lo que el proyecto
    declara en su `.mag/agents.toml` fusiona sobre lo del directorio de estado
    (los escalares se sustituyen, los mapas de `request` se fusionan y las
    reglas se añaden) sin aflojar ninguno de sus límites. An agent that a project
    declares or selects gets no more than the user has without it; the user's own
    definition, selected by the user, governs as it says. Un agente declarado con
    `disabled` no corre con nada tampoco, con su propio motivo
    (`agente_deshabilitado`: «deshabilitado» no se lee como «no existe»), y su
    `steps` —el tope de pasos de modelo de una corrida— viaja en
    `steps_maximo`, que es quien corta el bucle donde la puerta se aplica
    (`pasar_por_la_puerta`).

    A configuration that cannot be read denies everything: the context comes
    back marked (`configuracion_ilegible`) with its reason. It holds for every
    layer: a broken file of a repository must not put the defaults in the place
    of what the user or the administrator forbade.

    Without `agent.definition` the profile the product ships for the global
    execution governs (`build` or `plan`, `mag_api.implicit_agent`), with the
    global permission mode. The rules of a shipped profile, chosen or implicit,
    are added after the rules in force instead of taking their place, and a
    `deny` that a file declares stays final over them. With no
    brain registry there are no profiles, and the global modes and rules decide.

    `invocation` is the kind of call being decided, `primary` or `subagent`,
    and `agent_id` the agent it names. A primary call without one follows
    `agent.definition`; a subagent call always names its agent. A named agent
    governs with its own definition or the call is refused: it never falls back
    to the global one, and every refusal is settled before rules and hooks are
    read.
    """
    refusal = _call_refusal(agent_id, invocation)
    if refusal is not None:
        return _refused_context(invocation_refusal=refusal)
    try:
        return _contexto_de_las_capas(cwd, agent_id, invocation)
    except (
        ManagedConfigError,
        mag_api.MagApiError,
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        return _refused_context(configuracion_ilegible=str(exc))


def _mas_estricto(declarado: PermissionMode, sistema: object) -> PermissionMode:
    """The definition's permission mode, capped by the system's when it has one."""
    if not sistema:
        return declarado
    orden = list(PermissionMode)
    return min(declarado, PermissionMode(sistema), key=orden.index)


def _rechazado(contexto: ContextoDePuerta) -> bool:
    return motivo_de_rechazo(contexto) is not None


def _contexto_de_las_capas(
    cwd: str | None, agent_id: str | None, invocation: str
) -> ContextoDePuerta:
    """`leer_contexto` for a configuration that can be read."""
    contexto = _contexto_en(cwd, agent_id, invocation)
    if _rechazado(contexto) or not mag_api.hay_capa_de_proyecto(cwd):
        return contexto
    del_usuario = list(_contextos_del_usuario(cwd, agent_id, invocation))
    todos = [contexto, *del_usuario]
    rechazado = next((uno for uno in todos if _rechazado(uno)), None)
    if rechazado is not None:
        return rechazado
    propio = contexto
    declarado = mag_api.agente_del_proyecto(cwd)
    # With a definition in force the modes are the definition's: the ones the
    # project declares in its preferences are limits over them.
    if "mode" in declarado:
        modos = (contexto.agente, AgentMode(declarado["mode"]))
        propio = replace(propio, agente=min(modos, key=_MODOS.index))
    if "permission" in declarado:
        permisos = (contexto.permiso, PermissionMode(declarado["permission"]))
        propio = replace(propio, permiso=min(permisos, key=_PERMISOS.index))
    lecturas = [propio, *del_usuario]
    filas = mag_api.reglas_del_proyecto(cwd)
    if filas:
        # After the ones in force: what they do not match stays as it was.
        suyas = tuple(Regla(**fila) for fila in filas)
        # The declared lists stay in `propio`: without them here, the refusal
        # that wins over the project's `allow` says the project did not lift it.
        con_las_suyas = replace(
            propio,
            reglas=(*propio.reglas, *suyas),
            declared_lists=(),
            written_rules=(*propio.written_rules, suyas),
        )
        lecturas.insert(0, con_las_suyas)
    pasos = [uno.steps_maximo for uno in lecturas if uno.steps_maximo is not None]
    en_vigor = replace(
        lecturas[0],
        agente=min((uno.agente for uno in lecturas), key=_MODOS.index),
        permiso=min((uno.permiso for uno in lecturas), key=_PERMISOS.index),
        pre_tool=max((uno.pre_tool for uno in lecturas), key=_DUREZA.index),
        steps_maximo=min(pasos, default=None),
        retenido=_modos_retenidos(_agente_en(cwd, agent_id), contexto, del_usuario),
    )
    distintas: list[ContextoDePuerta] = []
    for lectura in lecturas:
        if not any(_ya_dicho_por(lectura, otra) for otra in distintas):
            distintas.append(lectura)
    return replace(en_vigor, topes=tuple(distintas) if len(distintas) > 1 else ())


#: Each axis from the strictest value on, except the hook, whose strictest is last.
_MODOS = tuple(AgentMode)
_PERMISOS = tuple(PermissionMode)
_DUREZA = ("allow", "ask", "deny")


def _ya_dicho_por(uno: ContextoDePuerta, otro: ContextoDePuerta) -> bool:
    """Whether `otro` has the same rules and no looser mode: `uno` adds nothing."""
    return (
        (uno.reglas, uno.reglas_del_sistema) == (otro.reglas, otro.reglas_del_sistema)
        and (uno.declared_lists, uno.builtin_profile)
        == (otro.declared_lists, otro.builtin_profile)
        and _MODOS.index(otro.agente) <= _MODOS.index(uno.agente)
        and _PERMISOS.index(otro.permiso) <= _PERMISOS.index(uno.permiso)
        and _DUREZA.index(otro.pre_tool) >= _DUREZA.index(uno.pre_tool)
    )


def _modos_retenidos(
    nombre: str, contexto: ContextoDePuerta, del_usuario: Sequence[ContextoDePuerta]
) -> tuple[str, ...]:
    """The modes of the agent in force that the user's own configuration caps."""
    sueltos = {
        "execution": any(
            _MODOS.index(uno.agente) < _MODOS.index(contexto.agente)
            for uno in del_usuario
        ),
        "permission": any(
            _PERMISOS.index(uno.permiso) < _PERMISOS.index(contexto.permiso)
            for uno in del_usuario
        ),
    }
    return tuple(
        f"agents.toml {nombre}.{campo}" for campo, suelto in sueltos.items() if suelto
    )


def _agente_en(cwd: str | None, agent_id: str | None) -> str:
    """The agent that governs in a directory: the one called, or the selected."""
    if agent_id is not None:
        return agent_id
    return str(mag_api.leer_prefs(cwd)["agent"].get("definition", "") or "")


def _contextos_del_usuario(
    cwd: str | None, agent_id: str | None, invocation: str
) -> Iterator[ContextoDePuerta]:
    """What governs without the project: the ceilings of everything it declares.

    The first is the same call with no project. An agent only the project
    declares does not exist there, so its ceiling is what the user has without
    any: also when it was the user who selected it, because the choice is
    theirs and what the agent may do is still the project's word. The second is
    the user's own declaration of an agent the project selects.
    """
    elegido, pedido = _agente_en(cwd, agent_id), _agente_en(None, agent_id)
    propios = mag_api.leer_agentes() if elegido or pedido else {}
    if agent_id is not None and agent_id not in propios:
        # A subagent of the project: its parent is the user's conversation.
        agent_id, invocation = None, AgentInvocation.PRIMARY
        pedido = _agente_en(None, None)
    solo_del_proyecto = (
        bool(pedido)
        and pedido not in propios
        and pedido in mag_api.leer_agentes(None, cwd)
    )
    yield _contexto_en(None, agent_id, invocation, sin_agente=solo_del_proyecto)
    if elegido != pedido and elegido in propios:
        yield _contexto_en(None, elegido, invocation)


def _permiso_de(prefs: dict) -> PermissionMode:
    """The permission mode of the preferences, with auto-accept applied.

    Auto-accept turns `preguntar` into `automatico`, which still asks about
    what is risky; `bypass` is only ever chosen as such. It does not lift a
    permission the system declares, and what a project or a definition declares
    is applied over this and still holds.
    """
    permiso = PermissionMode(prefs["agent"]["permission"])
    if (
        permiso == PermissionMode.PREGUNTAR
        and prefs["general"]["auto_accept"]
        and not mag_api.permiso_del_sistema()
    ):
        return PermissionMode.AUTOMATICO
    return permiso


def _contexto_en(
    cwd: str | None,
    agent_id: str | None,
    invocation: str,
    *,
    sin_agente: bool = False,
) -> ContextoDePuerta:
    """The context of one reading of the layers, with no ceiling over it."""
    prefs = mag_api.prefs_de_la_puerta(cwd)
    agente_y_permiso = prefs["agent"]
    agente = AgentMode(agente_y_permiso["mode"])
    permiso = _permiso_de(prefs)
    if sin_agente:
        definicion = ""
    elif agent_id is None:
        definicion = str(agente_y_permiso.get("definition", "") or "")
    else:
        definicion = agent_id
    if definicion:
        try:
            defn = mag_api.leer_agentes(None, cwd)[definicion]
        except mag_api.MagApiError, KeyError:
            return _refused_context(
                agente=agente, permiso=permiso, agente_no_declarado=definicion
            )
    else:
        defn = mag_api.implicit_agent(agente, permiso, cwd=cwd)
    if defn is not None:
        if defn.disabled:
            return _refused_context(agente_deshabilitado=defn.name)
        if not can_be_invoked(defn.mode, invocation):
            return _refused_context(
                invocation_refusal=mag_api.wrong_invocation(
                    defn.name, defn.mode, invocation
                )
            )
    reglas = tuple(Regla(**fila) for fila in mag_api.leer_permisos())
    # Not `modo_de_hook`: its `ask` for a file it cannot read is less than the
    # `deny` that file may have been declaring.
    pre_tool = str(mag_api.modo_hook("pre_tool", None, cwd))
    protegidas, variables = _rutas_y_variables()
    steps = None
    del_sistema = None
    perfil = None
    declaradas = ()
    escritas = tuple(
        tuple(Regla(**fila) for fila in lista)
        for lista in mag_api.declared_rule_lists(cwd)
    )
    if defn is not None:
        # A definition of a lower layer does not loosen what the system
        # declares: `plan` and the permission mode cap it, and the system's
        # rules are evaluated next to its own, the stricter verdict winning. Over a
        # shipped profile the system's whole list is also one of the declared ones.
        sistema = mag_api.agente_de_sistema()
        filas = mag_api.reglas_de_sistema()
        if filas is not None:
            del_sistema = tuple(Regla(**fila) for fila in filas)
        agente = AgentMode.PLAN if sistema.get("mode") == "plan" else defn.execution
        permiso = _mas_estricto(defn.permission, sistema.get("permission"))
        steps = defn.steps
        if is_builtin(defn.name):
            perfil = defn.name
            reglas = (*reglas, *defn.reglas)
            declaradas = tuple(
                tuple(Regla(**fila) for fila in lista)
                for lista in mag_api.declared_rule_lists(cwd)
            )
            # What a declaration with the profile's id adds to it.
            propias = tuple(r for r in defn.reglas if r not in ENVIRONMENT_ASKS)
            escritas = (*escritas, propias)
        else:
            reglas = defn.reglas
            escritas = (reglas,)
    return ContextoDePuerta(
        agente=agente,
        permiso=permiso,
        reglas=reglas,
        reglas_del_sistema=del_sistema,
        pre_tool=pre_tool,
        rutas_protegidas=protegidas,
        variables=variables,
        steps_maximo=steps,
        builtin_profile=perfil,
        declared_lists=declaradas,
        written_rules=escritas,
        confirming_rules=ENVIRONMENT_ASKS if perfil else (),
        granted=_granted_by_the_user(),
        plan_exempt=PLAN_EXEMPT.get(perfil or "", frozenset()),
        plan_directory=mag_api.plan_directory() if perfil == PLAN else None,
    )


def _refused_context(**reason) -> ContextoDePuerta:
    """A context that runs nothing, carrying why, with the protected paths."""
    protegidas, variables = _rutas_y_variables()
    return ContextoDePuerta(rutas_protegidas=protegidas, variables=variables, **reason)


def leer_contexto_de(tags: object, cwd: str | None = None) -> ContextoDePuerta:
    """The context of the conversation carrying these tags.

    They are the ones `callers.believed_tags` answers, never those of a conversation
    as they are: any client of the API writes tags. Without identity tags it is the ordinary primary. A subagent's conversation
    is decided with the agent its tags name, bound by everyone that launched it
    (ADR-0087), and one whose tags are incomplete or unknown runs nothing.
    """
    if tags == callers.UNRECORDED:
        return _refused_context(
            invocation_refusal=(
                "this conversation says it is a subagent and this server did not "
                "open it as one: nothing runs"
            )
        )
    try:
        identity = child_identity(tags)
    except AgentDefinitionError as exc:
        return _refused_context(invocation_refusal=f"{exc}: nothing runs")
    if identity is None:
        return leer_contexto(cwd)
    own = leer_contexto(cwd, identity.agent_id, AgentInvocation.SUBAGENT)
    return _bound_by_launchers(own, callers.launchers_of(tags), cwd)


def _launcher_context(launcher: callers.Launcher, cwd: str | None) -> ContextoDePuerta:
    """What governs one link of the chain now, its conversation's policy included."""
    if launcher.agent is None:
        context = leer_contexto(cwd)
    else:
        context = leer_contexto(cwd, launcher.agent, AgentInvocation.SUBAGENT)
    policy = type(getattr(launcher.state, "confirmation_policy", None)).__name__
    mode = next(
        (mode for mode, name in POLITICA_VENDOR.items() if name == policy), None
    )
    return context if mode is None else _capped(context, mode)


def _capped(context: ContextoDePuerta, mode: PermissionMode) -> ContextoDePuerta:
    """The context with no looser permission mode than this, in every reading."""
    return replace(
        context,
        permiso=min(context.permiso, mode, key=_PERMISOS.index),
        topes=tuple(_capped(reading, mode) for reading in context.topes),
    )


def _bound_by_launchers(
    own: ContextoDePuerta,
    launchers: tuple[callers.Launcher, ...],
    cwd: str | None,
) -> ContextoDePuerta:
    """A subagent's context under those of everyone that launched it.

    Each is decided apart, with its own rules and mode, and the strictest verdict
    wins, so nobody's `allow` lifts what another one denies or asks about. They are
    read again on every decision: what a parent is refused later, so is its child.
    """
    readings = [own, *(_launcher_context(launcher, cwd) for launcher in launchers)]
    refused = next((reading for reading in readings if _rechazado(reading)), None)
    if refused is not None:
        return refused
    steps = [r.steps_maximo for r in readings if r.steps_maximo is not None]
    return replace(
        own,
        agente=min((r.agente for r in readings), key=_MODOS.index),
        permiso=min((r.permiso for r in readings), key=_PERMISOS.index),
        pre_tool=max((r.pre_tool for r in readings), key=_DUREZA.index),
        steps_maximo=min(steps, default=None),
        topes=tuple(readings),
        motivo_del_tope="the agent that launched this subagent does not allow it",
    )


#: The tags of the conversation whose tool is running, set around each tool.
_CALLER_TAGS: ContextVar[object] = ContextVar("mag_caller_tags", default=None)


@contextlib.contextmanager
def on_behalf_of(tags: object) -> Iterator[None]:
    """Every gate reading inside answers for the conversation with these tags."""
    token = _CALLER_TAGS.set(tags)
    try:
        yield
    finally:
        _CALLER_TAGS.reset(token)


def current_context(cwd: str | None = None) -> ContextoDePuerta:
    """The context a tool body decides with: that of the conversation calling it.

    A tool body only knows a directory. Reading the gate by directory alone
    would hand a subagent the parent's global definition.
    """
    return leer_contexto_de(_CALLER_TAGS.get(), cwd)


def modo_de_hook(nombre: str, base: Path | None = None, cwd: str | None = None) -> str:
    """El modo de un hook de `hooks.toml`, leído en cada decisión.

    `cwd` es el directorio de trabajo de la conversación: con él, lo que el
    proyecto declara en su `.mag/hooks.toml` solo endurece lo del estado (P-120).
    Si el fichero no se puede leer no se acierta: el hook anterior cae en `ask`
    (se pregunta) y el posterior en `deny` (se detiene), que es el lado que
    frena en los dos casos.
    """
    try:
        return str(mag_api.modo_hook(nombre, base, cwd))
    except mag_api.MagApiError:
        return "ask" if nombre in HOOKS_ANTERIORES else "deny"


#: How long an "always" lasts: it is revoked by the user, not by time.
_GRANT_S = 100 * 365 * 86400.0


def _granted_by_the_user() -> tuple[Grant, ...]:
    """The "always" answers of the user, from the state's `permisos.toml`."""
    return tuple(
        Grant(str(row.get("origen")), str(row.get("contexto")))
        for row in _MemoriaEnPermisos().recordadas()
        if row.get("origen") in KINDS
    )


def _remember_grants(memory: MemoriaDeAprobaciones, grants: Sequence[dict]) -> None:
    for grant in grants:
        one = Grant(grant["kind"], grant["target"])
        memory.recordar(
            {
                "huella": huella_de_operacion(one.kind, {"target": one.target}),
                "operacion": one.described(),
                "origen": one.kind,
                "contexto": one.target,
                "segundos": _GRANT_S,
            }
        )


def _as_rows(grants: Sequence[Grant]) -> list[dict]:
    return [{"kind": grant.kind, "target": grant.target} for grant in grants]


#: What an "always" would grant to each conversation that is waiting.
_PENDING_GRANTS: dict[str, list[dict]] = {}


def pending_grants(conversation: str) -> list[dict]:
    """What the user may answer "always" to in a waiting conversation."""
    return list(_PENDING_GRANTS.get(conversation.replace("-", ""), ()))


def grant_pending(conversation: str) -> list[dict]:
    """Remember what a waiting conversation asks for; empty if it asks nothing.

    The action itself is accepted apart, by the conversation's own route.
    """
    grants = _PENDING_GRANTS.pop(conversation.replace("-", ""), [])
    _remember_grants(_MemoriaEnPermisos(), grants)
    return grants


def _rutas_y_variables() -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """El `.env` del estado y `/proc/*/environ`…, y las variables con que se nombran.

    El `.env` del estado lleva el token de sesión y el entorno, la línea de órdenes
    y la memoria del servidor (`/proc`, ver `RUTAS_DE_PROCESO`) lo llevan también
    (P-075). Lo protegido no depende de `permisos.toml`: quitar la regla `read
    *.env` para poder leer el `.env` de un proyecto no deja al agente leer el del
    estado.

    So are the files that say which private destinations the user allows, the
    state's `prefs.toml` (`[web]`), and the settings the user's MCP servers live
    in: the model must not allow itself a network.
    """
    estado = doctor.default_state_dir()
    variables = [("MULTIAGENTG_HOME", str(estado))]
    try:
        hogar = str(Path.home())
    except RuntimeError:
        hogar = ""
    if hogar:
        variables += [("HOME", hogar), ("USERPROFILE", hogar)]
    ficheros = [
        str(estado / ".env"),
        str(estado / "prefs.toml"),
        str(estado / "agente" / "settings.json"),
        str(estado / "permisos.toml"),
    ]
    # Where the store writes: its own reading of the variable, `~` and the folder
    # a relative value is anchored to included.
    if os.environ.get("OH_PERSISTENCE_DIR"):
        _vendor_on_path()
        warm_up_sdk()
        from openhands.sdk.utils.path import get_user_persistence_dir

        ficheros.append(str(get_user_persistence_dir() / "settings.json"))
    return (*dict.fromkeys(ficheros), *RUTAS_DE_PROCESO), tuple(variables)


class _MemoriaEnPermisos:
    """Las aprobaciones recordadas en `permisos.toml`, donde viven los permisos.

    Es la implementación por defecto del puerto de `application.hooks`: ni la
    bandeja ni `application` guardan nada, solo este adaptador habla con
    `mag_api`. Lo vigente se mide con el reloj de pared —el mismo con el que se
    escribió la caducidad—, y un `permisos.toml` corrupto no recuerda nada: la
    puerta falla hacia preguntar, nunca hacia aprobar sin que nadie lo pida.
    """

    def recordadas(self) -> list[Recordada]:
        try:
            guardadas = mag_api.leer_recordadas()
        except mag_api.MagApiError:
            return []
        ahora = time.time()
        return [fila for fila in guardadas if float(fila.get("caduca", 0)) > ahora]

    def recordar(self, entrada: Recordada) -> Recordada:
        return mag_api.recordar_operacion(
            str(entrada.get("huella", "")),
            str(entrada.get("operacion", "")),
            str(entrada.get("origen", "")),
            str(entrada.get("contexto", "")),
            float(entrada.get("segundos", mag_api.VIGENCIA_RECORDADA_S)),
        )

    def olvidar(self, huella: str) -> bool:
        try:
            return mag_api.olvidar_recordada(huella)
        except mag_api.MagApiError:
            return False


def _with_the_tray_held(method):
    """Run this method of the tray with no other thread inside it."""

    @functools.wraps(method)
    def held(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return held


@dataclass(slots=True)
class _Pendiente:
    comando: str
    cwd: str
    caduca: float
    aprobada: bool = False
    #: La superficie que la pidió (`ORIGEN_*`).
    origen: str = ORIGEN_BASH
    #: Lo que se confirma, en texto: el comando o el punto del turno.
    operacion: str = ""
    #: De dónde sale: el directorio del comando o la conversación del mensaje.
    contexto: str = ""
    #: El hash estable de los argumentos que se aprobaron.
    huella: str = ""
    #: Las opciones de una pregunta del agente (`pregunta`, P-123). Vacías en
    #: cualquier otro origen: una pregunta no es una acción sí/no, es una
    #: elección entre las opciones que trae.
    opciones: tuple[str, ...] = ()
    #: What an approval is bound to, besides the command and its directory.
    atada: str = ""
    #: La opción elegida, cuando la pregunta ya fue respondida. Vacía mientras
    #: espera respuesta: sin opción elegida no hay respuesta que gastar.
    respuesta: str = ""
    #: Lo demás que la bandeja enseña: riesgo, modo, motivo, hook.
    detalle: dict = field(default_factory=dict)


class Confirmaciones:
    """Las confirmaciones pedidas y aprobadas, en memoria y de un solo uso.

    Una pendiente se identifica por un id que no se adivina; aprobarla la marca y
    la siguiente petición igual (mismo comando y mismo `cwd`) la consume.

    Lo aprobado no sobrevive al proceso que la pidió: una aprobación es una
    autorización de un solo uso, y dejarla guardada permitiría ejecutar algo sin
    que nadie lo confirmara después de un reinicio. Lo que sigue esperando
    respuesta sí se guarda (P-118): la sesión continúa donde estaba, con las
    mismas preguntas abiertas, y quien las hizo sigue debiendo la respuesta.
    `dump()`/`restaurar()` son ese espejo, y `al_cambiar` el aviso con el que el
    montaje lo escribe.

    Desde P-119 una aprobación puede recordarse a propósito, con
    `aprobar(clave, recordar=True)`: queda guardada donde los permisos ya viven
    (`permisos.toml`, vía `mag_api`), atada a la huella de la operación que la
    bandeja ya calcula, y se consulta en `consumir`/`consumir_operacion` SIN
    gastarse: recordar no es un bypass silencioso —lo recordado caduca, se
    enseña en la misma pantalla que la bandeja (`recordadas()`) y se olvida con
    `olvidar_recordada()`, que devuelve el comportamiento de antes.

    Es la bandeja única (P-044): todas las superficies piden aquí, y cada
    pendiente sabe de dónde viene (`origen`), qué se confirma (`operacion`), su
    `contexto` y la `huella` de sus argumentos, que es lo que `pendientes()`
    devuelve para que la interfaz las liste y las resuelva.
    """

    def __init__(
        self,
        caducidad_s: float = CADUCIDAD_S,
        maximo: int = MAXIMO_PENDIENTES,
        reloj: Callable[[], float] = time.monotonic,
        al_cambiar: Callable[[], None] | None = None,
        memoria: MemoriaDeAprobaciones | None = None,
    ) -> None:
        self._caducidad_s = caducidad_s
        self._maximo = maximo
        self._reloj = reloj
        self._pendientes: dict[str, _Pendiente] = {}
        self._lock = threading.RLock()
        # El espejo en disco (P-118): se llamas después de cada cambio. No es
        # parte de la puerta, por eso el montaje lo pone cuando tiene sesión.
        self.al_cambiar = al_cambiar
        # Dónde se leen y se escriben las aprobaciones recordadas (P-119). Sin
        # él no se recuerda ninguna: la bandeja funciona como siempre.
        self._memoria = memoria if memoria is not None else _MemoriaEnPermisos()

    def _avisar(self) -> None:
        if self.al_cambiar is not None:
            self.al_cambiar()

    def _podar_caducadas(self) -> None:
        """Fuera las que ya caducaron. Es lo único que hace falta al mirar."""
        ahora = self._reloj()
        for clave in [k for k, p in self._pendientes.items() if p.caduca <= ahora]:
            del self._pendientes[clave]

    def _podar(self) -> None:
        self._podar_caducadas()
        while len(self._pendientes) >= self._maximo:
            del self._pendientes[next(iter(self._pendientes))]

    @_with_the_tray_held
    def pedir(
        self,
        comando: str,
        cwd: str = "",
        *,
        origen: str = ORIGEN_BASH,
        etiqueta: str = "",
        contexto: str = "",
        huella: str = "",
        detalle: dict | None = None,
        opciones: Sequence[str] = (),
        atada: str = "",
    ) -> str:
        """The id of this command's pending confirmation (it creates it if absent).

        `origen`, `etiqueta`, `contexto` and `huella` are what the tray shows:
        they do not change the identity of the confirmation, which is still
        (command, cwd), and they are filled in the first time it is asked for.
        `opciones` are the options of a question (P-123): they are also filled
        in the first time, because the pending one is created once.
        """
        self._podar()
        for clave, pendiente in self._pendientes.items():
            mismo = (pendiente.comando, pendiente.cwd, pendiente.atada) == (
                comando,
                cwd,
                atada,
            )
            if mismo and not pendiente.aprobada:
                return clave
        clave = secrets.token_urlsafe(16)
        self._pendientes[clave] = _Pendiente(
            comando,
            cwd,
            self._reloj() + self._caducidad_s,
            origen=origen,
            operacion=etiqueta or comando,
            contexto=contexto or cwd,
            huella=huella,
            detalle=dict(detalle or {}),
            opciones=tuple(opciones),
            atada=atada,
        )
        self._avisar()
        return clave

    def pedir_operacion(
        self,
        operacion: str,
        *,
        origen: str = ORIGEN_MENSAJE,
        etiqueta: str = "pre_message",
        contexto: str = "",
        detalle: dict | None = None,
    ) -> str:
        """The id of this operation's pending confirmation (it creates it if absent).

        An operation is not a command: it is the fingerprint of what is going to
        be approved (tool, arguments and context, see `application.hooks`). The
        machinery is the same —an id that cannot be guessed, one use, five
        minutes— because a confirmation does not depend on what is confirmed.
        The fingerprint is stored as `huella` —it is what ties the approval to
        those arguments— and `etiqueta` is what the tray shows in its place
        (`pre_message`, the hook point that asks today).
        """
        return self.pedir(
            operacion,
            "",
            origen=origen,
            etiqueta=etiqueta,
            contexto=contexto,
            huella=operacion,
            detalle=detalle,
        )

    def pedir_pregunta(
        self,
        pregunta: str,
        opciones: Sequence[str],
        *,
        contexto: str = "",
        huella: str = "",
    ) -> str:
        """The id of this question's pending confirmation (P-123).

        A question is not an operation and not a command: it is a choice
        between options, so what identifies it is its own text and what it
        carries is its options. The machinery is the same one —an id that
        cannot be guessed, one use, five minutes— because a confirmation does
        not depend on what is confirmed, and it enters the ONE tray (P-044),
        with its own origin, so the interface paints it where it paints the
        rest.
        """
        return self.pedir(
            pregunta,
            "",
            origen=ORIGEN_PREGUNTA,
            etiqueta=pregunta,
            contexto=contexto,
            huella=huella,
            opciones=opciones,
        )

    @_with_the_tray_held
    def es_pregunta(self, clave: str) -> bool:
        """True if this id is a question: it has options to choose from."""
        self._podar()
        pendiente = self._pendientes.get(clave)
        return pendiente is not None and bool(pendiente.opciones)

    @_with_the_tray_held
    def conocida(self, clave: str) -> bool:
        """True if this id is still in the tray, whatever its state."""
        self._podar()
        return clave in self._pendientes

    @_with_the_tray_held
    def pregunta_pendiente(self, operacion: str) -> str:
        """The id of the question with this exact text, still unanswered.

        Empty text is not a question and matches nothing: an unanswered
        question is one with options and no chosen option yet.
        """
        self._podar()
        for clave, pendiente in self._pendientes.items():
            if (
                not pendiente.aprobada
                and pendiente.opciones
                and pendiente.comando == operacion
            ):
                return clave
        return ""

    @_with_the_tray_held
    def responder(self, clave: str, opcion: str) -> bool:
        """Records the answer of a question: the option its asker gets back.

        False if there is no such pending question, or if the option does not
        belong to THIS question: the answer of another question cannot close
        this one (P-123), so nothing is recorded and nothing is consumed.
        Answering is not approving: it is choosing, and the chosen option is
        what the tool that asked reads afterwards.
        """
        self._podar()
        pendiente = self._pendientes.get(clave)
        if pendiente is None or not pendiente.opciones:
            return False
        if opcion not in pendiente.opciones:
            return False
        pendiente.aprobada = True
        pendiente.respuesta = opcion
        pendiente.caduca = self._reloj() + self._caducidad_s
        self._avisar()
        return True

    @_with_the_tray_held
    def veredicto(self, clave: str) -> bool | None:
        """For whoever waits on an entry: None while it waits, True once approved
        (the approval is spent) and False when it was denied or expired."""
        self._podar_caducadas()
        pendiente = self._pendientes.get(clave)
        if pendiente is None:
            return False
        if not pendiente.aprobada:
            return None
        del self._pendientes[clave]
        self._avisar()
        return True

    @_with_the_tray_held
    def consumir_respuesta(self, operacion: str) -> str:
        """The answer of this question, spent; empty if there is none.

        Only an ANSWERED question is spent, and only the one of this exact
        question: another question's answer never closes this one. Spending
        removes it, like every other single use: the answer is read once.
        """
        self._podar()
        for clave, pendiente in self._pendientes.items():
            if (
                pendiente.aprobada
                and pendiente.opciones
                and pendiente.respuesta
                and pendiente.comando == operacion
            ):
                del self._pendientes[clave]
                self._avisar()
                return pendiente.respuesta
        return ""

    @_with_the_tray_held
    def aprobar(self, clave: str, recordar: bool = False) -> bool:
        """Marca la confirmación como aprobada; False si no existe o caducó.

        Con `recordar=True` (P-119) la aprobación queda además guardada donde
        los permisos ya viven, atada a la huella de la operación: la siguiente
        petición idéntica no vuelve a preguntar. Recordar no amplía el alcance
        —la huella manda— ni calla la aprobación: se ve con `recordadas()`,
        caduca, y `olvidar_recordada()` la deshace. Si guardarla falla —un
        `permisos.toml` corrupto, por ejemplo— falla la aprobación ENTERA con su
        motivo: nunca se aprueba en silencio sin haber podido recordar.
        """
        self._podar()
        pendiente = self._pendientes.get(clave)
        if pendiente is None:
            return False
        # A dangerous command is asked every time; a question about a file or a
        # folder is remembered for it, not for the operation that raised it.
        if recordar and pendiente.detalle.get("riesgo") == SecurityRisk.HIGH.value:
            recordar = False
        if recordar and pendiente.detalle.get("permisos"):
            _remember_grants(self._memoria, pendiente.detalle["permisos"])
        elif recordar and pendiente.huella:
            self._memoria.recordar(
                {
                    "huella": pendiente.huella,
                    "operacion": pendiente.operacion,
                    "origen": pendiente.origen,
                    "contexto": pendiente.contexto,
                }
            )
        if recordar and pendiente.detalle.get("permisos"):
            # The permission answers from now on: no one-use approval is left to
            # outlive a revocation of it.
            del self._pendientes[clave]
        else:
            pendiente.aprobada = True
            pendiente.caduca = self._reloj() + self._caducidad_s
        self._avisar()
        return True

    def recordadas(self) -> list[dict]:
        """Las aprobaciones recordadas y vigentes, para la misma pantalla (P-119).

        Es lo que la bandeja enseña junto a las pendientes, con su misma forma:
        la huella que las ata a la operación, su caducidad en segundos y la ruta
        para olvidarlas. Sin ellas, recordar sería un bypass silencioso —algo
        aprobado que nadie ve seguir pasando—.
        """
        bandeja = []
        for fila in self._memoria.recordadas():
            huella = str(fila.get("huella", ""))
            bandeja.append(
                {
                    "huella": huella,
                    "operacion": str(fila.get("operacion", "")),
                    "origen": str(fila.get("origen", "")),
                    "contexto": str(fila.get("contexto", "")),
                    "caduca_en_s": max(
                        0, int(float(fila.get("caduca", 0)) - time.time())
                    ),
                    "olvidar": {
                        "metodo": "POST",
                        "ruta": f"/api/confirmaciones/recordadas/{huella}/olvidar",
                    },
                }
            )
        return bandeja

    def olvidar_recordada(self, huella: str) -> bool:
        """Olvida una aprobación recordada; False si no había ninguna con esa huella.

        Revocar devuelve el comportamiento de antes sin dejar estado fantasma:
        la operación vuelve a preguntar con un id nuevo, como siempre.
        """
        return self._memoria.olvidar(huella)

    @_with_the_tray_held
    def rechazar(self, clave: str) -> bool:
        """Discards a pending one: False if it does not exist or already expired.

        Denying is not the opposite of approving on the same object: an approval
        is consumed by the request it authorizes, and a denial simply removes
        the pending one from the tray, so the operation keeps asking the next
        time it is attempted (with a new id) instead of being remembered as
        refused.
        """
        self._podar()
        self._avisar()
        return self._pendientes.pop(clave, None) is not None

    @_with_the_tray_held
    def consumir(
        self, comando: str, cwd: str, huella: str = "", atada: str = ""
    ) -> bool:
        """Gasta una aprobación vigente de este comando en este `cwd`, si hay.

        Sin ninguna en la bandeja, se consulta lo recordado (P-119) por su
        `huella`: si está, la petición pasa sin volver a preguntar. Recordada no
        se gasta —sigue vigente hasta su caducidad o hasta que se olvide—, y no
        amplía nada: la huella es la de la operación aprobada, así que unos
        argumentos distintos tienen otra huella y vuelven a preguntar.

        `atada` is what else the question was about, such as the definition of a
        server: an approval answers only the same one.
        """
        self._podar()
        for clave, pendiente in self._pendientes.items():
            if pendiente.aprobada and (
                pendiente.comando,
                pendiente.cwd,
                pendiente.atada,
            ) == (comando, cwd, atada):
                del self._pendientes[clave]
                self._avisar()
                return True
        return self._recordada(huella)

    def consumir_operacion(self, operacion: str) -> bool:
        """Gasta una aprobación vigente de esta operación, si hay.

        La comparación es exacta: otra operación —aunque sea la misma con otros
        argumentos— no gasta esta aprobación. Lo recordado (P-119) se reconoce
        igual de estricto: la operación ES su huella, así que la misma operación
        con otros argumentos tiene otra huella y no está recordada.
        """
        if self.consumir(operacion, ""):
            return True
        return self._recordada(operacion)

    def _recordada(self, huella: str) -> bool:
        """True si esta huella tiene una aprobación recordada y vigente (P-119)."""
        if not huella:
            return False
        return any(str(fila.get("huella", "")) == huella for fila in self.recordadas())

    @_with_the_tray_held
    def dump(self) -> list[dict]:
        """El espejo de la bandeja para el fichero de sesión (P-118).

        Es lo mismo que `pendientes()` enseña, más el `cwd` y el comando crudo
        que hacen falta para restaurarla: sin ellos no se podría comprobar que
        la siguiente petición igual es igual. Las aprobadas no van: son de un
        solo uso y no deben sobrevivir a quien las dio.
        """
        self._podar_caducadas()
        return [
            {
                "id": clave,
                "origen": pendiente.origen,
                "comando": pendiente.comando,
                "cwd": pendiente.cwd,
                "caduca_en_s": max(0, int(pendiente.caduca - self._reloj())),
                "operacion": pendiente.operacion,
                "contexto": pendiente.contexto,
                "huella": pendiente.huella,
                "opciones": list(pendiente.opciones),
                "detalle": dict(pendiente.detalle),
            }
            for clave, pendiente in self._pendientes.items()
            if not pendiente.aprobada and pendiente.origen != ORIGEN_SUBAGENTE
        ]

    @_with_the_tray_held
    def restaurar(self, entradas) -> int:
        """Recrea lo que otra ejecución dejó pendiente; dice cuántas entraron.

        Vuelven con el mismo id, porque de eso se trata: la interfaz ya las
        enseñaba con ese id y las rutas de `confirmar`/`denegar` apuntan a él.
        La caducidad se mide desde ahora, con lo que le quedaba guardado: una que
        se pasó de plazo mientras la app estaba cerrada no se restaura.
        """
        self._podar_caducadas()
        puestas = 0
        if not isinstance(entradas, list | tuple):
            return 0
        for entrada in entradas:
            pendiente = self._pendiente_restaurada(entrada)
            if pendiente is None:
                continue
            self._pendientes[pendiente[0]] = pendiente[1]
            puestas += 1
        self._podar()
        return puestas

    def _pendiente_restaurada(self, entrada) -> tuple[str, _Pendiente] | None:
        """Una entrada del fichero como `_Pendiente`, o None si no sirve."""
        if not isinstance(entrada, dict):
            return None
        clave = entrada.get("id")
        comando = entrada.get("comando")
        origen = entrada.get("origen")
        if not isinstance(clave, str) or not clave or len(clave) > 128:
            return None
        if any(separador in clave for separador in "/\\"):
            return None
        if not isinstance(comando, str) or not comando:
            return None
        if origen not in ORIGENES:
            return None
        restante = entrada.get("caduca_en_s")
        if isinstance(restante, bool) or not isinstance(restante, int | float):
            return None
        if restante <= 0:
            return None
        detalle = entrada.get("detalle")
        opciones = entrada.get("opciones")
        return (
            clave,
            _Pendiente(
                comando,
                str(entrada.get("cwd", "")),
                self._reloj() + float(restante),
                origen=origen,
                operacion=str(entrada.get("operacion", comando)),
                contexto=str(entrada.get("contexto", "")),
                huella=str(entrada.get("huella", "")),
                detalle=dict(detalle) if isinstance(detalle, dict) else {},
                opciones=tuple(opcion for opcion in opciones if isinstance(opcion, str))
                if isinstance(opciones, list | tuple)
                else (),
            ),
        )

    @_with_the_tray_held
    def pendientes(self) -> list[dict]:
        """The tray: every confirmation still waiting for an answer.

        One entry per pending one, with the same fields the 409 that asked for
        it carried (risk, mode, reason) plus its id, origin, operation, context,
        argument fingerprint and the two routes that resolve it. The ones
        already approved are not listed: they are not waiting for anyone, they
        are waiting to be spent by the request they authorize. A question
        (P-123) carries, in addition, its `opciones`: with them the interface
        paints one button per option instead of approve/deny, because that is
        the only way it can be answered.
        """
        self._podar_caducadas()
        bandeja = []
        for clave, pendiente in self._pendientes.items():
            if pendiente.aprobada:
                continue
            bandeja.append(
                {
                    "id": clave,
                    "origen": pendiente.origen,
                    "operacion": pendiente.operacion,
                    "contexto": pendiente.contexto,
                    "huella": pendiente.huella,
                    **pendiente.detalle,
                    **(
                        {"opciones": list(pendiente.opciones)}
                        if pendiente.opciones
                        else {}
                    ),
                    "caduca_en_s": max(0, int(pendiente.caduca - self._reloj())),
                    "confirmar": {
                        "metodo": "POST",
                        "ruta": f"/api/confirmaciones/{clave}",
                    },
                    "denegar": {
                        "metodo": "POST",
                        "ruta": f"/api/confirmaciones/{clave}/denegar",
                    },
                }
            )
        return bandeja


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


def retenido_en(cwd: str | None, contexto: ContextoDePuerta) -> tuple[str, ...]:
    """What a project declares and the user's configuration holds back, to say it.

    It decides nothing, so a file it cannot read is no reason to fail: the
    refusal it goes with already says so.
    """
    try:
        return (*mag_api.retenido_del_proyecto(cwd), *contexto.retenido)
    except ManagedConfigError, mag_api.MagApiError, TypeError, ValueError:
        return contexto.retenido


def autorizar_comando(
    comando: str,
    cwd: str,
    confirmaciones: Confirmaciones | None = None,
    *,
    sin_supervision: bool = False,
    origen: str = ORIGEN_BASH,
    project_grant: Grant | None = None,
) -> None:
    """Deja pasar el comando o lanza `EjecucionNoAutorizada` sin haberlo ejecutado.

    `sin_supervision` es para quien no tiene a nadie delante que pueda confirmar
    (una corrida de automatización): lo que pediría confirmación se deniega en el
    acto, con el motivo de la política de corridas, en vez de quedarse esperando
    una respuesta que no va a llegar.

    `origen` is the surface that asks (bash route, MCP server, command hook,
    skill command). It changes nothing of the decision: what changes is where
    the pending confirmation comes from, which is what the tray shows.
    `project_grant` marks a command the user did not declare: in `automatico`
    it asks until the user answered always.
    """
    confirmaciones = confirmaciones if confirmaciones is not None else CONFIRMACIONES
    # El `cwd` de la orden es dónde está el proyecto: su capa de configuración
    # se lee desde ahí (P-120), y una orden sin directorio se decide con la
    # del estado, como siempre.
    contexto = leer_contexto(cwd or None)
    decision = decidir_comando(comando, contexto, cwd or None)
    if project_grant is not None:
        decision = ask_for_project_command(decision, contexto, project_grant)
    if decision.accion is Accion.PERMITIR:
        return
    detalle = _detalle(decision, contexto, comando)
    if decision.grants:
        detalle["permisos"] = _as_rows(decision.grants)
    retenido = retenido_en(cwd or None, contexto)
    if retenido:
        detalle["retenido"] = list(retenido)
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
    # What the project brings is answered for that definition only.
    atada = project_grant.target if project_grant is not None else ""
    operacion = {"comando": comando, "cwd": cwd}
    if atada:
        operacion["permiso"] = atada
    huella = huella_de_operacion(origen, operacion)
    if confirmaciones.consumir(comando, cwd, huella, atada):
        return
    clave = confirmaciones.pedir(
        comando,
        cwd,
        origen=origen,
        contexto=cwd,
        huella=huella,
        detalle=detalle,
        atada=atada,
    )
    raise EjecucionNoAutorizada(
        409,
        {
            "error": "requiere_confirmacion",
            "confirmacion": clave,
            "origen": origen,
            "huella": huella,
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


def autenticar_peticion(
    request: Request, token: str, aprobacion: str | None = None
) -> None:
    """Bearer nuestro o la clave de sesión del vendor, más loopback.

    P-075: con la credencial de aprobación dada, la bandeja admite también esa,
    que no es el token general y solo cubre estas rutas
    (`infrastructure/api/aprobacion.py`). Sin ella, el comportamiento es el de
    siempre: único token de sesión.
    """
    from multiagentg.infrastructure.api.security import SecurityError

    if aprobacion is not None:
        from multiagentg.infrastructure.api.aprobacion import authorize_request

        try:
            authorize_request(request, token, aprobacion)
            return
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail) from e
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
    """The tray's surface: list it, approve an entry, deny another (P-044).

    The routes hang from the same list, so whatever the interface resolves here
    is what the API client that got the 409 resolves with the same `POST` it has
    always had: one tray, one id, one approval. Since P-119 the same `POST`
    accepts `{"recordar": true}` —the allow-always, bound to the operation's
    fingerprint— and the listing also returns `recordadas`, so what was
    remembered is seen in the same screen and can be forgotten from it.
    """

    @app.get("/api/confirmaciones")
    async def listar_confirmaciones(request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        return {
            "pendientes": CONFIRMACIONES.pendientes(),
            "recordadas": CONFIRMACIONES.recordadas(),
        }

    @app.post("/api/confirmaciones/{confirmacion}")
    async def aprobar_confirmacion(confirmacion: str, request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        if CONFIRMACIONES.es_pregunta(confirmacion):
            return await _responder_pregunta(confirmacion, request)
        recordar = await _recordar_de(request)
        try:
            aprobada = CONFIRMACIONES.aprobar(confirmacion, recordar=recordar)
        except mag_api.MagApiError as e:
            # No se pudo guardar lo recordado (un `permisos.toml` corrupto, por
            # ejemplo): se dice por qué y no se aprueba a medias.
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not aprobada:
            raise HTTPException(
                status_code=404, detail="confirmación desconocida o caducada"
            )
        return {
            "aprobada": True,
            "recordada": recordar,
            "caduca_en_s": int(CADUCIDAD_S),
        }

    @app.post("/api/confirmaciones/{confirmacion}/denegar")
    async def denegar_confirmacion(confirmacion: str, request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        if not CONFIRMACIONES.rechazar(confirmacion):
            raise HTTPException(
                status_code=404, detail="confirmación desconocida o caducada"
            )
        return {"denegada": True}

    @app.get("/api/confirmaciones/conversaciones/{conversation}")
    async def grants_of_a_conversation(conversation: str, request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        return {"permisos": pending_grants(conversation)}

    @app.post("/api/confirmaciones/conversaciones/{conversation}/siempre")
    async def grant_a_conversation(conversation: str, request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        try:
            granted = grant_pending(conversation)
        except mag_api.MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not granted:
            raise HTTPException(status_code=404, detail="nothing to grant there")
        return {"permisos": granted}

    @app.post("/api/confirmaciones/recordadas/{huella}/olvidar")
    async def olvidar_recordada(huella: str, request: Request):
        autenticar_peticion(request, token, _aprobacion_de(request))
        try:
            mag_api.huella_valida(huella)
        except mag_api.MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not CONFIRMACIONES.olvidar_recordada(huella):
            raise HTTPException(
                status_code=400,
                detail="no hay ninguna aprobación recordada con esa huella",
            )
        return {"olvidada": True}


async def _recordar_de(request: Request) -> bool:
    """True if the approval body asks to remember it (`{"recordar": true}`).

    An empty body is not an error: the same route approves what is not asked to
    be remembered, and those requests have always come without one. Anything
    that is not that flag is False: remembering is the exception, and it is
    asked for explicitly.
    """
    try:
        cuerpo = await request.json()
    except ValueError:
        return False
    if not isinstance(cuerpo, dict):
        return False
    return cuerpo.get("recordar") is True


async def _opcion_de_la_respuesta(request: Request) -> str | None:
    """The chosen option of the body, or None if it does not carry one.

    An empty body is not an error: the same route approves what is not a
    question, and those requests have always come without one.
    """
    try:
        cuerpo = await request.json()
    except ValueError:
        return None
    if not isinstance(cuerpo, dict):
        return None
    opcion = cuerpo.get("opcion")
    return opcion if isinstance(opcion, str) and opcion else None


async def _responder_pregunta(confirmacion: str, request: Request) -> dict:
    """Answers a question with the chosen option (P-123).

    A question is never approved without an option: an approval with no answer
    would be a silent bypass of the choice the agent asked for. An option that
    is not this question's answers nothing, so the answer of another question
    cannot close this one.
    """
    opcion = await _opcion_de_la_respuesta(request)
    if opcion is None:
        raise HTTPException(
            status_code=400,
            detail="una pregunta se responde con una de sus opciones",
        )
    if not CONFIRMACIONES.responder(confirmacion, opcion):
        if not CONFIRMACIONES.conocida(confirmacion):
            raise HTTPException(
                status_code=404, detail="confirmación desconocida o caducada"
            )
        raise HTTPException(
            status_code=400, detail="esa no es una opción de esta pregunta"
        )
    return {"respondida": True, "opcion": opcion, "caduca_en_s": int(CADUCIDAD_S)}


def _aprobacion_de(request: Request) -> str | None:
    """The approval credential of this server, read from the state per request.

    P-075: read live, not from a closure, because the shutdown forgets it and
    the routes must stop admitting it at once.
    """
    return getattr(request.app.state, "approval_token", None)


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
#: The question tool of the agent (P-123): the name its rule of `permisos.toml`
#: names it by, the same way `webfetch` names the web tool.
_PREGUNTA = "pregunta"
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
    un `Move to`), leído por el propio motor (`patch_paths`): un segundo lector
    podría juzgar una ruta y dejar que el motor escribiera otra. El resto de las
    herramientas no tienen ruta.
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
        return tuple(("edit", ruta) for ruta in patch_paths(parche))
    return ()


def rutas_editadas(accion) -> tuple[str, ...]:
    """Las rutas que una acción del agente ESCRIBE, no las que solo lee.

    Es `_recursos_de` filtrado a las de escritura (el editor de ficheros y
    `apply_patch`). Lo comparten la puerta —qué se puede tocar antes de que
    pase— y el formato tras la escritura —qué se formatea después (P-116)—, para
    que no haya dos listas de ficheros que puedan discrepar.
    """
    return tuple(ruta for tipo, ruta in _recursos_de(accion) if tipo == "edit")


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


def _recurso_de_pregunta(accion) -> tuple[str, str] | None:
    """`(pregunta, question)` of an action of the question tool, for the rules (P-123).

    It is one of ours, so its identity is its own name and not `mcp:...`: a rule
    `pregunta * deny` stops the agent from asking anything and one naming a
    question (`pregunta *contraseña*`) stops that one, with the same mechanism
    `webfetch` uses for its URL —the operand of the tool, which is what the
    pattern is tested against.
    """
    if getattr(accion, "tool_name", "") != _PREGUNTA:
        return None
    pregunta = getattr(accion.action, "pregunta", None)
    return (_PREGUNTA, pregunta) if isinstance(pregunta, str) and pregunta else None


#: The tools that write a memory (Engran's `mem_save` and the one that stores a
#: prompt). What they write leaves the product and cannot be cleaned afterwards,
#: which is why their arguments are read before the call (P-121).
_HERRAMIENTAS_DE_MEMORIA = (
    "mem_save",
    "mem_save_prompt",
    "mem_update",
    "mem_session_summary",
    "mem_session_end",
    "mem_session_finalize",
    "mem_capture_passive",
    "mem_compare",
    "mem_judge",
    "mem_judge_many",
)


def _con_ambos_nombres(
    herramientas, accion, contexto: ContextoDePuerta, identidad: str
) -> ContextoDePuerta:
    """The context whose rules for the tool's other name apply to `identidad`.

    Renamed in place, so the last matching rule still wins across both names.
    """
    definicion = _definicion_mcp(herramientas, accion.tool_name)
    listado = str(getattr(definicion.mcp_tool, "name", ""))
    otro = otro_nombre_mcp(identidad, listado)
    if otro is None:
        return contexto
    buscado = otro.lower()

    def renombradas(reglas):
        return tuple(
            replace(regla, herramienta=identidad)
            if regla.herramienta.lower() == buscado
            else regla
            for regla in reglas
        )

    sistema = contexto.reglas_del_sistema
    return replace(
        contexto,
        reglas=renombradas(contexto.reglas),
        reglas_del_sistema=None if sistema is None else renombradas(sistema),
    )


def _negativa_de_memoria(recurso: tuple[str, str] | None) -> Decision | None:
    """The denial of a memory write that carries a credential, or None.

    A memory never contains a token, a key or a path with credentials
    (owner's rule, P-121): that is decided HERE, before the call reaches the
    server, and it is unconditional —as with a protected path, no mode and no
    rule of `permisos.toml` waives it. The adapter refuses its own writes the
    same way (`infrastructure/engram/adaptador.py`); this is the agent's own
    MCP call, which does not go through it.
    """
    if recurso is None:
        return None
    identidad, argumentos = recurso
    servidor, herramienta = identidad.split(SEPARADOR_MCP)[-2:]
    # With one server configured the identity keeps the `<server>_` the product
    # puts on every tool name, and that one server is the usual Engram setup.
    if herramienta.removeprefix(f"{servidor}_") not in _HERRAMIENTAS_DE_MEMORIA:
        return None
    vistos = hallazgos(argumentos)
    if not vistos:
        return None
    return Decision(
        Accion.DENEGAR,
        SecurityRisk.HIGH,
        "una memoria no puede llevar "
        + " or ".join(vistos)
        + ": guarda la decisión sin la credencial",
    )


def _recurso_de_web(accion) -> tuple[str, str] | None:
    """`(webfetch, url)` of an action of the web tool, for the permission rules.

    It is one of ours, so its identity is its own name and not `mcp:...`, and it
    has a single operand, so that operand is what the pattern is tested against:
    a rule `webfetch *example.com*` allows that site, a `webfetch * deny` denies
    every one. The mechanism is the one MCP already uses, not a second one.
    """
    if getattr(accion, "tool_name", "") != _WEB:
        return None
    url = getattr(accion.action, "url", None)
    return (_WEB, url) if isinstance(url, str) and url else None


def _recurso_de_websearch(accion) -> tuple[str, str] | None:
    """`(websearch.use, query)` of an action of the search tool (B-41).

    It is one of ours, so its identity is the one the route already publishes
    for the search, paired with its single operand: a rule `websearch.use *`
    denies every query in every mode, and an `allow` one dispenses the
    confirmation of `preguntar` exactly as it does for `webfetch`.
    """
    if getattr(accion, "tool_name", "") != _WEBSEARCH:
        return None
    consulta = getattr(accion.action, "query", None)
    if not isinstance(consulta, str) or not consulta:
        return None
    return (_WEBSEARCH_ACCION, consulta)


def _recurso_de_ejecuta(accion) -> tuple[str, str] | None:
    """`(execute, *)` of an action of the Code Mode tool (B-24).

    Code Mode has no single operand: what a script does is the catalog it calls,
    and a rule cannot enumerate those before the script runs. So its resource is
    `*`, the one the reference product documents for it: denying `execute *`
    removes Code Mode from a profile, in every mode and whatever the rules of
    the tools it would reach say, and an `allow` one is what leaves it available
    under the same conditions any other tool has. It is ONE resource, so there is
    no second permission family for code mode: the decisions inside it are taken
    per call, by the very `decidir_accion` this feeds.
    """
    if getattr(accion, "tool_name", "") != _EJECUTA:
        return None
    return (_EJECUTA, "*")


def _recurso_de_skill(accion) -> tuple[str, str] | None:
    """`(skill, name)` of an action of the vendored `invoke_skill` tool (B-30).

    The vendored agent loads a skill ONLY through `invoke_skill`
    (`vendor/openhands/sdk/tool/builtins/invoke_skill.py`, and
    `sdk/skills/skill.py` closes every other path), and its single operand is the
    name of the skill. That is the very shape `webfetch` uses for a URL and the MCP
    identity for its arguments, so a rule of `permisos.toml` names a skill by its
    own name with the same mechanism and there is no second permission family for
    skills. Until now only the `!`cmd`` inside a skill's content was decided
    (`gate_superficies`, `ORIGEN_SKILL`); the skill itself was free.
    """
    if getattr(accion, "tool_name", "") != _SKILL_VENDOR:
        return None
    return _skill_como_recurso(getattr(accion.action, "name", None))


#: The tools that call a subagent, with the field that names it.
_SUBAGENT_TOOLS = {"task": "subagent_type", "subagent": "agent"}
#: The name the permission rules give to calling a subagent.
SUBAGENT_ACTION = "subagent"


def _subagent_resource(accion) -> tuple[str, str] | None:
    """`(subagent, agent id)` of an action that calls a subagent, for the rules."""
    field_name = _SUBAGENT_TOOLS.get(getattr(accion, "tool_name", ""))
    if field_name is None:
        return None
    called = getattr(accion.action, field_name, None)
    return (SUBAGENT_ACTION, called) if isinstance(called, str) and called else None


def decide_subagent_call(tags: object, cwd: str | None, agent_id: str) -> Decision:
    """The parent's side of a subagent call, decided before the child exists.

    `tags` are the parent's. What the mode would ask for was asked by the gate on
    the action itself; this is the half that denies, for the call that reaches
    the subagents by any other way.
    """
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=leer_contexto_de(tags, cwd),
        recurso=(SUBAGENT_ACTION, agent_id),
        cwd=cwd,
    )


def _without_linked_plan_files(
    recursos, contexto: ContextoDePuerta, cwd: str | None
) -> ContextoDePuerta:
    """The context without the plan directory when an edit really lands outside it.

    The rules compare the path as a shell reads it. A link inside the directory
    would take the write elsewhere, and so would a `~` the file tools do not
    expand, so the path is also followed on the disk here. With `topes` each
    reading decides with its own directory, so each one is checked.
    """
    if contexto.topes:
        topes = tuple(
            _without_linked_plan_files(recursos, tope, cwd) for tope in contexto.topes
        )
        return replace(contexto, topes=topes)
    if contexto.plan_directory is None:
        return contexto
    for tipo, ruta in recursos:
        read_as = forma_canonica(ruta, contexto.variables, cwd)
        lands_in = os.path.realpath(os.path.join(cwd or "", ruta))
        if (
            tipo == "edit"
            and is_plan_file(read_as, contexto.plan_directory)
            and not is_plan_file(lands_in, contexto.plan_directory)
        ):
            return replace(contexto, plan_directory=None)
    return contexto


def plan_context(directory: str) -> str:
    """The instruction of the `plan` profile, with its directory made to exist.

    The file tool does not create the folder of a file, and the profile has no
    other way to. A folder that cannot be made is an error the tool will report.
    """
    with contextlib.suppress(OSError):
        Path(directory).mkdir(parents=True, exist_ok=True)
    return plan_instruction(directory)


def _with_plan_instruction(request, contexto: ContextoDePuerta):
    """The request with the instruction of `plan` added to its system context.

    It travels with what the server adds after resolving the agent, so an agent
    that comes from a saved profile gets it too and no prompt is replaced.
    """
    if contexto.plan_directory is None or not hasattr(
        request, "agent_launch_additions"
    ):
        return request
    from openhands.sdk.conversation.request import AgentLaunchAdditions

    additions = request.agent_launch_additions
    before = ((additions and additions.system_message_suffix_append) or "").strip()
    added = plan_context(contexto.plan_directory)
    text = f"{before}\n\n{added}" if before else added
    return request.model_copy(
        update={
            "agent_launch_additions": AgentLaunchAdditions(
                system_message_suffix_append=text
            )
        }
    )


def _search_resource(accion) -> tuple[str, str] | None:
    """`(glob|grep, pattern)` of a search that names no folder, for the rules.

    One that names a folder is decided as reading it. Without one there would be
    nothing for a rule to match, and an `allow` of the search would waive nothing.
    """
    if accion.tool_name not in _BUSQUEDAS or getattr(accion.action, "path", None):
        return None
    return (accion.tool_name, str(getattr(accion.action, "pattern", "") or ""))


def _refused_name(nombre: str, recursos, contexto) -> Decision | None:
    """The denial of the tool by its name, where no resource carries it.

    A search is asked by name too: its resource may be the folder it reads. `finish`
    and `think` do nothing outside the turn, and no rule takes them away.
    """
    if nombre in _SIN_CONFIRMAR or (recursos and nombre not in _BUSQUEDAS):
        return None
    return refused_by_name(nombre, contexto)


def _terminal_directory(herramientas) -> str | None:
    """Where the shell of the terminal tool is now, if its session says so.

    A pool of terminals has no single shell: nothing is carried there.
    """
    ejecutor = herramientas.get(_TERMINAL) if herramientas else None
    ejecutor = getattr(ejecutor, "executor", None)
    while (dentro := getattr(ejecutor, "_original", None)) is not None:
        ejecutor = dentro
    ruta = getattr(getattr(ejecutor, "_session", None), "cwd", None)
    return str(ruta) if ruta else None


def _ask_for_project_tool(
    herramientas, accion, contexto: ContextoDePuerta, cwd: str | None, decision
) -> Decision:
    """A tool of a server the user did not configure asks like its launch."""
    definicion = _definicion_mcp(herramientas, accion.tool_name)
    if definicion is None:
        return decision
    identidad = identidad_mcp_de_accion(herramientas, accion)
    if identidad is None:
        # There is no telling whose server it is.
        grant = user_commands.project_grant(f"MCP tool {accion.tool_name}", cwd)
    else:
        config = definicion.executor.client.transport.config
        servidor = config.mcpServers[identidad.split(":")[1]]
        if user_commands.server_is_the_users(servidor):
            return decision
        grant = user_commands.server_grant(servidor, cwd)
    return ask_for_project_command(decision, contexto, grant)


def decidir_accion(
    herramientas,
    accion,
    contexto: ContextoDePuerta,
    cwd: str | None = None,
    shell_dir: str | None = None,
) -> Decision:
    """The decision for an action of the agent (an `ActionEvent` of the vendor).

    A command of the `terminal` tool goes through the SAME decision as the bash
    route, so a command is treated the same wherever it comes from; a keystroke
    for the running process (`is_input`) is not a command. The tools with a path
    (file editor, `grep`, `glob`, `apply_patch`) bring it to the `read`/`edit`
    rules. MCP tools bring their identity (`mcp:<server>:<tool>`, P-042), so a
    rule of `permisos.toml` can name them, and so do our own question tool
    (`pregunta`, P-123) with its question, our own web tool (`webfetch`,
    P-117) with its URL and the vendored `invoke_skill` (B-30) with the name of
    the skill it loads. Code Mode (`execute`, B-24) brings `*`: it has no single
    operand —what a script does is the catalog it calls— so denying `execute *`
    removes it from a profile in every mode. Calling a subagent brings its id
    (`subagent`). The rest depend only on the modes, on the hook and on whether
    they declare themselves read-only, unless a `deny` rule takes the tool away by
    its name, or every tool with `*`.
    """
    comando = _comando_de_terminal(accion)
    if comando is not None:
        entrada = getattr(accion.action, "is_input", False) is True
        if entrada and es_tecla(comando):
            tecla = decidir_entrada(contexto)
            if tecla.accion is Accion.DENEGAR:
                return tecla
            return refused_by_name("bash", contexto) or tecla
        decision = decidir_comando(
            comando,
            contexto,
            cwd,
            declared=_riesgo_declarado(accion),
            shell_dir=shell_dir,
        )
        work_dir = getattr(accion.action, "work_dir", None)
        if work_dir and decision.accion is Accion.PERMITIR:
            return ask_for_work_dir(comando, contexto, work_dir, cwd) or decision
        return decision
    recursos = _recursos_de(accion)
    contexto = _without_linked_plan_files(recursos, contexto, cwd)
    recurso_mcp = _recurso_de_mcp(herramientas, accion)
    negativa = _negativa_de_memoria(recurso_mcp)
    if negativa is not None:
        return negativa
    if recurso_mcp is not None:
        recursos = (*recursos, recurso_mcp)
        contexto = _con_ambos_nombres(herramientas, accion, contexto, recurso_mcp[0])
    recurso_pregunta = _recurso_de_pregunta(accion)
    if recurso_pregunta is not None:
        recursos = (*recursos, recurso_pregunta)
    recurso_web = _recurso_de_web(accion)
    if recurso_web is not None:
        recursos = (*recursos, recurso_web)
    recurso_busqueda = _recurso_de_websearch(accion)
    if recurso_busqueda is not None:
        recursos = (*recursos, recurso_busqueda)
    recurso_skill = _recurso_de_skill(accion)
    if recurso_skill is not None:
        recursos = (*recursos, recurso_skill)
    busqueda = _search_resource(accion)
    if busqueda is not None:
        recursos = (*recursos, busqueda)
    recurso_subagente = _subagent_resource(accion)
    if recurso_subagente is not None:
        recursos = (*recursos, recurso_subagente)
    recurso_ejecuta = _recurso_de_ejecuta(accion)
    if recurso_ejecuta is not None:
        recursos = (*recursos, recurso_ejecuta)
    if accion.tool_name in NARROWABLE:
        contexto = only_dangerous(contexto)
    anotaciones = getattr(herramientas.get(accion.tool_name), "annotations", None)
    solo_lectura = (
        bool(getattr(anotaciones, "readOnlyHint", False))
        or (bool(recursos) and all(tipo == "read" for tipo, _ in recursos))
        or accion.tool_name in _HERRAMIENTAS_DE_PLAN
    )
    decision = decidir_recursos(
        solo_lectura=solo_lectura,
        riesgo=_riesgo_declarado(accion),
        contexto=contexto,
        recursos=recursos,
        cwd=cwd,
    )
    if decision.accion is Accion.DENEGAR:
        return decision
    negativa = _refused_name(accion.tool_name, recursos, contexto)
    if negativa is not None:
        return negativa
    if (
        accion.tool_name == _EJECUTA
        and decision.accion is Accion.PERMITIR
        and contexto.permiso == PermissionMode.AUTOMATICO
    ):
        return Decision(
            Accion.CONFIRMAR,
            decision.riesgo,
            "asks first: a Code Mode script is code that runs with no sandbox",
        )
    return _ask_for_project_tool(herramientas, accion, contexto, cwd, decision)


def _left_in(
    accion, contexto: ContextoDePuerta, cwd: str | None, shell_dir: str | None
) -> str | None:
    """Where the next action of a batch runs, once this one has run."""
    comando = _comando_de_terminal(accion)
    if comando is None:
        return shell_dir
    if getattr(accion.action, "reset", False) is True:
        shell_dir = cwd
    return directory_after(comando, contexto, shell_dir)


def _directorio_de_trabajo(state) -> str | None:
    """El espacio de trabajo de la conversación, si el estado lo dice.

    Es lo más cercano que hay al directorio del terminal: una acción no lleva su
    `cwd` y el agente puede haberlo cambiado con un `cd`.
    """
    espacio = getattr(state, "workspace", None)
    ruta = getattr(espacio, "working_dir", None)
    return str(ruta) if ruta else None


#: Cuántas conversaciones recuerdan su cuenta de pasos de modelo a la vez. La
#: cuenta es de memoria (una conversación empieza de cero y un reinicio del
#: servidor también), así que no puede crecer con el tiempo: se queda con las
#: últimas. Una cerrada por su tope no se desaloja; si no hay hueco, se frena la
#: entrada nueva en vez de reabrir una que ya alcanzó el suyo.
_CONVERSACIONES_RECORDADAS = 512

#: Los pasos por id. Un valor negativo es una tumba cerrada por el tope: su
#: magnitud es la cuenta alcanzada y ni el desalojo ni un paso nuevo la reabren.
_PASOS: dict[str, int] = {}


def _clave_de_conversacion(state) -> str:
    """El identificador de esta conversación, para su cuenta de pasos.

    El estado de la conversación lleva su propio id (`ConversationState.id`), y
    es ESE el que ata la cuenta: el mismo estado se lee en cada paso. Sin id no
    hay nada que atar, y la identidad del objeto es lo único que queda —un
    estado sin id no es una conversación que el producto guarde—.
    """
    identificador = str(getattr(state, "id", "") or "")
    return identificador or f"obj:{id(state):x}"


def _motivo_del_tope(maximo: int) -> str:
    return (
        f"llegaste al tope de {maximo} pasos de modelo de esta conversación: "
        "las herramientas están retiradas, responde con un resumen en texto de "
        "lo hecho y de lo que queda"
    )


def _contar_paso_de_la_conversacion(state, maximo: int | None) -> str:
    """El motivo del tope alcanzado, o "" si esta tanda de acciones todavía corre.

    Cada tanda de acciones que el modelo pide es un paso de modelo de la
    conversación (`Agent.step`, una llamada al modelo por tanda), y es lo que se
    cuenta aquí: al llegar al tope que la definición del agente declara
    (`steps`, J-4) las herramientas se retiran —la tanda se bloquea entera— y
    el motivo le pide al agente lo que tiene que hacer en su lugar: un resumen
    en texto. Sin tope no se cuenta nada, y el comportamiento es el de siempre.

    El recuento no baja nunca: al alcanzar el tope la conversación se cierra a
    las herramientas hasta el final, así que no hay un paso que lo desande. El
    mapa es LRU y se acota en TODA entrada; solo una conversación aún abierta
    puede desalojarse. Si todas las recordadas están cerradas, una nueva falla
    cerrada antes de contar, sin desalojar una tumba ni superar el límite.
    """
    if not maximo:
        return ""
    clave = _clave_de_conversacion(state)
    anterior = _PASOS.get(clave, 0)
    if anterior < 0:
        return _motivo_del_tope(maximo)
    if clave not in _PASOS:
        while len(_PASOS) >= _CONVERSACIONES_RECORDADAS:
            candidata = next(
                (nombre for nombre, cuenta in _PASOS.items() if cuenta > 0), None
            )
            if candidata is None:
                return (
                    "hay demasiadas conversaciones cerradas por su tope de pasos "
                    "para admitir otra con seguridad: reinicia el servidor antes "
                    "de continuar"
                )
            del _PASOS[candidata]
    else:
        # Reinsert to make this the most recently used conversation.
        del _PASOS[clave]
    pasos = anterior + 1
    alcanzado = pasos >= maximo
    _PASOS[clave] = -pasos if alcanzado else pasos
    return _motivo_del_tope(maximo) if alcanzado else ""


MOTIVO_SUBAGENTE_SIN_CONFIRMACION = (
    "a subagent has nobody to confirm with here, so what would ask for a "
    "confirmation is refused"
)
MOTIVO_SUBAGENTE_NO_APROBADO = (
    "the user did not approve this action of the subagent: it was denied, not "
    "answered in time, or the run was stopped"
)
MOTIVO_SIN_VEREDICTO = "this action was never decided, so it did not run"


def _hold(state, acciones) -> list[str]:
    """Keep as refused, until there is a verdict, what nothing refuses yet.

    An action is in the state as soon as the model asks for it, and a run that
    finds one there without a result runs it without coming to the gate. Returns
    the ids held by this call; what was already refused keeps its reason.
    """
    held = []
    for accion in acciones:
        if accion.id not in getattr(state, "blocked_actions", {}):
            state.block_action(accion.id, MOTIVO_SIN_VEREDICTO)
            held.append(accion.id)
    return held


def _release(state, ids) -> None:
    """Free those of `ids` that only wait for a verdict, all at once or none."""
    before = getattr(state, "blocked_actions", {})
    after = {
        key: reason
        for key, reason in before.items()
        if key not in ids or reason != MOTIVO_SIN_VEREDICTO
    }
    if len(after) == len(before):
        return
    try:
        state.blocked_actions = after
    except BaseException:
        state.blocked_actions = before
        raise


def _asked_text(agent_id: str, conversation: str, accion) -> str:
    """Which subagent asks, and the whole of what it wants to run.

    Every field that is not at its default is shown, since each may change what an
    approval means, and in full: hiding or cutting any of it could hide what runs.
    The entry is neither stored nor logged.
    """
    datos = getattr(accion, "action", None)
    dump = getattr(datos, "model_dump", None)
    if callable(dump):
        datos = dump(mode="json", exclude_defaults=True)
        datos.pop("kind", None)
    shown = json.dumps(datos, ensure_ascii=False, default=str)
    text = (
        f"subagent {agent_id!r} ({conversation[:8]}) wants to run "
        f"{accion.tool_name}: {shown}"
    )
    # A character that is not seen, or that reorders the line, would have the
    # user read something else than what runs.
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
        for c in text
    )


def _decide_for_a_child(herramientas, state, acciones, cwd, stopped) -> None:
    """Decide a subagent's batch, asking the user until nothing of it waits.

    What governs it may change while the user decides, so everything is decided
    again after each answer: what is denied by then is refused, and what has to be
    confirmed and was not approved is asked. `stopped` is None when there is no
    user to ask. The batch arrives held; whoever held it releases it.
    """
    refused: dict[str, str] = {}
    approved: set[str] = set()
    asked = True
    while asked:
        asked = False
        contexto = leer_contexto_de(callers.believed_tags(state), cwd)
        shell_dir = _terminal_directory(herramientas) or cwd
        for accion in acciones:
            if accion.id in refused:
                continue
            decision = decidir_accion(herramientas, accion, contexto, cwd, shell_dir)
            if decision.accion is not Accion.DENEGAR:
                shell_dir = _left_in(accion, contexto, cwd, shell_dir)
            if decision.accion is Accion.DENEGAR:
                refused[accion.id] = decision.motivo
            elif decision.accion is Accion.CONFIRMAR and accion.id not in approved:
                if stopped is None:
                    refused[accion.id] = MOTIVO_SUBAGENTE_SIN_CONFIRMACION
                    continue
                if _user_approves(state, accion, decision, cwd, stopped):
                    approved.add(accion.id)
                else:
                    refused[accion.id] = MOTIVO_SUBAGENTE_NO_APROBADO
                asked = True
                break
    for accion in acciones:
        if accion.id in refused:
            state.block_action(accion.id, refused[accion.id])


def _user_approves(
    state, accion, decision: Decision, cwd: str | None, stopped: Callable[[], bool]
) -> bool:
    """Ask the user for one action of a subagent, and wait in the child's run.

    The question is an entry of the one tray, answered by its routes: nothing of the
    parent is locked for it, and the run of the child is the same one afterwards, so
    its step cap and its stop hold. It ends with the answer, the expiry or a stop.
    """
    child = callers.child_caller(state)
    clave = CONFIRMACIONES.pedir(
        _asked_text(
            "" if child is None else child.agent, _clave_de_conversacion(state), accion
        ),
        # Its own identity: no other action shares this entry or its approval.
        secrets.token_hex(16),
        origen=ORIGEN_SUBAGENTE,
        contexto=cwd or "",
        detalle={"riesgo": decision.riesgo.value, "motivo": decision.motivo},
    )
    try:
        with callers.asking(state):
            while not stopped():
                approved = CONFIRMACIONES.veredicto(clave)
                if approved is not None:
                    return approved and not stopped()
                time.sleep(_ASK_AGAIN_S)
        return False
    finally:
        CONFIRMACIONES.rechazar(clave)


def contexto_de_un_hijo(tags: object) -> bool:
    """Whether these believed tags are those of a subagent, complete or not."""
    try:
        return child_identity(tags) is not None
    except AgentDefinitionError:
        return True


def _envolver_ejecucion(agente) -> None:
    """Each tool runs on behalf of its conversation (idempotent).

    A tool body re-reads the gate from its own thread with a directory and
    nothing else; the identity is installed here, in that same thread.
    """
    original = getattr(agente, "_execute_action_event", None)
    if original is None or getattr(original, _MARCA_EJECUCION, False):
        return

    @functools.wraps(original)
    def _execute_action_event(self, conversation, action_event):
        state = getattr(conversation, "state", None)
        with on_behalf_of(callers.believed_tags(state)):
            return original(self, conversation, action_event)

    setattr(_execute_action_event, _MARCA_EJECUCION, True)
    agente._execute_action_event = _execute_action_event


def pasar_por_la_puerta(herramientas, state, acciones, espera) -> bool:
    """Aplica la puerta a las acciones que el agente acaba de pedir.

    Las denegadas se marcan como bloqueadas en el estado de la conversación: el
    vendor las convierte en un rechazo que el agente lee (con el motivo) en vez
    de ejecutarlas, y eso vale también si luego se acepta el resto. Si alguna
    necesita confirmación, deja el estado en `espera` (el que pinta los botones
    de la interfaz) y devuelve True. Un agente sin efectos (ver `_SIN_EFECTOS`)
    nunca pide: solo puede ser denegado.

    Con un agente declarado que declara `steps` (J-4): cada tanda de acciones
    es un paso de modelo de la conversación, y al alcanzar el tope las
    herramientas se retiran —la tanda se bloquea entera, con su motivo— para
    que el agente responda con un resumen en texto en vez de seguir dando
    vueltas. Sin tope declarado el comportamiento es el de siempre, y un paso
    que llega sin herramientas para bloquear no cambia nada (la conversación ya
    se cerró con un texto).
    """
    if not acciones:
        return False
    if len(acciones) == 1 and acciones[0].tool_name in _SIN_CONFIRMAR:
        return False
    tags = callers.believed_tags(state)
    # A subagent's run accepts a pending action on its own, so its conversation
    # never parks: the user is asked from here, and without one it is refused.
    de_un_hijo = contexto_de_un_hijo(tags)
    held = _hold(state, acciones) if de_un_hijo else []
    cwd = _directorio_de_trabajo(state)
    # El espacio de trabajo de la conversación es el proyecto: su capa de
    # `.mag/` manda sobre la del estado en las claves que declara (P-120).
    contexto = leer_contexto_de(tags, cwd)
    paso = _contar_paso_de_la_conversacion(state, contexto.steps_maximo)
    if paso:
        for accion in acciones:
            state.block_action(accion.id, paso)
        return False
    puede_pedir = not agente_sin_efectos(herramientas)
    sin_nadie = politica_de_corridas.es_espacio_de_corrida(cwd)
    if de_un_hijo:
        stopped = None if sin_nadie else callers.stop_signal(state)
        _decide_for_a_child(herramientas, state, acciones, cwd, stopped)
        _release(state, held)
        return False
    hay_que_pedir = False
    offered: list[Grant] = []
    every_question_is_a_grant = True
    shell_dir = _terminal_directory(herramientas) or cwd
    for accion in acciones:
        decision = decidir_accion(herramientas, accion, contexto, cwd, shell_dir)
        if decision.accion is not Accion.DENEGAR:
            shell_dir = _left_in(accion, contexto, cwd, shell_dir)
        if decision.accion is Accion.DENEGAR:
            state.block_action(accion.id, decision.motivo)
        elif decision.accion is Accion.CONFIRMAR and not puede_pedir:
            # An agent that never asks does not get a permission unasked.
            if decision.grants:
                state.block_action(accion.id, decision.motivo)
        elif decision.accion is Accion.CONFIRMAR:
            offered.extend(decision.grants)
            every_question_is_a_grant &= bool(decision.grants)
            if sin_nadie:
                # Corrida de automatización: no hay quien confirme. Lo que
                # pediría confirmación se deniega (política de las corridas sin
                # supervisión), y la conversación no se queda esperando.
                state.block_action(
                    accion.id, politica_de_corridas.MOTIVO_SIN_SUPERVISION
                )
            else:
                hay_que_pedir = True
    conversation = _clave_de_conversacion(state).replace("-", "")
    _PENDING_GRANTS.pop(conversation, None)
    if hay_que_pedir:
        state.execution_status = espera
        if offered and every_question_is_a_grant:
            _PENDING_GRANTS[conversation] = _as_rows(tuple(dict.fromkeys(offered)))
    return hay_que_pedir


def _envolver_agente(agente) -> None:
    """La puerta decide antes de que el agente ejecute, con el vendor o sin él.

    Se llama a la puerta ANTES de a la política del vendor: lo denegado queda
    bloqueado aunque el vendor pida confirmación y el usuario la acepte. Lo
    que el vendor ya pide por su política sigue pidiéndose (gana lo más
    estricto) y lo que pide la puerta se pide aunque la política de la
    conversación sea `NeverConfirm`, que es lo que traen las conversaciones de
    la API y las de la interfaz por defecto.

    Fails closed: an action is held from the moment it is recorded until the
    gate and the vendor's policy have both ended without an error.
    """
    _envolver_ejecucion(agente)
    original = agente._requires_user_confirmation
    if getattr(original, _MARCA, False):
        return
    from openhands.sdk.conversation.state import ConversationExecutionStatus
    from openhands.sdk.event import ActionEvent

    espera = ConversationExecutionStatus.WAITING_FOR_CONFIRMATION

    @functools.wraps(original)
    def _requires_user_confirmation(self, state, action_events):
        _hold(state, action_events)
        pide = pasar_por_la_puerta(self.tools_map, state, action_events, espera)
        pide = original(self, state, action_events) or pide
        _release(state, {accion.id for accion in action_events})
        return pide

    setattr(_requires_user_confirmation, _MARCA, True)
    agente._requires_user_confirmation = _requires_user_confirmation
    _hold_what_is_recorded(agente, ActionEvent)
    _keep_refusals(agente)


def _hold_what_is_recorded(agente, action_type) -> None:
    """Hold each action before it is recorded: what follows may never be reached."""
    original = agente._get_action_event

    @functools.wraps(original)
    def _get_action_event(self, tool_call, *args, **kwargs):
        record = kwargs["on_event"]
        state = kwargs["conversation"].state

        def on_event(event):
            if isinstance(event, action_type) and event.action is not None:
                _hold(state, [event])
            record(event)

        kwargs["on_event"] = on_event
        return original(self, tool_call, *args, **kwargs)

    agente._get_action_event = _get_action_event


def _keep_refusals(agente) -> None:
    """A run of tools that breaks or is interrupted does not lose a refusal.

    The vendor takes each refusal out of the state before it records it.
    """
    run = agente._execute_actions
    arun = agente._aexecute_actions

    def restore(state, refused):
        state.blocked_actions = {**refused, **state.blocked_actions}

    @functools.wraps(run)
    def _execute_actions(self, conversation, action_events, on_event):
        refused = dict(conversation.state.blocked_actions)
        try:
            return run(self, conversation, action_events, on_event)
        except BaseException:
            restore(conversation.state, refused)
            raise

    @functools.wraps(arun)
    async def _aexecute_actions(self, conversation, action_events, on_event):
        refused = dict(conversation.state.blocked_actions)
        try:
            return await arun(self, conversation, action_events, on_event)
        except BaseException:
            restore(conversation.state, refused)
            raise

    agente._execute_actions = _execute_actions
    agente._aexecute_actions = _aexecute_actions


def _envolver_hooks() -> None:
    """A `PreToolUse` hook that reaches no verdict blocks (idempotent).

    A hook that could not be run, ran out of time or was killed decided nothing;
    one that ended with its own exit code keeps the meaning of that code.
    """
    HookManager = importlib.import_module("openhands.sdk.hooks.manager").HookManager

    original = HookManager.run_pre_tool_use
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def run_pre_tool_use(self, tool_name, tool_input):
        allowed, results = original(self, tool_name, tool_input)
        for result in results:
            if not result.success and result.exit_code <= 0:
                result.blocked = True
                result.reason = result.reason or result.error
                allowed = False
        return allowed, results

    setattr(run_pre_tool_use, _MARCA, True)
    HookManager.run_pre_tool_use = run_pre_tool_use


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


def _implicit_primary(prefs: dict, cwd: str | None):
    """The shipped profile these preferences leave in charge, or None."""
    return mag_api.implicit_agent(
        AgentMode(prefs["agent"]["mode"]),
        _permiso_de(prefs),
        cwd=cwd,
    )


def primary_in_force(cwd: str | None) -> AgentDefinition | None:
    """The agent a conversation there runs as, or None without a brain registry.

    One that cannot be read, or cannot be a primary, raises with its reason.
    """
    try:
        prefs = mag_api.leer_prefs(cwd)
    except mag_api.MagApiError:
        prefs = mag_api.prefs_de_reserva()
    selected = str(prefs["agent"].get("definition", "") or "")
    if selected:
        return mag_api.eligible_agent(selected, AgentInvocation.PRIMARY, cwd=cwd)
    defn = _implicit_primary(prefs, cwd)
    if defn is not None:
        mag_api.check_invocation(defn, AgentInvocation.PRIMARY)
    return defn


def _aplicar_superposicion_al_llm(request, carpeta):
    """Leave in the conversation's LLM whose `request` overlay its calls carry.

    It is a reference to the agent in force, and the values stay in its declaration
    (`request_overlay`). A reference the request brings is taken out first. An
    unreadable declaration is left to the gate's existing refusal path.
    """
    agente = getattr(request, "agent", None)
    llm = getattr(agente, "llm", None)
    if agente is None or llm is None:
        return request
    request_overlay.without_references(agente)
    if not carpeta:
        return request
    try:
        defn = primary_in_force(str(carpeta))
    except mag_api.MagApiError, ManagedConfigError, KeyError, ValueError:
        return request
    if defn is None:
        return request
    referencia = request_overlay.reference_to(
        defn, AgentInvocation.PRIMARY, str(carpeta)
    )
    if referencia is None:
        return request
    campos = {
        "extra_headers": None,
        "litellm_extra_body": {OVERLAY_FIELD: request_overlay.sealed(referencia)},
    }
    agente = agente.model_copy(update={"llm": llm.model_copy(update=campos)})
    return request.model_copy(update={"agent": agente})


# --- La sesión viva (P-118) --------------------------------------------------

# La sesión de este servidor, si el montaje la puso. Los envoltorios de abajo
# cuelgan de clases del vendor, que son únicas por proceso y no saben de la app,
# así que la sesión se alcanza como las demás piezas propias del montaje: una
# para todo el proceso. Sin ella no se marca nada, y el comportamiento es el de
# siempre.
_SESION: "SesionViva | None" = None


def instalar_sesion_viva(sesion) -> None:
    """La sesión que este montaje restaura y escribe (P-118)."""
    global _SESION
    _SESION = sesion


def marcar_conversacion_viva(conversacion: str, espacio: str = "") -> None:
    """`conversacion` es en la que está el usuario a partir de ahora."""
    if _SESION is not None:
        _SESION.marcar_conversacion(conversacion, espacio)


def olvidar_conversacion_viva() -> None:
    """La conversación viva desapareció: la sesión ya no apunta a ninguna."""
    if _SESION is not None:
        _SESION.olvidar_conversacion()


def conectar_bandeja_a_la_sesion() -> None:
    """La bandeja se restaura de la sesión y la sesión la refleja (P-118).

    Va en los dos sentidos y en este orden: primero se rellena con lo que dejó
    la ejecución anterior (con los mismos ids, que es de lo que se trata), y
    después cada cambio se escribe. El espejo es la bandeja, no al revés: si no
    se puede escribir el fichero, la confirmación sigue funcionando. Lo que no
    sirve para restaurar —un origen que no existe, una ya caducada— lo descarta
    la propia bandeja (`restaurar`).
    """
    if _SESION is None:
        return
    sesion = _SESION
    CONFIRMACIONES.restaurar(sesion.pendientes())
    CONFIRMACIONES.al_cambiar = lambda: sesion.fijar_pendientes(CONFIRMACIONES.dump())


def _declared_tools(carpeta: str | None) -> tuple[str, ...]:
    """The `tools` of the agent in force there, or none declared."""
    try:
        defn = primary_in_force(carpeta)
    except mag_api.MagApiError, KeyError, ValueError:
        # An unreadable configuration is the gate's to refuse, action by action.
        return ()
    return defn.tools if defn is not None else ()


def refuse_ineligible_primary(carpeta: str | None) -> None:
    """Refuse a conversation whose selected agent cannot be its primary.

    It is asked before anything of the conversation exists —no confirmation, no
    LLM, no vendor call—, on the preference in force where the conversation is,
    state and project merged, so a project that narrows a valid agent is caught
    too. With no `agent.definition` the shipped profile that would govern is the
    one judged, and a configuration that cannot be read is left to the gate,
    which denies everything then.
    """
    try:
        prefs = mag_api.leer_prefs(carpeta)
        selected = str(prefs["agent"].get("definition", "") or "")
        implicit = None if selected else _implicit_primary(prefs, carpeta)
    except mag_api.MagApiError, KeyError, ValueError:
        return
    if not selected and implicit is None:
        return
    try:
        if implicit is not None:
            mag_api.check_invocation(implicit, AgentInvocation.PRIMARY)
        else:
            mag_api.check_primary_selection(selected, carpeta)
    except mag_api.MagApiError as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "agente_no_invocable", "motivo": str(exc)},
        ) from None


def _refuse_reserved_tags(tags: object) -> None:
    """Refuse the tags that say a conversation is a subagent's.

    Only this server writes them, on the children it opens. The gate would run
    nothing in a conversation that carries them, and saying it here says why.
    """
    if callers.claims_identity(tags):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "reserved_tags",
                "motivo": "these tags are written by the server: "
                + ", ".join(sorted(callers.RESERVED_TAGS)),
            },
        )


async def _directory_of(servicio, conversation_id) -> str | None:
    """Where a conversation works, or None when there is no such conversation."""
    event_service = await servicio.get_event_service(conversation_id)
    espacio = getattr(getattr(event_service, "stored", None), "workspace", None)
    ruta = getattr(espacio, "working_dir", None)
    return str(ruta) if ruta else None


def _envolver_cambios(servicio) -> None:
    """Changing and forking a conversation take no more than creating one does."""
    cambiar = getattr(servicio, "update_conversation", None)
    if cambiar is not None and not getattr(cambiar, _MARCA, False):

        @functools.wraps(cambiar)
        async def update_conversation(self, conversation_id, request):
            _refuse_reserved_tags(getattr(request, "tags", None))
            return await cambiar(self, conversation_id, request)

        setattr(update_conversation, _MARCA, True)
        servicio.update_conversation = update_conversation

    bifurcar = getattr(servicio, "fork_conversation", None)
    if bifurcar is not None and not getattr(bifurcar, _MARCA, False):

        @functools.wraps(bifurcar)
        async def fork_conversation(self, source_id, **options):
            _refuse_reserved_tags(options.get("tags"))
            carpeta = await _directory_of(self, source_id)
            if carpeta is not None:
                refuse_ineligible_primary(carpeta)
            return await bifurcar(self, source_id, **options)

        setattr(fork_conversation, _MARCA, True)
        servicio.fork_conversation = fork_conversation


def _envolver_conversaciones(servicio) -> None:
    """Las conversaciones nuevas heredan del modo activo la política mínima.

    Aquí se decide también el comando ACP de la petición (`acp_permitidos`), y
    aquí se marca la conversación como la viva (P-118): la que el usuario acaba
    de abrir es en la que está, así que el siguiente arranque continúa ahí.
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
                carpeta = getattr(
                    getattr(request, "workspace", None), "working_dir", None
                )
                _refuse_reserved_tags(getattr(request, "tags", None))
                refuse_ineligible_primary(str(carpeta) if carpeta else None)
                # El comando ACP de la petición se decide ANTES de crear nada: si
                # no está en la lista cerrada (`acp_permitidos`) pasa por esta
                # misma puerta y responde 403 o 409 sin lanzar el agente.
                autorizar_conversacion_acp(request)
                contexto = leer_contexto(str(carpeta) if carpeta else None)
                carpeta_de_trabajo = str(carpeta) if carpeta else None
                with tool_set_hook.creating(
                    request, carpeta_de_trabajo, _declared_tools(carpeta_de_trabajo)
                ) as request:
                    politica = politica_para_conversacion_nueva(
                        request.confirmation_policy,
                        contexto,
                        _herramientas_del_agente(request),
                        sin_supervision=politica_de_corridas.es_espacio_de_corrida(
                            carpeta
                        ),
                    )
                    if politica is not request.confirmation_policy:
                        request = request.model_copy(
                            update={"confirmation_policy": politica}
                        )
                    request = _aplicar_superposicion_al_llm(request, carpeta)
                    request = _with_plan_instruction(request, contexto)
                    info = await original(self, request)
                marcar_conversacion_viva(
                    str(getattr(info, "id", "") or ""), str(carpeta or "")
                )
                return info

            setattr(arrancar, _MARCA, True)
            return arrancar

        setattr(servicio, nombre, envolver(original))

    borrar = getattr(servicio, "delete_conversation", None)
    if borrar is not None and not getattr(borrar, _MARCA, False):

        @functools.wraps(borrar)
        async def borrar_conversacion(self, conversation_id):
            borrada = await borrar(self, conversation_id)
            # La sesión no puede apuntar a una conversación que ya no existe:
            # el siguiente arranque iría a un 404.
            if borrada:
                olvidar_conversacion_viva()
            return borrada

        setattr(borrar_conversacion, _MARCA, True)
        servicio.delete_conversation = borrar_conversacion


def instalar_gate_ejecucion(app, token: str, sesion=None) -> None:
    """Engancha la puerta en el servidor vendido y abre la ruta de confirmación.

    Se llama una vez desde `create_app`, con el vendor ya importado. Es
    idempotente: montar dos apps en el mismo proceso no envuelve dos veces.

    `sesion` es la sesión viva (P-118). Con ella, lo que el usuario abre aquí
    queda registrado y la bandeja se restaura de lo que la ejecución anterior
    dejó pendiente.

    También instala, desde aquí, lo que cuelga del mismo envoltorio del
    agente: el formato tras cada escritura (P-116) y el deshacer/rehacer de lo
    que la puerta autorizó (P-114).
    """
    from openhands.agent_server.bash_service import BashEventService
    from openhands.agent_server.conversation_service import ConversationService
    from openhands.sdk.agent import Agent

    if sesion is not None:
        instalar_sesion_viva(sesion)
        conectar_bandeja_a_la_sesion()
    _envolver_bash(BashEventService)
    _envolver_agente(Agent)
    _envolver_hooks()
    _envolver_conversaciones(ConversationService)
    _envolver_cambios(ConversationService)
    _registrar_rutas(app, token)

    from multiagentg.infrastructure.agent_server.gate_mensajes import (
        instalar_gate_mensajes,
    )
    from multiagentg.infrastructure.agent_server.gate_superficies import (
        instalar_gate_superficies,
    )

    instalar_gate_mensajes()
    instalar_gate_superficies()

    # Formato tras cada escritura del agente (P-116): el mismo formateador de
    # `mag formato`, en el punto posterior del turno que `post_tool` gobierna.
    from multiagentg.infrastructure.agent_server.formato_tras_escritura import (
        instalar_formato_tras_escritura,
    )

    instalar_formato_tras_escritura()

    # Deshacer/rehacer de lo que la puerta autorizó (P-114): se engancha en el
    # mismo punto que el formato (`Agent._execute_action_event`), después de
    # él, para que su instantánea previa sea la primera y la posterior incluya
    # también lo formateado. Sus rutas propias cuelgan de esta misma app.
    from multiagentg.infrastructure.agent_server.historial_agente import (
        instalar_historial_agente,
    )

    instalar_historial_agente(app, token)
