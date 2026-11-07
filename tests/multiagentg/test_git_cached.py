"""Traerse un repositorio a la caché y refrescarlo, sin pisarse.

`try_cached_clone_or_update` (en `infrastructure/git/cached_repo.py`) se prueba
en dos frentes:

1. **Funcional**, contra un repositorio local de verdad: clonar, volver a pedirlo
   y que reutilice lo que ya hay, refrescarlo al último commit, fijar un ref, y el
   lock (mientras uno lo tiene cogido, el otro no lo pisa). Todo con un origen
   local (`file://`), sin red.
2. **Estructural**: que el módulo no importe el árbol vendido y que el paquete
   lo ofrezca en su puerta.
"""

import ast
import importlib
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from filelock import FileLock

from multiagentg.infrastructure.git import (
    cached_repo,
    get_git_commits,
    run_git_command,
)
from multiagentg.infrastructure.git.cached_repo import (
    GitHelper,
    try_cached_clone_or_update,
)
from tests.multiagentg.plazos import MARGEN_S, PLAZO_PROCESO_S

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
    _git(origen, "commit", "-qm", "segundo: cambio")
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
    """Tres procesos pidiendo la misma caché al mismo tiempo: los tres salen bien.

    El que espera pide el lock con el plazo de su propio proceso
    (`PLAZO_PROCESO_S`), no con el de por defecto del producto (30 s): en el runner
    cargado el clon que se hace bajo el lock pasó de esa holgura y los otros dos se
    retiraban («nada») con la caché libre. El plazo del proceso sigue siendo la red
    de seguridad: si el clon se colgase, `communicate` lo corta igual.

    La espera del padre es ese plazo más `MARGEN_S`: el hijo pide el lock durante
    `PLAZO_PROCESO_S` antes de clonar, así que el padre que esperase solo ese plazo
    cortaría por tiempo a un hijo que aún estaba dentro del suyo.
    """
    cache = tmp_path / "cache" / "pieza"
    guion = (
        "import sys; from pathlib import Path; "
        "from multiagentg.infrastructure.git.cached_repo import "
        "try_cached_clone_or_update as trae; "
        "destino = Path(sys.argv[1]); "
        f"print('ok' if trae(Path(sys.argv[2]).as_uri(), destino, "
        f"lock_timeout={PLAZO_PROCESO_S!r}) == destino else 'nada')"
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
            encoding="utf-8",
            errors="replace",
            cwd=str(REPO),
            env=entorno,
        )
        for _ in range(3)
    ]
    salidas = [
        proceso.communicate(timeout=PLAZO_PROCESO_S + MARGEN_S) for proceso in procesos
    ]

    assert [proceso.returncode for proceso in procesos] == [0, 0, 0], salidas
    assert [salida[0].strip() for salida in salidas] == ["ok"] * 3, salidas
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


def test_un_destino_con_forma_de_opcion_se_clona_como_dato(
    origen: Path, tmp_path: Path, monkeypatch
):
    """Un operando que empieza por `-` es un dato, no una opción de git.

    `git clone [<options>] [--] <repo> [<dir>]`: sin el separador, el destino se
    lee como opción (`error: unknown switch`) y el clon no ocurre; con él, git
    crea la carpeta que se le pidió. Se prueba contra un origen local de verdad,
    sin red, para que falle hoy por el motivo real y no por un mock.

    El destino va relativo a propósito: uno absoluto empieza por la unidad, así
    que nunca tiene forma de opción. Un destino relativo que empiece por `-`
    demuestra que git se lee cualquier operando (la URL incluida) como opción
    cuando falta el separador.
    """
    monkeypatch.chdir(tmp_path)
    destino = Path("-inyectado")

    # El plazo del clon es un `int` (producto), el de los procesos un float.
    GitHelper().clone(origen.as_uri(), destino, timeout=int(PLAZO_PROCESO_S))

    assert (tmp_path / "-inyectado" / ".git").is_dir()
    assert (tmp_path / "-inyectado" / "pieza.txt").read_text(encoding="utf-8") == (
        "entera\n"
    )
    assert _head(tmp_path / "-inyectado") == _head(origen)


def test_la_url_y_el_destino_van_tras_el_separador(tmp_path: Path, monkeypatch):
    """Los operandos del clon son datos de git: van después de `--`.

    Sin el separador, cualquier URL que empiece por `-` se la lee
    `parse-options` como opción del comando (y en el caso de `-upload-pack=<orden>`
    eso ejecuta una orden, no una URL). Se observa el argv exacto que sale hacia
    git: las opciones primero, el separador, y la URL y el destino como dos
    argumentos separados. `run_git_command` va falsificado, así que no se clona.
    """
    vistos: list[list[str]] = []

    def falso(args: list[str], **_: object) -> str:
        vistos.append(list(args))
        return ""

    monkeypatch.setattr(cached_repo, "run_git_command", falso)
    pedidos = [
        ("-upload-pack=orden", tmp_path / "cache" / "pieza", 1, "main"),
        ("../origen", tmp_path / "cache" / "otra", None, None),
    ]

    for url, destino, profundidad, rama in pedidos:
        GitHelper().clone(url, destino, depth=profundidad, branch=rama)

    assert len(vistos) == len(pedidos)
    for args, (url, destino, profundidad, rama) in zip(vistos, pedidos, strict=True):
        assert "--" in args, f"sin `--`, git se lee la URL como opción: {args}"
        operands = args[args.index("--") + 1 :]
        assert operands == [url, str(destino)], (
            "la URL y el destino son dos argumentos, y van como datos tras `--`: "
            f"{operands}"
        )
        if profundidad is not None:
            assert args[args.index("--depth") + 1] == str(profundidad)
        if rama is not None:
            assert args[args.index("--branch") + 1] == rama


def test_la_fachada_del_paquete_lo_ofrece():
    """Lo que trae el módulo no vive escondido: el paquete lo ofrece en su puerta."""
    paquete = importlib.import_module("multiagentg.infrastructure.git")

    assert paquete.try_cached_clone_or_update is try_cached_clone_or_update
    assert paquete.GitHelper is GitHelper
    assert "try_cached_clone_or_update" in paquete.__all__


# ---------------------------------------------------------------- estructura
def test_no_imports_of_the_vendored_tree_left():
    """Si queda un `import openhands`, el paquete depende del árbol vendido."""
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

    assert not offenders, "sigue enlazado al vendor: " + "; ".join(offenders)


def test_la_dependencia_nueva_esta_declarada():
    """`filelock` tiene que estar declarada: el lock entre procesos es suyo."""
    proyecto = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    declaradas = " ".join(proyecto["project"]["dependencies"])

    assert "filelock" in declaradas
    # Y el módulo la usa de verdad.
    modulo = (GIT_PACKAGE / "cached_repo.py").read_text(encoding="utf-8")
    assert "from filelock import FileLock, Timeout" in modulo
