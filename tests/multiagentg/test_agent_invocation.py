"""The two axes of a declared agent: where it may be invoked and how it executes.

`mode` is the invocation axis (`primary`, `subagent` or `all`) and `execution`
is the plan/build axis the execution gate decides with. A legacy
`mode = "plan"` or `mode = "build"` stays readable as a primary agent with that
execution.
"""

import asyncio
import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from multiagentg.application.command_gate import Accion, decidir_comando
from multiagentg.domain.agent_def import (
    AgentDefinitionError,
    AgentInvocation,
    definicion,
    fusionar,
)
from multiagentg.domain.risk.modes import AgentMode
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    headless,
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

BASE = {"name": "writer", "brain": "fake", "permission": "automatico"}


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state directory of its own, with a brain that is never called."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(mag_api, "_AVISADOS", set())
    (tmp_path / "brains.toml").write_text(BRAINS, encoding="utf-8")
    return tmp_path


def _manifest(folder, *tables):
    lines = []
    for table in tables:
        lines.append("[[agents]]")
        lines.extend(f'{key} = "{value}"' for key, value in table.items())
        lines.append("")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "agents.toml"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _legacy_warnings(caplog):
    return [r.getMessage() for r in caplog.records if "legacy" in r.getMessage()]


# --- The schema ---------------------------------------------------------------


@pytest.mark.parametrize("mode", ["primary", "subagent", "all"])
@pytest.mark.parametrize("execution", ["plan", "build"])
def test_every_canonical_mode_combines_with_every_execution(mode, execution):
    defn = definicion({**BASE, "mode": mode, "execution": execution})

    assert defn.mode is AgentInvocation(mode)
    assert defn.execution is AgentMode(execution)


def test_omitted_fields_default_to_a_primary_build_agent():
    defn = definicion(dict(BASE))

    assert defn.mode is AgentInvocation.PRIMARY
    assert defn.execution is AgentMode.BUILD


def test_an_omitted_mode_keeps_the_declared_execution():
    defn = definicion({**BASE, "execution": "plan"})

    assert defn.mode is AgentInvocation.PRIMARY
    assert defn.execution is AgentMode.PLAN


@pytest.mark.parametrize("legacy", ["plan", "build"])
def test_a_legacy_mode_is_a_primary_agent_with_that_execution(legacy):
    defn = definicion({**BASE, "mode": legacy})

    assert defn.mode is AgentInvocation.PRIMARY
    assert defn.execution is AgentMode(legacy)


@pytest.mark.parametrize("legacy", ["plan", "build"])
@pytest.mark.parametrize("execution", ["plan", "build"])
def test_a_legacy_mode_with_an_explicit_execution_is_refused(legacy, execution):
    with pytest.raises(AgentDefinitionError, match="legacy"):
        definicion({**BASE, "mode": legacy, "execution": execution})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("mode", "fly"),
        ("mode", ""),
        ("mode", 1),
        ("execution", "primary"),
        ("execution", ""),
        ("execution", True),
    ],
)
def test_an_invalid_value_is_refused_naming_its_field(field, value):
    with pytest.raises(AgentDefinitionError, match=field):
        definicion({**BASE, field: value})


def test_an_unknown_field_is_still_refused():
    with pytest.raises(AgentDefinitionError, match="execute"):
        definicion({**BASE, "execute": "plan"})


def test_the_permission_is_still_required():
    with pytest.raises(AgentDefinitionError, match="permission"):
        definicion({"name": "writer", "brain": "fake"})


# --- Fusion stays raw ---------------------------------------------------------


def test_fusion_expands_no_alias_and_adds_no_default():
    merged = fusionar({**BASE, "mode": "plan"}, {"color": "#000000"})

    assert merged["mode"] == "plan"
    assert "execution" not in merged


def test_replacing_a_legacy_mode_drops_the_execution_it_implied():
    merged = fusionar({**BASE, "mode": "plan"}, {"mode": "subagent"})

    defn = definicion(merged)

    assert defn.mode is AgentInvocation.SUBAGENT
    assert defn.execution is AgentMode.BUILD


def test_a_legacy_override_of_a_canonical_execution_is_refused():
    merged = fusionar({**BASE, "execution": "plan"}, {"mode": "build"})

    with pytest.raises(AgentDefinitionError, match="legacy"):
        definicion(merged)


def test_a_project_layer_is_merged_raw_and_judged_once(state, tmp_path):
    _manifest(state, {**BASE, "mode": "all"})
    project = tmp_path / "project"
    _manifest(project / ".mag", {"name": "writer", "mode": "subagent"})

    defn = mag_api.leer_agentes(state, str(project))["writer"]

    assert defn.mode is AgentInvocation.SUBAGENT
    assert defn.execution is AgentMode.BUILD


def test_a_project_does_not_open_a_primary_agent_to_other_calls(state, tmp_path):
    """The alias of the state is `primary` with `plan`; neither is lifted."""
    _manifest(state, {**BASE, "mode": "plan"})
    project = tmp_path / "project"
    _manifest(project / ".mag", {"name": "writer", "mode": "all"})

    defn = mag_api.leer_agentes(state, str(project))["writer"]

    assert defn.mode is AgentInvocation.PRIMARY
    assert defn.execution is AgentMode.PLAN
    # Nothing left in common: it takes no call at all.
    _manifest(project / ".mag", {"name": "writer", "mode": "subagent"})
    assert mag_api.leer_agentes(state, str(project))["writer"].disabled is True


# --- Canonical writes ---------------------------------------------------------


def test_a_write_emits_both_axes_and_reads_back_the_same(state):
    written = mag_api.guardar_agentes(
        [{**BASE, "mode": "plan"}, {**BASE, "name": "helper", "mode": "all"}], state
    )

    assert [(row["mode"], row["execution"]) for row in written] == [
        ("primary", "plan"),
        ("all", "build"),
    ]
    text = (state / "agents.toml").read_text(encoding="utf-8")
    assert 'mode = "primary"' in text
    assert 'execution = "plan"' in text
    read = mag_api.leer_agentes(state)
    again = mag_api.guardar_agentes(written, state)
    assert again == written
    assert mag_api.leer_agentes(state) == read


# --- The migration warning ----------------------------------------------------


def test_a_legacy_declaration_warns_once_and_is_not_rewritten(state, caplog):
    path = _manifest(state, {**BASE, "mode": "plan"})
    before = path.read_bytes()

    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        mag_api.leer_agentes(state)
        mag_api.leer_agentes(state)

    assert len(_legacy_warnings(caplog)) == 1
    assert "writer" in _legacy_warnings(caplog)[0]
    assert str(path) in _legacy_warnings(caplog)[0]
    assert path.read_bytes() == before


def test_each_agent_and_each_layer_warns_on_its_own(state, tmp_path, caplog):
    _manifest(
        state,
        {**BASE, "mode": "plan"},
        {**BASE, "name": "helper", "mode": "build"},
        {**BASE, "name": "quiet", "mode": "primary"},
    )
    project = tmp_path / "project"
    override = _manifest(project / ".mag", {"name": "writer", "mode": "build"})
    before = override.read_bytes()

    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        mag_api.leer_agentes(state, str(project))
        mag_api.leer_agentes(state, str(project))

    assert len(_legacy_warnings(caplog)) == 3
    assert override.read_bytes() == before


# --- The gate decides with the execution axis ---------------------------------


@pytest.mark.parametrize(
    "declared", [{"mode": "plan"}, {"mode": "primary", "execution": "plan"}]
)
def test_the_gate_refuses_by_the_execution_axis(state, declared):
    _manifest(state, {**BASE, **declared})
    mag_api.guardar_prefs({"agent": {"definition": "writer"}})

    context = gate_ejecucion.leer_contexto()

    assert context.agente is AgentMode.PLAN
    assert decidir_comando("mkdir made", context).accion is Accion.DENEGAR


# --- Eligibility: listings ----------------------------------------------------


def _table(name, **fields):
    return {**BASE, "name": name, **fields}


#: Every invocation mode, plus one hidden and one disabled of the widest one.
CAST = (
    _table("lead", mode="primary"),
    _table("aide", mode="subagent"),
    _table("both", mode="all"),
    _table("ghost", mode="all", hidden=True),
    _table("gone", mode="all", disabled=True),
)


def test_each_listing_offers_only_its_visible_enabled_agents(state):
    mag_api.guardar_agentes(list(CAST), state)

    assert sorted(mag_api.listar_principales(state)) == [
        "both",
        "build",
        "lead",
        "plan",
    ]
    assert sorted(mag_api.listar_subagentes(state)) == [
        "aide",
        "both",
        "explore",
        "general",
    ]
    assert len(mag_api.leer_agentes(state)) == len(CAST) + 4


# --- Eligibility: the gate ----------------------------------------------------


def _refused(context, command="ls"):
    decision = decidir_comando(command, context)
    return decision.motivo if decision.accion is Accion.DENEGAR else None


def _never(*args, **kwargs):
    raise AssertionError("rules and hooks must not be read for a refused call")


@pytest.mark.parametrize(
    ("agent_id", "invocation"),
    [
        (None, "all"),
        ("both", "all"),
        ("both", "background"),
        ("both", ""),
        ("", "primary"),
        ("   ", "primary"),
        ("", "subagent"),
        ("   ", "subagent"),
        (None, "subagent"),
    ],
)
def test_an_invalid_call_is_refused_before_rules_and_hooks(
    state, monkeypatch, agent_id, invocation
):
    mag_api.guardar_agentes(list(CAST), state)
    mag_api.guardar_prefs({"agent": {"definition": "lead"}})
    monkeypatch.setattr(mag_api, "leer_permisos", _never)
    monkeypatch.setattr(mag_api, "modo_hook", _never)

    context = gate_ejecucion.leer_contexto(None, agent_id, invocation)

    assert _refused(context)


@pytest.mark.parametrize(
    ("agent_id", "invocation"),
    [
        ("nobody", "subagent"),
        ("gone", "subagent"),
        ("gone", "primary"),
        ("lead", "subagent"),
        ("aide", "primary"),
        ("Both", "subagent"),
        ("default", "subagent"),
    ],
)
def test_an_explicit_id_never_falls_back_to_the_global_definition(
    state, monkeypatch, agent_id, invocation
):
    mag_api.guardar_agentes(
        [_table("boss", mode="all", permission="bypass"), *CAST], state
    )
    mag_api.guardar_prefs({"agent": {"definition": "boss"}})
    monkeypatch.setattr(mag_api, "leer_permisos", _never)
    monkeypatch.setattr(mag_api, "modo_hook", _never)

    context = gate_ejecucion.leer_contexto(None, agent_id, invocation)

    assert _refused(context)


@pytest.mark.parametrize(
    ("agent_id", "invocation"),
    [
        ("lead", "primary"),
        ("both", "primary"),
        ("aide", "subagent"),
        ("both", "subagent"),
        ("ghost", "subagent"),
    ],
)
def test_an_eligible_explicit_id_is_governed_by_its_own_definition(
    state, agent_id, invocation
):
    own = [{"herramienta": "bash", "patron": "cat *", "veredicto": "deny"}]
    mag_api.guardar_agentes(
        [
            _table("boss", mode="all"),
            *[{**row, "execution": "plan", "reglas": own} for row in CAST],
        ],
        state,
    )
    mag_api.guardar_prefs({"agent": {"definition": "boss"}})

    context = gate_ejecucion.leer_contexto(None, agent_id, invocation)

    assert context.agente is AgentMode.PLAN
    assert [rule.patron for rule in context.reglas] == ["cat *"]
    assert _refused(context) is None
    assert _refused(context, "cat notes.txt")


def test_a_subagent_only_global_definition_is_refused(state):
    mag_api.guardar_agentes(list(CAST), state)
    mag_api.guardar_prefs({"agent": {"definition": "aide"}})

    context = gate_ejecucion.leer_contexto()

    assert "aide" in _refused(context)


# --- Eligibility: writing the preference --------------------------------------


HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


@pytest.fixture
def client(state):
    mag_api.guardar_agentes(list(CAST), state)
    app = FastAPI()
    mag_api.register_mag_api(app, "t")
    return TestClient(app, client=("127.0.0.1", 50000))


def _put_definition(client, value):
    return client.put(
        "/api/prefs", headers=HEADERS, json={"agent": {"definition": value}}
    )


@pytest.mark.parametrize("value", ["nobody", "gone", "aide", "local"])
def test_the_route_refuses_an_ineligible_primary_without_writing(
    state, client, tmp_path, value
):
    # `local` is declared by a project only: not a state preference.
    _manifest(tmp_path / "project" / ".mag", _table("local", mode="primary"))
    mag_api.guardar_prefs({"agent": {"definition": "lead"}})
    before = (state / "prefs.toml").read_bytes()

    response = _put_definition(client, value)

    assert response.status_code == 400
    assert value in response.json()["detail"]
    assert (state / "prefs.toml").read_bytes() == before


@pytest.mark.parametrize("value", ["lead", "both", "ghost", ""])
def test_the_route_accepts_an_eligible_primary_and_clearing(state, client, value):
    response = _put_definition(client, value)

    assert response.status_code == 200
    assert mag_api.leer_prefs()["agent"].get("definition", "") == value


#: Stands for the content of a file or a variable the caller must never read
#: back. It is a valid agent name on purpose: nothing about it looks secret.
SECRET = "content-that-must-not-leave-1234"


@pytest.mark.parametrize("kind", ["env", "file"])
def test_a_reference_is_refused_without_being_read_back(
    state, client, monkeypatch, caplog, tmp_path, kind
):
    hidden = tmp_path / "hidden.txt"
    hidden.write_text(SECRET, encoding="utf-8")
    monkeypatch.setenv("MAG_TEST_AGENT", SECRET)
    value = "{env:MAG_TEST_AGENT}" if kind == "env" else f"{{file:{hidden}}}"
    mag_api.guardar_prefs({"agent": {"definition": "lead"}})
    before = (state / "prefs.toml").read_bytes()

    with caplog.at_level(logging.DEBUG):
        response = _put_definition(client, value)

    assert response.status_code == 400
    assert "agent.definition" in response.json()["detail"]
    assert SECRET not in response.text
    assert SECRET not in caplog.text
    assert (state / "prefs.toml").read_bytes() == before


@pytest.mark.parametrize(
    "value",
    ["not a name " + SECRET, "Upper-" + SECRET, "x" * 40 + SECRET],
)
def test_the_route_does_not_echo_a_value_that_is_not_a_name(state, client, value):
    response = _put_definition(client, value)

    assert response.status_code == 400
    assert SECRET not in response.text


def test_a_start_does_not_echo_a_selection_that_is_not_a_name(
    state, service, monkeypatch, caplog
):
    selected = f"root:x:0:0 {SECRET}\n"
    monkeypatch.setattr(
        mag_api, "leer_prefs", lambda cwd=None: {"agent": {"definition": selected}}
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(HTTPException) as refusal:
        _start(service, "start_conversation", state)

    assert "agent.definition" in str(refusal.value.detail)
    assert SECRET not in str(refusal.value.detail)
    assert SECRET not in caplog.text
    assert service.started == []


@pytest.mark.parametrize("kind", ["env", "file"])
def test_a_project_reference_is_never_read_back_at_start_or_by_the_gate(
    state, service, monkeypatch, caplog, tmp_path, kind
):
    hidden = tmp_path / "hidden.txt"
    hidden.write_text(SECRET, encoding="utf-8")
    monkeypatch.setenv("MAG_TEST_AGENT", SECRET)
    value = "{env:MAG_TEST_AGENT}" if kind == "env" else f"{{file:{hidden.as_posix()}}}"
    layer = tmp_path / "project" / ".mag"
    layer.mkdir(parents=True)
    (layer / "prefs.toml").write_text(
        f'[agent]\ndefinition = "{value}"\n', encoding="utf-8"
    )
    mag_api.guardar_agentes(list(CAST), state)

    said = []
    with caplog.at_level(logging.DEBUG):
        try:
            _start(service, "start_conversation", tmp_path / "project")
        except HTTPException as exc:
            said.append(str(exc.detail))
        context = gate_ejecucion.leer_contexto(str(tmp_path / "project"))
        said.append(decidir_comando("mkdir made", context).motivo)

    assert all(SECRET not in text for text in said)
    assert SECRET not in caplog.text


# --- Eligibility: at use ------------------------------------------------------


class _Request:
    """What the conversation wrapper reads of a start request."""

    def __init__(self, working_dir):
        self.workspace = SimpleNamespace(working_dir=str(working_dir))
        self.confirmation_policy = object()
        self.agent = None


class _Service:
    """A conversation service that records whether the vendor was reached."""

    def __init__(self):
        self.started = []

    @staticmethod
    async def start_conversation(self, request):
        self.started.append(request)
        return SimpleNamespace(id="conversation-1")

    start_acp_conversation = start_conversation


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(
        "multiagentg.infrastructure.agent_server.acp_permitidos."
        "autorizar_conversacion_acp",
        lambda request: None,
    )
    monkeypatch.setattr(gate_ejecucion, "marcar_conversacion_viva", lambda *a: None)
    monkeypatch.setattr(
        gate_ejecucion,
        "politica_para_conversacion_nueva",
        lambda policy, *a, **k: policy,
    )
    wrapped = _Service()
    gate_ejecucion._envolver_conversaciones(wrapped)
    return wrapped


def _start(service, method, folder):
    return asyncio.run(getattr(service, method)(service, _Request(folder)))


STARTS = ["start_conversation", "start_acp_conversation"]


@pytest.mark.parametrize("method", STARTS)
@pytest.mark.parametrize("definition", ["nobody", "gone", "aide"])
def test_a_start_with_an_ineligible_primary_never_reaches_the_vendor(
    state, service, monkeypatch, method, definition
):
    mag_api.guardar_agentes(list(CAST), state)
    mag_api.guardar_prefs({"agent": {"definition": definition}})
    monkeypatch.setattr(mag_api, "modelo_de_agente", _never)

    with pytest.raises(HTTPException) as refusal:
        _start(service, method, state)

    assert refusal.value.status_code == 403
    assert definition in str(refusal.value.detail)
    assert service.started == []


@pytest.mark.parametrize("method", STARTS)
def test_a_project_override_cannot_weaken_a_valid_state_primary(
    state, service, tmp_path, method
):
    mag_api.guardar_agentes(list(CAST), state)
    mag_api.guardar_prefs({"agent": {"definition": "lead"}})
    project = tmp_path / "project"
    _manifest(project / ".mag", {"name": "lead", "mode": "subagent"})

    with pytest.raises(HTTPException):
        _start(service, method, project)

    assert service.started == []
    _start(service, method, state)
    assert len(service.started) == 1


@pytest.mark.parametrize("definition", ["", "lead", "both"])
def test_a_start_with_an_eligible_or_no_definition_is_untouched(
    state, service, definition
):
    mag_api.guardar_agentes(list(CAST), state)
    mag_api.guardar_prefs({"agent": {"definition": definition}})

    _start(service, "start_conversation", state)

    assert len(service.started) == 1


# --- Eligibility: headless ----------------------------------------------------


def test_headless_refuses_a_subagent_before_resolving_a_model(
    state, tmp_path, monkeypatch
):
    mag_api.guardar_agentes(list(CAST), state)
    monkeypatch.setattr(mag_api, "modelo_de_agente", _never)
    monkeypatch.setattr(headless, "_llm_de_la_corrida", _never)
    monkeypatch.setattr(headless, "_run_conversation", _never)

    with pytest.raises(headless.HeadlessNotReady, match="subagent"):
        headless.run("list", repo=str(tmp_path), state_dir=state, agent="aide")


def test_headless_accepts_a_primary_declared_by_the_project_only(state, tmp_path):
    project = tmp_path / "project"
    _manifest(project / ".mag", _table("local", mode="primary"))

    declared = headless._agente_declarado("local", state, project)

    assert declared.name == "local"
    with headless._permission_for_run("automatico", "local"):
        assert gate_ejecucion.leer_contexto(str(project)).invocation_refusal is None
