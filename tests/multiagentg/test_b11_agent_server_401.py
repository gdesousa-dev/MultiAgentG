"""The mount still guards what it guards, with the MCP depth installed (B-11).

`agent_server.py` calls `instalar_profundidad_mcp()` inside `create_app`
(`agent_server.py:1605-1616`), and a hook installed there must not cost the app
its routes: the lesson of P-114 is that a mount broken that way answers 404
where the guard answers 401, and a 404 says nothing about who is asking.

Everything false here is marked as such and nothing else is: the credential is
a fixed string of the test. What is real is the app itself —`create_app` with
the vendored server mounted, the auth of `/v1` and the MCP depth hooks— and the
requests that go out without a credential.

What is measured, each thing with its own assertion:

1. a request with no credential is 401, not 404: the guard answers, and it
   answers where the mount says it answers;
2. the same route with a credential that is not the session's is 401;
3. the MCP depth is installed once `create_app` ran, and it is idempotent: the
   marks of its three substitutions are set and a second installation does not
   wrap twice.

It runs in its own process because the app measures the vendored tree at import
time (`VENDOR_AVAILABLE`): without `vendor/` on `PYTHONPATH` the app it builds
is the one without an agent, and that is not the app whose routes are being
measured here.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

SONDA = """
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import mcp_profundidad

datos = Path(sys.argv[1])
os.environ["MULTIAGENTG_HOME"] = str(datos)
salida = {"vendor": a.VENDOR_AVAILABLE}
assert salida["vendor"], a._vendor_error

app = a.create_app(auth_token="secreto-de-la-prueba")
cliente = TestClient(app, client=("127.0.0.1", 50000))
salida["sin_credencial"] = cliente.get(
    "/v1/models", headers={"host": "127.0.0.1"}
).status_code
salida["otra_credencial"] = cliente.get(
    "/v1/models",
    headers={"host": "127.0.0.1", "Authorization": "Bearer otra-credencial"},
).status_code

from openhands.agent_server import mcp_oauth_store as almacen
from openhands.sdk.conversation.impl import local_conversation as conversacion
from openhands.sdk.mcp import utils as utilidades

marca = mcp_profundidad._MARCA
salida["cliente_del_producto"] = getattr(utilidades.MCPClient, marca, False)
salida["proveedor_envuelto"] = getattr(
    almacen.create_settings_backed_mcp_tool_provider, marca, False
)
salida["herramientas_envueltas"] = getattr(
    conversacion.LocalConversation._runtime_mcp_tools_for_agent, marca, False
)
proveedor_antes = almacen.create_settings_backed_mcp_tool_provider
mcp_profundidad.instalar_profundidad_mcp()
salida["idempotente"] = (
    almacen.create_settings_backed_mcp_tool_provider is proveedor_antes
)

print("RESULTADO " + json.dumps(salida, default=str), flush=True)
os._exit(0)
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("b11mcp")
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
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-4000:] + "\n" + proceso.stderr[-4000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_el_servidor_vendido_se_monto(sonda):
    assert sonda["vendor"] is True


def test_sin_credencial_es_401_y_no_404(sonda):
    assert sonda["sin_credencial"] == 401


def test_con_otra_credencial_es_401(sonda):
    assert sonda["otra_credencial"] == 401


def test_la_profundidad_mcp_queda_instalada_y_es_idempotente(sonda):
    assert sonda["cliente_del_producto"] is True
    assert sonda["proveedor_envuelto"] is True
    assert sonda["herramientas_envueltas"] is True
    assert sonda["idempotente"] is True
