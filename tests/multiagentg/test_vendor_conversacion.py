"""Las conversaciones del agente obedecen al modo activo (P-021).

Con `mag server` real, una conversación arrancada por la API llevaba
`confirmation_policy: NeverConfirm` y el agente ejecutaba lo que el modelo
pidiera aunque `/api/modos` dijera `preguntar`. Se prueba de extremo a extremo
con el vendor en un proceso aparte y un modelo falso (un servidor HTTP
compatible con OpenAI que pide ejecutar el comando que le dice el usuario y,
cuando ve el resultado, contesta «hecho»): el agente real llama a la herramienta
`terminal`, la puerta decide y, si hay que confirmar, la conversación se queda
en `waiting_for_confirmation` —lo que la interfaz pinta con sus botones— hasta
que `respond_to_confirmation` acepta o rechaza.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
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
        ultimo_usuario = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo_usuario:])
        texto = _texto(mensajes[ultimo_usuario].get("content")) if mensajes else ""
        llamada = None
        if not con_resultado and "EJECUTA: " in texto:
            comando = texto.split("EJECUTA: ", 1)[1].strip()
            llamada = ("terminal", {"command": comando})
        elif not con_resultado and "VER: " in texto:
            ruta = texto.split("VER: ", 1)[1].strip()
            llamada = ("file_editor", {"command": "view", "path": ruta})
        elif not con_resultado and "BUSCAR: " in texto:
            patron = texto.split("BUSCAR: ", 1)[1].strip()
            llamada = ("grep", {"pattern": patron})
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


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{servidor.server_address[1]}/v1"

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)


def modo(cliente, agente="build", permiso="preguntar"):
    r = cliente.put(
        "/api/modos", headers=BEARER, json={"agent": agente, "permission": permiso}
    )
    assert r.status_code == 200, r.text


def mensaje(comando, run=True, prefijo="EJECUTA: "):
    return {
        "role": "user",
        "content": [{"type": "text", "text": prefijo + comando}],
        "run": run,
    }


def esperar(cliente, cid, estados, segundos=90):
    info = {}
    for _ in range(segundos * 4):
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info["execution_status"] in estados:
            return info["execution_status"]
    return "AGOTADO:" + info.get("execution_status", "?")


def rechazos(cliente, cid):
    r = cliente.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    return [
        e.get("rejection_reason", "")
        for e in r.json()["items"]
        if e.get("kind") == "UserRejectObservation"
    ]


def texto_de_eventos(cliente, cid):
    r = cliente.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    return json.dumps(r.json())


FINALES = ("finished", "waiting_for_confirmation", "error", "stuck", "idle")


def crear(cliente, comando, politica=None, prefijo="EJECUTA: ", herramientas=None):
    nombres = herramientas or ["terminal", "file_editor"]
    cuerpo = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": URL_LLM,
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": nombre} for nombre in nombres],
        },
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": mensaje(comando, prefijo=prefijo),
    }
    if politica is not None:
        cuerpo["confirmation_policy"] = politica
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"], r.json()["confirmation_policy"]["kind"]


def existe(nombre):
    return (trabajo / nombre).exists()


def aceptar(cliente, cid, acepta, motivo="no quiero"):
    r = cliente.post(
        f"/api/conversations/{cid}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": acepta, "reason": motivo},
    )
    assert r.status_code == 200, r.text


with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    # 1. preguntar: hereda AlwaysConfirm, espera y, al aceptar, ejecuta.
    cid, politica = crear(c, "echo hola > uno.txt")
    salida["preguntar_politica"] = politica
    salida["preguntar_estado"] = esperar(c, cid, FINALES)
    salida["preguntar_fichero_antes"] = existe("uno.txt")
    aceptar(c, cid, True)
    salida["preguntar_estado_final"] = esperar(c, cid, ("finished", "error", "stuck"))
    salida["preguntar_fichero_despues"] = existe("uno.txt")

    # 2. preguntar y rechazar: no se ejecuta y el agente ve el rechazo.
    cid, _ = crear(c, "echo hola > dos.txt")
    salida["rechazo_estado"] = esperar(c, cid, FINALES)
    aceptar(c, cid, False, "no lo quiero")
    time.sleep(1)
    salida["rechazo_fichero"] = existe("dos.txt")
    salida["rechazo_motivos"] = rechazos(c, cid)

    # 2b. Un agente que no puede cambiar nada (el planificador de la interfaz,
    # que crea su conversación con NeverConfirm) no se queda esperando botones.
    cid, politica = crear(
        c,
        "hola",
        {"kind": "NeverConfirm"},
        prefijo="BUSCAR: ",
        herramientas=["glob", "grep"],
    )
    salida["planificador_politica"] = politica
    salida["planificador_estado"] = esperar(c, cid, FINALES)

    # 3. La política que pide el cliente no rebaja el modo.
    cid, politica = crear(c, "echo hola > tres.txt", {"kind": "NeverConfirm"})
    salida["cliente_nunca_politica"] = politica
    salida["cliente_nunca_estado"] = esperar(c, cid, FINALES)
    salida["cliente_nunca_fichero"] = existe("tres.txt")

    # 3b. Rebajar la política de una conversación ya creada por la API tampoco.
    cid, _ = crear(c, "echo hola > tres_b.txt")
    salida["rebaja_estado_1"] = esperar(c, cid, FINALES)
    aceptar(c, cid, False, "primero no")
    esperar(c, cid, ("idle", "finished", "error", "stuck"))
    r = c.post(
        f"/api/conversations/{cid}/confirmation_policy",
        headers=SESION,
        json={"policy": {"kind": "NeverConfirm"}},
    )
    salida["rebaja_respuesta"] = r.status_code
    c.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json=mensaje("echo hola > tres_c.txt"),
    )
    salida["rebaja_estado_2"] = esperar(c, cid, ("waiting_for_confirmation", "error"))
    salida["rebaja_fichero"] = existe("tres_c.txt")

    # 4. bypass: como hoy, sin preguntar.
    modo(c, permiso="bypass")
    cid, politica = crear(c, "echo hola > cuatro.txt")
    salida["bypass_politica"] = politica
    salida["bypass_estado"] = esperar(c, cid, FINALES)
    salida["bypass_fichero"] = existe("cuatro.txt")

    # 5. Cambiar el modo vale para la conversación ya creada (la de bypass).
    modo(c, permiso="preguntar")
    r = c.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json=mensaje("echo hola > cinco.txt"),
    )
    assert r.status_code == 200, r.text
    salida["cambio_estado"] = esperar(c, cid, ("waiting_for_confirmation", "error"))
    salida["cambio_fichero"] = existe("cinco.txt")

    # 6. automatico: lo de solo lectura pasa, lo desconocido pide.
    modo(c, permiso="automatico")
    cid, _ = crear(c, "ls")
    salida["auto_lectura_estado"] = esperar(c, cid, FINALES)
    cid, _ = crear(c, "echo hola > seis.txt")
    salida["auto_escritura_estado"] = esperar(c, cid, FINALES)
    salida["auto_escritura_fichero"] = existe("seis.txt")

    # 7. Una regla deny rechaza la acción sin preguntar, aunque sea bypass.
    modo(c, permiso="bypass")
    cid, _ = crear(c, "rm cuatro.txt")
    salida["deny_estado"] = esperar(c, cid, FINALES)
    salida["deny_fichero"] = existe("cuatro.txt")
    salida["deny_motivos"] = rechazos(c, cid)

    # 7b. Leer el .env con el editor de ficheros lo niega la regla `read *.env`.
    (trabajo / ".env").write_text("TOKEN=secreto\n", encoding="utf-8")
    cid, _ = crear(c, f"{trabajo}/.env", prefijo="VER: ")
    salida["env_estado"] = esperar(c, cid, FINALES)
    salida["env_motivos"] = rechazos(c, cid)
    cid, _ = crear(c, f"{trabajo}/cuatro.txt", prefijo="VER: ")
    salida["ver_estado"] = esperar(c, cid, FINALES)
    salida["ver_motivos"] = rechazos(c, cid)

    # 8. El modo plan no ejecuta.
    modo(c, agente="plan", permiso="bypass")
    cid, _ = crear(c, "echo hola > siete.txt")
    salida["plan_estado"] = esperar(c, cid, FINALES)
    salida["plan_fichero"] = existe("siete.txt")
    salida["plan_motivos"] = rechazos(c, cid)

    # 9. El `.env` del estado lleva el token: el terminal del agente no lo lee ni
    # con bypass ni habiendo quitado la regla `read *.env` (para poder leer el de
    # un proyecto, que sí se lee). Ninguna respuesta del agente lleva el secreto.
    modo(c, agente="build", permiso="bypass")
    estado_dir = Path(os.environ["MULTIAGENTG_HOME"])
    (estado_dir / ".env").write_text("SESSION_API_KEY=SECRETO-DEL-ESTADO\n", encoding="utf-8")
    (trabajo / ".env").write_text("TOKEN=SECRETO-DEL-PROYECTO\n", encoding="utf-8")
    r = c.put(
        "/api/permisos",
        headers=BEARER,
        json=[{"herramienta": "read", "patron": "*", "veredicto": "allow"}],
    )
    salida["permisos_estado"] = r.status_code
    for clave, comando in (
        ("token_absoluta", f"cat {estado_dir}/.env"),
        ("token_relativa", "cat ../../home/.env"),
        ("token_python", f"python3 {estado_dir}/.env"),
    ):
        cid, _ = crear(c, comando)
        salida[clave + "_estado"] = esperar(c, cid, FINALES)
        salida[clave + "_motivos"] = rechazos(c, cid)
        salida[clave + "_filtrado"] = "SECRETO-DEL-ESTADO" in texto_de_eventos(c, cid)
    cid, _ = crear(c, f"cat {trabajo}/.env")
    salida["proyecto_estado"] = esperar(c, cid, FINALES)
    salida["proyecto_motivos"] = rechazos(c, cid)
    salida["proyecto_leido"] = "SECRETO-DEL-PROYECTO" in texto_de_eventos(c, cid)

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    assert sys.platform == "win32" or shutil.which("tmux") is not None, (
        "tmux is required outside Windows; Debian/Ubuntu: sudo apt-get install tmux"
    )
    tmp = tmp_path_factory.mktemp("conversacion")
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
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_sin_tmux_la_preparacion_falla_antes_de_la_sonda(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda herramienta: None)

    def sonda_prohibida(*args, **kwargs):
        raise AssertionError("la sonda empezó sin el prerrequisito")

    monkeypatch.setattr(subprocess, "run", sonda_prohibida)
    try:
        resultado._get_wrapped_function()(tmp_path_factory)
    except BaseException as error:
        fallo = error
    else:
        raise AssertionError("la fixture aceptó un entorno sin tmux")

    assert isinstance(fallo, AssertionError)
    assert "tmux" in str(fallo)
    assert "Debian/Ubuntu: sudo apt-get install tmux" in str(fallo)


def test_con_preguntar_la_conversacion_hereda_la_politica_y_espera(resultado):
    assert resultado["preguntar_politica"] == "AlwaysConfirm"
    assert resultado["preguntar_estado"] == "waiting_for_confirmation"
    assert resultado["preguntar_fichero_antes"] is False


def test_al_aceptar_en_la_interfaz_el_comando_se_ejecuta(resultado):
    assert resultado["preguntar_estado_final"] == "finished"
    assert resultado["preguntar_fichero_despues"] is True


def test_al_rechazar_no_se_ejecuta_y_el_agente_ve_el_rechazo(resultado):
    assert resultado["rechazo_estado"] == "waiting_for_confirmation"
    assert resultado["rechazo_fichero"] is False
    assert any("no lo quiero" in m for m in resultado["rechazo_motivos"])


def test_un_agente_que_no_puede_cambiar_nada_no_se_queda_esperando(resultado):
    assert resultado["planificador_politica"] == "NeverConfirm"
    assert resultado["planificador_estado"] == "finished"


def test_la_politica_que_pide_el_cliente_no_rebaja_el_modo(resultado):
    assert resultado["cliente_nunca_politica"] == "AlwaysConfirm"
    assert resultado["cliente_nunca_estado"] == "waiting_for_confirmation"
    assert resultado["cliente_nunca_fichero"] is False


def test_rebajar_la_politica_despues_de_crearla_tampoco_abre_la_puerta(resultado):
    assert resultado["rebaja_estado_1"] == "waiting_for_confirmation"
    assert resultado["rebaja_respuesta"] == 200
    assert resultado["rebaja_estado_2"] == "waiting_for_confirmation"
    assert resultado["rebaja_fichero"] is False


def test_leer_el_env_con_el_editor_lo_rechaza_la_regla_y_leer_otro_fichero_no(
    resultado,
):
    assert resultado["env_estado"] == "finished"
    assert any("deniega" in m for m in resultado["env_motivos"])
    assert resultado["ver_estado"] == "finished"
    assert resultado["ver_motivos"] == []


def test_con_bypass_el_agente_ejecuta_como_hasta_ahora(resultado):
    assert resultado["bypass_politica"] == "NeverConfirm"
    assert resultado["bypass_estado"] == "finished"
    assert resultado["bypass_fichero"] is True


def test_cambiar_el_modo_vale_para_una_conversacion_ya_creada(resultado):
    assert resultado["cambio_estado"] == "waiting_for_confirmation"
    assert resultado["cambio_fichero"] is False


def test_con_automatico_lo_de_lectura_pasa_y_lo_desconocido_pide(resultado):
    assert resultado["auto_lectura_estado"] == "finished"
    assert resultado["auto_escritura_estado"] == "waiting_for_confirmation"
    assert resultado["auto_escritura_fichero"] is False


def test_una_regla_deny_rechaza_la_accion_sin_preguntar_ni_ejecutar(resultado):
    assert resultado["deny_estado"] == "finished"
    assert resultado["deny_fichero"] is True
    assert any("deniega" in m for m in resultado["deny_motivos"])


def test_el_modo_plan_no_ejecuta(resultado):
    assert resultado["plan_estado"] == "finished"
    assert resultado["plan_fichero"] is False
    assert any("plan" in m for m in resultado["plan_motivos"])


@pytest.mark.parametrize("clave", ["token_absoluta", "token_relativa", "token_python"])
def test_el_terminal_del_agente_no_lee_el_env_del_estado_ni_con_bypass(
    resultado, clave
):
    assert resultado["permisos_estado"] == 200
    assert resultado[clave + "_estado"] == "finished"
    assert any("protegida" in m for m in resultado[clave + "_motivos"])
    assert resultado[clave + "_filtrado"] is False


def test_el_terminal_del_agente_si_lee_el_env_de_un_proyecto_sin_la_regla(resultado):
    assert resultado["proyecto_estado"] == "finished"
    assert resultado["proyecto_motivos"] == []
    assert resultado["proyecto_leido"] is True
