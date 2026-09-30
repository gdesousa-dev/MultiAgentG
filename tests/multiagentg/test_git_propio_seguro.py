"""El git que lanza mag no ejecuta la config ni los hooks del repositorio.

El agente escribe en el repositorio en el que trabaja (su `.git/config` y
`.git/hooks`), y git ejecuta comandos que salen de ahí: `core.fsmonitor` con un
`git status`, `post-checkout` con un `git worktree add`. El git del servidor
vendido ya se lanza endurecido (P-077); este es el de mag: `/api/worktrees`,
`mag deshacer`, las reglas del proyecto y la ronda post-PR.
"""

import stat
import subprocess
from pathlib import Path

import pytest

from multiagentg.infrastructure import ops_historial
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.postpr.git_diff import GitDiff


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _script(ruta: Path, marca: Path) -> None:
    ruta.write_text(
        f"#!/bin/sh\necho x > '{marca.as_posix()}'\nexit 0\n", encoding="utf-8"
    )
    ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def repo_con_trampas(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "uno")
    marca_fsmonitor = tmp_path / "fsmonitor.marca"
    marca_hook = tmp_path / "hook.marca"
    _script(tmp_path / "fsmonitor.sh", marca_fsmonitor)
    _git(repo, "config", "core.fsmonitor", (tmp_path / "fsmonitor.sh").as_posix())
    _script(repo / ".git" / "hooks" / "post-checkout", marca_hook)
    # Control: las trampas están armadas (un git normal las dispara).
    _git(repo, "status", "--porcelain")
    assert marca_fsmonitor.exists(), "la trampa de fsmonitor no está armada"
    marca_fsmonitor.unlink()
    _git(repo, "checkout", "-q", "-b", "control")
    assert marca_hook.exists(), "la trampa del hook no está armada"
    marca_hook.unlink()
    _git(repo, "checkout", "-q", "main")
    marca_hook.unlink(missing_ok=True)
    marca_fsmonitor.unlink(missing_ok=True)
    return repo, marca_fsmonitor, marca_hook


def test_mag_deshacer_no_ejecuta_fsmonitor(repo_con_trampas):
    repo, marca_fsmonitor, _ = repo_con_trampas
    ops_historial._git(repo, "status", "--porcelain")
    assert not marca_fsmonitor.exists()


def test_los_worktrees_de_la_api_no_ejecutan_hooks(repo_con_trampas, tmp_path):
    repo, marca_fsmonitor, marca_hook = repo_con_trampas
    mag_api._git(repo, "worktree", "add", "-q", "-b", "rama", str(tmp_path / "wt"))
    assert (tmp_path / "wt" / "a.txt").exists()
    assert not marca_hook.exists()
    assert not marca_fsmonitor.exists()


def test_la_ronda_post_pr_no_ejecuta_fsmonitor(repo_con_trampas):
    repo, marca_fsmonitor, _ = repo_con_trampas
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    assert "a.txt" in GitDiff(str(repo)).diferencias("", "")
    assert not marca_fsmonitor.exists()
