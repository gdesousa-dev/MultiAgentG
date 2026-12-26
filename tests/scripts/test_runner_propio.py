"""Todo el CI corre en runners alojados por GitHub: ningún workflow pide un runner
propio y ninguno deja abierta una puerta al código ajeno."""

import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((RAIZ / ".github" / "workflows").glob("*.y*ml"))

# Contextos que un tercero controla (nombre de rama, título de PR, entradas...).
CONTEXTOS_DEL_USUARIO = ("inputs.", "github.event.", "github.head_ref", "github.actor")


def _cargar(ruta: Path) -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


def _disparadores(flujo: dict):
    # PyYAML entiende la clave `on` como el booleano True.
    return flujo.get("on", flujo.get(True))


def test_hay_workflows():
    assert {p.name for p in WORKFLOWS} == {"tests.yml"}


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_todos_los_jobs_corren_en_runners_alojados_por_github(ruta):
    """A self-hosted runner executes whatever a workflow file sends it, a file
    changed in a pull request included: no workflow may ask for one."""
    for nombre, job in _cargar(ruta)["jobs"].items():
        assert job["runs-on"] == "windows-latest", nombre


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


def test_el_adr_pone_las_condiciones_previas_a_publicar_el_repo():
    """A `pull_request` run takes the workflow file from the PR itself, so the
    fork guard of `tests.yml` does not protect a self-hosted runner: a fork
    can delete it and ask for the runner's labels. The ADR has to say what is
    done before the repository goes public."""
    adr = RAIZ / "docs" / "adr" / "0014-self-hosted-github-actions-runner.md"
    texto = " ".join(adr.read_text(encoding="utf-8").split())
    assert "no fork code reaches either runner" not in texto
    assert "Before the repository goes public" in texto
    assert "the self-hosted runner is unregistered" in texto
    assert "Require approval for all external contributors" in texto
