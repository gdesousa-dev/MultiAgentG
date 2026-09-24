"""module C1 — raíz perezosa del SDK de AgentServer.

El `__init__.py` original (209 líneas) importa el agente entero al cargar el
paquete: pedir `openhands.sdk.git` arrastraba `litellm`, `fastmcp` y compañía, y
además imprimía un banner en tiempo de import.

Aquí se verifica el parche de dos formas, de menos a más fuerte:

1. **Estructural**: el fichero no tiene imports pesados en su nivel superior.
2. **Funcional**: se monta un paquete sintético con la misma forma y se comprueba
   que importar el paquete NO importa los submódulos, que pedir un nombre sí
   importa solo el que lo define, y que no se imprime nada.

La equivalencia con el `__all__` del original se verificó al tallar el module
(historial del C1); los árboles de componentes ya no viven en el repo.
"""

import ast
import importlib.util
import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PATCH = REPO / "patches" / "openhands" / "sdk" / "__init__.py"


def _patch_module(name: str):
    """Carga el parche real como módulo, sin tocar el SDK."""
    spec = importlib.util.spec_from_file_location(name, PATCH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_patch_exists_and_is_versioned():
    assert PATCH.is_file(), (
        "el parche debe vivir en patches/openhands/, no en el árbol generado"
    )


def test_top_level_imports_are_only_stdlib():
    """Si aparece un import de `openhands.*` arriba, la pereza se perdió."""
    tree = ast.parse(PATCH.read_text(encoding="utf-8"))
    top_imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_imports += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_imports.append(node.module)
    assert top_imports, "el parche no importa nada: revisa que sea el fichero correcto"
    for module in top_imports:
        assert not module.startswith("openhands"), (
            f"import pesado en el nivel superior: {module}"
        )


def test_no_banner_side_effect_in_source():
    """El original llamaba a `_print_banner` al importar. Esto ya no."""
    tree = ast.parse(PATCH.read_text(encoding="utf-8"))

    # Ninguna llamada en el nivel superior (el docstring es un Constant, no un Call).
    module_level_calls = [
        node
        for node in tree.body
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
    ]
    assert not module_level_calls, "hay una llamada en tiempo de import"

    # Y `_print_banner` no se menciona en código: solo puede aparecer en el
    # docstring que explica por qué se quitó.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            assert name != "_print_banner", "el parche sigue llamando al banner"


@pytest.fixture
def synthetic_package(tmp_path, monkeypatch):
    """Paquete con la misma forma que el SDK, usando el parche real.

    Se reescribe el prefijo `openhands.sdk.` por `fakesdk.` en el texto del
    parche: la mecánica que se prueba es exactamente la del fichero real.
    """
    root = tmp_path / "fakesdk"
    root.mkdir()
    (root / "__init__.py").write_text("")
    text = PATCH.read_text(encoding="utf-8")
    text = text.replace("openhands.sdk.", "fakesdk.")
    # Un nombre apunta a un módulo "pesado" que explota si se importa, y otro a
    # un módulo ligero: así se puede pedir uno sin arrastrar el otro.
    text = text.replace('"Agent": "fakesdk.agent"', '"Agent": "fakesdk.heavy"')
    text = text.replace(
        '"page_iterator": "fakesdk.utils"', '"page_iterator": "fakesdk.light"'
    )
    (root / "__init__.py").write_text(text, encoding="utf-8")
    (root / "light.py").write_text("page_iterator = 1\n", encoding="utf-8")
    (root / "heavy.py").write_text(
        "raise RuntimeError('se ha importado el módulo pesado')\n", encoding="utf-8"
    )

    monkeypatch.syspath_prepend(str(tmp_path))
    for name in list(sys.modules):
        if name.startswith("fakesdk"):
            del sys.modules[name]
    yield root
    for name in list(sys.modules):
        if name.startswith("fakesdk"):
            del sys.modules[name]


def test_importing_the_package_imports_nothing_else(synthetic_package):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        import fakesdk  # noqa: F401

    assert "fakesdk.heavy" not in sys.modules, (
        "el import del paquete arrastró un submódulo"
    )
    assert buffer.getvalue() == "", "importar el SDK no puede escribir en stdout"


def test_asking_for_a_name_imports_only_that_module(synthetic_package):
    import fakesdk

    assert "fakesdk.light" not in sys.modules
    assert fakesdk.page_iterator == 1  # vía __getattr__
    assert "fakesdk.light" in sys.modules
    assert "fakesdk.heavy" not in sys.modules, (
        "resolver un nombre ligero no debe importar el pesado"
    )


def test_unknown_name_raises_attribute_error(synthetic_package):
    import fakesdk

    with pytest.raises(AttributeError, match="no attribute"):
        _ = fakesdk.NoExiste


def test_version_is_resolved_without_metadata(synthetic_package):
    import fakesdk

    # En el paquete sintético no hay metadata: cae al valor por defecto.
    assert fakesdk.__version__ == "0.0.0"


def test_dir_does_not_import_anything(synthetic_package):
    import fakesdk

    listing = dir(fakesdk)
    assert "Agent" in listing
    assert "fakesdk.heavy" not in sys.modules


def test_subpackages_are_resolved_as_modules(synthetic_package):
    """`openhands.sdk.git` debe devolver el módulo, no intentar buscar la API."""
    import fakesdk

    # El parche trae la lista real de subpaquetes (leída del árbol del componente).
    assert "security" in fakesdk._SUBPACKAGES
    (synthetic_package / "security").mkdir()
    (synthetic_package / "security" / "__init__.py").write_text("MARCA = 'security'\n")

    module = fakesdk.security
    assert module.MARCA == "security"


# ------------------------------------------------------- equivalencia real
def test_private_banner_helper_is_not_exported():
    module = _patch_module("patch_under_test_banner")
    assert "_print_banner" not in module._EXPORTS
    assert "_print_banner" not in module.__all__


def test_git_subpackage_is_supported_even_though_it_exports_no_api():
    """`openhands.sdk.git` no exporta nombres públicos, pero debe resolverse.

    Este fue un fallo real del primer parche: `_SUBPACKAGES` se derivaba del mapa
    de nombres, así que `git` y `security` no estaban y `openhands.sdk.git`
    lanzaba AttributeError.
    """
    module = _patch_module("patch_under_test_subpkg")
    for expected in ("git", "security", "context", "tool"):
        assert expected in module._SUBPACKAGES, f"falta el subpaquete {expected!r}"
