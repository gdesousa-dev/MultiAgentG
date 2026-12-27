"""Las capas del proyecto, y las reglas que las hacen capas.

Esto vive en `tooling` porque es una herramienta de construcción: describe cómo
está montado el repositorio, no cómo funciona el producto. El documento que manda
es `docs/architecture/layers.md`; esto es su versión ejecutable.

Las reglas, enteras:

- **R1** todo módulo de `src/multiagentg/` está en una capa declarada (el tooling
  también se declara, pero fuera del orden de capas);
- **R2** ningún import sube de capa: `domain` (0) < `application` (1) <
  `infrastructure` (2) < `presentation` (3);
- **R3** solo `presentation` importa `tooling`;
- **R4** `domain` y `application` no importan el mundo exterior: ni procesos, ni
  red, ni disco persistente, ni servidores, ni SDKs de servicios. Eso es lo que
  convierte la separación de capas en algo que se puede probar sin levantar nada.
  (Es la regla del hexágono, dicha en el idioma de este repositorio.)
- **R5** el grafo de componentes no tiene ciclos;
- **R6** los puertos declarados en `PORTS` existen, y su adaptador los cumple.

**Por qué R5 es «sin ciclos» y no «sin hermanos».** Prohibir que dos paquetes de
la misma capa se importen suena ordenado y es ruido: medido en este repositorio
(cuando entró esta regla) había cinco cruces dentro de una misma capa y cuatro
eran sanos — el grafo interno del dominio (`models` usa `json_types`, `harness`
usa `models`), y el CLI que arma el servidor con la interfaz. Un dominio *es* un
grafo de módulos relacionados. Lo que sí rompe un proyecto de un millón de líneas
es un ciclo: hace que dos componentes no se puedan entender, ni probar, ni
sustituir por separado. Eso es lo que se comprueba.

Se comprueba sobre el AST, no con expresiones regulares: `import x` dentro de un
comentario o de un docstring no es una dependencia.
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path

#: Raíz del paquete, colgando de este fichero (`src/multiagentg/tooling/layers.py`).
PACKAGE_ROOT = Path(__file__).resolve().parent.parent

#: Nombre del paquete de primer nivel.
PACKAGE = "multiagentg"


@dataclass(frozen=True)
class Layer:
    """Una capa: su profundidad y qué es."""

    name: str
    depth: int
    what: str

    @property
    def package(self) -> str:
        return f"{PACKAGE}.{self.name}"


#: Las cuatro capas, de abajo arriba. La profundidad es lo único que importa para
#: la regla: un módulo puede importar de su capa o de una de menos profundidad.
LAYERS: tuple[Layer, ...] = (
    Layer("domain", 0, "modelos, contratos y reglas puras"),
    Layer("application", 1, "casos de uso: orquestan y deciden"),
    Layer("infrastructure", 2, "adaptadores: disco, procesos, red, base de datos"),
    Layer("presentation", 3, "lo que ve el usuario"),
)

#: El tooling está fuera del orden de capas: es herramienta de construcción.
TOOLING = "tooling"

#: La raíz del paquete (`multiagentg/__init__.py`) es el caso declarado a mano:
#: solo publica la versión y no importa nada del proyecto. Si empieza a importar
#: capas, R1 lo delata.
ROOT = "(raíz)"

ALL_PACKAGES: tuple[str, ...] = (*[layer.name for layer in LAYERS], TOOLING, ROOT)

#: Dónde termina el núcleo: hasta aquí no se toca el mundo exterior (R4).
CORE_DEPTH = 1


#: Librerías que solo tienen sentido en el borde del sistema (R4). El criterio es
#: **efectos**, no peso: lo que abre un proceso, habla por la red, guarda en algo
#: que sobrevive al proceso, levanta un servidor o llama a un servicio de fuera.
#: Por eso no están aquí `pathlib`, `json`, `logging`, `asyncio` ni `tiktoken`:
#: manipular una ruta o contar tokens no sale del proceso, y el núcleo los usa.
#:
#: Añadir un nombre a esta lista es una decisión, no un detalle: dice que la capa
#: que lo use deja de poder probarse sola.
OUTSIDE: tuple[str, ...] = (
    # procesos y sistema
    "subprocess",
    "multiprocessing",
    "socket",
    "ctypes",
    "psutil",
    # disco que sobrevive al proceso, y locks entre procesos
    "sqlite3",
    "filelock",
    # red
    "httpx",
    "httpx2",
    "requests",
    "aiohttp",
    "websockets",
    "wsproto",
    "urllib.request",
    "urllib.error",
    # servidores
    "fastapi",
    "starlette",
    "uvicorn",
    "anyio",
    # SDKs de servicios de fuera
    "openai",
    "discord",
    "telegram",
    "pystray",
    "google",
)


#: Puertos declarados y quién los implementa de verdad. Un puerto sin adaptador no
#: entra aquí: sería una interfaz de adorno, y este repositorio prefiere no tener
#: interfaces a tenerlas vacías. `módulo:nombre` -> `módulo:nombre`.
PORTS: dict[str, str] = {
    "multiagentg.domain.dialogue:DialogueReads": (
        "multiagentg.infrastructure.store.sqlite:SqliteStore"
    ),
    "multiagentg.domain.dialogue:DialogueWrites": (
        "multiagentg.infrastructure.store.sqlite:SqliteStore"
    ),
    # El núcleo del mapa no abre sqlite (R4): pide una caché y el adaptador pone
    # sqlite con JSON detrás, traduciendo sus fallos a `TagCacheError`.
    "multiagentg.application.repomap.sources:TagCache": (
        "multiagentg.infrastructure.repomap.cache:DiskTagCache"
    ),
    # Instalar un agente decide y verifica, pero ni busca en el PATH ni lanza
    # procesos (R4): pide un entorno y el adaptador pone `shutil` y `subprocess`.
    "multiagentg.application.agent_install:EntornoAgentes": (
        "multiagentg.infrastructure.installer.entorno:EntornoLocal"
    ),
    # `mag health` decide el veredicto (application) y pide la sonda por este
    # puerto; el adaptador hace el GET de verdad.
    "multiagentg.application.brain_routing.sonda:SondaCerebro": (
        "multiagentg.infrastructure.brain_health.sonda:SondaHttp"
    ),
    # El bench comprueba por comportamiento el código que escribe el modelo (P-070),
    # pero `application` no abre procesos (R4): pide un ejecutor y el adaptador
    # lo corre en un subproceso aislado.
    "multiagentg.application.bench.ejecutor:EjecutorPython": (
        "multiagentg.infrastructure.ejecutor_python:EjecutorPythonLocal"
    ),
    # Una confirmación aprobada no sobrevive al proceso que la pidió, así que
    # `application` no la guarda (R4): pide el registro de pendientes y el
    # adaptador lo tiene en memoria, con reloj y caducidad. Lo que todavía
    # espera una respuesta sí se espeja en disco (`sesion_viva`, P-118), que la
    # sesión continúa donde estaba; la aprobación en sí no. El mismo registro
    # sirve a la ruta bash y a los hooks de mensaje (P-043).
    "multiagentg.application.hooks:Aprobaciones": (
        "multiagentg.infrastructure.agent_server.gate_ejecucion:Confirmaciones"
    ),
}


def layer_of(name: str) -> Layer | None:
    """Capa a la que pertenece un subpaquete de `multiagentg`."""
    return next((layer for layer in LAYERS if layer.name == name), None)


def depth_of(name: str) -> int | None:
    """Profundidad de una capa, o None si no es una capa (tooling, raíz)."""
    layer = layer_of(name)
    return layer.depth if layer else None


def package_of(path: Path, root: Path | None = None) -> str:
    """Subpaquete de `multiagentg` al que pertenece un fichero.

    `src/multiagentg/domain/dialogue.py` -> `domain`
    `src/multiagentg/__init__.py` -> `(raíz)`
    """
    root = root or PACKAGE_ROOT
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        return "(fuera)"
    return relative.parts[0] if len(relative.parts) > 1 else ROOT


def component_of(path: Path, root: Path | None = None) -> str:
    """Componente al que pertenece un fichero: `infrastructure.store`, `domain.dialogue`.

    Un paquete dentro de la capa es un componente (`infrastructure/store/…`), y un
    módulo suelto en la raíz de la capa también (`infrastructure/doctor.py`), porque
    a efectos de quién puede importar a quién es una unidad igual.
    """
    root = root or PACKAGE_ROOT
    relative = path.resolve().relative_to(root.resolve())
    parts = relative.parts
    if len(parts) < 2:
        return ROOT
    if len(parts) >= 3:
        return f"{parts[0]}.{parts[1]}"
    if Path(parts[-1]).stem == "__init__":
        return parts[
            0
        ]  # la fachada de la capa: publica su catálogo, no es un componente
    return f"{parts[0]}.{Path(parts[-1]).stem}"


def module_name(path: Path, root: Path | None = None) -> str:
    """Nombre importable del módulo: `multiagentg.infrastructure.store.sqlite`."""
    root = root or PACKAGE_ROOT
    relative = path.resolve().relative_to(root.resolve())
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join([PACKAGE, *parts])


def imported_modules(tree: ast.Module, name: str = "") -> set[str]:
    """Todo lo que importa un módulo, con nombre completo (`a.b` y `from a import b`).

    `from package import symbol` aporta los dos: el paquete y `package.symbol`. Así
    R5 ve el mismo componente se escriba como se escriba, y R4 no se pierde un
    `from urllib import request` que un `import urllib.request` sí delataría.
    """
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        base = node.module or ""
        if node.level:
            # Import relativo: se resuelve contra el paquete del propio módulo, que
            # si no quedaría invisible para las reglas.
            parts = name.split(".")[: max(len(name.split(".")) - node.level, 0)]
            base = ".".join([*parts, base]) if base else ".".join(parts)
        if base:
            found.add(base)
        found |= {f"{base}.{alias.name}" for alias in node.names if base}
    return found


def imported_packages(tree: ast.Module) -> set[str]:
    """Subpaquetes de `multiagentg` que importa un módulo (del AST, no del texto)."""
    found: set[str] = set()
    for name in imported_modules(tree):
        parts = name.split(".")
        if parts[0] == PACKAGE and len(parts) > 1:
            found.add(parts[1])
    return found


def component_for_target(name: str) -> str | None:
    """Componente al que apunta un nombre importado, o None si no es un componente.

    `multiagentg.infrastructure.store.sqlite` -> `infrastructure.store`
    `multiagentg.infrastructure.doctor.run_all` -> `infrastructure.doctor`
    `multiagentg.infrastructure` -> None (la capa en sí no es un componente)
    """
    parts = name.split(".")
    if parts[0] != PACKAGE or len(parts) < 3:
        return None
    return f"{parts[1]}.{parts[2]}"


def touches_outside(name: str) -> bool:
    """¿Este import es del mundo exterior? (R4)"""
    return any(name == entry or name.startswith(f"{entry}.") for entry in OUTSIDE)


@dataclass(frozen=True)
class Violation:
    """Un import que rompe la regla."""

    path: str
    line: int
    source: str
    target: str
    rule: str
    why: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}  {self.source} → {self.target}  [{self.rule}] {self.why}"


@dataclass(frozen=True)
class Module:
    """Un módulo del paquete, con su capa y sus dependencias."""

    path: Path
    package: str
    layer: Layer | None
    imports: frozenset[str]
    #: componente (`infrastructure.git`) y a qué componentes importa
    component: str = ""
    targets: frozenset[str] = frozenset()
    outside: frozenset[str] = frozenset()

    @property
    def in_layer(self) -> bool:
        return self.layer is not None


def modules(root: Path | None = None) -> tuple[Module, ...]:
    """Todos los módulos de `src/multiagentg` con su capa, su componente y sus imports."""
    root = root or PACKAGE_ROOT
    found: list[Module] = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):  # fmt: skip  # pragma: no cover - ruido de entorno
            continue
        name = package_of(path, root)
        targets = imported_modules(tree, module_name(path, root))
        found.append(
            Module(
                path=path,
                package=name,
                layer=layer_of(name),
                imports=frozenset(imported_packages(tree)),
                component=component_of(path, root),
                targets=frozenset(targets),
                outside=frozenset(
                    sorted(target for target in targets if touches_outside(target))
                ),
            )
        )
    return tuple(found)


@dataclass
class Component:
    """Un componente: su capa, sus ficheros y los componentes que usa."""

    name: str
    layer: str
    modules: list[Path] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)
    imported_by: set[str] = field(default_factory=set)


def components(root: Path | None = None) -> dict[str, Component]:
    """El grafo de componentes: quién usa a quién, dentro de `src/multiagentg`."""
    graph: dict[str, Component] = {}
    for module in modules(root):
        if module.package == "(fuera)":
            continue
        component = graph.setdefault(
            module.component, Component(name=module.component, layer=module.package)
        )
        component.modules.append(module.path)
        for target in module.targets:
            other = component_for_target(target)
            if other and other != module.component:
                component.imports.add(other)
    for component in graph.values():
        for other in component.imports:
            if other in graph:
                graph[other].imported_by.add(component.name)
    return graph


def cycles(graph: dict[str, Component]) -> list[tuple[str, ...]]:
    """Los ciclos del grafo, si los hay (R5). Un ciclo por camino encontrado."""
    WHITE, GREY, BLACK = 0, 1, 2
    color = dict.fromkeys(graph, WHITE)
    found: list[tuple[str, ...]] = []

    def visit(node: str, path: list[str]) -> None:
        color[node] = GREY
        path.append(node)
        for other in sorted(graph[node].imports):
            if other not in graph:
                continue
            if color[other] == GREY:
                found.append(tuple(path[path.index(other) :]))
            elif color[other] == WHITE:
                visit(other, path)
        path.pop()
        color[node] = BLACK

    for node in sorted(graph):
        if color[node] == WHITE:
            visit(node, [])
    return found


def _members(root: Path, dotted: str) -> set[str] | None:
    """Nombres que ofrece un `módulo:clase` (o `módulo`), leídos del AST.

    Se lee del AST y no se importa nada: el checker no levanta el producto para
    comprobar cómo está montado.
    """
    module, _, name = dotted.partition(":")
    path = root / Path(*module.split(".")[1:])
    candidates = [path.with_suffix(".py"), path / "__init__.py"]
    file = next((candidate for candidate in candidates if candidate.is_file()), None)
    if file is None:
        return None
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):  # fmt: skip  # pragma: no cover - ruido de entorno
        return None
    if not name:
        return {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        } | {
            target.id
            for node in tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return {
                child.name
                for child in node.body
                if isinstance(
                    child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                )
            }
    return None


def violations(root: Path | None = None) -> tuple[Violation, ...]:
    """Todo lo que rompe R1..R6, con la línea exacta cuando la hay."""
    root = root or PACKAGE_ROOT
    problems: list[Violation] = []

    for module in modules(root):
        relative = module.path.relative_to(root).as_posix()
        if module.package not in ALL_PACKAGES:
            problems.append(
                Violation(
                    path=relative,
                    line=0,
                    source=module.package,
                    target="—",
                    rule="R1",
                    why=f"`{module.package}` no es una capa declarada ni tooling",
                )
            )
            continue

        depth = depth_of(module.package)
        for other in sorted(module.imports):
            if other == module.package:
                continue

            other_depth = depth_of(other)
            if other_depth is None and other == TOOLING:
                if module.package != "presentation":
                    problems.append(
                        Violation(
                            path=relative,
                            line=0,
                            source=module.package,
                            target=other,
                            rule="R3",
                            why="solo `presentation` importa el tooling",
                        )
                    )
                continue

            if other_depth is None and other not in ALL_PACKAGES:
                continue  # `multiagentg` a secas: lo publica la raíz, sin capa

            if depth is not None and other_depth is not None and other_depth > depth:
                problems.append(
                    Violation(
                        path=relative,
                        line=0,
                        source=module.package,
                        target=other,
                        rule="R2",
                        why=f"`{other}` está más arriba ({other_depth} > {depth})",
                    )
                )

        # R4: el núcleo no sabe que existe un mundo exterior.
        if depth is not None and depth <= CORE_DEPTH:
            problems.extend(
                Violation(
                    path=relative,
                    line=0,
                    source=module.package,
                    target=name,
                    rule="R4",
                    why=f"`{name}` es el borde: el núcleo recibe eso por un puerto",
                )
                for name in sorted(module.outside)
            )

    # R5: sin ciclos. Un ciclo es lo que impide entender, probar o sustituir un
    # componente por separado.
    graph = components(root)
    problems.extend(
        Violation(
            path="(grafo)",
            line=0,
            source=cycle[0],
            target=cycle[-1],
            rule="R5",
            why="ciclo entre componentes: " + " → ".join([*cycle, cycle[0]]),
        )
        for cycle in cycles(graph)
    )

    # R6: cada puerto declarado existe y su adaptador lo cumple de verdad.
    for port, adapter in sorted(PORTS.items()):
        required = _members(root, port)
        if required is None:
            problems.append(
                Violation(
                    path="PORTS",
                    line=0,
                    source=port,
                    target="—",
                    rule="R6",
                    why="el puerto declarado no existe (¿renombrado?)",
                )
            )
            continue
        offered = _members(root, adapter)
        if offered is None:
            problems.append(
                Violation(
                    path="PORTS",
                    line=0,
                    source=adapter,
                    target="—",
                    rule="R6",
                    why=f"el adaptador de `{port}` no existe (¿renombrado?)",
                )
            )
            continue
        missing = sorted(required - offered)
        if missing:
            problems.append(
                Violation(
                    path="PORTS",
                    line=0,
                    source=adapter,
                    target=port,
                    rule="R6",
                    why=f"al adaptador le faltan métodos del puerto: {missing}",
                )
            )

    return tuple(problems)


def render_map(root: Path | None = None) -> str:
    """Mapa legible: capa, ficheros, componentes y a quién importa cada capa."""
    root = root or PACKAGE_ROOT
    found = modules(root)
    graph = components(root)
    lines = [
        f"{'capa':<16}{'ficheros':>9}{'comp.':>7}  {'qué es':<42} importa de",
        "-" * 112,
    ]
    for layer in reversed(LAYERS):  # de arriba abajo: como se lee una arquitectura
        inside = [m for m in found if m.package == layer.name]
        deps: set[str] = set()
        for module in inside:
            deps |= set(module.imports) - {layer.name}
        n_componentes = len(
            {name for name, c in graph.items() if c.layer == layer.name}
        )
        lines.append(
            f"{layer.name:<16}{len(inside):>9}{n_componentes:>7}  {layer.what:<42} "
            f"{', '.join(sorted(deps)) or '—'}"
        )
    tooling = [m for m in found if m.package == TOOLING]
    deps = set()
    for module in tooling:
        deps |= set(module.imports) - {TOOLING}
    lines.append(
        f"{TOOLING:<16}{len(tooling):>9}{len([c for c in graph.values() if c.layer == TOOLING]):>7}  "
        f"{'herramientas de desarrollo (fuera del orden)':<42} {', '.join(sorted(deps)) or '—'}"
    )
    root_modules = [m for m in found if m.package == ROOT]
    lines.append(
        f"{ROOT:<16}{len(root_modules):>9}{0:>7}  {'solo `__init__`: la versión del paquete':<42} —"
    )
    return "\n".join(lines)


def render_graph(root: Path | None = None) -> str:
    """El grafo horizontal: cada componente, a quién usa y quién lo usa.

    Las capas dicen hasta dónde puede mirar un módulo hacia arriba; esto dice con
    quién habla hacia los lados, que es lo que en un proyecto grande se enreda.
    """
    root = root or PACKAGE_ROOT
    graph = components(root)
    lines = [f"{'componente':<32}{'ficheros':>9}  usa a", "-" * 112]
    for name, component in sorted(graph.items()):
        usado = ", ".join(sorted(component.imports)) or "—"
        lines.append(f"{name:<32}{len(component.modules):>9}  {usado}")
    cruces = [
        (name, other)
        for name, component in graph.items()
        for other in sorted(component.imports)
        if other in graph
        and graph[other].layer == component.layer
        and "." in name
        and "." in other  # la fachada de la capa publica su catálogo, no es un cruce
    ]
    lines.append("")
    lines.append(
        f"Cruces dentro de una misma capa ({len(cruces)}): "
        + (", ".join(f"{a} → {b}" for a, b in sorted(cruces)) or "ninguno")
    )
    lines.append(
        "Un cruce no es un error; un ciclo sí (R5). Ver docs/architecture/layers.md §3."
    )
    return "\n".join(lines)


def render_ports(root: Path | None = None) -> str:
    """El inventario de puertos: qué contrato, quién lo implementa."""
    root = root or PACKAGE_ROOT
    lines = [f"{'puerto (quien lo pide)':<48} adaptador", "-" * 112]
    for port, adapter in sorted(PORTS.items()):
        lines.append(f"{port:<48} {adapter}")
    lines.append("")
    lines.append(
        "Un puerto vive junto a quien lo consume y entra aquí cuando tiene "
        "adaptador: los que no lo tienen todavía no se declaran."
    )
    return "\n".join(lines)


def render_violations(root: Path | None = None) -> str:
    """Las violaciones, o el visto bueno."""
    problems = violations(root)
    if not problems:
        return "R1..R6 se cumplen: nada sube de capa, el núcleo no toca el borde, sin ciclos."
    lines = [f"{len(problems)} problemas de arquitectura:"]
    lines += [f"  {problem}" for problem in problems]
    lines.append("")
    lines.append("Ver docs/architecture/layers.md.")
    return "\n".join(lines)


def check(root: Path | None = None) -> int:
    """0 si las reglas se cumplen, 1 si no. Es lo que corre CI."""
    problems = violations(root)
    if problems:
        print(f"[fail] {len(problems)} violaciones de capas")
        for problem in problems:
            try:
                print(f"  {problem}")
            except UnicodeEncodeError:
                print("  " + str(problem).encode("ascii", "replace").decode("ascii"))
        return 1
    print("[ ok ] capas: R1..R6 se cumplen")
    return 0
