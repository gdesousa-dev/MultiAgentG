"""module C4 — parches de texto: añadir, cambiar, borrar y mover sin dejar restos.

El corte viene de `openhands/tools/apply_patch/` (MIT): el motor `core.py` se copia
entero y la puerta (`apply_patch`) adapta el ejecutor del componente. Aquí se prueba
en dos frentes:

1. **Funcional**, con los casos que el propio componente probaba —añadir, cambiar,
   borrar, mover, varios ficheros, varios trozos, contexto con fuzz, `*** End of
   File`— más los tres criterios del module: que el I/O se pueda inyectar (aplicar
   en memoria, sin tocar disco), que un parche imposible no deje nada a medias y
   que no se pueda escribir fuera del taller.
2. **De corte**: que el módulo no importe el árbol vendido, que el disco diga lo
   que dice el plan (`tool C4 --check`) y que cada unidad entró con decisión
   escrita.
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

from multiagentg.application.patching import (
    Commit,
    DiffError,
    apply_patch,
    identify_files_needed,
    process_patch,
    text_to_patch,
)
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parents[2]
PATCH_PACKAGE = REPO / "src" / "multiagentg" / "application" / "patching"


def _patch(*lines: str) -> str:
    """Un parche completo, para no repetir los marcadores en cada prueba."""
    return "\n".join(["*** Begin Patch", *lines, "*** End Patch"])


@pytest.fixture
def taller(tmp_path: Path) -> Path:
    """Un directorio de trabajo con dos ficheros de verdad."""
    workspace = tmp_path / "taller"
    workspace.mkdir()
    (workspace / "notas.txt").write_text("uno\ndos\n", encoding="utf-8")
    (workspace / "sobra.txt").write_text("fuera\n", encoding="utf-8")
    return workspace


# --------------------------------------------------------------- lo funcional
def test_anadir_cambiar_y_borrar(taller: Path):
    """Los tres casos del module, en tres parches, sobre el mismo taller."""
    mensaje, fuzz, commit = apply_patch(
        _patch("*** Add File: nuevo.txt", "+hola"), taller
    )
    assert mensaje == "Done!" and fuzz == 0
    assert (taller / "nuevo.txt").read_text(encoding="utf-8") == "hola"
    assert [c.type for c in commit.changes.values()] == ["add"]

    _, fuzz, _ = apply_patch(
        _patch(
            "*** Update File: nuevo.txt",
            "@@",
            " hola",
            "+adios",
        ),
        taller,
    )
    assert fuzz == 0
    assert (taller / "nuevo.txt").read_text(encoding="utf-8") == "hola\nadios"

    apply_patch(_patch("*** Delete File: sobra.txt"), taller)
    assert not (taller / "sobra.txt").exists()


def test_incluye_subdirectorios_nuevos(taller: Path):
    """Añadir a una carpeta que no existe: se crea, no revienta."""
    apply_patch(_patch("*** Add File: dentro/fondo.txt", "+fondo"), taller)

    assert (taller / "dentro" / "fondo.txt").read_text(encoding="utf-8") == "fondo"


def test_el_io_se_puede_inyectar(taller: Path):
    """El motor no toca el disco: se le pasan las cuatro funciones y va en memoria."""
    escrito: dict[str, str] = {}
    borrado: list[str] = []
    files = {"notas.txt": "uno\ndos\n"}
    antes = (taller / "notas.txt").read_text(encoding="utf-8")

    mensaje, fuzz, commit = process_patch(
        _patch(
            "*** Update File: notas.txt",
            "@@",
            " uno",
            "-dos",
            "+DOS",
        ),
        lambda path: files[path],
        lambda path, content: escrito.__setitem__(path, content),
        lambda path: borrado.append(path),
    )

    assert mensaje == "Done!" and fuzz == 0
    assert escrito == {"notas.txt": "uno\nDOS\n"}
    assert borrado == [] and list(commit.changes) == ["notas.txt"]
    # Y el disco, intacto: quien escribe es quien se lo pide, no el motor.
    assert (taller / "notas.txt").read_text(encoding="utf-8") == antes


def test_un_parche_imposible_no_deja_nada_a_medias(taller: Path):
    """Dos ficheros: el segundo no cuadra, así que no se escribe NI el primero.

    El motor calcula el commit entero antes de tocar nada. Si se aplicara trozo a
    trozo, el primer fichero se quedaría cambiado y el taller a medio parchear.
    """
    antes = (taller / "notas.txt").read_text(encoding="utf-8")
    (taller / "otro.txt").write_text("zzz\n", encoding="utf-8")

    with pytest.raises(DiffError, match="Invalid Context"):
        apply_patch(
            _patch(
                "*** Update File: notas.txt",
                "@@",
                " uno",
                "-dos",
                "+DOS",
                "*** Update File: otro.txt",
                "@@",
                " lo que sea",
                "+otra cosa",
            ),
            taller,
        )

    assert (taller / "notas.txt").read_text(encoding="utf-8") == antes
    assert (taller / "otro.txt").read_text(encoding="utf-8") == "zzz\n"


def test_varios_ficheros_en_un_parche(taller: Path):
    (taller / "otro.txt").write_text("x1\nx2\n", encoding="utf-8")

    mensaje, _, commit = apply_patch(
        _patch(
            "*** Update File: notas.txt",
            "@@",
            " uno",
            "-dos",
            "+DOS",
            "*** Update File: otro.txt",
            "@@",
            " x1",
            "-x2",
            "+X2",
        ),
        taller,
    )

    assert mensaje == "Done!"
    assert (taller / "notas.txt").read_text(encoding="utf-8") == "uno\nDOS\n"
    assert (taller / "otro.txt").read_text(encoding="utf-8") == "x1\nX2\n"
    assert sorted(commit.changes) == ["notas.txt", "otro.txt"]


def test_varios_trozos_en_un_fichero(taller: Path):
    (taller / "largo.txt").write_text("a1\na2\na3\na4\na5\n", encoding="utf-8")

    apply_patch(
        _patch(
            "*** Update File: largo.txt",
            "@@",
            " a1",
            "-a2",
            "+A2",
            " a3",
            " a4",
            "-a5",
            "+A5",
        ),
        taller,
    )

    assert (taller / "largo.txt").read_text(encoding="utf-8") == "a1\nA2\na3\na4\nA5\n"


def test_el_contexto_con_espacios_cuadra_con_fuzz(taller: Path):
    """Si el contexto no es exacto pero sí quitando espacios de sobra, entra (y avisa)."""
    (taller / "fuzz.txt").write_text("a\ncontexto   \nfin\n", encoding="utf-8")

    _, fuzz, _ = apply_patch(
        _patch("*** Update File: fuzz.txt", "@@", " contexto", "-fin", "+FIN"),
        taller,
    )

    assert fuzz > 0
    assert (taller / "fuzz.txt").read_text(encoding="utf-8") == "a\ncontexto   \nFIN\n"


def test_mover_un_fichero(taller: Path):
    mensaje, _, commit = apply_patch(
        _patch(
            "*** Update File: notas.txt",
            "*** Move to: notas-viejas.txt",
            "@@",
            " uno",
            "+tres",
        ),
        taller,
    )

    assert mensaje == "Done!"
    assert not (taller / "notas.txt").exists()
    assert (taller / "notas-viejas.txt").read_text(
        encoding="utf-8"
    ) == "uno\ntres\ndos\n"
    assert commit.changes["notas.txt"].move_path == "notas-viejas.txt"


def test_el_final_del_fichero(taller: Path):
    """`*** End of File`: el trozo se busca contra el final del fichero.

    El final de un fichero que acaba en salto de línea es una línea vacía, y esa
    línea cuenta como contexto: así el trozo engancha pegado al final. Un
    `End of File` que no cuadra en ninguna parte se dice con su nombre.
    """
    (taller / "final.txt").write_text("pepe\ncola\n", encoding="utf-8")

    _, fuzz, _ = apply_patch(
        _patch(
            "*** Update File: final.txt",
            "@@",
            " cola",
            "+extra",
            " ",
            "*** End of File",
        ),
        taller,
    )

    assert fuzz == 0
    assert (taller / "final.txt").read_text(encoding="utf-8") == "pepe\ncola\nextra\n"

    with pytest.raises(DiffError, match="Invalid EOF Context"):
        apply_patch(
            _patch(
                "*** Update File: notas.txt",
                "@@",
                " esto no está",
                "*** End of File",
            ),
            taller,
        )


def test_borrar_un_fichero_que_no_existe_lo_dice_claro(taller: Path):
    """El componente convierte el `FileNotFoundError` en un error del parche."""
    with pytest.raises(DiffError, match="Missing File"):
        apply_patch(_patch("*** Delete File: missing.txt"), taller)


def test_un_parche_sin_cabecera_lo_dice_claro(taller: Path):
    """Ni se cuela ni revienta: `assert` desaparece con `python -O`, esto no."""
    with pytest.raises(DiffError, match="Begin Patch"):
        apply_patch("*** End Patch", taller)


def test_no_se_puede_escribir_fuera_del_taller(taller: Path, tmp_path: Path):
    """Rutas absolutas, `..` y primos hermanos fuera: los tres se rechazan.

    El tercero es el que se cuela si se compara texto en vez de rutas resueltas:
    `/taller-escape` empieza por `/taller` pero no está dentro.
    """
    hermano = tmp_path / "taller-escape"
    fuera = [
        "/etc/passwd",
        "../escape.txt",
        "../taller-escape/ajeno.txt",
    ]

    for ruta in fuera:
        with pytest.raises(DiffError, match="Absolute or escaping paths"):
            apply_patch(_patch(f"*** Add File: {ruta}", "+x"), taller)

    assert not hermano.exists()
    assert not (tmp_path / "escape.txt").exists()


def test_leer_fuera_del_taller_tambien_se_rechaza(taller: Path):
    """Y por el otro lado: un `Update` de un fichero de fuera no se lee siquiera."""
    with pytest.raises(DiffError, match="Absolute or escaping paths"):
        apply_patch(
            _patch("*** Update File: ../secreto.txt", "@@", " x", "+y"),
            taller,
        )


def test_mover_fuera_del_taller_se_rechaza(taller: Path):
    """El `Move to` del propio texto del parche también tiene que traer rutas sanas."""
    with pytest.raises(DiffError, match="Invalid move path"):
        apply_patch(
            _patch(
                "*** Update File: notas.txt",
                "*** Move to: ../fuera.txt",
                "@@",
                " uno",
                "+tres",
            ),
            taller,
        )

    assert (taller / "notas.txt").read_text(encoding="utf-8") == "uno\ndos\n"


def test_los_dos_pasos_del_motor_se_pueden_usar_aparte(taller: Path):
    """`text_to_patch` (leer sin escribir) y `identify_files_needed` (qué toca)."""
    texto = _patch(
        "*** Update File: notas.txt",
        "@@",
        " uno",
        "+y",
        "*** Delete File: sobra.txt",
    )

    assert sorted(identify_files_needed(texto)) == ["notas.txt", "sobra.txt"]
    patch, fuzz = text_to_patch(
        texto, {"notas.txt": "uno\ndos\n", "sobra.txt": "fuera\n"}
    )
    assert fuzz == 0 and sorted(patch.actions) == ["notas.txt", "sobra.txt"]
    # Leer no escribe: el fichero sigue igual después de parsear.
    assert (taller / "sobra.txt").exists()


# ------------------------------------------------------------------- el corte
def test_no_imports_of_the_vendored_tree_left():
    """Si queda un `import openhands`, esto no es una copia: es un enlace."""
    offenders: list[str] = []
    for path in sorted(PATCH_PACKAGE.rglob("*.py")):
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


def test_los_nombres_del_motor_se_reexportan():
    """El paquete no esconde el motor: `__all__` y lo que hay dentro tienen que cuadrar."""
    import multiagentg.application.patching as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.apply_patch is apply_patch
    assert paquete.Commit is Commit
    assert paquete.DiffError is DiffError


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento: el disco tiene que coincidir con el plan."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C4", "--check"],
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
    """Ninguna línea entra sin decisión escrita: 20 unidades, cada una con la suya."""
    plan_path = REPO / "analisis" / "C4.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C4.json: ejecuta scripts/tool C4")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) >= 20
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads(
        (REPO / "analisis" / "C4.estado.json").read_text(encoding="utf-8")
    )
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    module = next(c for c in modules.modules if c.id == "C4")
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
