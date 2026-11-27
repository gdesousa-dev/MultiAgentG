"""The automations the canvas manages, on the real app the product mounts (P-103).

A real server (`create_app` with `automatizaciones`, uvicorn on loopback, the same
wiring `mag server` uses) in a process apart, with `vendor/` on the path: the
suite does not put it there and the vendored SDK is slow to import, so the
scenario runs once and every test reads a part of what was observed.

What is checked is what P-103 asked for: an automation is created, seen, edited and
deleted from the product's own surface, and what it runs goes through the
execution gate. Everything false here is the automation's brain —one declared
`brains.toml` with one active model and one disabled— and nothing else: the
routes, the service, the store, the registry and the gate are the product's own.

The route's existence is asserted the way P-114's hole demands: without a
credential the answer is a refusal, never a route nobody hung.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32

# The fake brain of these tests: one declared profile, one active model and one
# disabled. The file's shape is the product's (`brains.toml`, read by the same
# registry `mag_api` uses for the agents of P-125).
CEREBROS = """
default_profile = "local"

[[profiles]]
name = "local"
kind = "openai_compatible"
base_url = "http://127.0.0.1:11434/v1"
model = "qwen2.5-coder"
api_key_env = ""
band = "A"

  [[profiles.models]]
  id = "qwen2.5-coder"
  status = "active"

  [[profiles.models]]
  id = "apagado"
  status = "active"
  enabled = false
"""

PROBE = r'''
import json
import os
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx

TOKEN = "t" * 32
BEARER = {"Authorization": "Bearer " + TOKEN}

BRAINS = """__CEREBROS__"""

datos = Path(sys.argv[1])
estado = datos / "estado"
estado.mkdir(parents=True, exist_ok=True)

# The state directory the product reads: the switch is on, the gate's mode is the
# one that asks, and the brain the automation names is the one declared here.
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["HOME"] = str(estado)
os.environ["USERPROFILE"] = str(estado)
(estado / "brains.toml").write_text(BRAINS, encoding="utf-8")
(estado / "prefs.toml").write_text(
    '[agent]\nmode = "build"\npermission = "preguntar"\n', encoding="utf-8"
)
# No rule of its own: a command asks, which is what makes a run without nobody
# in front of it a refusal with a reason rather than a silent pass.
(estado / "permisos.toml").write_text("", encoding="utf-8")

import uvicorn

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.automatizaciones import (
    ConfigAutomatizaciones,
    Topes,
)


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


puerto = puerto_libre()
config = ConfigAutomatizaciones(
    carpeta=estado / "automatizaciones",
    puerto=puerto,
    token=TOKEN,
    topes=Topes(),
)
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=estado / "conversations",
    workspace_path=estado / "workspace",
    automatizaciones=config,
)
servidor = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
)
hilo = threading.Thread(target=servidor.run, daemon=True)
hilo.start()
base = f"http://127.0.0.1:{puerto}"
fin = time.monotonic() + 120
while time.monotonic() < fin:
    try:
        if httpx.get(base + "/api/server_info", timeout=3).status_code == 200:
            break
    except httpx.HTTPError:
        pass
    time.sleep(0.5)
else:
    raise SystemExit("el servidor no arrancó")

salida = {"puerto": puerto}


def cuerpo(respuesta):
    try:
        return respuesta.json()
    except ValueError:
        return {}


with httpx.Client(base_url=base, timeout=60, trust_env=False) as c:
    # The route exists and authenticates by itself: with no credential the
    # answer is a refusal, never a route nobody hung (P-114).
    salida["sin_credencial"] = c.get("/api/automatizaciones").status_code
    salida["con_credencial"] = c.get("/api/automatizaciones", headers=BEARER).status_code
    salida["origen_ajeno"] = c.get(
        "/api/automatizaciones",
        headers={**BEARER, "Origin": "https://tercero.invalid"},
    ).status_code
    salida["estado"] = cuerpo(c.get("/api/automatizaciones", headers=BEARER))

    borrador = {
        "name": "Resumen",
        "prompt": "resume el repo cada mañana",
        "programa": "0 9 * * *",
        "brain": "local",
    }
    # A draft with a credential is refused by its kind, never by its content.
    con_secreto = c.post("/api/automatizaciones", headers=BEARER, json={
        **borrador,
        "name": "Con secreto",
        "prompt": "entra con sk-abcdefghijklmnopqrstuvwxyz",
    })
    salida["secreto"] = {
        "estado": con_secreto.status_code,
        "motivo": cuerpo(con_secreto).get("detail", ""),
    }
    # A brain nobody declares, and a model that is not active for the brain, are
    # refused with their reasons.
    fantasma = c.post("/api/automatizaciones", headers=BEARER, json={
        **borrador, "name": "Fantasma", "brain": "nube",
    })
    salida["cerebro_fantasma"] = {
        "estado": fantasma.status_code,
        "motivo": cuerpo(fantasma).get("detail", ""),
    }
    apagado = c.post("/api/automatizaciones", headers=BEARER, json={
        **borrador, "name": "Apagado", "model": "apagado",
    })
    salida["modelo_apagado"] = {
        "estado": apagado.status_code,
        "motivo": cuerpo(apagado).get("detail", ""),
    }
    # Create: through the service's own routes, with the projection written.
    creada = c.post("/api/automatizaciones", headers=BEARER, json={
        **borrador, "zona": "Europe/Madrid",
    })
    salida["crear"] = creada.status_code
    salida["creada"] = cuerpo(creada)
    fila = salida["creada"].get("automatizacion") or {}
    identificador = str(fila.get("id", ""))
    salida["identificador"] = identificador
    ruta_toml = estado / "automatizaciones.toml"
    salida["toml_creada"] = (
        ruta_toml.read_text(encoding="utf-8") if ruta_toml.exists() else ""
    )
    salida["segunda"] = c.post(
        "/api/automatizaciones", headers=BEARER, json=borrador
    ).status_code
    # See: the service holds the record, through its own store. Its session
    # confirms after sending the answer, so the list is given a moment.
    salida["en_el_servicio"] = {}
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        lista = cuerpo(c.get("/api/automation/v1", headers={"X-Session-API-Key": TOKEN}))
        if any(a["id"] == identificador for a in lista.get("automations", [])):
            salida["en_el_servicio"] = lista
            break
        time.sleep(0.5)
    # Edit: the programme and the model, in the service and in the projection.
    editada = c.patch(
        f"/api/automatizaciones/{identificador}",
        headers=BEARER,
        json={"programa": "30 8 * * 1", "model": "qwen2.5-coder"},
    )
    salida["editar"] = editada.status_code
    salida["editada"] = cuerpo(editada)
    salida["disparo_editado"] = {}
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        registro = cuerpo(
            c.get(
                f"/api/automation/v1/{identificador}",
                headers={"X-Session-API-Key": TOKEN},
            )
        )
        if registro.get("trigger", {}).get("schedule") == "30 8 * * 1":
            salida["disparo_editado"] = registro["trigger"]
            break
        time.sleep(0.5)
    # Delete: nothing is left half-declared, in the projection or in the service.
    salida["borrar"] = c.delete(
        f"/api/automatizaciones/{identificador}", headers=BEARER
    ).status_code
    salida["tras_borrar"] = cuerpo(
        c.get("/api/automatizaciones", headers=BEARER)
    )["automatizaciones"]
    salida["fuera_del_servicio"] = False
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        lista = cuerpo(
            c.get("/api/automation/v1", headers={"X-Session-API-Key": TOKEN})
        )
        if not any(a["id"] == identificador for a in lista.get("automations", [])):
            salida["fuera_del_servicio"] = True
            break
        time.sleep(0.5)

# The gate: the run folder the service works in is a run space, so what an
# automation runs goes through the execution gate like anything else.
from multiagentg.application.command_gate import ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    pasar_por_la_puerta,
    politica_para_conversacion_nueva,
)
from multiagentg.infrastructure.automatizaciones import politica


class _Accion:
    tool_name = "terminal"
    id = "a"
    security_risk = "UNKNOWN"
    action = type("A", (), {"command": "touch x"})()


class _Estado:
    def __init__(self, carpeta):
        self.bloqueadas = {}
        self.execution_status = "idle"
        self.workspace = type("E", (), {"working_dir": str(carpeta)})()

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


raiz = config.raiz_de_corridas
salida["raiz_de_corridas"] = str(raiz)
salida["es_espacio_de_corrida"] = politica.es_espacio_de_corrida(raiz / str(uuid.uuid4()))
estado_puerta = _Estado(raiz / str(uuid.uuid4()))
pidio = pasar_por_la_puerta(
    {"terminal": type("H", (), {"annotations": None})()}, estado_puerta, [_Accion()], "E"
)
salida["puerta"] = {"pidio": pidio, "motivo": estado_puerta.bloqueadas.get("a")}
contexto = ContextoDePuerta(agente=AgentMode.BUILD, permiso=PermissionMode.PREGUNTAR)
pedida = object()
salida["sin_supervision_lo_mismo"] = (
    politica_para_conversacion_nueva(pedida, contexto, sin_supervision=True) is pedida
)

servidor.should_exit = True
hilo.join(timeout=20)
print("RESULTADO " + json.dumps(salida), flush=True)
os._exit(0)
'''

PROBE = PROBE.replace("__CEREBROS__", CEREBROS.strip())


def _correr(tmp: Path) -> dict:
    entorno = dict(os.environ)
    previo = entorno.get("PYTHONPATH")
    ruta = [str(RAIZ / "src"), str(RAIZ / "vendor")] + ([previo] if previo else [])
    entorno["PYTHONPATH"] = os.pathsep.join(ruta)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno["PYTHONUTF8"] = "1"
    proceso = subprocess.run(
        [sys.executable, "-c", PROBE, str(tmp)],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("automatizaciones"))


def test_the_route_is_mounted_and_authenticates(sonda):
    assert sonda["sin_credencial"] == 401
    assert sonda["sin_credencial"] != 404
    assert sonda["con_credencial"] == 200
    assert sonda["origen_ajeno"] == 403


def test_the_state_says_it_is_on_and_offers_the_declared_brains(sonda):
    estado = sonda["estado"]
    assert estado["on"] is True
    cerebros = {c["name"]: c for c in estado["cerebros"]}
    assert "local" in cerebros
    assert cerebros["local"]["modelos"] == ["qwen2.5-coder"]
    assert estado["automatizaciones"] == []


def test_a_draft_with_a_credential_is_refused_by_its_kind(sonda):
    visto = sonda["secreto"]
    assert visto["estado"] == 400
    assert "credencial" in visto["motivo"] or "secreto" in visto["motivo"].lower()
    # The credential itself never comes back in the reason.
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in visto["motivo"]


def test_an_undeclared_brain_or_an_inactive_model_is_refused(sonda):
    fantasma = sonda["cerebro_fantasma"]
    assert fantasma["estado"] == 400
    assert "brains.toml" in fantasma["motivo"]
    apagado = sonda["modelo_apagado"]
    assert apagado["estado"] == 400
    assert "modelo activo" in apagado["motivo"]


def test_it_is_created_seen_edited_and_deleted(sonda):
    assert sonda["crear"] == 200, sonda["creada"]
    creada = sonda["creada"]["automatizacion"]
    assert creada["name"] == "Resumen"
    assert creada["brain"] == "local"
    identificador = sonda["identificador"]
    assert identificador != ""
    # The service holds the record, through its own store.
    ids = [a["id"] for a in sonda["en_el_servicio"]["automations"]]
    assert identificador in ids
    # A repeated name is refused with its reason.
    assert sonda["segunda"] == 400
    # The edit lands in the service and in the projection.
    assert sonda["editar"] == 200
    assert sonda["editada"]["automatizacion"]["model"] == "qwen2.5-coder"
    assert sonda["disparo_editado"]["schedule"] == "30 8 * * 1"
    # The delete leaves nothing half-declared.
    assert sonda["borrar"] == 200
    assert sonda["tras_borrar"] == []
    assert sonda["fuera_del_servicio"] is True


def test_the_projection_lives_in_the_state_file_the_product_reads(sonda):
    toml = sonda["toml_creada"]
    assert "[[automatizaciones]]" in toml
    assert 'brain = "local"' in toml
    assert 'id = "' in toml
    # The credential the draft carried never reached the file.
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in toml


def test_what_an_automation_runs_goes_through_the_execution_gate(sonda):
    # The run folder is a run space: nobody is there to confirm.
    assert sonda["es_espacio_de_corrida"] is True
    assert sonda["puerta"]["pidio"] is False
    assert "sin nadie delante" in sonda["puerta"]["motivo"]
    assert sonda["sin_supervision_lo_mismo"] is True
