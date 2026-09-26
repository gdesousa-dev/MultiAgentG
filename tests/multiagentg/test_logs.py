"""Logs por arranque: un fichero por ámbito, rotación y limpieza."""

from multiagentg.infrastructure.logs import bitacora


def test_escribe_y_lee_cola(tmp_path):
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "hola", {"a": 1})
    bitacora.escribir(run, "ui", "mundo")
    cola = bitacora.cola(run, lineas=10)
    assert "hola" in cola and "mundo" in cola


def test_rota_por_tamano(tmp_path):
    run = bitacora.iniciar(tmp_path, max_bytes=100)
    bitacora.escribir(run, "server", "x" * 200)
    bitacora.escribir(run, "server", "nuevo")
    cola = bitacora.cola(run, lineas=50)
    assert "nuevo" in cola
    assert "x" * 200 not in cola


def test_limpia_arranques_viejos(tmp_path):
    import os
    import time
    from datetime import datetime

    viejo = tmp_path / "logs" / "20000101"
    viejo.mkdir(parents=True)
    (viejo / "main.log").write_text("viejo\n", encoding="utf-8")
    viejo_mtime = time.mktime(datetime(2000, 1, 2).timetuple())
    os.utime(viejo / "main.log", (viejo_mtime, viejo_mtime))
    os.utime(viejo, (viejo_mtime, viejo_mtime))
    bitacora.iniciar(tmp_path, max_dias=7)
    assert not (viejo / "main.log").exists()


def test_export_zip_lleva_manifiesto(tmp_path):
    import zipfile

    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "hola")
    destino = tmp_path / "debug.zip"
    assert bitacora.exportar(tmp_path, destino) == destino
    nombres = zipfile.ZipFile(destino).namelist()
    assert "manifest.json" in nombres
    assert any(n.endswith("server.log") for n in nombres)
