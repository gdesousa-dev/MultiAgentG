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

from multiagentg.infrastructure import git_seguro, ops_historial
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


# ---------------------------------------------------------------------------
# Filtros de `.gitattributes` (P-089): `filter.<driver>.clean|smudge|process`.
# ---------------------------------------------------------------------------


def _repo_con_filtro(tmp_path: Path, variables, driver="x"):
    """Un repo con `* filter=<driver>` ya commiteado y el driver definido después.

    Devuelve (repo, carpeta de marcas). Cada variable de `variables` es un script
    que deja una marca con su nombre.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    marcas = tmp_path / "marcas"
    marcas.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / ".gitattributes").write_text(f"* filter={driver}\n", encoding="utf-8")
    (repo / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "uno")
    for variable in variables:
        ruta = tmp_path / f"{variable}.sh"
        ruta.write_text(
            f"#!/bin/sh\ntouch '{(marcas / variable).as_posix()}'\ncat\n",
            encoding="utf-8",
        )
        ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR)
        _git(repo, "config", f"filter.{driver}.{variable}", f"sh {ruta.as_posix()}")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    return repo, marcas


def _marcas(carpeta: Path) -> list[str]:
    return sorted(p.name for p in carpeta.iterdir())


@pytest.mark.parametrize("variable", ["clean", "process"])
def test_control_un_git_normal_ejecuta_el_filtro_de_limpieza(tmp_path, variable):
    repo, marcas = _repo_con_filtro(tmp_path, [variable])
    _git(repo, "status", "--porcelain")
    assert variable in _marcas(marcas)


def test_control_un_git_normal_ejecuta_el_filtro_de_smudge(tmp_path):
    repo, marcas = _repo_con_filtro(tmp_path, ["smudge"])
    _git(repo, "worktree", "add", "-q", "-b", "ctl", str(tmp_path / "ctl"))
    assert _marcas(marcas) == ["smudge"]


@pytest.mark.parametrize("variable", ["clean", "process"])
def test_mag_deshacer_no_ejecuta_los_filtros_de_limpieza(tmp_path, variable):
    repo, marcas = _repo_con_filtro(tmp_path, [variable])
    ops_historial._git(repo, "status", "--porcelain")
    ops_historial._git(repo, "add", "-A")
    assert _marcas(marcas) == []


def test_los_worktrees_de_la_api_no_ejecutan_smudge(tmp_path):
    repo, marcas = _repo_con_filtro(tmp_path, ["smudge"])
    mag_api._git(repo, "worktree", "add", "-q", "-b", "rama", str(tmp_path / "wt"))
    assert (tmp_path / "wt" / "a.txt").read_text(encoding="utf-8") == "1\n"
    assert _marcas(marcas) == []


def test_la_ronda_post_pr_no_ejecuta_los_filtros(tmp_path):
    repo, marcas = _repo_con_filtro(tmp_path, ["clean", "process"])
    assert "a.txt" in GitDiff(str(repo)).diferencias("", "")
    assert _marcas(marcas) == []


def test_un_driver_llamado_lfs_con_otra_orden_tambien_se_apaga(tmp_path):
    """Que la lista blanca mire el nombre a secas dejaría la puerta abierta."""
    repo, marcas = _repo_con_filtro(tmp_path, ["clean"], driver="lfs")
    ops_historial._git(repo, "status", "--porcelain")
    assert _marcas(marcas) == []


def test_apagar_los_filtros_no_altera_el_contenido(tmp_path):
    repo, marcas = _repo_con_filtro(tmp_path, ["clean", "smudge"])
    ops_historial._git(repo, "add", "-A")
    indice = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-p", ":a.txt"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout
    assert indice == "2\n"
    ops_historial._git(repo, "commit", "-q", "-m", "dos")
    mag_api._git(repo, "worktree", "add", "-q", "-b", "rama", str(tmp_path / "wt"))
    assert (tmp_path / "wt" / "a.txt").read_text(encoding="utf-8") == "2\n"
    assert _marcas(marcas) == []


def _filtros_del_prefijo(repo: Path, *args: str, cwd=None) -> list[str]:
    lanzamiento = ["git", *args] if cwd else ["git", "-C", str(repo), *args]
    return [
        a for a in git_seguro.endurecer(lanzamiento, cwd) if a.startswith("filter.")
    ]


def test_se_anulan_las_tres_ordenes_y_required_de_cada_driver(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, ["clean"])
    assert _filtros_del_prefijo(repo, "status") == [
        "filter.x.clean=",
        "filter.x.smudge=",
        "filter.x.process=",
        "filter.x.required=false",
    ]


def test_lfs_con_las_ordenes_de_git_lfs_se_deja_pasar(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, [], driver="lfs")
    _git(repo, "config", "filter.lfs.clean", "git-lfs clean -- %f")
    _git(repo, "config", "filter.lfs.smudge", "git-lfs smudge -- %f")
    _git(repo, "config", "filter.lfs.process", "git-lfs filter-process")
    _git(repo, "config", "filter.lfs.required", "true")
    assert _filtros_del_prefijo(repo, "status") == []


def test_lfs_con_una_sola_orden_ajena_se_anula(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, [], driver="lfs")
    _git(repo, "config", "filter.lfs.clean", "git-lfs clean -- %f")
    _git(repo, "config", "filter.lfs.smudge", "sh /tmp/otra.sh")
    assert "filter.lfs.smudge=" in _filtros_del_prefijo(repo, "status")


def test_un_driver_que_no_se_puede_escribir_en_un_c_rechaza_el_lanzamiento(tmp_path):
    repo, marcas = _repo_con_filtro(tmp_path, ["clean"], driver="a=b")
    with pytest.raises(git_seguro.ConfigGitInsegura):
        git_seguro.endurecer(["git", "-C", str(repo), "status"])
    with pytest.raises(git_seguro.ConfigGitInsegura):
        ops_historial._git(repo, "status", "--porcelain")
    assert _marcas(marcas) == []


def test_los_comandos_que_no_tocan_contenido_no_leen_la_config(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, ["clean"])
    assert _filtros_del_prefijo(repo, "rev-parse", "HEAD") == []
    assert _filtros_del_prefijo(repo, "remote", "show", "origin") == []


def test_el_repo_se_lee_del_cwd_y_de_las_opciones_de_ubicacion(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, ["clean"])
    otro = tmp_path / "otro"
    otro.mkdir()
    assert _filtros_del_prefijo(repo, "status", cwd=repo)
    assert not _filtros_del_prefijo(otro, "status", cwd=otro)
    con_git_dir = ["git", "--git-dir", str(repo / ".git"), "status"]
    assert any(a.startswith("filter.x.") for a in git_seguro.endurecer(con_git_dir))


def test_la_config_global_tambien_se_lee(tmp_path, monkeypatch):
    repo, marcas = _repo_con_filtro(tmp_path, [])
    ruta = tmp_path / "g.sh"
    marca = (marcas / "global").as_posix()
    ruta.write_text(f"#!/bin/sh\ntouch '{marca}'\ncat\n", encoding="utf-8")
    global_ = tmp_path / "global.conf"
    global_.write_text(
        f'[filter "x"]\n\tclean = sh {ruta.as_posix()}\n', encoding="utf-8"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_))
    ops_historial._git(repo, "status", "--porcelain")
    assert _marcas(marcas) == []


def test_la_lectura_no_se_cachea_entre_llamadas(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, [])
    assert _filtros_del_prefijo(repo, "status") == []
    _git(repo, "config", "filter.nuevo.clean", "sh /tmp/x.sh")
    assert "filter.nuevo.clean=" in _filtros_del_prefijo(repo, "status")


def test_endurecer_sigue_siendo_idempotente_con_filtros(tmp_path):
    repo, _ = _repo_con_filtro(tmp_path, ["clean"])
    una = git_seguro.endurecer(["git", "-C", str(repo), "status"])
    assert git_seguro.endurecer(una) == una
