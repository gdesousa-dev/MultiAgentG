"""Ejes plan/build y preguntar/automatico/bypass."""

import pytest

from multiagentg.domain.risk.modes import (
    AgentMode,
    PermissionMode,
    politica_vendor,
    puede_ejecutar,
)


def test_plan_no_ejecuta_y_build_si():
    assert puede_ejecutar(AgentMode.PLAN) is False
    assert puede_ejecutar(AgentMode.BUILD) is True


def test_cada_permiso_tiene_politica_vendor():
    assert politica_vendor(PermissionMode.PREGUNTAR) == "AlwaysConfirm"
    assert politica_vendor(PermissionMode.AUTOMATICO) == "ConfirmRisky"
    assert politica_vendor(PermissionMode.BYPASS) == "NeverConfirm"


def test_modos_invalidos_no_existen():
    with pytest.raises(ValueError):
        AgentMode("turbo")
    with pytest.raises(ValueError):
        PermissionMode("todo-vale")
