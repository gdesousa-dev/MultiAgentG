"""Memory across two sessions of the product, through the agent's own MCP (P-121).

`test_engram_sonda.py` proves the adapter and the seeding apart. Here the whole
path runs: the server seeds Engram from the environment, a conversation takes
its MCP servers from the server's settings (what the interface does), the agent
calls the memory tools against a controlled fake Engram, and a second server
process asks for what the first one saved. A third process has an Engram that
does not start.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure.clave_secretos import asegurar_en_entorno
from tests.multiagentg.test_engram_sonda import ENGRAM_FALSO

RAIZ = Path(__file__).resolve().parents[2]
PLAZO_S = 600.0
DECISION = "el cerebro se elige en mag"
CREDENCIAL = "ghp_ABCDEFGHIJKLMNOP"

SONDA = r"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
llamadas = json.loads(sys.argv[2])
trabajo = datos / "trabajo"
trabajo.mkdir(exist_ok=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
        hechas = sum(1 for m in mensajes if m.get("role") == "tool")
        if hechas < len(llamadas):
            nombre, argumentos = llamadas[hechas]
            funcion = {"name": nombre, "arguments": json.dumps(argumentos)}
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"call_{hechas}", "type": "function", "function": funcion}
                ],
            }
            fin = "tool_calls"
        else:
            mensaje, fin = {"role": "assistant", "content": "hecho"}, "stop"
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
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
salida = {}
with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    c.put("/api/modos", headers=BEARER, json={"agent": "build", "permission": "bypass"})
    ajustes = c.get("/api/settings", headers=SESION).json()
    mcp = ajustes["agent_settings"]["mcp_config"]
    salida["sembrado"] = sorted(mcp)
    r = c.post(
        "/api/conversations",
        headers=SESION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": f"http://127.0.0.1:{servidor.server_address[1]}/v1",
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "terminal"}],
                "mcp_config": mcp,
            },
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "recuerda"}],
                "run": True,
            },
        },
    )
    salida["codigo"] = r.status_code
    salida["detalle"] = r.text[-1500:] if r.status_code != 201 else ""
    if r.status_code == 201:
        cid = r.json()["id"]
        limite = time.monotonic() + 300
        estado = "?"
        while time.monotonic() < limite:
            time.sleep(0.25)
            info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
            estado = info.get("execution_status")
            if estado in ("finished", "error", "stuck", "waiting_for_confirmation"):
                break
        salida["estado"] = estado
        salida["eventos"] = json.dumps(
            c.get(f"/api/conversations/{cid}/events/search", headers=SESION).json()[
                "items"
            ],
            ensure_ascii=False,
        )
    salida["vivo"] = c.get("/api/sesion", headers=BEARER).status_code

print("RESULTADO " + json.dumps(salida))
"""


def _correr(
    datos: Path, llamadas: list, comando_engram: list[str], sonda: str = ""
) -> dict:
    casa = datos / "home"
    casa.mkdir(parents=True, exist_ok=True)
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("MAG_ENGRAM")}
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    for variable in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
        entorno[variable] = str(casa)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno.pop("OH_SECRET_KEY", None)
    asegurar_en_entorno(casa, entorno)
    entorno["MAG_ENGRAM_COMANDO"] = comando_engram[0]
    entorno["MAG_ENGRAM_ARGUMENTOS"] = json.dumps(comando_engram[1:])
    proceso = subprocess.run(
        [sys.executable, "-c", sonda or SONDA, str(datos), json.dumps(llamadas)],
        cwd=datos,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def dos_sesiones(tmp_path_factory):
    base = tmp_path_factory.mktemp("engram-sesiones")
    falso = base / "engram_falso.py"
    falso.write_text(ENGRAM_FALSO, encoding="utf-8")
    almacen = base / "almacen.json"
    engram = [sys.executable, str(falso), str(almacen), str(base / "sesion.marca")]
    primera = _correr(
        base / "datos",
        [
            ["engram_mem_session_start", {"id": "s1", "directory": str(base)}],
            [
                "engram_mem_save",
                {"title": "la clave", "content": f"token={CREDENCIAL}"},
            ],
            ["engram_mem_save", {"title": "una decision", "content": DECISION}],
        ],
        engram,
    )
    segunda = _correr(
        base / "datos", [["engram_mem_search", {"query": "cerebro"}]], engram
    )
    guardado = almacen.read_text(encoding="utf-8") if almacen.exists() else ""
    return primera, segunda, guardado


def test_the_conversation_gets_the_seeded_engram(dos_sesiones):
    primera, _, _ = dos_sesiones
    assert primera["sembrado"] == ["engram"]
    assert primera["codigo"] == 201, primera["detalle"]
    assert primera["estado"] == "finished"


def test_what_one_session_saved_the_next_one_recalls(dos_sesiones):
    _, segunda, guardado = dos_sesiones
    assert DECISION in guardado
    assert segunda["estado"] == "finished"
    assert DECISION in segunda["eventos"]


def test_a_memory_with_a_credential_never_reaches_engram(dos_sesiones):
    primera, _, guardado = dos_sesiones
    assert CREDENCIAL not in guardado
    assert "una memoria no puede llevar" in primera["eventos"]


def test_an_engram_that_does_not_start_leaves_the_app_working(tmp_path):
    roto = [sys.executable, str(tmp_path / "no-existe.py")]
    resultado = _correr(tmp_path / "datos", [], roto)
    assert resultado["codigo"] == 201, resultado["detalle"]
    assert resultado["estado"] == "finished"
    assert resultado["vivo"] == 200


#: `mag run` itself, with the same scripted model behind a brain profile.
SONDA_RUN = (
    SONDA.split("servidor = HTTPServer")[0]
    + r"""
from multiagentg.presentation import cli

servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
estado = datos / "estado"
estado.mkdir(exist_ok=True)
(estado / "brains.toml").write_text(
    'default_profile = "falso"\n'
    "[[profiles]]\n"
    'name = "falso"\n'
    'kind = "openai_compatible"\n'
    f'base_url = "http://127.0.0.1:{servidor.server_address[1]}/v1"\n'
    'model = "modelo-falso"\n'
    'band = "A"\n'
    'api_key_env = ""\n',
    encoding="utf-8",
)
codigo = cli.main(
    ["run", "--state-dir", str(estado), "--repo", str(trabajo), "--json", "recuerda"]
)
print("RESULTADO " + json.dumps({"rc": codigo}))
"""
)


def test_mag_run_has_the_same_engram_as_the_other_entries(tmp_path):
    falso = tmp_path / "engram_falso.py"
    falso.write_text(ENGRAM_FALSO, encoding="utf-8")
    almacen = tmp_path / "almacen.json"
    llamadas = [
        ["engram_mem_session_start", {"id": "s1", "directory": str(tmp_path)}],
        ["engram_mem_save", {"title": "una decision", "content": DECISION}],
    ]
    resultado = _correr(
        tmp_path / "datos",
        llamadas,
        [sys.executable, str(falso), str(almacen), str(tmp_path / "sesion.marca")],
        sonda=SONDA_RUN,
    )
    assert almacen.exists(), resultado
    assert DECISION in almacen.read_text(encoding="utf-8")
