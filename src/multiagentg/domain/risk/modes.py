"""Modos de agente y de permisos (dominio puro).

Dos ejes independientes:
- agente: plan (propone, no ejecuta) vs build (ejecuta).
- permisos: preguntar (todo pide) vs automatico (pide lo riesgoso)
  vs bypass (nada pide, como hoy ejecuta el vendor por defecto).
"""

from enum import StrEnum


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
