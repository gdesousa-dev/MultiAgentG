"""Adaptadores del loop post-PR: git, procesos y tareas (mundo exterior)."""

from multiagentg.infrastructure.postpr.checks import ProcesoChecks
from multiagentg.infrastructure.postpr.git_diff import GitDiff
from multiagentg.infrastructure.postpr.tareas import EscanerTareas

__all__ = ["EscanerTareas", "GitDiff", "ProcesoChecks"]
