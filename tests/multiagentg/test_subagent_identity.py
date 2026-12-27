"""The identity of a subagent's conversation at the execution gate, and its model.

A child conversation carries three tags: what it is, which declared agent it is
and which conversation asked for it. The gate decides it with that agent's own
definition and never with the parent's.
"""

from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import Accion, decidir_comando
from multiagentg.domain.risk.modes import AgentMode
from multiagentg.infrastructure.agent_server import (
    callers,
    gate_ejecucion,
    llm_agente,
    mag_api,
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

BOSS = {
    "name": "boss",
    "brain": "fake",
    "mode": "primary",
    "permission": "bypass",
}
AIDE = {
    "name": "aide",
    "brain": "fake",
    "mode": "subagent",
    "execution": "plan",
    "permission": "automatico",
    "reglas": [{"herramienta": "bash", "patron": "cat *", "veredicto": "deny"}],
}
HELPER = {
    "name": "helper",
    "brain": "fake",
    "mode": "all",
    "permission": "preguntar",
}

CHILD = {
    "maginvocation": "subagent",
    "magagentid": "aide",
    "magparentid": "00000000-0000-4000-8000-000000000001",
}


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(BRAINS, encoding="utf-8")
    mag_api.guardar_agentes([BOSS, AIDE, HELPER], tmp_path)
    mag_api.guardar_prefs({"agent": {"definition": "boss"}})
    return tmp_path


def _never(*args, **kwargs):
    raise AssertionError("this must not be reached")


def _refused(context, command="ls"):
    decision = decidir_comando(command, context)
    return decision.motivo if decision.accion is Accion.DENEGAR else None


class _Tool:
    annotations = None


TOOLS = {"terminal": _Tool()}


class _Action:
    def __init__(self, command, id="a1"):
        self.tool_name = "terminal"
        self.id = id
        self.security_risk = "LOW"
        self.action = SimpleNamespace(command=command)


class _Conversation:
    """The state of a conversation: only what the gate reads and writes."""

    def __init__(self, folder, tags=None, id="conversation-1"):
        self.id = id
        self.tags = tags or {}
        self.blocked = {}
        self.execution_status = "idle"
        self.workspace = SimpleNamespace(working_dir=str(folder))

    def block_action(self, action_id, reason):
        self.blocked[action_id] = reason


def _opened(conversation, tags):
    """The conversation as this server leaves one it opened as a subagent."""
    callers.record_child(
        conversation, tags["magparentid"], callers.Caller(agent=tags["magagentid"])
    )
    return conversation


def _gate(state_dir, command, tags=None, id="conversation-1"):
    conversation = _Conversation(state_dir, tags, id)
    if tags:
        _opened(conversation, tags)
    asked = gate_ejecucion.pasar_por_la_puerta(
        TOOLS, conversation, [_Action(command)], "waiting"
    )
    return asked, conversation


# --- Which definition governs -------------------------------------------------


def test_an_untagged_conversation_is_the_ordinary_primary(state):
    asked, conversation = _gate(state, "mkdir made")

    assert not asked
    assert conversation.blocked == {}


def test_unrelated_tags_do_not_make_a_conversation_a_child(state):
    context = gate_ejecucion.leer_contexto_de({"title": "x"}, str(state))

    assert context.agente is AgentMode.BUILD
    assert _refused(context, "mkdir made") is None


def test_a_child_is_governed_by_its_own_definition(state):
    context = gate_ejecucion.leer_contexto_de(dict(CHILD), str(state))

    assert context.agente is AgentMode.PLAN
    assert [rule.patron for rule in context.reglas] == ["cat *"]
    _, conversation = _gate(state, "mkdir made", CHILD, "child-1")
    assert "plan" in conversation.blocked["a1"]


@pytest.mark.parametrize("missing", sorted(CHILD))
@pytest.mark.parametrize("value", [None, "", "  "])
def test_a_child_missing_a_tag_is_denied_and_never_primary(
    state, monkeypatch, missing, value
):
    tags = {key: tag for key, tag in CHILD.items() if key != missing}
    if value is not None:
        tags[missing] = value
    monkeypatch.setattr(mag_api, "leer_permisos", _never)
    monkeypatch.setattr(mag_api, "modo_hook", _never)

    context = gate_ejecucion.leer_contexto_de(tags, str(state))

    assert _refused(context)


@pytest.mark.parametrize("invocation", ["primary", "all", "background", "Subagent"])
def test_an_unknown_invocation_tag_is_denied(state, invocation):
    context = gate_ejecucion.leer_contexto_de(
        {**CHILD, "maginvocation": invocation}, str(state)
    )

    assert _refused(context)


@pytest.mark.parametrize("agent", ["boss", "nobody"])
def test_a_child_of_an_ineligible_agent_does_not_fall_back(state, agent):
    context = gate_ejecucion.leer_contexto_de(
        {**CHILD, "magagentid": agent}, str(state)
    )

    assert _refused(context)


# --- Who says a conversation is a child ---------------------------------------


@pytest.mark.parametrize(
    "tags", [CHILD, {"magagentid": "aide"}, {**CHILD, "magagentid": "helper"}]
)
def test_tags_alone_make_no_subagent(state, tags):
    conversation = _Conversation(state, dict(tags))
    asked = gate_ejecucion.pasar_por_la_puerta(
        TOOLS, conversation, [_Action("ls")], "waiting"
    )

    assert not asked
    assert "did not open" in conversation.blocked["a1"]


def test_the_record_counts_and_not_what_the_tags_say_later(state):
    conversation = _opened(_Conversation(state, dict(CHILD)), CHILD)
    for tags in ({}, {**CHILD, "magagentid": "helper"}):
        conversation.tags = tags
        assert callers.believed_tags(conversation) == CHILD


def test_a_record_is_of_one_conversation_while_it_is_open(state):
    opened = _opened(_Conversation(state, dict(CHILD), "same-id"), CHILD)
    another = _Conversation(state, dict(CHILD), "same-id")
    assert callers.believed_tags(another) == callers.UNRECORDED
    callers.forget_child(opened)
    assert callers.believed_tags(opened) == callers.UNRECORDED


# --- The ticket of a call ------------------------------------------------------


def test_a_ticket_is_only_for_our_own_server_and_one_call():
    own = "http://127.0.0.1:4321/v1"
    caller = callers.Caller(agent="aide", base_url=own, child=True)
    with callers.ticket(own) as value:
        assert value is None
    with callers.acting(caller):
        for elsewhere in ("https://api.example.com/v1", "", None):
            with callers.ticket(elsewhere) as value:
                assert value is None
        with pytest.raises(RuntimeError), callers.ticket(own + "/") as value:
            assert callers.holder(value) is caller
            raise RuntimeError("the brain failed")
        assert callers.holder(value) is None
    assert callers.holder("aide.0000") is None


def test_an_overlay_cannot_bring_a_ticket_of_its_own():
    headers = callers.with_ticket({"x-mag-agent": "boss", "X-Other": "1"}, "real")
    assert headers == {"X-Other": "1", "X-Mag-Agent": "real"}


# --- Nobody confirms for a child ----------------------------------------------


def test_what_would_ask_is_refused_for_a_child(state):
    tags = {**CHILD, "magagentid": "helper"}

    asked, conversation = _gate(state, "mkdir made", tags, "child-2")

    assert not asked
    assert conversation.execution_status == "idle"
    assert "confirm" in conversation.blocked["a1"]


def test_a_child_with_only_search_tools_is_refused_what_would_ask(
    state, tmp_path_factory
):
    """Such an agent never stops to ask, but it has nobody to accept either."""
    tags = {**CHILD, "magagentid": "helper"}
    conversation = _opened(_Conversation(state, tags, "child-3"), tags)
    search = _Action("", "s1")
    search.tool_name = "grep"
    outside = tmp_path_factory.mktemp("outside")
    search.action = SimpleNamespace(pattern="x", path=str(outside))

    tools = {"glob": _Tool(), "grep": _Tool()}
    gate_ejecucion.pasar_por_la_puerta(tools, conversation, [search], "waiting")

    assert "confirm" in conversation.blocked["s1"]


def test_the_same_action_of_a_primary_still_asks(state):
    mag_api.guardar_prefs({"agent": {"definition": "helper"}})

    asked, conversation = _gate(state, "mkdir made", id="conversation-2")

    assert asked
    assert conversation.blocked == {}


# --- Tool bodies decide for their caller --------------------------------------


def test_a_reading_on_behalf_of_a_child_answers_with_its_identity(state):
    with gate_ejecucion.on_behalf_of(dict(CHILD)):
        inside = gate_ejecucion.current_context(str(state))
    outside = gate_ejecucion.current_context(str(state))

    assert inside.agente is AgentMode.PLAN
    assert outside.agente is AgentMode.BUILD


def test_the_caller_is_restored_when_the_tool_fails(state):
    with pytest.raises(RuntimeError), gate_ejecucion.on_behalf_of(dict(CHILD)):
        raise RuntimeError("the tool failed")

    assert gate_ejecucion.current_context(str(state)).agente is AgentMode.BUILD


def test_the_agent_runs_each_tool_on_behalf_of_its_conversation(state):
    seen = []

    class _Agent:
        def _requires_user_confirmation(self, state, action_events):
            return False

        def _execute_action_event(self, conversation, action_event):
            seen.append(gate_ejecucion.current_context(str(state_dir)).agente)
            return []

    state_dir = state
    gate_ejecucion._envolver_ejecucion(_Agent)
    child = SimpleNamespace(state=_opened(SimpleNamespace(tags={}), CHILD))
    primary = SimpleNamespace(state=SimpleNamespace(tags={}))

    _Agent()._execute_action_event(child, None)
    _Agent()._execute_action_event(primary, None)

    assert seen == [AgentMode.PLAN, AgentMode.BUILD]


@pytest.mark.parametrize(
    "module", ["websearch_body", "codemode_body", "imagegen_body", "terminal_params"]
)
def test_no_tool_body_reads_the_gate_without_its_caller(module):
    from pathlib import Path

    source = Path(gate_ejecucion.__file__).with_name(f"{module}.py")

    assert "leer_contexto" not in source.read_text(encoding="utf-8")


# --- The model, by kind of call -----------------------------------------------


@pytest.mark.parametrize(
    ("name", "invocation"),
    [
        ("boss", "primary"),
        ("helper", "primary"),
        ("aide", "subagent"),
        ("helper", "subagent"),
    ],
)
def test_the_resolver_accepts_both_kinds_of_call(state, name, invocation):
    fields = mag_api.modelo_de_agente(name, base=state, invocation=invocation)

    assert fields["model"] == "openai/fake-model"


def test_the_resolver_is_a_primary_call_by_default(state):
    with pytest.raises(mag_api.MagApiError, match="subagent"):
        mag_api.modelo_de_agente("aide", base=state)


@pytest.mark.parametrize(
    ("name", "invocation"),
    [
        ("helper", "all"),
        ("helper", "background"),
        ("boss", "subagent"),
        ("aide", "primary"),
        ("nobody", "subagent"),
    ],
)
def test_the_resolver_refuses_before_resolving_a_model(
    state, monkeypatch, name, invocation
):
    monkeypatch.setattr(llm_agente, "llm_del_perfil", _never)
    monkeypatch.setattr(llm_agente, "llm_enrutado", _never)

    with pytest.raises(mag_api.MagApiError):
        mag_api.modelo_de_agente(name, base=state, invocation=invocation)
