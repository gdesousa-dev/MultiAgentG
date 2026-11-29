"""The gate over the agent's patch: every path is an `edit`, one deny denies all (B-28).

The tool itself —registered, resolved and executed over real files— is
`test_vendor_patch.py`'s subject, because it needs the vendored server. What is
here does not: the permission of a patch is decided in
`application.command_gate` over the paths `gate_ejecucion._recursos_de` reads
from the patch text, and that decision is exactly what the audit row demands.
So, with doubles of the vendor's action object, the criteria of B-28:

1. every file a patch names is seen by the gate as its own `edit` —the four
   headers, including the destination of a `Move to`—;
2. one denied file denies the WHOLE patch, whatever the mode (ADR 0051);
3. a protected file cannot be deleted by a patch any more than written;
4. the patch is only dispensed when every one of its files is.
"""

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    decidir_accion,
    rutas_editadas,
)

HOGAR = "/home/yo"
TOKEN = HOGAR + "/.multiagentg/.env"

HERRAMIENTAS = {"apply_patch": object()}


class _Accion:
    """An action double of the vendor's, with what the gate reads and no more."""

    def __init__(self, tool_name="apply_patch", id="a1", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = "UNKNOWN"
        self.action = type("Accion", (), campos)()


def _parche(*lineas):
    return "*** Begin Patch\n" + "\n".join(lineas) + "\n*** End Patch"


def _contexto(permiso="preguntar", reglas=(), rutas_protegidas=()):
    return ContextoDePuerta(
        agente=AgentMode("build"),
        permiso=PermissionMode(permiso),
        reglas=tuple(reglas),
        rutas_protegidas=tuple(rutas_protegidas),
    )


# 1. Las cuatro operaciones, cada una con su ruta ----------------------------


def test_las_cuatro_operaciones_de_un_parche_llegan_a_la_puerta_como_edit():
    accion = _Accion(
        patch=_parche(
            "*** Update File: src/a.py",
            "@@",
            "-x",
            "+y",
            "*** Add File: src/b.py",
            "+nuevo",
            "*** Delete File: src/c.py",
            "*** Update File: src/d.py",
            "*** Move to: src/e.py",
        )
    )
    assert rutas_editadas(accion) == (
        "src/a.py",
        "src/b.py",
        "src/c.py",
        "src/d.py",
        "src/e.py",
    )


def test_un_parche_sin_cabeceras_no_nombra_ninguna_ruta():
    accion = _Accion(patch="una línea cualquiera, sin marcadores")
    assert rutas_editadas(accion) == ()


# 2. Una ruta denegada deniega el parche entero ------------------------------


@pytest.mark.parametrize(
    "linea", ["*** Add File: prod/n.toml", "*** Delete File: prod/c.toml"]
)
@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_una_regla_edit_deny_sobre_una_ruta_niega_el_parche(linea, permiso):
    reglas = (Regla("edit", "prod/*", "deny"),)
    accion = _Accion(
        patch=_parche("*** Update File: src/a.py", "@@", "-x", "+y", linea)
    )
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.DENEGAR
    assert "prod/" in decision.motivo


def test_la_ruta_de_destino_de_un_move_tambien_se_niega():
    # El destino de un movimiento es una escritura: una regla que lo niega
    # deniega el parche, aunque el fichero de origen sea inofensivo.
    regla = (Regla("edit", "prod/*", "deny"),)
    accion = _Accion(patch=_parche("*** Move to: prod/movido.toml"))
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto("bypass", reglas=regla))
    assert decision.accion is Accion.DENEGAR
    assert "prod/movido.toml" in decision.motivo


# 3. Un protegido no se borra con un parche -----------------------------------


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
@pytest.mark.parametrize(
    "linea",
    ["*** Delete File: " + TOKEN, "*** Update File: " + TOKEN, "*** Move to: " + TOKEN],
)
def test_un_parche_no_toca_una_ruta_protegida_en_ningun_modo(linea, permiso):
    accion = _Accion(patch=_parche(linea))
    decision = decidir_accion(
        HERRAMIENTAS, accion, _contexto(permiso, rutas_protegidas=(TOKEN,))
    )
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


# 4. Solo se dispensa si se dispensan todas ------------------------------------


def test_un_parche_solo_se_dispensa_si_se_dispensan_todos_sus_ficheros():
    reglas = (Regla("edit", "src/*", "allow"),)
    dentro = _Accion(patch=_parche("*** Update File: src/a.py", "+x"))
    fuera = _Accion(
        patch=_parche(
            "*** Update File: src/a.py",
            "+x",
            "*** Add File: otro/b.py",
            "+y",
        )
    )
    assert (
        decidir_accion(HERRAMIENTAS, dentro, _contexto(reglas=reglas)).accion
        is Accion.PERMITIR
    )
    assert (
        decidir_accion(HERRAMIENTAS, fuera, _contexto(reglas=reglas)).accion
        is Accion.CONFIRMAR
    )


@pytest.mark.parametrize("permiso", ["preguntar", "automatico"])
def test_un_parche_se_confirma_como_la_escritura_que_es(permiso):
    # No es de solo lectura: escribe, y hasta que una regla lo dispense se
    # confirma como cualquier otra escritura.
    accion = _Accion(patch=_parche("*** Delete File: src/c.py"))
    assert decidir_accion(HERRAMIENTAS, accion, _contexto(permiso)).accion is (
        Accion.CONFIRMAR
    )


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_en_plan_no_se_puede_aplicar_un_parche(permiso):
    accion = _Accion(patch=_parche("*** Delete File: src/c.py"))
    plan = ContextoDePuerta(agente=AgentMode("plan"), permiso=PermissionMode(permiso))
    assert decidir_accion(HERRAMIENTAS, accion, plan).accion is Accion.DENEGAR
