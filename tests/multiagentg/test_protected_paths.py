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
from multiagentg.application.gate_rutas import formas_resueltas
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO
from multiagentg.domain.secret_files import (
    FOLDER,
    KINDS,
    PROTECTED,
    SECRET,
    Grant,
    is_protected_file,
)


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


def _link(link: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _asked(decision, kind: str) -> list[str]:
    assert decision.accion is Accion.CONFIRMAR
    return [grant.target for grant in decision.grants if grant.kind == kind]


@pytest.mark.parametrize(
    ("kind", "target", "path", "reached"),
    [
        (PROTECTED, "repo/.git/hooks", "way/pre-commit", ".git/hooks/pre-commit"),
        (PROTECTED, "repo/.git/hooks", "way/../config", ".git/config"),
        (SECRET, "away/.ssh", "way/known", "away/.ssh/known"),
        (SECRET, "away/.ssh/sub", "way/../known", "away/.ssh/known"),
        (FOLDER, "away/sub", "way/x", "away/sub"),
        (FOLDER, "away/sub", "way/../x", "away"),
    ],
)
def test_what_a_link_reaches_is_judged_and_named(
    tmp_path: Path, repo: str, kind: str, target: str, path: str, reached: str
) -> None:
    _link(Path(repo, "way"), tmp_path / target)
    for decision in (
        _edit(repo, path, _context()),
        decidir_comando(f"echo x > {path}", _context(), repo),
    ):
        assert any(named.endswith(reached) for named in _asked(decision, kind))


@pytest.mark.parametrize(
    "command",
    [
        "ln -s .git shortcut",
        "ln -s ../.github sub/shortcut",
        "ln -s . shortcut",
        "cp -s .mcp.json shortcut",
        "cmd /c mklink /J shortcut .vscode",
        "New-Item -ItemType Junction -Path shortcut -Target .claude",
    ],
)
def test_a_command_that_links_to_one_asks(repo: str, command: str) -> None:
    assert _asked(decidir_comando(command, _context(), repo), PROTECTED)


def test_a_link_between_ordinary_folders_is_made_unasked(repo: str) -> None:
    decision = decidir_comando("ln -s src shortcut", _context(), repo)
    assert PROTECTED not in {grant.kind for grant in decision.grants}


@pytest.mark.parametrize("path", ["way/../other/config", "my way/pre-commit"])
def test_a_link_is_followed_in_the_text_and_in_a_whole_word(
    tmp_path: Path, repo: str, path: str
) -> None:
    _link(Path(repo, "way"), tmp_path / "away" / "sub")
    _link(Path(repo, "other"), Path(repo, ".git"))
    _link(Path(repo, "my way"), Path(repo, ".git", "hooks"))
    assert _asked(decidir_comando(f'echo x > "{path}"', _context(), repo), PROTECTED)


def test_a_device_prefix_is_not_a_network_path() -> None:
    written = "\\\\?\\C:\\x\\.git\\config"
    found = formas_resueltas(written, (), None, literal=True)
    assert found == ("C:/x/.git/config",)


def test_a_link_to_outside_the_project_asks(tmp_path: Path, repo: str) -> None:
    command = f"ln -s {(tmp_path / 'away' / 'x').as_posix()} shortcut"
    assert _asked(decidir_comando(command, _context(), repo), FOLDER)


def test_every_folder_a_path_may_reach_is_asked(tmp_path: Path, repo: str) -> None:
    away = tmp_path / "away"
    _link(Path(repo, "way"), away / "sub")
    _link(away / "other", tmp_path / "first")
    _link(Path(repo, "other"), tmp_path / "second")
    decision = decidir_comando("echo x > way/../other/x", _context(), repo)
    asked = _asked(decision, FOLDER)
    for folder in ("first", "second"):
        assert any(named.endswith(folder) for named in asked)


def test_an_outside_link_is_asked_along_with_its_target(
    tmp_path: Path, repo: str
) -> None:
    Path(tmp_path, "away").mkdir()
    _link(tmp_path / "away" / "link", tmp_path / "target")
    path = "../away/link/x"
    for decision in (
        _edit(repo, path, _context()),
        decidir_comando(f"echo x > {path}", _context(), repo),
    ):
        asked = _asked(decision, FOLDER)
        for folder in ("away/link", "target"):
            assert any(named.endswith(folder) for named in asked)


def test_a_resolved_folder_with_brackets_is_asked(tmp_path: Path, repo: str) -> None:
    _link(Path(repo, "way"), tmp_path / "odd[1]")
    decision = decidir_comando("echo x > way/x", _context(), repo)
    assert any(named.endswith("odd[1]") for named in _asked(decision, FOLDER))


@pytest.mark.parametrize(
    "command",
    [
        "cp x/config .git/",
        "cp -r x/hooks .git/",
        "cp -r x/.vscode .",
        "mv x/tasks.json .vscode/",
        "tar -x -C .git",
        "unzip a.zip -d .vscode",
    ],
)
def test_a_copy_into_a_protected_place_asks(repo: str, command: str) -> None:
    assert _asked(decidir_comando(command, _context(), repo), PROTECTED)


@pytest.mark.parametrize(
    "command",
    [
        "cp src/a.py .",
        "cp -r src backup",
        "mv a.txt docs/",
        "tar -xf a.tar",
        "tar -x -C build -f a.tar",
        "unzip a.zip",
    ],
)
def test_an_ordinary_copy_is_made_unasked(repo: str, command: str) -> None:
    decision = decidir_comando(command, _context(), repo)
    assert PROTECTED not in {grant.kind for grant in decision.grants}
