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
    for extra in module.also_lands_in:
        # Un destino extra no se escribe a mano alzada: es el adaptador de un
        # puerto y vive en otra capa porque ahí sí se puede tocar el mundo (R4).
        partes = extra.split("/")
        assert len(partes) == 4 and partes[:2] == ["src", "multiagentg"], extra
        assert partes[2] in {layer.name for layer in layers.LAYERS}, extra
    for target in module.targets:
        assert any(
            target.startswith(destination + "/") for destination in module.destinations
        ), f"{module.id}: {target} no está en ninguno de {module.destinations}"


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
            bad.append(
                f"{path.relative_to(root.parent.parent)}:{exc.lineno}: {exc.msg}"
            )
    assert not bad, "sintaxis que no parsea esta versión de Python:\n" + "\n".join(bad)


# --------------------------------------------------------------- R4: el hexágono
def test_the_core_does_not_touch_the_outside_world_r4():
    """`domain` y `application` no abren procesos, ni red, ni disco, ni servidores.

    Es la regla del hexágono dicha en corto: el núcleo recibe el mundo exterior por
    un puerto, no lo importa.
    """
    culpables = [
        f"{module.path.relative_to(PACKAGE_ROOT).as_posix()} → {name}"
        for module in layers.modules(PACKAGE_ROOT)
        if module.layer is not None and module.layer.depth <= layers.CORE_DEPTH
        for name in sorted(module.outside)
    ]
    assert not culpables, "el núcleo importa el borde:\n" + "\n".join(culpables)


def test_the_outside_list_is_about_effects_not_weight():
    """La lista es de efectos, y eso se ve en lo que *no* está.

    `pathlib` o `json` no abren nada; `tiktoken` cuenta tokens y no sale del
    proceso. Si algún día entran en la lista, será una decisión, no un descuido.
    """
    assert len(set(layers.OUTSIDE)) == len(layers.OUTSIDE), "hay repetidos"
    for inocente in ("pathlib", "json", "logging", "asyncio", "tiktoken", "pydantic"):
        assert inocente not in layers.OUTSIDE, f"`{inocente}` no es un efecto de borde"
    for borde in ("subprocess", "sqlite3", "httpx", "fastapi", "uvicorn"):
        assert borde in layers.OUTSIDE, f"`{borde}` sí abre el sistema"


def test_outside_check_distinguishes_urllib_from_urllib_request():
    """`urllib.parse` es aritmética de URL; `urllib.request` sale a la red."""
    assert not layers.touches_outside("urllib.parse")
    assert layers.touches_outside("urllib.request")


# --------------------------------------------------------------- R5: sin ciclos
def test_the_component_graph_has_no_cycles_r5():
    grafo = layers.components(PACKAGE_ROOT)
    ciclos = layers.cycles(grafo)
    assert not ciclos, "ciclos entre componentes: " + "; ".join(
        " → ".join(ciclo) for ciclo in ciclos
    )


def test_the_rule_would_catch_a_cycle(tmp_path: Path):
    """La regla no está de adorno: se le fabrica un ciclo y tiene que verlo.

    Sin esto, `R5` en verde solo diría que hoy no hay ciclos por casualidad.
    """
    paquete = tmp_path / "multiagentg" / "domain"
    (paquete / "uno").mkdir(parents=True)
    (paquete / "dos").mkdir(parents=True)
    (paquete / "__init__.py").write_text("", encoding="utf-8")
    (paquete / "uno" / "__init__.py").write_text(
        "from multiagentg.domain.dos import algo\n", encoding="utf-8"
    )
    (paquete / "dos" / "__init__.py").write_text(
        "from multiagentg.domain.uno import otra_cosa\n", encoding="utf-8"
    )

    problems = [
        p for p in layers.violations(tmp_path / "multiagentg") if p.rule == "R5"
    ]

    assert problems, "no vio el ciclo entre domain.uno y domain.dos"
    camino = problems[0].why
    assert "domain.uno" in camino and "domain.dos" in camino


def test_a_layer_facade_is_not_a_component():
    """`domain/__init__.py` publica el catálogo de su capa; no es un componente más."""
    assert layers.component_of(PACKAGE_ROOT / "domain" / "__init__.py") == "domain"
    assert layers.component_of(PACKAGE_ROOT / "domain" / "models.py") == "domain.models"
    assert (
        layers.component_of(PACKAGE_ROOT / "infrastructure" / "git" / "utils.py")
        == "infrastructure.git"
    )
    assert (
        layers.component_of(PACKAGE_ROOT / "infrastructure" / "doctor.py")
        == "infrastructure.doctor"
    )


# --------------------------------------------------------------- R6: los puertos
def test_declared_ports_exist_and_have_a_real_adapter_r6():
    """Un puerto sin adaptador es una interfaz de adorno; se declara solo si existe.

    Y el adaptador tiene que cumplirlo de verdad: aquí no hay herencia que lo diga
    (son `Protocol`, tipado estructural), así que lo dice esta comprobación.
    """
    assert layers.PORTS, "sin puertos declarados, la convención no se comprueba"

    for port in layers.PORTS:
        module, _, name = port.partition(":")
        assert module.startswith("multiagentg."), port
        assert name, f"{port} no dice qué contrato es"


def test_the_api_server_uses_the_port_and_not_the_store():
    """El servidor pide el puerto del dominio, no el almacén de al lado.

    Antes importaba `infrastructure.store.sqlite.SqliteStore` —un componente
    hermano— solo para el tipo. El puerto ya existía en `domain.harness`; usarlo
    es lo que quita el acoplamiento y lo que deja al servidor probarse con un
    almacén falso.
    """
    server = (PACKAGE_ROOT / "infrastructure" / "api" / "server.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(server)
    imports = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    # Del AST, no del texto: el docstring puede hablar del almacén sin depender de él.
    assert not [
        name for name in imports if name.startswith("multiagentg.infrastructure.store")
    ], "vuelve a depender del almacén de al lado"
    assert "multiagentg.domain.harness" in imports, "el puerto es el del dominio"
    assert layers.component_for_target("multiagentg.infrastructure.store.sqlite") == (
        "infrastructure.store"
    )


def test_the_ports_have_their_adapter_somewhere():
    """El inventario no puede mentir: el adaptador existe y ofrece lo que el puerto pide."""
    for port, adapter in layers.PORTS.items():
        required = layers._members(PACKAGE_ROOT, port)
        offered = layers._members(PACKAGE_ROOT, adapter)
        assert required is not None, f"no encuentro el puerto {port}"
        assert offered is not None, f"no encuentro el adaptador {adapter}"
        assert not required - offered, (
            f"{adapter} no cumple {port}: falta {required - offered}"
        )
