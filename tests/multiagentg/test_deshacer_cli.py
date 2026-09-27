"""CLI deshacer: foto, lista y restore en repo temporal."""

import subprocess

from multiagentg.presentation import cli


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


def test_deshacer_foto_lista_y_restore(capsys, tmp_path):
    repo = str(_repo(tmp_path))
    (tmp_path / "a.txt").write_text("cambio\n", encoding="utf-8")
    assert cli.main(["deshacer", "--repo", repo, "--foto", "t1"]) == 0
    assert "congelado" in capsys.readouterr().out
    assert cli.main(["deshacer", "--repo", repo, "--listar"]) == 0
    assert "t1" in capsys.readouterr().out
    (tmp_path / "a.txt").write_text("roto\n", encoding="utf-8")
    assert cli.main(["deshacer", "--repo", repo, "--volver", "stash@{0}"]) == 0
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "cambio\n"
