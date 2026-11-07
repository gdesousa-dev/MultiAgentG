"""El workflow loop-post-pr pasa `--base`/`--head` al comando (P-061).

Sin refs, `mag loop-post-pr` mira solo lo no commiteado, y un checkout de CI está
limpio: la ronda veía 0 ficheros y ninguna esquina por gatillo se activaba. Aquí
se lee el workflow y se ejecuta de verdad el script de su paso con PowerShell,
contra un repo temporal y el CLI real.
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
WORKFLOW = RAIZ / ".github" / "workflows" / "loop-post-pr.yml"

# Una entrada del workflow llega al paso solo como `${{ inputs.<nombre> }}` en `env:`.
ENTRADA = re.compile(r"^\$\{\{\s*inputs\.(\w+)\s*\}\}$")

# `uv` de la prueba: comprueba que el paso lo invoca como `uv run --locked mag ...`
# y delega en el CLI real del repo. La verificación de foto base se acota a un
# comando trivial para que la ronda termine en verde en un repo temporal.
UV_DE_PRUEBA = r"""
function uv {
    $esperado = @("run", "--locked", "mag")
    for ($i = 0; $i -lt $esperado.Count; $i++) {
        if ($args[$i] -ne $esperado[$i]) { throw "uv no recibio 'run --locked mag': $args" }
    }
    $resto = $args[$esperado.Count..($args.Count - 1)]
    & $env:PRUEBA_PYTHON -m multiagentg.presentation.cli @resto --comando-foto "python -c print(1)"
}
"""

# Lo que el runner de GitHub antepone y pospone al script de un paso `pwsh`.
ANTES = "$ErrorActionPreference = 'stop'\n"
DESPUES = (
    "\nif ((Test-Path -LiteralPath variable:\\LASTEXITCODE)) { exit $LASTEXITCODE }\n"
)


def _entrada_de(expresion: str) -> str:
    coincide = ENTRADA.match(expresion)
    assert coincide, f"{expresion!r} no es una entrada pura del workflow"
    return coincide.group(1)


def _flujo() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _entradas_declaradas() -> dict:
    # PyYAML entiende la clave `on` como el booleano True.
    disparadores = _flujo().get("on", _flujo().get(True))
    return disparadores["workflow_dispatch"]["inputs"]


def _paso_de_la_ronda() -> dict:
    pasos = [
        p
        for p in _flujo()["jobs"]["ronda"]["steps"]
        if "loop-post-pr" in p.get("run", "")
    ]
    assert len(pasos) == 1, "debe haber un solo paso que invoque loop-post-pr"
    return pasos[0]


def test_base_es_obligatoria_y_head_opcional():
    entradas = _entradas_declaradas()
    assert entradas["base"]["required"] is True
    assert entradas["base"]["type"] == "string"
    assert entradas["head"]["required"] is False
    assert entradas["head"]["type"] == "string"
    assert entradas["head"]["default"] == ""


def test_las_refs_llegan_al_paso_por_entorno_y_no_por_interpolacion():
    paso = _paso_de_la_ronda()
    asignadas = {nombre: _entrada_de(valor) for nombre, valor in paso["env"].items()}
    assert asignadas == {"PR": "pr", "BASE": "base", "HEAD": "head", "EXTRA": "extra"}
    assert "${{" not in paso["run"], "una expresion dentro de `run:` llega al shell"
    assert "--base" in paso["run"] and "--head" in paso["run"]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo_de_dos_commits(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "docs").mkdir()
    (repo / "docs" / "n.md").write_text("hola\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "cambio")
    return repo


def _ejecutar_el_paso(repo: Path, entradas: dict[str, str]):
    """Corre el `run:` del paso como lo haría el runner, con `entradas` del dispatch."""
    pwsh = shutil.which("pwsh") or shutil.which("powershell")
    assert pwsh, "el entorno debe traer PowerShell (pwsh) para ejecutar los pasos"
    paso = _paso_de_la_ronda()
    declaradas = _entradas_declaradas()
    entorno = dict(os.environ)
    entorno["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
    entorno["PRUEBA_PYTHON"] = sys.executable
    entorno["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(RAIZ / "src"), entorno.get("PYTHONPATH", "")])
    )
    for nombre, expresion in paso["env"].items():
        entrada = _entrada_de(expresion)
        entorno[nombre] = entradas.get(entrada, declaradas[entrada].get("default", ""))
    script = repo.parent / "paso.ps1"
    script.write_text(UV_DE_PRUEBA + ANTES + paso["run"] + DESPUES, encoding="utf-8")
    return subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ],
        cwd=repo,
        env=entorno,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=180,
    )


@pytest.mark.parametrize(
    "entradas",
    [
        {"pr": "17", "base": "HEAD~1"},
        {"pr": "17", "base": "HEAD~1", "head": "HEAD"},
    ],
    ids=["solo-base", "base-y-head"],
)
def test_con_refs_la_ronda_ve_los_ficheros_del_pr(repo_de_dos_commits, entradas):
    salida = _ejecutar_el_paso(repo_de_dos_commits, entradas)
    texto = salida.stdout + salida.stderr
    assert salida.returncode == 0, texto
    assert "alcance: 2 ficheros (HEAD~1...HEAD)" in salida.stdout, texto
    assert "cambios sin commitear" not in salida.stdout, texto
    assert "5-config-deps" in salida.stdout, "pyproject.toml debe activar su esquina"


def test_head_explicito_se_respeta(repo_de_dos_commits):
    salida = _ejecutar_el_paso(
        repo_de_dos_commits, {"pr": "17", "base": "HEAD~1", "head": "HEAD~1"}
    )
    assert salida.returncode == 0, salida.stdout + salida.stderr
    assert "alcance: 0 ficheros (HEAD~1...HEAD~1)" in salida.stdout


def test_sin_base_el_paso_falla_antes_de_lanzar_la_ronda(repo_de_dos_commits):
    salida = _ejecutar_el_paso(repo_de_dos_commits, {"pr": "17"})
    texto = salida.stdout + salida.stderr
    assert salida.returncode != 0, texto
    assert "base" in texto
    assert "alcance:" not in salida.stdout, "no debe correr una ronda con alcance vacio"


def test_un_pr_no_numerico_sigue_rechazado(repo_de_dos_commits):
    salida = _ejecutar_el_paso(repo_de_dos_commits, {"pr": "17; x", "base": "HEAD~1"})
    assert salida.returncode != 0, salida.stdout + salida.stderr
    assert "alcance:" not in salida.stdout


@pytest.mark.parametrize(
    "hostil", ["HEAD~1; echo inyectado", "$(echo inyectado)", "`echo inyectado`", "-x"]
)
def test_una_ref_hostil_llega_como_un_solo_argumento(repo_de_dos_commits, hostil):
    salida = _ejecutar_el_paso(repo_de_dos_commits, {"pr": "17", "base": hostil})
    texto = salida.stdout + salida.stderr
    assert salida.returncode != 0, texto
    assert "no existe" in salida.stdout, texto
    assert "inyectado" not in salida.stdout.splitlines(), "el shell ejecuto la ref"


def test_la_documentacion_del_runner_explica_las_refs():
    doc = (RAIZ / "docs" / "guides" / "runner.md").read_text(encoding="utf-8")
    assert "-f base=" in doc, "falta como lanzar la ronda con sus refs"
    assert "origin/main" in doc, "con fetch-depth 0 las ramas son origin/<rama>"


@pytest.mark.parametrize("extra", ["--no-toques-migraciones", "-x prioriza auth"])
def test_un_extra_que_empieza_por_guion_llega_como_texto(repo_de_dos_commits, extra):
    """P-076: `--extra` y su valor van en un solo argumento, como las refs."""
    salida = _ejecutar_el_paso(
        repo_de_dos_commits, {"pr": "17", "base": "HEAD~1", "extra": extra}
    )
    texto = salida.stdout + salida.stderr
    assert salida.returncode == 0, texto
    assert "expected one argument" not in texto
    assert "alcance: 2 ficheros (HEAD~1...HEAD)" in salida.stdout, texto
