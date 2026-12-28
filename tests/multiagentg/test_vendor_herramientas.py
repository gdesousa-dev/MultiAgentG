"""Una herramienta que el servidor no registra no rompe la conversación (P-051).

Antes, una conversación con `tools=[terminal, browser_tool_set]` respondía 201 y
fallaba en el primer mensaje con `KeyError "ToolDefinition 'browser_tool_set' is
not registered"`: la API no valida los nombres al crearla, y el navegador del
agente se retiró del producto (P-028) aunque hay perfiles y conversaciones
guardadas que lo nombran. Ahora la herramienta no registrada se ignora y se
avisa en el log, se pida como se pida: con `agent`, con un perfil de agente
guardado o reanudando desde disco una conversación que ya la nombraba.

Se prueba de extremo a extremo en un proceso aparte, con el vendor en la ruta
(la suite no lo pone) y un modelo falso: un servidor HTTP compatible con OpenAI
que siempre contesta «hecho». El agente real resuelve sus herramientas al
atender el primer mensaje, que es donde estaba el fallo.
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
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
FINALES = ("finished", "error", "stuck", "waiting_for_confirmation")
salida = {}
avisos = []


class Captura(logging.Handler):
    def emit(self, record):
        avisos.append(record.getMessage())


logging.getLogger("multiagentg.agent_server").addHandler(Captura())


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        cuerpo = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hecho"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{servidor.server_address[1]}/v1"


def cliente():
    app = a.create_app(
        auth_token=TOKEN,
        conversations_path=datos / "conversations",
        workspace_path=datos / "workspace",
    )
    # Un 500 del servidor llega como 500 y no como excepción en la sonda.
    return TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )


def mensaje(texto):
    return {"role": "user", "content": [{"type": "text", "text": texto}], "run": True}


def esperar(cliente, cid, minimo_respuestas):
    info = {}
    for _ in range(90 * 4):
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        eventos = cliente.get(
            f"/api/conversations/{cid}/events/search", headers=SESION
        ).json()["items"]
        respuestas = [
            e for e in eventos if e.get("kind") == "MessageEvent" and e.get("source") == "agent"
        ]
        if info["execution_status"] in FINALES and len(respuestas) >= minimo_respuestas:
            break
    errores = [e for e in eventos if "Error" in str(e.get("kind"))]
    return {
        "estado": info["execution_status"],
        "respuestas": len(respuestas),
        "errores": len(errores),
        "herramientas": [t["name"] for t in info["agent"]["tools"]],
    }


LLM = {
    "model": "openai/falso",
    "base_url": URL_LLM,
    "api_key": "x",
    "usage_id": "agent",
}


def crear(cliente, herramientas):
    cuerpo = {
        "agent": {"llm": LLM, "tools": [{"name": nombre} for nombre in herramientas]},
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": mensaje("hola"),
    }
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    if r.status_code != 201:
        return r.status_code, None
    return r.status_code, r.json()["id"]


def crear_con_perfil(cliente, herramientas):
    # Un perfil de agente guardado: el vendor lo resuelve ya dentro de start.
    guardado = cliente.post(
        "/api/profiles/modelo",
        headers=SESION,
        json={"llm": LLM, "include_secrets": True},
    )
    assert guardado.status_code == 201, guardado.text
    perfil = cliente.post(
        "/api/agent-profiles/agente",
        headers=SESION,
        json={
            "agent_kind": "openhands",
            "llm_profile_ref": "modelo",
            "tools": [{"name": nombre} for nombre in herramientas],
        },
    )
    assert perfil.status_code == 201, perfil.text
    ident = cliente.get("/api/agent-profiles/agente", headers=SESION).json()["profile"]
    cuerpo = {
        "agent_profile_id": ident["id"],
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": mensaje("hola"),
    }
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    if r.status_code != 201:
        return r.status_code, None
    return r.status_code, r.json()["id"]


def caso(clave, cliente, herramientas, con_perfil=False):
    antes = len(avisos)
    hacer = crear_con_perfil if con_perfil else crear
    codigo, cid = hacer(cliente, herramientas)
    salida[clave] = {"crear": codigo}
    if cid is not None:
        salida[clave].update(esperar(cliente, cid, 1))
    salida[clave]["avisos"] = avisos[antes:]
    return cid


with cliente() as c:
    caso("correcta", c, ["terminal", "file_editor"])
    cid = caso("navegador", c, ["terminal", "browser_tool_set"])
    caso("mal_escrita", c, ["terminal", "terminl"])
    caso("perfil", c, ["terminal", "browser_tool_set"], con_perfil=True)

# Reanudar desde disco, con un servidor nuevo, la conversación que nombra el navegador.
if cid is not None:
    with cliente() as c:
        antes = len(avisos)
        r = c.post(
            f"/api/conversations/{cid}/events", headers=SESION, json=mensaje("otra vez")
        )
        salida["reanudada"] = {"mensaje": r.status_code, **esperar(c, cid, 2)}
        salida["reanudada"]["avisos"] = avisos[antes:]

from openhands.sdk.agent import base

# Se montaron dos apps en este proceso: el enganche no se envolvió dos veces.
capas = []
capa = base.resolve_tool
while capa is not None:
    capas.append(capa.__code__)
    capa = getattr(capa, "__wrapped__", None)
salida["envuelto_una_vez"] = len(capas) == len(set(capas))
print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("herramientas")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    # El vendor no guarda en disco la clave del modelo: al reanudar, el cliente
    # del modelo la toma del entorno.
    entorno["OPENAI_API_KEY"] = "x"
    entorno.pop("OH_PERSISTENCE_DIR", None)
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base / "datos")],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_una_conversacion_con_el_navegador_se_crea_y_responde(sonda):
    caso = sonda["navegador"]
    assert caso["crear"] == 201
    assert caso.get("estado") == "finished"
    assert caso.get("errores") == 0
    assert caso.get("respuestas") == 1


def test_se_avisa_en_el_log_de_la_herramienta_ignorada_y_de_las_que_hay(sonda):
    avisos = sonda["navegador"]["avisos"]
    assert len(avisos) == 1
    assert "'browser_tool_set'" in avisos[0]
    assert "no está registrada" in avisos[0]
    assert "terminal" in avisos[0]


def test_la_lista_que_se_pidio_se_conserva_en_la_conversacion(sonda):
    assert sonda["navegador"].get("herramientas") == ["terminal", "browser_tool_set"]


def test_una_conversacion_con_herramientas_registradas_no_avisa_de_nada(sonda):
    caso = sonda["correcta"]
    assert caso["crear"] == 201
    assert caso.get("estado") == "finished"
    assert caso["avisos"] == []


def test_un_perfil_de_agente_guardado_con_el_navegador_tambien_arranca(sonda):
    caso = sonda["perfil"]
    assert caso["crear"] == 201
    # Un agente de perfil pide al modelo que use la herramienta de terminar y el
    # modelo falso solo repite «hecho»: acaba `stuck`. Lo que se prueba es que
    # el agente arranca y contesta, no cómo termina la charla con un modelo falso.
    assert caso.get("estado") in ("finished", "stuck")
    assert caso.get("errores") == 0
    assert caso.get("respuestas", 0) >= 1
    assert len(caso["avisos"]) == 1
    assert "'browser_tool_set'" in caso["avisos"][0]


def test_montar_dos_servidores_en_el_mismo_proceso_no_envuelve_dos_veces(sonda):
    assert sonda["envuelto_una_vez"] is True


def test_un_nombre_mal_escrito_se_ignora_igual_pero_no_en_silencio(sonda):
    caso = sonda["mal_escrita"]
    assert caso.get("estado") == "finished"
    assert len(caso["avisos"]) == 1
    assert "'terminl'" in caso["avisos"][0]


def test_reanudar_desde_disco_una_conversacion_que_nombra_el_navegador(sonda):
    caso = sonda.get("reanudada", {})
    assert caso.get("mensaje") == 200
    assert caso.get("estado") == "finished"
    assert caso.get("errores") == 0
    assert caso.get("respuestas") == 2
    assert any("'browser_tool_set'" in aviso for aviso in caso.get("avisos", []))
