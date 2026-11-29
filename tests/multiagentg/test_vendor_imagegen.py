"""The agent's image tool, in the real vendored mount (B-29).

The suite runs without the vendor on the path, so this runs in a process of its
own with `vendor/` on it, exactly like the other `test_vendor_*.py` files: the
tool is registered by the real mount (`create_app`) and what is checked is what
the audit asks for.

What is checked: that the tool is NOT registered with the flag off (its
default: the experimental surface must not exist until someone turns it on),
that WITH the flag on the mount registers it with the name an agent asks for,
with the schema the pipeline reads (prompt and save path required, the edit
references and the background parameters optional), and that the accounting
the tool counts in is THE one the application mounts —the same instance the
`/v1` routes count with, never a second accumulator.

There is no image key and no approved image provider in this environment: the
policy in the probe names none, and the closed registry stays empty, which is
exactly what the product ships.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as montaje
from multiagentg.infrastructure.agent_server import imagegen_body

datos = Path(sys.argv[1])
datos.mkdir(parents=True, exist_ok=True)
salida = {}
app = montaje.create_app(auth_token="t" * 32, conversations_path=datos / "conv")
with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    c.get("/api/server_info")

from openhands.sdk.tool.registry import list_registered_tools, resolve_tool
from openhands.sdk.tool import Tool

salida["registrada"] = "image_gen" in list_registered_tools()
if salida["registrada"]:
    from multiagentg.infrastructure.web.imagegen import TOOL_NAME

    herramientas = resolve_tool(Tool(name=TOOL_NAME), None)
    salida["resuelta"] = [h.name for h in herramientas]
    salida["escritura"] = herramientas[0].annotations.readOnlyHint
    esquema = herramientas[0].to_openai_tool()["function"]
    salida["esquema_nombre"] = esquema["name"]
    salida["esquema_requeridos"] = esquema["parameters"]["required"]
    salida["esquema_prompt"] = "prompt" in esquema["parameters"]["properties"]
    salida["esquema_referencias"] = "reference_images" in esquema["parameters"]["properties"]
    salida["esquema_fondo"] = "background" in esquema["parameters"]["properties"]
    salida["esquema_trabajo"] = "job_id" in esquema["parameters"]["properties"]
# The accounting the tool counts in is THE one the application mounts.
salida["contabilidad"] = imagegen_body._CONTABILIDAD.actual() is app.state.uso_v1
print("RESULTADO " + json.dumps(salida))
"""


def _sonda(tmp_path, prefs=""):
    home = tmp_path / "home"
    home.mkdir()
    if prefs:
        (home / "prefs.toml").write_text(prefs, encoding="utf-8")
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp_path / "datos")],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-5000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def con_la_bandera_apagada(tmp_path_factory):
    return _sonda(tmp_path_factory.mktemp("apagada"))


@pytest.fixture(scope="module")
def con_la_bandera_encendida(tmp_path_factory):
    return _sonda(
        tmp_path_factory.mktemp("encendida"),
        prefs="[image_gen]\nenabled = true\n",
    )


def test_sin_la_bandera_la_herramienta_no_se_registra(con_la_bandera_apagada):
    """The experimental flag is the registration switch, and it is off by
    default: the name is not in the registry and the agent never sees it."""
    assert con_la_bandera_apagada["registrada"] is False


def test_la_contabilidad_es_la_de_la_aplicacion(con_la_bandera_encendida):
    """One accounting: the instance the tool counts in is `app.state.uso_v1`,
    the same one the `/v1` routes count with —not a second accumulator."""
    assert con_la_bandera_encendida["contabilidad"] is True


def test_con_la_bandera_el_montaje_la_registra(con_la_bandera_encendida):
    assert con_la_bandera_encendida["registrada"] is True
    assert con_la_bandera_encendida["resuelta"] == ["image_gen"]
    assert con_la_bandera_encendida["esquema_nombre"] == "image_gen"


def test_el_esquema_lleva_el_prompt_la_ruta_y_los_parametros_del_fondo(
    con_la_bandera_encendida,
):
    assert sorted(con_la_bandera_encendida["esquema_requeridos"]) == [
        "output_path",
        "prompt",
    ]
    assert con_la_bandera_encendida["esquema_prompt"] is True
    assert con_la_bandera_encendida["esquema_referencias"] is True
    assert con_la_bandera_encendida["esquema_fondo"] is True
    assert con_la_bandera_encendida["esquema_trabajo"] is True


def test_la_herramienta_declara_que_escribe_un_fichero(con_la_bandera_encendida):
    """It writes the image to the declared file: it is not a read, which is
    what makes the `plan` mode deny it and `preguntar` ask for it."""
    assert con_la_bandera_encendida["escritura"] is False
