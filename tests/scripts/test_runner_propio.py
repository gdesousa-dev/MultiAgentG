"""El CI corre en el runner propio y no deja abierta una puerta al código ajeno."""

import re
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


@pytest.mark.parametrize("ruta", WORKFLOWS, ids=lambda p: p.name)
def test_todos_los_jobs_corren_en_el_runner_propio(ruta):
    for nombre, job in _cargar(ruta)["jobs"].items():
        etiquetas = job["runs-on"]
        assert isinstance(etiquetas, list), f"{nombre}: runs-on debe ser una lista"
        assert "self-hosted" in etiquetas and "mag-ci" in etiquetas, nombre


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


def test_script_del_runner_ofrece_efimero_y_avisa_si_hay_elevacion():
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "--ephemeral" in texto
    assert "Invoke-Expression" not in texto
    assert "consola elevada" in texto


def test_la_documentacion_del_runner_nombra_el_script_y_la_etiqueta():
    doc = (RAIZ / "docs" / "RUNNER.md").read_text(encoding="utf-8")
    assert "scripts\\instalar-runner.ps1" in doc
    assert "mag-ci" in doc
    assert "MAG_RUNNER_TOKEN" in doc
