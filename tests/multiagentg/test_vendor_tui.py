"""The terminal interface (`mag tui`) against the real server (P-112).

The suite runs without `vendor/` on the path, so this runs in a process of
its own with `vendor/` on it, like the other `test_vendor_*.py` files. There
the SAME server `mag server` raises is raised on a loopback port
(`create_app`), with a fake brain —a local HTTP server compatible with
OpenAI that asks the agent to run `echo listo` with its `terminal` tool and
answers «hecho» once it sees the result; for a second message it asks the
agent's question tool (`pregunta`, P-123) with two options instead— and the
product is driven the two ways a person drives it:

1. through `tui_client`, the client the interface uses: the conversation
   list, a new conversation, the tray of pending confirmations (approve and
   deny, which the bash route asks for) and a message answered through the
   conversation's own confirmation;
2. through the textual app itself, headless, with the keys of a person
   pressed by textual's Pilot: a tray entry approved with `ctrl+a` —and the
   API client that got the 409 repeating its request, which is what the
   approval spends—, a message sent from the input box and the confirmation
   the open conversation is waiting for answered with `ctrl+a` too, and a
   question of the agent answered with its second option by pressing `2`
   with the tray in focus.

**What is fake here:** only who answers —the brain. The agent loop, the
execution gate, the single tray and the routes are the real ones. What the
Pilot presses are real key events through the real widgets; what is NOT
proven is a human typing on a real terminal, which this file cannot do.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_HOLGADO_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

PREGUNTA = "¿Seguimos con el plan A o con el B?"
OPCIONES = ["plan A", "plan B"]
RESPUESTA = "plan B"

SONDA = r"""
import asyncio
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import uvicorn

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import tui_client

datos = Path(sys.argv[1])
plazo = float(sys.argv[2])
trabajo = datos / "repo"
trabajo.mkdir(parents=True, exist_ok=True)
carpeta_estado = datos / "estado"
carpeta_estado.mkdir(parents=True, exist_ok=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
PREGUNTA = "¿Seguimos con el plan A o con el B?"
OPCIONES = ["plan A", "plan B"]
RESPUESTA = "plan B"
salida: dict = {}


# El cerebro falso: una llamada a `terminal` (o a `pregunta`, si el mensaje
# del usuario la pide) y el fin del turno. No hay nadie al otro lado.
class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        cuerpo = json.loads(self.rfile.read(largo) or b"{}")
        mensajes = cuerpo.get("messages", [])
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo:])
        usuario = " ".join(
            str(m.get("content", "")) for m in mensajes[ultimo:] if m.get("role") == "user"
        )
        if not con_resultado:
            if "pregunta" in usuario:
                argumentos = json.dumps({"pregunta": PREGUNTA, "opciones": OPCIONES})
                herramienta = "pregunta"
            else:
                argumentos = json.dumps({"command": "echo listo"})
                herramienta = "terminal"
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": herramienta, "arguments": argumentos},
                    }
                ],
            }
            fin = "tool_calls"
        else:
            mensaje = {"role": "assistant", "content": "hecho"}
            fin = "stop"
        respuesta = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {"index": 0, "message": mensaje, "finish_reason": fin}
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


cerebro = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=cerebro.serve_forever, daemon=True).start()
URL_CEREBRO = f"http://127.0.0.1:{cerebro.server_address[1]}/v1"

# El estado vive dentro de la carpeta de datos, nunca en el del usuario.
os.environ["MULTIAGENTG_HOME"] = str(carpeta_estado)
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")
(carpeta_estado / "brains.toml").write_text(
    'default_profile = "falso"\n[[profiles]]\nname = "falso"\n'
    'kind = "openai_compatible"\n'
    f'base_url = "{URL_CEREBRO}"\n'
    'model = "modelo-falso"\nband = "A"\napi_key_env = ""\n',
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

servidor = uvicorn.Server(
    uvicorn.Config(
        app, host="127.0.0.1", port=PUERTO, log_level="warning", lifespan="on"
    )
)
threading.Thread(target=servidor.run, daemon=True).start()
BASE = "http://127.0.0.1:%d" % PUERTO
sonda = None
for _ in range(int(plazo / 0.25)):
    time.sleep(0.25)
    try:
        with httpx.Client(base_url=BASE, timeout=5, trust_env=False) as c:
            if c.get("/api/server_info").status_code == 200:
                sonda = c
                break
    except httpx.HTTPError:
        continue
if sonda is None:
    print("RESULTADO " + json.dumps({"error": "el servidor no arrancó"}))
    raise SystemExit(0)

cliente = tui_client.ClienteTui(BASE, TOKEN)
crudo = httpx.Client(base_url=BASE, timeout=30, trust_env=False, headers=SESION)

# `idle` no está a propósito: es el estado de una conversación que todavía no ha
# empezado su turno, no su final (el `is_terminal` del SDK lo deja fuera, con el
# aviso de que contarlo daría falsos positivos). Una conversación recién creada
# con su mensaje ya corriendo pasa por ahí antes de `running`, así que esperarla
# como si fuera el final resuelve la espera en mitad del arranque: en la carga
# del runner la puerta todavía no había preguntado.
FINALES = ("finished", "error", "stuck")


# --- El cliente, exactamente como lo usa la interfaz --------------------------

salida["info_version"] = str(cliente.informacion().get("version", ""))
salida["conversaciones_antes"] = len(cliente.conversaciones())
cid = cliente.crear(str(trabajo))
salida["conversacion"] = cid
salida["conversaciones_despues"] = len(cliente.conversaciones())
sesion = cliente.sesion_viva()
viva = sesion.get("conversation") or {}
# The live session (P-118) is where the interface continues; the TUI also
# opens the most recent conversation when there is no live one, so this is
# recorded, not demanded.
salida["sesion_viva"] = viva.get("id") == cid
salida["bandeja_antes"] = len(cliente.bandeja())

# La bandeja: la ruta bash pide, la bandeja la enseña, aprobar la gasta una
# sola vez y denegar la quita sin recordar la negativa.
comando = {"command": "echo hola > bandeja.txt", "cwd": str(trabajo), "timeout": 30}
r = crudo.post("/api/bash/execute_bash_command", json=comando)
clave = str(r.json().get("detail", {}).get("confirmacion", ""))
pendientes = cliente.bandeja()
salida["bash_pide_confirmacion"] = r.status_code == 409
salida["bandeja_con_uno"] = len(pendientes) == 1
salida["bandeja_mismo_id"] = bool(pendientes) and pendientes[0]["id"] == clave
salida["bandeja_origen"] = bool(pendientes) and pendientes[0]["origen"] == "bash"
cliente.aprobar(clave)
r = crudo.post("/api/bash/execute_bash_command", json=comando)
salida["aprobar_estado"] = r.status_code == 200
salida["aprobar_fichero"] = (trabajo / "bandeja.txt").exists()
comando = {"command": "echo dos > bandeja2.txt", "cwd": str(trabajo), "timeout": 30}
r = crudo.post("/api/bash/execute_bash_command", json=comando)
cliente.denegar(str(r.json().get("detail", {}).get("confirmacion", "")))
r = crudo.post("/api/bash/execute_bash_command", json=comando)
salida["denegar_estado"] = r.status_code == 409
# La negativa no recuerda nada: el comando denegado no se ejecuta.
salida["denegar_no_ejecuto"] = not (trabajo / "bandeja2.txt").exists()
cliente.denegar(str(r.json().get("detail", {}).get("confirmacion", "")))
salida["bandeja_tras_resolverlas"] = len(cliente.bandeja())


# --- La interfaz, sin terminal, con las teclas de una persona -----------------

async def esperar_estado_de(piloto, conversacion, segundos):
    # Wait for the conversation to wait or to finish, reading the server: the
    # state is read on every round, not from the screen, because the screen
    # refreshes once a second and a stale finished would end the wait before
    # the turn that was just started even moved.
    inicio = time.monotonic()
    actual = ""
    while time.monotonic() - inicio < segundos:
        try:
            actual = str(cliente.conversacion(conversacion).get("execution_status", ""))
        except tui_client.ErrorTui:
            actual = ""
        if actual == "waiting_for_confirmation" or actual in FINALES:
            return actual
        await piloto.pause(0.25)
    return "AGOTADO:" + actual


async def esperar_estado_final_de(piloto, conversacion, segundos):
    inicio = time.monotonic()
    actual = ""
    while time.monotonic() - inicio < segundos:
        try:
            actual = str(cliente.conversacion(conversacion).get("execution_status", ""))
        except tui_client.ErrorTui:
            actual = ""
        if actual in FINALES:
            return actual
        await piloto.pause(0.25)
    return "AGOTADO:" + actual


async def esperar_pantalla_espere(piloto, aplicacion, segundos):
    # Wait until the SCREEN says the conversation is waiting: what the person
    # in front of the terminal sees before answering. The screen refreshes
    # once a second, so the wait is real, not a race with the cache.
    inicio = time.monotonic()
    while time.monotonic() - inicio < segundos:
        if aplicacion._estado_de_abierta == "waiting_for_confirmation":
            return "en_pantalla"
        await piloto.pause(0.25)
    return "AGOTADO:" + aplicacion._estado_de_abierta


async def esperar_respuesta_de(piloto, conversacion, segundos):
    # Wait for the agent's answer itself, not for a state: the answer is
    # the assistant message of the transcript, and a state can be final a
    # moment before the message that closes the turn is on the server.
    inicio = time.monotonic()
    while time.monotonic() - inicio < segundos:
        try:
            mensajes = cliente.transcripcion(conversacion)
        except tui_client.ErrorTui:
            mensajes = []
        if any(m["role"] == "assistant" for m in mensajes):
            return "respondida"
        await piloto.pause(0.25)
    return "SIN_RESPUESTA"


async def interfaz() -> None:
    from textual.widgets import Input, OptionList, RichLog

    from multiagentg.presentation.tui import TuiApp

    def texto_de_transcripcion() -> str:
        lineas = []
        for tira in app.query_one("#transcripcion", RichLog).lines:
            lineas.append("".join(segmento.text for segmento in tira))
        return "\n".join(lineas)

    app = TuiApp(tui_client.ClienteTui(BASE, TOKEN), directorio=str(trabajo))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        salida["tui_ve_la_conversacion"] = app.abierta == cid

        # Un mensaje desde el cuadro de entrada: la puerta para el comando
        # del agente, la persona contesta con ctrl+a y la respuesta llega.
        app.query_one("#entrada", Input).focus()
        await pilot.press(*"hola tui")
        await pilot.press("enter")
        salida["tui_envio_estado"] = await esperar_estado_de(pilot, cid, plazo)
        if salida["tui_envio_estado"] == "waiting_for_confirmation":
            salida["pantalla_espera_1"] = await esperar_pantalla_espere(
                pilot, app, plazo
            )
            await pilot.press("ctrl+a")
        salida["tui_respuesta_estado"] = await esperar_respuesta_de(pilot, cid, plazo)
        await pilot.pause(1.0)
        texto = texto_de_transcripcion()
        salida["tui_ve_el_mensaje"] = "hola tui" in texto
        salida["tui_ve_la_respuesta"] = "hecho" in texto

        # Una entrada de la bandeja, aprobada con ctrl+a: quien llamó a la
        # ruta bash repite SU petición y la aprobación se gata en ella, una
        # sola vez. La bandeja no ejecuta nada: marca lo que quien llamó
        # repite.
        comando_tui = {
            "command": "echo tui > bandeja-tui.txt",
            "cwd": str(trabajo),
            "timeout": 30,
        }
        r = crudo.post("/api/bash/execute_bash_command", json=comando_tui)
        clave_tui = str(r.json().get("detail", {}).get("confirmacion", ""))
        for _ in range(int(plazo / 0.5)):
            await pilot.pause(0.5)
            if any(p.get("id") == clave_tui for p in app.pendientes):
                break
        salida["tui_ve_la_bandeja"] = any(
            p.get("id") == clave_tui for p in app.pendientes
        )
        bandeja = app.query_one("#bandeja", OptionList)
        indice = next(
            (i for i, p in enumerate(app.pendientes) if p.get("id") == clave_tui),
            0,
        )
        bandeja.highlighted = indice
        bandeja.focus()
        await pilot.pause()
        salida["tui_bandeja_enfocada"] = app.focused is bandeja
        await pilot.press("ctrl+a")
        # Quien llamó a la ruta repite su petición: la aprobación se gasta
        # en ella y el comando se ejecuta. La bandeja no ejecuta nada por sí
        # sola: es la marca que esa repetición gasta.
        r = crudo.post("/api/bash/execute_bash_command", json=comando_tui)
        salida["tui_reintento_estado"] = r.status_code
        for _ in range(int(plazo / 0.5)):
            await pilot.pause(0.5)
            if (trabajo / "bandeja-tui.txt").exists():
                break
        salida["tui_aprobar_gasto"] = (trabajo / "bandeja-tui.txt").exists()
        salida["tui_bandeja_vacia"] = all(
            p.get("id") != clave_tui for p in app.pendientes
        )

        # La pregunta del agente (P-123): la puerta confirma el acto de
        # preguntar, la pregunta entra en LA MISMA bandeja con sus opciones
        # y la tecla del número la responde con la opción elegida. La
        # conversación se crea con la herramienta `pregunta` en su agente,
        # que es lo que el canvas hace cuando la ofrece, y su primer mensaje
        # lo manda el mismo cliente de la interfaz.
        cuerpo = {
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": URL_CEREBRO,
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "pregunta"}],
            },
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "pregunta: decidimos el plan"}],
                "run": True,
            },
        }
        r = crudo.post("/api/conversations", json=cuerpo)
        salida["pregunta_creada"] = r.status_code
        cid2 = str(r.json().get("id", ""))
        salida["preguntar_estado"] = await esperar_estado_de(pilot, cid2, plazo)
        # La puerta frena el ACTO de preguntar: mientras espera la confirmación
        # la bandeja no tiene todavía la pregunta, que entrará después de que
        # la persona la conteste.
        salida["preguntar_sin_bandeja"] = not any(
            p.get("origen") == "pregunta" for p in app.pendientes
        )
        # La persona abre esa conversación en la lista: flechas y Enter. La lista
        # se actualiza desde el servidor cada segundo: se espera a que la
        # conversación nueva esté en pantalla antes de elegirla.
        for _ in range(int(plazo / 0.5)):
            await pilot.pause(0.5)
            if any(str(c.get("id")) == cid2 for c in app.conversaciones):
                break
        lista = app.query_one("#conversaciones", OptionList)
        indice_lista = next(
            (
                i
                for i, c in enumerate(app.conversaciones)
                if str(c.get("id")) == cid2
            ),
            0,
        )
        lista.highlighted = indice_lista
        lista.focus()
        await pilot.pause()
        salida["tui_ve_la_pregunta_en_lista"] = any(
            str(c.get("id")) == cid2 for c in app.conversaciones
        )
        await pilot.press("enter")
        for _ in range(int(plazo / 0.5)):
            await pilot.pause(0.5)
            if app.abierta == cid2:
                break
        salida["tui_abre_la_pregunta"] = app.abierta == cid2
        if salida["preguntar_estado"] == "waiting_for_confirmation":
            # La puerta confirma el acto de preguntar: la persona contesta
            # con ctrl+a en la conversación abierta.
            salida["pantalla_espera_2"] = await esperar_pantalla_espere(
                pilot, app, plazo
            )
            await pilot.press("ctrl+a")
        for _ in range(int(plazo / 0.5)):
            await pilot.pause(0.5)
            if any(p.get("origen") == "pregunta" for p in app.pendientes):
                break
        preguntas = [p for p in app.pendientes if p.get("origen") == "pregunta"]
        salida["tui_ve_la_pregunta"] = bool(preguntas)
        salida["tui_pregunta_opciones"] = bool(preguntas) and (
            preguntas[0].get("opciones") == OPCIONES
        )
        bandeja = app.query_one("#bandeja", OptionList)
        indice = next(
            (i for i, p in enumerate(app.pendientes) if p.get("origen") == "pregunta"),
            0,
        )
        bandeja.highlighted = indice
        bandeja.focus()
        await pilot.pause()
        salida["tui_pregunta_enfocada"] = app.focused is bandeja
        # La opción 2, con la tecla del número: ni ctrl+a ni un POST aparte.
        await pilot.press("2")
        salida["tui_pregunta_estado_final"] = await esperar_estado_final_de(
            pilot, cid2, plazo
        )
        await pilot.pause(1.0)
        # La respuesta llegó al agente: la observación de la herramienta
        # 'pregunta' la lleva, y solo existe si alguien la respondió.
        eventos = json.dumps(cliente.eventos(cid2), ensure_ascii=False)
        salida["tui_respondio_llego"] = (
            "The user answered the question" in eventos and RESPUESTA in eventos
        )
        salida["tui_pregunta_cerrada"] = all(
            p.get("origen") != "pregunta" for p in app.pendientes
        )
        salida["tui_teclas_pilot"] = True


asyncio.run(interfaz())
print("RESULTADO " + json.dumps(salida, ensure_ascii=False))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("tui")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos"), str(PLAZO_HOLGADO_S)],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-5000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


# --- El cliente habla con el servidor que el producto ya levanta ---------------


def test_la_interfaz_arranca_contra_el_servidor_local(resultado):
    assert resultado.get("error", "") == ""
    assert resultado["info_version"]


def test_el_cliente_lista_y_crea_conversaciones(resultado):
    assert resultado["conversaciones_despues"] == resultado["conversaciones_antes"] + 1
    # El id de la conversación: el UUID con guiones que el vendor escribe.
    assert len(resultado["conversacion"]) == 36
    assert resultado["conversacion"].count("-") == 4
    # La sesión viva (P-118) queda registrada en el RESULTADO como rastro,
    # no se exige: la interfaz abre la conversación viva cuando la hay y la
    # más reciente cuando no, y las dos se comprueban en la pantalla.


# --- La bandeja se ve y se responde desde el cliente ---------------------------


def test_la_bandeja_ensena_la_confirmacion_de_la_ruta_bash(resultado):
    assert resultado["bash_pide_confirmacion"] is True
    assert resultado["bandeja_con_uno"] is True
    assert resultado["bandeja_mismo_id"] is True
    assert resultado["bandeja_origen"] is True


def test_aprobada_se_gasta_una_vez_y_denegar_no_recuerda_la_negativa(resultado):
    assert resultado["aprobar_estado"] is True
    assert resultado["aprobar_fichero"] is True
    assert resultado["denegar_estado"] is True
    # Denegada, la operación no se ejecuta y se vuelve a pedir.
    assert resultado["denegar_no_ejecuto"] is True


# --- La interfaz, con las teclas de una persona --------------------------------


def test_la_interfaz_abre_la_conversacion_del_servidor(resultado):
    assert resultado["tui_ve_la_conversacion"] is True


def test_un_mensaje_desde_el_cuadro_llega_y_se_ve_la_respuesta(resultado):
    assert resultado["tui_envio_estado"] == "waiting_for_confirmation"
    # La pantalla la enseña esperando antes de que la persona conteste.
    assert resultado["pantalla_espera_1"] == "en_pantalla"
    assert resultado["tui_respuesta_estado"] == "respondida"
    assert resultado["tui_ve_el_mensaje"] is True
    assert resultado["tui_ve_la_respuesta"] is True


def test_una_entrada_de_la_bandeja_se_aprueba_con_ctrl_a(resultado):
    assert resultado["tui_ve_la_bandeja"] is True
    # La bandeja marca; quien llamó repite su petición y gasta la aprobación.
    assert resultado["tui_reintento_estado"] == 200
    assert resultado["tui_aprobar_gasto"] is True
    assert resultado["tui_bandeja_vacia"] is True


def test_la_puerta_gobierna_el_acto_de_preguntar(resultado):
    assert resultado["pregunta_creada"] in (200, 201)
    assert resultado["preguntar_estado"] == "waiting_for_confirmation"
    assert resultado["pantalla_espera_2"] == "en_pantalla"
    # Frenado el acto, la pregunta todavía no está en la bandeja.
    assert resultado["preguntar_sin_bandeja"] is True


def test_la_conversacion_se_abre_desde_la_lista(resultado):
    # La lista enseña las conversaciones del servidor y elegir una la abre.
    assert resultado["tui_ve_la_pregunta_en_lista"] is True
    assert resultado["tui_abre_la_pregunta"] is True


def test_la_pregunta_se_ve_en_la_bandeja_con_sus_opciones(resultado):
    assert resultado["tui_ve_la_pregunta"] is True
    assert resultado["tui_pregunta_opciones"] is True


def test_la_opcion_elegida_llega_y_la_pregunta_se_cierra(resultado):
    assert resultado["tui_pregunta_enfocada"] is True
    assert resultado["tui_pregunta_estado_final"] == "finished"
    assert resultado["tui_respondio_llego"] is True
    assert resultado["tui_pregunta_cerrada"] is True
