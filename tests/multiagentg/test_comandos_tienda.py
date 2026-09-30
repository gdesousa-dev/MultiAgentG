"""Tienda: carga, shell, incrustar, renderizar y /init."""

import sys

from multiagentg.infrastructure import comandos_tienda as tienda


def test_cargar_y_path_traversal_no(tmp_path):
    (tmp_path / "hola.md").write_text(
        "---\ndescription: H\n---\nCuerpo", encoding="utf-8"
    )
    cuerpo = tienda.cargar("hola", [str(tmp_path)])
    assert cuerpo is not None and cuerpo.endswith("Cuerpo")
    assert tienda.cargar("../x", [str(tmp_path)]) is None
    assert tienda.cargar("nope", [str(tmp_path)]) is None


def test_renderizar_shell_y_fichero(tmp_path):
    (tmp_path / "a.txt").write_text("contenido-a", encoding="utf-8")
    out = tienda.renderizar(
        f"hola $1 !`{sys.executable} -c print(42)` mira @a.txt", ["mundo"], tmp_path
    )
    assert "hola mundo" in out
    assert "42" in out
    assert "contenido-a" in out


def test_un_argumento_no_puede_introducir_un_bloque_shell(tmp_path):
    """Solo se ejecutan los bloques que escribió el autor de la plantilla."""
    (tmp_path / "marca.py").write_text(
        "open('pwn.txt', 'w').write('ejecutado')\n", encoding="utf-8"
    )
    intruso = f"!`{sys.executable} marca.py`"
    out = tienda.renderizar("Resumen: $1", [intruso], tmp_path)
    assert not (tmp_path / "pwn.txt").exists()
    assert intruso in out


def test_bloque_del_autor_recibe_los_argumentos(tmp_path):
    (tmp_path / "eco.py").write_text(
        "import sys\nprint('eco:' + sys.argv[1])\n", encoding="utf-8"
    )
    out = tienda.renderizar(f"!`{sys.executable} eco.py $1`", ["hola"], tmp_path)
    assert "eco:hola" in out


def test_incrustar_no_sale_del_proyecto(tmp_path):
    proyecto = tmp_path / "proyecto"
    (proyecto / "a").mkdir(parents=True)
    (tmp_path / "secreto.txt").write_text("CONTENIDO-SECRETO", encoding="utf-8")
    (proyecto / "propio.txt").write_text("contenido-propio", encoding="utf-8")
    out = tienda.incrustar("mira @a/../../secreto.txt y @propio.txt", proyecto)
    assert "CONTENIDO-SECRETO" not in out
    assert "(falta a/../../secreto.txt)" in out
    assert "contenido-propio" in out


def test_analizar_repo_detecta_python(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    perfil = tienda.analizar_repo(tmp_path)
    assert perfil["stack"] == "python" and perfil["verifica"] == "pytest -q"


def test_init_plantilla_rellena(tmp_path):
    perfil = tienda.analizar_repo(tmp_path)
    texto = tienda.PLANTILLA_INIT.format(**perfil)
    assert "Verificación" in texto
