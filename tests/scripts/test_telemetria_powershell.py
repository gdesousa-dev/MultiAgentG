"""PowerShell 7 no manda telemetría desde el CI (P-074).

`pwsh` 7 envía telemetría y deja `telemetry.uuid` en su caché salvo que
`POWERSHELL_TELEMETRY_OPTOUT` valga 1, true o yes (Windows PowerShell 5.1 no la
tiene). La decisión cerrada es «telemetría ninguna a terceros»: la variable va en
los workflows y en todo `pwsh` que lance el repo.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((RAIZ / ".github" / "workflows").glob("*.yml"))
VARIABLE = "POWERSHELL_TELEMETRY_OPTOUT"


def _pwsh() -> str:
    pwsh = shutil.which("pwsh")
    assert pwsh, "el entorno debe traer PowerShell 7 (pwsh) para ejecutar estos tests"
    return pwsh


def _entorno_aislado(carpeta: Path) -> dict[str, str]:
    """Sin la variable y con todos los sitios donde PowerShell guarda su caché
    dentro de `carpeta/casa`."""
    entorno = {k: v for k, v in os.environ.items() if k != VARIABLE}
    casa = carpeta / "casa"
    casa.mkdir()
    for nombre in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        entorno[nombre] = str(casa)
    for nombre in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        entorno.pop(nombre, None)
    return entorno


def _telemetria_en(carpeta: Path) -> list[str]:
    return sorted(p.name for p in (carpeta / "casa").rglob("telemetry*"))


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_cada_workflow_fija_la_variable_a_nivel_de_workflow(ruta):
    flujo = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    assert flujo["env"][VARIABLE] == "1"
    for nombre, job in flujo["jobs"].items():
        assert job.get("env", {}).get(VARIABLE, "1") == "1", nombre
        for paso in job["steps"]:
            assert paso.get("env", {}).get(VARIABLE, "1") == "1", nombre


# Lo que `pwsh` decide al arrancar, leído de su propio tipo interno de telemetría.
# El `telemetry.uuid` no sirve de señal en todas partes: en Windows va a la carpeta
# conocida del usuario, que no hace caso del entorno aislado, y el `pwsh` de la
# Store virtualiza AppData (P-099). Y nunca se lanza `pwsh` SIN la variable para
# comprobar que enviaría: ese arranque mandaría telemetría de verdad.
_TIPO = (
    "$t = [psobject].Assembly.GetType("
    "'Microsoft.PowerShell.Telemetry.ApplicationInsightsTelemetry'); "
    "$f = [Reflection.BindingFlags]'Public,NonPublic,Static'; "
)
_VARIABLE_QUE_LEE = _TIPO + "$t.GetField('_telemetryOptoutEnvVar', $f).GetValue($null)"
_PUEDE_ENVIAR = _TIPO + "$t.GetProperty('CanSendTelemetry', $f).GetValue($null)"


def _pwsh_dice(orden: str, entorno: dict[str, str]) -> str:
    salida = subprocess.run(
        [_pwsh(), "-NoProfile", "-NonInteractive", "-Command", orden],
        env=entorno,
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
    )
    return salida.stdout.strip()


def test_pwsh_lee_esta_variable_y_con_ella_no_envia_telemetria(tmp_path):
    """El supuesto en el que se apoya todo lo demás, comprobado con el `pwsh` real:
    la variable que lee es la que fija el repo y, con ella, decide no enviar y no
    deja uuid."""
    entorno = _entorno_aislado(tmp_path) | {VARIABLE: "1"}
    assert _pwsh_dice(_VARIABLE_QUE_LEE, entorno) == VARIABLE
    assert _pwsh_dice(_PUEDE_ENVIAR, entorno) == "False"
    assert _telemetria_en(tmp_path) == []


def test_las_pruebas_que_lanzan_pwsh_no_dejan_telemetria(tmp_path):
    """Un `pytest` aparte con un HOME vacío: no puede aparecer `telemetry.uuid`."""
    resultado = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/scripts/test_ci_scripts.py",
            "-k",
            "ci_ps1",
            "-o",
            "addopts=",
            "--noconftest",
            "-p",
            "no:cacheprovider",
            # Its own folder: the default one is shared by every run on the machine.
            "--basetemp",
            str(tmp_path / "pytest"),
            "-q",
        ],
        cwd=RAIZ,
        env=_entorno_aislado(tmp_path) | {"PYTHONPATH": str(RAIZ / "src")},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert _telemetria_en(tmp_path) == []
