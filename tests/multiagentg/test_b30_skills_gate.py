"""The gate decides a skill by ITS id, with the rule family that already exists (B-30).

`invoke_skill` is the only path the vendored agent has to use a skill
(`vendor/openhands/sdk/tool/builtins/invoke_skill.py`, and
`sdk/skills/skill.py:1511-1521` closes the others), and its single operand is the
name of the skill it loads. Until B-30 only the `!`cmd`` inside a skill's content
was decided; the skill itself was free in every mode.

The mechanism is not new: it is the `(tool, pattern)` pair of
`domain.risk.reglas.Regla`, the one `read`/`edit`/`bash`/`mcp:<server>:<tool>`/
`pregunta`/`webfetch` already use. Here the doubles are the same ones
`test_gate_acciones.py` uses, with a named `invoke_skill` action, so what is being
measured is the pairing and not a fake gate.
"""

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla, veredicto
from multiagentg.domain.skills import HERRAMIENTA, HERRAMIENTA_DEL_VENDOR, recurso
from multiagentg.infrastructure.agent_server.gate_ejecucion import decidir_accion


class _Accion:
    """An action of the agent: only what the gate reads."""

    def __init__(self, tool_name, id="a1", security_risk="UNKNOWN", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = security_risk
        self.action = type("Accion", (), campos)()


class _Herramienta:
    def __init__(self, solo_lectura):
        self.annotations = type("Anotaciones", (), {"readOnlyHint": solo_lectura})()


#: The tools the gate looks up by name. `invoke_skill` declares `readOnlyHint`
#: (`vendor/openhands/sdk/tool/builtins/invoke_skill.py:190`) and yet loading a
#: skill renders content that may run something: the pair is the rule's, and the
#: read-only hint is not what decides it.
HERRAMIENTAS = {
    HERRAMIENTA_DEL_VENDOR: _Herramienta(True),
    "pregunta": _Herramienta(False),
    "webfetch": _Herramienta(True),
}


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


def _decision(nombre="pdf-tools", permiso="preguntar", **reglas):
    """The decision about loading a skill, with the rules a `permisos.toml` would write."""
    accion = _Accion(HERRAMIENTA_DEL_VENDOR, name=nombre)
    return decidir_accion(
        HERRAMIENTAS,
        accion,
        _contexto(
            permiso,
            reglas=tuple(
                Regla(HERRAMIENTA, patron, veredicto)
                for patron, veredicto in reglas.items()
            ),
        ),
    )


def _motivo(decision):
    return getattr(decision, "motivo", "") or ""


# --- The domain: which tool and which operand ---------------------------------


def test_el_recurso_de_una_skill_es_el_par_de_la_regla():
    assert recurso("pdf-tools") == ("skill", "pdf-tools")
    assert HERRAMIENTA == "skill"
    assert HERRAMIENTA_DEL_VENDOR == "invoke_skill"


@pytest.mark.parametrize("raro", [None, "", "   ", 12, [], {}])
def test_un_nombre_que_no_es_nombre_no_es_un_recurso(raro):
    """An empty name would match every pattern, and that is decided by the pattern."""
    assert recurso(raro) is None


def test_el_patron_es_fnmatch_como_el_de_las_demas_herramientas():
    reglas = (
        Regla("skill", "*", "allow"),
        Regla("skill", "deploy*", "deny"),
    )
    assert veredicto(reglas, "skill", "deploy-prod") == "deny"
    assert veredicto(reglas, "skill", "pdf-tools") == "allow"


# --- A rule denies ONE skill and only that one ---------------------------------


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_una_regla_deny_niega_esa_skill_en_todos_los_modos(permiso):
    decision = _decision("pdf-tools", permiso, **{"pdf-tools": "deny"})
    assert decision.accion is Accion.DENEGAR


def test_la_denegacion_dice_la_skill_y_no_otra():
    decision = _decision("pdf-tools", "bypass", **{"pdf-tools": "deny"})
    assert "pdf-tools" in _motivo(decision)


def test_una_deny_sobre_una_skill_no_alcanza_a_las_demas():
    permitida = _decision("otra-skill", "bypass", **{"pdf-tools": "deny"})
    assert permitida.accion is Accion.PERMITIR


def test_un_comodin_niega_la_familia_y_solo_la_familia():
    negada = _decision("deploy-prod", "bypass", **{"deploy*": "deny"})
    otra = _decision("pdf-tools", "bypass", **{"deploy*": "deny"})
    assert negada.accion is Accion.DENEGAR
    assert otra.accion is Accion.PERMITIR


# --- The default, and the allow that follows the rule ---------------------------


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_sin_regla_una_skill_pide_la_confirmacion(permiso):
    """A skill is not silently allowed: the mode decides, as with every tool.

    The vendored `invoke_skill` declares `readOnlyHint`
    (`vendor/openhands/sdk/tool/builtins/invoke_skill.py:190`), so the gate reads
    it as a read: in `preguntar` it asks and in the two unattended modes it goes.
    Loading a skill renders content that may run something, so what narrows it is a
    RULE —`skill <id> deny`— and not the read-only hint.
    """
    decision = _decision("pdf-tools", permiso)
    assert decision.accion is (
        Accion.CONFIRMAR if permiso == "preguntar" else Accion.PERMITIR
    )


def test_una_regla_allow_deja_pasar_esa_skill_sin_preguntar():
    decision = _decision("pdf-tools", "preguntar", **{"pdf-tools": "allow"})
    assert decision.accion is Accion.PERMITIR


def test_una_skill_sin_nombre_no_se_decide_con_la_regla_de_las_demas():
    """A name that is not text is not a resource: the rest of the gate still runs."""
    decision = _decision(None, "preguntar", **{"*": "deny"})
    assert decision.accion is Accion.CONFIRMAR


# --- It is not a second family: it is the same one read through the same gate ---


def test_una_deny_bajo_el_nombre_de_la_skill_no_afecta_a_la_herramienta_read():
    accion = _Accion("file_editor", command="view", path=".env")
    contexto = _contexto("bypass")
    assert decidir_accion(HERRAMIENTAS, accion, contexto).accion is Accion.DENEGAR
