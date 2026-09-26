"""CLI loop-post-pr: ayuda, ronda ligera en repo temporal, exit codes."""

import subprocess

import pytest

from multiagentg.presentation import cli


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
