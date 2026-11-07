"""Con el vendor cargado, `/` lleva a la interfaz cuando está construida (P-072).

La rama sin vendor redirigía `/` a la interfaz; la rama con vendor
servía en `/` el JSON de `/server_info` aunque hubiera interfaz, porque el
vendor no recibe `static_files_path` (su montaje no tiene el fallback de una
SPA) y la ruta `/` se registraba antes de montar la nuestra. Quien abría
`http://127.0.0.1:8082/` veía JSON en vez de la interfaz.

Se prueba en un proceso aparte con el vendor en la ruta (la suite no lo pone),
con dos apps en el mismo proceso: una con una interfaz construida (un
`index.html` en un directorio temporal) y otra sin ella.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server as a

base = Path(sys.argv[1])
construida = base / "ui"
construida.mkdir()
(construida / "index.html").write_text("<html>canvas</html>", encoding="utf-8")
vacia = base / "ui_vacia"
vacia.mkdir()
salida = {"vendor": a.VENDOR_AVAILABLE}


def arrancar(nombre, estaticos):
    datos = base / nombre
    return a.create_app(
        auth_token="t" * 32,
        conversations_path=datos / "conversations",
        workspace_path=datos / "workspace",
        static_files_path=estaticos,
    )


def ver(app):
    with TestClient(app, base_url="http://127.0.0.1") as c:
        raiz = c.get("/", follow_redirects=False)
        estatico = c.get("/static/")
        index_viejo = c.get("/static/index.html", follow_redirects=False)
        ruta_cliente = c.get("/static/conversation/abc")
        info = c.get("/server_info")
        return {
            "raiz": raiz.status_code,
            "destino": raiz.headers.get("location"),
            "raiz_json": raiz.json() if "json" in raiz.headers.get("content-type", "") else None,
            "estatico": estatico.status_code,
            "index_viejo": index_viejo.status_code,
            "index_viejo_destino": index_viejo.headers.get("location"),
            "ruta_cliente": ruta_cliente.status_code,
            "ruta_cliente_es_la_interfaz": "canvas" in ruta_cliente.text,
            "info": info.status_code,
            "info_titulo": info.json().get("title"),
        }


salida["con_ui"] = ver(arrancar("a", construida))
salida["sin_ui"] = ver(arrancar("b", None))
salida["ui_sin_index"] = ver(arrancar("c", vacia))
print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("raiz")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["OH_PERSISTENCE_DIR"] = str(base / "agente")
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_la_sonda_corre_con_el_vendor_de_verdad(sonda):
    assert sonda["vendor"] is True


def test_con_la_interfaz_construida_la_raiz_redirige_a_ella(sonda):
    assert sonda["con_ui"]["raiz"] == 302
    assert sonda["con_ui"]["destino"] == "/static/"
    assert sonda["con_ui"]["raiz_json"] is None


def test_la_interfaz_se_sirve_y_las_rutas_del_cliente_caen_en_ella(sonda):
    assert sonda["con_ui"]["estatico"] == 200
    assert sonda["con_ui"]["ruta_cliente"] == 200
    assert sonda["con_ui"]["ruta_cliente_es_la_interfaz"] is True


def test_static_index_html_lleva_a_static_porque_no_es_una_ruta_del_cliente(sonda):
    """El router del canvas cuelga de `/static`: en `/static/index.html` dice
    «No route matches URL» y la ventana queda vacía (medido en el navegador el
    2026-10-05). Los enlaces viejos a ese fichero aterrizan en `/static/`."""
    assert sonda["con_ui"]["index_viejo"] in (302, 307)
    assert sonda["con_ui"]["index_viejo_destino"] == "/static/"


def test_sin_interfaz_la_raiz_sigue_siendo_el_json_del_servidor(sonda):
    for caso in ("sin_ui", "ui_sin_index"):
        assert sonda[caso]["raiz"] == 200, caso
        assert sonda[caso]["destino"] is None, caso
        assert sonda[caso]["raiz_json"]["title"] == "MultiAgentG Agent Server", caso


def test_server_info_sigue_siendo_el_propio_con_y_sin_interfaz(sonda):
    for caso in ("con_ui", "sin_ui", "ui_sin_index"):
        assert sonda[caso]["info"] == 200, caso
        assert sonda[caso]["info_titulo"] == "MultiAgentG Agent Server", caso
