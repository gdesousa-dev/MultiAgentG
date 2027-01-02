"""`mag carpeta añadir`: write the external_directory rule for a folder (row 20)."""

import os
import tomllib
from pathlib import Path

from multiagentg.presentation import cli


def _esperada(carpeta: Path) -> dict:
    return {
        "herramienta": "external_directory",
        "patron": str(carpeta.resolve()).replace(os.sep, "/") + "/*",
        "veredicto": "allow",
    }


def test_anadir_escribe_la_regla(capsys, tmp_path):
    carpeta = tmp_path / "documentos"
    carpeta.mkdir()
    estado = tmp_path / "estado"
    assert (
        cli.main(["carpeta", "--state-dir", str(estado), "añadir", str(carpeta)]) == 0
    )
    doc = tomllib.loads((estado / "permisos.toml").read_text(encoding="utf-8"))
    assert _esperada(carpeta) in doc["reglas"]


def test_anadir_dos_veces_escribe_una(capsys, tmp_path):
    carpeta = tmp_path / "documentos"
    carpeta.mkdir()
    estado = tmp_path / "estado"
    argv = ["carpeta", "--state-dir", str(estado), "añadir", str(carpeta)]
    assert cli.main(argv) == 0
    assert cli.main(argv) == 0
    assert "ya estaba" in capsys.readouterr().out
    doc = tomllib.loads((estado / "permisos.toml").read_text(encoding="utf-8"))
    assert doc["reglas"].count(_esperada(carpeta)) == 1


def test_ruta_que_no_existe_es_1(capsys, tmp_path):
    estado = tmp_path / "estado"
    assert (
        cli.main(
            ["carpeta", "--state-dir", str(estado), "añadir", str(tmp_path / "nope")]
        )
        == 1
    )
    assert not (estado / "permisos.toml").exists()


def test_ruta_relativa_se_resuelve_desde_cwd(capsys, tmp_path, monkeypatch):
    sub = tmp_path / "sub"
    sub.mkdir()
    monkeypatch.chdir(tmp_path)
    estado = tmp_path / "estado"
    assert cli.main(["carpeta", "--state-dir", str(estado), "añadir", "sub"]) == 0
    doc = tomllib.loads((estado / "permisos.toml").read_text(encoding="utf-8"))
    assert _esperada(sub) in doc["reglas"]


def test_anade_a_las_reglas_que_ya_existen(capsys, tmp_path):
    carpeta = tmp_path / "documentos"
    carpeta.mkdir()
    estado = tmp_path / "estado"
    estado.mkdir()
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "read"\npatron = "*.xliff"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    assert (
        cli.main(["carpeta", "--state-dir", str(estado), "añadir", str(carpeta)]) == 0
    )
    doc = tomllib.loads((estado / "permisos.toml").read_text(encoding="utf-8"))
    assert _esperada(carpeta) in doc["reglas"]
    assert any(r.get("herramienta") == "read" for r in doc["reglas"])
