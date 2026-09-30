"""Undo total sobre el repo: congela y restaura de verdad."""

import subprocess

import pytest

from multiagentg.infrastructure import ops_historial as ops


def _repo(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    return tmp_path


def test_instantanea_y_deshacer_restauran(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("v1b\n", encoding="utf-8")
    ref = ops.instantanea(repo, "antes-del-cambio")
    (repo / "a.txt").write_text("v2-rota\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("basura\n", encoding="utf-8")
    assert ops.deshacer(repo, ref) == ref
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1b\n"
    assert not (repo / "nuevo.txt").exists()


def test_arbol_limpio_es_error_claro(tmp_path):
    with pytest.raises(ops.OpsError, match="nada que congelar"):
        ops.instantanea(_repo(tmp_path), "vacio")


def test_lista_solo_lo_nuestro(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("cambio\n", encoding="utf-8")
    ops.instantanea(repo, "uno")
    subprocess.run(
        ["git", "stash", "push", "-m", "ajeno"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    refs = [r for r, _m in ops.lista(repo)]
    assert len(refs) == 1


def test_ref_mala_es_error(tmp_path):
    with pytest.raises(ops.OpsError):
        ops.deshacer(_repo(tmp_path), "main")


def test_ref_inexistente_no_toca_el_arbol(tmp_path):
    """Una referencia con forma válida pero sin instantánea no destruye nada."""
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("trabajo sin commit\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("sin seguimiento\n", encoding="utf-8")
    with pytest.raises(ops.OpsError):
        ops.deshacer(repo, "stash@{99}")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "trabajo sin commit\n"
    assert (repo / "nuevo.txt").read_text(encoding="utf-8") == "sin seguimiento\n"
