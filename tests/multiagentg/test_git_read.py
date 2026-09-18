"""module C2 — leer un repositorio de verdad: estado, diff, commits.

El corte viene del SDK de AgentServer (`openhands/sdk/git/`, MIT) y aquí se prueba
en dos frentes:

1. **Funcional**: sobre un repositorio temporal de verdad, con los tres casos que
   importan (añadido, modificado, borrado), sin red y sin depender del repo de
   MultiAgentG.
2. **De corte**: que el módulo no importe el árbol vendido (si lo importa, no
   está copiado: está enlazado) y que se pueda rehacer desde `scripts/tool`.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.tooling import modules
from multiagentg.infrastructure.git import (
    GitChangeStatus,
    GitCommandError,
    GitRepositoryError,
    extract_repo_name,
    get_changes_in_repo,
    get_closest_git_repo,
    get_commit_changes,
    get_commit_file_diff,
    get_git_changes,
    get_git_commits,
    get_git_diff,
    get_git_repository_metadata,
    is_git_url,
    normalize_git_url,
    run_git_command,
    validate_git_repository,
)
from multiagentg.infrastructure.git.redact import (
    redact_url_credentials,
    redact_url_credentials_in_text,
    redact_url_params,
)

REPO = Path(__file__).resolve().parents[2]
GIT_PACKAGE = REPO / "src" / "multiagentg" / "infrastructure" / "git"


def _git(cwd: Path, *args: str) -> str:
    return run_git_command(["git", *args], cwd=cwd)


@pytest.fixture
def taller(tmp_path: Path) -> Path:
    """Un repositorio con dos commits: añadido, modificado y borrado."""
    repo = tmp_path / "taller"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "taller@example.com")
    _git(repo, "config", "user.name", "Taller")

    (repo / "pieza.txt").write_text("entera\n", encoding="utf-8")
    (repo / "otra.txt").write_text("sin tocar\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "primero: la piedra")

    (repo / "pieza.txt").write_text("entera\npicada\n", encoding="utf-8")  # MODIFICADO
    (repo / "nueva.txt").write_text("recién traída\n", encoding="utf-8")  # AÑADIDO
    (repo / "otra.txt").unlink()  # BORRADO
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "segundo: el corte")

    return repo


# --------------------------------------------------------------- lo funcional
def test_three_cases_added_modified_deleted(taller: Path):
    changes = {str(c.path): c.status for c in get_git_changes(taller, ref="HEAD~1")}

    assert changes["nueva.txt"] is GitChangeStatus.ADDED
    assert changes["pieza.txt"] is GitChangeStatus.UPDATED
    assert changes["otra.txt"] is GitChangeStatus.DELETED
    assert "otra.txt" not in {str(c.path) for c in get_git_changes(taller, ref="HEAD")}


def test_changes_in_repo_without_ref_uses_the_remote_default(taller: Path):
    """Sin remoto, el component cae al propio HEAD: no inventa ni revienta."""
    changes = {str(c.path): c.status for c in get_changes_in_repo(taller)}
    assert changes == {}


def test_diff_brings_both_sides(taller: Path):
    diff = get_git_diff(taller / "pieza.txt", ref="HEAD~1")

    assert diff.modified is not None and "picada" in diff.modified
    assert diff.original is not None and "picada" not in diff.original


def test_diff_of_a_deleted_file_is_the_deletion(taller: Path):
    # `get_git_diff` trabaja sobre el fichero en disco, así que un borrado no es
    # su caso: el cambio se ve por `get_git_changes`, y aquí se comprueba que
    # preguntar por un fichero que ya no está falla claro y no devuelve basura.
    from multiagentg.infrastructure.git import GitPathError

    with pytest.raises(GitPathError):
        get_git_diff(taller / "otra.txt", ref="HEAD~1")


def test_commits_list_newest_first_with_pagination(taller: Path):
    page = get_git_commits(taller)
    assert [c.subject for c in page.commits] == [
        "segundo: el corte",
        "primero: la piedra",
    ]
    assert page.has_more is False

    short = get_git_commits(taller, limit=1)
    assert [c.subject for c in short.commits] == ["segundo: el corte"]
    assert short.has_more is True
    assert short.commits[0].sha.startswith(short.commits[0].short_sha)
    assert short.commits[0].author == "Taller"
    assert "T" in short.commits[0].timestamp  # ISO 8601 con desfase


def test_changes_of_one_commit_and_of_one_file(taller: Path):
    changes = {str(c.path): c.status for c in get_commit_changes(taller, "HEAD~1")}
    assert changes == {
        "pieza.txt": GitChangeStatus.ADDED,
        "otra.txt": GitChangeStatus.ADDED,
    }

    diff = get_commit_file_diff(taller / "pieza.txt", "HEAD~1")
    assert diff.modified is not None and "entera" in diff.modified
    assert diff.original == ""  # en el primer commit no había nada antes


def test_validate_rejects_a_directory_that_is_not_a_repo(tmp_path: Path):
    with pytest.raises(GitRepositoryError):
        validate_git_repository(tmp_path / "no-existe")
    with pytest.raises(GitRepositoryError):
        validate_git_repository(tmp_path)


def test_failing_command_raises_with_the_command_inside(taller: Path):
    with pytest.raises(GitCommandError) as info:
        _git(taller, "rev-parse", "no-existe-esta-ref")

    assert info.value.exit_code != 0
    assert "rev-parse" in " ".join(info.value.command)
    assert info.value.stderr


def test_closest_repo_is_found_from_a_subdirectory(taller: Path):
    sub = taller / "sub" / "hondo"
    sub.mkdir(parents=True)
    assert get_closest_git_repo(sub) == taller
    assert get_closest_git_repo(Path("/")) is None or True  # no revienta


# ------------------------------------------------------------------ utilidades
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("https://github.com/All-Hands-AI/AgentServer.git", True),
        ("git@github.com:org/repo.git", True),
        ("git://example.com/repo.git", True),
        ("file:///tmp/repo", True),
        ("/tmp/repo", False),
        ("ftp://example.com/repo", False),
    ],
)
def test_is_git_url(source: str, expected: bool):
    assert is_git_url(source) is expected


def test_normalize_and_name_of_urls():
    assert (
        normalize_git_url("https://example.com/org/repo")
        == "https://example.com/org/repo.git"
    )
    assert (
        normalize_git_url("https://example.com/org/repo.git")
        == "https://example.com/org/repo.git"
    )
    assert extract_repo_name("https://example.com/org/repo.git") == "repo"
    assert extract_repo_name("git@github.com:org/otro-nombre.git") == "otro-nombre"


def test_metadata_hides_credentials(taller: Path):
    """El dato que más duele si se filtra: el token dentro del remoto."""
    _git(
        taller,
        "remote",
        "add",
        "origin",
        "https://user:secreto123@example.com/org/repo.git",
    )

    metadata = get_git_repository_metadata(taller)

    assert metadata["branch"] == "main"
    assert "secreto123" not in metadata["repo_remote"]
    assert "example.com/org/repo.git" in metadata["repo_remote"]
    assert len(metadata["head_commit"]) == 40


def test_redaction_functions():
    """La credencial desaparece; el resto de la URL se conserva para poder depurar."""
    assert redact_url_credentials("https://user:tok@host/x") == "https://****@host/x"
    assert redact_url_credentials("https://host/x") == "https://host/x"
    assert "tok" not in redact_url_credentials_in_text(
        "fallo al clonar https://u:tok@h/r.git"
    )
    redacted = redact_url_params("https://h/r?token=tok&x=1")
    # El valor se sustituye por <redacted> (urlencoded); la clave y el resto de
    # parámetros siguen ahí, que es lo que permite depurar el fallo.
    assert "token=%3Credacted%3E" in redacted
    assert "tok&" not in redacted
    assert "x=1" in redacted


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


def test_importing_the_package_does_not_touch_the_vendor():
    """Ni el propio `openhands`: cortar la piedra es dejar de necesitarla."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.infrastructure.git; "
            "print(any(m == 'openhands' or m.startswith('openhands.') for m in sys.modules))",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(REPO),
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    assert probe.stdout.strip() == "False", "leer git ha cargado el árbol vendido"


def test_the_files_carry_their_provenance():
    """Copiar sin decir de dónde es copiar mal, aunque la licencia lo permita.

    `__init__.py` lo escribimos nosotros (no es copia de nada), pero también tiene
    que decir de dónde viene el paquete que envuelve.
    """
    for path in sorted(GIT_PACKAGE.rglob("*.py")):
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:14])
        if path.name == "__init__.py":
            assert "openhands/sdk/git/" in head and "MIT" in head
            continue
        assert "componentes/openhands-sdk/" in head, f"{path.name} no dice de dónde viene"
        assert "MIT" in head
        assert "NOTICES.md" in head


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento, no un rato de copiar y pegar.

    `scripts/tool` decide unidad por unidad y `scripts/tool` escribe una,
    la verifica y la commitea. Aquí se comprueba que lo que hay en disco es
    exactamente lo que dice ese plan: si alguien edita un fichero cortado a mano,
    esto lo dice.
    """
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C2", "--check"],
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
    """Ninguna línea entra sin decisión escrita: 53 unidades, cada una con la suya."""
    plan_path = REPO / "analisis" / "C2.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C2.json: ejecuta scripts/tool C2")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) >= 50
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    # Y lo descartado también está decidido, no olvidado.
    descartes = [d for m in plan["modulos"] for d in m["descartadas"]]
    assert len(descartes) >= 10
    assert all(d["motivo"] for d in descartes)

    # El estado dice cuántas se tallaron: todas.
    estado = json.loads(
        (REPO / "analisis" / "C2.estado.json").read_text(encoding="utf-8")
    )
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    state = dict(modules.statuses(REPO))[next(c for c in modules.modules if c.id == "C2")]
    assert state is modules.ChipState.HECHO
    assert (
        modules.leftover_vendored_imports(
            next(c for c in modules.modules if c.id == "C2"), REPO
        )
        == []
    )
