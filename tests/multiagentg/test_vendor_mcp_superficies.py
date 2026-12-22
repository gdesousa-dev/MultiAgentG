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

import io
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from multiagentg.presentation import cli
from tests.multiagentg.plazos import PLAZO_PROCESO_S
from tests.multiagentg.servidor_falso import puerto_libre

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


# --- `mag mcp auth` / `logout`: the flow and its failures (spec 016) ----------

#: The store's key for the tests: a non-secret one, so the OS key store is
#: not opened and the encryption is still real.
CLAVE_DE_PRUEBA = "test-only-encryption-key"
#: The session token the CLI sends in both headers, and the server admits.
TOKEN_DE_SESION = "s" * 32
CLIENT_ID = "app-de-prueba"
#: Sentinels: every one of them must be absent from output, argv and the
#: plaintext settings file, and each is asserted where it legitimately lives.
SECRETO_ESTATICO = "secreto-estatico-sentinel-016"
SECRETO_DINAMICO = "secreto-dinamico-sentinel-016"
ACCESO = "acceso-sentinel-016"
REFRESCO = "refresco-sentinel-016"
CODIGO = "codigo-callback-sentinel-016"
TRABAJO = "j" * 32
AUTORIZACION = "http://127.0.0.1:9/autoriza"
PEGADO = f"http://localhost:9/callback?code={CODIGO}&state=estado-sentinel-016"
ESTADO_OAUTH = {
    "tokens": {"access_token": ACCESO, "refresh_token": REFRESCO},
    "client_info": {"client_secret": SECRETO_DINAMICO},
    "token_expires_at": 1234.5,
}
SENTINELAS = (
    SECRETO_ESTATICO,
    SECRETO_DINAMICO,
    ACCESO,
    REFRESCO,
    CODIGO,
    PEGADO,
    "oauth_state",
)


class _ServidorOAuth:
    """A loopback stand-in for the running server's three OAuth routes.

    Every request is recorded (method, path, body and both headers) and the
    answers are scripted by the test: what start says, the list of status
    answers (the last one repeats) and what callback says. The routes are the
    vendor's own paths, so a test asserts the exact door the CLI used.
    """

    def __init__(self) -> None:
        self.arranque: dict[str, Any] = {
            "ok": True,
            "job_id": TRABAJO,
            "authorization_url": AUTORIZACION,
        }
        self.estados: list[dict[str, Any]] = []
        self.estado_fijo: dict[str, Any] = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "authorizing",
            "authorization_url": AUTORIZACION,
            "callback_ready": True,
        }
        self.callback: dict[str, Any] | list[dict[str, Any]] = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "succeeded",
            "oauth_state": ESTADO_OAUTH,
        }
        self.callback_http = 200
        self.status_http = 200
        self.peticiones: list[dict[str, Any]] = []
        servidor = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def _json(self, codigo: int, cuerpo: dict[str, Any]) -> None:
                datos = json.dumps(cuerpo).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def _anotar(self, metodo: str) -> None:
                # A POST's body is read BEFORE answering: with keep-alive, an
                # unread body is parsed as the next request line.
                cuerpo: dict[str, Any] = {}
                if metodo == "POST":
                    largo = int(self.headers.get("Content-Length", 0))
                    cuerpo = json.loads(self.rfile.read(largo) or b"{}")
                servidor.peticiones.append(
                    {
                        "metodo": metodo,
                        "ruta": self.path,
                        "cuerpo": cuerpo,
                        "authorization": self.headers.get("Authorization", ""),
                        "sesion": self.headers.get("X-Session-API-Key", ""),
                    }
                )

            def do_GET(self) -> None:
                self._anotar("GET")
                if self.path.startswith("/api/mcp/oauth/status/"):
                    if servidor.status_http != 200:
                        self._json(
                            servidor.status_http,
                            {"detail": "el estado no se pudo leer"},
                        )
                        return
                    respuesta = (
                        servidor.estados.pop(0)
                        if servidor.estados
                        else servidor.estado_fijo
                    )
                    self._json(200, respuesta)
                    return
                self._json(404, {"detail": "no está"})

            def do_POST(self) -> None:
                self._anotar("POST")
                if self.path == "/api/mcp/oauth/start":
                    self._json(200, servidor.arranque)
                    return
                if self.path.startswith("/api/mcp/oauth/callback/"):
                    respuesta = servidor.callback
                    if isinstance(respuesta, list):
                        respuesta = (
                            respuesta.pop(0) if len(respuesta) > 1 else respuesta[0]
                        )
                    self._json(servidor.callback_http, respuesta)
                    return
                self._json(404, {"detail": "no está"})

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._http.daemon_threads = True
        self._hilo = threading.Thread(target=self._http.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._http.server_address[1]}"

    def __enter__(self) -> "_ServidorOAuth":
        self._hilo.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._http.shutdown()
        self._http.server_close()
        self._hilo.join(timeout=5)

    def rutas(self) -> list[str]:
        return [
            f"{peticion['metodo']} {peticion['ruta']}" for peticion in self.peticiones
        ]


@pytest.fixture
def estado_aislado(tmp_path, monkeypatch):
    """A product state of its own: its store, its key, and the vendor path.

    The globals of the vendored store are reset around the test, so nothing
    of the user's real store is read or written.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(
        "OH_PERSISTENCE_DIR", str((tmp_path / "estado" / "agente").resolve())
    )
    monkeypatch.setenv("OH_SECRET_KEY", CLAVE_DE_PRUEBA)
    monkeypatch.syspath_prepend(str(RAIZ / "vendor"))
    from multiagentg.infrastructure.engram.config import warm_up_sdk

    warm_up_sdk()
    from openhands.agent_server import persistence

    persistence.reset_stores()
    yield tmp_path / "estado"
    persistence.reset_stores()


def _configurar_oauth(estado: Path, nombre: str = "documentos") -> None:
    """Write the OAuth2 server the CLI will authorize, through its own writer."""
    from multiagentg.infrastructure.mcp import configuracion

    configuracion.anadir(
        configuracion.Peticion(
            nombre=nombre,
            url="https://mcp.ejemplo.test/mcp",
            autorizacion="oauth2",
            client_id=CLIENT_ID,
            secreto=SECRETO_ESTATICO,
            scopes="leer escribir",
        ),
        estado,
        explicito=True,
    )


def _configurar_bearer(estado: Path, nombre: str = "llano") -> None:
    from multiagentg.infrastructure.mcp import configuracion

    configuracion.anadir(
        configuracion.Peticion(
            nombre=nombre,
            url="https://mcp.ejemplo.test/mcp",
            autorizacion="bearer",
            secreto="token-llano-de-la-prueba",
        ),
        estado,
        explicito=True,
    )


def _guardado(estado: Path) -> str:
    """The manifest on disk, as text, for asserting what never travels in clear."""
    return (estado / "agente" / "settings.json").read_text(encoding="utf-8")


class _EntradaTTY(io.StringIO):
    """The standard input of a person in a terminal: `isatty` says yes."""

    def isatty(self) -> bool:
        return True


def _mcp(
    monkeypatch,
    estado: Path,
    *argv: str,
    entrada: str = "",
    tty: bool = False,
):
    """Run `mag mcp --state-dir <estado> <argv>` in this process and capture it."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", TOKEN_DE_SESION)
    monkeypatch.setattr(
        sys, "stdin", _EntradaTTY(entrada) if tty else io.StringIO(entrada)
    )
    salida = io.StringIO()
    args = cli.build_parser().parse_args(["mcp", "--state-dir", str(estado), *argv])
    codigo = cli._run_mcp(args, salida)
    return codigo, salida.getvalue()


def test_el_flujo_oauth_usa_las_tres_rutas_y_guarda_el_estado(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        servidor.estados = [
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "authorizing",
                "authorization_url": AUTORIZACION,
                "callback_ready": False,
            },
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "authorizing",
                "authorization_url": AUTORIZACION,
                "callback_ready": True,
            },
        ]
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        rutas = servidor.rutas()
        peticiones = servidor.peticiones

    assert codigo == 0, salida
    assert rutas == [
        "POST /api/mcp/oauth/start",
        f"GET /api/mcp/oauth/status/{TRABAJO}",
        f"GET /api/mcp/oauth/status/{TRABAJO}",
        f"POST /api/mcp/oauth/callback/{TRABAJO}",
    ]
    # The canonical start body: the stored server, its complete auth and timeout.
    assert peticiones[0]["cuerpo"] == {
        "name": "documentos",
        "server": {
            "type": "http",
            "url": "https://mcp.ejemplo.test/mcp",
            "auth": {
                "strategy": "oauth2",
                "authentication": {
                    "type": "oauth",
                    "scopes": "leer escribir",
                    "client_id": CLIENT_ID,
                    "client_secret": SECRETO_ESTATICO,
                },
            },
        },
        "timeout": 120,
    }
    # The callback body is exactly the pasted URL, under the one key.
    assert peticiones[-1]["cuerpo"] == {"callback_url": PEGADO}
    # Both token headers, on every request of the flow.
    for peticion in peticiones:
        assert peticion["authorization"] == f"Bearer {TOKEN_DE_SESION}"
        assert peticion["sesion"] == TOKEN_DE_SESION
    # Only the authorization URL is printed for the user, with the vendor words.
    assert AUTORIZACION in salida
    assert "authorizing" in salida
    assert "succeeded" in salida
    for sentinela in SENTINELAS:
        assert sentinela not in salida, sentinela
    # The state landed in the encrypted store, whole, next to the static block.
    from openhands.agent_server.persistence import get_settings_store

    guardado = get_settings_store().load().agent_settings.mcp_config["documentos"]
    assert guardado.auth.authentication.client_id == CLIENT_ID
    assert (
        guardado.auth.authentication.client_secret.get_secret_value()
        == SECRETO_ESTATICO
    )
    assert guardado.auth.state.tokens.access_token.get_secret_value() == ACCESO
    assert guardado.auth.state.tokens.refresh_token.get_secret_value() == REFRESCO
    assert (
        guardado.auth.state.client_info.client_secret.get_secret_value()
        == SECRETO_DINAMICO
    )
    assert guardado.auth.state.token_expires_at == 1234.5
    texto = _guardado(estado)
    assert "gAAAAA" in texto
    for sentinela in (SECRETO_ESTATICO, SECRETO_DINAMICO, ACCESO, REFRESCO):
        assert sentinela not in texto, sentinela
    # The listing reports persisted presence, and probes nothing.
    codigo_lista, salida_lista = _mcp(monkeypatch, estado, "list")
    assert codigo_lista == 0
    assert "oauth=succeeded" in salida_lista
    for sentinela in SENTINELAS:
        assert sentinela not in salida_lista, sentinela


def test_un_segundo_auth_lleva_el_estado_ya_adquirido(estado_aislado, monkeypatch):
    """The start body carries the complete auth: static AND the state acquired."""
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
    with _ServidorOAuth() as segundo:
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            segundo.url,
            entrada=PEGADO + "\n",
        )
        cuerpo = segundo.peticiones[0]["cuerpo"]

    assert codigo == 0, salida
    auth = cuerpo["server"]["auth"]
    assert auth["authentication"]["client_id"] == CLIENT_ID
    assert auth["state"]["tokens"]["access_token"] == ACCESO
    assert auth["state"]["tokens"]["refresh_token"] == REFRESCO
    for sentinela in SENTINELAS:
        assert sentinela not in salida, sentinela


def test_la_palabra_pendiente_se_pinta_una_vez(estado_aislado, monkeypatch):
    """R5 names all four current-job words; `pending` is exercised here too."""
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        servidor.estados = [
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "pending",
                "callback_ready": False,
            },
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "pending",
                "callback_ready": True,
            },
        ]
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 0, salida
    assert salida.count("documentos: pending") == 1
    assert salida.count("documentos: succeeded") == 1


def test_un_exito_que_llega_por_sondeo_se_pinta_una_vez(estado_aislado, monkeypatch):
    """The terminal word is printed by the closing step, never twice."""
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        servidor.estados = [
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "authorizing",
                "callback_ready": True,
            },
            {
                "ok": True,
                "job_id": TRABAJO,
                "status": "succeeded",
                "oauth_state": ESTADO_OAUTH,
            },
        ]
        servidor.callback = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "authorizing",
            "callback_ready": True,
        }
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 0, salida
    assert salida.count("documentos: succeeded") == 1
    assert salida.count("documentos: authorizing") == 1


def test_el_callback_por_terminal_se_pide_con_getpass_sin_eco(
    estado_aislado, monkeypatch
):
    """A TTY reads the callback with `getpass`, with a fixed non-secret prompt."""
    import getpass

    estado = estado_aislado
    _configurar_oauth(estado)
    preguntas: list[str] = []
    monkeypatch.setattr(
        getpass, "getpass", lambda prompt="": preguntas.append(prompt) or PEGADO
    )
    with _ServidorOAuth() as servidor:
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            tty=True,
        )
        callback = [p for p in servidor.peticiones if "callback" in p["ruta"]]

    assert codigo == 0, salida
    assert preguntas == ["pega la URL de callback: "]
    assert callback[0]["cuerpo"] == {"callback_url": PEGADO}
    assert PEGADO not in salida
    assert CODIGO not in salida


def test_un_callback_invalido_sale_1_sin_escribir(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.callback_http = 400
        servidor.callback = {"detail": "Invalid OAuth callback URL"}
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 1
    assert "HTTP 400" in salida
    assert "Invalid OAuth callback URL" not in salida
    for sentinela in SENTINELAS:
        assert sentinela not in salida, sentinela
    assert _guardado(estado) == antes


def test_un_trabajo_fallido_sale_1_con_su_clase_y_sin_texto_crudo(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.estados = [
            {
                "ok": False,
                "job_id": TRABAJO,
                "status": "failed",
                "error_kind": "connection",
                "error": f"detalle crudo con {ACCESO}",
            }
        ]
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        rutas = servidor.rutas()

    assert codigo == 1
    assert "failed" in salida
    assert "connection" in salida
    assert salida.count("documentos: failed") == 1
    assert ACCESO not in salida
    assert "detalle crudo" not in salida
    # A failed job never gets its callback read or posted.
    assert not any("callback" in ruta for ruta in rutas)
    assert _guardado(estado) == antes


@pytest.mark.parametrize(
    "oauth_state",
    [
        None,
        {"tokens": "no-es-un-mapa"},
        {"tokens": {"access_token": ACCESO}, "token_expires_at": "ayer"},
        {},
    ],
)
def test_un_estado_exitoso_mal_formado_o_vacio_sale_1_sin_escribir(
    oauth_state, estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.callback = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "succeeded",
            "oauth_state": oauth_state,
        }
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 1
    assert "succeeded" in salida
    for sentinela in (ACCESO, PEGADO, CODIGO, SECRETO_ESTATICO, SECRETO_DINAMICO):
        assert sentinela not in salida, sentinela
    assert _guardado(estado) == antes


@pytest.mark.parametrize(
    "arranque",
    [
        {"ok": False, "error_kind": "timeout", "error": f"crudo con {ACCESO}"},
        {"ok": True, "authorization_url": AUTORIZACION},
        {"ok": True, "job_id": TRABAJO},
    ],
)
def test_un_arranque_incompleto_sale_1_sin_pollear(
    arranque, estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.arranque = arranque
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        rutas = servidor.rutas()

    assert codigo == 1
    assert rutas == ["POST /api/mcp/oauth/start"]
    assert ACCESO not in salida
    assert "crudo" not in salida
    assert _guardado(estado) == antes


def test_sin_servidor_escuchando_sale_1_con_un_motivo_fijo(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    inicio = time.monotonic()
    codigo, salida = _mcp(
        monkeypatch,
        estado,
        "auth",
        "documentos",
        "--url",
        f"http://127.0.0.1:{puerto_libre()}",
        entrada=PEGADO + "\n",
    )

    assert codigo == 1
    assert "no respondió" in salida
    assert "Traceback" not in salida
    # The bound is the command's own deadline, never a bare number (P-102).
    assert time.monotonic() - inicio < cli.PLAZO_HTTP_OAUTH_S


def test_un_servidor_desconocido_o_no_oauth_se_rechaza_antes_de_la_ruta(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_bearer(estado)
    with _ServidorOAuth() as servidor:
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "no-existe",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        codigo_llano, salida_llano = _mcp(
            monkeypatch,
            estado,
            "auth",
            "llano",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        assert servidor.peticiones == []

    assert codigo == 1
    assert "no está configurado" in salida
    assert codigo_llano == 1
    assert "OAuth2" in salida_llano


@pytest.mark.parametrize("entrada", ["", "\n", "   \n"])
def test_un_callback_vacio_no_se_envia(entrada, estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=entrada,
        )
        rutas = servidor.rutas()

    assert codigo == 1
    assert not any("callback" in ruta for ruta in rutas)
    assert PEGADO not in salida
    assert _guardado(estado) == antes


def test_un_exito_sin_ok_no_guarda_nada(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.callback = {
            "ok": False,
            "job_id": TRABAJO,
            "status": "succeeded",
            "oauth_state": ESTADO_OAUTH,
        }
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 1
    assert "sin ok" in salida
    for sentinela in SENTINELAS:
        assert sentinela not in salida, sentinela
    assert _guardado(estado) == antes


class _Reloj:
    """A monotonic clock the test moves: the sleeps advance it, nothing waits."""

    def __init__(self) -> None:
        self.ahora = 0.0
        self.dormido: list[float] = []

    def monotonic(self) -> float:
        return self.ahora

    def sleep(self, segundos: float) -> None:
        self.dormido.append(segundos)
        self.ahora += segundos


def test_el_plazo_de_callback_ready_se_corta_por_monotonic(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    reloj = _Reloj()
    monkeypatch.setattr(cli, "time", reloj)
    with _ServidorOAuth() as servidor:
        servidor.estado_fijo = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "authorizing",
            "callback_ready": False,
        }
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        consultas = [r for r in servidor.rutas() if r.startswith("GET")]
        con_callback = [r for r in servidor.rutas() if "callback" in r]

    assert codigo == 1
    assert f"{cli.PLAZO_CALLBACK_READY_S:g} s" in salida
    # t = 0, 0.25, ..., 5.0: the deadline is checked before sleeping again.
    assert len(consultas) == 21
    assert reloj.dormido == [cli.INTERVALO_CALLBACK_S] * 20
    assert con_callback == []
    # The word is printed once although the job repeated it 21 times.
    assert salida.count("authorizing") == 1


def test_el_plazo_terminal_se_corta_por_monotonic(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    reloj = _Reloj()
    monkeypatch.setattr(cli, "time", reloj)
    with _ServidorOAuth() as servidor:
        servidor.estado_fijo = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "authorizing",
            "callback_ready": True,
        }
        servidor.callback = {
            "ok": True,
            "job_id": TRABAJO,
            "status": "authorizing",
            "callback_ready": True,
        }
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
        consultas = [r for r in servidor.rutas() if r.startswith("GET")]

    assert codigo == 1
    assert f"{cli.PLAZO_OAUTH_S:g} s" in salida
    # The callback answer is the first poll of the terminal wait: 120 s more.
    assert len(consultas) == 121
    assert reloj.dormido == [cli.INTERVALO_OAUTH_S] * 120


def test_logout_quita_el_estado_entero_y_conserva_el_servidor(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    codigo, salida = _mcp(monkeypatch, estado, "logout", "documentos")

    assert codigo == 0
    from openhands.agent_server.persistence import get_settings_store

    guardado = get_settings_store().load().agent_settings.mcp_config["documentos"]
    assert guardado.auth.state is None
    assert guardado.auth.strategy == "oauth2"
    assert guardado.auth.authentication.client_id == CLIENT_ID
    assert (
        guardado.auth.authentication.client_secret.get_secret_value()
        == SECRETO_ESTATICO
    )
    assert guardado.auth.authentication.scopes == "leer escribir"
    _, salida_lista = _mcp(monkeypatch, estado, "list")
    assert "oauth=pending" in salida_lista
    for sentinela in SENTINELAS:
        assert sentinela not in salida + salida_lista, sentinela
    # A second logout has nothing to remove: exit 0 and the file is untouched.
    ruta = estado / "agente" / "settings.json"
    antes = ruta.read_bytes()
    codigo_otra, salida_otra = _mcp(monkeypatch, estado, "logout", "documentos")
    assert codigo_otra == 0
    assert "no tenía" in salida_otra
    assert ruta.read_bytes() == antes


def test_logout_de_un_desconocido_o_no_oauth_sale_1_sin_tocar(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_bearer(estado)
    antes = _guardado(estado)

    codigo, salida = _mcp(monkeypatch, estado, "logout", "no-existe")
    codigo_llano, salida_llano = _mcp(monkeypatch, estado, "logout", "llano")

    assert codigo == 1
    assert "no está configurado" in salida
    assert codigo_llano == 1
    assert "OAuth2" in salida_llano
    assert _guardado(estado) == antes


def _almacen_roto(monkeypatch):
    """The store that reads but cannot write: a failure with the file intact."""
    from multiagentg.infrastructure.mcp import configuracion

    real = configuracion._almacen

    class Roto:
        def __init__(self, almacen) -> None:
            self._almacen = almacen
            self.cipher = getattr(almacen, "cipher", None)

        def load(self):
            return self._almacen.load()

        def update(self, actualizar):
            raise RuntimeError("el disco no deja escribir")

    monkeypatch.setattr(
        configuracion, "_almacen", lambda config=None: Roto(real(config))
    )


def test_un_fallo_del_almacen_en_logout_no_cambia_nada(estado_aislado, monkeypatch):
    estado = estado_aislado
    _configurar_oauth(estado)
    with _ServidorOAuth() as servidor:
        _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )
    antes = _guardado(estado)
    _almacen_roto(monkeypatch)

    codigo, salida = _mcp(monkeypatch, estado, "logout", "documentos")

    assert codigo == 1
    assert "clave de secretos" in salida
    assert _guardado(estado) == antes


def test_un_fallo_del_almacen_al_guardar_sale_1_sin_escribir(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        _almacen_roto(monkeypatch)
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 1
    for sentinela in SENTINELAS:
        assert sentinela not in salida, sentinela
    assert _guardado(estado) == antes


def test_auth_lee_el_estado_nombrado_aunque_sea_el_de_defecto(
    estado_aislado, monkeypatch, tmp_path
):
    """A named default directory wins over an inherited store (R7).

    The store globals are reset after arranging the environment, so what is
    measured is the CLI's own decision, as in a fresh process.
    """
    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(defecto))
    _configurar_oauth(defecto)
    from openhands.agent_server import persistence

    persistence.reset_stores()
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str((heredado / "agente").resolve()))
    monkeypatch.setenv("OH_SECRET_KEY", CLAVE_DE_PRUEBA)
    with _ServidorOAuth() as servidor:
        codigo, salida = _mcp(
            monkeypatch,
            defecto,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 0, salida
    assert not (heredado / "agente" / "settings.json").exists()
    assert "gAAAAA" in _guardado(defecto)


def test_la_lista_no_sonda_el_servidor(estado_aislado, monkeypatch):
    """`list` reports what is stored; it opens nothing (R5)."""
    from multiagentg.infrastructure.mcp import configuracion

    estado = estado_aislado
    with _ServidorOAuth() as servidor:
        configuracion.anadir(
            configuracion.Peticion(
                nombre="sin-sonda", url=servidor.url, autorizacion="none"
            ),
            estado,
            explicito=True,
        )
        codigo, salida = _mcp(monkeypatch, estado, "list")

        assert servidor.peticiones == []

    assert codigo == 0
    assert "sin-sonda" in salida
    assert "oauth=not-required" in salida


def test_un_error_http_de_una_ruta_sale_1_con_su_estado_y_nada_mas(
    estado_aislado, monkeypatch
):
    estado = estado_aislado
    _configurar_oauth(estado)
    antes = _guardado(estado)
    with _ServidorOAuth() as servidor:
        servidor.status_http = 500
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 1
    assert "HTTP 500" in salida
    assert "el estado no se pudo leer" not in salida
    assert _guardado(estado) == antes


def test_el_cliente_oauth_usa_el_plazo_http_finito(estado_aislado, monkeypatch):
    """Every request of the flow is bounded by `PLAZO_HTTP_OAUTH_S`."""
    from multiagentg.infrastructure.agent_server import tui_client

    estado = estado_aislado
    _configurar_oauth(estado)
    plazos: list[float | None] = []

    class ClienteGrabado(tui_client.ClienteTui):
        def __init__(self, *args, **kwargs):
            plazos.append(kwargs.get("timeout_s"))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(tui_client, "ClienteTui", ClienteGrabado)
    with _ServidorOAuth() as servidor:
        codigo, salida = _mcp(
            monkeypatch,
            estado,
            "auth",
            "documentos",
            "--url",
            servidor.url,
            entrada=PEGADO + "\n",
        )

    assert codigo == 0, salida
    assert plazos == [cli.PLAZO_HTTP_OAUTH_S]


# --- The real server and the CLI, on one store and one key (F-8) -------------

SONDA_SERVIDOR_REAL = r"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

datos = Path(sys.argv[1])
raiz = Path(sys.argv[2])
estado = datos / "estado"
estado.mkdir(parents=True)
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str((estado / "agente").resolve())
os.environ["OH_SECRET_KEY"] = "test-only-encryption-key"

from multiagentg.infrastructure.engram.config import warm_up_sdk

warm_up_sdk()
import httpx
import uvicorn

from multiagentg.infrastructure.agent_server.agent_server import create_app

TOKEN = "t" * 32
app = create_app(
    auth_token=TOKEN,
    conversations_path=estado / "conversations",
    workspace_path=estado / "workspace",
)
sonda = socket.socket()
sonda.bind(("127.0.0.1", 0))
puerto = sonda.getsockname()[1]
sonda.close()
servidor = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error")
)
threading.Thread(target=servidor.run, daemon=True).start()
for _ in range(400):
    if servidor.started:
        break
    time.sleep(0.05)
base = f"http://127.0.0.1:{puerto}"
salida = {"arrancado": bool(servidor.started)}
cabeceras = {"Authorization": "Bearer " + TOKEN, "X-Session-API-Key": TOKEN}
entorno = dict(os.environ)
entorno["PYTHONPATH"] = os.pathsep.join([str(raiz / "src"), str(raiz / "vendor")])


def cli(*argumentos, entrada=""):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "mcp",
            "--state-dir",
            str(estado),
            *argumentos,
        ],
        input=entrada,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=entorno,
    )


with httpx.Client(
    base_url=base, timeout=30.0, trust_env=False, headers=cabeceras
) as c:
    alta = cli(
        "add",
        "compartido",
        "--url",
        "https://mcp.ejemplo.test/mcp",
        "--autorizacion",
        "oauth2",
        "--client-id",
        "app-de-prueba",
        entrada="secreto-estatico\n",
    )
    salida["alta"] = alta.returncode
    servidores = {s["nombre"]: s for s in c.get("/api/mcp").json()["servidores"]}
    salida["pendiente_antes"] = servidores["compartido"]["oauth"]
    salida["client_id_antes"] = servidores["compartido"]["client_id"]
    r = c.patch(
        "/api/settings/mcp/compartido",
        json={
            "auth": {
                "strategy": "oauth2",
                "authentication": {"type": "oauth", "client_id": "app-de-prueba"},
                "state": {
                    "tokens": {"access_token": "acceso-de-la-prueba"},
                    "token_expires_at": 5.0,
                },
            }
        },
    )
    salida["parche"] = r.status_code
    lista = cli("list")
    salida["lista_con_estado"] = "oauth=succeeded" in lista.stdout
    salida["lista_sin_token"] = "acceso-de-la-prueba" not in lista.stdout
    baja = cli("logout", "compartido")
    salida["baja"] = baja.returncode
    servidores = {s["nombre"]: s for s in c.get("/api/mcp").json()["servidores"]}
    salida["pendiente_despues"] = servidores["compartido"]["oauth"]
    salida["client_id_despues"] = servidores["compartido"]["client_id"]

servidor.should_exit = True
print("RESULTADO " + json.dumps(salida), flush=True)
os._exit(0)
"""


def test_el_servidor_real_y_la_cli_comparten_estado_y_clave(tmp_path):
    """The design's precondition, with the real server and the CLI on one store.

    Both run in a clean subprocess, the pattern of the vendor probes of this
    file: the suite's collection order can leave the vendor half-imported in
    this process, and the real server needs its own import order. The OAuth
    exchange itself belongs to the vendored routes and stays with the fake
    server; this proves the shared directory and `OH_SECRET_KEY`.
    """
    home = tmp_path / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA_SERVIDOR_REAL, str(tmp_path), str(RAIZ)],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    salida = json.loads(lineas[-1][len("RESULTADO ") :])

    assert salida["arrancado"] is True
    assert salida["alta"] == 0
    assert salida["pendiente_antes"] == "pending"
    assert salida["client_id_antes"] == CLIENT_ID
    assert salida["parche"] == 200
    assert salida["lista_con_estado"] is True
    assert salida["lista_sin_token"] is True
    assert salida["baja"] == 0
    assert salida["pendiente_despues"] == "pending"
    assert salida["client_id_despues"] == CLIENT_ID
