"""A subagent never does more than whoever launched it (spec 026, ADR-0087).

Its own definition and those of everyone up the chain decide each of its actions,
and the strictest verdict wins: deny, then ask, then allow.
"""

import secrets
import sys
import threading
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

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


ASKS = {"permission": "preguntar"}


class Terminal(BaseModel):
    """The fields of the terminal action, as the vendor declares them."""

    command: str
    is_input: bool = False
    timeout: float | None = None
    reset: bool = False


class Other(BaseModel):
    data: dict[str, str] = {}


def asking_child(folder):
    """A child of `boss` on a server a user can reach, and its conversation."""
    child = conversation(folder, "child")
    child.cancel_token = None
    child.state.blocked_actions = {}
    child.state.block_action = child.state.blocked_actions.__setitem__
    child.state.pop_blocked_action = lambda id: child.state.blocked_actions.pop(
        id, None
    )
    with subagentes.invocation_context(str(folder), (1, "token")):
        subagentes._record_opened(child, "aide", conversation(folder, "root"))
    return child


def wanted(id, action, tool="terminal"):
    return SimpleNamespace(id=id, tool_name=tool, action=action, security_risk="LOW")


def answered(monkeypatch, meanwhile=lambda: None):
    """Answer yes to every question, after `meanwhile`; the texts that were asked."""
    asked = []

    def verdict(key):
        asked.extend(
            entry["operacion"]
            for entry in gate_ejecucion.CONFIRMACIONES.pendientes()
            if entry["id"] == key
        )
        meanwhile()
        return True

    monkeypatch.setattr(gate_ejecucion.CONFIRMACIONES, "veredicto", verdict)
    return asked


def gate(child, *actions):
    gate_ejecucion.pasar_por_la_puerta(
        {"terminal": None, "file_editor": None}, child.state, list(actions), "wait"
    )
    return child.state.blocked_actions


def test_the_question_shows_all_that_the_approval_would_cover(state, monkeypatch):
    declare(state, boss=ASKS)
    asked = answered(monkeypatch)
    child = asking_child(state)
    secret = "sk-" + "a1B2" * 6
    command = (
        f"mkdir {'long' * 400} API_KEY={secret} token=/srv/data "
        "https://user:evil.example@host/pkg;rm -rf tail"
    )
    action = Terminal(command=command, is_input=True, timeout=5, reset=True)

    assert gate(child, wanted("a", action)) == {}

    [text] = asked
    # Nothing that would run is hidden or cut, whatever it looks like.
    for part in (command, '"is_input": true', '"reset": true', '"timeout": 5'):
        assert part in text


def test_the_question_shows_every_field_of_any_tool(state, monkeypatch):
    declare(state, boss=ASKS)
    asked = answered(monkeypatch)
    action = Other(data={"api_key": "hunter2hunter2", "path": "kept"})

    gate(asking_child(state), wanted("a", action, "remote_thing"))

    [text] = asked
    assert "kept" in text
    assert "hunter2hunter2" in text


def test_what_is_denied_while_the_user_answers_does_not_run(state, monkeypatch):
    declare(state, boss=ASKS)
    child = asking_child(state)

    def forbid():
        denied = [rule("deny"), rule("deny", "touch *")]
        declare(state, boss={**ASKS, "reglas": denied})

    answered(monkeypatch, forbid)

    blocked = gate(
        child,
        wanted("first", Terminal(command="touch made")),
        wanted("second", Terminal(command="mkdir made")),
    )

    assert set(blocked) == {"first", "second"}


@pytest.mark.parametrize(("second", "blocked"), [(True, set()), (False, {"first"})])
def test_what_needs_confirmation_after_the_wait_is_asked_too(
    state, monkeypatch, second, blocked
):
    declare(state, boss={**ASKS, "reglas": [rule("allow", "touch *")]})
    child = asking_child(state)
    asked = []
    answers = [True, second]

    def verdict(key):
        asked.extend(
            entry["operacion"]
            for entry in gate_ejecucion.CONFIRMACIONES.pendientes()
            if entry["id"] == key
        )
        # What was allowed when the batch was decided now has to be confirmed.
        declare(state, boss=ASKS)
        return answers[len(asked) - 1]

    monkeypatch.setattr(gate_ejecucion.CONFIRMACIONES, "veredicto", verdict)

    got = gate(
        child,
        wanted("first", Terminal(command="touch made")),
        wanted("second", Terminal(command="mkdir made")),
    )

    assert [("mkdir" in text, "touch" in text) for text in asked] == [
        (True, False),
        (False, True),
    ]
    assert set(got) == blocked


def test_a_gate_that_ends_without_a_verdict_leaves_nothing_to_run(state, monkeypatch):
    # The actions are already in the child's state: what is not refused there is
    # run by its next run without passing through the gate.
    declare(state, boss=ASKS)
    child = asking_child(state)

    def fail(key):
        raise RuntimeError("the gate broke")

    monkeypatch.setattr(gate_ejecucion.CONFIRMACIONES, "veredicto", fail)

    with pytest.raises(RuntimeError):
        gate(
            child,
            wanted("first", Terminal(command="touch made")),
            wanted("second", Terminal(command="mkdir made")),
        )

    assert set(child.state.blocked_actions) == {"first", "second"}


def test_the_question_hides_no_character(state, monkeypatch):
    # A character that is not seen, or that reorders the line, would have the
    # user approve something else than what they read.
    declare(state, boss=ASKS)
    asked = answered(monkeypatch)
    command = "mkdir a\u202ecod.exe\u200b\u2028b"

    gate(asking_child(state), wanted("a", Terminal(command=command)))

    [text] = asked
    assert text.isprintable()
    assert "mkdir a\\u202ecod.exe\\u200b\\u2028b" in text


def test_the_tray_holds_under_the_threads_that_use_it():
    # Every waiting subagent polls it from its own thread while the routes answer.
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    tray = gate_ejecucion.Confirmaciones(caducidad_s=0.001, maximo=64)
    failed = []

    def use():
        try:
            for _ in range(1500):
                key = tray.pedir("x", secrets.token_hex(8))
                tray.veredicto(key)
                tray.pendientes()
                tray.rechazar(key)
        except (KeyError, RuntimeError) as error:
            failed.append(error)

    threads = [threading.Thread(target=use) for _ in range(8)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(before)

    assert failed == []


def test_a_childs_batch_follows_the_directory_of_the_terminal(state, monkeypatch):
    project = state / "project"
    project.mkdir()
    automatic = {"permission": "automatico"}
    declare(state, boss=automatic, aide=automatic)
    child = asking_child(project)
    asked = answered(monkeypatch)

    gate(
        child,
        wanted("1", SimpleNamespace(command="cd ..")),
        wanted("2", SimpleNamespace(command="echo x > made.txt")),
    )

    assert len(asked) == 1 and "made.txt" in asked[0]


def test_a_hooks_refusal_survives_the_gate_of_a_subagent(state, monkeypatch):
    declare(state, boss=ASKS)
    answered(monkeypatch)
    child = asking_child(state)
    child.state.block_action("a", "the hook said no")

    got = gate(child, wanted("a", Terminal(command="touch made")))

    assert got == {"a": "the hook said no"}
