"""La arquitectura por capas, comprobada.

`docs/ARCHITECTURE_LAYERS.md` dice que las dependencias apuntan hacia abajo y que
cada module aterriza en su capa. Esto lo comprueba sobre el AST de cada fichero,
porque una arquitectura que no se verifica es un dibujo.

Se comprueban cuatro cosas:

- **R1** todo módulo está en una capa declarada (o es tooling, o la raíz);
- **R2** ningún import sube de capa;
- **R3** solo `presentation` importa `tooling`;
- y que los destinos que anuncia cada module caen de verdad en su capa.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from multiagentg.tooling import modules, layers

REPO = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO / "src" / "multiagentg"


def test_every_module_is_in_a_declared_layer_r1():
    """Sin capa declarada no se sabe qué puede importar un módulo."""
    sueltos = [
        module.path.relative_to(PACKAGE_ROOT).as_posix()
        for module in layers.modules(PACKAGE_ROOT)
        if module.package not in layers.ALL_PACKAGES
    ]
    assert not sueltos, f"módulos sin capa: {sueltos}"


def test_no_import_goes_up_a_layer_r2():
    problems = [str(problem) for problem in layers.violations(PACKAGE_ROOT)]
    assert not problems, "imports que suben de capa:\n" + "\n".join(problems)


def test_only_presentation_imports_tooling_r3():
    """Las herramientas de construcción no son producto."""
    importadores = {
        module.package
        for module in layers.modules(PACKAGE_ROOT)
        if layers.TOOLING in module.imports and module.package != layers.TOOLING
    }
    assert importadores <= {"presentation"}, (
        f"capas que importan tooling: {sorted(importadores)}"
    )


def test_the_four_layers_are_the_declared_ones():
    assert [layer.name for layer in layers.LAYERS] == [
        "domain",
        "application",
        "infrastructure",
        "presentation",
    ]
    depths = [layer.depth for layer in layers.LAYERS]
    assert depths == sorted(depths), "las capas están declaradas de abajo arriba"


def test_domain_does_not_depend_on_other_layers():
    """El dominio es lo único que puede llamarse puro.

    Que sus módulos se importen entre ellos es normal (son la misma capa); lo que
    no puede es depender de aplicación, infraestructura o presentación.
    """
    culpables = [
        f"{module.path.name} → {other}"
        for module in layers.modules(PACKAGE_ROOT)
        if module.package == "domain"
        for other in sorted(module.imports - {"domain"})
    ]
    assert not culpables, f"el dominio importa de otra capa: {culpables}"


@pytest.mark.parametrize("chip_id", [module.id for module in modules.modules if module.layer])
def test_each_chip_lands_in_its_layer(chip_id: str):
    """La capa de un module no es un comentario: es dónde se escribe y qué se importa."""
    module = modules.get(chip_id)

    assert module.layer in {layer.name for layer in layers.LAYERS}, module.layer
    assert module.package, "un module que produce código tiene que decir en qué paquete"
    assert module.layer_why, f"{module.id} no explica por qué vive en esa capa"

    # El destino declarado tiene que caer en la capa, y los objetivos del module con él.
    assert module.destination == f"src/multiagentg/{module.layer}/{module.package}"
    for target in module.targets:
        assert target.startswith(module.destination + "/"), (
            f"{module.id}: {target} no está en {module.destination}"
        )


def test_the_carved_git_package_is_infrastructure():
    """C2 se talló antes de que hubiera capas: este es el resultado de moverlo."""
    assert not (PACKAGE_ROOT / "git").exists(), "queda el paquete viejo sin capa"
    package = PACKAGE_ROOT / "infrastructure" / "git"
    assert (package / "changes.py").is_file()
    assert modules.get("C2").destination == "src/multiagentg/infrastructure/git"


def test_infrastructure_receives_the_ui_instead_of_importing_it():
    """La inversión que hizo falta para que no hubiera un import hacia arriba.

    El servidor servía la interfaz importando `multiagentg.ui` (presentación). Eso
    era un import hacia arriba; ahora la recibe por parámetro.
    """
    server = (PACKAGE_ROOT / "infrastructure" / "api" / "server.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(server)

    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not any(name.startswith("multiagentg.presentation") for name in imports)

    signature = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "create_app"
    )
    arguments = [argument.arg for argument in signature.args.args]
    assert "ui" in arguments, "el servidor tiene que recibir quién sirve la interfaz"


def test_the_layer_document_is_not_a_lie():
    """El documento y el código hablan del mismo mapa.

    Si mañana alguien añade una capa en el código y no en el documento (o al
    revés), esto lo dice.
    """
    document = (REPO / "docs" / "ARCHITECTURE_LAYERS.md").read_text(encoding="utf-8")
    for layer in layers.LAYERS:
        assert layer.name in document, f"la capa {layer.name} no está documentada"

    # La regla de profundidad, sin comillas de markdown ni saltos de línea.
    # Sin markdown: comillas de código, énfasis y los `>` de las citas.
    plano = document.replace("`", "").replace("*", "").replace(">", "")
    plano = " ".join(plano.split())
    esperado = " < ".join(f"{layer.name} ({layer.depth})" for layer in layers.LAYERS)
    assert esperado in plano, (
        f"el documento no dice la regla de profundidad: {esperado}"
    )
    assert "apuntan hacia abajo" in plano


def test_every_module_parses_with_the_project_python():
    """Nada de sintaxis que solo entienda una versión futura.

    `ruff format` formatea para `target-version = "py314"` y, por ejemplo,
    convierte `except (A, B):` en `except A, B:`, que Python 3.11 no lee. Como el
    repositorio se ejecuta aquí, cada módulo tiene que parsear con esta versión:
    se comprueba con `ast`, que es lo mismo que hace el intérprete al importarlo.
    """
    root = Path(layers.__file__).parent.parent
    bad = []
    for path in sorted(root.rglob("*.py")):
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            bad.append(f"{path.relative_to(root.parent.parent)}:{exc.lineno}: {exc.msg}")
    assert not bad, "sintaxis que no parsea esta versión de Python:\n" + "\n".join(bad)
