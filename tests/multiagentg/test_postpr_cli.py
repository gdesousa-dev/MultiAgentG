"""CLI loop-post-pr: ayuda, ronda ligera en repo temporal, exit codes."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.presentation import cli

REPO = Path(__file__).resolve().parents[2]


def test_help_menciona_loop_post_pr(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["loop-post-pr", "--help"])
    assert exc.value.code == 0
    assert "loop-post-pr" in capsys.readouterr().out


def test_ronda_ligera_imprime_informe(capsys, tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "n.md").write_text("hola\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    rc = cli.main(["loop-post-pr", "--repo", str(tmp_path), "--permitir-sucio"])
    assert rc in (0, 1)
    assert "loop/post-" in capsys.readouterr().out


def test_comando_foto_a_medida_para_otro_proyecto(capsys, tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "n.txt").write_text("hola\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    rc = cli.main(
        [
            "loop-post-pr",
            "--repo",
            str(tmp_path),
            "--permitir-sucio",
            "--comando-foto",
            "python -c print(1)",
        ]
    )
    assert rc == 0
    assert "foto-base: verde" in capsys.readouterr().out


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _repo_de_dos_commits(repo):
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "docs").mkdir()
    (repo / "docs" / "n.md").write_text("hola\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "cambio")


def _ronda(repo, *opciones):
    return cli.main(
        [
            "loop-post-pr",
            "--repo",
            str(repo),
            *opciones,
            "--permitir-sucio",
            "--comando-foto",
            "python -c print(1)",
        ]
    )


def test_base_y_head_reales_dan_un_diff_que_refleja_el_cambio(capsys, tmp_path):
    _repo_de_dos_commits(tmp_path)
    rc = _ronda(tmp_path, "--base", "HEAD~1", "--head", "HEAD")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "alcance: 2 ficheros" in salida
    assert "pyproject.toml" in salida and "src/a.py" in salida
    assert "5-config-deps" in salida


def test_mismo_commit_en_base_y_head_es_diff_vacio(capsys, tmp_path):
    _repo_de_dos_commits(tmp_path)
    rc = _ronda(tmp_path, "--base", "HEAD", "--head", "HEAD")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "alcance: 0 ficheros" in salida
    assert "5-config-deps" not in salida


def test_solo_base_compara_contra_la_rama_actual(capsys, tmp_path):
    _repo_de_dos_commits(tmp_path)
    rc = _ronda(tmp_path, "--base", "HEAD~1")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "alcance: 2 ficheros" in salida
    assert "HEAD~1...HEAD" in salida


def test_sin_refs_solo_mira_lo_no_commiteado(capsys, tmp_path):
    _repo_de_dos_commits(tmp_path)
    (tmp_path / "nuevo.py").write_text("y = 2\n", encoding="utf-8")
    rc = _ronda(tmp_path)
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "alcance: 1 fichero (cambios sin commitear)" in salida
    assert "nuevo.py" in salida


def test_ref_inexistente_es_error_claro_y_sale_con_codigo_distinto_de_cero(
    capsys, tmp_path
):
    _repo_de_dos_commits(tmp_path)
    rc = _ronda(tmp_path, "--base", "no-existe-esta-rama", "--head", "HEAD")
    salida = capsys.readouterr().out
    assert rc != 0
    assert "no-existe-esta-rama" in salida
    assert "foto-base" not in salida


def test_head_sin_base_es_error(capsys, tmp_path):
    _repo_de_dos_commits(tmp_path)
    rc = _ronda(tmp_path, "--head", "HEAD")
    salida = capsys.readouterr().out
    assert rc != 0
    assert "--base" in salida


def test_script_suelto_delega_en_el_cli():
    ya_este = [x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]
    resultado = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "loop_post_pr.py"), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        cwd=str(REPO),
        env={**os.environ, "PYTHONPATH": os.pathsep.join(ya_este)},
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "loop-post-pr" in resultado.stdout
