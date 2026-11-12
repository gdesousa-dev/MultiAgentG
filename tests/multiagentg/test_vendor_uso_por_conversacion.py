"""Per-conversation token accounting, fed by `/v1` (P-115, B-01).

The accounting the product already shows per conversation is the vendored
server's own: each conversation accumulates `stats.usage_to_metrics` from the
answers its LLM gets, and the canvas paints it. With the agent routed through
`/v1` (the owner's decision, P-053), the only source for that accumulation is
what `/v1` answers, and until now `/v1` answered without `usage`: the adapter
threw it away and the balance fell back on litellm's own token estimator --
which measured a two-word prompt at 46,544 tokens, a number nobody had counted.

Here the whole product runs once against a fake brain that reports a real usage
(40 prompt tokens, 3 completion tokens per call) and the balance of the
conversation is read from its own state. What is fake is only who answers: the
agent, the condenser, `/v1`, the routing and the accumulation are the real ones.

The probe runs in its own process, like the compaction one, because the vendored
server is only on the path with `vendor/` in it. `PYTHONUTF8=1` is needed: the
vendor reads its persisted conversation state without declaring an encoding, and
on Windows that is cp1252, which cannot decode its own file once a conversation
grows (a vendor bug, independent of this change: it shows up reading any
conversation of this size, with or without usage).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

#: What the fake brain reports per call, and what the conversation must end up
#: with: not an estimate, the numbers the provider gave.
PROMPT_TOKENS = 40
COMPLETION_TOKENS = 3

SONDA = r"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
ESTADO = datos / "estado"
ESTADO.mkdir()
BITACORA = datos / "bitacora.jsonl"
salida = {}

USO = {
    "prompt_tokens": __PROMPT__,
    "completion_tokens": __COMPLETION__,
    "total_tokens": __TOTAL__,
}


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        cuerpo = self.rfile.read(largo) or b"{}"
        try:
            mensajes = json.loads(cuerpo).get("messages", [])
        except ValueError:
            mensajes = []
        with BITACORA.open("a", encoding="utf-8") as bitacora:
            bitacora.write(json.dumps({"mensajes": len(mensajes)}) + "\n")
        respuesta = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hola"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": dict(USO),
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
(ESTADO / "brains.toml").write_text(
    'default_profile = "falso"\n'
    "[[profiles]]\n"
    'name = "falso"\nkind = "local"\nband = "B"\n'
    'base_url = "' + URL_LLM + '"\n'
    'model = "modelo-falso"\napi_key_env = ""\n'
    "max_tokens = 4096\ntimeout_s = 120\n",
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

servidor_propio = uvicorn.Server(
    uvicorn.Config(
        app, host="127.0.0.1", port=PUERTO, log_level="warning", lifespan="on"
    )
)
threading.Thread(target=servidor_propio.run, daemon=True).start()
BASE = "http://127.0.0.1:%d" % PUERTO
for _ in range(200):
    time.sleep(0.25)
    try:
        with httpx.Client(
            base_url=BASE, timeout=5, trust_env=False, headers=SESION
        ) as sonda:
            if sonda.get("/api/server_info").status_code == 200:
                break
    except httpx.HTTPError:
        continue

salida = {"espera": 0}
with httpx.Client(base_url=BASE, timeout=120, trust_env=False, headers=SESION) as c:
    perfiles = c.get("/api/agent-profiles").json()
    perfiles = perfiles.get("profiles", perfiles if isinstance(perfiles, list) else [])
    salida["perfiles"] = [p.get("id") for p in perfiles]
    r = c.post(
        "/api/conversations",
        json={
            "agent_profile_id": perfiles[0]["id"],
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "hola"}],
                "run": True,
            },
        },
    )
    salida["crear"] = r.status_code
    cid = r.json()["id"]
    estado = {}
    for _ in range(1200):
        time.sleep(0.1)
        estado = c.get("/api/conversations/" + cid, headers=SESION).json()
        if estado.get("execution_status") in FINALES:
            break
        salida["espera"] += 1
    salida["estado_final"] = estado.get("execution_status")
    salida["stats"] = estado.get("stats")

lineas = BITACORA.read_text(encoding="utf-8").splitlines() if BITACORA.exists() else []
salida["llamadas_al_cerebro"] = len(lineas)
print("RESULTADO " + json.dumps(salida), flush=True)
os._exit(0)
"""
SONDA = (
    SONDA.replace("__PROMPT__", str(PROMPT_TOKENS))
    .replace("__COMPLETION__", str(COMPLETION_TOKENS))
    .replace("__TOTAL__", str(PROMPT_TOKENS + COMPLETION_TOKENS))
)


def _correr(tmp_path: Path) -> dict:
    cwd, home, datos = tmp_path / "cwd", tmp_path / "home", tmp_path / "datos"
    for carpeta in (cwd, home, datos):
        carpeta.mkdir(parents=True)
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    # El vendor lee su estado persistido sin declarar codificaci\u00f3n (ver el
    # docstring): sin esto, en Windows lee cp1252 y falla.
    entorno["PYTHONUTF8"] = "1"
    for clave in (
        "OH_PERSISTENCE_DIR",
        "MULTIAGENTG_HOME",
        "ALLOW_SHORT_CONTEXT_WINDOWS",
        "MAG_V1_MAX_LLAMADAS",
    ):
        entorno.pop(clave, None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def conversacion(tmp_path_factory) -> dict:
    return _correr(tmp_path_factory.mktemp("uso-por-conversacion"))


def test_la_conversacion_contesta(conversacion):
    assert conversacion["crear"] == 201, conversacion
    assert conversacion["estado_final"] == "finished", conversacion["estado_final"]
    assert conversacion["llamadas_al_cerebro"] >= 1, conversacion


def test_el_cerebro_recibio_la_llamada_por_v1(conversacion):
    """El perfil sembrado apunta a `/v1` de mag, como el due\u00f1o decidi\u00f3."""
    medidas = conversacion["stats"]["usage_to_metrics"]
    assert medidas, conversacion["stats"]
    assert medidas["default"]["model_name"] == "openai/falso", medidas


def test_la_conversacion_acumula_los_tokens_del_proveedor(conversacion):
    """Cada llamada queda con SU uso, y el total es la suma de esas.

    Los n\u00fameros son los del cerebro falso (40 y 3 por llamada), no una
    estimaci\u00f3n: antes de que `/v1` devolviera `usage`, la misma cuenta se
    rellenaba con lo que litellm estimaba de los mensajes --46.544 tokens para
    un "hola"--, que es un n\u00famero que nadie hab\u00eda contado.
    """
    medidas = conversacion["stats"]["usage_to_metrics"]["default"]
    por_llamada = medidas["token_usages"]
    # Una entrada por llamada contestada. No se compara con las peticiones que
    # llegaron al cerebro: la conversacion puede hacer llamadas que no dejan
    # uso (un intento fallado, por ejemplo), y lo que se mide es lo contado.
    assert por_llamada, medidas
    for uso in por_llamada:
        assert uso["prompt_tokens"] == PROMPT_TOKENS, uso
        assert uso["completion_tokens"] == COMPLETION_TOKENS, uso
        assert uso["per_turn_token"] == PROMPT_TOKENS + COMPLETION_TOKENS, uso
    acumulado = medidas["accumulated_token_usage"]
    contadas = len(por_llamada)
    assert acumulado["prompt_tokens"] == PROMPT_TOKENS * contadas, acumulado
    assert acumulado["completion_tokens"] == COMPLETION_TOKENS * contadas, acumulado


def test_el_condensador_no_cobra_lo_que_no_llamo(conversacion):
    """El perfil del condensador existe y no sum\u00f3 ninguna llamada."""
    condensador = conversacion["stats"]["usage_to_metrics"]["condenser"]
    uso = condensador["accumulated_token_usage"]
    assert uso["prompt_tokens"] == 0, uso
    assert condensador["token_usages"] == [], condensador
