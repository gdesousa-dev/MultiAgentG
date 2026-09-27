"""module C5: reemplazo difuso de bloques SEARCH/REPLACE.

El modelo escribe el bloque que cree que hay y el que quiere que haya, y casi
nunca copia exacto: recorta la indentación, se le cuela una línea en blanco al
principio o elide con `...` lo que no cambia. El motor de aider lo aplica
igual; si nada cuadra devuelve None, nunca un fichero a medias.

Lo que se prueba aquí es el comportamiento, no el componente: cada caso dice qué
tolera la puerta y qué devuelve cuando no tolera. Al final, como en cada module,
los tests del corte: sin vendor, con procedencia, repetible, decidido línea a
línea y visto por el registro.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.patching import apply_search_replace
from multiagentg.application.patching.replace import (
    DEFAULT_FENCE,
    find_original_update_blocks,
    find_similar_lines,
    replace_most_similar_chunk,
    strip_quoted_wrapping,
)
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parent.parent.parent
PATCH_PACKAGE = REPO / "src" / "multiagentg" / "application" / "patching"
REPLACE_MODULE = PATCH_PACKAGE / "replace.py"


# ------------------------------------------------------------------ la puerta
def test_reemplazo_exacto_aplica():
    """El caso fácil: lo que está tal cual se reemplaza tal cual."""
    out = apply_search_replace("uno\ndos\ntres\n", "dos\n", "DOS\n")
    assert out == "uno\nDOS\ntres\n"


def test_tolera_la_indentacion_que_el_modelo_recorto():
    """El modelo quita la indentación común; el motor la repone al escribir."""
    whole = "def f():\n    x = 1\n    return x\n"
    out = apply_search_replace(whole, "x = 1\nreturn x\n", "x = 2\nreturn x\n")
    assert out == "def f():\n    x = 2\n    return x\n"


def test_tolera_la_linea_en_blanco_que_se_colo():
    """La primera línea en blanco del SEARCH sobra: se quita y se reintenta."""
    out = apply_search_replace("uno\ndos\n", "\nuno\ndos\n", "UNO\nDOS\n")
    assert out == "UNO\nDOS\n"


def test_los_puntos_suspensivos_eliden_lo_que_no_cambia():
    """`...` en los dos bloques elide el medio: solo se tocan los extremos."""
    whole = "a\nb1\nb2\nb3\nc\n"
    out = apply_search_replace(whole, "a\n...\nc\n", "a\n...\nB\nc\n")
    assert out == "a\nb1\nb2\nb3\nB\nc\n"


def test_puntos_sin_pareja_o_ambiguos_no_aplican():
    """`...` solo en un bloque, o un trozo que sale dos veces: None, no roto."""
    whole = "a\nb1\nb2\nb3\nc\n"
    assert apply_search_replace(whole, "a\n...\nc\n", "a\nB\nc\n") is None
    assert apply_search_replace("x\ny\nx\ny\n", "x\n...\n", "X\n...\n") is None


def test_lo_que_no_se_encuentra_no_se_escribe():
    """Criterio de aceptación: si no cuadra, None y el original intacto."""
    content = "uno\ndos\n"
    assert apply_search_replace(content, "tres\n", "TRES\n") is None
    assert content == "uno\ndos\n"


def test_search_vacio_pega_al_final():
    """SEARCH vacío es crear o ampliar: el REPLACE se pega al final."""
    assert apply_search_replace("uno\n", "", "dos\n") == "uno\ndos\n"
    assert apply_search_replace("uno\n", "   \n", "dos\n") == "uno\ndos\n"


def test_quita_el_envuelto_con_comillas_y_nombre():
    """El modelo envuelve el bloque en valla y nombre: la puerta lo pela."""
    out = strip_quoted_wrapping("notas.txt\n```\nhola\n```\n", "notas.txt")
    assert out == "hola\n"


# ------------------------------------------------------------------ el parser
def test_el_parser_lee_nombre_y_bloques():
    """Un mensaje con un bloque da (fichero, antes, después)."""
    msg = (
        "comentario\n```\nnotas.txt\n<<<<<<< SEARCH\nuno\n=======\n"
        "dos\n>>>>>>> REPLACE\n```\n"
    )
    bloques = list(find_original_update_blocks(msg, DEFAULT_FENCE, ["notas.txt"]))
    assert bloques == [("notas.txt", "uno\n", "dos\n")]


def test_el_parser_deja_pasar_los_bloques_de_shell():
    """Lo que no es un bloque de edición sale como (None, contenido)."""
    bloques = list(
        find_original_update_blocks("```bash\nls -la\n```\n", DEFAULT_FENCE, [])
    )
    assert bloques == [(None, "ls -la\n")]


def test_el_parser_rechaza_lo_malformado():
    """Sin `=======` o sin nombre de fichero: ValueError que dice qué falta."""
    with pytest.raises(ValueError, match="Expected `=======`"):
        list(
            find_original_update_blocks(
                "notas.txt\n<<<<<<< SEARCH\nuno\n>>>>>>> REPLACE\n",
                DEFAULT_FENCE,
                ["notas.txt"],
            )
        )
    with pytest.raises(ValueError, match="Bad/missing filename"):
        list(
            find_original_update_blocks(
                "<<<<<<< SEARCH\nuno\n=======\ndos\n>>>>>>> REPLACE\n",
                DEFAULT_FENCE,
                ["notas.txt"],
            )
        )


def test_la_pista_cuando_no_encuentra_el_bloque():
    """`find_similar_lines` enseña lo parecido; vacío si nada se parece."""
    pista = find_similar_lines("dos\ntres\n", "uno\ndos\ntres\ncuatro\n")
    assert "dos\ntres" in pista
    assert find_similar_lines("zzz qqq www\n", "uno\ndos\n") == ""


def test_la_pista_sin_umbral_no_se_estrella_contra_la_nada():
    """`threshold=0` no asegura un hueco: sin solape nunca hay candidado.

    La guarda es `best_ratio < threshold`, y `best_ratio` arranca en 0: con umbral
    0 la comparación es `0 < 0`, falsa, y el código seguía a indexar `best_match`,
    que sigue siendo `None` porque el bucle no lo escribio nunca. `ty` en CI lo
    senalo (not-subscriptable) y tenia razon: era un `TypeError` en espera.
    """
    assert find_similar_lines("aaa\nbbb\n", "ccc\nddd\n", threshold=0) == ""
    assert find_similar_lines("aaa\nbbb\n", "ccc\nddd\n", threshold=-1) == ""


def test_difflib_puro_cero_dependencias_nuevas():
    """Criterio de aceptación: el motor solo usa la biblioteca estándar."""
    tree = ast.parse(REPLACE_MODULE.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue  # relativo: nuestro, ni sistema ni terceros
            roots.add((node.module or "").split(".")[0])
    roots.discard("")
    fuera = sorted(r for r in roots if r not in sys.stdlib_module_names)
    assert not fuera, f"el motor pide lo que el module no estrena: {fuera}"


def test_el_motor_directo_es_el_de_la_puerta():
    """La puerta no reimplementa: `replace_most_similar_chunk` hace el trabajo."""
    out = replace_most_similar_chunk("uno\ndos\n", "dos\n", "DOS\n")
    assert out == "uno\nDOS\n"
    assert replace_most_similar_chunk("uno\n", "tres\n", "TRES\n") is None


# ------------------------------------------------------------------- el corte
def test_no_imports_of_the_vendored_tree_left():
    """Si queda un `import aider` u `openhands`, esto no es una copia."""
    linked = ("aider", "openhands")
    offenders: list[str] = []
    for path in sorted(PATCH_PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                offenders += [
                    f"{path.name}:{node.lineno} import {alias.name}"
                    for alias in node.names
                    if alias.name.split(".")[0] in linked
                ]
            elif (
                isinstance(node, ast.ImportFrom)
                and (node.module or "").split(".")[0] in linked
            ):
                offenders.append(f"{path.name}:{node.lineno} from {node.module}")

    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_importing_the_package_does_not_touch_the_vendor():
    """Ni el propio `aider`: copiar es dejar de necesitar el original."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.application.patching; "
            "print(any(m == 'aider' or m.startswith('aider.') for m in sys.modules))",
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
    assert probe.stdout.strip() == "False", "editar ha cargado el árbol vendido"


def test_the_files_carry_their_provenance():
    """Copiar sin decir de dónde es copiar mal, aunque la licencia lo permita."""
    # La cabecera es el primer párrafo (15 líneas: 8 notas de cambios); contar
    # líneas a mano, como hacía C2 con 14, se queda corto cuando hay más notas.
    head = REPLACE_MODULE.read_text(encoding="utf-8").split("\n\n")[0]
    assert "componentes/aider/" in head, "replace.py no dice de dónde viene"
    assert "Apache-2.0" in head
    assert "NOTICES.md" in head


def test_los_nombres_difusos_se_reexportan():
    """El paquete no esconde el motor: `__all__` y lo que hay dentro cuadran."""
    import multiagentg.application.patching as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.apply_search_replace is apply_search_replace
    assert paquete.DEFAULT_FENCE is DEFAULT_FENCE
    assert paquete.find_original_update_blocks is find_original_update_blocks
    assert paquete.find_similar_lines is find_similar_lines
    assert paquete.replace_most_similar_chunk is replace_most_similar_chunk
    assert paquete.strip_quoted_wrapping is strip_quoted_wrapping


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento: el disco tiene que coincidir con el plan."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C5", "--check"],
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
    """Ninguna línea entra sin decisión escrita: 24 unidades, cada una con la suya."""
    plan_path = REPO / "analisis" / "C5.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C5.json: ejecuta scripts/tool C5")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) == 24
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads(
        (REPO / "analisis" / "C5.estado.json").read_text(encoding="utf-8")
    )
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    module = next(c for c in modules.modules if c.id == "C5")
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
