"""`bypass` no deja pasar un programa que ninguna regla deny puede ver (P-042).

Una regla `bash rm * deny` niega `rm -rf x`, pero no `$c -rf x` (qué es `$c` solo
se sabe al ejecutar). En `bypass`, nada pregunta: la regla deny quedaba hueca. Si
hay alguna regla bash deny, un programa que el análisis no puede leer pide
confirmar aunque el modo no pregunte nada. Sin reglas deny no hay nada que
esquivar y `bypass` sigue sin preguntar.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
)
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla

DINAMICOS = ["$c -rf x", "$(cual rm) -rf x", "/bin/r? -rf x", "echo ok; $c x"]
SIN_DENY = (Regla("bash", "*", "ask"), Regla("read", "*", "allow"))


def _decision(comando, permiso=PermissionMode.BYPASS, reglas=REGLAS_DEFECTO):
    return decidir_comando(comando, ContextoDePuerta(permiso=permiso, reglas=reglas))


@pytest.mark.parametrize("comando", DINAMICOS)
def test_bypass_con_regla_deny_confirma_el_programa_dinamico(comando):
    decision = _decision(comando)
    assert decision.accion is Accion.CONFIRMAR
    assert "deny" in decision.motivo


@pytest.mark.parametrize("comando", DINAMICOS)
def test_bypass_sin_reglas_deny_de_bash_no_pregunta(comando):
    assert _decision(comando, reglas=SIN_DENY).accion is Accion.PERMITIR


@pytest.mark.parametrize("comando", DINAMICOS)
def test_una_regla_deny_de_otra_herramienta_no_cuenta(comando):
    reglas = (*SIN_DENY, Regla("read", "*.env", "deny"))
    assert _decision(comando, reglas=reglas).accion is Accion.PERMITIR


def test_bypass_sigue_sin_preguntar_lo_que_se_lee_entero():
    assert _decision("touch fichero.txt").accion is Accion.PERMITIR
    assert _decision("ls").accion is Accion.PERMITIR


@pytest.mark.parametrize("comando", DINAMICOS)
def test_los_otros_modos_siguen_confirmando(comando):
    for permiso in (PermissionMode.PREGUNTAR, PermissionMode.AUTOMATICO):
        assert _decision(comando, permiso=permiso).accion is Accion.CONFIRMAR


def test_lo_denegado_se_sigue_denegando_en_bypass():
    assert _decision("rm -rf x").accion is Accion.DENEGAR
