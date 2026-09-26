"""Adaptadores: git diff real en repo temporal, checks con redacción, tareas."""

import shutil
import subprocess

import pytest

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
    cambiados = adapter.diferencias("HEAD", "")
    assert "b.py" in cambiados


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
