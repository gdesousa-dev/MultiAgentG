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


def test_analizar_repo_estudia_el_repo(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "package.json").write_text(
        '{"scripts": {"build": "tsc", "test": "vitest"}}', encoding="utf-8"
    )
    (tmp_path / "Makefile").write_text("lint:\n\truff check\n\ntest:\n\tpytest\n")
    perfil = tienda.analizar_repo(tmp_path)
    assert perfil["nombre"] == tmp_path.name
    assert "src/" in perfil["estructura"]
    assert "tests/" in perfil["estructura"]
    assert "npm run build" in perfil["scripts"]
    assert "make lint" in perfil["scripts"]
    assert perfil["verifica"] == "npm test"


def test_escribir_init_crea_y_no_pisa(tmp_path):
    texto = "# perfil\n"
    destino = tienda.escribir_init(tmp_path, texto)
    assert destino is not None
    assert destino == tmp_path / "AGENTS.md"
    assert destino.read_text(encoding="utf-8") == texto
    assert tienda.escribir_init(tmp_path, "otro\n") is None
    assert destino.read_text(encoding="utf-8") == texto
    tienda.escribir_init(tmp_path, "otro\n", force=True)
    assert destino.read_text(encoding="utf-8") == "otro\n"
