"""`automatico` asks before touching what runs by itself or instructs the agent.

No command of this file is run: each is only decided.
"""

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
    only_dangerous,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO
from multiagentg.domain.secret_files import KINDS, PROTECTED, Grant, is_protected_file


@pytest.fixture
def repo(tmp_path: Path) -> str:
    root = tmp_path / "repo"
    root.mkdir()
    return root.as_posix()


def _context(*granted: Grant, **changes) -> ContextoDePuerta:
    base = ContextoDePuerta(
        permiso=PermissionMode.AUTOMATICO,
        reglas=REGLAS_DEFECTO,
        builtin_profile="build",
        granted=granted,
    )
    return replace(base, **changes)


def _edit(repo: str, path: str, contexto: ContextoDePuerta):
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.LOW,
        contexto=only_dangerous(contexto),
        recurso=("edit", f"{repo}/{path}"),
        cwd=repo,
    )


@pytest.mark.parametrize(
    "path",
    [
        ".git/config",
        ".GIT\\hooks\\pre-commit",
        "sub/.git/hooks",
        ".vscode/tasks.json",
        ".vscode/settings.json",
        ".mcp.json",
        ".mag/hooks.toml",
        ".agents/agents/x.md",
        ".openhands/hooks.json",
        ".opencode/plugin/a.js",
        ".claude/settings.json",
        ".claude/agents/a.md",
        ".plugin/plugin.json",
        ".claude-plugin/plugin.json",
        ".github/workflows/ci.yml",
    ],
)
def test_a_file_that_runs_code_asks_to_be_written(repo: str, path: str) -> None:
    assert is_protected_file(path)
    decision = _edit(repo, path, _context())
    assert decision.accion is Accion.CONFIRMAR
    assert [grant.kind for grant in decision.grants] == [PROTECTED]


@pytest.mark.parametrize(
    "path",
    [
        "src/a.py",
        ".gitignore",
        ".vscode/extensions.json",
        ".github/ISSUE.md",
        ".claude/worktrees/x/src/a.py",
    ],
)
def test_ordinary_files_are_written_unasked(repo: str, path: str) -> None:
    assert _edit(repo, path, _context()).accion is Accion.PERMITIR


@pytest.mark.parametrize(
    "command",
    [
        "echo x > .git/hooks/pre-commit",
        "cp a.json .mcp.json",
        "cd .vscode && echo x > tasks.json",
        "mv a.yml .github/workflows/",
    ],
)
def test_a_command_that_names_one_asks(repo: str, command: str) -> None:
    decision = decidir_comando(command, _context(), repo)
    assert decision.accion is Accion.CONFIRMAR
    assert PROTECTED in {grant.kind for grant in decision.grants}


def test_always_is_one_file_and_bypass_does_not_ask(repo: str) -> None:
    asked = _edit(repo, ".mcp.json", _context()).grants
    assert PROTECTED in KINDS
    assert _edit(repo, ".mcp.json", _context(*asked)).accion is Accion.PERMITIR
    assert _edit(repo, ".git/config", _context(*asked)).accion is Accion.CONFIRMAR
    bypass = _context(permiso=PermissionMode.BYPASS)
    assert _edit(repo, ".git/config", bypass).accion is Accion.PERMITIR


def test_a_link_to_a_protected_folder_asks_too(repo: str) -> None:
    target = Path(repo, ".git", "hooks")
    target.mkdir(parents=True)
    link = Path(repo, "shortcut")
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)

    edited = _edit(repo, "shortcut/pre-commit", _context())
    run = decidir_comando("echo x > shortcut/pre-commit", _context(), repo)

    for decision in (edited, run):
        assert decision.accion is Accion.CONFIRMAR
        assert PROTECTED in {grant.kind for grant in decision.grants}
