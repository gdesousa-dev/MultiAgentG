"""El CI principal corre en runners alojados por GitHub; el runner propio queda
para el loop post-PR y el trabajo local, y ningún workflow deja abierta una
puerta al código ajeno."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((RAIZ / ".github" / "workflows").glob("*.yml"))
SCRIPT = RAIZ / "scripts" / "instalar-runner.ps1"

# Contextos que un tercero controla (nombre de rama, título de PR, entradas...).
CONTEXTOS_DEL_USUARIO = ("inputs.", "github.event.", "github.head_ref", "github.actor")


def _cargar(ruta: Path) -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


def _disparadores(flujo: dict):
    # PyYAML entiende la clave `on` como el booleano True.
    return flujo.get("on", flujo.get(True))


def test_hay_workflows():
    assert {p.name for p in WORKFLOWS} == {"loop-post-pr.yml", "tests.yml"}


def test_los_jobs_de_tests_corren_en_runners_alojados_por_github():
    flujo = _cargar(RAIZ / ".github" / "workflows" / "tests.yml")
    for nombre, job in flujo["jobs"].items():
        assert job["runs-on"] == "windows-latest", nombre
        assert "self-hosted" not in str(job["runs-on"]), nombre


def test_loop_post_pr_corre_en_el_runner_propio():
    flujo = _cargar(RAIZ / ".github" / "workflows" / "loop-post-pr.yml")
    for nombre, job in flujo["jobs"].items():
        etiquetas = job["runs-on"]
        assert etiquetas == ["self-hosted", "windows", "x64", "mag-ci"], nombre


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_ningun_script_interpola_entradas_del_usuario(ruta):
    """`${{ }}` dentro de `run:` se expande antes de que el shell lo lea."""
    for nombre, job in _cargar(ruta)["jobs"].items():
        for paso in job["steps"]:
            for expresion in re.findall(r"\$\{\{(.*?)\}\}", paso.get("run", "")):
                assert not any(c in expresion for c in CONTEXTOS_DEL_USUARIO), (
                    f"{nombre}: {expresion.strip()} llega al shell sin pasar por env"
                )


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_sin_permisos_por_defecto_ni_pull_request_target(ruta):
    flujo = _cargar(ruta)
    assert flujo["permissions"] == {}, "los permisos van por job, no por defecto"
    assert "pull_request_target" not in _disparadores(flujo)


def test_los_jobs_de_pull_request_excluyen_forks():
    flujo = _cargar(RAIZ / ".github" / "workflows" / "tests.yml")
    assert "pull_request" in _disparadores(flujo)
    for nombre, job in flujo["jobs"].items():
        assert "head.repo.full_name == github.repository" in job["if"], nombre


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_checkout_sin_credenciales_persistentes(ruta):
    for job in _cargar(ruta)["jobs"].values():
        for paso in job["steps"]:
            if paso.get("uses", "").startswith("actions/checkout@"):
                assert paso["with"]["persist-credentials"] is False


def test_script_del_runner_fija_version_y_verifica_el_hash_antes_de_extraer():
    texto = SCRIPT.read_text(encoding="utf-8")
    assert re.search(r'\$RunnerVersion = "\d+\.\d+\.\d+"', texto)
    assert re.search(r'\$RunnerSha256 = "[0-9a-f]{64}"', texto)
    assert "https://" in texto and "http://" not in texto
    assert texto.index("Get-FileHash") < texto.index("Expand-Archive")
    assert "No se instala" in texto, "un hash distinto debe abortar"


def test_script_del_runner_no_recibe_el_token_por_parametro():
    texto = SCRIPT.read_text(encoding="utf-8")
    parametros = texto[texto.index("param(") : texto.index("$ErrorActionPreference")]
    assert "Token" not in parametros, "el token quedaria en el historial de la consola"
    assert "$env:MAG_RUNNER_TOKEN" in texto
    assert "Remove-Item Env:\\MAG_RUNNER_TOKEN" in texto, "el token no debe sobrevivir"


def test_el_token_llega_a_config_por_el_entorno_y_no_por_la_linea_de_ordenes():
    """P-098: `--token` dejaba el token en la línea de órdenes de `config.cmd`,
    legible por otros procesos del mismo usuario. `config.cmd` lee
    ACTIONS_RUNNER_INPUT_TOKEN, en el alta y en la baja."""
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "--token" not in texto
    assert texto.count("$env:ACTIONS_RUNNER_INPUT_TOKEN = ") == 2
    assert texto.count("Remove-Item Env:\\ACTIONS_RUNNER_INPUT_TOKEN") == 2


def test_la_tarea_pone_sh_en_el_path_y_corre_sin_elevar():
    """P-098: la tarea lanzaba `run.cmd` sin `Git\\bin` en el PATH (sin `sh` se
    saltan tests), con 3 reintentos y sin principal explícito."""
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "Git\\bin" in texto
    assert "-WindowStyle Minimized" in texto
    assert "-RunLevel Limited" in texto
    assert "-RestartCount 999" in texto
    assert "New-ScheduledTaskPrincipal" in texto


def test_la_tarea_pone_pwsh_en_el_path_delante_de_powershell():
    """P-104: la terminal del vendor prueba pwsh.exe, pwsh, powershell.exe y
    powershell con 5 s cada uno, y powershell.exe tarda mas que eso con la
    maquina cargada (5,89 s medido el 2026-10-28). Sin pwsh en el PATH los
    cuatro candidatos se agotan y la conversacion falla con "PowerShell is not
    available on this system". La tarea antepone la carpeta de WindowsApps del
    usuario, que es donde esta el alias de pwsh."""
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "Microsoft\\WindowsApps" in texto
    assert "$GitBin;$pwsh;" in texto


def test_repetir_el_alta_con_el_runner_ya_registrado_no_vuelve_a_configurarlo():
    """P-098: `config.cmd` se niega a configurar un runner ya configurado
    («run 'config.cmd remove' first», código 1; medido el 2026-10-05) y `--replace`
    no lo evita, así que repetir el script fallaba antes de llegar a la tarea. Con
    el runner registrado (`.runner`) se conserva y solo se vuelve a registrar la
    tarea."""
    texto = SCRIPT.read_text(encoding="utf-8")
    guarda = texto.find('Join-Path $Directorio ".runner"')
    configurar = texto.find("& .\\config.cmd @argumentos")
    tarea = texto.find("Register-ScheduledTask")
    assert guarda != -1, "el alta no mira si el runner ya está registrado"
    assert guarda < configurar < tarea
    assert "ya está registrado" in texto


def test_la_tarea_no_depende_de_la_bateria():
    """P-098: la prueba real del 2026-10-05 en el portátil del dueño mostró que
    la tarea salía con `DisallowStartIfOnBatteries` y `StopIfGoingOnBatteries` en
    true (el valor por defecto de `New-ScheduledTaskSettingsSet`): el runner no
    arrancaba en batería y se paraba a mitad de un job al desenchufar. El
    montaje manual los tenía en false."""
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "-AllowStartIfOnBatteries" in texto
    assert "-DontStopIfGoingOnBatteries" in texto


def _funcion(nombre: str) -> str:
    coincide = re.search(
        rf"^function {nombre} \{{.*?^\}}",
        SCRIPT.read_text(encoding="utf-8"),
        re.S | re.M,
    )
    assert coincide, f"falta la funcion {nombre} en instalar-runner.ps1"
    return coincide.group(0)


def _zip_del_runner(tmp_path: Path, contenido: bytes) -> subprocess.CompletedProcess:
    """Ejecuta `Get-ZipDelRunner` de verdad con un ZIP local y el hash fijado."""
    zip_local = tmp_path / "runner.zip"
    zip_local.write_bytes(contenido)
    texto = SCRIPT.read_text(encoding="utf-8")
    fijado = re.search(r'\$RunnerSha256 = "([0-9a-f]{64})"', texto)
    assert fijado, "falta el sha256 fijado en instalar-runner.ps1"
    sha = fijado.group(1)
    script = tmp_path / "prueba.ps1"
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        + f'$RunnerSha256 = "{sha}"\n'
        + _funcion("Get-ZipDelRunner")
        + "\nGet-ZipDelRunner -Zip $env:PRUEBA_ZIP\n",
        encoding="utf-8",
    )
    pwsh = shutil.which("pwsh")
    assert pwsh, "el entorno debe traer PowerShell 7 (pwsh)"
    return subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-File", str(script)],
        env=os.environ
        | {"PRUEBA_ZIP": str(zip_local), "POWERSHELL_TELEMETRY_OPTOUT": "1"},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
        check=False,
    )


def test_un_zip_local_con_otro_hash_no_se_instala(tmp_path):
    """P-098: `-Zip` acepta un ZIP ya descargado, pero pasa por el mismo sha256."""
    resultado = _zip_del_runner(tmp_path, b"no es el runner")
    assert resultado.returncode != 0
    assert "No se instala" in resultado.stdout + resultado.stderr


def test_script_del_runner_ofrece_efimero_y_avisa_si_hay_elevacion():
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "--ephemeral" in texto
    assert "Invoke-Expression" not in texto
    assert "consola elevada" in texto


def test_la_documentacion_del_runner_nombra_el_script_y_la_etiqueta():
    doc = (RAIZ / "docs" / "guides" / "runner.md").read_text(encoding="utf-8")
    assert "scripts\\instalar-runner.ps1" in doc
    assert "mag-ci" in doc
    assert "MAG_RUNNER_TOKEN" in doc


def test_el_adr_pone_las_condiciones_previas_a_publicar_el_repo():
    """A `pull_request` run takes the workflow file from the PR itself, so the
    fork guard of `tests.yml` does not protect the self-hosted runner: a fork
    can delete it and ask for the runner's labels. The ADR has to say what is
    done before the repository goes public."""
    adr = RAIZ / "docs" / "adr" / "0014-self-hosted-github-actions-runner.md"
    texto = " ".join(adr.read_text(encoding="utf-8").split())
    assert "no fork code reaches either runner" not in texto
    assert "Before the repository goes public" in texto
    assert "the self-hosted runner is unregistered" in texto
    assert "Require approval for all external contributors" in texto
