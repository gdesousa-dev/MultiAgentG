"""Adaptadores: git diff real en repo temporal, checks con redacción, tareas."""

import shutil
import subprocess

import pytest

from multiagentg.application.postpr.puertos import DiffError
from multiagentg.infrastructure.postpr import checks, git_diff, tareas


def _repo_con_commit(tmp_path, ficheros):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    for nombre, contenido in ficheros.items():
        destino = tmp_path / nombre
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_lista_ficheros_nuevos_sin_commitear(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    adapter = git_diff.GitDiff(str(tmp_path))
    cambiados = adapter.diferencias("", "")
    assert "b.py" in cambiados


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _commit(repo, ficheros, mensaje):
    for nombre, contenido in ficheros.items():
        destino = repo / nombre
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", mensaje)


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_entre_refs_refleja_lo_que_cambio(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    _commit(tmp_path, {"a.py": "x = 2\n", "pyproject.toml": "[project]\n"}, "dos")
    adapter = git_diff.GitDiff(str(tmp_path))
    assert sorted(adapter.diferencias("HEAD~1", "HEAD")) == ["a.py", "pyproject.toml"]
    assert adapter.diferencias("HEAD", "HEAD") == []


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_compara_contra_el_punto_de_bifurcacion(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    _git(tmp_path, "branch", "-M", "principal")
    _git(tmp_path, "switch", "-c", "rama")
    _commit(tmp_path, {"solo_rama.py": "r = 1\n"}, "rama")
    _git(tmp_path, "switch", "principal")
    _commit(tmp_path, {"solo_principal.py": "p = 1\n"}, "principal")
    adapter = git_diff.GitDiff(str(tmp_path))
    assert adapter.diferencias("principal", "rama") == ["solo_rama.py"]


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_no_trunca_nombres_raros(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    _commit(tmp_path, {"con espacio.py": "1\n", "ñandú.py": "2\n"}, "raros")
    cambiados = git_diff.GitDiff(str(tmp_path)).diferencias("HEAD~1", "HEAD")
    assert sorted(cambiados) == ["con espacio.py", "ñandú.py"]


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_ref_inexistente_es_error_claro(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    with pytest.raises(DiffError, match="no-existe"):
        git_diff.GitDiff(str(tmp_path)).diferencias("no-existe", "HEAD")
    with pytest.raises(DiffError, match="tampoco"):
        git_diff.GitDiff(str(tmp_path)).diferencias("HEAD", "tampoco")


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_head_sin_base_es_error(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    with pytest.raises(DiffError, match="base"):
        git_diff.GitDiff(str(tmp_path)).diferencias("", "HEAD")


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_no_trata_una_ref_como_opcion(tmp_path):
    _repo_con_commit(tmp_path, {"a.py": "x = 1\n"})
    destino = tmp_path / "volcado.txt"
    with pytest.raises(DiffError):
        git_diff.GitDiff(str(tmp_path)).diferencias("--output=" + str(destino), "HEAD")
    assert not destino.exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="sin git no hay diff")
def test_git_diff_fuera_de_un_repo_es_error(tmp_path):
    with pytest.raises(DiffError, match="repositorio"):
        git_diff.GitDiff(str(tmp_path)).diferencias("", "")


def test_checks_redacta_tokens():
    ok, salida = checks.ProcesoChecks(timeout_seg=30).ejecutar(
        "eco", ["python", "-c", "print('token MAG_AUTH_TOKEN=abc123')"]
    )
    assert ok is True
    assert "abc123" not in salida


def test_checks_respeta_cwd(tmp_path):
    (tmp_path / "marca.txt").write_text("aqui\n", encoding="utf-8")
    ok, salida = checks.ProcesoChecks(timeout_seg=30, cwd=str(tmp_path)).ejecutar(
        "lee",
        ["python", "-c", "print(open('marca.txt', encoding='utf-8').read())"],
    )
    assert ok is True
    assert "aqui" in salida


def test_tareas_sin_gh_no_falla(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "PROBLEMAS.md").write_text("## P-099 · Algo\n", encoding="utf-8")
    items = tareas.EscanerTareas(str(tmp_path)).pendientes("revisar auth")
    assert any("P-099" in i for i in items)
    assert any("revisar auth" in i for i in items)


def test_tasks_read_problems_md_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "PROBLEMS.md").write_text(
        "# Open problems\n\n## P-101 · Something\n\n## P-102 · Other\n",
        encoding="utf-8",
    )
    items = tareas.EscanerTareas(str(tmp_path)).pendientes("")
    assert any("P-101" in i for i in items)
    assert any("P-102" in i for i in items)


def test_tasks_read_both_problem_files_and_keep_each_id_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "PROBLEMS.md").write_text(
        "## P-201 · Shared\n\n## P-202 · Only new\n", encoding="utf-8"
    )
    (tmp_path / "PROBLEMAS.md").write_text(
        "## P-201 · Compartido\n\n## P-203 · Solo viejo\n", encoding="utf-8"
    )
    items = tareas.EscanerTareas(str(tmp_path)).pendientes("")
    assert sum("P-201" in i for i in items) == 1
    assert any("P-202" in i for i in items)
    assert any("P-203" in i for i in items)
