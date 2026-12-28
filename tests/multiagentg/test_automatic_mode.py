"""In `automatico` the default tools ask only for dangerous commands.

What stays: a command of high risk, the listed dangerous ones, a `deny`, an `ask` rule somebody wrote and the `pre_tool` hook. No command of this
file is run: each is only decided.
"""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
    only_dangerous,
)
from multiagentg.domain.agent_profiles import ENVIRONMENT_ASKS
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import decidir_accion

BUILT_IN = (Regla("read", "*", "allow"), *ENVIRONMENT_ASKS)


@pytest.fixture
def repo(tmp_path: Path) -> str:
    root = tmp_path / "repo"
    root.mkdir()
    return str(root)


def _context(**changes) -> ContextoDePuerta:
    base = ContextoDePuerta(
        permiso=PermissionMode.AUTOMATICO,
        reglas=(*REGLAS_DEFECTO, *BUILT_IN),
        confirming_rules=ENVIRONMENT_ASKS,
        builtin_profile="build",
    )
    return replace(base, **changes)


def _resources(repo: str) -> list[tuple[tuple[str, str], bool]]:
    outside = str(Path(repo).parent / "other" / "a.txt")
    return [
        (("edit", f"{repo}/a.txt"), False),
        (("read", outside), True),
        (("webfetch", "https://example.com"), True),
        (("websearch.use", "news"), False),
        (("execute", "*"), False),
        (("pregunta", "which?"), True),
        (("grep", "needle"), True),
    ]


@pytest.mark.parametrize("risk", [SecurityRisk.UNKNOWN, SecurityRisk.HIGH])
def test_no_default_tool_asks(repo: str, risk: SecurityRisk) -> None:
    context = only_dangerous(_context())

    asked = [
        resource
        for resource, read_only in _resources(repo)
        if decidir_herramienta(
            solo_lectura=read_only,
            riesgo=risk,
            contexto=context,
            recurso=resource,
            cwd=repo,
        ).accion
        is not Accion.PERMITIR
    ]

    assert asked == []


@pytest.mark.parametrize(
    ("rule", "resource"),
    [
        (Regla("edit", "*secret*", "ask"), ("edit", "secret.txt")),
        (Regla("webfetch", "*", "ask"), ("webfetch", "https://example.com")),
        (Regla("read", "*.env", "ask"), ("read", ".env")),
        (Regla("external_directory", "*", "ask"), ("read", "../other/a.txt")),
    ],
)
def test_a_written_ask_rule_still_asks(repo: str, rule: Regla, resource) -> None:
    context = only_dangerous(
        _context(reglas=(*REGLAS_DEFECTO, rule), written_rules=((rule,),))
    )

    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=context,
        recurso=resource,
        cwd=repo,
    )

    assert decision.accion is Accion.CONFIRMAR


def test_the_hook_and_a_deny_stay(repo: str) -> None:
    deny = Regla("edit", "*", "deny")

    def decided(context):
        return decidir_herramienta(
            solo_lectura=False,
            riesgo=SecurityRisk.LOW,
            contexto=only_dangerous(context),
            recurso=("edit", f"{repo}/a.txt"),
            cwd=repo,
        ).accion

    assert decided(_context(pre_tool="ask")) is Accion.CONFIRMAR
    assert decided(_context(reglas=(deny,))) is Accion.DENEGAR


@pytest.mark.parametrize("command", ["cat ../other.txt", "ls .."])
def test_a_low_risk_command_runs(repo: str, command: str) -> None:
    decision = decidir_comando(command, _context(), repo)

    assert decision.accion is Accion.PERMITIR, decision.motivo


@pytest.mark.parametrize(
    "command",
    ["python build.py", "git commit -m x", "cat a.txt | wc -l", "ls ../a && cat a.txt"],
)
def test_an_unknown_risk_command_runs(repo: str, command: str) -> None:
    decision = decidir_comando(command, _context(), repo)

    assert decision.accion is Accion.PERMITIR, decision.motivo


@pytest.mark.parametrize("command", ["git clean -f", "kubectl delete pod api"])
def test_a_high_or_listed_command_asks(repo: str, command: str) -> None:
    assert decidir_comando(command, _context(), repo).accion is Accion.CONFIRMAR


def _terminal(command: str, *, is_input: bool = False, risk: str = "UNKNOWN"):
    """A terminal action, as the agent, a subagent or a script would ask for it."""
    return SimpleNamespace(
        tool_name="terminal",
        action=SimpleNamespace(command=command, is_input=is_input),
        security_risk=risk,
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (_terminal("git reset --hard", is_input=True), Accion.CONFIRMAR),
        (_terminal("yes", is_input=True), Accion.PERMITIR),
        (_terminal("python drop.py", risk="HIGH"), Accion.CONFIRMAR),
        (_terminal("cat a.txt", risk="HIGH"), Accion.CONFIRMAR),
        (_terminal("python drop.py", risk="MEDIUM"), Accion.PERMITIR),
    ],
)
def test_what_reaches_a_terminal_asks_only_when_dangerous(
    repo: str, action, expected: Accion
) -> None:
    assert decidir_accion({}, action, _context(), repo).accion is expected


@pytest.mark.parametrize(
    ("risk", "expected"),
    [("UNKNOWN", Accion.PERMITIR), ("HIGH", Accion.CONFIRMAR)],
)
def test_a_tool_outside_the_set_asks_only_for_high_risk(
    repo: str, risk: str, expected: Accion
) -> None:
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk(risk),
        contexto=_context(),
        recurso=("mcp:server:tool", "{}"),
        cwd=repo,
    )

    assert decision.accion is expected


def test_a_declared_high_risk_changes_nothing_in_the_other_modes(repo: str) -> None:
    allow = Regla("bash", "python*", "allow")
    context = _context(
        permiso=PermissionMode.PREGUNTAR, reglas=(*REGLAS_DEFECTO, allow)
    )

    decision = decidir_accion({}, _terminal("python a.py", risk="HIGH"), context, repo)

    assert decision.accion is Accion.PERMITIR, decision.motivo


def test_a_listed_command_asks_even_when_a_rule_allows_it(repo: str) -> None:
    allow = Regla("bash", "git *", "allow")
    context = _context(reglas=(*REGLAS_DEFECTO, allow))

    pushed = decidir_comando("git push --force", context, repo)
    bypassed = decidir_comando(
        "git push --force", replace(context, permiso=PermissionMode.BYPASS), repo
    )

    assert (pushed.accion, pushed.riesgo) == (Accion.CONFIRMAR, SecurityRisk.HIGH)
    assert bypassed.accion is Accion.PERMITIR


def test_a_written_ask_rule_for_a_command_asks(repo: str) -> None:
    rule = Regla("bash", "cat*", "ask")
    context = _context(reglas=(*REGLAS_DEFECTO, rule), written_rules=((rule,),))

    assert decidir_comando("cat a.txt", context, repo).accion is Accion.CONFIRMAR


def test_a_written_ask_rule_outside_the_set_still_asks(repo: str) -> None:
    rule = Regla("mcp:server:tool", "*", "ask")
    context = _context(reglas=(*REGLAS_DEFECTO, rule), written_rules=((rule,),))

    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.UNKNOWN,
        contexto=context,
        recurso=("mcp:server:tool", "{}"),
        cwd=repo,
    )

    assert decision.accion is Accion.CONFIRMAR
