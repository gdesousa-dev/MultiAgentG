"""Puerta web: investigar en internet (solo con clave, nunca en disco)."""

from multiagentg.infrastructure.web.investigar import (
    InvestigacionError,
    investigar,
)

__all__ = ["InvestigacionError", "investigar"]
