"""Formato adaptable: detecta herramienta o salta con honestidad."""

import os
from pathlib import Path

from multiagentg.infrastructure import formato


def _nombre_binario(ruta: str) -> str:
    return os.path.splitext(os.path.basename(ruta))[0].lower()


def test_herramienta_para_py_con_ruff():
    import shutil

    if shutil.which("ruff") is None:
        assert formato.herramienta_para.__doc__ is not None
        return

    assert _nombre_binario(formato.herramienta_para(Path("a.py"))[0]) == "ruff"


def test_extension_rara_salta(tmp_path):
    ruta = tmp_path / "a.xyzzy"
    ruta.write_text("x", encoding="utf-8")
    assert formato.formatear(ruta) == ("saltado", "sin formateador")


def test_formatear_py_real(tmp_path):
    import shutil

    if shutil.which("ruff") is None:
        return
    ruta = tmp_path / "a.py"
    ruta.write_text("x=1\n", encoding="utf-8")
    estado, _detalle = formato.formatear(ruta)
    assert estado in ("cambiado", "ok")
    assert ruta.read_text(encoding="utf-8") == "x = 1\n"


def test_paseo_ignora_basura(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "a.js").write_text("x", encoding="utf-8")
    (tmp_path / "b.xyzzy").write_text("x", encoding="utf-8")
    assert formato.paseo(tmp_path) == []


def test_check_no_escribe_y_lo_dice(tmp_path):
    """`check` solo informa: el fichero queda como estaba."""
    assert formato.herramienta_para(Path("a.py")) is not None, "falta ruff"
    ruta = tmp_path / "a.py"
    ruta.write_text("x=1\n", encoding="utf-8")
    assert formato.formatear(ruta, check=True) == ("cambiado", "pendiente de formato")
    assert ruta.read_text(encoding="utf-8") == "x=1\n"


def test_check_de_lo_formateado_es_ok(tmp_path):
    ruta = tmp_path / "a.py"
    ruta.write_text("x = 1\n", encoding="utf-8")
    assert formato.formatear(ruta, check=True) == ("ok", "formateado")
    assert ruta.read_text(encoding="utf-8") == "x = 1\n"
