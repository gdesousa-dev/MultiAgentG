"""The agent profiles the product ships (spec 027).

Everything runs on the files of a state directory of its own and on the gate's
own functions, with a FAKE brain: a profile whose `base_url` has nothing behind
it. No model is ever called.
"""

import json
from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import (
    Accion,
    decidir_comando,
)
from multiagentg.domain import agent_profiles
from multiagentg.domain.agent_def import AgentInvocation, definicion
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server import (
    agent_server,
    gate_ejecucion,
    headless,
    mag_api,
)

_PROFILE = """
[[profiles]]
name = "{name}"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "{name}-model"
api_key_env = ""
[[profiles.models]]
id = "{name}-small"
enabled = true
status = "active"
"""


def _brains(state, default="first"):
    (state / "brains.toml").write_text(
        f'default_profile = "{default}"\n'
        + _PROFILE.format(name="first")
        + _PROFILE.format(name="second"),
        encoding="utf-8",
    )


@pytest.fixture
def state(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    folder.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(folder))
    _brains(folder)
    return folder


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    (folder / ".mag").mkdir(parents=True)
    return folder


def _rows(rules):
    return "".join(
        f"\n[[{{table}}]]\nherramienta = {json.dumps(tool)}\n"
        f"patron = {json.dumps(pattern)}\nveredicto = {json.dumps(verdict)}\n"
        for tool, pattern, verdict in rules
    )


def _declare(folder, name, *rules, **fields):
    """Add one entry to the `agents.toml` of this folder."""
    path = folder / "agents.toml"
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    entry = "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items())
    path.write_text(
        f'{before}\n[[agents]]\nname = "{name}"\n{entry}'
        + _rows(rules).replace("{table}", "agents.reglas"),
        encoding="utf-8",
    )


def _prefs(folder, **agent):
    lines = "".join(f"{key} = {json.dumps(value)}\n" for key, value in agent.items())
    (folder / "prefs.toml").write_text(f"[agent]\n{lines}", encoding="utf-8")


# --- The catalog ---------------------------------------------------------------


def test_the_catalog_ships_four_profiles_and_nothing_else():
    shipped = {
        table["name"]: definicion(table)
        for table in agent_profiles.definiciones("first")
    }
    assert {
        name: (defn.mode, defn.execution, defn.permission, defn.brain, defn.model)
        for name, defn in shipped.items()
    } == {
        name: (mode, execution, PermissionMode.PREGUNTAR, "first", None)
        for name, mode, execution in (
            ("build", AgentInvocation.PRIMARY, AgentMode.BUILD),
            ("plan", AgentInvocation.PRIMARY, AgentMode.PLAN),
            ("general", AgentInvocation.SUBAGENT, AgentMode.BUILD),
            ("explore", AgentInvocation.SUBAGENT, AgentMode.PLAN),
        )
    }


def test_each_call_gives_tables_of_its_own():
    agent_profiles.definiciones("first")[0]["brain"] = "changed"
    assert agent_profiles.definiciones("first")[0]["brain"] == "first"


def test_the_profiles_follow_the_default_brain(state):
    assert {defn.brain for defn in mag_api.leer_agentes().values()} == {"first"}
    _brains(state, "second")
    assert {defn.brain for defn in mag_api.leer_agentes().values()} == {"second"}


def test_without_a_brain_registry_nothing_is_seeded(state):
    (state / "brains.toml").unlink()
    _prefs(state, mode="plan", permission="bypass")
    assert mag_api.leer_agentes() == {}
    assert mag_api.implicit_agent(AgentMode.PLAN, PermissionMode.BYPASS) is None
    context = gate_ejecucion.leer_contexto()
    assert (context.agente, context.permiso) == (AgentMode.PLAN, PermissionMode.BYPASS)
    assert context.builtin_profile is None
    assert context.configuracion_ilegible is None


def test_an_override_replaces_scalars_merges_the_request_and_adds_rules(state, project):
    _declare(
        state,
        "general",
        ("bash", "make *", "deny"),
        brain="first",
        permission="automatico",
        request={},
    )
    text = (state / "agents.toml").read_text(encoding="utf-8")
    (state / "agents.toml").write_text(
        text.replace("request = {}\n", 'request = { headers = { "X-A" = "1" } }\n'),
        encoding="utf-8",
    )
    _declare(project / ".mag", "general", ("bash", "npm *", "deny"), steps=7)
    defn = mag_api.leer_agentes(cwd=str(project))["general"]
    assert (defn.permission, defn.steps, defn.brain) == (
        PermissionMode.AUTOMATICO,
        7,
        "first",
    )
    assert defn.mode is AgentInvocation.SUBAGENT
    assert defn.request.cabeceras() == {"X-A": "1"}
    assert [r.patron for r in defn.reglas][-2:] == ["make *", "npm *"]


def test_an_override_cannot_name_another_brain(state):
    _declare(state, "build", brain="second")
    with pytest.raises(mag_api.MagApiError, match="contradice"):
        mag_api.leer_agentes()


def test_an_override_naming_the_former_default_is_refused(state):
    _declare(state, "build", brain="first")
    assert mag_api.leer_agentes()["build"].brain == "first"
    _brains(state, "second")
    with pytest.raises(mag_api.MagApiError, match="contradice"):
        mag_api.leer_agentes()
    # The gate does not fall back to the defaults: the override may forbid.
    refused = decidir_comando("git status", gate_ejecucion.leer_contexto())
    assert refused.accion is Accion.DENEGAR
    assert "contradice" in refused.motivo


# --- Who governs ----------------------------------------------------------------


@pytest.mark.parametrize("execution", list(AgentMode))
@pytest.mark.parametrize("permission", list(PermissionMode))
def test_the_global_execution_picks_the_profile_with_the_global_permission(
    state, execution, permission
):
    _prefs(state, mode=execution.value, permission=permission.value)
    context = gate_ejecucion.leer_contexto()
    assert context.builtin_profile == execution.value
    assert (context.agente, context.permiso) == (execution, permission)


def test_an_explicit_profile_uses_its_own_permission(state):
    _prefs(state, permission="bypass", definition="build")
    assert gate_ejecucion.leer_contexto().permiso is PermissionMode.PREGUNTAR
    _declare(state, "build", permission="automatico")
    assert gate_ejecucion.leer_contexto().permiso is PermissionMode.AUTOMATICO


def test_an_override_of_the_implicit_profile_wins_over_the_global_mode(state):
    _prefs(state, permission="bypass")
    _declare(state, "build", ("bash", "make *", "deny"), permission="automatico")
    context = gate_ejecucion.leer_contexto()
    assert context.permiso is PermissionMode.AUTOMATICO
    assert decidir_comando("make all", context).accion is Accion.DENEGAR
    assert [r.patron for r in context.reglas].count("make *") == 1


def test_a_custom_agent_governs_alone(state):
    _declare(
        state,
        "mine",
        ("bash", "make *", "deny"),
        brain="second",
        permission="bypass",
    )
    _prefs(state, definition="mine")
    context = gate_ejecucion.leer_contexto()
    assert context.builtin_profile is None
    assert [r.patron for r in context.reglas] == ["make *"]


def test_a_mistake_in_another_agent_does_not_stop_the_implicit_profile(state):
    _declare(state, "stale", brain="removed", permission="bypass")
    assert gate_ejecucion.leer_contexto().builtin_profile == "build"


@pytest.mark.parametrize(
    ("fields", "reason"),
    [({"disabled": True}, "deshabilitado"), ({"mode": "subagent"}, "primary")],
)
def test_an_implicit_profile_taken_away_runs_nothing(state, project, fields, reason):
    _declare(state, "build", **fields)
    decision = decidir_comando("git status", gate_ejecucion.leer_contexto())
    assert decision.accion is Accion.DENEGAR
    assert reason in decision.motivo
    with pytest.raises(gate_ejecucion.HTTPException) as refused:
        gate_ejecucion.refuse_ineligible_primary(str(project))
    assert refused.value.status_code == 403
    with pytest.raises(headless.HeadlessNotReady, match=reason):
        headless._implicit_agent("automatico", state, project)


# --- The listings ----------------------------------------------------------------


def test_each_profile_is_listed_only_where_it_may_be_called(state):
    assert list(mag_api.listar_principales()) == ["build", "plan"]
    assert list(mag_api.listar_subagentes()) == ["general", "explore"]
    _declare(state, "explore", hidden=True)
    assert list(mag_api.listar_subagentes()) == ["general"]


def test_writing_the_manifest_stores_no_profile_it_was_not_given(state):
    mine = {"name": "mine", "brain": "second", "permission": "bypass"}
    assert [row["name"] for row in mag_api.guardar_agentes([mine])] == ["mine"]
    text = (state / "agents.toml").read_text(encoding="utf-8")
    assert text.count("[[agents]]") == 1
    override = {"name": "build", "brain": "first", "permission": "bypass"}
    assert [row["name"] for row in mag_api.guardar_agentes([override])] == ["build"]


def test_an_override_the_merge_refuses_is_not_written(state):
    override = {"name": "build", "brain": "second", "permission": "bypass"}
    with pytest.raises(mag_api.MagApiError, match="contradice"):
        mag_api.guardar_agentes([override])
    assert not (state / "agents.toml").exists()


# --- Server and headless -----------------------------------------------------------


def test_the_server_applies_the_overlay_of_the_implicit_profile(
    state, project, monkeypatch
):
    seen = []

    class Copyable(SimpleNamespace):
        def model_copy(self, update):
            seen.append(update)
            return Copyable(**{**self.__dict__, **update})

    text = '[[agents]]\nname = "build"\n[agents.request.headers]\nX-Mine = "1"\n'
    (state / "agents.toml").write_text(text, encoding="utf-8")
    request = Copyable(agent=Copyable(llm=Copyable()))
    result = gate_ejecucion._aplicar_superposicion_al_llm(request, str(project))
    assert result.agent.llm.extra_headers == {"X-Mine": "1"}
    _prefs(state, mode="plan")
    assert gate_ejecucion._aplicar_superposicion_al_llm(request, str(project)) is (
        request
    )


def _run(monkeypatch, state, project, **options):
    calls = []
    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", True)
    monkeypatch.setattr(headless, "_vendor_on_path", lambda: None)

    def fake(**fields):
        calls.append({**fields, "context": gate_ejecucion.leer_contexto(str(project))})
        return fields

    monkeypatch.setattr(headless, "_run_conversation", fake)
    headless.run("hello", repo=str(project), state_dir=state, **options)
    return calls[0]


def test_a_run_without_an_agent_is_the_profile_of_the_stored_execution(
    state, project, monkeypatch
):
    _prefs(state, mode="plan", permission="preguntar")
    run = _run(monkeypatch, state, project)
    assert run["agente"] == ""
    assert run["context"].builtin_profile == "plan"
    assert run["permiso"] == run["context"].permiso.value == "automatico"
    assert run["herramientas"] == headless.TOOLS
    assert run["llm"]["model"].endswith("first-model")


def test_a_run_takes_what_the_user_declared_over_the_profile(
    state, project, monkeypatch
):
    _declare(
        state,
        "build",
        permission="bypass",
        model="first-small",
        tools=["terminal"],
    )
    run = _run(monkeypatch, state, project)
    assert run["permiso"] == run["context"].permiso.value == "bypass"
    assert run["herramientas"] == ("terminal",)
    assert run["llm"]["model"].endswith("first-small")
