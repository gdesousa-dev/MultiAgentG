"""Ejes plan/build y preguntar/automatico/bypass."""

import pytest

from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import (
    AgentMode,
    PermissionMode,
    politica_de_permiso,
    politica_minima_conversacion,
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


def test_la_politica_de_dominio_lleva_el_nombre_de_la_politica_vendor():
    for modo in PermissionMode:
        assert type(politica_de_permiso(modo)).__name__ == politica_vendor(modo)


def test_preguntar_pregunta_todo_bypass_nada_automatico_lo_riesgoso():
    preguntar = politica_de_permiso(PermissionMode.PREGUNTAR)
    bypass = politica_de_permiso(PermissionMode.BYPASS)
    automatico = politica_de_permiso(PermissionMode.AUTOMATICO)
    for riesgo in SecurityRisk:
        assert preguntar.should_confirm(riesgo) is True
        assert bypass.should_confirm(riesgo) is False
    assert automatico.should_confirm(SecurityRisk.LOW) is False
    assert automatico.should_confirm(SecurityRisk.UNKNOWN) is False
    assert automatico.should_confirm(SecurityRisk.HIGH) is True


def test_solo_preguntar_fija_una_politica_minima_para_la_conversacion():
    assert politica_minima_conversacion(PermissionMode.PREGUNTAR) == "AlwaysConfirm"
    assert politica_minima_conversacion(PermissionMode.AUTOMATICO) is None
    assert politica_minima_conversacion(PermissionMode.BYPASS) is None
