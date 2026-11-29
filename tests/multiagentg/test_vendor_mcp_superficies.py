"""A remote MCP server configured from the product lands in the manifest the
vendor reads, and its tools pass through the gate (P-126).

With the real server mounted (`mag server`'s wiring), a controlled fake
MCP server —marked as such in its tool's own description— is configured
through the product's own surface (`POST /api/mcp`, the route the canvas
calls) and through the canvas's own write path
(`POST /api/settings/mcp/<key>`), and what is checked is what the parity
audit demanded:

- the manifest the vendored SDK reads (`agent_settings.mcp_config`) carries
  the server: same store, same `MCPServer` model, no second format;
- the secret is not in the API response, not in the product's own listing
  and not in clear text on disk (the cipher's token is);
- configuring does not contact the server: the fake server counts its
  requests and sees none until a conversation uses the tools;
- the tools of the configured server are created through the same
  `create_mcp_tools` the conversation uses —the one the gate wraps— and
  the gate decides on them by their P-042 identity (`mcp:<srv>:<tool>`);
- a destination the product already vetoes (the link-local metadata
  address) is refused with its reason;
- the CLI (`mag mcp add/list/remove`) writes and removes the same entry,
  with the token read from the standard input.

Everything false in this file is the MCP server: one tool that answers a
fixed string, nothing else. The store, the gate, the settings routes and
the CLI are the product's own.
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

SONDA = r"""
import json
import os
import socket
import sys
import threading
import time
import types
from pathlib import Path

from fastapi.testclient import TestClient

datos = Path(sys.argv[1])
estado = datos / "estado"
trabajo = datos / "trabajo"
estado.mkdir(parents=True)
trabajo.mkdir(parents=True)
# The product's state directory: the gate reads its prefs and its rules here.
os.environ["MULTIAGENTG_HOME"] = str(estado)

# P-105: without a usable DPAPI the tests run against the backend without a
# system, like tests/multiagentg/test_cli.py does: what is measured is the
# behaviour (the key is set, the secret is encrypted), not the DPAPI path.
from multiagentg.infrastructure import clave_secretos

try:
    clave_secretos.desproteger(clave_secretos.proteger(b"p126-probe"))
except Exception:
    clave_secretos.sys = types.SimpleNamespace(platform="linux")

# What `mag server` does before building the app (P-027/P-030): the key that
# encrypts the store's secrets, and the persistence directory next to it.
clave_secretos.asegurar_en_entorno(estado, os.environ)
clave_secretos.cargar_claves(estado, os.environ)
os.environ["OH_PERSISTENCE_DIR"] = str((estado / "agente").resolve())

TOKEN = "t" * 32
BEARER = {"Authorization": "Bearer " + TOKEN}
SESION = {"X-Session-API-Key": TOKEN}
SECRETO = "tok-secreto-de-la-prueba-p126"

# A controlled fake MCP server, marked as such, that counts its requests.
from fastmcp import FastMCP
import uvicorn

falso = FastMCP("falso")


@falso.tool
def saludo() -> str:
    return "hola desde el servidor MCP falso de la prueba (P-126)"


aplicacion = falso.http_app(path="/mcp")
conteo = {"http": 0}


class Contador:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            conteo["http"] += 1
        await self.app(scope, receive, send)


sonda = socket.socket()
sonda.bind(("127.0.0.1", 0))
puerto = sonda.getsockname()[1]
sonda.close()
servidor = uvicorn.Server(
    uvicorn.Config(
        Contador(aplicacion), host="127.0.0.1", port=puerto, log_level="error"
    )
)
threading.Thread(target=servidor.run, daemon=True).start()
for _ in range(200):
    if servidor.started:
        break
    time.sleep(0.05)
url = f"http://127.0.0.1:{puerto}/mcp"
salida = {"url": url, "arrancado": bool(servidor.started)}

from multiagentg.infrastructure.agent_server import agent_server as a

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=estado / "conversations",
    workspace_path=estado / "workspace",
)

from openhands.sdk.mcp.utils import create_mcp_tools

from multiagentg.application.command_gate import Accion
from multiagentg.domain.risk.mcp import nombre_mcp
from multiagentg.infrastructure.agent_server import gate_superficies
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    decidir_accion,
    leer_contexto,
)
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.mcp import configuracion

with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # 1. The product's own surface: POST /api/mcp.
    r = c.post(
        "/api/mcp",
        headers=BEARER,
        json={
            "nombre": "falso",
            "url": url,
            "autorizacion": "bearer",
            "secreto": SECRETO,
            "descripcion": "servidor MCP falso de la prueba (P-126)",
        },
    )
    salida["alta_estado"] = r.status_code
    salida["alta_cuerpo"] = r.json()
    salida["contactos_tras_configurar"] = conteo["http"]
    salida["respuesta_sin_secreto"] = SECRETO not in r.text

    # 2. The manifest the vendor reads, redacted (the canvas's own GET).
    r = c.get("/api/settings", headers=SESION)
    salida["settings_estado"] = r.status_code
    ajustes = r.json()
    manifest = ajustes["agent_settings"]["mcp_config"]["falso"]
    salida["manifest_url"] = manifest.get("url") == url
    salida["manifest_transporte"] = manifest.get("transport")
    salida["manifest_estrategia"] = (manifest.get("auth") or {}).get("strategy")
    salida["manifest_sin_secreto"] = SECRETO not in json.dumps(ajustes)

    # 3. The product's own listing: the strategy, never the value.
    r = c.get("/api/mcp", headers=BEARER)
    salida["lista_estado"] = r.status_code
    salida["lista_sin_secreto"] = SECRETO not in r.text
    salida["lista_cuerpo"] = r.json()

    # 4. On disk: the url is there, the secret is not (encrypted by the
    # cipher whose key the system protects).
    # El almacén del vendor responde antes de volcar su fichero: se espera
    # el contenido, no un tiempo fijo (P-129).
    def _esperar_settings(ruta, aguja, plazo_s=30.0):
        # El texto del fichero de ajustes, cuando tiene `aguja`. El
        # almacén lo escribe después de responder, así que una lectura
        # justo tras el POST encuentra un fichero que aún no existe
        # cuando la máquina está cargada (P-129).
        import time

        limite = time.monotonic() + plazo_s
        while time.monotonic() < limite:
            try:
                texto = ruta.read_text(encoding="utf-8")
            except OSError:
                texto = ""
            if aguja in texto:
                return texto
            time.sleep(0.1)
        raise AssertionError(f"{ruta} no llegó a tener {aguja!r} en {plazo_s} s")

    disco = _esperar_settings(
        Path(os.environ["OH_PERSISTENCE_DIR"]) / "settings.json", url
    )
    salida["disco_con_url"] = url in disco
    salida["disco_sin_secreto"] = SECRETO not in disco
    salida["disco_cifrado"] = "gAAAAA" in disco

    # 5. The conversation path: the tools of the configured server, through
    # the same create_mcp_tools the agent uses (the gate wraps it).
    from openhands.agent_server.persistence import get_settings_store

    almacen = get_settings_store()
    guardado = almacen.load().agent_settings.mcp_config["falso"]
    gate_superficies.autorizar_servidores_mcp({"falso": guardado})
    with create_mcp_tools({"falso": guardado}, timeout=60.0) as cliente:
        herramientas = {t.name: t for t in cliente.tools}
    salida["herramientas"] = sorted(herramientas)
    salida["contactos_tras_usar"] = conteo["http"]
    salida["identidad"] = nombre_mcp("falso", "saludo")

    # 6. The gate decides on those tools by their identity.
    accion = types.SimpleNamespace(
        tool_name="saludo",
        id="a1",
        security_risk="UNKNOWN",
        action=types.SimpleNamespace(),
    )
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "mcp:falso:saludo"\npatron = "*"\n'
        'veredicto = "deny"\n',
        encoding="utf-8",
    )
    decision = decidir_accion(
        herramientas,
        accion,
        leer_contexto(),
    )
    salida["puerta_deny"] = decision.accion is Accion.DENEGAR
    (estado / "permisos.toml").unlink()
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    decision = decidir_accion(
        herramientas,
        accion,
        leer_contexto(),
    )
    salida["puerta_bypass"] = decision.accion is Accion.PERMITIR

    # 7. A destination the product already vetoes: refused with its reason.
    resolucion = destinos._resolver
    destinos._resolver = lambda host, puerto: ["169.254.169.254"]
    try:
        r = c.post(
            "/api/mcp",
            headers=BEARER,
            json={
                "nombre": "metadatos",
                "url": "http://169.254.169.254/mcp",
                "autorizacion": "none",
            },
        )
        salida["metadatos_estado"] = r.status_code
        salida["metadatos_motivo"] = r.json().get("detail", "")
    finally:
        destinos._resolver = resolucion

    # 8. The canvas's own write path: the vendor's settings route accepts a
    # remote server with OAuth and lands it in the same manifest.
    r = c.post(
        "/api/settings/mcp/oauth-ejemplo",
        headers=SESION,
        json={
            "url": "https://mcp.ejemplo.test/mcp",
            "transport": "http",
            "auth": {
                "strategy": "oauth2",
                "authentication": {
                    "type": "oauth",
                    "client_id": "app-de-prueba",
                    "scopes": "leer escribir",
                },
            },
        },
    )
    salida["oauth_estado"] = r.status_code
    r = c.get("/api/mcp", headers=BEARER)
    nombres = [s["nombre"] for s in r.json()["servidores"]]
    salida["oauth_en_el_manifiesto"] = "oauth-ejemplo" in nombres
    salida["oauth_sin_secreto"] = SECRETO not in r.text

    # 9. Remove one entry: the vendor's own unset primitive, one key.
    r = c.delete("/api/mcp/falso", headers=BEARER)
    salida["baja_estado"] = r.status_code
    r = c.get("/api/mcp", headers=BEARER)
    nombres = [s["nombre"] for s in r.json()["servidores"]]
    salida["baja_efecto"] = "falso" not in nombres and "oauth-ejemplo" in nombres
    r = c.delete("/api/mcp/falso", headers=BEARER)
    salida["baja_repetida"] = r.status_code

print("RESULTADO " + json.dumps(salida), flush=True)
os._exit(0)
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("mcpcfg")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp)],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_el_servidor_falso_arranco(sonda):
    assert sonda["arrancado"] is True


def test_configurar_no_contacta_al_servidor(sonda):
    assert sonda["alta_estado"] == 200
    assert sonda["contactos_tras_configurar"] == 0


def test_la_respuesta_nunca_lleva_el_secreto(sonda):
    assert sonda["respuesta_sin_secreto"] is True
    cuerpo = sonda["alta_cuerpo"]["servidor"]
    assert cuerpo["nombre"] == "falso"
    assert cuerpo["autorizacion"] == "bearer"
    assert cuerpo["destino"] == sonda["url"]


def test_el_manifiesto_que_lee_el_vendor_lleva_el_servidor(sonda):
    assert sonda["settings_estado"] == 200
    assert sonda["manifest_url"] is True
    assert sonda["manifest_transporte"] == "http"
    assert sonda["manifest_estrategia"] == "bearer"
    assert sonda["manifest_sin_secreto"] is True


def test_el_listado_propio_tampoco_lleva_el_secreto(sonda):
    assert sonda["lista_estado"] == 200
    assert sonda["lista_sin_secreto"] is True
    nombres = [s["nombre"] for s in sonda["lista_cuerpo"]["servidores"]]
    assert "falso" in nombres


def test_en_disco_la_url_va_en_claro_y_el_secreto_no(sonda):
    assert sonda["disco_con_url"] is True
    assert sonda["disco_sin_secreto"] is True
    assert sonda["disco_cifrado"] is True


def test_las_herramientas_se_crean_por_la_via_de_la_conversacion(sonda):
    assert sonda["herramientas"] == ["saludo"]
    assert sonda["contactos_tras_usar"] > 0
    assert sonda["identidad"] == "mcp:falso:saludo"


def test_la_puerta_decide_por_la_identidad_del_servidor(sonda):
    assert sonda["puerta_deny"] is True
    assert sonda["puerta_bypass"] is True


def test_un_destino_privado_se_rechaza(sonda):
    assert sonda["metadatos_estado"] == 400
    assert "169.254.169.254" in sonda["metadatos_motivo"]


def test_la_via_propia_del_canvas_acepta_remoto_con_oauth(sonda):
    assert sonda["oauth_estado"] == 201
    assert sonda["oauth_en_el_manifiesto"] is True
    assert sonda["oauth_sin_secreto"] is True


def test_quitar_deja_los_demas(sonda):
    assert sonda["baja_estado"] == 200
    assert sonda["baja_efecto"] is True
    assert sonda["baja_repetida"] == 404


def _entorno_cli():
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    return entorno


def _esperar_settings(ruta: Path, aguja: str, plazo_s: float = PLAZO_PROCESO_S) -> str:
    """The text of the settings file, once it holds `aguja`.

    The vendored store answers before it flushes its file, so a read right
    after the CLI subprocess returns finds a file that does not exist yet
    whenever the machine is loaded (P-129). The wait is for the CONTENT the
    test asserts, never for a fixed time.
    """
    import time

    limite = time.monotonic() + plazo_s
    while time.monotonic() < limite:
        try:
            texto = ruta.read_text(encoding="utf-8")
        except OSError:
            texto = ""
        if aguja in texto:
            return texto
        time.sleep(0.1)
    raise AssertionError(f"{ruta} no llegó a tener {aguja!r} en {plazo_s} s")


def test_el_cli_escribe_el_mismo_manifiesto(tmp_path, sonda):
    """`mag mcp add` over the real store: the token from the standard input,
    the entry where the server reads it, no secret in the listing."""
    estado = tmp_path / "estado"
    estado.mkdir()
    alta = subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            "add",
            "cli-falso",
            "--url",
            sonda["url"],
            "--autorizacion",
            "bearer",
        ],
        input="tok-cli-de-la-prueba-p126\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=_entorno_cli(),
        timeout=300,
    )
    assert alta.returncode == 0, alta.stdout + alta.stderr
    assert "cli-falso" in alta.stdout
    # The manifest on disk: the url and the encrypted token. The store answers
    # before it writes, so the wait is for the url the test then asserts.
    ajustes = _esperar_settings(estado / "agente" / "settings.json", sonda["url"])
    assert sonda["url"] in ajustes
    assert "tok-cli-de-la-prueba-p126" not in ajustes
    assert "gAAAAA" in ajustes
    # The listing of the same store shows the server, never the token.
    lista = subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            "list",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=_entorno_cli(),
        timeout=300,
    )
    assert lista.returncode == 0, lista.stdout + lista.stderr
    assert "cli-falso" in lista.stdout
    assert "tok-cli-de-la-prueba-p126" not in lista.stdout
    # And the removal works on the same store.
    baja = subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            "remove",
            "cli-falso",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=_entorno_cli(),
        timeout=300,
    )
    assert baja.returncode == 0, baja.stdout + baja.stderr
    assert "cli-falso" not in (estado / "agente" / "settings.json").read_text(
        encoding="utf-8"
    )


def test_el_cli_configura_un_stdio_con_sus_argumentos(tmp_path):
    """A stdio server, with the argument that starts with a hyphen written
    the way argparse can read it, lands in the vendor's manifest."""
    estado = tmp_path / "estado"
    estado.mkdir()
    alta = subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            "add",
            "local",
            "--comando",
            "python",
            "--arg=-m",
            "--arg=http.server",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=_entorno_cli(),
        timeout=300,
    )
    assert alta.returncode == 0, alta.stdout + alta.stderr
    assert "local" in alta.stdout
    ajustes = _esperar_settings(estado / "agente" / "settings.json", '"local"')
    manifest = json.loads(ajustes)["agent_settings"]["mcp_config"]["local"]
    assert manifest["command"] == "python"
    assert manifest["args"] == ["-m", "http.server"]
    assert manifest["transport"] == "stdio"


def test_el_cli_rechaza_un_destino_privado(tmp_path):
    """The same refusal from the CLI: the link-local address the product
    vetoes is not written anywhere."""
    estado = tmp_path / "estado"
    estado.mkdir()
    proceso = subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            "add",
            "metadatos",
            "--url",
            "http://169.254.169.254/mcp",
            "--autorizacion",
            "none",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=_entorno_cli(),
        timeout=300,
    )
    assert proceso.returncode == 1, proceso.stdout + proceso.stderr
    assert "169.254.169.254" in proceso.stdout
    assert not (estado / "agente" / "settings.json").exists()
