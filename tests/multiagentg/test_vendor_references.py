"""The wiring of the references, on the route the product takes (P-127).

`test_references.py` proves what the references do over a bare `FastAPI()`: what
is stored, what is refused and what the routes answer. What nothing proved is
the mount that makes the product serve them: `registrar_rutas` is called once
from `_registrar_rutas_propias`, next to the registration of P-113's
export/import, and that call only exists with the vendored server behind it.
A regression there (the call deleted, the routes left unhung) answered 404 on
every reference route and no test went red — the same silence the P-114 audit
found in the history wiring.

The suite does not put `vendor/` on the path, so the vendored server is mounted
in a process of its own with it, by the same route `mag server` takes:
`create_app` with the server mounted and its lifespan started. Cost measured on
the workstation on 2026-11-25: 9.5 s of probe inside pytest (interpreter,
imports of the vendored server, mount and the requests).

Nothing is run here either: no model, no turn, no agent. What is measured is
that the surface exists, that it authenticates, and that a reference added
through it lands in the conversation's own folder —the persistence the vendored
server writes, not a store of ours that only the bare app knows about.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
#: The name of one conversation of this run: the folder and its id are the
#: vendored server's own rules, the ones `exportacion` applies (hex, no dashes).
CID = "3f6b1c2e4d5a4b7c8d9e0f1a2b3c4d5e"
#: The paths the three routes hang from: two, because GET and POST share the
#: collection's own. The app also carries P-113's export/import under the same
#: prefix (`/api/conversations/{id}/export`), so a path that matches it is not
#: one of these.
RUTAS = (
    "/api/conversations/{conversation_id}/references",
    "/api/conversations/{conversation_id}/references/{reference_id}",
)
#: The same two paths, without repetition: what a set of the hung routes has to
#: answer for the three of them to be there.
RUTAS_DISTINTAS = tuple(sorted(set(RUTAS)))

SONDA = """
import json
import sys
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

RUTAS = (
    "/api/conversations/{conversation_id}/references",
    "/api/conversations/{conversation_id}/references/{reference_id}",
)
datos = Path(sys.argv[1])
token = sys.argv[2]
cid = sys.argv[3]
conversations = datos / "conversations"
espacio = datos / "espacio"
espacio.mkdir(parents=True, exist_ok=True)
conversations.mkdir(parents=True, exist_ok=True)
# One conversation, as the vendored server writes it on disk: the same files
# `exportacion` writes when a file is imported, which is the only other way this
# product puts a folder in place from outside. `meta.json` is the file that
# makes it exist, and it carries the workspace the gate reads.
carpeta = conversations / cid
# The same id with dashes: the canvas names it that way, the folder without
# them, and both name the same conversation (`exportacion.id_valido`).
identificador = str(UUID(cid))
(carpeta / "events").mkdir(parents=True)
evento = {
    "id": "11111111-1111-4111-8111-111111111111",
    "timestamp": "2026-11-25T10:00:00.000000",
    "source": "user",
    "parent_id": None,
    "llm_message": {
        "role": "user",
        "content": [{"cache_prompt": False, "type": "text", "text": "hola"}],
        "thinking_blocks": [],
    },
    "activated_skills": [],
    "extended_content": [],
    "kind": "MessageEvent",
}
(carpeta / "events" / "event-00000-11111111-1111-4111-8111-111111111111.json").write_text(
    json.dumps(evento), encoding="utf-8"
)
(carpeta / "events" / ".eventlog-len-1.marker").write_text("", encoding="utf-8")
(carpeta / "meta.json").write_text(
    json.dumps(
        {
            "id": identificador,
            "title": "la de las referencias",
            "workspace": {"working_dir": str(espacio), "kind": "LocalWorkspace"},
        }
    ),
    encoding="utf-8",
)
(carpeta / "base_state.json").write_text(
    json.dumps(
        {
            "id": identificador,
            "execution_status": "idle",
            "persistence_dir": str(carpeta),
            "workspace": {"working_dir": str(espacio), "kind": "LocalWorkspace"},
        }
    ),
    encoding="utf-8",
)
app = a.create_app(
    auth_token=token,
    conversations_path=conversations,
    workspace_path=espacio,
)
colgadas = sorted(
    {ruta.path for ruta in app.routes if getattr(ruta, "path", "") in RUTAS}
)
credencial = {"authorization": f"Bearer {token}"}
with TestClient(
    app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
) as cliente:
    # Without a credential the answer is ours (401), and never a 404: a route
    # that is not hung answers 404 whatever the credential says.
    sin_credencial = {
        "get": cliente.get("/api/conversations/%s/references" % cid).status_code,
        "post": cliente.post(
            "/api/conversations/%s/references" % cid, json={}
        ).status_code,
        "delete": cliente.delete(
            "/api/conversations/%s/references/ref-1" % cid
        ).status_code,
    }
    # With one, the very same routes are the ones P-127 registered: the
    # conversation is read from the folder of this run and the record is
    # written into it, which is the persistence the vendored server owns.
    listado = cliente.get(
        "/api/conversations/%s/references" % cid, headers=credencial
    )
    anadida = cliente.post(
        "/api/conversations/%s/references" % cid,
        json={"target": "notas/dentro.txt", "note": "dentro"},
        headers=credencial,
    )
    despues = cliente.get(
        "/api/conversations/%s/references" % cid, headers=credencial
    )
    # P-113's export of the very same conversation carries what it points at:
    # the reference, in the document, with the same payload the route answered.
    exportado = cliente.get(
        "/api/conversations/%s/export" % cid, headers=credencial
    )
    quitada = cliente.delete(
        "/api/conversations/%s/references/ref-1" % cid, headers=credencial
    )
    vacia = cliente.get(
        "/api/conversations/%s/references" % cid, headers=credencial
    )
registro = carpeta / "references.json"
print(
    "RESULTADO "
    + json.dumps(
        {
            "colgadas": colgadas,
            "sin_credencial": sin_credencial,
            "listado": listado.status_code,
            "listado_referencias": listado.json().get("references")
            if listado.status_code == 200
            else None,
            "anadida": anadida.status_code,
            "anadida_id": anadida.json().get("id") if anadida.status_code == 201 else None,
            "anadida_referencia": anadida.json() if anadida.status_code == 201 else None,
            "despues": [r.get("id") for r in despues.json()["references"]]
            if despues.status_code == 200
            else None,
            "exportado": exportado.status_code,
            "exportado_referencias": exportado.json().get("referencias")
            if exportado.status_code == 200
            else None,
            "quitada": quitada.status_code,
            "vacia": vacia.json().get("references") if vacia.status_code == 200 else None,
            "registro_escrito": registro.is_file(),
            "registro_referencias": len(json.loads(registro.read_text(encoding="utf-8"))["references"])
            if registro.is_file()
            else 0,
        }
    )
)
"""


def test_las_referencias_cuelgan_sus_rutas_en_la_app_real(tmp_path):
    """Por el camino real: `create_app` con el vendor montado (P-127).

    Las rutas colgadas y el 401 sin credencial son lo que una regresión del
    cableado perdería en silencio: sin ellas las tres rutas responden 404, que
    es lo que aquí se comprueba que no pase. Con credencial, la misma ruta lee
    y escribe la carpeta de la conversación: el registro de este run existe en
    disco, que es la persistencia que el servidor vendido administra.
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
        [sys.executable, "-c", SONDA, str(datos), TOKEN, CID],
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

    assert resultado["colgadas"] == list(RUTAS_DISTINTAS), resultado
    # A route that does not hang answers 404 whatever the credential says; the
    # 401 is ours, from `autenticar_peticion`, and it answers before any read of
    # the persistence.
    assert resultado["sin_credencial"] == {"get": 401, "post": 401, "delete": 401}, (
        resultado
    )
    # The authenticated route reaches the store of the conversation the vendored
    # server serves: an empty list, then the reference added, then the one that
    # was removed, with the record written into the conversation's own folder.
    assert resultado["listado"] == 200, resultado
    assert resultado["listado_referencias"] == [], resultado
    assert resultado["anadida"] == 201, resultado
    assert resultado["anadida_id"] == "ref-1", resultado
    assert resultado["despues"] == ["ref-1"], resultado
    # And what it points at travels out with it (P-113 + P-127): the export of
    # the mounted server carries the reference the route just stored.
    assert resultado["exportado"] == 200, resultado
    assert resultado["exportado_referencias"] == [resultado["anadida_referencia"]], (
        resultado
    )
    assert resultado["quitada"] == 200, resultado
    assert resultado["vacia"] == [], resultado
    # The record is a file of the conversation's own folder —the one the
    # vendored server serves— and the last write is what it holds.
    assert resultado["registro_escrito"] is True, resultado
    assert resultado["registro_referencias"] == 0, resultado
