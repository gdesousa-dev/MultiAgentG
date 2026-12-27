"""Los cambios al servicio vendido se notan si se pierden (P-103).

Cada fichero que se tocó consta en `PARCHEADOS` de `test_vendor_manifiesto.py`;
aquí, qué hace cada cambio, para que un vendor nuevo que los pise falle con su
motivo y no con un 404 en la pantalla.
"""

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
AUTOMATION = RAIZ / "vendor" / "openhands" / "automation"


def _texto(ruta: str) -> str:
    return (AUTOMATION / ruta).read_text(encoding="utf-8")


def test_el_despachador_ejecuta_por_el_backend_y_no_por_el_shell_de_la_nube():
    despachador = _texto("dispatcher.py")
    assert "await backend.execute(" in despachador
    assert "await execute_in_context(" not in despachador


def test_get_backend_consulta_la_fabrica_que_registra_el_producto():
    backends = _texto("backends/__init__.py")
    assert "def set_backend_factory(" in backends
    assert backends.index("_BACKEND_FACTORY(run)") < backends.index(
        "LocalAgentServerBackend(\n            agent_server_url"
    )


def test_el_backend_base_conserva_el_comportamiento_original_por_defecto():
    base = _texto("backends/base.py")
    assert "async def execute(" in base
    assert "execute_in_context(" in base


def test_la_analitica_es_siempre_un_no_op():
    texto = _texto("telemetry.py")
    cuerpo = texto.split("async def _capture_automation_event(")[1]
    # Lo primero que hace la función, antes de leer la configuración, es salir.
    primera = [
        linea.strip()
        for linea in cuerpo.splitlines()
        if linea.strip() and not linea.strip().startswith("#")
    ]
    cuerpo_util = primera[primera.index(") -> None:") + 1]
    assert cuerpo_util == "return"


def test_importar_el_almacen_no_exige_los_paquetes_de_nube():
    almacen = _texto("storage/__init__.py")
    assert "__getattr__" in almacen
    for linea in almacen.splitlines():
        assert not linea.startswith(
            (
                "from openhands.automation.storage.google_cloud",
                "from openhands.automation.storage.s3",
            )
        )
    for fichero in ("local.py", "file_store.py", "factory.py"):
        texto = _texto("storage/" + fichero)
        assert "from google" not in texto
        assert "storage.google_cloud import" not in texto.replace(
            "        from openhands.automation.storage.google_cloud import", ""
        )


def test_el_servicio_no_importa_paquetes_de_nube_ni_de_slack_para_arrancar():
    """Los routers, el planificador, el despachador y el vigilante se importan sin
    google, asyncpg, slack_sdk, prometheus_client ni pg8000."""
    codigo = (
        "import sys\n"
        "import openhands.sdk.agent, openhands.sdk.event, openhands.sdk.llm, "
        "openhands.sdk.tool\n"
        "import openhands.automation.router, openhands.automation.preset_router, "
        "openhands.automation.draft_router, openhands.automation.capabilities_router, "
        "openhands.automation.telemetry_router, openhands.automation.scheduler, "
        "openhands.automation.dispatcher, openhands.automation.watchdog\n"
        "malos = [m for m in ('google', 'asyncpg', 'pg8000', 'slack_sdk', "
        "'prometheus_client', 'boto3') if m in sys.modules]\n"
        "print('MALOS', malos)\n"
    )
    entorno = dict(os.environ)
    previo = entorno.get("PYTHONPATH")
    ruta = [str(RAIZ / "src"), str(RAIZ / "vendor")] + ([previo] if previo else [])
    entorno["PYTHONPATH"] = os.pathsep.join(ruta)
    resultado = subprocess.run(
        [sys.executable, "-W", "error", "-c", codigo],
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert "MALOS []" in resultado.stdout, resultado.stdout + resultado.stderr[-2000:]


def test_el_servidor_pide_a_litellm_los_catalogos_que_trae_y_no_los_de_github():
    """Sin esto, importar litellm descarga tres listas de raw.githubusercontent.com."""
    codigo = (
        "import os\n"
        "import multiagentg.infrastructure.agent_server.agent_server\n"
        "print('LITELLM', os.environ.get('LITELLM_LOCAL_MODEL_COST_MAP'), "
        "os.environ.get('LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS'))\n"
    )
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = str(RAIZ / "src")
    entorno["LITELLM_LOCAL_MODEL_COST_MAP"] = "False"
    resultado = subprocess.run(
        [sys.executable, "-c", codigo],
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert "LITELLM True True" in resultado.stdout, resultado.stdout + resultado.stderr


# --- the preset's own characters --------------------------------------------


SONDA_PRESET = """
import hashlib
import io
import sys
import tarfile

sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
from multiagentg.infrastructure.agent_server import agent_server  # noqa: F401
from openhands.automation import preset_router as pr
from multiagentg.infrastructure.automatizaciones.guiones import huellas_admitidas

paquete = pr._generate_tarball("hola")
with tarfile.open(fileobj=io.BytesIO(paquete), mode="r:gz") as tar:
    main = tar.extractfile("main.py").read()

admitidas = huellas_admitidas()["main.py"]
huella = hashlib.sha256(main).hexdigest()
print("HUELLA", huella[:12])
print("ADMITIDA", huella in admitidas)
print("TAMANO", len(main))
"""


def test_el_preset_se_empaqueta_con_sus_caracteres_y_el_producto_lo_admite():
    """El `main.py` del paquete es el guion del producto, con sus caracteres.

    Sin la lectura explícita en UTF-8, el preset vuelve con la codificación de
    la plataforma y sus caracteres propios llegan manglados: el paquete deja de
    ser el guion que el producto admite y toda automat creada desde el canvas
    falla al ejecutarse con «no es el guion del producto». En Linux la
    codificación por defecto ya es UTF-8, así que el defecto solo se ve en
    Windows.
    """
    import os

    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "vendor"), str(RAIZ / "src")])
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            SONDA_PRESET,
            str(RAIZ / "vendor"),
            str(RAIZ / "src"),
        ],
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert "ADMITIDA True" in resultado.stdout, (
        resultado.stdout + resultado.stderr[-2000:]
    )


# --- the migrations close what they open --------------------------------------


SONDA_MIGRACIONES = """
import gc
import sys
import warnings
from pathlib import Path

from multiagentg.infrastructure.automatizaciones import servicio
from multiagentg.infrastructure.automatizaciones.config import ConfigAutomatizaciones

servicio.preparar_vendor()
gc.collect()
abiertas = []
sys.unraisablehook = lambda aviso: abiertas.append(str(aviso.exc_value))
warnings.simplefilter("error", ResourceWarning)
config = ConfigAutomatizaciones(carpeta=Path(sys.argv[1]), puerto=51234, token="t" * 32)
servicio._migrar(config)
gc.collect()
print("MIGRADA", config.base_de_datos.is_file(), "ABIERTAS", abiertas)
"""


def test_las_migraciones_cierran_su_conexion(tmp_path):
    """Every start of the server migrates: a connection left open each time was
    closed by the collector, in the middle of whatever ran then."""
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA_MIGRACIONES, str(tmp_path)],
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert "MIGRADA True ABIERTAS []" in resultado.stdout, (
        resultado.stdout[-2000:] + resultado.stderr[-2000:]
    )
