"""The two axes of a declared agent: where it may be invoked and how it executes.

`mode` is the invocation axis (`primary`, `subagent` or `all`) and `execution`
is the plan/build axis the execution gate decides with. A legacy
`mode = "plan"` or `mode = "build"` stays readable as a primary agent with that
execution.
"""

import logging

import pytest

from multiagentg.application.command_gate import Accion, decidir_comando
from multiagentg.domain.agent_def import (
    AgentDefinitionError,
    AgentInvocation,
    definicion,
    fusionar,
)
from multiagentg.domain.risk.modes import AgentMode
from multiagentg.infrastructure.agent_server import gate_ejecucion, mag_api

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
    _manifest(state, {**BASE, "mode": "plan"})
    project = tmp_path / "project"
    _manifest(project / ".mag", {"name": "writer", "mode": "subagent"})

    defn = mag_api.leer_agentes(state, str(project))["writer"]

    assert defn.mode is AgentInvocation.SUBAGENT
    assert defn.execution is AgentMode.BUILD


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
