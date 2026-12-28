"""Todo el CI corre en runners alojados por GitHub: ningún workflow pide un runner
propio y ninguno deja abierta una puerta al código ajeno."""

import re
import tomllib
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((RAIZ / ".github" / "workflows").glob("*.y*ml"))

# GitHub-hosted images only. The seven gates, and any workflow not named here, run on
# Windows. One exception, and it is not a gate: the install smoke test also installs
# on Linux, so its jobs may ask for `ubuntu-latest`.
RUNNERS = {"install-smoke.yml": {"windows-latest", "ubuntu-latest"}}
# Contextos que un tercero controla (nombre de rama, título de PR, entradas...).
CONTEXTOS_DEL_USUARIO = ("inputs.", "github.event.", "github.head_ref", "github.actor")


def _cargar(ruta: Path) -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


def _disparadores(flujo: dict):
    # PyYAML entiende la clave `on` como el booleano True.
    return flujo.get("on", flujo.get(True))


def test_hay_workflows():
    assert {p.name for p in WORKFLOWS} == {"install-smoke.yml", "tests.yml"}


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_todos_los_jobs_corren_en_runners_alojados_por_github(ruta):
    """A self-hosted runner executes whatever a workflow file sends it, a file
    changed in a pull request included: no workflow may ask for one."""
    for nombre, job in _cargar(ruta)["jobs"].items():
        assert job["runs-on"] in RUNNERS.get(ruta.name, {"windows-latest"}), nombre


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


def test_uv_is_pinned_uncached_and_checks_for_malware():
    flujo = _cargar(RAIZ / ".github" / "workflows" / "tests.yml")
    manifest = tomllib.loads(
        (RAIZ / "installer" / "third_party.toml").read_text(encoding="utf-8")
    )
    expected = {
        "UV_MALWARE_CHECK": "1",
        "UV_PREVIEW_FEATURES": "malware-check",
        "UV_PYTHON_PREFERENCE": "only-managed",
    }
    assert {name: flujo["env"].get(name) for name in expected} == expected
    steps = [
        step
        for job in flujo["jobs"].values()
        for step in job["steps"]
        if step.get("uses", "").startswith("astral-sh/setup-uv@")
    ]
    assert steps
    pin = manifest["tool"]["uv"]["version"]
    for step in steps:
        assert step.get("with") == {"version": pin, "enable-cache": False}
