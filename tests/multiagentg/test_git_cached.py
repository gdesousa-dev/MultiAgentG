"""module C3 — traerse un repositorio a la caché y refrescarlo, sin pisarse.

El corte viene del SDK de AgentServer (`openhands/sdk/git/cached_repo.py`, MIT) y
aquí se prueba en dos frentes:

1. **Funcional**, contra un repositorio local de verdad: clonar, volver a pedirlo
   y que reutilice lo que ya hay, refrescarlo al último commit, fijar un ref, y el
   lock (mientras uno lo tiene cogido, el otro no lo pisa). Todo con un origen
   local (`file://`), sin red.
2. **De corte**: que el módulo no importe el árbol vendido (si lo importa, no está
   copiado: está enlazado) y que cada unidad entró con decisión escrita.
"""

import ast
import importlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from filelock import FileLock

from multiagentg.infrastructure.git import get_git_commits, run_git_command
from multiagentg.infrastructure.git.cached_repo import (
    GitHelper,
    try_cached_clone_or_update,
)
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parents[2]
GIT_PACKAGE = REPO / "src" / "multiagentg" / "infrastructure" / "git"


def _git(cwd: Path, *args: str) -> str:
    return run_git_command(["git", *args], cwd=cwd)


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def origen(tmp_path: Path) -> Path:
    """El repositorio del que se tira: local, con un commit y rama `main`."""
    repo = tmp_path / "origen"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "origen@example.com")
    _git(repo, "config", "user.name", "Origen")
    (repo / "pieza.txt").write_text("entera\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "primero: la piedra")
    return repo


def _nuevo_commit(origen: Path) -> str:
    """Un commit más en el origen (lo que pasa mientras la caché duerme)."""
    (origen / "pieza.txt").write_text("entera\npicada\n", encoding="utf-8")
    _git(origen, "add", "-A")
    _git(origen, "commit", "-qm", "segundo: el corte")
    return _head(origen)


# --------------------------------------------------------------- lo funcional
def test_primer_clonado_trae_el_repositorio_a_la_cache(origen: Path, tmp_path: Path):
    cache = tmp_path / "cache" / "pieza"

    traido = try_cached_clone_or_update(origen.as_uri(), cache)

    assert traido == cache
    assert (cache / ".git").is_dir()
    assert (cache / "pieza.txt").read_text(encoding="utf-8") == "entera\n"
    assert _head(cache) == _head(origen)
    assert [c.subject for c in get_git_commits(cache).commits] == ["primero: la piedra"]


def test_segundo_clonado_reutiliza_la_cache(origen: Path, tmp_path: Path):
    """Sin `update`, lo que ya está en la caché se usa tal cual: no se vuelve a clonar.

    Se ve en las dos direcciones: el commit de dentro no se mueve (un clon nuevo
    traería el último) y lo que alguien escribió en la caché sigue ahí.
    """
    cache = tmp_path / "cache" / "pieza"
    try_cached_clone_or_update(origen.as_uri(), cache)
    (cache / "marca.txt").write_text("esto ya estaba\n", encoding="utf-8")
    nuevo = _nuevo_commit(origen)

    otra_vez = try_cached_clone_or_update(origen.as_uri(), cache, update=False)

    assert otra_vez == cache
    assert _head(cache) != nuevo, "ha vuelto a clonar: eso no es reutilizar la caché"
    assert (cache / "marca.txt").is_file(), "el segundo clonado pisó lo que había"


def test_refrescar_la_cache_trae_el_ultimo_commit(origen: Path, tmp_path: Path):
    cache = tmp_path / "cache" / "pieza"
    try_cached_clone_or_update(origen.as_uri(), cache)
    nuevo = _nuevo_commit(origen)

    try_cached_clone_or_update(origen.as_uri(), cache, update=True)

    assert _head(cache) == nuevo
    assert (cache / "pieza.txt").read_text(encoding="utf-8") == "entera\npicada\n"


def test_un_ref_concreto_queda_fijado(origen: Path, tmp_path: Path):
    """`ref` con un SHA: se clona entero y se queda en ese commit, no en la punta."""
    primero = _head(origen)
    _nuevo_commit(origen)
    cache = tmp_path / "cache" / "pieza"

    try_cached_clone_or_update(origen.as_uri(), cache, ref=primero)

    assert _head(cache) == primero
    assert _git(cache, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"


def test_el_lock_impide_pisar_una_cache_ocupada(origen: Path, tmp_path: Path):
    """Con la caché cogida por otro, esto no clona ni escribe: se retira (None).

    El lock es lo que evita que dos procesos clonen a la vez en la misma carpeta.
    Se prueba con el lock de verdad, cogido por esta misma prueba, y un tiempo de
    espera corto para no dormir el test.
    """
    cache = tmp_path / "cache" / "pieza"
    cache.parent.mkdir(parents=True, exist_ok=True)
    lock = cache.with_suffix(".lock")

    with FileLock(lock):
        resultado = try_cached_clone_or_update(origen.as_uri(), cache, lock_timeout=0.2)

    assert resultado is None
    assert not cache.exists(), "esperó sin derecho: escribió en la caché ocupada"

    # Y cuando el lock queda libre, entra sin problema.
    assert try_cached_clone_or_update(origen.as_uri(), cache) == cache
    assert (cache / ".git").is_dir()


def test_dos_procesos_a_la_vez_no_se_pisan(origen: Path, tmp_path: Path):
    """Tres procesos pidiendo la misma caché al mismo tiempo: los tres salen bien."""
    cache = tmp_path / "cache" / "pieza"
    guion = (
        "import sys; from pathlib import Path; "
        "from multiagentg.infrastructure.git.cached_repo import "
        "try_cached_clone_or_update as trae; "
        "destino = Path(sys.argv[1]); "
        "print('ok' if trae(Path(sys.argv[2]).as_uri(), destino) == destino else 'nada')"
    )
    entorno = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
    }
    procesos = [
        subprocess.Popen(
            [sys.executable, "-c", guion, str(cache), str(origen)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(REPO),
            env=entorno,
        )
        for _ in range(3)
    ]
    salidas = [proceso.communicate(timeout=120) for proceso in procesos]

    assert [proceso.returncode for proceso in procesos] == [0, 0, 0], salidas
    assert [salida[0].strip() for salida in salidas] == ["ok"] * 3
    assert _head(cache) == _head(origen)
    assert (cache / "pieza.txt").read_text(encoding="utf-8") == "entera\n"


def test_el_helper_de_git_se_puede_injectar(tmp_path: Path):
    """La costura para las pruebas: con un helper falso, ni se llama a `git`."""
    llamadas: list[tuple[str, int | None, str | None]] = []

    class HelperFalso(GitHelper):
        def clone(
            self,
            url: str,
            dest: Path,
            depth: int | None = 1,
            branch: str | None = None,
            timeout: int = 120,
        ) -> None:
            del timeout
            llamadas.append((url, depth, branch))
            dest.mkdir(parents=True)

    cache = tmp_path / "cache" / "pieza"
    try_cached_clone_or_update(
        "https://example.com/ajeno.git", cache, git_helper=HelperFalso()
    )

    assert llamadas == [("https://example.com/ajeno.git", 1, None)]
    assert not (cache / ".git").exists(), "con helper falso no se clona de verdad"


def test_la_fachada_del_paquete_lo_ofrece():
    """Lo que trae el module no vive escondido: el paquete lo ofrece en su puerta."""
    paquete = importlib.import_module("multiagentg.infrastructure.git")

    assert paquete.try_cached_clone_or_update is try_cached_clone_or_update
    assert paquete.GitHelper is GitHelper
    assert "try_cached_clone_or_update" in paquete.__all__


# ------------------------------------------------------------------- el corte
def test_no_imports_of_the_vendored_tree_left():
    """Si queda un `import openhands`, esto no es una copia: es un enlace."""
    offenders: list[str] = []
    for path in sorted(GIT_PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                offenders += [
                    f"{path.name}:{node.lineno} import {alias.name}"
                    for alias in node.names
                    if alias.name.split(".")[0] == "openhands"
                ]
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "openhands"
            ):
                offenders.append(f"{path.name}:{node.lineno} from {node.module}")

    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_la_dependencia_nueva_esta_declarada():
    """`filelock` es lo único que este module estrena, y tiene que estar dicho."""
    proyecto = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    declaradas = " ".join(proyecto["project"]["dependencies"])

    assert "filelock" in declaradas
    c3 = next(module for module in modules.modules if module.id == "C3")
    assert c3.deps_new == ("filelock",)

    # Y el módulo copiado la usa de verdad (el lock entre procesos es suyo).
    copiado = (GIT_PACKAGE / "cached_repo.py").read_text(encoding="utf-8")
    assert "from filelock import FileLock, Timeout" in copiado


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento: el disco tiene que coincidir con el plan."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C3", "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={
            **os.environ,
            "RUFF": ruff,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_line_came_from_a_reviewed_decision():
    """Ninguna línea entra sin decisión escrita: 13 unidades, cada una con la suya."""
    plan_path = REPO / "analisis" / "C3.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C3.json: ejecuta scripts/tool C3")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) >= 13
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads(
        (REPO / "analisis" / "C3.estado.json").read_text(encoding="utf-8")
    )
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    module = next(c for c in modules.modules if c.id == "C3")
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
