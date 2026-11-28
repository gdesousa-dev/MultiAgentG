"""The agent's `apply_patch` tool on the real vendored server (B-28).

The suite runs without the vendor on the path, so this runs in a process of its
own with `vendor/` on it, like the other `test_vendor_*.py` files: the tool is
registered by the real mount (`create_app`), an executor applies ONE patch of
the four operations over real files, an agent with a fake model calls it for
real through the execution gate, and a rule that denies one path denies the
whole patch.

**Nothing here talks to a model.** The LLM is a local HTTP server that answers
with the tool call and then with the end of the turn, exactly as
`test_vendor_pregunta.py` does. What is checked:

1. one patch adds, updates, moves and deletes —the four operations, on real
   files—, and what it did is read back from the engine's own commit;
2. a credential is refused with its KIND, and nothing is written; a patch that
   does not match leaves the file untouched (the engine computes everything
   before the first write); an escaping path writes nothing outside;
3. the tool is registered under the name an agent asks for, with the shape the
   gate reads (`("edit", ruta)` per path), through the real `create_app`;
4. the real path answers 401 without a credential and NOT 404 (P-114's hole:
   a route nobody hung would answer 404, and the test would pass for the wrong
   reason);
5. with a `deny` rule on ONE path of the patch, the whole patch is denied and
   NO file of it is written —not even the ones nobody denied (ADR 0051).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

# El parche de las cuatro operaciones: actualizar, añadir, borrar y mover, en
# una sola llamada, sobre ficheros que existen (o no) de verdad en el taller.
PARCHE = """*** Begin Patch
*** Update File: notas.txt
@@
-uno
+UNO
*** Add File: dentro/nuevo.md
+primera linea
*** Delete File: sobra.txt
*** Update File: movido.txt
*** Move to: dentro/movido.txt
*** End Patch"""

SECRETO = """*** Begin Patch
*** Add File: credenciales.env
+API_KEY=sk-abcdefghijklmnopqrstuvwxyz
*** End Patch"""

NO_CUADRA = """*** Begin Patch
*** Update File: notas.txt
@@
-esta linea no esta
+otra
*** End Patch"""

ESCAPE = """*** Begin Patch
*** Add File: ../fuera.txt
+algo
*** End Patch"""

SONDA = (
    r"""
import json
import sys
import threading
import time
import types
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

# El orden de importación del vendor (sdk.agent → sdk.llm → sdk.tool →
# sdk.event) es el que evita el ciclo tool→security→event→llm→tool.
import openhands.sdk.agent  # noqa: F401
import openhands.sdk.llm  # noqa: F401
import openhands.sdk.tool  # noqa: F401
import openhands.sdk.event  # noqa: F401

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server.patch_tool import (
    PatchAction,
    PatchExecutor,
)

datos = Path(sys.argv[1])
PARCHE = """
    + json.dumps(PARCHE)
    + r"""
SECRETO = """
    + json.dumps(SECRETO)
    + r"""
NO_CUADRA = """
    + json.dumps(NO_CUADRA)
    + r"""
ESCAPE = """
    + json.dumps(ESCAPE)
    + r"""
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
FIN = ("finished", "error", "stuck")
salida = {}


def taller(nombre: str) -> Path:
    # Un taller con los tres ficheros que el parche toca.
    espacio = datos / nombre
    espacio.mkdir(parents=True)
    (espacio / "notas.txt").write_text("uno\ndos\n", encoding="utf-8")
    (espacio / "sobra.txt").write_text("fuera\n", encoding="utf-8")
    (espacio / "movido.txt").write_text("contenido\n", encoding="utf-8")
    return espacio


# --- 1. Las cuatro operaciones, sobre ficheros de verdad ---------------------

trabajo = taller("trabajo")
obs = PatchExecutor(trabajo)(PatchAction(patch=PARCHE), None)
salida["cuatro"] = {
    "error": obs.is_error,
    "texto": obs.text,
    "notas": (trabajo / "notas.txt").read_text(encoding="utf-8"),
    "nuevo": (trabajo / "dentro" / "nuevo.md").read_text(encoding="utf-8"),
    "sobra_existe": (trabajo / "sobra.txt").exists(),
    "movido_vacio": not (trabajo / "movido.txt").exists(),
    "movido_en": (trabajo / "dentro" / "movido.txt").read_text(encoding="utf-8"),
}

# --- 2. Una credencial, un parche que no cuadra y un escape -------------------

trabajo_secretos = taller("secretos")
obs = PatchExecutor(trabajo_secretos)(PatchAction(patch=SECRETO), None)
salida["secreto"] = {
    "error": obs.is_error,
    "texto": obs.text,
    "existe": (trabajo_secretos / "credenciales.env").exists(),
}

trabajo_invalido = taller("invalido")
antes = (trabajo_invalido / "notas.txt").read_text(encoding="utf-8")
obs = PatchExecutor(trabajo_invalido)(PatchAction(patch=NO_CUADRA), None)
salida["no_cuadra"] = {
    "error": obs.is_error,
    "texto": obs.text,
    "notas_igual": (trabajo_invalido / "notas.txt").read_text(encoding="utf-8")
    == antes,
    "nuevo_existe": (trabajo_invalido / "dentro").exists(),
}

trabajo_escape = taller("escape")
obs = PatchExecutor(trabajo_escape)(PatchAction(patch=ESCAPE), None)
salida["escape"] = {
    "error": obs.is_error,
    "texto": obs.text,
    "fuera_existe": (datos / "fuera.txt").exists(),
}

# --- 3. Registrada por el montaje real, con la forma que la puerta lee -------

# El montaje real es el que la registra: `create_app` instala las herramientas
# propias en el registro del vendor, igual que las del vendor.
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

from openhands.sdk.tool import Tool  # noqa: E402
from openhands.sdk.tool.registry import (  # noqa: E402
    list_registered_tools,
    resolve_tool,
)

conv = types.SimpleNamespace(workspace=types.SimpleNamespace(working_dir=str(trabajo)))
herramientas = resolve_tool(Tool(name="apply_patch"), conv)
esquema = herramientas[0].to_openai_tool()["function"]
salida["registro"] = {
    "registrada": "apply_patch" in list_registered_tools(),
    "nombre": [h.name for h in herramientas],
    "solo_lectura": herramientas[0].annotations.readOnlyHint,
    "destructiva": herramientas[0].annotations.destructiveHint,
    "esquema_nombre": esquema["name"],
    "esquema_requeridos": sorted(esquema["parameters"]["required"]),
    "ejecutor": type(herramientas[0].executor).__name__,
    "raiz": str(herramientas[0].executor.workspace_root),
}

with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    # 4. El camino real: la ruta existe y se autentica sola. Sin credencial es
    # un rechazo ANTES de leer el cuerpo, nunca una ruta que nadie colgó
    # (P-114); con ella, la misma ruta contesta.
    salida["sin_credencial"] = c.post(
        "/api/conversations", headers={"host": "127.0.0.1"}, json={}
    ).status_code
    salida["con_credencial"] = c.get(
        "/api/conversations/search", headers=SESION, params={"limit": 5}
    ).status_code

    # --- 5. El bucle real: el modelo falso pide el parche y la puerta decide --

    def modo(permiso):
        r = c.put(
            "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
        )
        assert r.status_code == 200, r.text

    def crear(directorio, texto="aplica el parche"):
        cuerpo = {
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": URL_LLM,
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "apply_patch"}],
            },
            "workspace": {"working_dir": str(directorio)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": texto}],
                "run": True,
            },
        }
        r = c.post("/api/conversations", headers=SESION, json=cuerpo)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def estado(cid, segundos=180):
        info = {}
        for _ in range(segundos * 10):
            time.sleep(0.1)
            info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
            if info["execution_status"] in FIN:
                return info["execution_status"]
        return "AGOTADO:" + info.get("execution_status", "?")

    def eventos(cid):
        r = c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
        return json.dumps(r.json())

    # El modelo falso: una llamada a `apply_patch` y el fin del turno. No hay
    # nadie al otro lado: es este mismo proceso.
    cuerpo_patch = json.dumps({"patch": PARCHE})

    class Falso(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            largo = int(self.headers.get("Content-Length", 0))
            mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
            ultimo = max(
                (i for i, m in enumerate(mensajes) if m.get("role") == "user"),
                default=-1,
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
                                "name": "apply_patch",
                                "arguments": cuerpo_patch,
                            },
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
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(respuesta)))
            self.end_headers()
            self.wfile.write(respuesta)

    llm = HTTPServer(("127.0.0.1", 0), Falso)
    threading.Thread(target=llm.serve_forever, daemon=True).start()
    URL_LLM = f"http://127.0.0.1:{llm.server_address[1]}/v1"

    modo("bypass")
    taller_permitido = taller("permitido")
    cid = crear(taller_permitido)
    salida["permitido_estado"] = estado(cid)
    salida["permitido"] = {
        "notas": (taller_permitido / "notas.txt").read_text(encoding="utf-8"),
        "nuevo": (taller_permitido / "dentro" / "nuevo.md").read_text(
            encoding="utf-8"
        ),
        "sobra_existe": (taller_permitido / "sobra.txt").exists(),
        "movido_vacio": not (taller_permitido / "movido.txt").exists(),
        "movido_en": (taller_permitido / "dentro" / "movido.txt").read_text(
            encoding="utf-8"
        ),
        "rechazo": "rejection_reason" in eventos(cid),
    }

    # Una regla `edit` deny sobre UNA ruta: el parche entero se deniega y no se
    # escribe ningún fichero, ni el de la ruta denegada ni los demás.
    (Path(sys.argv[2]) / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "edit"\npatron = "dentro/*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    taller_denegado = taller("denegado")
    cid = crear(taller_denegado)
    salida["denegado_estado"] = estado(cid)
    salida["denegado"] = {
        "notas_igual": (taller_denegado / "notas.txt").read_text(encoding="utf-8")
        == "uno\ndos\n",
        "nuevo_existe": (taller_denegado / "dentro" / "nuevo.md").exists(),
        "sobra_existe": (taller_denegado / "sobra.txt").exists(),
        "movido_existe": (taller_denegado / "movido.txt").exists(),
        "rechazo": "rejection_reason" in eventos(cid),
        "menciona": "dentro/nuevo.md" in eventos(cid),
    }

print("RESULTADO " + json.dumps(salida))
"""
)


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("patch")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos"), str(home)],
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


# --- 1. Un parche con las cuatro operaciones ---------------------------------


def test_un_parche_anade_actualiza_mueve_y_borra(resultado):
    cuatro = resultado["cuatro"]
    assert cuatro["error"] is False
    assert "update notas.txt" in cuatro["texto"]
    assert "add dentro/nuevo.md" in cuatro["texto"]
    assert "delete sobra.txt" in cuatro["texto"]
    assert "move movido.txt -> dentro/movido.txt" in cuatro["texto"]
    assert cuatro["notas"] == "UNO\ndos\n"
    assert cuatro["nuevo"] == "primera linea"
    assert cuatro["sobra_existe"] is False
    assert cuatro["movido_vacio"] is True
    assert cuatro["movido_en"] == "contenido\n"


# --- 2. Credencial, parche imposible y fuga del taller ------------------------


def test_un_parche_con_credencial_se_rechaza_con_su_tipo(resultado):
    secreto = resultado["secreto"]
    assert secreto["error"] is True
    assert "a provider key or token" in secreto["texto"]
    # El secreto no se repite en la respuesta.
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in secreto["texto"]
    assert secreto["existe"] is False


def test_un_parche_que_no_cuadra_no_escribe_nada(resultado):
    no_cuadra = resultado["no_cuadra"]
    assert no_cuadra["error"] is True
    assert no_cuadra["notas_igual"] is True
    assert no_cuadra["nuevo_existe"] is False


def test_no_se_escribe_fuera_del_taller(resultado):
    escape = resultado["escape"]
    assert escape["error"] is True
    assert escape["fuera_existe"] is False


# --- 3 y 4. Registrada en la app real, y el camino real autenticado -----------


def test_la_herramienta_queda_registrada_con_el_nombre_que_el_agente_pide(resultado):
    registro = resultado["registro"]
    assert registro["registrada"] is True
    assert registro["nombre"] == ["apply_patch"]
    assert registro["solo_lectura"] is False
    assert registro["destructiva"] is True
    assert registro["esquema_nombre"] == "apply_patch"
    assert registro["esquema_requeridos"] == ["patch"]
    assert registro["ejecutor"] == "PatchExecutor"
    assert registro["raiz"].endswith("trabajo")


def test_la_ruta_real_existe_y_sin_credencial_es_401_no_404(resultado):
    # La ruta del vendor está montada: sin credencial la auth contesta 401. Si
    # no lo estuviera, la respuesta sería 404 y el test pasaría por el motivo
    # equivocado (el hueco que dejó P-114).
    assert resultado["sin_credencial"] == 401
    assert resultado["con_credencial"] == 200


# --- 5. El bucle real: una ruta denegada deniega el parche entero -------------


def test_un_parche_permitido_se_aplica_en_el_bucle_real(resultado):
    permitido = resultado["permitido"]
    assert resultado["permitido_estado"] == "finished"
    assert permitido["notas"] == "UNO\ndos\n"
    assert permitido["nuevo"] == "primera linea"
    assert permitido["sobra_existe"] is False
    assert permitido["movido_vacio"] is True
    assert permitido["movido_en"] == "contenido\n"
    assert permitido["rechazo"] is False


def test_una_regla_edit_deny_niega_el_parche_entero_en_el_bucle_real(resultado):
    denegado = resultado["denegado"]
    assert resultado["denegado_estado"] == "finished"
    # El rechazo lo ve el agente, nombrando la ruta denegada.
    assert denegado["rechazo"] is True
    assert denegado["menciona"] is True
    # Y no se escribe NADA: ni la ruta denegada ni las que nadie negó.
    assert denegado["notas_igual"] is True
    assert denegado["nuevo_existe"] is False
    assert denegado["sobra_existe"] is True
    assert denegado["movido_existe"] is True
