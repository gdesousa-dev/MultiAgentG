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


def test_script_suelto_delega_en_el_cli():
    ya_este = [x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]
    resultado = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "loop_post_pr.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={**os.environ, "PYTHONPATH": os.pathsep.join(ya_este)},
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "loop-post-pr" in resultado.stdout
