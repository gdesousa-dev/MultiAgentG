"""The agent's `pregunta` tool, in the real vendored server (P-123).

The suite runs without the vendor on the path, so this runs in a process of its
own with `vendor/` on it, like the other `test_vendor_*.py` files: the tool is
registered by the real mount (`create_app`) and an agent with a fake model calls
it for real.

**Nothing here talks to a model or to a person.** The LLM is a local HTTP
server that answers with the tool call and then with the end of the turn, and
the "user" is the tray itself: `POST /api/confirmaciones/<id>` with the chosen
option, which is what the screen does. What is checked is the whole path of the
question: that it is registered with the name an agent asks for; that the
executor waits for the answer of ITS question —another question's answer closes
nothing—, that a denied or expired question is an error observation and never a
yes; that with `preguntar` the gate governs the asking itself first; and that,
through the real server, the question enters the single tray with its options,
an option that is not its own answers nothing, a body with no option answers
nothing, the chosen option reaches the agent, and denying it leaves it without
an answer.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

PREGUNTA = "¿Seguimos con el plan A o con el B?"
OPCIONES = ["plan A", "plan B"]
RESPUESTA = "plan B"

SONDA = r"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server.gate_ejecucion import Confirmaciones
from multiagentg.infrastructure.agent_server.pregunta_tool import (
    PreguntaAction,
    PreguntaExecutor,
)

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
FINALES = ("finished", "error", "stuck")
PREGUNTA = "¿Seguimos con el plan A o con el B?"
OPCIONES = ["plan A", "plan B"]
RESPUESTA = "plan B"
salida = {}


# El modelo falso: una llamada a `pregunta` y el fin del turno. No hay nadie al
# otro lado: es este mismo proceso.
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
        if not con_resultado:
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "pregunta",
                            "arguments": json.dumps(
                                {"pregunta": PREGUNTA, "opciones": OPCIONES}
                            ),
                        },
                    }
                ],
            }
            fin = "tool_calls"
        else:
            mensaje = {"role": "assistant", "content": "hecho"}
            fin = "stop"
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


# --- El ejecutor, con un reloj y una bandeja de prueba -----------------------


class RelojFalso:
    def __init__(self):
        self.t = 500.0

    def __call__(self):
        return self.t

    def adelantar(self, segundos):
        # No se espera de verdad: el reloj de prueba avanza lo que el ejecutor
        # dormiría, así el plazo se agota sin que pase el tiempo.
        reloj[0].t += segundos


reloj = [RelojFalso()]


def bandeja_de_prueba(reloj_de_la_bandeja=time.monotonic):
    return Confirmaciones(caducidad_s=300.0, reloj=reloj_de_la_bandeja)


def ejecutor_de_prueba(bandeja, espera_s=60.0):
    # Reloj de verdad: la pregunta espera en tiempo real y quien la resuelve
    # (el hilo principal) la ve en la bandeja mientras espera.
    return PreguntaExecutor(
        bandeja=bandeja,
        dormir=time.sleep,
        ahora=time.monotonic,
        espera_s=espera_s,
        intervalo_s=0.25,
    )


def ejecutor_con_reloj_falso(bandeja, espera_s=1.0):
    return PreguntaExecutor(
        bandeja=bandeja,
        dormir=reloj[0].adelantar,
        ahora=reloj[0],
        espera_s=espera_s,
        intervalo_s=0.25,
    )


def correr_y_responder(bandeja, ejecutor, accion, resolver):
    # Ejecuta la pregunta en un hilo y la resuelve cuando está en la bandeja.
    caja = {}

    def correr():
        caja["observacion"] = ejecutor(accion, None)

    hilo = threading.Thread(target=correr)
    hilo.start()
    limite = time.monotonic() + 60
    while not bandeja.pendientes():
        if time.monotonic() > limite:
            raise AssertionError("la pregunta no llegó a la bandeja")
        time.sleep(0.01)
    clave = bandeja.pendientes()[0]["id"]
    resolver(bandeja, clave)
    hilo.join(60)
    return caja["observacion"]


# 1. La opción elegida llega al que preguntó, y se gasta al leerla.
bandeja = bandeja_de_prueba()
observacion = correr_y_responder(
    bandeja,
    ejecutor_de_prueba(bandeja),
    PreguntaAction(pregunta=PREGUNTA, opciones=OPCIONES),
    lambda b, clave: b.responder(clave, RESPUESTA),
)
salida["respondida_texto"] = observacion.text
salida["respondida_error"] = observacion.is_error
salida["respondida_gastada"] = bandeja.consumir_respuesta(PREGUNTA)

# 2. La respuesta de OTRA pregunta no cierra esta.
bandeja = bandeja_de_prueba()
observacion = correr_y_responder(
    bandeja,
    ejecutor_de_prueba(bandeja),
    PreguntaAction(pregunta=PREGUNTA, opciones=OPCIONES),
    lambda b, clave: (
        b.pedir_pregunta("¿La borramos?", ["sí", "no"]),
        b.responder(b.pregunta_pendiente("¿La borramos?"), "sí"),
        b.responder(clave, RESPUESTA),
    ),
)
salida["otra_pregunta_texto"] = observacion.text
salida["otra_pregunta_error"] = observacion.is_error

# 3. Negarla es un error, no un sí.
bandeja = bandeja_de_prueba()
observacion = correr_y_responder(
    bandeja,
    ejecutor_de_prueba(bandeja),
    PreguntaAction(pregunta=PREGUNTA, opciones=OPCIONES),
    lambda b, clave: b.rechazar(clave),
)
salida["negada_texto"] = observacion.text
salida["negada_error"] = observacion.is_error

# 4. Expirada también, y la pregunta sale de la bandeja.
bandeja = bandeja_de_prueba(reloj[0])
observacion = ejecutor_con_reloj_falso(bandeja)(
    PreguntaAction(pregunta=PREGUNTA, opciones=OPCIONES), None
)
salida["expirada_texto"] = observacion.text
salida["expirada_error"] = observacion.is_error
salida["expirada_bandeja"] = bandeja.pendientes()

# 5. Una pregunta mal formada se contesta con el motivo, sin preguntar.
observacion = ejecutor_con_reloj_falso(bandeja)(
    PreguntaAction(pregunta=PREGUNTA, opciones=["solo una"]), None
)
salida["mal_formada_texto"] = observacion.text
salida["mal_formada_error"] = observacion.is_error
salida["mal_formada_bandeja"] = bandeja.pendientes()


# --- La herramienta en el servidor real --------------------------------------


app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

from openhands.sdk.tool import Tool
from openhands.sdk.tool.registry import list_registered_tools, resolve_tool

salida["registrada"] = "pregunta" in list_registered_tools()
herramientas = resolve_tool(Tool(name="pregunta"), None)
salida["resuelta"] = [h.name for h in herramientas]
salida["solo_lectura"] = herramientas[0].annotations.readOnlyHint
esquema = herramientas[0].to_openai_tool()["function"]
salida["esquema_nombre"] = esquema["name"]
salida["esquema_requeridos"] = sorted(esquema["parameters"]["required"])


def bandeja(c):
    r = c.get("/api/confirmaciones", headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()["pendientes"]


def de_pregunta(c):
    return [p for p in bandeja(c) if p["origen"] == "pregunta"]


def esperar_pregunta(c, segundos=90):
    for _ in range(segundos * 10):
        time.sleep(0.1)
        preguntas = de_pregunta(c)
        if preguntas:
            return preguntas[0]
    return {}


def modo(c, permiso):
    r = c.put(
        "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
    )
    assert r.status_code == 200, r.text


def crear(c):
    cuerpo = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": URL_LLM,
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": "pregunta"}],
        },
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": {
            "role": "user",
            "content": [{"type": "text", "text": "PREGUNTA: decidimos el plan"}],
            "run": True,
        },
    }
    r = c.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def estado(c, cid, segundos=120):
    info = {}
    for _ in range(segundos * 10):
        time.sleep(0.1)
        info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info["execution_status"] in (
            "finished",
            "error",
            "stuck",
            "idle",
            "waiting_for_confirmation",
        ):
            return info["execution_status"]
    return "AGOTADO:" + info.get("execution_status", "?")


def estado_final(c, cid, segundos=120):
    # Después de resolver la pregunta el turno aún tarda un momento en cerrar:
    # se espera un estado final, no el primero que aparezca.
    info = {}
    for _ in range(segundos * 10):
        time.sleep(0.1)
        info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info["execution_status"] in ("finished", "error", "stuck"):
            return info["execution_status"]
    return "AGOTADO:" + info.get("execution_status", "?")


def eventos(c, cid):
    r = c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    return json.dumps(r.json())


with TestClient(
    app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
) as c:
    # 6. Con `preguntar` (el modo por defecto) la puerta gobierna el acto de
    #    preguntar: la conversación espera su confirmación y todavía no hay
    #    pregunta en la bandeja.
    modo(c, "preguntar")
    cid = crear(c)
    salida["preguntar_estado"] = estado(c, cid)
    salida["preguntar_bandeja"] = de_pregunta(c)
    r = c.post(
        f"/api/conversations/{cid}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "adelante"},
    )
    salida["preguntar_aceptar"] = r.status_code
    fila = esperar_pregunta(c)
    salida["preguntar_pregunta_en_bandeja"] = fila.get("operacion", "")
    r = c.post(
        f"/api/confirmaciones/{fila['id']}", headers=BEARER, json={"opcion": RESPUESTA}
    )
    salida["preguntar_respuesta"] = r.status_code
    salida["preguntar_estado_final"] = estado_final(c, cid)
    texto = eventos(c, cid)
    salida["preguntar_marca"] = RESPUESTA in texto

    # 7. En `automatico` la pregunta viaja por la bandeja: entra con sus
    #    opciones y su plazo, y una opción que no es suya no responde nada.
    modo(c, "automatico")
    cid = crear(c)
    fila = esperar_pregunta(c)
    salida["fila_origen"] = fila.get("origen", "")
    salida["fila_operacion"] = fila.get("operacion", "")
    salida["fila_opciones"] = fila.get("opciones", [])
    salida["fila_plazo"] = fila.get("caduca_en_s", 0)
    salida["fila_huella"] = fila.get("huella", "")
    salida["fila_contexto"] = fila.get("contexto", "")
    r = c.post(
        f"/api/confirmaciones/{fila['id']}",
        headers=BEARER,
        json={"opcion": "ni idea"},
    )
    salida["opcion_ajena"] = r.status_code
    r = c.post(f"/api/confirmaciones/{fila['id']}", headers=BEARER)
    salida["sin_opcion"] = r.status_code
    salida["sigue_pendiente"] = [p["id"] for p in de_pregunta(c)]
    r = c.post(
        f"/api/confirmaciones/{fila['id']}", headers=BEARER, json={"opcion": RESPUESTA}
    )
    salida["respondida_estado"] = r.status_code
    salida["respondida_cuerpo"] = r.json()
    salida["respondida_bandeja"] = de_pregunta(c)
    salida["automatico_estado_final"] = estado_final(c, cid)
    texto = eventos(c, cid)
    salida["automatico_marca"] = RESPUESTA in texto

    # 8. Negarla la quita y el agente recibe el error: ningún sí automático.
    cid = crear(c)
    fila = esperar_pregunta(c)
    r = c.post(f"/api/confirmaciones/{fila['id']}/denegar", headers=BEARER)
    salida["denegar_estado"] = r.status_code
    salida["denegar_bandeja"] = de_pregunta(c)
    salida["denegar_estado_final"] = estado_final(c, cid)
    texto = eventos(c, cid)
    salida["denegar_texto"] = "was denied" in texto
    salida["denegar_error"] = '"is_error": true' in texto
    salida["denegar_sin_respuesta"] = "The user answered" not in texto

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pregunta")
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


# --- El ejecutor espera la respuesta de SU pregunta --------------------------


def test_la_opcion_elegida_llega_al_que_pregunto(resultado):
    assert RESPUESTA in resultado["respondida_texto"]
    assert resultado["respondida_error"] is False
    # Leída una vez, no hay respuesta que volver a gastar.
    assert resultado["respondida_gastada"] == ""


def test_la_respuesta_de_otra_pregunta_no_cierra_esta(resultado):
    assert RESPUESTA in resultado["otra_pregunta_texto"]
    assert resultado["otra_pregunta_error"] is False


def test_negarla_es_un_error_y_no_un_si(resultado):
    assert "was denied" in resultado["negada_texto"]
    assert resultado["negada_error"] is True


def test_expirada_es_un_error_y_la_pregunta_sale_de_la_bandeja(resultado):
    assert "expired" in resultado["expirada_texto"]
    assert resultado["expirada_error"] is True
    assert resultado["expirada_bandeja"] == []


def test_una_pregunta_mal_formada_se_contesta_con_el_motivo(resultado):
    assert resultado["mal_formada_error"] is True
    assert "at least 2 distinct options" in resultado["mal_formada_texto"]
    assert resultado["mal_formada_bandeja"] == []


# --- Registrada donde el agente la busca -------------------------------------


def test_la_herramienta_queda_registrada_con_el_nombre_que_el_agente_pide(resultado):
    assert resultado["registrada"] is True
    assert resultado["resuelta"] == ["pregunta"]
    assert resultado["esquema_nombre"] == "pregunta"
    assert resultado["esquema_requeridos"] == ["opciones", "pregunta"]
    assert resultado["solo_lectura"] is True


# --- La puerta gobierna el acto de preguntar --------------------------------


def test_con_preguntar_la_puerta_confirma_antes_de_que_se_pregunte(resultado):
    assert resultado["preguntar_estado"] == "waiting_for_confirmation"
    assert resultado["preguntar_bandeja"] == []
    assert resultado["preguntar_aceptar"] == 200
    assert resultado["preguntar_pregunta_en_bandeja"] == PREGUNTA
    assert resultado["preguntar_respuesta"] == 200
    assert resultado["preguntar_estado_final"] == "finished"
    assert resultado["preguntar_marca"] is True


# --- Viaja por la bandeja y se responde con su opción ------------------------


def test_la_pregunta_entra_en_la_bandeja_con_sus_opciones(resultado):
    assert resultado["fila_origen"] == "pregunta"
    assert resultado["fila_operacion"] == PREGUNTA
    assert resultado["fila_opciones"] == OPCIONES
    assert 0 < resultado["fila_plazo"] <= 300
    assert len(resultado["fila_huella"]) == 32
    assert resultado["fila_contexto"].startswith("conversation ")


def test_una_opcion_ajena_y_un_cuerpo_sin_opcion_no_responden_nada(resultado):
    assert resultado["opcion_ajena"] == 400
    assert resultado["sin_opcion"] == 400
    assert len(resultado["sigue_pendiente"]) == 1


def test_la_opcion_elegida_llega_al_agente(resultado):
    assert resultado["respondida_estado"] == 200
    assert resultado["respondida_cuerpo"]["respondida"] is True
    assert resultado["respondida_cuerpo"]["opcion"] == RESPUESTA
    assert resultado["respondida_bandeja"] == []
    assert resultado["automatico_estado_final"] == "finished"
    assert resultado["automatico_marca"] is True


def test_negarla_deja_al_agente_sin_respuesta(resultado):
    assert resultado["denegar_estado"] == 200
    assert resultado["denegar_bandeja"] == []
    assert resultado["denegar_estado_final"] == "finished"
    assert resultado["denegar_texto"] is True
    assert resultado["denegar_error"] is True
    assert resultado["denegar_sin_respuesta"] is True
