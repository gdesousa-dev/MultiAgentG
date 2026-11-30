"""The agent's Code Mode tool, in the real vendored server (B-24).

The suite runs without the vendor on the path, so this runs in a process of its
own with `vendor/` on it, like the other `test_vendor_*.py` files: the tool is
registered by the real mount (`create_app`) and an agent with a fake model calls
it for real, JavaScript included —the runtime is the Node of this machine and
the assertions read what it answers.

**Nothing here talks to a model or to a person.** The LLM is a local HTTP
server that answers with the `execute` call —the script travels in the user
message, the fake brain hands it back as the argument— and then with the end of
the turn. The "user" is the confirmation tray itself, the way `pregunta` is
answered. What is checked is the whole path of a run: that the tool is
registered with the name an agent asks for; that a script really runs and its
answer reaches the events of the conversation; that the catalog is the agent's
own tools —and no more—, that a call inside the script goes through the very
tool the agent would call and is decided by the very gate its actions go
through; that `session.rename` changes the title of the conversation on the
vendored service and `session.move` moves the live session; and that the gate
governs the `execute` action itself —`preguntar` waits for its confirmation and
denied, a rule `execute *` blocks it before anything runs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

#: The title the script gives the conversation: it is read back from the
#: vendored conversation service, so the rename is proven where it lives.
MARCA_RENOMBRE = "TITULO-NUEVO-B24"

SONDA = r"""
import json
import logging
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
FINALES = ("finished", "error", "stuck")
salida = {}


# Keeps the last log lines of the mount: a run that ends with an error says WHY
# in the log of the rename, and the report of the test reads it from there.
class _CopiaDelRegistro(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lineas = []

    def emit(self, record):
        try:
            self.lineas.append(self.format(record))
        except Exception:
            pass


_copia = _CopiaDelRegistro()
_copia.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
logging.getLogger("multiagentg.agent_server").addHandler(_copia)

(trabajo / "uno.txt").write_text("uno", encoding="utf-8")
(trabajo / "dos.txt").write_text("dos", encoding="utf-8")

MARCA_RENOMBRE = "TITULO-NUEVO-B24"


class Falso(BaseHTTPRequestHandler):
    # The fake brain: it hands the script of the message back as `execute`.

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
            texto = ""
            for m in reversed(mensajes):
                if m.get("role") == "user":
                    contenido = m.get("content")
                    if isinstance(contenido, list):
                        texto = " ".join(
                            str(b.get("text", ""))
                            for b in contenido
                            if isinstance(b, dict)
                        )
                    else:
                        texto = str(contenido or "")
                    break
            if "EJECUTA: " not in texto:
                # Not our turn: the title generator of the vendor asks too, and
                # it is answered with a title instead of a tool call.
                mensaje = {"role": "assistant", "content": "titulo de prueba"}
                fin = "stop"
            else:
                codigo = texto.split("EJECUTA: ", 1)[1].strip()
                mensaje = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "execute",
                                "arguments": json.dumps({"code": codigo}),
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

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

from openhands.sdk.tool import Tool
from openhands.sdk.tool.registry import list_registered_tools, resolve_tool

salida["registrada"] = "execute" in list_registered_tools()
herramientas = resolve_tool(Tool(name="execute"), None)
salida["resuelta"] = [h.name for h in herramientas]
salida["solo_lectura"] = herramientas[0].annotations.readOnlyHint
esquema = herramientas[0].to_openai_tool()["function"]
salida["esquema_nombre"] = esquema["name"]
salida["esquema_requeridos"] = sorted(esquema["parameters"]["required"])


def crear(c, codigo, herramientas_de_la_conversacion=("execute", "glob")):
    cuerpo = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": URL_LLM,
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": n} for n in herramientas_de_la_conversacion],
        },
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": {
            "role": "user",
            "content": [{"type": "text", "text": "EJECUTA: " + codigo}],
            "run": True,
        },
    }
    r = c.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def estado(
    c, cid, segundos=180, terminales=FINALES + ("waiting_for_confirmation",)
):
    info = {}
    for _ in range(segundos * 10):
        time.sleep(0.1)
        info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info["execution_status"] in terminales:
            return info["execution_status"]
    return "AGOTADO:" + info.get("execution_status", "?")


def eventos(c, cid):
    r = c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    return json.dumps(r.json())


def observacion(c, cid):
    # By kind, because a page of events is a PAGE: the observation of a long
    # conversation can sit on the next one. The kind is the full name of the
    # class, which is what the filter compares against.
    r = c.get(
        f"/api/conversations/{cid}/events/search"
        "?kind=openhands.sdk.event.llm_convertible.observation.ObservationEvent"
        "&limit=100",
        headers=SESION,
    )
    items = r.json().get("items", [])
    if not items:
        return ""
    return json.dumps(items[-1], ensure_ascii=False)


def modo(c, permiso):
    r = c.put(
        "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
    )
    assert r.status_code == 200, r.text


def reglas(c, reglas_nuevas):
    r = c.put("/api/permisos", headers=BEARER, json=reglas_nuevas)
    assert r.status_code == 200, r.text


# 1. In bypass, a script runs, calls a tool of the catalog and renames the session.
GUION = "\n".join(
    [
        "const nombres = Object.keys(tools).sort();",
        "const ficheros = await tools.glob({pattern: '*.txt'});",
        "const titulo = await session.rename({title: '" + MARCA_RENOMBRE + "'});",
        "return {nombres, ficheros: String(ficheros).slice(0, 400), titulo};",
    ]
)
with TestClient(
    app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
) as cliente:
    modo(cliente, "bypass")
    cid = crear(cliente, GUION)
    salida["bypass_estado"] = estado(cliente, cid)
    salida["bypass_texto"] = eventos(cliente, cid)
    salida["bypass_obs"] = observacion(cliente, cid)
    info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
    salida["titulo"] = info.get("title", "")

    # 2. The live session moves to another conversation, through the namespace.
    otra = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": URL_LLM,
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": "execute"}],
        },
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": {
            "role": "user",
            "content": [{"type": "text", "text": "espera sin correr"}],
        },
    }
    r = cliente.post("/api/conversations", headers=SESION, json=otra)
    salida["otra_creada"] = r.status_code
    cid2 = r.json()["id"]
    salida["otra_id"] = cid2
    GUION_MUEVE = (
        "const movido = await session.move({sessionID: '" + cid2 + "',"
        " directory: '" + str(trabajo).replace("\\", "/") + "'});\n"
        "return {movido: JSON.stringify(movido)};"
    )
    cid3 = crear(cliente, GUION_MUEVE)
    salida["mueve_estado"] = estado(cliente, cid3)
    salida["mueve_texto"] = eventos(cliente, cid3)
    salida["mueve_obs"] = observacion(cliente, cid3)
    viva = cliente.get("/api/sesion", headers=BEARER).json()
    salida["sesion_viva"] = viva.get("conversation", {}).get("id", "")
    salida["sesion_espacio"] = viva.get("conversation", {}).get("workspace", "")

    # 3. With `preguntar` the gate governs the action itself first.
    modo(cliente, "preguntar")
    cid4 = crear(cliente, "return 'listo-preguntar';")
    salida["preguntar_estado"] = estado(cliente, cid4)
    r = cliente.post(
        f"/api/conversations/{cid4}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "adelante"},
    )
    salida["preguntar_aceptar"] = r.status_code
    salida["preguntar_estado_final"] = estado(cliente, cid4, terminales=FINALES)
    salida["preguntar_texto"] = eventos(cliente, cid4)
    salida["preguntar_obs"] = observacion(cliente, cid4)

    # 4. A tool called from inside an accepted script cannot open a second
    #    confirmation: the refusal reaches the script as an error it can catch.
    GUION_ANIDADO = (
        "let visto = 'NO-LLAMO';\n"
        "try { await tools.glob({pattern: '*.txt'}); visto = 'SI-LLAMO'; }\n"
        "catch (e) { visto = 'NO-LLAMO ' + String(e.message).slice(0, 120); }\n"
        "return visto;"
    )
    cid5 = crear(cliente, GUION_ANIDADO)
    salida["anidado_estado"] = estado(cliente, cid5)
    r = cliente.post(
        f"/api/conversations/{cid5}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "adelante"},
    )
    salida["anidado_aceptar"] = r.status_code
    salida["anidado_estado_final"] = estado(cliente, cid5, terminales=FINALES)
    salida["anidado_texto"] = eventos(cliente, cid5)
    salida["anidado_obs"] = observacion(cliente, cid5)

    # 5. A deny rule of `permisos.toml` removes Code Mode: nothing runs.
    modo(cliente, "bypass")
    reglas(
        cliente, [{"herramienta": "execute", "patron": "*", "veredicto": "deny"}]
    )
    from multiagentg.application.command_gate import decidir_herramienta as _dh
    from multiagentg.domain.risk import SecurityRisk as _Riesgo
    from multiagentg.infrastructure.agent_server import gate_ejecucion as _puerta

    _ctx = _puerta.leer_contexto(str(trabajo))
    salida["reglas_leidas"] = [
        [r.herramienta, r.patron, r.veredicto] for r in _ctx.reglas
    ][:8]
    salida["ctx_permiso"] = str(_ctx.permiso)
    salida["decision_execute"] = str(
        _dh(
            solo_lectura=False,
            riesgo=_Riesgo.MEDIUM,
            contexto=_ctx,
            recurso=("execute", "*"),
            cwd=str(trabajo),
        )
    )
    estado_home = os.environ.get("MULTIAGENTG_HOME", "")
    antes = sorted(
        p.name for p in (Path(estado_home) / "codemode-runs").glob("*")
    )
    cid6 = crear(cliente, "return 'no debia correr';")
    salida["denegado_estado"] = estado(cliente, cid6, terminales=FINALES)
    salida["denegado_texto"] = eventos(cliente, cid6)
    salida["denegado_obs"] = observacion(cliente, cid6)
    despues = sorted(
        p.name for p in (Path(estado_home) / "codemode-runs").glob("*")
    )
    salida["sin_corrida"] = antes == despues
    reglas(cliente, [])

    salida["log"] = _copia.lineas[-30:]
    print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("codemode")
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


# --- The tool in the real registry ---------------------------------------------


def test_it_is_registered_with_the_name_an_agent_asks_for(resultado):
    assert resultado["registrada"] is True
    assert resultado["resuelta"] == ["execute"]
    assert resultado["esquema_nombre"] == "execute"
    assert resultado["esquema_requeridos"] == ["code"]
    # It runs code: it does not declare itself a read.
    assert resultado["solo_lectura"] is False


# --- A script, really run, with the catalog of the agent's own tools -----------


def _plano(texto: str) -> str:
    """The events as plain text: the JSON of the observation travels escaped
    inside them, and what is asserted is what the agent reads."""
    return texto.replace('\\"', '"')


def test_a_script_runs_and_its_answer_reaches_the_conversation(resultado):
    assert resultado["bypass_estado"] in ("finished", "idle")
    obs = _plano(resultado["bypass_obs"])
    assert '"ok": true' in obs
    # The catalog call went to the agent's own `glob`, over the workspace.
    assert "uno.txt" in obs
    assert "dos.txt" in obs


def test_the_catalog_is_the_agents_own_tools_and_no_more(resultado):
    # The conversation had `execute` and `glob`, plus the built-ins the vendor
    # attaches to every agent: the script sees those names, and NOT the tool
    # that is running it.
    assert '"nombres": ["finish", "glob", "think"]' in _plano(resultado["bypass_obs"])


def test_session_rename_changes_the_title_on_the_conversation_service(resultado):
    assert MARCA_RENOMBRE in resultado["titulo"]
    assert '"renamed"' in _plano(resultado["bypass_obs"])


def test_session_move_moves_the_live_session(resultado):
    assert resultado["mueve_estado"] in ("finished", "idle")
    assert '"ok": true' in _plano(resultado["mueve_obs"])
    viva = resultado["sesion_viva"].replace("-", "")
    assert viva == resultado["otra_id"].replace("-", "")
    assert resultado["sesion_espacio"].endswith("trabajo")


# --- The gate governs the action itself ----------------------------------------


def test_with_preguntar_the_gate_asks_before_anything_runs(resultado):
    # The confirmation of a generic tool is the vendor's own, not the tray of
    # mag: the conversation waits and it is accepted on the route of the
    # conversation itself, as the interface does.
    assert resultado["preguntar_estado"] == "waiting_for_confirmation"


def test_once_accepted_the_script_runs(resultado):
    assert resultado["preguntar_aceptar"] == 200
    assert resultado["preguntar_estado_final"] in ("finished", "idle")
    obs = _plano(resultado["preguntar_obs"])
    assert '"ok": true' in obs
    assert "listo-preguntar" in obs


# --- The gate governs what the script calls ------------------------------------


def test_a_tool_called_from_inside_cannot_open_a_second_confirmation(resultado):
    assert resultado["anidado_estado"] == "waiting_for_confirmation"
    assert resultado["anidado_estado_final"] in ("finished", "idle")
    obs = _plano(resultado["anidado_obs"])
    assert '"ok": true' in obs
    assert "NO-LLAMO" in obs
    assert "confirmation" in obs
    assert "SI-LLAMO" not in obs


# --- A deny rule removes code mode ---------------------------------------------


def test_a_deny_rule_of_execute_blocks_it_before_anything_runs(resultado):
    assert resultado["decision_execute"].startswith("Decision(accion=<Accion.DENEGAR")
    assert resultado["reglas_leidas"] == [["execute", "*", "deny"]]
    assert resultado["denegado_estado"] in ("finished", "error", "idle")
    assert resultado["denegado_obs"] == ""
    # Nothing ran: there is not even a run folder in the state dir.
    assert resultado["sin_corrida"] is True
