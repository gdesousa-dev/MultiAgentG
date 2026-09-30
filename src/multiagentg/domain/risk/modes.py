"""Modos de agente y de permisos (dominio puro).

Dos ejes independientes:
- agente: plan (propone, no ejecuta) vs build (ejecuta).
- permisos: preguntar (todo pide) vs automatico (pide lo riesgoso)
  vs bypass (nada pide, como hoy ejecuta el vendor por defecto).
"""

from enum import StrEnum

from multiagentg.domain.risk.policy import (
    AlwaysConfirm,
    ConfirmationPolicyBase,
    ConfirmRisky,
    NeverConfirm,
)


class AgentMode(StrEnum):
    PLAN = "plan"
    BUILD = "build"


class PermissionMode(StrEnum):
    PREGUNTAR = "preguntar"
    AUTOMATICO = "automatico"
    BYPASS = "bypass"


#: Política vendor equivalente (el vendor trae las mismas tres clases).
POLITICA_VENDOR = {
    PermissionMode.PREGUNTAR: "AlwaysConfirm",
    PermissionMode.AUTOMATICO: "ConfirmRisky",
    PermissionMode.BYPASS: "NeverConfirm",
}


def puede_ejecutar(modo: AgentMode) -> bool:
    """Plan propone; solo build ejecuta."""
    return modo == AgentMode.BUILD


def politica_vendor(modo: PermissionMode) -> str:
    """Nombre de la ConfirmationPolicy del vendor para el modo."""
    return POLITICA_VENDOR[modo]


def politica_de_permiso(modo: PermissionMode) -> ConfirmationPolicyBase:
    """La política de dominio que cumple el modo de permisos.

    Es la que decide si un comando, ya clasificado, necesita confirmación:
    preguntar lo pide siempre, automatico solo cuando el riesgo es HIGH o
    UNKNOWN (la política por defecto del dominio) y bypass nunca.
    """
    if modo == PermissionMode.PREGUNTAR:
        return AlwaysConfirm()
    if modo == PermissionMode.AUTOMATICO:
        return ConfirmRisky()
    return NeverConfirm()


def politica_minima_conversacion(modo: PermissionMode) -> str | None:
    """Nombre de la política vendor que una conversación nueva no puede rebajar.

    Solo `preguntar` tiene una política vendor que lo expresa entero
    (`AlwaysConfirm`). `automatico` depende del riesgo de cada acción, que el
    vendor sin analizador no sabe dar (todo sería UNKNOWN y lo pediría todo):
    lo decide la puerta de ejecución acción a acción. `bypass` no exige nada.
    """
    if modo == PermissionMode.PREGUNTAR:
        return POLITICA_VENDOR[modo]
    return None
