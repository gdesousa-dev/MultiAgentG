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


def test_nombre_de_ambito_es_el_que_escribir_usa(tmp_path):
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "mi ámbito", "hola")
    # The rule keeps alphanumerics (unicode included) and `_-.`: only the
    # space is replaced, which is the name the file takes.
    assert bitacora.nombre_de_ambito("mi ámbito") == "mi_ámbito"
    assert (run / "mi_ámbito.log").exists()


def test_registros_filtra_por_ambito_y_ordena_por_tiempo(tmp_path):
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "hola", {"a": 1})
    bitacora.escribir(run, "ui", "mundo")
    todos = bitacora.registros(run)
    assert [r["mensaje"] for r in todos] == ["hola", "mundo"]
    assert todos[0]["extra"] == {"a": 1}
    solo_ui = bitacora.registros(run, "ui")
    assert [r["mensaje"] for r in solo_ui] == ["mundo"]


def test_registros_salta_las_lineas_que_no_son_json(tmp_path):
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "hola")
    with open(run / "server.log", "a", encoding="utf-8") as fh:
        fh.write('{"ts": "roto\n')
    assert [r["mensaje"] for r in bitacora.registros(run)] == ["hola"]


def test_limites_lee_los_defectos_de_iniciar():
    """The retention the report cites (5 MiB / 7 days) is what the code
    declares, and `limites` reads it from there instead of repeating it."""
    import inspect

    defectos = inspect.signature(bitacora.iniciar).parameters
    assert defectos["max_bytes"].default == 5 * 1024 * 1024
    assert defectos["max_dias"].default == 7
    assert bitacora.limites() == (5 * 1024 * 1024, 7)


def test_enmascarar_quita_la_clave_y_deja_el_tipo(tmp_path):
    import json

    from multiagentg.domain import secretos

    run = bitacora.iniciar(tmp_path)
    clave = "sk-ABCDEFGHIJKLMNOPQRSTUV"
    bitacora.escribir(run, "server", f"fallo al conectar: token {clave}")
    (linea,) = (run / "server.log").read_text(encoding="utf-8").splitlines()
    assert clave in linea
    limpia = bitacora.enmascarar(linea)
    assert clave not in limpia
    assert secretos.hallazgos(limpia) == ()
    registro = json.loads(limpia)
    assert registro["mensaje"] == "[redacted]"
    assert registro["extra"] == {"redaccion": [secretos.CLAVE_DE_PROVEEDOR]}
    assert registro["ts"] == json.loads(linea)["ts"]
    assert registro["ambito"] == "server"


def test_enmascarar_deja_la_linea_limpia_intacta(tmp_path):
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "ui", "mundo", {"a": 1})
    (linea,) = (run / "ui.log").read_text(encoding="utf-8").splitlines()
    assert bitacora.enmascarar(linea) == linea


def test_enmascarar_sustituye_una_linea_rota_con_clave():
    from multiagentg.domain import secretos

    rota = '{"ts": "2026-11-27T07:00:00+00:00", "mensaje": "sk-ABCDEFGHIJKLMNOPQRSTUV'
    limpia = bitacora.enmascarar(rota)
    assert "sk-ABCDEFGHIJKLMNOPQRSTUV" not in limpia
    assert secretos.hallazgos(limpia) == ()
    assert secretos.CLAVE_DE_PROVEEDOR in limpia


def test_export_masks_every_line_and_counts_them(tmp_path):
    import json
    import zipfile

    from multiagentg.domain import secretos

    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "arranque-ok")
    bitacora.escribir(run, "server", "token sk-ABCDEFGHIJKLMNOPQRSTUV")
    destino = tmp_path / "debug.zip"
    assert bitacora.exportar(tmp_path, destino) == destino
    with zipfile.ZipFile(destino) as zip:
        manifiesto = json.loads(zip.read("manifest.json"))
        contenido = zip.read(f"logs/{run.name}/server.log").decode("utf-8")
    assert manifiesto["lineas_enmascaradas"] == 1
    assert "arranque-ok" in contenido
    assert "sk-ABCDEFGHIJKLMNOPQRSTUV" not in contenido
    for linea in contenido.splitlines():
        assert secretos.hallazgos(linea) == ()


def test_export_filtra_por_arranque(tmp_path):
    import json
    import zipfile

    sello_viejo = "20000101T000000"
    viejo = bitacora.iniciar(tmp_path)
    bitacora.escribir(viejo, "server", "del-viejo")
    viejo.rename(tmp_path / "logs" / sello_viejo)
    nuevo = bitacora.iniciar(tmp_path)
    bitacora.escribir(nuevo, "server", "del-nuevo")
    destino = tmp_path / "solo-nuevo.zip"
    bitacora.exportar(tmp_path, destino, runs=[nuevo.name])
    with zipfile.ZipFile(destino) as zip:
        nombres = zip.namelist()
        assert f"logs/{nuevo.name}/server.log" in nombres
        assert f"logs/{sello_viejo}/server.log" not in nombres
        assert json.loads(zip.read("manifest.json"))["arranques"] == [nuevo.name]
