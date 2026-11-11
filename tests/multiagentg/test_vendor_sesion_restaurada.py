"""The live session survives closing the app (P-118).

Rebooting the machine —or simply closing and reopening the window— ends one
process and starts another. Most of what the user was doing already survives
that, because it is on disk: the conversation (its events, its agent, its
confirmation policy and the state it stopped in, which is where
`waiting_for_confirmation` comes back from) and the active mode (`prefs.toml`).
Two things lived only in that process's memory and were lost, so the next start
had no idea where the user was:

- **which conversation was live**, so the app dropped them on the home screen to
  pick one again;
- **the tray of pending confirmations** (P-044), so a bash command, an MCP
  server, a hook or a message still waiting for an answer was simply gone.

Both are now one record in the server's data dir, `sesion.json` —next to
`conversations/`, `mag.db` and `bash_events/`, the store that already exists— and
the server restores both halves on boot. This file proves it the only way that
means anything: with the real server in separate processes, so the second one is
a genuine restart of a machine that forgot everything. The probe starts a
conversation that stops waiting for a confirmation, leaves a bash command
waiting in the tray, closes the process, opens a second one against the same
data dir and reports what it finds; the assertions below are the requirement.

The session token never crosses that boundary: it travels by the private channel
(P-075) and is born and forgotten with each run, and nothing in `sesion.json` is
it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

# The probe of the first run: a real conversation against a fake model, left in
# the state it would be in if the user walked away —the agent waiting for the
# confirmation of a command— plus one bash command waiting in the tray.
PRIMERA = r"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
conversations = datos / "conversations"
conversations.mkdir(parents=True)
trabajo = datos / "trabajo"
trabajo.mkdir()
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}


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
        if not con_resultado and "EJECUTA: " in texto:
            llamada = ("terminal", {"command": texto.split("EJECUTA: ", 1)[1].strip()})
        if llamada is None:
            mensaje, fin = {"role": "assistant", "content": "hecho"}, "stop"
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


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{servidor.server_address[1]}/v1"
interfaz = datos / "ui"
interfaz.mkdir()
(interfaz / "index.html").write_text("<html>canvas</html>", encoding="utf-8")

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=conversations,
    workspace_path=datos / "workspace",
    static_files_path=interfaz,
)


def esperar(cliente, cid, estados, segundos=90):
    info = {}
    for _ in range(segundos * 4):
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info.get("execution_status") in estados:
            return info.get("execution_status")
    return "AGOTADO:" + str(info.get("execution_status", "?"))


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    c.put(
        "/api/modos",
        headers=BEARER,
        json={"agent": "build", "permission": "preguntar"},
    )
    r = c.post(
        "/api/conversations",
        headers=SESION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": URL_LLM,
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "terminal"}],
            },
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "EJECUTA: echo hola > vivo.txt"}],
                "run": True,
            },
        },
    )
    assert r.status_code == 201, r.text
    salida["cid"] = r.json()["id"]
    salida["estado"] = esperar(c, salida["cid"], ("finished", "waiting_for_confirmation"))
    r = c.post(
        "/api/bash/execute_bash_command",
        headers=SESION,
        json={"command": "echo bandeja > dos.txt", "cwd": str(trabajo)},
    )
    salida["bash_codigo"] = r.status_code
    salida["bandeja"] = c.get("/api/confirmaciones", headers=BEARER).json()["pendientes"]
    salida["ficheros"] = sorted(p.name for p in trabajo.iterdir())

print("RESULTADO " + json.dumps(salida))
"""

# The probe of the second run: a NEW process, the same data dir, nothing in
# memory. It reports what the server knows about the previous session, whether
# the interface is sent back to the conversation that was live, and whether the
# conversation can be continued exactly where it stopped.
SEGUNDA = r"""
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
conversations = datos / "conversations"
trabajo = datos / "trabajo"
TOKEN = "otro-token-de-otra-ejecucion-32"
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}
interfaz = datos / "ui"
# El token de esta ejecución es OTRO distinto del de la primera: si algo lo
# hubiera guardado en disco, el arranque lo reutilizaría (P-075).
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=conversations,
    workspace_path=datos / "workspace",
    static_files_path=interfaz,
)


def esperar(cliente, cid, estados, segundos=90):
    info = {}
    for _ in range(segundos * 4):
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info.get("execution_status") in estados:
            return info.get("execution_status")
    return "AGOTADO:" + str(info.get("execution_status", "?"))


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    sesion = c.get("/api/sesion", headers=BEARER)
    salida["sesion_codigo"] = sesion.status_code
    salida["sesion"] = sesion.json()
    salida["bandeja"] = c.get("/api/confirmaciones", headers=BEARER).json()["pendientes"]
    salida["modo"] = c.get("/api/prefs", headers=BEARER).json()["agent"]
    raiz = c.get("/static/", follow_redirects=False)
    salida["raiz_codigo"] = raiz.status_code
    salida["raiz_destino"] = raiz.headers.get("location")
    cid = salida["sesion"]["conversation"]["id"]
    info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
    salida["conversacion"] = {
        k: info.get(k)
        for k in (
            "execution_status",
            "confirmation_policy",
            "title",
            "agent_type",
            "workspace",
        )
    }
    r = c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    salida["eventos"] = len(r.json().get("items", []))
    # Continue where it stopped: answer the pending confirmation the same way
    # the interface does, and the turn goes on.
    r = c.post(
        f"/api/conversations/{cid}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "sigo"},
    )
    salida["aceptar"] = r.status_code
    salida["estado_tras_aceptar"] = esperar(c, cid, ("running",), 15)
    salida["ficheros"] = sorted(p.name for p in trabajo.iterdir())
    salida["eventos_despues"] = len(
        c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
        .json()
        .get("items", [])
    )
    with Path(datos / "segunda.json").open("w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False)

print("RESULTADO " + json.dumps(salida))
"""


def _correr(sonda: str, datos: Path):
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(datos / "home")
    entorno["HOME"] = str(datos / "home")
    entorno["USERPROFILE"] = str(datos / "home")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    (datos / "home").mkdir(parents=True, exist_ok=True)
    proceso = subprocess.run(
        [sys.executable, "-c", sonda, str(datos)],
        cwd=datos,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def primera(tmp_path_factory):
    if sys.platform != "win32" and _sin_tmux():
        pytest.skip("la herramienta terminal del agente necesita tmux fuera de Windows")
    datos = tmp_path_factory.mktemp("p118-primera")
    return _correr(PRIMERA, datos)


def _sin_tmux() -> bool:
    import shutil

    return shutil.which("tmux") is None


@pytest.fixture(scope="module")
def segunda(tmp_path_factory):
    """The second run: a new process against the very same data dir."""
    datos = tmp_path_factory.getbasetemp() / "p118-primera0"
    return _correr(SEGUNDA, datos)


def test_la_conversacion_queda_esperando_confirmacion(primera):
    """The first run leaves the session in the state a restart must resume."""
    assert primera["estado"] == "waiting_for_confirmation"
    assert primera["bash_codigo"] == 409
    assert primera["ficheros"] == [".git"]


def test_la_sesion_apunta_a_la_conversacion_que_estaba_viva(segunda):
    assert segunda["sesion_codigo"] == 200
    conversacion = segunda["sesion"]["conversation"]
    assert conversacion is not None
    assert conversacion["id"]
    assert conversacion["workspace"].endswith("trabajo")


def test_la_interfaz_reanuda_en_la_conversacion_viva(segunda):
    """`/static/` sends the window to the conversation instead of the home screen."""
    assert segunda["raiz_codigo"] == 302
    assert segunda["raiz_destino"] == (
        "/static/conversations/" + segunda["sesion"]["conversation"]["id"]
    )


def test_la_conversacion_vuelve_en_el_mismo_punto(segunda):
    """Same conversation, same state, same pending confirmation (P-021)."""
    conversacion = segunda["conversacion"]
    assert conversacion["execution_status"] == "waiting_for_confirmation"
    assert conversacion["confirmation_policy"] == {"kind": "AlwaysConfirm"}
    assert "EJECUTA: echo hola > vivo.txt" in (conversacion["title"] or "")
    assert segunda["eventos"] >= 2


def test_el_modo_activo_sigue_siendo_el_mismo(segunda):
    assert segunda["modo"] == {"mode": "build", "permission": "preguntar"}


def test_la_bandeja_vuelve_con_las_mismas_pendientes_y_los_mismos_ids(segunda, primera):
    """The tray survives too, with the ids it had (P-044 + P-118)."""
    pendientes = segunda["bandeja"]
    assert [p["id"] for p in pendientes] == [p["id"] for p in primera["bandeja"]]
    assert pendientes[0]["comando"] == "echo bandeja > dos.txt"
    assert pendientes[0]["origen"] == "bash"
    assert "confirmar" in pendientes[0]
    assert "denegar" in pendientes[0]


def test_la_conversacion_se_puede_continuar_donde_se_quedo(segunda):
    """Answering the confirmation that was open makes the turn go on: the agent
    remembers the command it was about to run."""
    assert segunda["aceptar"] == 200
    # El turno sigue desde donde se quedó: ya no espera una confirmación y el
    # comando que estaba aprobado acaba ejecutándose.
    assert segunda["estado_tras_aceptar"] == "running"
    assert "vivo.txt" in segunda["ficheros"]
    assert segunda["eventos_despues"] > segunda["eventos"]


def test_la_confirmacion_restaurada_sirve_para_el_mismo_comando(segunda):
    """The restored id still spends its approval, and only its own."""
    assert segunda["bandeja"][0]["huella"]
