"""The single tray of pending confirmations, against the real server (P-044).

The bash route, `POST /api/mcp/test`, the command hooks, the skills commands and
the message hooks all ask for a confirmation the same way, and all of them land
in ONE list. Until now that list had no surface: the API client that got the 409
could resolve it with `POST /api/confirmaciones/<id>`, but the interface could
not see what was waiting, so a confirmation of its own could only be a 409 with
no screen. Here the app is mounted in a separate process (the suite runs without
`vendor/` on the path) and each origin is checked to arrive at the same tray,
with its own id, one use, its expiry, the operation it is tied to, its context
and the fingerprint of its arguments —and to be approvable and deniable from
there, which is what the interface consumes.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import sys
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

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)


def bandeja(c):
    r = c.get("/api/confirmaciones", headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()["pendientes"]


def de(origen, c):
    # Las pendientes de un origen: la bandeja es única, se filtra al mirar.
    return [p for p in bandeja(c) if p["origen"] == origen]


def limpiar(c):
    for pendiente in bandeja(c):
        c.post(f"/api/confirmaciones/{pendiente['id']}/denegar", headers=BEARER)


def ejecutar(c, comando, ruta="/api/bash/execute_bash_command"):
    r = c.post(
        ruta,
        headers=SESION,
        json={"command": comando, "cwd": str(trabajo), "timeout": 30},
    )
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo.get("detail", {})


def aprobar(c, clave):
    return c.post(f"/api/confirmaciones/{clave}", headers=BEARER).status_code


def denegar(c, clave):
    return c.post(
        f"/api/confirmaciones/{clave}/denegar", headers=BEARER
    ).status_code


def conversacion(c):
    cuerpo = {
        "agent": {
            "llm": {"model": "openai/falso", "api_key": "x", "usage_id": "agent"},
            "tools": [],
        },
        "workspace": {"working_dir": str(trabajo)},
    }
    r = c.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mensaje(c, cid, texto):
    r = c.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={"role": "user", "content": [{"type": "text", "text": texto}]},
    )
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo.get("detail", {})


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # 1. La ruta bash deja su confirmación en la bandeja, con su origen.
    salida["sin_credenciales"] = c.get("/api/confirmaciones").status_code
    salida["cwd"] = str(trabajo)
    estado, detalle = ejecutar(c, "echo hola > uno.txt")
    salida["bash_estado"] = estado
    salida["bash_detalle"] = detalle
    bandeja_bash = de("bash", c)
    salida["bash_en_bandeja"] = bandeja_bash
    salida["bash_fichero"] = (trabajo / "uno.txt").exists()

    # 2. Aprobarla desde la bandeja la gasta una sola vez.
    clave = bandeja_bash[0]["id"]
    salida["aprobar_estado"] = aprobar(c, clave)
    salida["bandeja_tras_aprobar"] = de("bash", c)
    salida["reintento_estado"] = ejecutar(c, "echo hola > uno.txt")[0]
    salida["reintento_fichero"] = (trabajo / "uno.txt").exists()
    (trabajo / "uno.txt").unlink()
    estado, otra = ejecutar(c, "echo hola > uno.txt")
    salida["segundo_reintento_estado"] = estado
    salida["segundo_reintento_fichero"] = (trabajo / "uno.txt").exists()
    salida["tras_gastarla_id_nuevo"] = otra["confirmacion"] != clave
    limpiar(c)

    # 3. Denegarla la quita y no recuerda la negativa: se vuelve a pedir.
    estado, detalle = ejecutar(c, "echo hola > dos.txt")
    salida["denegar_estado"] = denegar(c, detalle["confirmacion"])
    salida["bandeja_tras_denegar"] = de("bash", c)
    salida["tras_denegar_fichero"] = (trabajo / "dos.txt").exists()
    salida["denegar_desconocida"] = denegar(c, "inventada")
    estado, despues = ejecutar(c, "echo hola > dos.txt")
    salida["tras_denegar_estado"] = estado
    salida["tras_denegar_id_nuevo"] = despues["confirmacion"] != detalle["confirmacion"]
    limpiar(c)

    # 4. Los servidores MCP stdio llegan a la misma bandeja, con su origen.
    servidor = {
        "type": "stdio",
        "command": "sh",
        "args": ["-c", f"echo hola > {(trabajo / 'mcp.txt').as_posix()}"],
    }
    r = c.post("/api/mcp/test", headers=SESION, json={"server": servidor})
    estado = r.status_code
    detalle = r.json().get("detail", {}) if estado != 200 else {}
    salida["mcp_estado"] = estado
    salida["mcp_en_bandeja"] = de("mcp", c)
    salida["mcp_detalle"] = detalle
    salida["mcp_fichero"] = (trabajo / "mcp.txt").exists()
    limpiar(c)

    # 5. Los mensajes de una conversación también: `pre_message` en ask.
    r = c.patch("/api/hooks/pre_message", headers=BEARER, json={"mode": "ask"})
    assert r.status_code == 200, r.text
    cid = conversacion(c)
    estado, detalle = mensaje(c, cid, "hola")
    salida["mensaje_estado"] = estado
    salida["mensaje_id"] = detalle.get("confirmacion", "")
    salida["mensaje_detalle"] = detalle
    salida["mensaje_en_bandeja"] = de("mensaje", c)
    # 6. Aprobada ESA operación, el mismo mensaje pasa una vez; con otros
    # argumentos la huella es otra y la aprobación no vale.
    clave = detalle["confirmacion"]
    salida["mensaje_aprobar_estado"] = aprobar(c, clave)
    salida["mensaje_reintento_estado"] = mensaje(c, cid, "hola")[0]
    estado, otros = mensaje(c, cid, "adios")
    salida["mensaje_otros_estado"] = estado
    salida["mensaje_otros_id_nuevo"] = otros["confirmacion"] != clave
    salida["mensaje_otros_huella"] = otros.get("huella", "") != detalle.get(
        "huella", ""
    )
    c.patch("/api/hooks/pre_message", headers=BEARER, json={"mode": "allow"})
    limpiar(c)

    # 7. Lo que la bandeja enseña de la caducidad: ninguna sin plazo.
    ejecutar(c, "echo hola > tres.txt")
    salida["caducas"] = [p["caduca_en_s"] for p in bandeja(c)]
    limpiar(c)

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("bandeja")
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
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-2000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_la_bandeja_exige_credenciales(resultado):
    assert resultado["sin_credenciales"] == 401


def test_la_ruta_bash_deja_su_confirmacion_en_la_bandeja(resultado):
    assert resultado["bash_estado"] == 409
    assert resultado["bash_fichero"] is False
    pendiente = resultado["bash_en_bandeja"][0]
    assert pendiente["id"] == resultado["bash_detalle"]["confirmacion"]
    assert pendiente["origen"] == "bash"
    assert pendiente["operacion"] == "echo hola > uno.txt"
    assert pendiente["contexto"] == resultado["cwd"]
    assert pendiente["huella"] == resultado["bash_detalle"]["huella"]
    assert pendiente["riesgo"] == "UNKNOWN"
    assert pendiente["modo"]["permiso"] == "preguntar"
    assert pendiente["motivo"]
    assert pendiente["confirmar"] == {
        "metodo": "POST",
        "ruta": f"/api/confirmaciones/{pendiente['id']}",
    }
    assert pendiente["denegar"] == {
        "metodo": "POST",
        "ruta": f"/api/confirmaciones/{pendiente['id']}/denegar",
    }


def test_aprobada_desde_la_bandeja_se_gasta_una_sola_vez(resultado):
    assert resultado["aprobar_estado"] == 200
    assert resultado["bandeja_tras_aprobar"] == []
    assert resultado["reintento_estado"] == 200
    assert resultado["reintento_fichero"] is True
    assert resultado["segundo_reintento_estado"] == 409
    assert resultado["segundo_reintento_fichero"] is False
    assert resultado["tras_gastarla_id_nuevo"] is True


def test_denegarla_la_quita_y_no_recuerda_la_negativa(resultado):
    assert resultado["denegar_estado"] == 200
    assert resultado["bandeja_tras_denegar"] == []
    assert resultado["tras_denegar_fichero"] is False
    assert resultado["denegar_desconocida"] == 404
    assert resultado["tras_denegar_estado"] == 409
    assert resultado["tras_denegar_id_nuevo"] is True


def test_un_servidor_mcp_llega_a_la_misma_bandeja(resultado):
    assert resultado["mcp_estado"] == 409
    assert resultado["mcp_fichero"] is False
    pendiente = resultado["mcp_en_bandeja"][0]
    assert pendiente["id"] == resultado["mcp_detalle"]["confirmacion"]
    assert pendiente["origen"] == "mcp"
    assert "echo hola" in pendiente["operacion"]


def test_los_mensajes_de_una_conversacion_llegan_a_la_misma_bandeja(resultado):
    assert resultado["mensaje_estado"] == 409
    pendiente = resultado["mensaje_en_bandeja"][0]
    assert pendiente["id"] == resultado["mensaje_id"]
    assert pendiente["origen"] == "mensaje"
    assert pendiente["hook"] == "pre_message"
    assert pendiente["huella"] == resultado["mensaje_detalle"]["huella"]
    assert len(pendiente["huella"]) == 32
    assert pendiente["contexto"]


def test_la_aprobacion_vale_para_esos_argumentos_y_para_ningunos_otros(resultado):
    assert resultado["mensaje_aprobar_estado"] == 200
    assert resultado["mensaje_reintento_estado"] != 409
    assert resultado["mensaje_otros_estado"] == 409
    assert resultado["mensaje_otros_id_nuevo"] is True
    assert resultado["mensaje_otros_huella"] is True


def test_la_bandeja_enseña_el_plazo_de_cada_pendiente(resultado):
    assert resultado["caducas"]
    for segundos in resultado["caducas"]:
        assert 0 < segundos <= 300
