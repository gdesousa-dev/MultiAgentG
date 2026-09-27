"""Tienda: carga, shell, incrustar, renderizar y /init."""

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
    import sys

    (tmp_path / "a.txt").write_text("contenido-a", encoding="utf-8")
    out = tienda.renderizar(
        f"hola $1 !`{sys.executable} -c print(42)` mira @a.txt", ["mundo"], tmp_path
    )
    assert "hola mundo" in out
    assert "42" in out
    assert "contenido-a" in out


def test_analizar_repo_detecta_python(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    perfil = tienda.analizar_repo(tmp_path)
    assert perfil["stack"] == "python" and perfil["verifica"] == "pytest -q"


def test_init_plantilla_rellena(tmp_path):
    perfil = tienda.analizar_repo(tmp_path)
    texto = tienda.PLANTILLA_INIT.format(**perfil)
    assert "Verificación" in texto
