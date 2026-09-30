"""Reglas allow/ask/deny por herramienta con wildcards, gana la última."""

from multiagentg.domain.risk.reglas import (
    REGLAS_DEFECTO,
    Regla,
    regla_ganadora,
    veredicto,
)


def test_por_defecto_lectura_si_escritura_pregunta():
    assert veredicto(REGLAS_DEFECTO, "read", "src/a.py") == "allow"
    assert veredicto(REGLAS_DEFECTO, "read", ".env") == "deny"
    assert veredicto(REGLAS_DEFECTO, "edit", "src/a.py") == "ask"


def test_winget_pregunta_y_rm_niega():
    assert veredicto(REGLAS_DEFECTO, "bash", "winget install Git.Git") == "ask"
    assert veredicto(REGLAS_DEFECTO, "bash", "rm -rf /tmp/x") == "deny"
    assert veredicto(REGLAS_DEFECTO, "bash", "git status") == "allow"


def test_gana_la_ultima_coincidente():
    reglas = (
        Regla("bash", "*", "ask"),
        Regla("bash", "git *", "deny"),
        Regla("bash", "git status*", "allow"),
    )
    assert veredicto(reglas, "bash", "git status --porcelain") == "allow"
    assert veredicto(reglas, "bash", "git push") == "deny"


def test_sin_coincidencia_es_ask_y_veredicto_raro_se_ignora():
    assert veredicto((), "bash", "loquesea") == "ask"
    reglas = (Regla("bash", "*", "todo-vale"), Regla("bash", "*", "allow"))
    assert veredicto(reglas, "bash", "x") == "allow"


def test_regla_ganadora_devuelve_la_ultima_que_coincide():
    reglas = (
        Regla("bash", "*", "ask"),
        Regla("bash", "git *", "deny"),
        Regla("bash", "git status*", "allow"),
        Regla("read", "*", "deny"),
    )
    assert regla_ganadora(reglas, "bash", "git status -s") == reglas[2]
    assert regla_ganadora(reglas, "bash", "git push") == reglas[1]
    assert regla_ganadora(reglas, "bash", "ls") == reglas[0]
    assert regla_ganadora(reglas, "edit", "x") is None
    assert regla_ganadora((Regla("bash", "*", "raro"),), "bash", "x") is None
