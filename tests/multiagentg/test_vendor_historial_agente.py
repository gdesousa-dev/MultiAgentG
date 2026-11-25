"""The wiring of the undo history, on the route the product takes (P-114).

`test_historial_agente.py` proves what the history does over a bare `FastAPI()`
and an agent of our own: which write leaves a step, which does not, and how
undoing and redoing move the tree and the record together. What nothing proved
is the wiring that makes the product serve it: `instalar_historial_agente` is
called once from `instalar_gate_ejecucion` —which wraps the vendored agent
before it and hangs the undo routes on the same app— and that installer is only
reached by `create_app` with the vendored server mounted. A regression there
(the call deleted, the routes left unhung, the execution seam no longer
wrapped) answered 404 on every undo route and no test went red.

The suite does not put `vendor/` on the path, so the vendored server is mounted
in a process of its own with it, by the same route `mag server` takes:
`create_app` with the server mounted and its lifespan started. Cost measured on
the workstation on 2026-11-25: 6.6 s of probe inside pytest (interpreter,
imports of the vendored server, mount and the requests), and 18.7 s on the first
run of a cold tree, when the vendored modules are still being compiled. The
same assertions with the vendored modules stubbed cost 0.2 s, and see none of
this: not whether the vendored server still imports, nor whether `create_app`
still calls the installer —which are precisely the links this file watches.

Nothing of the agent is run here: no model, no conversation, no turn. What is
measured is that the surface exists and authenticates, and that the seam of the
vendored agent is wrapped. Both marks are the installers' own idempotency
marks, so their presence says which installers ran over that class.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
#: The three routes the history serves, and nothing else of the same prefix:
#: the app also carries the manual undo of `mag_api` (`/api/deshacer/...`).
RUTAS = ("/api/deshacer/pasos", "/api/deshacer/deshacer", "/api/deshacer/rehacer")

SONDA = """
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import formato_tras_escritura as fmt
from multiagentg.infrastructure.agent_server import gate_ejecucion as puerta
from multiagentg.infrastructure.agent_server import historial_agente as historial
from openhands.sdk.agent import Agent

RUTAS = ("/api/deshacer/pasos", "/api/deshacer/deshacer", "/api/deshacer/rehacer")
datos = Path(sys.argv[1])
token = sys.argv[2]
app = a.create_app(
    auth_token=token,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
colgadas = sorted(r.path for r in app.routes if getattr(r, "path", "") in RUTAS)
# The capture seam is wrapped by the formatting install first and by this one
# after, so the snapshot before the write is the first thing and the one after
# already sees what the formatting left: both marks on the class say so.
marcas = {
    "historial": getattr(Agent._execute_action_event, historial._MARCA, False),
    "formato": getattr(Agent._execute_action_event, fmt._MARCA, False),
    "puerta": getattr(Agent._requires_user_confirmation, puerta._MARCA, False),
}
credencial = {"authorization": f"Bearer {token}"}
with TestClient(
    app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
) as cliente:
    sin_credencial = cliente.get("/api/deshacer/pasos")
    con_credencial = cliente.get("/api/deshacer/pasos", headers=credencial)
    # An empty body answers 422 (validation, before the handler runs): the
    # body goes in so that what answers is the credential, as in the GET.
    deshacer = cliente.post("/api/deshacer/deshacer", json={})
    rehacer = cliente.post("/api/deshacer/rehacer", json={})
print(
    "RESULTADO "
    + json.dumps(
        {
            "colgadas": colgadas,
            "marcas": marcas,
            "sin_credencial": sin_credencial.status_code,
            "con_credencial": con_credencial.status_code,
            "detalle": con_credencial.json().get("detail", ""),
            "deshacer": deshacer.status_code,
            "rehacer": rehacer.status_code,
        }
    )
)
"""


def test_el_historial_cuelga_sus_rutas_y_envuelve_al_agente_en_la_app_real(tmp_path):
    """Por el camino real: `create_app` con el vendor montado (P-114).

    Las rutas colgadas y el seam envuelto son lo que una regresión del cableado
    perdería en silencio: sin ellas las tres rutas responden 404, que es lo que
    aquí se comprueba que no pase.
    """
    casa, datos = tmp_path / "casa", tmp_path / "datos"
    casa.mkdir()
    datos.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(casa)
    entorno["USERPROFILE"] = str(casa)
    entorno["MULTIAGENTG_HOME"] = str(casa)
    # The state of the vendored server stays in this run's directories, never
    # in the ambient ones: an `OH_PERSISTENCE_DIR` from whoever runs the suite
    # would take the conversations out of `datos` and out of the measurement.
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos), TOKEN],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [
        linea for linea in proceso.stdout.splitlines() if linea.startswith("RESULTADO ")
    ]
    assert lineas, proceso.stdout + proceso.stderr
    resultado = json.loads(lineas[-1][len("RESULTADO ") :])

    assert resultado["colgadas"] == sorted(RUTAS), resultado
    # A route that does not hang answers 404 whatever the credential says; the
    # 401 is ours, from `autenticar_peticion`, and the 400 the handler itself
    # after authenticating a request that names no conversation.
    assert resultado["sin_credencial"] == 401, resultado
    assert resultado["deshacer"] == 401, resultado
    assert resultado["rehacer"] == 401, resultado
    assert resultado["con_credencial"] == 400, resultado
    assert "conversation" in resultado["detalle"], resultado
    assert resultado["marcas"] == {"historial": True, "formato": True, "puerta": True}
