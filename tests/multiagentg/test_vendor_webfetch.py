"""The agent's `webfetch` tool, in the real vendored server (P-117).

The suite runs without the vendor on the path ("para no arrastrar los módulos del
vendor al resto de la suite"), so this runs in a process of its own with
`vendor/` on it, exactly like the other `test_vendor_*.py` files: the tool is
registered by the real mount (`create_app`) and an agent with a fake model calls
it for real.

**Where the pages come from.** Not from the internet: a local HTTP server plays
the web and every case says so. To prove that the address being READ is a public
one, the name `pagina.test` resolves to a public address and only the connections
to that address are sent to the local server —the destination check sees the
internet, the bytes come from this machine and nothing leaves it. The case that
refuses is the opposite, and it is the honest one: the URL is the loopback of that
same local server, with a page actually being served on it, and the tool does not
go.

What is checked: that the tool is registered with the name an agent asks for, that
the gate governs it (with `preguntar` it waits for a confirmation and the page is
not read until it is accepted), that the agent gets the page's content, and that
the loopback is refused with the server listening right there.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

MARCA = "CONTENIDO-DE-LA-PAGINA"

#: A public (global) address: never connected to for real.
PUBLICO = "93.184.216.34"

PAGINA = (
    "<html><head><title>Documento</title></head><body>"
    "<h1>CONTENIDO-DE-LA-PAGINA</h1>"
    "<p>Texto de la pagina.</p>"
    "<script>secreto()</script>"
    "</body></html>"
)

SONDA = r"""
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.brain_health import destinos

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
FINALES = ("finished", "error", "stuck", "waiting_for_confirmation", "idle")
PUBLICO = "93.184.216.34"
MARCA = "CONTENIDO-DE-LA-PAGINA"
salida = {}

# El servidor local que hace de web: anota lo que le piden y sirve una pagina.
rutas = []
cabeceras = []


class Pagina(BaseHTTPRequestHandler):
    def do_GET(self):
        rutas.append(self.path)
        cabeceras.append(self.headers.get("Authorization"))
        cuerpo = (
            "<html><head><title>Documento</title></head><body>"
            "<h1>CONTENIDO-DE-LA-PAGINA</h1><p>Texto de la pagina.</p>"
            "<script>secreto()</script></body></html>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *args):
        pass


pagina = ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
pagina.daemon_threads = True
threading.Thread(target=pagina.serve_forever, daemon=True).start()
PUERTO_PAGINA = pagina.server_port

# `pagina.test` resuelve a una direccion publica y solo sus conexiones llegan al
# servidor local: lo que se valida es la internet, lo que se lee vive aqui.
resolver_real = destinos._resolver


def resolver(host, puerto):
    if host == "pagina.test":
        return [PUBLICO]
    return resolver_real(host, puerto)


destinos._resolver = resolver
crear_real = socket.create_connection


def conectar(direccion, *args, **kwargs):
    if direccion[0] == PUBLICO:
        return crear_real(("127.0.0.1", PUERTO_PAGINA), *args, **kwargs)
    return crear_real(direccion, *args, **kwargs)


socket.create_connection = conectar


def _texto(contenido):
    if isinstance(contenido, str):
        return contenido
    return " ".join(b.get("text", "") for b in contenido or [] if isinstance(b, dict))


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo:])
        texto = _texto(mensajes[ultimo].get("content")) if mensajes else ""
        llamada = None
        if not con_resultado and "LEE: " in texto:
            llamada = ("webfetch", {"url": texto.split("LEE: ", 1)[1].strip()})
        if llamada is None:
            mensaje = {"role": "assistant", "content": "hecho"}
            fin = "stop"
        else:
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": llamada[0],
                            "arguments": json.dumps(llamada[1]),
                        },
                    }
                ],
            }
            fin = "tool_calls"
        cuerpo = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [{"index": 0, "message": mensaje, "finish_reason": fin}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


llm = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=llm.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{llm.server_address[1]}/v1"

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)


def mensaje(url):
    return {
        "role": "user",
        "content": [{"type": "text", "text": "LEE: " + url}],
        "run": True,
    }


def crear(cliente, url):
    cuerpo = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": URL_LLM,
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": "webfetch"}],
        },
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": mensaje(url),
    }
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def esperar(cliente, cid, estados=FINALES, segundos=180):
    info = {}
    for _ in range(segundos * 4):
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info["execution_status"] in estados:
            return info["execution_status"]
    return "AGOTADO:" + info.get("execution_status", "?")


def eventos(cliente, cid):
    r = cliente.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    return json.dumps(r.json())


def modo(cliente, permiso):
    r = cliente.put(
        "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
    )
    assert r.status_code == 200, r.text


# 1. La herramienta está registrada con el nombre que el agente pide.
from openhands.sdk.tool import Tool
from openhands.sdk.tool.registry import list_registered_tools, resolve_tool

salida["registrada"] = "webfetch" in list_registered_tools()
herramientas = resolve_tool(Tool(name="webfetch"), None)
salida["resuelta"] = [h.name for h in herramientas]
salida["solo_lectura"] = herramientas[0].annotations.readOnlyHint
esquema = herramientas[0].to_openai_tool()["function"]
salida["esquema_nombre"] = esquema["name"]
salida["esquema_requeridos"] = esquema["parameters"]["required"]

with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    # 2. Con `preguntar` (el modo por defecto) la puerta la confirma: la página
    #    no se lee hasta que alguien acepta.
    cid = crear(c, "http://pagina.test/")
    salida["preguntar_estado"] = esperar(c, cid)
    salida["preguntar_leidas_antes"] = list(rutas)
    aceptar = c.post(
        f"/api/conversations/{cid}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "adelante"},
    )
    salida["preguntar_aceptar"] = aceptar.status_code
    salida["preguntar_estado_final"] = esperar(c, cid, ("finished", "error", "stuck"))
    texto = eventos(c, cid)
    salida["preguntar_marca"] = MARCA in texto
    salida["preguntar_sin_script"] = "secreto()" not in texto
    salida["preguntar_rutas"] = list(rutas)

    # 3. El loopback se rechaza CON una página sirviéndose en ese puerto.
    rutas.clear()
    modo(c, "automatico")
    cid = crear(c, f"http://127.0.0.1:{PUERTO_PAGINA}/")
    salida["loopback_estado"] = esperar(c, cid)
    texto = eventos(c, cid)
    salida["loopback_motivo"] = "loopback" in texto
    salida["loopback_leidas"] = list(rutas)
    salida["loopback_marca"] = MARCA in texto

    # 4. Una dirección pública se lee y responde con su contenido.
    rutas.clear()
    cabeceras.clear()
    cid = crear(c, "http://pagina.test/guia")
    salida["publica_estado"] = esperar(c, cid)
    texto = eventos(c, cid)
    salida["publica_marca"] = MARCA in texto
    salida["publica_rutas"] = list(rutas)
    salida["publica_credenciales"] = cabeceras

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("webfetch")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos")],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-5000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_la_herramienta_queda_registrada_con_el_nombre_que_el_agente_pide(resultado):
    assert resultado["registrada"] is True
    assert resultado["resuelta"] == ["webfetch"]
    assert resultado["esquema_nombre"] == "webfetch"
    assert resultado["esquema_requeridos"] == ["url"]
    assert resultado["solo_lectura"] is True


def test_la_puerta_la_confirma_y_la_pagina_no_se_lee_hasta_aceptar(resultado):
    assert resultado["preguntar_estado"] == "waiting_for_confirmation"
    assert resultado["preguntar_leidas_antes"] == []
    assert resultado["preguntar_aceptar"] == 200
    assert resultado["preguntar_estado_final"] == "finished"
    assert resultado["preguntar_marca"] is True
    assert resultado["preguntar_sin_script"] is True
    assert resultado["preguntar_rutas"] == ["/"]


def test_el_loopback_se_rechaza_con_una_pagina_sirviendose_en_ese_puerto(resultado):
    assert resultado["loopback_estado"] == "finished"
    assert resultado["loopback_motivo"] is True
    assert resultado["loopback_leidas"] == []
    assert resultado["loopback_marca"] is False


def test_una_direccion_publica_se_lee_y_sin_credenciales(resultado):
    assert resultado["publica_estado"] == "finished"
    assert resultado["publica_marca"] is True
    assert resultado["publica_rutas"] == ["/guia"]
    assert resultado["publica_credenciales"] == [None]
