"""Leer un repositorio de verdad: estado, diff, commits.

El paquete `infrastructure/git` se prueba en dos frentes:

1. **Funcional**: sobre un repositorio temporal de verdad, con los tres casos que
   importan (añadido, modificado, borrado), sin red y sin depender del repo de
   MultiAgentG.
2. **Estructural**: que el módulo no importe el árbol vendido y que los ficheros
   con código de terceros modificado declaren su licencia.
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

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
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

REPO = Path(__file__).resolve().parents[2]
GIT_PACKAGE = REPO / "src" / "multiagentg" / "infrastructure" / "git"


def _git(cwd: Path, *args: str) -> str:
    # Cada `git` de esta ficha es un hijo que tiene que acabar solo: el plazo es
    # la red de seguridad, no lo que se mide (regla 2 de `plazos.py`). El de
    # `run_git_command` por defecto (30 s, `infrastructure/git/utils.py`) es una
    # cota absoluta que el runner cargado agotó y el fallo salió en la fixture,
    # no en una aserción (P-102): en la carrera 42361219277 el `git commit` de
    # `taller` midió 0,16 s sin carga y pasó de los 30 s, mientras las otras nueve
    # copias de la misma fixture de esa misma carrera montaron sin problemas.
    return run_git_command(["git", *args], cwd=cwd, timeout=int(PLAZO_HOLGADO_S))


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
    _git(repo, "commit", "-qm", "segundo: cambio")

    return repo


# --------------------------------------------------------------- lo funcional
def test_three_cases_added_modified_deleted(taller: Path):
    changes = {str(c.path): c.status for c in get_git_changes(taller, ref="HEAD~1")}

    assert changes["nueva.txt"] is GitChangeStatus.ADDED
    assert changes["pieza.txt"] is GitChangeStatus.UPDATED
    assert changes["otra.txt"] is GitChangeStatus.DELETED
    assert "otra.txt" not in {str(c.path) for c in get_git_changes(taller, ref="HEAD")}


def test_changes_in_repo_without_ref_uses_the_remote_default(taller: Path):
    """Sin remoto, cae al propio HEAD: no inventa ni revienta."""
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


def test_the_output_of_git_comes_back_as_utf8(taller: Path):
    """`git` escribe UTF-8: el lector no puede usar la página de códigos local.

    Sin `encoding="utf-8"`, el `subprocess` de `_run_git_subprocess`
    decodificaba con la de la máquina (cp1252 en Windows): un autor con
    acentos volvía mojibake y un byte que cp1252 no tiene, como el de un
    emoji de variación, mataba el hilo lector con `UnicodeDecodeError`.
    """
    autor = "camión — prueba"
    _git(taller, "config", "user.name", autor)
    _git(taller, "commit", "--allow-empty", "-qm", "tercero: vacío")

    assert _git(taller, "log", "--format=%an", "-1") == autor


def test_commits_list_newest_first_with_pagination(taller: Path):
    page = get_git_commits(taller)
    assert [c.subject for c in page.commits] == [
        "segundo: cambio",
        "primero: la piedra",
    ]
    assert page.has_more is False

    short = get_git_commits(taller, limit=1)
    assert [c.subject for c in short.commits] == ["segundo: cambio"]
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
        ("https://github.com/org/repo.git", True),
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


def test_importing_the_package_does_not_touch_the_vendor():
    """Ni el propio `openhands`: el paquete no necesita el original en runtime."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.infrastructure.git; "
            "print(any(m == 'openhands' or m.startswith('openhands.') for m in sys.modules))",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        cwd=str(REPO),
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    assert probe.stdout.strip() == "False", "leer git ha cargado el árbol vendido"


def test_the_files_with_third_party_code_declare_their_license():
    """Todo módulo del paquete salvo `__init__.py` lleva el aviso de terceros."""
    con_aviso = [
        p for p in sorted(GIT_PACKAGE.rglob("*.py")) if p.name != "__init__.py"
    ]
    assert con_aviso, "no hay módulos que comprobar"
    for path in con_aviso:
        primeras = path.read_text(encoding="utf-8").splitlines()[:2]
        assert "All-Hands-AI" in primeras[0], f"{path.name}: sin titular"
        assert "Licencia MIT" in primeras[0], f"{path.name}: sin licencia"
        assert "Modificado" in primeras[1], f"{path.name}: no dice que se modificó"
        assert "THIRD_PARTY_NOTICES.md" in primeras[1], (
            f"{path.name}: no remite a los avisos de terceros"
        )
