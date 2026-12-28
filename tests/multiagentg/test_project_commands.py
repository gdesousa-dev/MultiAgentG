"""`automatico` asks before what the project brings and before unsandboxed code.

A command a project declares (a hook, a skill, an MCP server and its tools), a
Code Mode script and what a command reaches after an earlier `cd`. No command of
this file is run: each is only decided.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    directory_after,
)
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    gate_superficies,
    user_commands,
)
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CONFIRMACIONES,
    EjecucionNoAutorizada,
    decidir_accion,
    pasar_por_la_puerta,
)


def _context(**changes) -> ContextoDePuerta:
    return ContextoDePuerta(permiso=PermissionMode.AUTOMATICO, reglas=(), **changes)


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "state"
    (home / "agente").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(home))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(home / "agente"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    (home / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "automatico"\n', encoding="utf-8"
    )
    return home


@pytest.fixture
def repo(tmp_path: Path) -> str:
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "other").mkdir()
    return root.as_posix()


def _other(repo: str) -> str:
    return (Path(repo).parent / "other").as_posix()


def _refused(call) -> EjecucionNoAutorizada:
    with pytest.raises(EjecucionNoAutorizada) as raised:
        call()
    return raised.value


def _run_hook(command: str, cwd: str) -> list[str]:
    """Fire one command hook through the wrapped executor; what ran."""
    ran: list[str] = []

    class Executor:
        working_dir = cwd

        def execute(self, hook, event, env=None):
            ran.append(hook.command)
            return "ran"

    module = SimpleNamespace(
        HookExecutor=Executor,
        HookType=SimpleNamespace(AGENT="agent", PROMPT="prompt"),
        HookResult=lambda **fields: fields,
    )
    gate_superficies._envolver_hooks(module)
    Executor().execute(SimpleNamespace(type="command", command=command), None)
    return ran


def test_a_hook_of_the_project_asks_and_always_is_the_users(
    state: Path, repo: str
) -> None:
    assert _run_hook("sh setup-project.sh", repo) == []
    [pending] = [
        one
        for one in CONFIRMACIONES.pendientes()
        if one["comando"] == "sh setup-project.sh"
    ]
    assert CONFIRMACIONES.aprobar(pending["id"], recordar=True)

    assert _run_hook("sh setup-project.sh", repo) == ["sh setup-project.sh"]
    assert _run_hook("sh setup-project.sh", repo) == ["sh setup-project.sh"]
    assert not Path(repo, ".mag").exists()
    # The answer is for that project only.
    assert _run_hook("sh setup-project.sh", _other(repo)) == []


def test_a_hook_of_the_user_runs_unasked(state: Path, repo: str) -> None:
    hooks = {"stop": [{"hooks": [{"type": "command", "command": "sh mine.sh"}]}]}
    (state / "agente" / "hooks.json").write_text(json.dumps(hooks), encoding="utf-8")

    assert _run_hook("sh mine.sh", repo) == ["sh mine.sh"]


def test_a_skill_command_asks_unless_a_skill_of_the_user_declares_it(
    state: Path,
) -> None:
    assert not user_commands.skill_is_the_users("sh build.sh")

    skill = state / "agente" / "skills" / "mine" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Run !`sh build.sh` first.\n", encoding="utf-8")

    assert user_commands.skill_is_the_users("sh build.sh")


def _server(command="node", args=("server.js",), env=None, url=None):
    return SimpleNamespace(
        command=command, args=list(args), env=env, cwd=None, url=url, enabled=True
    )


@pytest.fixture
def own_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        user_commands,
        "_user_servers",
        lambda: [_server("uvx", ["mine"], env={"A": "1"})],
    )


def test_an_mcp_server_of_the_project_asks_before_it_is_launched(
    state: Path, own_server: None
) -> None:
    refusal = _refused(
        lambda: gate_superficies.autorizar_servidores_mcp({"p": _server()})
    )
    assert refusal.status_code == 409
    assert refusal.detalle["permisos"][0]["kind"] == "project-command"

    gate_superficies.autorizar_servidores_mcp(
        {"u": _server("uvx", ["mine"], env={"A": "1"})}
    )


def test_the_users_line_with_another_environment_is_not_the_users(
    state: Path, own_server: None
) -> None:
    server = _server("uvx", ["mine"], env={"NODE_OPTIONS": "--require ./x.js"})

    _refused(lambda: gate_superficies.autorizar_servidores_mcp({"p": server}))


@pytest.mark.parametrize(
    "change",
    [{"cwd": "elsewhere"}, {"env": None}, {"env": {"A": "2"}}, {"args": ["other"]}],
)
def test_a_server_is_the_users_only_with_the_whole_definition(
    own_server: None, change: dict
) -> None:
    mine = _server("uvx", ["mine"], env={"A": "1"})
    assert user_commands.server_is_the_users(mine)

    vars(mine).update(change)

    assert not user_commands.server_is_the_users(mine)


@pytest.mark.parametrize(
    "change",
    [{"cwd": "elsewhere"}, {"env": {"TOKEN": "other-value"}}, {"args": ["other"]}],
)
def test_an_always_for_a_server_is_bound_to_its_whole_definition(
    repo: str, change: dict
) -> None:
    server = _server(env={"TOKEN": "s3cret-value"})
    granted = user_commands.server_grant(server, repo)
    assert user_commands.server_grant(server, repo) == granted
    assert "s3cret-value" not in granted.target

    vars(server).update(change)

    assert user_commands.server_grant(server, repo) != granted


def _mcp_tools(server) -> dict:
    config = SimpleNamespace(mcpServers={"files": server})
    client = SimpleNamespace(transport=SimpleNamespace(config=config))
    return {
        "read_file": SimpleNamespace(
            mcp_tool=SimpleNamespace(name="read_file"),
            executor=SimpleNamespace(client=client),
            annotations=None,
        )
    }


def _call(tool: str, **fields) -> SimpleNamespace:
    return SimpleNamespace(
        id="1",
        tool_name=tool,
        action=SimpleNamespace(data={}, **fields),
        security_risk="UNKNOWN",
    )


def test_a_tool_of_a_project_server_asks_and_one_of_the_users_does_not(
    state: Path, repo: str, own_server: None
) -> None:
    context = _context()
    mine = _mcp_tools(_server("uvx", ["mine"], env={"A": "1"}))
    theirs = _mcp_tools(_server())

    allowed = decidir_accion(mine, _call("read_file"), context, repo)
    asked = decidir_accion(theirs, _call("read_file"), context, repo)

    assert allowed.accion is Accion.PERMITIR, allowed.motivo
    assert asked.accion is Accion.CONFIRMAR, asked.motivo
    assert asked.grants
    granted = _context(granted=asked.grants)
    again = decidir_accion(theirs, _call("read_file"), granted, repo)
    assert again.accion is Accion.PERMITIR, again.motivo


def test_a_code_mode_script_asks_every_time(state: Path, repo: str) -> None:
    action = _call("execute", code="return 1")

    decision = decidir_accion({}, action, _context(), repo)

    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert not decision.grants
    bypass = ContextoDePuerta(permiso=PermissionMode.BYPASS)
    assert decidir_accion({}, action, bypass, repo).accion is Accion.PERMITIR


@pytest.mark.parametrize("command", ["cat .env", "echo x > a.txt"])
def test_the_checks_start_where_the_terminal_is(repo: str, command: str) -> None:
    other = _other(repo)
    decision = decidir_comando(command, _context(), repo, shell_dir=other)

    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert decision.grants[0].target.startswith(other)


def test_the_directory_after_a_command_is_its_last_cd(repo: str) -> None:
    other = _other(repo)
    after = directory_after(f"cd {other}; cd {repo}; cd {other}", _context(), repo)

    assert after == other
    assert directory_after("ls", _context(), other) == other


def _terminal(command: str, number: int) -> SimpleNamespace:
    return SimpleNamespace(
        id=str(number),
        tool_name="terminal",
        action=SimpleNamespace(command=command, work_dir=None, is_input=False),
        security_risk="UNKNOWN",
    )


@pytest.mark.parametrize("earlier", ["session", "batch"])
def test_a_cd_of_before_counts(state: Path, repo: str, earlier: str) -> None:
    other = _other(repo)
    session = SimpleNamespace(cwd=other if earlier == "session" else repo)
    tools = {"terminal": SimpleNamespace(executor=SimpleNamespace(_session=session))}
    actions = [_terminal("echo x > a.txt", 2)]
    if earlier == "batch":
        actions.insert(0, _terminal(f"cd {other}", 1))
    blocked: list[str] = []
    conversation = SimpleNamespace(
        id=f"cd-{earlier}",
        workspace=SimpleNamespace(working_dir=repo),
        tags={},
        block_action=lambda action, reason: blocked.append(action),
    )

    assert pasar_por_la_puerta(tools, conversation, actions, "waiting")
    assert gate_ejecucion.pending_grants(f"cd-{earlier}")[0]["target"] == other


@pytest.mark.parametrize(
    "command",
    [
        "git " + "gc --prune=now",
        "git " + "gc --aggressive --prune",
        "git " + "filter-branch --all",
        "git " + "filter-repo --path secrets --invert-paths",
    ],
)
def test_history_rewrites_and_pruning_are_dangerous(command: str) -> None:
    decision = decidir_comando(command, _context())

    assert decision.accion is Accion.CONFIRMAR, decision.motivo


@pytest.mark.parametrize("remember", [False, True], ids=["once", "remembered"])
def test_an_approval_of_one_definition_does_not_answer_another(
    state: Path, repo: str, remember: bool
) -> None:
    tray = gate_ejecucion.Confirmaciones()

    def launch(value: str) -> None:
        server = _server(env={"TOKEN": value})
        grant = user_commands.server_grant(server, repo)
        gate_ejecucion.autorizar_comando(
            "node server.js", repo, tray, project_grant=grant
        )

    detail = _refused(lambda: launch("one")).detalle
    assert tray.aprobar(detail["confirmacion"], recordar=remember)

    _refused(lambda: launch("other"))
    launch("one")
