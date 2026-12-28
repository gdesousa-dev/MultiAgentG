"""El servidor vendido no ofrece la herramienta de navegador (P-028).

La herramienta exige el paquete `browser_use` y su Chromium, que el producto no
instala. Con ella registrada, el arranque dejaba `ModuleNotFoundError`, «Failed
to determine usability for tool 'browser_tool_set'» y «Tool preload service
failed to start», y el catálogo de herramientas y el de sub-agentes la seguían
anunciando. Decisión del dueño (2026-09-30): se retira del preset; la búsqueda
web sigue con Tavily.

Se prueba en un proceso aparte con cwd, HOME y estado vacíos, con el arranque
completo (lifespan incluido) y el registro de salida a la vista.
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
from openhands.sdk.tool.registry import is_tool_usable, list_registered_tools

base = Path(sys.argv[1])
datos = base / "datos"
espacio = datos / "ws"
espacio.mkdir(parents=True)
H = {"X-Session-API-Key": "t" * 32}
llm = {"model": "openai/prueba", "api_key": "k", "usage_id": "x"}
r = {}

app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
with TestClient(app, base_url="http://127.0.0.1") as c:
    r["herramientas"] = c.get("/api/tools/", headers=H).json()
    r["utilizables"] = c.get("/server_info").json()["usable_tools"]
    r["subagentes"] = [
        x["name"]
        for x in c.post(
            "/api/sub-agents",
            json={"load_user": False, "load_project": False},
            headers=H,
        ).json()["agents"]
    ]
    por_defecto = {
        "agent": {
            "llm": llm,
            "tools": [{"name": n} for n in ("terminal", "file_editor", "task_tracker")],
        },
        "workspace": {"working_dir": str(espacio)},
    }
    con_ajustes = {
        "agent_settings": {"agent_kind": "openhands", "llm": llm},
        "workspace": {"working_dir": str(espacio)},
    }
    r["conversaciones"] = {}
    for clave, cuerpo in (("agente", por_defecto), ("ajustes", con_ajustes)):
        p = c.post("/api/conversations", json=cuerpo, headers=H)
        assert p.status_code == 201, p.text
        ver = c.get("/api/conversations/" + p.json()["id"], headers=H).json()
        r["conversaciones"][clave] = [t["name"] for t in ver["agent"]["tools"]]

r["registradas"] = list_registered_tools()
r["navegador_utilizable"] = is_tool_usable("browser_tool_set")
r["paquete_importado"] = "openhands.tools.browser_use" in sys.modules
print("RESULTADO " + json.dumps(r))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("navegador")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    # The shipped subagents exist only with a brain to run on.
    estado = base / "estado"
    estado.mkdir()
    (estado / "brains.toml").write_text(
        'default_profile = "b"\n[[profiles]]\nname = "b"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "m"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    entorno = dict(os.environ)
    entorno["MULTIAGENTG_HOME"] = str(estado)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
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
    registro = resultado.stdout + resultado.stderr
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, registro
    datos = json.loads(lineas[-1][len("RESULTADO ") :])
    datos["registro"] = registro
    return datos


def test_el_arranque_no_deja_errores_de_navegador(sonda):
    registro = sonda["registro"]
    for texto in (
        "browser_use",
        "browser_tool_set",
        "Error preloading",
        "Tool preload service failed",
        "Failed to determine usability",
    ):
        assert texto not in registro, texto


def test_el_paquete_del_navegador_no_se_importa(sonda):
    assert sonda["paquete_importado"] is False


def test_ni_el_catalogo_de_herramientas_ni_el_servidor_lo_anuncian(sonda):
    assert "browser_tool_set" not in sonda["herramientas"]
    assert "browser_tool_set" not in sonda["registradas"]
    assert "browser_tool_set" not in sonda["utilizables"]
    assert sonda["navegador_utilizable"] is False
    assert "terminal" in sonda["herramientas"]


def test_no_hay_sub_agente_que_dependa_del_navegador(sonda):
    assert "web-researcher" not in sonda["subagentes"]
    assert {"explore", "general"} <= set(sonda["subagentes"])


def test_las_conversaciones_no_llevan_el_navegador(sonda):
    herramientas = sonda["conversaciones"]
    for creada in (herramientas["agente"], herramientas["ajustes"]):
        assert creada[:3] == ["terminal", "file_editor", "task_tracker"]
        assert "browser_tool_set" not in creada
