"""La sonda de PowerShell del vendor tarda lo que tardan las máquinas cargadas (P-104).

El valor original de 5 s lo agotaba, arrancando en frío, el alias de la Microsoft
Store de `pwsh`: la sonda descartaba el PowerShell que sí servía y la terminal se
creaba con otro shell o sin ella, que en la suite eran errores de fixture que
caían sobre cada prueba del fichero.
"""

import os
import subprocess
import sys
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]


def _sonda(expr: str) -> str:
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "vendor"), str(RAIZ / "src"), entorno.get("PYTHONPATH", "")]
    )
    proc = subprocess.run(
        [sys.executable, "-c", f"import openhands.sdk.agent;{expr}"],
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
        cwd=str(RAIZ),
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    return proc.stdout.strip()


def test_la_constante_existe_y_es_mayor_que_la_original():
    """La constante es nombrada y no un número dentro de la condición, y vale más
    que los 5 s que descartaban un PowerShell lento."""
    assert (
        float(
            _sonda(
                "from openhands.tools.terminal.terminal import factory;"
                "print(factory.HOLGURA_SONDA_POWERSHELL_S)"
            )
        )
        == 30.0
    )


def test_la_sonda_encuentra_un_powershell_utilizable():
    """Y sigue encontrando uno: la holgura no cambia qué se acepta, solo cuánto
    se espera antes de descartar."""
    assert (
        _sonda(
            "from openhands.tools.terminal.terminal import factory;"
            "print(factory._is_powershell_available())"
        )
        == "True"
    )


def test_un_candidato_que_no_sirve_se_sigue_descartando():
    """La red de seguridad sigue ahí: un ejecutable que contesta con un código
    distinto de cero no se devuelve, aunque exista."""
    expresion = (
        "import sys;"
        "from openhands.tools.terminal.terminal import factory;"
        "r=factory._get_powershell_command(sys.executable);"
        "print(r)"
    )
    respuesta = _sonda(expresion)
    assert respuesta != sys.executable, "un intérprete que contesta 1 no es un shell"
