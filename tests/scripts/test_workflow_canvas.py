"""El canvas vendido es una puerta más de la CI (P-046): job `canvas` en `tests.yml`."""

import ast
import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
TESTS_YML = RAIZ / ".github" / "workflows" / "tests.yml"
INSTALADOR = RAIZ / "scripts" / "install-mag.ps1"
NODE = "24.14.1"


def _job() -> dict:
    flujo = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))
    assert "canvas" in flujo["jobs"], "tests.yml no tiene el job canvas"
    return flujo["jobs"]["canvas"]


def _ordenes(job: dict) -> list[str]:
    return [p["run"].strip() for p in job["steps"] if "run" in p]


def test_el_job_corre_en_runner_alojado_y_excluye_forks():
    job = _job()
    assert job["runs-on"] == "windows-latest"
    assert "head.repo.full_name == github.repository" in job["if"]
    assert job["permissions"] == {"contents": "read"}
    assert job["timeout-minutes"] <= 30


def test_el_checkout_va_fijado_por_sha_y_sin_credenciales():
    pasos = [
        p for p in _job()["steps"] if p.get("uses", "").startswith("actions/checkout@")
    ]
    assert len(pasos) == 1
    assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", pasos[0]["uses"])
    assert pasos[0]["with"]["persist-credentials"] is False


def test_node_va_fijado_a_la_version_del_instalador_y_la_accion_por_sha():
    pasos = [
        p
        for p in _job()["steps"]
        if p.get("uses", "").startswith("actions/setup-node@")
    ]
    assert len(pasos) == 1
    assert re.fullmatch(r"actions/setup-node@[0-9a-f]{40}", pasos[0]["uses"])
    assert str(pasos[0]["with"]["node-version"]) == NODE
    assert f'$MinNodeVersion = "{NODE}"' in INSTALADOR.read_text(encoding="utf-8")


def test_los_pasos_son_npm_ci_typecheck_vitest_eslint_y_prettier_en_el_canvas():
    """The canvas gate runs the lint and the format too (P-087): a PR with the
    canvas failing them cannot merge."""
    job = _job()
    assert job["defaults"]["run"]["working-directory"] == "vendor/agent-canvas"
    assert _ordenes(job) == [
        "npm ci",
        "npm run typecheck",
        "npx vitest run",
        "npx eslint src",
        "npx prettier --check src",
    ]


def test_el_job_no_manda_telemetria_a_terceros():
    entorno = _job()["env"]
    for clave in ("NEXT_TELEMETRY_DISABLED", "DO_NOT_TRACK", "VITE_DO_NOT_TRACK"):
        assert str(entorno[clave]) == "1", clave
    for clave in ("npm_config_fund", "npm_config_audit", "npm_config_update_notifier"):
        assert str(entorno[clave]).lower() == "false", clave


def test_la_proteccion_de_la_rama_lista_el_job_en_la_cabecera():
    cabecera = TESTS_YML.read_text(encoding="utf-8").split("name: CI")[0]
    assert "canvas" in cabecera


def test_el_grupo_de_concurrencia_no_pierde_ninguna_ci_de_main():
    """Hosted runners run in parallel (there is no single machine to serialize,
    so the whole-workflow group of P-102 no longer applies): off main the group
    is per ref and a push cancels the same ref's in-flight run. On main the group
    is per commit: by default a group holds one pending run and a newer one
    replaces it whatever `cancel-in-progress` says, so a group shared by the
    merges would lose the post-merge CI of an earlier one. No job declares a
    group of its own, which would bring that loss back."""
    flujo = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))
    assert flujo["concurrency"] == {
        "group": "${{ github.workflow }}-"
        "${{ github.ref == 'refs/heads/main' && github.sha || github.ref }}",
        "cancel-in-progress": "${{ github.ref != 'refs/heads/main' }}",
    }
    for nombre, job in flujo["jobs"].items():
        assert "concurrency" not in job, nombre


def _doc(nombre: str) -> str:
    return (RAIZ / nombre).read_text(encoding="utf-8")


def test_agents_habla_de_siete_puertas_y_nombra_la_del_canvas():
    texto = _doc("CLAUDE.md")
    assert "five gates" not in texto and "six gates" not in texto
    assert texto.count("seven gates") >= 4
    assert "`canvas`" in texto
    assert "Node 24.14.1" in texto


def test_las_docs_de_entorno_y_runner_cuentan_la_puerta_del_canvas():
    assert "## The seven gates" in _doc("docs/guides/environment-and-tests.md")
    assert "five gates" not in _doc("docs/guides/environment-and-tests.md")
    runner = _doc("docs/guides/runner.md")
    assert "`canvas`" in runner
    assert "24.14.1" in runner


def test_pytest_prepara_el_paquete_del_canvas_antes_de_correr():
    flujo = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))
    pasos = flujo["jobs"]["quality"]["steps"]
    nombres = [paso.get("name") for paso in pasos]
    inicio = nombres.index("Install Python")

    assert nombres[inicio : inicio + 5] == [
        "Install Python",
        "Install Node",
        "Install Canvas dependencies",
        "Put Git's sh on PATH",
        "Run",
    ]
    node, dependencias = pasos[inicio + 1 : inicio + 3]
    assert node == {
        "name": "Install Node",
        "if": "matrix.id == 'pytest'",
        "uses": "actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020",
        "with": {"node-version": NODE},
    }
    assert dependencias == {
        "name": "Install Canvas dependencies",
        "if": "matrix.id == 'pytest'",
        "working-directory": "vendor/agent-canvas",
        "run": "npm ci",
    }
    sh = pasos[nombres.index("Put Git's sh on PATH")]
    assert sh["if"] == "matrix.id == 'pytest'"
    assert sh["shell"] == "pwsh"
    assert "GITHUB_PATH" in sh["run"]
    assert 'Join-Path $env:ProgramFiles "Git\\bin"' in sh["run"]


def test_ningun_job_vuelve_a_tomar_el_slot_de_la_maquina():
    """The single-slot lock belonged to the self-hosted machine: with every job
    on hosted runners no ci-slot step may come back."""
    flujo = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))
    for nombre, job in flujo["jobs"].items():
        for paso in job["steps"]:
            texto = f"{paso.get('name', '')} {paso.get('run', '')}"
            assert "ci-slot" not in texto, nombre


def _descartes(arbol: ast.AST) -> list[tuple[int, str]]:
    return [
        (nodo.lineno, nodo.attr)
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Attribute) and nodo.attr in {"skip", "skipif", "xfail"}
    ]


def test_las_pruebas_afectadas_no_descartan_ni_esperan_fallos():
    for nombre in (
        "test_headless_run.py",
        "test_vendor_conversacion.py",
        "test_vendor_sesion_restaurada.py",
        "test_vendor_canvas_skills.py",
    ):
        ruta = RAIZ / "tests" / "multiagentg" / nombre
        arbol = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
        assert _descartes(arbol) == [], f"{nombre}: {_descartes(arbol)}"


def test_publica_los_totales_de_pytest_tanto_si_pasa_como_si_falla():
    flujo = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))
    pasos = flujo["jobs"]["quality"]["steps"]
    publicaciones = [
        paso for paso in pasos if paso.get("name") == "Publish pytest failures"
    ]

    assert len(publicaciones) == 1
    assert publicaciones[0]["if"] == "always() && matrix.id == 'pytest'"
    assert publicaciones[0]["run"] == (
        "uv run --locked python scripts/pytest_annotations.py test-results/pytest.xml"
    )
    nombres = [paso.get("name") for paso in pasos]
    assert nombres.index("Run") < nombres.index("Publish pytest failures")


@pytest.mark.parametrize("atributo", ["skip", "skipif", "xfail"])
def test_el_guardia_ast_detecta_cada_forma_de_descarte(atributo):
    arbol = ast.fix_missing_locations(
        ast.Expression(
            body=ast.Attribute(
                value=ast.Name(id="pytest", ctx=ast.Load()),
                attr=atributo,
                ctx=ast.Load(),
            )
        )
    )

    assert _descartes(arbol) == [(1, atributo)]
