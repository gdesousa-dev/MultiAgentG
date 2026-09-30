"""La puerta de ejecución: permitir, confirmar o denegar ANTES de correr.

Hasta aquí el clasificador de comandos, los modos de permisos, las reglas de
`permisos.toml` y el hook `pre_tool` de `hooks.toml` se guardaban y se mostraban,
pero nada los consultaba antes de ejecutar (P-021). Esta es la decisión que los
cruza, en una sola función pura que usan los dos sitios donde algo se ejecuta:
la ruta bash del servidor vendido y las acciones del agente.

Quién manda sobre quién, de mayor a menor:

1. `deny` no se negocia y vale en todos los modos, `bypass` incluido: el hook
   `pre_tool` en `deny`, el modo de agente `plan` (propone, no ejecuta; solo se
   salva la lectura probada) y una regla de permisos `deny`. Las reglas miran
   lo que el guion lanza y no solo cómo está escrito (`domain.commands.analisis`):
   el texto de cada comando simple, su forma sin comillas, sin la ruta del
   programa y sin asignaciones, y los de dentro de `sh -c '…'`, `pwsh -Command`,
   `cmd /c`, `eval` y de los envoltorios (`sudo`, `env`, `xargs`…). Lo que ni
   así se ve (`$c x`) no se puede negar: por eso no se dispensa (punto 5).
2. Las sondas de solo lectura de la propia interfaz pasan (ver
   `domain.commands.sondas`), salvo lo anterior.
3. El hook `pre_tool` en `ask` (o con un valor que no es allow/deny/ask) pide
   confirmar.
4. El modo de permisos decide con su política y el riesgo del clasificador:
   `preguntar` lo pide siempre, `automatico` lo de riesgo HIGH o UNKNOWN y
   `bypass` nada.
5. Una regla `allow` dispensa la confirmación que el modo pediría, pero solo de
   un comando simple entero (sin lista, tubería, sustitución, redirección ni
   asignaciones), de un programa que se ve y nunca de uno HIGH: el patrón
   `git *` coincide con `git log; touch x` como texto, y no por eso ese guion
   es «git»; y `*` coincide con `$c x` sin saber qué es `$c`. Una regla `ask`
   no añade nada: es lo que el modo decida (con la base por defecto
   `bash * ask`, `automatico` pediría todo y dejaría de ser un modo).

Sin efectos: recibe la configuración ya leída. Leerla del disco y cortar la
ejecución es de infraestructura.
"""

from dataclasses import dataclass
from enum import StrEnum

from multiagentg.domain.commands import (
    classify_command,
    iter_commands,
    node_text,
    parse_shell_program,
)
from multiagentg.domain.commands.analisis import analizar_guion
from multiagentg.domain.commands.sondas import es_sonda_de_ui
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import (
    AgentMode,
    PermissionMode,
    politica_de_permiso,
)
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla, regla_ganadora

__all__ = [
    "Accion",
    "ContextoDePuerta",
    "Decision",
    "decidir_comando",
    "decidir_entrada",
    "decidir_herramienta",
    "decidir_recursos",
]

_HERRAMIENTA_SHELL = "bash"


class Accion(StrEnum):
    PERMITIR = "permitir"
    CONFIRMAR = "confirmar"
    DENEGAR = "denegar"


@dataclass(frozen=True, slots=True)
class Decision:
    """Qué hacer con lo que se quiere ejecutar, el riesgo que se le dio y por qué."""

    accion: Accion
    riesgo: SecurityRisk
    motivo: str


@dataclass(frozen=True, slots=True)
class ContextoDePuerta:
    """La configuración que gobierna la decisión, ya leída.

    Los valores por defecto son los del producto: `build`, `preguntar`, las
    reglas por defecto y el hook `pre_tool` en `allow`.
    """

    agente: AgentMode = AgentMode.BUILD
    permiso: PermissionMode = PermissionMode.PREGUNTAR
    reglas: tuple[Regla, ...] = REGLAS_DEFECTO
    pre_tool: str = "allow"


@dataclass(frozen=True, slots=True)
class _Analisis:
    candidatos: tuple[str, ...]
    simple: str | None
    #: Algo del guion solo se sabe al ejecutar: ninguna regla `allow` lo dispensa.
    incierto: bool


def _comando_simple(comando: str) -> str | None:
    """El texto del comando cuando el guion ENTERO es uno solo y sin nada alrededor."""
    try:
        programa = parse_shell_program(comando)
    except UnicodeEncodeError:
        return None
    comandos = tuple(iter_commands(programa))
    raiz = programa.parse_result.tree.root_node.named_children
    if (
        not programa.parse_result.has_error
        and len(comandos) == 1
        and len(raiz) == 1
        and raiz[0].type == "command"
        and not comandos[0].assignments
        and not comandos[0].has_error
    ):
        return node_text(programa, comandos[0].node)
    return None


def _analizar(comando: str) -> _Analisis:
    """Los textos contra los que se prueban las reglas y el comando simple entero.

    `candidatos` lleva la cadena completa y, por cada comando simple que lanza
    el guion —también los de dentro de `$( )`, de las tuberías, de los guiones
    de `sh -c` y de los envoltorios—, su texto y su forma sin comillas, sin ruta
    de programa, sin asignaciones y sin redirecciones. `simple` es el texto del
    comando cuando el guion ENTERO es uno solo y sin nada alrededor: el único
    caso en que una regla `allow` vale.
    """
    guion = analizar_guion(comando)
    candidatos: list[str] = [comando]
    for invocacion in guion.invocaciones:
        candidatos.append(invocacion.original)
        if invocacion.canonico is not None:
            candidatos.append(invocacion.canonico)
    return _Analisis(
        tuple(dict.fromkeys(candidatos)), _comando_simple(comando), guion.dinamico
    )


def _regla_que_deniega(reglas: tuple[Regla, ...], analisis: _Analisis):
    for candidato in analisis.candidatos:
        ganadora = regla_ganadora(reglas, _HERRAMIENTA_SHELL, candidato)
        if ganadora is not None and ganadora.veredicto == "deny":
            return candidato, ganadora
    return None


def decidir_comando(comando: str, contexto: ContextoDePuerta) -> Decision:
    """Qué hacer con un comando de shell antes de ejecutarlo."""
    sonda = es_sonda_de_ui(comando)
    riesgo = SecurityRisk.LOW if sonda else classify_command(comando)

    if contexto.pre_tool == "deny":
        return Decision(Accion.DENEGAR, riesgo, "el hook pre_tool está en deny")
    if contexto.agente == AgentMode.PLAN and riesgo != SecurityRisk.LOW:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            "modo plan: propone, no ejecuta (solo se permite lo de lectura)",
        )
    analisis = _analizar(comando)
    negada = _regla_que_deniega(contexto.reglas, analisis)
    if negada is not None:
        candidato, regla = negada
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"una regla de permisos deniega «{candidato}» (bash {regla.patron})",
        )

    if sonda:
        return Decision(
            Accion.PERMITIR, riesgo, "sonda de solo lectura de la propia interfaz"
        )
    if contexto.pre_tool != "allow":
        return Decision(Accion.CONFIRMAR, riesgo, "el hook pre_tool está en ask")

    if not politica_de_permiso(contexto.permiso).should_confirm(riesgo):
        return Decision(
            Accion.PERMITIR, riesgo, f"modo {contexto.permiso}: riesgo {riesgo}"
        )
    if (
        riesgo != SecurityRisk.HIGH
        and analisis.simple is not None
        and not analisis.incierto
    ):
        permitida = regla_ganadora(contexto.reglas, _HERRAMIENTA_SHELL, analisis.simple)
        if permitida is not None and permitida.veredicto == "allow":
            return Decision(
                Accion.PERMITIR,
                riesgo,
                f"la regla de permisos «bash {permitida.patron}» lo permite",
            )
    return Decision(
        Accion.CONFIRMAR, riesgo, f"modo {contexto.permiso}: riesgo {riesgo}"
    )


def decidir_herramienta(
    *,
    solo_lectura: bool,
    riesgo: SecurityRisk,
    contexto: ContextoDePuerta,
    recurso: tuple[str, str] | None = None,
) -> Decision:
    """Qué hacer con una acción del agente que no es un comando de shell.

    Args:
        solo_lectura: La herramienta declara que no modifica nada.
        riesgo: El riesgo que declaró la acción (UNKNOWN si nadie lo evaluó).
        contexto: La configuración vigente.
        recurso: `(herramienta, entrada)` con el nombre que usan las reglas de
            permisos (`read` o `edit`) y la ruta sobre la que actúa la acción,
            para las herramientas que tienen una (el editor de ficheros). Una
            regla `deny` la niega en todos los modos; una `allow` dispensa la
            confirmación salvo que el riesgo sea HIGH, como con los comandos.
    """
    if contexto.pre_tool == "deny":
        return Decision(Accion.DENEGAR, riesgo, "el hook pre_tool está en deny")
    if contexto.agente == AgentMode.PLAN and not solo_lectura:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            "modo plan: propone, no ejecuta (solo se permite lo de lectura)",
        )
    regla = regla_ganadora(contexto.reglas, *recurso) if recurso else None
    if regla is not None and regla.veredicto == "deny" and recurso:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"una regla de permisos deniega «{recurso[1]}» ({recurso[0]} {regla.patron})",
        )
    if contexto.pre_tool != "allow":
        return Decision(Accion.CONFIRMAR, riesgo, "el hook pre_tool está en ask")

    efectivo = SecurityRisk.LOW if solo_lectura else riesgo
    if not politica_de_permiso(contexto.permiso).should_confirm(efectivo):
        return Decision(
            Accion.PERMITIR, efectivo, f"modo {contexto.permiso}: riesgo {efectivo}"
        )
    if (
        regla is not None
        and regla.veredicto == "allow"
        and recurso
        and efectivo != SecurityRisk.HIGH
    ):
        return Decision(
            Accion.PERMITIR,
            efectivo,
            f"la regla de permisos «{recurso[0]} {regla.patron}» lo permite",
        )
    return Decision(
        Accion.CONFIRMAR, efectivo, f"modo {contexto.permiso}: riesgo {efectivo}"
    )


def decidir_entrada(contexto: ContextoDePuerta) -> Decision:
    """Qué hacer con una tecla enviada a un proceso que ya corre (`C-c`, `ENTER`…).

    No es un comando: no lanza nada nuevo, el proceso ya pasó por la puerta al
    arrancar. Solo el hook `pre_tool` la alcanza, como a cualquier herramienta.
    """
    if contexto.pre_tool == "deny":
        return Decision(
            Accion.DENEGAR, SecurityRisk.LOW, "el hook pre_tool está en deny"
        )
    if contexto.pre_tool != "allow":
        return Decision(
            Accion.CONFIRMAR, SecurityRisk.LOW, "el hook pre_tool está en ask"
        )
    return Decision(
        Accion.PERMITIR,
        SecurityRisk.LOW,
        "tecla a un proceso que ya corre: no es un comando",
    )


_ORDEN = {Accion.PERMITIR: 0, Accion.CONFIRMAR: 1, Accion.DENEGAR: 2}


def decidir_recursos(
    *,
    solo_lectura: bool,
    riesgo: SecurityRisk,
    contexto: ContextoDePuerta,
    recursos: tuple[tuple[str, str], ...] = (),
) -> Decision:
    """La decisión más estricta sobre todas las rutas de una acción.

    Un parche o una búsqueda nombran varias rutas (`(herramienta, ruta)`, como en
    `decidir_herramienta`): basta que una sea denegada para denegar la acción, y
    solo se dispensa si se dispensan todas. Sin rutas, es `decidir_herramienta`.
    """
    decisiones = [
        decidir_herramienta(
            solo_lectura=solo_lectura, riesgo=riesgo, contexto=contexto, recurso=recurso
        )
        for recurso in recursos
    ] or [
        decidir_herramienta(solo_lectura=solo_lectura, riesgo=riesgo, contexto=contexto)
    ]
    return max(decisiones, key=lambda decision: _ORDEN[decision.accion])
