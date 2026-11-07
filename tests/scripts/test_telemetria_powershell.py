"""PowerShell 7 no manda telemetría desde el CI ni desde el runner (P-074).

`pwsh` 7 envía telemetría y deja `telemetry.uuid` en su caché salvo que
`POWERSHELL_TELEMETRY_OPTOUT` valga 1, true o yes (Windows PowerShell 5.1 no la
tiene). La decisión cerrada es «telemetría ninguna a terceros»: la variable va en
los workflows, en el `.env` del runner y en todo `pwsh` que lance el repo.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((RAIZ / ".github" / "workflows").glob("*.yml"))
INSTALADOR = RAIZ / "scripts" / "instalar-runner.ps1"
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


def _funcion_del_instalador(nombre: str) -> str:
    texto = INSTALADOR.read_text(encoding="utf-8")
    coincide = re.search(rf"^function {nombre} \{{.*?^\}}", texto, re.S | re.M)
    assert coincide, f"falta la funcion {nombre} en instalar-runner.ps1"
    return coincide.group(0)


def _escribir_env_del_runner(carpeta: Path, previo: str | None) -> str:
    """Ejecuta `Set-EntornoDelRunner` de verdad sobre una carpeta de runner temporal
    y devuelve el `.env` resultante."""
    carpeta.mkdir()
    if previo is not None:
        (carpeta / ".env").write_bytes(previo.encode("utf-8"))
    script = carpeta.parent / (carpeta.name + ".ps1")
    script.write_text(
        "$ErrorActionPreference = 'stop'\n"
        + _funcion_del_instalador("Set-EntornoDelRunner")
        + "\nSet-EntornoDelRunner -Directorio $env:PRUEBA_DIRECTORIO\n",
        encoding="utf-8",
    )
    resultado = subprocess.run(
        [
            _pwsh(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ],
        env=os.environ | {VARIABLE: "1", "PRUEBA_DIRECTORIO": str(carpeta)},
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    crudo = (carpeta / ".env").read_bytes()
    assert not crudo.startswith(b"\xef\xbb\xbf"), "el lector del runner no quita un BOM"
    return crudo.decode("utf-8")


def test_el_instalador_crea_el_env_del_runner_con_la_variable(tmp_path):
    contenido = _escribir_env_del_runner(tmp_path / "runner", None)
    assert contenido.splitlines() == [f"{VARIABLE}=1"]


def test_el_instalador_conserva_las_demas_lineas_y_no_duplica_la_clave(tmp_path):
    previo = f"https_proxy=http://proxy:3128\n{VARIABLE}=0\nno_proxy=localhost\n"
    contenido = _escribir_env_del_runner(tmp_path / "runner", previo)
    assert contenido.splitlines() == [
        "https_proxy=http://proxy:3128",
        "no_proxy=localhost",
        f"{VARIABLE}=1",
    ]


def test_el_instalador_es_idempotente(tmp_path):
    una = _escribir_env_del_runner(tmp_path / "primera", None)
    otra = _escribir_env_del_runner(tmp_path / "segunda", una)
    assert otra == una


def test_el_instalador_escribe_el_env_antes_de_configurar_el_runner():
    texto = INSTALADOR.read_text(encoding="utf-8")
    llamada = texto.index("Set-EntornoDelRunner -Directorio $Directorio")
    assert llamada < texto.index("& .\\config.cmd @argumentos")


def test_la_documentacion_del_runner_explica_la_telemetria():
    doc = (RAIZ / "docs" / "guides" / "runner.md").read_text(encoding="utf-8")
    assert VARIABLE in doc
    assert ".env" in doc
    assert "telemetr" in doc.lower()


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
