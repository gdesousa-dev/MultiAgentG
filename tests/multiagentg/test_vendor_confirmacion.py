"""La ruta bash del servidor vendido pasa por la puerta de ejecución (P-021).

Con `mag server` real, `POST /api/bash/execute_bash_command` ejecutaba lo que
fuera sin mirar el modo de `/api/modos`, las reglas de `permisos.toml` ni el
hook `pre_tool` de `hooks.toml`. Aquí se levanta la app completa con el vendor
en un proceso aparte (la suite corre sin `vendor/` en la ruta) y se comprueba
lo que importa: que el comando NO se ejecuta hasta que alguien lo confirma.

El proceso hijo monta `create_app`, cambia los modos por la API y ejecuta cada
escenario contra las cuatro vías de ejecución de comandos (REST directa, REST
de una conversación y el socket de eventos de bash), y devuelve un JSON.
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
import os
import sys
import time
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


def existe(nombre):
    return (trabajo / nombre).exists()


def ejecutar(cliente, comando, ruta="/api/bash/execute_bash_command"):
    r = cliente.post(
        ruta,
        headers=SESION,
        json={"command": comando, "cwd": str(trabajo), "timeout": 30},
    )
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo


def modo(cliente, agente="build", permiso="preguntar"):
    r = cliente.put(
        "/api/modos", headers=BEARER, json={"agent": agente, "permission": permiso}
    )
    assert r.status_code == 200, r.text


def hook(cliente, nombre, valor):
    r = cliente.patch(
        f"/api/hooks/{nombre}", headers=BEARER, json={"mode": valor}
    )
    assert r.status_code == 200, r.text


with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    # 1. Modo por defecto (preguntar): el comando no corre y pide confirmar.
    estado, cuerpo = ejecutar(c, "echo hola > uno.txt")
    detalle = cuerpo.get("detail", {})
    salida["preguntar_estado"] = estado
    salida["preguntar_detalle"] = detalle
    salida["preguntar_fichero"] = existe("uno.txt")

    # 2. Confirmar y reintentar el mismo comando: ahora corre, una sola vez.
    confirmacion = detalle.get("confirmacion", "")
    r = c.post(f"/api/confirmaciones/{confirmacion}", headers=BEARER)
    salida["confirmar_estado"] = r.status_code
    estado, _ = ejecutar(c, "echo hola > uno.txt")
    salida["reintento_estado"] = estado
    salida["reintento_fichero"] = existe("uno.txt")
    (trabajo / "uno.txt").unlink()
    estado, _ = ejecutar(c, "echo hola > uno.txt")
    salida["segundo_reintento_estado"] = estado
    salida["segundo_reintento_fichero"] = existe("uno.txt")

    # 3. Una confirmación inventada o sin credenciales no sirve.
    salida["confirmar_inventada"] = c.post(
        "/api/confirmaciones/inventada", headers=BEARER
    ).status_code
    salida["confirmar_sin_credenciales"] = c.post(
        f"/api/confirmaciones/{confirmacion}"
    ).status_code

    # 4. Aprobar un comando no autoriza otro.
    estado, cuerpo = ejecutar(c, "echo hola > dos.txt")
    c.post(
        f"/api/confirmaciones/{cuerpo.get('detail', {}).get('confirmacion', '')}",
        headers=BEARER,
    )
    estado_otro, _ = ejecutar(c, "echo hola > tres.txt")
    salida["otro_comando_estado"] = estado_otro
    salida["otro_comando_fichero"] = existe("tres.txt")

    # 5. La otra ruta REST de la misma familia (en segundo plano) también.
    estado, _ = ejecutar(c, "echo hola > cuatro.txt", "/api/bash/start_bash_command")
    salida["start_estado"] = estado
    salida["start_fichero"] = existe("cuatro.txt")

    # 6. Las sondas de la interfaz pasan sin confirmar con preguntar.
    estado, _ = ejecutar(c, "git rev-parse --verify HEAD")
    salida["sonda_estado"] = estado

    # 7. bypass: como hoy, sin preguntar.
    modo(c, permiso="bypass")
    estado, _ = ejecutar(c, "echo hola > cinco.txt")
    salida["bypass_estado"] = estado
    salida["bypass_fichero"] = existe("cinco.txt")

    # 8. Una regla deny niega incluso con bypass, y el fichero sigue ahí.
    estado, cuerpo = ejecutar(c, "rm cinco.txt")
    salida["deny_estado"] = estado
    salida["deny_detalle"] = cuerpo.get("detail", {})
    salida["deny_fichero"] = existe("cinco.txt")

    # 9. El modo plan no ejecuta (salvo lectura y sondas).
    modo(c, agente="plan", permiso="bypass")
    estado, cuerpo = ejecutar(c, "echo hola > seis.txt")
    salida["plan_estado"] = estado
    salida["plan_detalle"] = cuerpo.get("detail", {})
    salida["plan_fichero"] = existe("seis.txt")
    salida["plan_lectura_estado"] = ejecutar(c, "ls")[0]
    salida["plan_sonda_estado"] = ejecutar(c, "git rev-parse --verify HEAD")[0]

    # 10. El hook pre_tool en deny bloquea todo, incluso con bypass.
    modo(c, agente="build", permiso="bypass")
    hook(c, "pre_tool", "deny")
    estado, cuerpo = ejecutar(c, "echo hola > siete.txt")
    salida["hook_estado"] = estado
    salida["hook_detalle"] = cuerpo.get("detail", {})
    salida["hook_fichero"] = existe("siete.txt")
    hook(c, "pre_tool", "allow")

    # 11. La ruta de una conversación (runtime) pasa por la misma puerta.
    modo(c, permiso="preguntar")
    cuerpo_conv = {
        "agent": {
            "llm": {"model": "openai/falso", "api_key": "x", "usage_id": "agent"},
            "tools": [],
        },
        "workspace": {"working_dir": str(trabajo)},
    }
    r = c.post("/api/conversations", headers=SESION, json=cuerpo_conv)
    identificador = r.json()["id"]
    ruta = f"/api/conversations/{identificador}/bash/execute_bash_command"
    estado, _ = ejecutar(c, "echo hola > ocho.txt", ruta)
    salida["conversacion_estado"] = estado
    salida["conversacion_fichero"] = existe("ocho.txt")

    # 12. El socket de eventos de bash (el de la interfaz) también.
    # P-059: la guardia de Host y Origin exige un Host de loopback, que es el
    # que manda cualquier cliente real; `websocket_connect` arma `testserver`.
    with c.websocket_connect(
        "/sockets/bash-events", headers={**SESION, "host": "127.0.0.1"}
    ) as ws:
        ws.send_json({"command": "echo hola > nueve.txt", "cwd": str(trabajo)})
        evento = ws.receive_json()
    salida["socket_evento"] = evento
    salida["socket_fichero"] = existe("nueve.txt")

    # 13. El `.env` del estado (el token) no lo lee ningún comando por ninguna
    # vía de la ruta bash, ni con bypass.
    modo(c, agente="build", permiso="bypass")
    estado_dir = os.environ["MULTIAGENTG_HOME"]
    for clave, comando in (
        ("token_cat", f"cat {estado_dir}/.env"),
        ("token_shell", f"sh -c 'cat {estado_dir}/.env'"),
    ):
        estado, cuerpo = ejecutar(c, comando)
        salida[clave + "_estado"] = estado
        salida[clave + "_detalle"] = cuerpo.get("detail", {})

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("confirmacion")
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


def test_con_preguntar_el_comando_no_se_ejecuta_y_pide_confirmacion(resultado):
    assert resultado["preguntar_estado"] == 409
    assert resultado["preguntar_fichero"] is False
    detalle = resultado["preguntar_detalle"]
    assert detalle["error"] == "requiere_confirmacion"
    assert detalle["comando"] == "echo hola > uno.txt"
    assert detalle["riesgo"] == "UNKNOWN"
    assert detalle["confirmar"] == {
        "metodo": "POST",
        "ruta": f"/api/confirmaciones/{detalle['confirmacion']}",
    }


def test_confirmado_y_reintentado_se_ejecuta_una_sola_vez(resultado):
    assert resultado["confirmar_estado"] == 200
    assert resultado["reintento_estado"] == 200
    assert resultado["reintento_fichero"] is True
    assert resultado["segundo_reintento_estado"] == 409
    assert resultado["segundo_reintento_fichero"] is False


def test_la_confirmacion_exige_credenciales_y_un_identificador_real(resultado):
    assert resultado["confirmar_inventada"] == 404
    assert resultado["confirmar_sin_credenciales"] == 401


def test_aprobar_un_comando_no_autoriza_otro(resultado):
    assert resultado["otro_comando_estado"] == 409
    assert resultado["otro_comando_fichero"] is False


def test_la_ruta_en_segundo_plano_tambien_pide_confirmacion(resultado):
    assert resultado["start_estado"] == 409
    assert resultado["start_fichero"] is False


def test_las_sondas_de_la_interfaz_pasan_con_preguntar(resultado):
    assert resultado["sonda_estado"] == 200


def test_con_bypass_se_ejecuta_como_hasta_ahora(resultado):
    assert resultado["bypass_estado"] == 200
    assert resultado["bypass_fichero"] is True


def test_una_regla_deny_niega_aunque_el_modo_sea_bypass(resultado):
    assert resultado["deny_estado"] == 403
    assert resultado["deny_fichero"] is True
    assert resultado["deny_detalle"]["error"] == "comando_denegado"
    assert "rm" in resultado["deny_detalle"]["motivo"]


def test_el_modo_plan_no_ejecuta_pero_deja_leer_y_las_sondas(resultado):
    assert resultado["plan_estado"] == 403
    assert resultado["plan_fichero"] is False
    assert "plan" in resultado["plan_detalle"]["motivo"]
    assert resultado["plan_lectura_estado"] == 200
    assert resultado["plan_sonda_estado"] == 200


def test_el_hook_pre_tool_en_deny_bloquea_aunque_el_modo_sea_bypass(resultado):
    assert resultado["hook_estado"] == 403
    assert resultado["hook_fichero"] is False
    assert "pre_tool" in resultado["hook_detalle"]["motivo"]


def test_la_ruta_de_una_conversacion_pasa_por_la_misma_puerta(resultado):
    assert resultado["conversacion_estado"] == 409
    assert resultado["conversacion_fichero"] is False


def test_el_socket_de_eventos_de_bash_pasa_por_la_misma_puerta(resultado):
    evento = resultado["socket_evento"]
    assert evento["kind"] == "BashError"
    assert "requiere_confirmacion" in evento["detail"]
    assert resultado["socket_fichero"] is False


def test_el_env_del_estado_no_lo_lee_ningun_comando_de_la_ruta_bash_ni_con_bypass(
    resultado,
):
    for clave in ("token_cat", "token_shell"):
        assert resultado[clave + "_estado"] == 403
        assert resultado[clave + "_detalle"]["error"] == "comando_denegado"
        assert "protegida" in resultado[clave + "_detalle"]["motivo"]
