"""A subagent never does more than whoever launched it (spec 026, ADR-0087).

Its own definition and those of everyone up the chain decide each of its actions,
and the strictest verdict wins: deny, then ask, then allow.
"""

from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import Accion, decidir_comando
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.policy import AlwaysConfirm, NeverConfirm
from multiagentg.infrastructure.agent_server import (
    callers,
    gate_ejecucion,
    mag_api,
    subagentes,
)

BRAINS = """\
default_profile = "fake"

[[profiles]]
name = "fake"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "fake-model"
api_key_env = ""
"""


def rule(verdict, pattern="mkdir *", tool="bash"):
    return {"herramienta": tool, "patron": pattern, "veredicto": verdict}


def agent(name, mode, **fields):
    return {
        "name": name,
        "brain": "fake",
        "mode": mode,
        "permission": "bypass",
        **fields,
    }


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(BRAINS, encoding="utf-8")
    return tmp_path


def declare(state, boss=None, aide=None, helper=None):
    mag_api.guardar_agentes(
        [
            agent("boss", "primary", **(boss or {})),
            agent("aide", "subagent", **(aide or {})),
            agent("helper", "subagent", **(helper or {})),
        ],
        state,
    )
    mag_api.guardar_prefs({"agent": {"definition": "boss"}})


def conversation(folder, id, policy=None):
    return SimpleNamespace(
        state=SimpleNamespace(
            id=id,
            tags={},
            confirmation_policy=policy or NeverConfirm(),
            workspace=SimpleNamespace(working_dir=str(folder)),
        )
    )


def launched(folder, agent_id, parent, id="child"):
    """A child as this server leaves one it has just opened for `parent`."""
    child = conversation(folder, id)
    with subagentes.invocation_context(str(folder), subagentes.DIRECT):
        subagentes._record_opened(child, agent_id, parent)
    return child


def decided(folder, child, command="mkdir made"):
    tags = callers.believed_tags(child.state)
    context = gate_ejecucion.leer_contexto_de(tags, str(folder))
    return decidir_comando(command, context, str(folder)).accion


def child_of_boss(folder, agent_id="aide", policy=None):
    return launched(folder, agent_id, conversation(folder, "root", policy))


@pytest.mark.parametrize(
    ("parent", "child", "verdict"),
    [
        ("deny", "allow", Accion.DENEGAR),
        ("deny", "ask", Accion.DENEGAR),
        ("ask", "allow", Accion.CONFIRMAR),
        ("ask", "deny", Accion.DENEGAR),
        ("allow", "deny", Accion.DENEGAR),
        ("allow", "ask", Accion.CONFIRMAR),
        ("allow", "allow", Accion.PERMITIR),
    ],
)
def test_the_strictest_rule_of_parent_and_child_wins(state, parent, child, verdict):
    # `preguntar` is what makes an `ask` rule ask; `allow` dispenses it.
    declare(
        state,
        boss={"permission": "preguntar", "reglas": [rule(parent)]},
        aide={"permission": "preguntar", "reglas": [rule(child)]},
    )

    assert decided(state, child_of_boss(state)) is verdict


@pytest.mark.parametrize(
    ("parent", "child", "verdict"),
    [
        ({"execution": "plan"}, {}, Accion.DENEGAR),
        ({}, {"execution": "plan"}, Accion.DENEGAR),
        ({"permission": "preguntar"}, {}, Accion.CONFIRMAR),
        ({}, {"permission": "preguntar"}, Accion.CONFIRMAR),
        ({}, {}, Accion.PERMITIR),
    ],
)
def test_the_strictest_mode_of_parent_and_child_wins(state, parent, child, verdict):
    declare(state, boss=parent, aide=child)

    assert decided(state, child_of_boss(state)) is verdict


def test_the_policy_of_the_parents_conversation_binds_the_child(state):
    declare(state)

    child = child_of_boss(state, policy=AlwaysConfirm())

    assert decided(state, child) is Accion.CONFIRMAR


@pytest.mark.parametrize(
    ("parent", "child", "cap"), [(2, None, 2), (2, 5, 2), (5, 2, 2), (None, 3, 3)]
)
def test_the_lowest_step_cap_binds_the_child(state, parent, child, cap):
    declare(
        state,
        boss={} if parent is None else {"steps": parent},
        aide={} if child is None else {"steps": child},
    )

    tags = callers.believed_tags(child_of_boss(state).state)

    assert gate_ejecucion.leer_contexto_de(tags, str(state)).steps_maximo == cap


def test_tags_without_a_record_of_who_launched_answer_to_the_primary(state):
    declare(state, boss={"reglas": [rule("deny")]})
    tags = callers.tags_of_child("aide", "root")

    context = gate_ejecucion.leer_contexto_de(tags, str(state))

    assert decidir_comando("mkdir made", context).accion is Accion.DENEGAR


def test_a_restriction_the_parent_gets_later_reaches_the_child(state):
    declare(state)
    child = child_of_boss(state)
    assert decided(state, child) is Accion.PERMITIR

    declare(state, boss={"reglas": [rule("deny")]})

    assert decided(state, child) is Accion.DENEGAR


def test_a_child_of_a_parent_that_runs_nothing_runs_nothing(state):
    declare(state)
    child = child_of_boss(state)

    declare(state, boss={"disabled": True})

    assert decided(state, child, "ls") is Accion.DENEGAR


@pytest.mark.parametrize(
    "where",
    ["root", "middle", "own"],
)
def test_every_link_of_the_chain_binds_a_grandchild(state, where):
    # The product starts no grandchild today: the gate holds for the chain anyway.
    deny = {"reglas": [rule("deny")]}
    declare(
        state,
        boss=deny if where == "root" else None,
        aide=deny if where == "middle" else None,
        helper=deny if where == "own" else None,
    )

    grandchild = launched(state, "helper", child_of_boss(state), id="grandchild")

    assert decided(state, grandchild) is Accion.DENEGAR
    context = gate_ejecucion.leer_contexto_de(
        callers.believed_tags(grandchild.state), str(state)
    )
    assert context.agente is AgentMode.BUILD
    assert context.permiso is PermissionMode.BYPASS


def test_a_grandchild_that_nobody_restricts_is_not_stopped(state):
    declare(state)

    grandchild = launched(state, "helper", child_of_boss(state), id="grandchild")

    assert decided(state, grandchild) is Accion.PERMITIR


@pytest.mark.parametrize(
    ("boss", "aide", "tools"),
    [
        ([], ["terminal", "file_editor"], ("terminal", "file_editor")),
        (["terminal"], ["terminal", "file_editor"], ("terminal",)),
        (["terminal", "grep"], ["file_editor"], ()),
        (["file_editor", "subagent"], [], ("file_editor",)),
    ],
)
def test_the_tools_of_a_child_are_within_those_its_parent_declares(
    state, boss, aide, tools
):
    declare(state, boss={"tools": boss}, aide={"tools": aide})
    parent = conversation(state, "root")

    with subagentes.context_of(parent):
        defn = subagentes.subagent_definition("aide", str(state))
        assert subagentes.tools_within(defn, str(state)) == tools


@pytest.mark.parametrize(
    ("given", "only", "tools"),
    [
        ([], None, ()),
        (["terminal"], None, ("terminal", "grep", "webfetch")),
        (["file_editor"], None, ("file_editor", "grep")),
        (["terminal", "file_editor"], "file_", ("file_editor", "grep")),
    ],
)
def test_a_child_is_built_within_the_tools_its_parents_conversation_was_given(
    state, given, only, tools
):
    declare(state, aide={"tools": ["terminal", "file_editor", "grep", "webfetch"]})
    parent = conversation(state, "root")
    parent.agent = SimpleNamespace(
        tools=[SimpleNamespace(name=name) for name in given], filter_tools_regex=only
    )

    with subagentes.context_of(parent):
        defn = subagentes.subagent_definition("aide", str(state))
        assert subagentes.tools_within(defn, str(state)) == tools


@pytest.mark.parametrize("what", ["removed", "unrecorded"])
def test_a_child_that_lost_its_parent_runs_nothing(state, what):
    declare(state)
    child = child_of_boss(state)

    if what == "removed":
        mag_api.guardar_agentes([agent("aide", "subagent")], state)
    else:
        # What a server that restarted reads: the stored tags, and no record.
        stored = callers.tags_of_child("aide", "root")
        child = conversation(state, "child")
        child.state.tags = stored

    assert decided(state, child, "ls") is Accion.DENEGAR
