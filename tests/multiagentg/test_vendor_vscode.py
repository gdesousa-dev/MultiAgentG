"""El servidor VS Code del vendor no se arranca nunca desde `mag` (P-052).

`Config.enable_vscode` vale True por defecto. Sin binario, cada arranque
registraba «VSCode server binary not found» y «VSCode service failed to start»;
con el binario, el vendor lo lanza con `--host 0.0.0.0` y `create_subprocess_shell`
(contra la decisión cerrada de escuchar solo en 127.0.0.1) y usa la clave de
sesión como token de conexión, que `GET /api/vscode/url` devolvía en la URL.

`mag` fija `enable_vscode=False` sobre la config final, venga de donde venga
(la que construye, una que recibe ya hecha o la que pida el entorno con
`OH_ENABLE_VSCODE`). Se prueba en un proceso aparte con el vendor en la ruta (la
suite no lo pone): la config montada, el arranque real del servicio con su
registro y las rutas `/api/vscode/*`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FALLOS = ("binary not found", "failed to start")

SONDA = r"""
import json
import logging
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

base = Path(sys.argv[1])
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
salida = {"vendor": a.VENDOR_AVAILABLE}
avisos = []


class Captura(logging.Handler):
    def emit(self, record):
        avisos.append(record.getMessage())


for nombre in (
    "openhands.agent_server.api",
    "openhands.agent_server.vscode_service",
):
    logging.getLogger(nombre).addHandler(Captura())


def probar(nombre, **extra):
    datos = base / nombre
    app = a.create_app(
        auth_token=TOKEN,
        conversations_path=datos / "conversations",
        workspace_path=datos / "workspace",
        **extra,
    )
    from openhands.agent_server.config import get_default_config
    from openhands.agent_server.vscode_service import get_vscode_service

    with TestClient(app, base_url="http://127.0.0.1") as cliente:
        estado = cliente.get("/api/vscode/status", headers=SESION)
        url = cliente.get("/api/vscode/url", headers=SESION)
    salida[nombre] = {
        "config_montada": app.state.config.enable_vscode,
        "config_global": get_default_config().enable_vscode,
        "servicio": get_vscode_service() is not None,
        "estado": estado.status_code,
        "estado_json": estado.json(),
        "url": url.status_code,
        "url_cuerpo": url.text,
    }


probar("por_defecto")

from openhands.agent_server.config import Config

probar("config_hecha", config=Config(enable_vscode=True, session_api_keys=["x"]))

os.environ["OH_ENABLE_VSCODE"] = "true"
probar("entorno")
salida["avisos"] = [m for m in avisos if "VSCode" in m]
print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("vscode")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["OH_PERSISTENCE_DIR"] = str(base / "agente")
    entorno.pop("OH_ENABLE_VSCODE", None)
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


CASOS = ["por_defecto", "config_hecha", "entorno"]


def test_la_sonda_corre_con_el_vendor_de_verdad(sonda):
    assert sonda["vendor"] is True


@pytest.mark.parametrize("caso", CASOS)
def test_la_config_montada_lleva_vscode_apagado(sonda, caso):
    assert sonda[caso]["config_montada"] is False
    assert sonda[caso]["config_global"] is False


@pytest.mark.parametrize("caso", CASOS)
def test_el_vendor_no_construye_el_servicio_de_vscode(sonda, caso):
    assert sonda[caso]["servicio"] is False


@pytest.mark.parametrize("caso", CASOS)
def test_las_rutas_de_vscode_dicen_que_esta_desactivado(sonda, caso):
    assert sonda[caso]["estado"] == 200
    assert sonda[caso]["estado_json"]["enabled"] is False
    assert sonda[caso]["estado_json"]["running"] is False
    assert sonda[caso]["url"] == 503
    assert "tkn=" not in sonda[caso]["url_cuerpo"]


def test_el_arranque_no_avisa_de_que_vscode_falla(sonda):
    """Sin servicio no hay «binario no encontrado» ni «failed to start»."""
    fallos = [m for m in sonda["avisos"] if any(f in m for f in FALLOS)]
    assert fallos == []
    assert any("disabled" in m for m in sonda["avisos"]), sonda["avisos"]
