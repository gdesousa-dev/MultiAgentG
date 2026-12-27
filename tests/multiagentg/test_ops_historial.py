"""Undo total sobre el repo: congela y restaura de verdad."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure import ops_historial as ops

RAIZ = Path(__file__).resolve().parents[2]


def _repo(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    return tmp_path


def test_instantanea_y_deshacer_restauran(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("v1b\n", encoding="utf-8")
    ref = ops.instantanea(repo, "antes-del-cambio")
    (repo / "a.txt").write_text("v2-rota\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("basura\n", encoding="utf-8")
    assert ops.deshacer(repo, ref) == ref
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1b\n"
    assert not (repo / "nuevo.txt").exists()


def test_arbol_limpio_es_error_claro(tmp_path):
    with pytest.raises(ops.OpsError, match="nada que congelar"):
        ops.instantanea(_repo(tmp_path), "vacio")


def test_lista_solo_lo_nuestro(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("cambio\n", encoding="utf-8")
    ops.instantanea(repo, "uno")
    subprocess.run(
        ["git", "stash", "push", "-m", "ajeno"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    refs = [r for r, _m in ops.lista(repo)]
    assert len(refs) == 1


def test_ref_mala_es_error(tmp_path):
    with pytest.raises(ops.OpsError):
        ops.deshacer(_repo(tmp_path), "main")


def test_ref_inexistente_no_toca_el_arbol(tmp_path):
    """Una referencia con forma válida pero sin instantánea no destruye nada."""
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("trabajo sin commit\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("sin seguimiento\n", encoding="utf-8")
    with pytest.raises(ops.OpsError):
        ops.deshacer(repo, "stash@{99}")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "trabajo sin commit\n"
    assert (repo / "nuevo.txt").read_text(encoding="utf-8") == "sin seguimiento\n"


# --- La captura sin disturbio y su restauración (P-114) ----------------------


def test_captura_deja_el_arbol_intacto_y_guarda_la_instantanea(tmp_path):
    """La foto de antes de una escritura: el árbol sigue donde estaba."""
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("v1b\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("sin seguimiento\n", encoding="utf-8")
    sha = ops.captura(repo, "paso 1 antes")
    assert sha
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1b\n"
    assert (repo / "nuevo.txt").read_text(encoding="utf-8") == "sin seguimiento\n"
    # La entrada queda en la misma pila de siempre: es la misma historia.
    assert any("paso 1 antes" in mensaje for _ref, mensaje in ops.lista(repo))


def test_captura_en_arbol_limpio_no_guarda_nada(tmp_path):
    """Un árbol limpio no tiene nada que fotografiar: su estado es HEAD."""
    assert ops.captura(_repo(tmp_path), "vacio") == ""


def test_restaurar_deja_el_arbol_en_la_instantanea_sin_retirarla(tmp_path):
    """Restaurar es para poder rehacer: la instantánea se queda en la pila."""
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("v2\n", encoding="utf-8")
    sha = ops.captura(repo, "punto")
    (repo / "a.txt").write_text("v3-rota\n", encoding="utf-8")
    (repo / "basura.txt").write_text("después\n", encoding="utf-8")
    ops.restaurar(repo, sha)
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v2\n"
    assert not (repo / "basura.txt").exists()
    assert any(mensaje == "punto" for _ref, mensaje in ops.lista(repo))


def test_restaurar_vacio_vuelve_a_head_limpio(tmp_path):
    """Sin instantánea el estado es HEAD limpio, que es lo que significa ""."""
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("sucio\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("sin seguimiento\n", encoding="utf-8")
    ops.restaurar(repo, "")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"
    assert not (repo / "nuevo.txt").exists()
    assert ops.captura(repo, "x") == ""


SONDA_DE_LA_ENTRADA = """
import sys, threading
threading.Thread(target=sys.stdin.read, daemon=True).start()
from multiagentg.infrastructure import ops_historial
print("SHA " + ops_historial.captura(sys.argv[1]), flush=True)
import os
os._exit(0)
"""


def test_a_snapshot_does_not_touch_the_input_of_the_process(tmp_path):
    """A program that is spoken to over its standard input can take snapshots.

    `mag acp` reads its input all the time. On Windows a git that inherits that
    pipe waits for the read in progress, and the snapshot gave up after 15 s.
    """
    repo = _repo(tmp_path)
    (repo / "new.txt").write_text("new\n", encoding="utf-8")
    entorno = {**os.environ, "PYTHONPATH": str(RAIZ / "src")}
    with subprocess.Popen(
        [sys.executable, "-c", SONDA_DE_LA_ENTRADA, str(repo)],
        env=entorno,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    ) as proceso:
        assert proceso.stdout is not None
        linea = proceso.stdout.readline()
        proceso.kill()
    assert re.fullmatch(r"SHA [0-9a-f]{40}\n", linea)
