"""The web tool is one more tool of the agent, governed by the same gate (P-117).

`webfetch` is ours, not from an MCP server, so its identity for a rule of
`permisos.toml` is its own name paired with the URL —the same `(tool, input)`
mechanism the `read`/`edit` paths and the MCP identity (`mcp:<server>:<tool>`,
P-042) already use. There is no second permission mechanism here: what changes is
which name the rule is written with.

What is checked: that the rule can deny it in every mode, that it can dispense
the confirmation of `preguntar`, that it does not match another tool, and that
without a rule it behaves as the read-only tool it declares itself to be.
"""

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    _recurso_de_web,
    decidir_accion,
)
from multiagentg.infrastructure.web.fetch import TOOL_NAME

MODES = ("preguntar", "automatico", "bypass")
URL = "https://documentacion.example/guia"


class _Accion:
    def __init__(self, tool_name, id="a1", security_risk="UNKNOWN", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = security_risk
        self.action = type("Accion", (), campos)()


class _Herramienta:
    def __init__(self, solo_lectura):
        self.annotations = type("Anotaciones", (), {"readOnlyHint": solo_lectura})()


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


def _lista(url=URL, tool_name=TOOL_NAME):
    """The agent that has the web tool, and the action that calls it."""
    return {tool_name: _Herramienta(True)}, _Accion(tool_name, url=url)


# The identity a rule names it with


def test_the_resource_of_the_web_tool_is_its_name_and_the_url():
    _, accion = _lista()
    assert _recurso_de_web(accion) == (TOOL_NAME, URL)


def test_another_tool_does_not_consume_the_rule_of_the_web():
    _, accion = _lista(tool_name="otra")
    assert _recurso_de_web(accion) is None


def test_an_action_without_a_url_brings_no_resource():
    _, accion = _lista()
    accion.action = type("Accion", (), {})()
    assert _recurso_de_web(accion) is None


# The rules of `permisos.toml` name it


@pytest.mark.parametrize("permiso", MODES)
def test_a_deny_rule_denies_it_in_every_mode(permiso):
    herramientas, accion = _lista()
    reglas = (Regla(TOOL_NAME, "*", "deny"),)
    decision = decidir_accion(herramientas, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.DENEGAR
    assert TOOL_NAME in decision.motivo


def test_a_deny_rule_of_another_tool_does_not_deny_it():
    herramientas, accion = _lista()
    reglas = (Regla("mcp:uno:alpha", "*", "deny"), Regla("read", "*", "deny"))
    decision = decidir_accion(
        herramientas, accion, _contexto("automatico", reglas=reglas)
    )
    assert decision.accion is Accion.PERMITIR


@pytest.mark.parametrize("permiso", MODES)
def test_an_allow_rule_dispenses_the_confirmation(permiso):
    herramientas, accion = _lista()
    reglas = (Regla(TOOL_NAME, "*", "allow"),)
    decision = decidir_accion(herramientas, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.PERMITIR
    if permiso == "preguntar":
        # With the other modes there was nothing to dispense: the reason is the mode's.
        assert f"{TOOL_NAME} *" in decision.motivo


def test_the_pattern_looks_at_the_url_not_at_the_name_of_the_tool():
    herramientas, accion = _lista(url="https://otro.example/")
    reglas = (Regla(TOOL_NAME, "*documentacion.example*", "allow"),)
    denied = decidir_accion(herramientas, accion, _contexto("preguntar", reglas=reglas))
    assert denied.accion is Accion.CONFIRMAR


def test_the_last_rule_that_matches_wins():
    herramientas, accion = _lista()
    reglas = (
        Regla(TOOL_NAME, "*", "allow"),
        Regla(TOOL_NAME, "*example*", "deny"),
    )
    decision = decidir_accion(herramientas, accion, _contexto("bypass", reglas=reglas))
    assert decision.accion is Accion.DENEGAR


# Without a rule: what a read-only tool does


def test_without_a_rule_preguntar_confirms_it():
    herramientas, accion = _lista()
    decision = decidir_accion(herramientas, accion, _contexto("preguntar"))
    assert decision.accion is Accion.CONFIRMAR


@pytest.mark.parametrize("permiso", ["automatico", "bypass"])
def test_without_a_rule_the_modes_that_do_not_ask_let_it_pass(permiso):
    # It declares itself read-only, so it is not a write in any mode.
    herramientas, accion = _lista()
    decision = decidir_accion(herramientas, accion, _contexto(permiso))
    assert decision.accion is Accion.PERMITIR
    assert "riesgo" in decision.motivo


def test_the_pre_tool_hook_reaches_it_like_any_tool():
    herramientas, accion = _lista()
    denied = decidir_accion(herramientas, accion, _contexto("bypass", pre_tool="deny"))
    asked = decidir_accion(herramientas, accion, _contexto("bypass", pre_tool="ask"))
    assert denied.accion is Accion.DENEGAR
    assert asked.accion is Accion.CONFIRMAR


def test_in_plan_mode_it_is_left_because_it_is_a_read():
    herramientas, accion = _lista()
    decision = decidir_accion(herramientas, accion, _contexto("bypass", agente="plan"))
    assert decision.accion is Accion.PERMITIR


def test_reading_a_page_changes_nothing_not_even_with_a_declared_risk():
    # It declares `readOnlyHint`, and the gate takes that as a read: a risk the
    # model invents does not turn a read into a write.
    herramientas, accion = _lista()
    accion.security_risk = "HIGH"
    decision = decidir_accion(herramientas, accion, _contexto("automatico"))
    assert decision.accion is Accion.PERMITIR
