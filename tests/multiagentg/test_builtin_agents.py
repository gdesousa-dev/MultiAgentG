"""The agent profiles the product ships (spec 027).

Everything runs on the files of a state directory of its own and on the gate's
own functions, with a FAKE brain: a profile whose `base_url` has nothing behind
it. No model is ever called.
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import (
    Accion,
    decidir_comando,
)
from multiagentg.domain import agent_profiles
from multiagentg.domain.agent_def import AgentInvocation, definicion
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import regla_ganadora
from multiagentg.infrastructure.agent_server import (
    agent_server,
    gate_ejecucion,
    headless,
    mag_api,
    websearch_body,
)
from tests.multiagentg.llamadas import as_it_leaves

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
        for table in agent_profiles.definiciones("first", "/state/plan")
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
    agent_profiles.definiciones("first", "/state/plan")[0]["brain"] = "changed"
    assert agent_profiles.definiciones("first", "/state/plan")[0]["brain"] == "first"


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
    stored = result.agent.llm.litellm_extra_body
    llm = {"model": "openai/m", "base_url": "http://127.0.0.1:9/v1"}
    assert as_it_leaves(llm, stored)["extra_headers"] == {"X-Mine": "1"}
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
    assert set(headless.TOOLS) < set(run["herramientas"])
    assert "pregunta" not in run["herramientas"]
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


# --- The policies -------------------------------------------------------------------

#: The tools of the vendor and of the product that declare they change nothing.
_READERS = ("glob", "grep", "webfetch", "pregunta", "think", "finish")
_TOOLS = {
    name: SimpleNamespace(annotations=SimpleNamespace(readOnlyHint=True))
    for name in _READERS
}


def _action(tool, risk="LOW", **fields):
    return SimpleNamespace(
        id=tool, tool_name=tool, action=SimpleNamespace(**fields), security_risk=risk
    )


def _context(project, name, permission=None, state=None):
    """The gate's context for a shipped profile, called the way it may be."""
    kind = "subagent" if name in ("general", "explore") else "primary"
    if permission is not None and state is not None:
        _declare(state, name, permission=permission)
    return gate_ejecucion.leer_contexto(str(project), name, kind)


def _decide(context, project, action):
    return gate_ejecucion.decidir_accion(_TOOLS, action, context, str(project)).accion


def _view(path):
    return _action("file_editor", command="view", path=str(path))


def _edit(path):
    return _action("file_editor", command="create", path=str(path))


def _shell(command):
    return _action("terminal", command=command)


def test_the_policies_use_the_names_the_rules_of_the_product_use():
    assert agent_profiles.IDENTITY == {
        "question": "pregunta",
        "shell": "bash",
        "external-directory": "external_directory",
        "websearch": "websearch.use",
    }
    tables = {t["name"]: t for t in agent_profiles.definiciones("first", "/state/plan")}
    rules = {
        name: [(r["herramienta"], r["patron"], r["veredicto"]) for r in t["reglas"]]
        for name, t in tables.items()
    }
    environment = [
        ("read", "*.env", "ask"),
        ("read", "*.env.*", "ask"),
        ("read", "*.env.example", "allow"),
    ]
    assert rules["build"] == [("pregunta", "*", "allow"), *environment]
    assert rules["plan"] == [
        ("pregunta", "*", "allow"),
        ("edit", "*", "deny"),
        ("edit", "/state/plan/*", "allow"),
        ("external_directory", "/state/plan/*", "allow"),
    ]
    assert rules["general"] == [("pregunta", "*", "deny"), ("subagent", "*", "deny")]
    assert rules["explore"] == [
        ("*", "*", "deny"),
        *(
            (name, "*", "allow")
            for name in (
                "bash",
                "read",
                "glob",
                "grep",
                "webfetch",
                "websearch.use",
                "external_directory",
            )
        ),
        *environment,
    ]


def test_the_rules_are_the_base_then_the_profile_then_the_user(state, project):
    _declare(state, "build", ("bash", "make *", "deny"))
    base = tuple(gate_ejecucion.Regla(**row) for row in mag_api.leer_permisos())
    shipped = agent_profiles._RULES["build"]
    mine = gate_ejecucion.Regla("bash", "make *", "deny")
    assert _context(project, "build").reglas == (*base, *shipped, mine)


@pytest.mark.parametrize("name", ["build", "explore"])
@pytest.mark.parametrize("permission", list(PermissionMode))
def test_reading_an_environment_file_asks_except_in_bypass(
    state, project, name, permission
):
    context = _context(project, name, permission.value, state)
    asked = Accion.PERMITIR if permission is PermissionMode.BYPASS else Accion.CONFIRMAR
    for action in (
        _view(project / ".env"),
        _view(project / ".env.local"),
        _view(project / ".env" / "."),
        _shell("cat .env"),
        _shell("cat config/.env.local"),
    ):
        assert _decide(context, project, action) is asked, action
    if name == "build" and permission is PermissionMode.PREGUNTAR:
        assert "read *.env" in decidir_comando("cat < .env", context).motivo
    assert _decide(context, project, _view(project / ".env.example")) is (
        Accion.PERMITIR
    )
    assert _decide(context, project, _view(project / "README.md")) is Accion.PERMITIR


def test_an_example_file_is_read_by_the_shell_without_the_environment_asking(
    state, project
):
    context = _context(project, "explore")
    assert _decide(context, project, _shell("cat .env.example")) is Accion.PERMITIR


@pytest.mark.parametrize("name", ["build", "plan", "general", "explore"])
@pytest.mark.parametrize("permission", list(PermissionMode))
def test_the_environment_of_the_state_is_denied_in_every_mode(
    state, project, name, permission
):
    context = _context(project, name, permission.value, state)
    secret = state / ".env"
    for action in (_view(secret), _shell(f'cat "{secret.as_posix()}"')):
        assert _decide(context, project, action) is Accion.DENEGAR


def test_the_profiles_without_the_environment_rules_keep_the_default_denial(
    state, project
):
    for name in ("plan", "general"):
        context = _context(project, name, "bypass", state)
        assert _decide(context, project, _view(project / ".env")) is Accion.DENEGAR


def test_only_the_question_policy_of_each_profile_decides_a_question(state, project):
    question = _action("pregunta", pregunta="which one?")
    decided = {
        name: _decide(_context(project, name), project, question)
        for name in ("build", "plan", "general", "explore")
    }
    assert decided == {
        "build": Accion.PERMITIR,
        "plan": Accion.PERMITIR,
        "general": Accion.DENEGAR,
        "explore": Accion.DENEGAR,
    }


def test_explore_uses_its_closed_set_and_nothing_else(state, project):
    context = _context(project, "explore")
    allowed = (
        _shell("ls"),
        _view(project / "README.md"),
        _view(project.parent / "elsewhere.txt"),
        _action("glob", pattern="*.py"),
        _action("grep", pattern="x"),
        _action("grep", pattern="x", path=str(project)),
        _action("webfetch", url="https://example.com/"),
        _action("websearch", query="python", risk="UNKNOWN"),
    )
    for action in allowed:
        assert _decide(context, project, action) is Accion.PERMITIR, action
    for action in (_action("think", thought="x"), _action("finish", message="x")):
        assert _decide(context, project, action) is not Accion.DENEGAR, action
    denied = (
        _shell("touch x"),
        _shell("echo x > y"),
        _shell("rm x"),
        _edit(project / "x.py"),
        _action("apply_patch", patch="*** Add File: x.py\n"),
        _action("task", subagent_type="general"),
        _action("task_tracker", command="view"),
        _action("planning_file_editor", command="create", path="PLAN.md"),
        _action("invoke_skill", name="deploy"),
        _action("execute", code="1"),
        _action("image_gen", prompt="x", output_path="x.png"),
        _action("server_tool_nobody_knows", data={"a": 1}),
    )
    for action in denied:
        assert _decide(context, project, action) is Accion.DENEGAR, action


def test_a_key_sent_to_a_process_is_denied_where_the_shell_is(state, project):
    key = _action("terminal", command="C-c", is_input=True)
    assert _decide(_context(project, "explore"), project, key) is Accion.PERMITIR
    _declare(state, "explore", ("bash", "*", "deny"))
    assert _decide(_context(project, "explore"), project, key) is Accion.DENEGAR


def test_only_explore_searches_in_the_plan_execution(state, project):
    search = _action("websearch", query="python", risk="UNKNOWN")
    _declare(
        state,
        "reader",
        ("websearch.use", "*", "allow"),
        brain="first",
        mode="subagent",
        execution="plan",
        permission="bypass",
    )
    reader = gate_ejecucion.leer_contexto(str(project), "reader", "subagent")
    assert _decide(reader, project, search) is Accion.DENEGAR
    plan = _context(project, "plan", "bypass", state)
    assert _decide(plan, project, search) is Accion.DENEGAR
    fetch = _action("webfetch", url="https://example.com/")
    for context in (reader, plan):
        assert _decide(context, project, fetch) is Accion.PERMITIR
    # A hook in `deny` still comes first, and a rule of the user still counts.
    (state / "hooks.toml").write_text('pre_tool = "deny"\n', encoding="utf-8")
    assert _decide(_context(project, "explore"), project, search) is Accion.DENEGAR
    (state / "hooks.toml").unlink()
    _declare(state, "explore", ("websearch.use", "*", "deny"))
    assert _decide(_context(project, "explore"), project, search) is Accion.DENEGAR


def test_the_search_body_decides_with_the_child_that_calls_it(state, project):
    def body(agent_id):
        tags = {
            "maginvocation": "subagent",
            "magagentid": agent_id,
            "magparentid": "parent",
        }
        with gate_ejecucion.on_behalf_of(tags):
            return websearch_body._decidir("python", str(project)).accion

    # The default primary asks before it searches, so its child may not either.
    assert body("explore") is Accion.CONFIRMAR
    (state / "prefs.toml").write_text(
        '[agent]\npermission = "bypass"\n', encoding="utf-8"
    )
    assert body("explore") is Accion.PERMITIR
    _declare(
        state,
        "reader",
        brain="first",
        mode="subagent",
        execution="plan",
        permission="bypass",
    )
    assert body("reader") is Accion.DENEGAR


def test_general_and_explore_call_no_subagent(state, project):
    for name in ("general", "explore"):
        tags = {
            "maginvocation": "subagent",
            "magagentid": name,
            "magparentid": "parent",
        }
        refused = gate_ejecucion.decide_subagent_call(tags, str(project), "explore")
        assert refused.accion is Accion.DENEGAR
        nested = _action("task", subagent_type="explore")
        assert _decide(_context(project, name), project, nested) is Accion.DENEGAR
    primary = gate_ejecucion.decide_subagent_call({}, str(project), "explore")
    assert primary.accion is not Accion.DENEGAR
    _prefs(state, mode="plan")
    planning = gate_ejecucion.decide_subagent_call({}, str(project), "explore")
    assert planning.accion is Accion.DENEGAR


@pytest.mark.parametrize("tool", ["subagent", "task"])
def test_the_gate_decides_the_call_by_the_agent_it_names(state, project, tool):
    def call(name):
        field = "agent" if tool == "subagent" else "subagent_type"
        return _action(tool, **{field: name})

    assert _decide(_context(project, "build"), project, call("explore")) is (
        Accion.CONFIRMAR
    )
    _permissions(
        state,
        ("subagent", "*", "deny"),
        ("subagent", "explore", "allow"),
    )
    context = _context(project, "build")
    assert _decide(context, project, call("explore")) is Accion.PERMITIR
    assert _decide(context, project, call("general")) is Accion.DENEGAR
    _prefs(state, mode="plan", permission="bypass")
    planning = gate_ejecucion.leer_contexto(str(project))
    assert _decide(planning, project, call("explore")) is Accion.DENEGAR


# --- What the user denies stays denied ------------------------------------------------

_DENIED = (
    ("read", "*.env", "deny"),
    ("read", "secret/*", "deny"),
    ("edit", "prod/*", "deny"),
    ("bash", "git log*", "deny"),
    ("websearch.use", "*", "deny"),
)


def _permissions(folder, *rules):
    (folder / "permisos.toml").write_text(
        _rows(rules).replace("{table}", "reglas"), encoding="utf-8"
    )


def _forbidden(project, outside):
    return (
        _view(project / ".env"),
        _shell("cat .env"),
        _view(project / "secret" / "x"),
        _shell("cat secret/x"),
        _edit(project / "prod" / "x"),
        _shell("git log -1"),
        _view(outside / "x"),
        _shell(f'cat "{(outside / "x").as_posix()}"'),
        _action("websearch", query="python"),
    )


@pytest.mark.parametrize("where", ["state", "project", "same_id"])
@pytest.mark.parametrize("name", ["build", "plan", "general", "explore"])
@pytest.mark.parametrize("permission", list(PermissionMode))
def test_a_declared_deny_is_final_under_every_profile(
    state, project, where, name, permission
):
    outside = project.parent / "outside"
    rules = (*_DENIED, ("external_directory", f"{outside.as_posix()}/*", "deny"))
    if where == "same_id":
        # A rule of an agent is compared with the path as the tool gives it.
        rules = (*rules, ("read", "*secret*", "deny"), ("edit", "*prod*", "deny"))
        _declare(state, name, *rules, permission=permission.value)
    else:
        _permissions(state if where == "state" else project / ".mag", *rules)
        _declare(state, name, permission=permission.value)
    if where == "state":
        # The project's list takes the place of the state's, not of its denials.
        _permissions(project / ".mag", ("bash", "npm *", "allow"))
    context = _context(project, name)
    for action in _forbidden(project, outside):
        assert _decide(context, project, action) is Accion.DENEGAR, action


@pytest.mark.parametrize("permission", list(PermissionMode))
@pytest.mark.parametrize("execution", list(AgentMode))
def test_a_declared_deny_is_final_when_the_profile_is_implicit(
    state, project, execution, permission
):
    _prefs(state, mode=execution.value, permission=permission.value)
    outside = project.parent / "outside"
    _permissions(
        state, *_DENIED, ("external_directory", f"{outside.as_posix()}/*", "deny")
    )
    blocked = {}
    conversation = SimpleNamespace(
        id="c",
        tags={},
        workspace=SimpleNamespace(working_dir=str(project)),
        block_action=lambda key, reason: blocked.__setitem__(key, reason),
        execution_status="running",
    )
    # The gate runs for a conversation of any confirmation policy.
    actions = _forbidden(project, outside)
    for number, action in enumerate(actions):
        action.id = str(number)
    gate_ejecucion.pasar_por_la_puerta(_TOOLS, conversation, actions, "waiting")
    assert sorted(blocked, key=int) == [str(n) for n in range(len(actions))]


def test_declared_rules_that_say_nothing_of_the_environment_leave_the_profile_ask(
    state, project
):
    _permissions(state, ("bash", "npm *", "allow"))
    context = _context(project, "build", "preguntar", state)
    assert _decide(context, project, _view(project / ".env")) is Accion.CONFIRMAR


def test_a_list_of_the_system_keeps_its_own_order(state, project, monkeypatch):
    rows = [
        {"herramienta": "bash", "patron": "*", "veredicto": "deny"},
        {"herramienta": "bash", "patron": "git status*", "veredicto": "allow"},
        {"herramienta": "read", "patron": "*.env", "veredicto": "deny"},
    ]
    monkeypatch.setattr(mag_api, "reglas_de_sistema", lambda: rows)
    context = _context(project, "build")
    assert _decide(context, project, _shell("git status")) is Accion.PERMITIR
    assert _decide(context, project, _shell("git log")) is Accion.DENEGAR
    assert _decide(context, project, _view(project / ".env")) is Accion.DENEGAR


# --- The `*` of a deny rule ------------------------------------------------------------


def test_a_star_names_every_tool_in_a_deny_rule_only():
    star = tuple(gate_ejecucion.Regla("*", "*", v) for v in ("allow", "ask"))
    assert regla_ganadora(star, "bash", "ls") is None
    deny = gate_ejecucion.Regla("*", "*", "deny")
    assert regla_ganadora((*star, deny), "mcp:files:read", "{}") == deny
    allow = gate_ejecucion.Regla("bash", "*", "allow")
    assert regla_ganadora((deny, allow), "bash", "ls") == allow
    assert regla_ganadora((deny, allow), "external_directory", "/x") == deny


# --- The files of the plan profile ---------------------------------------------------


def _link(link, target):
    """A symbolic link, or the junction Windows makes without a privilege."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


@pytest.mark.parametrize("permission", list(PermissionMode))
def test_plan_writes_its_own_files_and_no_other(state, project, permission):
    context = _context(project, "plan", permission.value, state)
    plans = Path(mag_api.plan_directory())
    for path in (plans / "next.md", plans / "deep" / "next.md"):
        assert _decide(context, project, _edit(path)) is Accion.PERMITIR, path
        assert _decide(context, project, _edit(path.as_posix())) is Accion.PERMITIR
    patch = f"*** Add File: {(plans / 'p.md').as_posix()}\n"
    assert _decide(context, project, _action("apply_patch", patch=patch)) is (
        Accion.PERMITIR
    )
    mixed = _action("apply_patch", patch=f"{patch}*** Add File: x.py\n")
    refused = (
        mixed,
        _edit(project / "x.py"),
        _edit(project / "plan" / "x.md"),
        _edit(plans),
        _edit(plans.parent / "brains.toml"),
        _edit(plans.parent / "planner" / "x.md"),
        _edit(plans.parent / "plan.md"),
        _edit(f"{plans.as_posix()}/../brains.toml"),
        _edit(plans.parent / ".env"),
        _shell(f'echo x > "{(plans / "x.md").as_posix()}"'),
        _shell(f'touch "{(plans / "x.md").as_posix()}"'),
        _action("task", subagent_type="explore"),
        _action("image_gen", prompt="x", output_path=str(plans / "x.png")),
    )
    for action in refused:
        assert _decide(context, project, action) is Accion.DENEGAR, action


def test_the_refusal_says_where_the_plans_go(state, project):
    context = _context(project, "plan")
    plans = mag_api.plan_directory()
    assert plans == f"{Path(os.path.realpath(state)).as_posix()}/plan"
    edit = gate_ejecucion.decidir_accion(
        _TOOLS, _edit(project / "x.py"), context, str(project)
    )
    assert plans in edit.motivo
    assert plans in decidir_comando("touch x", context, str(project)).motivo


def test_a_path_the_file_tools_do_not_expand_is_not_a_plan_file(state, project):
    context = _context(project, "plan", "bypass", state)
    patch = "*** Add File: $MULTIAGENTG_HOME/plan/x.md\n"
    action = _action("apply_patch", patch=patch)
    assert _decide(context, project, action) is Accion.DENEGAR


def test_a_link_inside_the_plan_directory_opens_nothing(state, project):
    plans = Path(mag_api.plan_directory())
    plans.mkdir()
    _link(plans / "out", project)
    context = _context(project, "plan", "bypass", state)
    assert _decide(context, project, _edit(plans / "out" / "x.py")) is Accion.DENEGAR
    assert _decide(context, project, _edit(plans / "x.md")) is Accion.PERMITIR


@pytest.mark.parametrize(
    "layer", ["a rule of the project", "a build the project selects"]
)
def test_a_project_layer_does_not_open_a_link_in_the_plan_directory(
    state, project, layer
):
    """With a `.mag/` the gate decides reading by reading: each one follows the link."""
    plans = Path(mag_api.plan_directory())
    plans.mkdir()
    _link(plans / "out", project)
    if layer == "a rule of the project":
        _permissions(project / ".mag", ("bash", "nothing*", "deny"))
        context = _context(project, "plan", "bypass", state)
    else:
        (state / "prefs.toml").write_text(
            '[agent]\nmode = "plan"\npermission = "bypass"\n', encoding="utf-8"
        )
        _declare(state, "build", permission="bypass")
        (project / ".mag" / "prefs.toml").write_text(
            '[agent]\ndefinition = "build"\n', encoding="utf-8"
        )
        context = gate_ejecucion.leer_contexto(str(project))
    assert context.topes
    assert _decide(context, project, _edit(plans / "out" / "x.py")) is Accion.DENEGAR
    assert _decide(context, project, _edit(plans / "x.md")) is not Accion.DENEGAR


@pytest.mark.parametrize(
    "rule",
    [
        ("edit", "*.md", "deny"),
        ("edit", "*/plan/*", "deny"),
        ("external_directory", "*", "deny"),
        ("*", "*", "deny"),
    ],
)
@pytest.mark.parametrize("where", ["same_id", "state", "project"])
def test_what_the_user_denies_closes_the_plan_files_too(state, project, rule, where):
    if where == "same_id":
        _declare(state, "plan", rule, permission="bypass")
    else:
        _permissions(state if where == "state" else project / ".mag", rule)
        _declare(state, "plan", permission="bypass")
    plan = Path(mag_api.plan_directory()) / "next.md"
    context = _context(project, "plan")
    assert _decide(context, project, _edit(plan)) is Accion.DENEGAR


def test_a_rule_of_the_user_may_name_a_plan_file_from_the_project(state):
    _declare(state, "plan", ("edit", "plan/secret*", "deny"))
    context = _context(state, "plan")
    plans = Path(mag_api.plan_directory())
    assert _decide(context, state, _edit(plans / "secret.md")) is Accion.DENEGAR
    assert _decide(context, state, _edit(plans / "next.md")) is Accion.PERMITIR


def test_a_hook_comes_before_the_plan_files(state, project):
    (state / "hooks.toml").write_text('pre_tool = "deny"\n', encoding="utf-8")
    plan = Path(mag_api.plan_directory()) / "next.md"
    assert _decide(_context(project, "plan"), project, _edit(plan)) is Accion.DENEGAR
    (state / "hooks.toml").write_text('pre_tool = "ask"\n', encoding="utf-8")
    assert _decide(_context(project, "plan"), project, _edit(plan)) is Accion.CONFIRMAR


def test_no_other_agent_writes_the_plan_files(state, project):
    plan = Path(mag_api.plan_directory()) / "next.md"
    _declare(
        state,
        "drafter",
        ("edit", "*", "allow"),
        ("external_directory", "*", "allow"),
        brain="first",
        execution="plan",
        permission="bypass",
    )
    drafter = gate_ejecucion.leer_contexto(str(project), "drafter")
    explore = _context(project, "explore", "bypass", state)
    for context in (drafter, explore):
        assert context.plan_directory is None
        assert _decide(context, project, _edit(plan)) is Accion.DENEGAR


def test_a_bracket_in_the_state_folder_opens_no_other_folder():
    rules = [
        gate_ejecucion.Regla(**row)
        for table in agent_profiles.definiciones("first", "/home/x[ab]/plan")
        if table["name"] == "plan"
        for row in table["reglas"]
    ]
    for tool in ("edit", "external_directory"):
        inside = regla_ganadora(tuple(rules), tool, "/home/x[ab]/plan/a.md")
        other = regla_ganadora(tuple(rules), tool, "/home/xa/plan/a.md")
        assert inside is not None and inside.veredicto == "allow"
        assert other is None or other.veredicto == "deny"


def test_the_instruction_names_the_directory_of_the_gate(state, project):
    directory = _context(project, "plan").plan_directory
    assert directory == mag_api.plan_directory()
    assert gate_ejecucion.plan_context(directory) == (
        f"Create or update a plan file under the {directory} directory only when "
        "the user explicitly asks for a plan. For implementation, tell the user to "
        "switch to the build agent."
    )
    assert Path(directory).is_dir()
