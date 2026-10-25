"""La sincronización con git del servicio de automatizaciones sigue apagada.

`vendor/openhands/automation/git_sync/client.py` lanza `git` y está en `EXENTOS`
de `test_vendor_git.py` porque el producto no lo alcanza: solo lo llaman las
rutas `/v1/git-sync` (`git_sync/router.py`) y el bucle `git_sync_loop`
(`git_sync/loop.py`), y el producto no monta esas rutas, no arranca ese bucle y
deja vacío `git_sync_repo_url` aunque el entorno traiga uno. Si algo de eso
cambia, la exención deja de ser verdad y estos tests fallan.
"""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SRC = RAIZ / "src" / "multiagentg"
SERVICIO = SRC / "infrastructure" / "automatizaciones" / "servicio.py"

#: Lo que el producto monta, observado en un proceso con el servicio vendido.
SONDA = """
import json, sys
from pathlib import Path

from fastapi import FastAPI

import openhands.automation.config as c
from multiagentg.infrastructure.automatizaciones.config import ConfigAutomatizaciones
from multiagentg.infrastructure.automatizaciones.servicio import (
    ServicioAutomatizaciones,
    preparar_vendor,
    sembrar_configuracion,
)

rutas = []


class Aplicacion(FastAPI):
    # Se anota cada ruta de cada router incluido: FastAPI ya no las aplana en
    # `app.routes` al incluirlas.
    def include_router(self, router, *, prefix="", **opciones):
        for ruta in router.routes:
            rutas.append(prefix + getattr(ruta, "path", ""))
        super().include_router(router, prefix=prefix, **opciones)


preparar_vendor()
config = ConfigAutomatizaciones(carpeta=Path(sys.argv[1]), puerto=51234, token="t" * 32)
sembrar_configuracion(config)
ajustes = c.get_config().git_sync
app = Aplicacion()
ServicioAutomatizaciones(config, autenticar=lambda request: None).incluir_rutas(app)
rutas += [r.path for r in app.routes if hasattr(r, "path")]
print("RESULTADO " + json.dumps({
    "repo_url": ajustes.git_sync_repo_url,
    "activa": ajustes.enabled,
    "rutas": sorted(rutas),
}))
"""


@pytest.fixture(scope="module")
def montado(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("git_sync")
    entorno = dict(os.environ)
    previo = entorno.get("PYTHONPATH")
    ruta = [str(RAIZ / "src"), str(RAIZ / "vendor")] + ([previo] if previo else [])
    entorno["PYTHONPATH"] = os.pathsep.join(ruta)
    entorno["PYTHONUTF8"] = "1"
    # Un repositorio en el entorno del usuario no puede encender la sincronización.
    entorno["AUTOMATION_GIT_SYNC_REPO_URL"] = "https://example.invalid/repo.git"
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(carpeta)],
        cwd=carpeta,
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lineas = [
        linea
        for linea in resultado.stdout.splitlines()
        if linea.startswith("RESULTADO ")
    ]
    assert lineas, resultado.stdout[-3000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1].removeprefix("RESULTADO "))


def test_el_producto_deja_vacio_el_repositorio_aunque_el_entorno_traiga_uno(montado):
    assert montado["repo_url"] == ""
    assert montado["activa"] is False


def test_el_producto_no_monta_las_rutas_de_la_sincronizacion_con_git(montado):
    rutas = montado["rutas"]
    assert any(r.startswith("/api/automation/v1") for r in rutas), rutas
    assert not [r for r in rutas if "git-sync" in r or "git_sync" in r]


def test_el_producto_no_importa_el_bucle_ni_las_rutas_de_la_sincronizacion():
    """`git_sync_loop` y `git_sync_router` solo se alcanzan importándolos (o la
    aplicación vendida entera, `openhands.automation.app`, que los arranca)."""
    prohibidos = ("openhands.automation.git_sync", "openhands.automation.app")
    nombres = {"git_sync_loop", "git_sync_router", "run_sync_cycle"}
    encontrados = []
    for fichero in sorted(SRC.rglob("*.py")):
        arbol = ast.parse(fichero.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and nodo.module:
                modulo = nodo.module
                importados = {alias.name for alias in nodo.names}
            elif isinstance(nodo, ast.Import):
                modulo = ""
                importados = {alias.name for alias in nodo.names}
            else:
                continue
            todos = {modulo} | importados | {f"{modulo}.{n}" for n in importados}
            if any(
                m == p or m.startswith(p + ".") for m in todos for p in prohibidos
            ) or (importados & nombres):
                encontrados.append(f"{fichero.relative_to(RAIZ)}:{nodo.lineno}")
    assert not encontrados


def test_el_servicio_fija_vacio_el_repositorio_de_la_sincronizacion():
    """El valor literal que pasa `sembrar_configuracion`: vacío, no del entorno."""
    arbol = ast.parse(SERVICIO.read_text(encoding="utf-8"))
    valores = [
        palabra.value
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Call)
        for palabra in nodo.keywords
        if palabra.arg == "git_sync_repo_url"
    ]
    assert valores, "sembrar_configuracion ya no fija `git_sync_repo_url`"
    for valor in valores:
        assert isinstance(valor, ast.Constant)
        assert valor.value == ""
