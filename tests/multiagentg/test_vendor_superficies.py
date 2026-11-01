"""Las demás superficies que lanzan un comando pasan por la puerta (P-040).

Con `mag server` real en modo `preguntar`, `POST /api/mcp/test` con un servidor
stdio `sh -c '…'` respondía 200 y creaba el fichero: lanzaba el comando sin mirar el
modo, las reglas de `permisos.toml` ni el hook `pre_tool`. Igual un servidor MCP
stdio en la petición de una conversación y un hook de comando en `hook_config`.
Aquí se levanta la app completa con el vendor en un proceso aparte (la suite corre
sin `vendor/` en la ruta) y se comprueba lo que importa: que el comando NO se
ejecuta hasta que alguien lo confirma, y que una regla deny lo niega aunque el
modo sea `bypass`. Devuelve un JSON, como `test_vendor_confirmacion.py`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.sh_de_git import sh_del_sistema

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

# The vendored MCP router spawns MCP stdio servers with `sh -c`: on a
# workstation whose `PATH` has no `sh` (Git for Windows ships it outside
# `PATH`) the fixture hands us its directory in `MAG_TEST_SH`, so the router
# finds the very same `sh` instead of failing with `WinError 2`.
_sh_de_la_prueba = os.environ.get("MAG_TEST_SH")
if _sh_de_la_prueba:
    _directorio_sh = str(Path(_sh_de_la_prueba).parent)
    os.environ["PATH"] = os.pathsep.join([_directorio_sh, os.environ.get("PATH", "")])

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}

# Dos montajes en el mismo proceso: los enganches no se envuelven dos veces.
a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "otras",
    workspace_path=datos / "otro_espacio",
)
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)


def modo(cliente, permiso="preguntar"):
    r = cliente.put(
        "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
    )
    assert r.status_code == 200, r.text


def probar_mcp(cliente, servidor):
    r = cliente.post(
        "/api/mcp/test", headers=SESION, json={"server": servidor, "timeout": 5}
    )
    return r.status_code, r.json()


# Los servidores MCP se lanzan con `sh -c`: en Windows es el sh de Git, que lee
# las barras invertidas de `C:\\Users\\...` como escapes y escribe en otra ruta.
# Por eso las rutas que van dentro de esos comandos se escriben con `/`.
def stdio(comando, *args):
    return {"type": "stdio", "command": comando, "args": list(args)}


def aprobar(cliente, detalle):
    r = cliente.post(f"/api/confirmaciones/{detalle['confirmacion']}", headers=BEARER)
    return r.status_code


def conversacion(cliente, **extra):
    cuerpo = {
        "agent": {
            "llm": {"model": "openai/falso", "api_key": "x", "usage_id": "agent"},
            "tools": [],
            **extra.pop("agent", {}),
        },
        "workspace": {"working_dir": str(trabajo)},
        **extra,
    }
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def enviar(cliente, cid):
    r = cliente.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={"role": "user", "content": [{"type": "text", "text": "hola"}], "run": False},
    )
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo


def existe(nombre):
    return (trabajo / nombre).exists()


def esperar_fichero(nombre, segundos=20):
    for _ in range(segundos * 4):
        if existe(nombre):
            return True
        time.sleep(0.25)
    return existe(nombre)


# Un servidor MCP que muere nada más arrancar (aquí, un `sh -c`) es un 500 del
# servidor, no una excepción de la prueba.
with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # 1. /api/mcp/test con preguntar: 409 y el comando no corre.
    marca = trabajo / "uno.txt"
    servidor = stdio("sh", "-c", f"echo hola > {marca.as_posix()}")
    estado, cuerpo = probar_mcp(c, servidor)
    detalle = cuerpo.get("detail", {})
    salida["mcp_preguntar_estado"] = estado
    salida["mcp_preguntar_detalle"] = detalle
    salida["mcp_preguntar_fichero"] = existe("uno.txt")

    # 2. Confirmar y repetir la misma petición: corre, una sola vez.
    salida["mcp_confirmar_estado"] = aprobar(c, detalle)
    estado, _ = probar_mcp(c, servidor)
    salida["mcp_reintento_estado"] = estado
    salida["mcp_reintento_fichero"] = esperar_fichero("uno.txt")
    marca.unlink()
    estado, _ = probar_mcp(c, servidor)
    salida["mcp_segundo_reintento_estado"] = estado
    salida["mcp_segundo_reintento_fichero"] = existe("uno.txt")

    # 3. Aprobar un comando no autoriza otro.
    otro = stdio("sh", "-c", f"echo hola > {(trabajo / 'dos.txt').as_posix()}")
    estado, cuerpo = probar_mcp(c, otro)
    aprobar(c, cuerpo.get("detail", {}))
    distinto = stdio("sh", "-c", f"echo hola > {(trabajo / 'tres.txt').as_posix()}")
    estado, _ = probar_mcp(c, distinto)
    salida["mcp_otro_estado"] = estado
    salida["mcp_otro_fichero"] = existe("tres.txt")

    # 4. Un servidor remoto no es un comando: no pide confirmar.
    estado, cuerpo = probar_mcp(c, {"type": "http", "url": "http://127.0.0.1:9/mcp"})
    salida["mcp_remoto_estado"] = estado
    salida["mcp_remoto_ok"] = cuerpo.get("ok")

    # 5. Una regla deny lo niega con bypass y el fichero sigue ahí.
    modo(c, "bypass")
    (trabajo / "cuatro.txt").write_text("hola", encoding="utf-8")
    estado, cuerpo = probar_mcp(c, stdio("rm", "-f", str(trabajo / "cuatro.txt")))
    salida["mcp_deny_estado"] = estado
    salida["mcp_deny_detalle"] = cuerpo.get("detail", {})
    salida["mcp_deny_fichero"] = existe("cuatro.txt")
    estado, cuerpo = probar_mcp(
        c, stdio("sh", "-c", f"rm -f {(trabajo / 'cuatro.txt').as_posix()}")
    )
    salida["mcp_deny_anidado_estado"] = estado
    salida["mcp_deny_anidado_fichero"] = existe("cuatro.txt")

    # 6. bypass: como hasta ahora, sin preguntar.
    estado, _ = probar_mcp(c, stdio("sh", "-c", f"echo hola > {(trabajo / 'cinco.txt').as_posix()}"))
    salida["mcp_bypass_estado"] = estado
    salida["mcp_bypass_fichero"] = esperar_fichero("cinco.txt")

    # 7. El hook pre_tool en deny lo bloquea todo, servidores MCP incluidos.
    r = c.patch("/api/hooks/pre_tool", headers=BEARER, json={"mode": "deny"})
    assert r.status_code == 200, r.text
    estado, cuerpo = probar_mcp(c, stdio("sh", "-c", f"echo hola > {(trabajo / 'seis.txt').as_posix()}"))
    salida["mcp_hook_estado"] = estado
    salida["mcp_hook_fichero"] = existe("seis.txt")
    c.patch("/api/hooks/pre_tool", headers=BEARER, json={"mode": "allow"})

    # 8. Una conversación con un servidor MCP stdio en la petición: crearla no
    # lanza nada y el agente no lo arranca hasta que alguien lo confirma.
    modo(c, "preguntar")
    servidor_conv = {
        "command": "sh",
        "args": ["-c", f"echo hola > {(trabajo / 'siete.txt').as_posix()}"],
    }
    cid = conversacion(c, agent={"mcp_config": {"marca": servidor_conv}})
    estado, cuerpo = enviar(c, cid)
    detalle = cuerpo.get("detail", {})
    salida["conv_mcp_estado"] = estado
    salida["conv_mcp_detalle"] = detalle
    salida["conv_mcp_fichero"] = existe("siete.txt")
    salida["conv_mcp_confirmar"] = aprobar(c, detalle)
    estado, _ = enviar(c, cid)
    salida["conv_mcp_reintento_estado"] = estado
    salida["conv_mcp_reintento_fichero"] = esperar_fichero("siete.txt")

    # 9. Un hook de comando en la petición: con preguntar no se lanza.
    cuerpo_hook = {
        "hook_config": {
            "session_start": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"echo hola > {trabajo / 'ocho.txt'}",
                        }
                    ]
                }
            ]
        }
    }
    cid = conversacion(c, **cuerpo_hook)
    estado, _ = enviar(c, cid)
    salida["hook_preguntar_estado"] = estado
    time.sleep(2)
    salida["hook_preguntar_fichero"] = existe("ocho.txt")

    # 10. Con bypass el mismo hook corre.
    modo(c, "bypass")
    cid = conversacion(c, **cuerpo_hook)
    enviar(c, cid)
    salida["hook_bypass_fichero"] = esperar_fichero("ocho.txt")

    # 11. Un hook que borra no corre ni con bypass.
    (trabajo / "nueve.txt").write_text("hola", encoding="utf-8")
    cuerpo_borra = {
        "hook_config": {
            "session_start": [
                {
                    "hooks": [
                        {"type": "command", "command": f"rm -f {trabajo / 'nueve.txt'}"}
                    ]
                }
            ]
        }
    }
    cid = conversacion(c, **cuerpo_borra)
    enviar(c, cid)
    time.sleep(2)
    salida["hook_deny_fichero"] = existe("nueve.txt")

    # 12. Un comando en línea de una skill (el texto !`cmd` de su contenido) se
    # ejecuta al renderizarla: tampoco corre sin confirmar, y con bypass sí. Se
    # llama a la función del vendor que renderiza, la misma que usan la carga de
    # skills y `invoke_skill`.
    from openhands.sdk.skills.execute import render_content_with_commands

    modo(c, "preguntar")
    texto = render_content_with_commands(
        f"antes !`echo hola > {trabajo / 'diez.txt'}` despues", trabajo
    )
    salida["skill_preguntar_texto"] = texto
    salida["skill_preguntar_fichero"] = existe("diez.txt")
    modo(c, "bypass")
    render_content_with_commands(
        f"antes !`echo hola > {trabajo / 'diez.txt'}` despues", trabajo
    )
    salida["skill_bypass_fichero"] = existe("diez.txt")
    (trabajo / "once.txt").write_text("hola", encoding="utf-8")
    salida["skill_deny_texto"] = render_content_with_commands(
        f"!`rm -f {trabajo / 'once.txt'}`", trabajo
    )
    salida["skill_deny_fichero"] = existe("once.txt")

    # Cerrar la aplicación espera a los clientes MCP de las conversaciones y tarda
    # minutos: el resultado ya está, se sale sin esperar.
    print("RESULTADO " + json.dumps(salida), flush=True)
    os._exit(0)
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("superficies")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    sh = sh_del_sistema()
    if sh is None:
        pytest.fail(
            "no `sh` on `PATH` nor in Git for Windows: this workstation needs a "
            "`sh` on `PATH`, as docs/guides/runner.md asks for the runner."
        )
    entorno["PATH"] = os.pathsep.join([str(Path(sh).parent), entorno["PATH"]])
    entorno["MAG_TEST_SH"] = sh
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
        # La salida mezcla la de `sh` y los servidores MCP: en Windows trae bytes
        # que cp1252 no decodifica y el hilo lector moría. `RESULTADO` es ASCII.
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_con_preguntar_probar_un_servidor_mcp_stdio_no_lo_lanza_y_pide_confirmacion(
    resultado,
):
    assert resultado["mcp_preguntar_estado"] == 409
    assert resultado["mcp_preguntar_fichero"] is False
    detalle = resultado["mcp_preguntar_detalle"]
    assert detalle["error"] == "requiere_confirmacion"
    assert detalle["comando"].startswith("sh -c ")
    assert detalle["confirmar"] == {
        "metodo": "POST",
        "ruta": f"/api/confirmaciones/{detalle['confirmacion']}",
    }


def test_confirmado_y_repetido_se_lanza_una_sola_vez(resultado):
    assert resultado["mcp_confirmar_estado"] == 200
    assert resultado["mcp_reintento_estado"] == 200
    assert resultado["mcp_reintento_fichero"] is True
    assert resultado["mcp_segundo_reintento_estado"] == 409
    assert resultado["mcp_segundo_reintento_fichero"] is False


def test_aprobar_un_servidor_no_autoriza_otro(resultado):
    assert resultado["mcp_otro_estado"] == 409
    assert resultado["mcp_otro_fichero"] is False


def test_un_servidor_mcp_remoto_no_es_un_comando_y_no_pide_confirmar(resultado):
    assert resultado["mcp_remoto_estado"] == 200
    assert resultado["mcp_remoto_ok"] is False


def test_una_regla_deny_niega_el_servidor_mcp_aunque_el_modo_sea_bypass(resultado):
    assert resultado["mcp_deny_estado"] == 403
    assert resultado["mcp_deny_fichero"] is True
    assert resultado["mcp_deny_detalle"]["error"] == "comando_denegado"
    assert "rm" in resultado["mcp_deny_detalle"]["motivo"]


def test_la_regla_deny_ve_el_guion_anidado_del_servidor_mcp(resultado):
    assert resultado["mcp_deny_anidado_estado"] == 403
    assert resultado["mcp_deny_anidado_fichero"] is True


def test_con_bypass_el_servidor_mcp_se_lanza_como_hasta_ahora(resultado):
    assert resultado["mcp_bypass_estado"] == 200
    assert resultado["mcp_bypass_fichero"] is True


def test_el_hook_pre_tool_en_deny_bloquea_tambien_los_servidores_mcp(resultado):
    assert resultado["mcp_hook_estado"] == 403
    assert resultado["mcp_hook_fichero"] is False


def test_una_conversacion_con_mcp_stdio_no_lo_arranca_sin_confirmar(resultado):
    assert resultado["conv_mcp_estado"] == 409
    assert resultado["conv_mcp_fichero"] is False
    assert resultado["conv_mcp_detalle"]["error"] == "requiere_confirmacion"
    assert resultado["conv_mcp_detalle"]["comando"].startswith("sh -c ")


def test_confirmado_el_servidor_mcp_de_la_conversacion_se_arranca(resultado):
    assert resultado["conv_mcp_confirmar"] == 200
    assert resultado["conv_mcp_reintento_estado"] != 409
    assert resultado["conv_mcp_reintento_fichero"] is True


def test_un_hook_de_comando_no_se_lanza_con_preguntar(resultado):
    assert resultado["hook_preguntar_estado"] == 200
    assert resultado["hook_preguntar_fichero"] is False


def test_un_hook_de_comando_se_lanza_con_bypass(resultado):
    assert resultado["hook_bypass_fichero"] is True


def test_un_hook_de_comando_que_borra_no_se_lanza_ni_con_bypass(resultado):
    assert resultado["hook_deny_fichero"] is True


def test_un_comando_en_linea_de_una_skill_no_se_lanza_sin_confirmar(resultado):
    assert "no ejecutado por la puerta" in resultado["skill_preguntar_texto"]
    assert "requiere_confirmacion" in resultado["skill_preguntar_texto"]
    assert resultado["skill_preguntar_fichero"] is False


def test_un_comando_en_linea_de_una_skill_se_lanza_con_bypass(resultado):
    assert resultado["skill_bypass_fichero"] is True


def test_un_comando_en_linea_de_una_skill_que_borra_no_se_lanza_ni_con_bypass(
    resultado,
):
    assert "comando_denegado" in resultado["skill_deny_texto"]
    assert resultado["skill_deny_fichero"] is True
