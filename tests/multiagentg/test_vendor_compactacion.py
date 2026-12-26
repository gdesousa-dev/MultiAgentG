"""Long sessions survive the model's context window (P-119).

Before this, nothing in `src/` gave the vendored agent server a context
window: the routed profile (`openai/<brain>`) is a model litellm does not
know, its effective window stayed `None`, and the condenser that the vendor
already ships could only fire on event count (240), which for any small
window arrives too late -- the session died against the model's wall.

Here a fake brain with a small window (the smallest the vendor accepts,
16,384 tokens, with `ALLOW_SHORT_CONTEXT_WINDOWS` as the vendor's own
escape hatch) rejects any request that does not fit. The probe runs the
whole product twice against it, with the same fake brain and the same
`/v1` gate, changing only one thing: whether the brain profile declares
`contexto_tokens` (which mag seeds as the vendor LLM's `max_input_tokens`).

- with the window declared: the conversation keeps answering past the point
  where it would have died, and the event trace shows the condensations --
  what was forgotten and the summary the condenser wrote;
- without it: no condensation happens and the run dies on the fake brain's
  context rejection, which is the problem.

The fake brain is a fake: no real model, no real provider, and its window is
the one the estimate below is written against. Everything else -- the agent
loop, the condenser, `/v1` and the routing -- is the real one.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: The smallest context window the vendored server accepts for its LLM
#: (it refuses anything smaller unless the process opts out, which this
#: probe does -- the escape hatch is the vendor's own).
VENTANA = 16384

#: The probe sends this many long messages, one per turn, into the fake brain.
TURNOS = 18

# The probe's requests wait as long as a process may take: the server answers the
# creation once it has started the agent's terminal —PowerShell on Windows—. A
# shorter wait ended the probe with its server still working, and what the report
# showed was that server failing against a closing interpreter ("cannot schedule
# new futures after shutdown") instead of the request that gave up.
SONDA = (
    f"PLAZO_PROCESO_S = {PLAZO_PROCESO_S!r}\n"
    + r"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import litellm
import uvicorn

from multiagentg.infrastructure.agent_server import agent_server as a

MODO = sys.argv[2]
VENTANA = 16384
TURNOS = 18
datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BITACORA = datos / "bitacora.jsonl"
ESTADO = datos / "estado"
ESTADO.mkdir()
salida = {"modo": MODO}


class Falso(BaseHTTPRequestHandler):
    # Fake brain with a small window: what does not fit is rejected. The
    # messages are counted with litellm's token counter -- the same estimator
    # the condenser uses -- so the condenser's threshold (messages plus tool
    # schemas) is always crossed before this rejection, and the summary call
    # the condenser makes fits as well.

    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        cuerpo = self.rfile.read(largo) or b"{}"
        try:
            mensajes = json.loads(cuerpo).get("messages", [])
        except ValueError:
            mensajes = []
        try:
            tokens = int(
                litellm.token_counter(model="modelo-falso", messages=mensajes)
            )
        except Exception:
            tokens = 0
        cabe = tokens <= VENTANA
        with BITACORA.open("a", encoding="utf-8") as bitacora:
            bitacora.write(
                json.dumps({"tokens": tokens, "rechazado": not cabe}) + "\n"
            )
        if not cabe:
            # What a real provider answers when the request no longer fits.
            error = json.dumps(
                {
                    "error": {
                        "message": "maximum context length is %d tokens" % VENTANA,
                        "type": "invalid_request_error",
                        "code": "context_length_exceeded",
                    }
                }
            ).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(error)))
            self.end_headers()
            self.wfile.write(error)
            return
        respuesta = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "respuesta del cerebro falso",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(respuesta)))
        self.end_headers()
        self.wfile.write(respuesta)


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = "http://127.0.0.1:%d/v1" % servidor.server_address[1]

os.environ["MULTIAGENTG_HOME"] = str(ESTADO)
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")
# The vendor refuses a window below 16,384 without this; the fake brain's
# window is exactly that floor, so the probe needs the escape hatch on.
os.environ["ALLOW_SHORT_CONTEXT_WINDOWS"] = "true"

ventana_declarada = 'contexto_tokens = %d\n' % VENTANA if MODO == "ventana" else ""
(ESTADO / "brains.toml").write_text(
    'default_profile = "falso"\n'
    "[[profiles]]\n"
    'name = "falso"\nkind = "local"\nband = "B"\n'
    'base_url = "' + URL_LLM + '"\n'
    'model = "modelo-falso"\napi_key_env = ""\n'
    "max_tokens = 4096\ntimeout_s = 120\n"
    + ventana_declarada,
    encoding="utf-8",
)

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PUERTO = s.getsockname()[1]

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
    puerto_propio=PUERTO,
)

import uvicorn

FINALES = ("finished", "error", "stuck", "idle")


def esperar(cliente, cid):
    estado = {}
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        time.sleep(0.1)
        estado = cliente.get("/api/conversations/" + cid, headers=SESION).json()
        if estado.get("execution_status") in FINALES:
            return estado.get("execution_status")
    return "AGOTADO:" + str(estado.get("execution_status"))


def mensaje(turno):
    # Long enough to move the window measurably on every turn.
    texto = ("turn %d " % turno) + ("palabra de relleno de la ventana " * 90)
    return {"role": "user", "content": [{"type": "text", "text": texto}], "run": True}


# A real server, not a TestClient: the seeded agent LLM is routed through
# `/v1` of this same process (P-053), so the port has to answer for real.
servidor = uvicorn.Server(
    uvicorn.Config(
        app, host="127.0.0.1", port=PUERTO, log_level="warning", lifespan="on"
    )
)
hilo = threading.Thread(target=servidor.run, daemon=True)
hilo.start()
BASE = "http://127.0.0.1:%d" % PUERTO
limite = time.monotonic() + PLAZO_PROCESO_S
while time.monotonic() < limite:
    time.sleep(0.25)
    try:
        with httpx.Client(
            base_url=BASE, timeout=5, trust_env=False, headers=SESION
        ) as sonda:
            if sonda.get("/api/server_info").status_code == 200:
                break
    except httpx.HTTPError:
        continue

with httpx.Client(
    base_url=BASE, timeout=PLAZO_PROCESO_S, trust_env=False, headers=SESION
) as c:
    r = c.get("/api/agent-profiles")
    cuerpo = r.json()
    perfiles = cuerpo.get("profiles", cuerpo if isinstance(cuerpo, list) else [])
    salida["perfiles"] = [r.status_code, [p.get("id") for p in perfiles]]
    perfil_id = perfiles[0]["id"]

    r = c.post(
        "/api/conversations",
        json={
            "agent_profile_id": perfil_id,
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": mensaje(1),
        },
    )
    salida["crear"] = r.status_code
    cid = r.json()["id"]

    turnos = [esperar(c, cid)]
    for turno in range(2, TURNOS + 1):
        if turnos[-1] not in FINALES or turnos[-1].startswith("AGOTADO"):
            break
        r = c.post("/api/conversations/" + cid + "/events", json=mensaje(turno))
        if r.status_code != 200:
            salida["envio_fallido"] = [turno, r.status_code, r.text[:200]]
            break
        turnos.append(esperar(c, cid))
    salida["turnos"] = turnos
    salida["estado_final"] = turnos[-1]

    r = c.get("/api/conversations/" + cid + "/events/search")
    eventos = r.json().get("items", [])
    salida["eventos"] = len(eventos)
    condensaciones = [
        {
            "indice": i,
            "olvidados": len(e.get("forgotten_event_ids") or []),
            "resumen": (e.get("summary") or "")[:60],
        }
        for i, e in enumerate(eventos)
        if "condens" in str(e.get("kind", "")).lower()
    ]
    salida["condensaciones"] = condensaciones
    # The search route serves the LLM-convertible events; the failed calls are
    # read from the store, which keeps every event.
    carpeta = datos / "conversations" / cid.replace("-", "") / "events"
    errores = []
    if carpeta.exists():
        for fichero in sorted(carpeta.glob("event-*.json")):
            evento = json.loads(fichero.read_text(encoding="utf-8"))
            if "Error" in str(evento.get("kind", "")):
                errores.append(evento.get("code"))
    salida["errores_llm"] = errores

peticiones = []
if BITACORA.exists():
    peticiones = [
        json.loads(linea)
        for linea in BITACORA.read_text(encoding="utf-8").splitlines()
    ]
salida["peticiones"] = len(peticiones)
salida["rechazos"] = sum(1 for p in peticiones if p["rechazado"])
(datos / "resultado.json").write_text(json.dumps(salida), encoding="utf-8")
print("RESULTADO " + json.dumps(salida))
"""
)


def _correr(tmp_path: Path, modo: str) -> dict:
    cwd, home, datos = tmp_path / "cwd", tmp_path / "home", tmp_path / "datos"
    for carpeta in (cwd, home, datos):
        carpeta.mkdir(parents=True)
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    for clave in (
        "OH_PERSISTENCE_DIR",
        "MULTIAGENTG_HOME",
        "ALLOW_SHORT_CONTEXT_WINDOWS",
    ):
        entorno.pop(clave, None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos), modo],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def con_ventana(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("compactacion-ventana"), "ventana")


@pytest.fixture(scope="module")
def sin_ventana(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("compactacion-sin-ventana"), "sin_ventana")


def test_el_perfil_sembrado_lanza_la_conversacion(con_ventana):
    estado, perfiles = con_ventana["perfiles"]
    assert estado == 200, con_ventana
    assert perfiles and all(perfiles), con_ventana
    assert con_ventana["crear"] == 201, con_ventana


def test_con_la_ventana_declarada_la_conversacion_sigue_respondiendo(con_ventana):
    """The fake brain still rejects anything over its window: the run survives
    because the condenser fires first, not because the wall moved."""
    assert con_ventana["estado_final"] == "finished", con_ventana["turnos"]
    assert con_ventana["rechazos"] == 0, con_ventana


def test_la_traza_muestra_que_se_resumio_y_cuando(con_ventana):
    condensaciones = con_ventana["condensaciones"]
    assert condensaciones, con_ventana
    for condensacion in condensaciones:
        assert condensacion["olvidados"] > 0
        assert condensacion["resumen"], condensacion
    # The condensation sits inside the conversation, not at its edges: the
    # original events stay in the store and the summary is one more event.
    assert 0 < condensaciones[0]["indice"] < con_ventana["eventos"] - 1


def test_la_conversacion_crece_mas_alla_de_la_ventana_sin_morir(con_ventana):
    # Every turn answered: the history the agent sees stays under the window.
    assert len(con_ventana["turnos"]) == TURNOS, con_ventana["turnos"]
    assert set(con_ventana["turnos"]) == {"finished"}, con_ventana["turnos"]


def test_sin_la_ventana_declarada_la_sesion_muere_contra_la_pared(sin_ventana):
    """P-119 reproduced: nothing compacts, the fake brain rejects the request
    that no longer fits, and the conversation never answers again."""
    assert sin_ventana["condensaciones"] == [], sin_ventana
    assert sin_ventana["rechazos"] > 0, sin_ventana
    # The gate answers 400 without the provider's text (its own rule), so the
    # trace carries the failed call, not the rejection message.
    assert "LLMBadRequestError" in sin_ventana["errores_llm"], sin_ventana[
        "errores_llm"
    ]
    assert sin_ventana["estado_final"] != "finished", sin_ventana["turnos"]
