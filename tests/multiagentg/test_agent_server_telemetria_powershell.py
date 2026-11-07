"""El shell del agente no manda la telemetría de PowerShell 7 (P-074).

En Windows la terminal del agente prefiere `pwsh` (PowerShell 7) a `powershell`, y
PowerShell 7 envía telemetría salvo que `POWERSHELL_TELEMETRY_OPTOUT` valga 1, true
o yes. El vendor construye el entorno de esa terminal (y el de las órdenes de
bash) copiando el del proceso, así que basta con fijarlo al montar el servidor:
ningún parche más al vendor. Decisión cerrada: telemetría ninguna a terceros.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure.agent_server import agent_server as a
from tests.multiagentg.plazos import MARGEN_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
VARIABLE = "POWERSHELL_TELEMETRY_OPTOUT"


@pytest.fixture
def sin_variable(monkeypatch):
    """La variable ausente, y restituida al terminar el test."""
    monkeypatch.setenv(VARIABLE, "x")
    monkeypatch.delenv(VARIABLE)


@pytest.mark.parametrize("previo", ["0", "", "false"])
def test_el_helper_fuerza_el_opt_out_aunque_el_entorno_diga_otra_cosa(
    monkeypatch, previo
):
    # «0» o vacío dejan la telemetría encendida: se fuerza en vez de respetarlo.
    monkeypatch.setenv(VARIABLE, previo)
    a._sin_telemetria_de_powershell()
    assert os.environ[VARIABLE] == "1"


def test_el_helper_la_fija_si_no_existe(sin_variable):
    a._sin_telemetria_de_powershell()
    assert os.environ[VARIABLE] == "1"


def test_montar_el_servidor_apaga_la_telemetria(sin_variable):
    a.create_app(auth_token="t" * 32)
    assert os.environ[VARIABLE] == "1"


SONDA = """
import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure.agent_server import agent_server as a

assert a.VENDOR_AVAILABLE, a._vendor_error
datos, casa, pwsh = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
from openhands.sdk.utils import sanitized_env
from openhands.tools.terminal.env import build_terminal_env
from tests.multiagentg.plazos import PLAZO_PROCESO_S

entorno = build_terminal_env()
print("terminal", entorno.get("POWERSHELL_TELEMETRY_OPTOUT"))
print("bash", sanitized_env().get("POWERSHELL_TELEMETRY_OPTOUT"))
for nombre in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
    entorno[nombre] = str(casa)
try:
    subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-Command", "1"],
        env=entorno,
        check=True,
        capture_output=True,
        timeout=PLAZO_PROCESO_S,
    )
except subprocess.TimeoutExpired:
    # Sin esta línea, un corte por tiempo se lee como un `uuid` que falta.
    print("uuid", "TIMEOUT")
else:
    print("uuid", sorted(p.name for p in casa.rglob("telemetry*")))
"""


def test_la_terminal_y_el_bash_del_vendor_heredan_el_opt_out(tmp_path):
    """Con el vendor real, el entorno de su terminal lleva el opt-out y un `pwsh`
    lanzado con él no deja `telemetry.uuid` en un HOME vacío.

    Los plazos salen de `plazos.py`, no son números sueltos: el `pwsh` de dentro y
    el proceso que lo lanza deben acabar solos (`PLAZO_PROCESO_S`), y el plazo del
    padre es el del hijo más `MARGEN_S`. En el runner cargado el `pwsh` del alias de
    la Microsoft Store pasó de 60 s y el test fallaba con un `uuid` ausente, no con
    lo que era: un corte por tiempo (P-102).
    """
    pwsh = shutil.which("pwsh")
    assert pwsh, "el entorno debe traer PowerShell 7 (pwsh) para ejecutar este test"
    datos, casa = tmp_path / "datos", tmp_path / "casa"
    datos.mkdir()
    casa.mkdir()
    entorno = {k: v for k, v in os.environ.items() if k != VARIABLE}
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ), str(RAIZ / "src"), str(RAIZ / "vendor")]
    )
    entorno["HOME"] = str(casa)
    entorno["USERPROFILE"] = str(casa)
    for nombre in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        entorno.pop(nombre, None)
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos), str(casa), pwsh],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S + MARGEN_S,
    )
    lineas = dict(
        linea.split(" ", 1)
        for linea in resultado.stdout.splitlines()
        if linea.split(" ", 1)[0] in {"terminal", "bash", "uuid"}
    )
    assert lineas.get("terminal") == "1", resultado.stdout + resultado.stderr
    assert lineas.get("bash") == "1", resultado.stdout + resultado.stderr
    assert lineas.get("uuid") == "[]", resultado.stdout + resultado.stderr
