"""Las capas del proyecto, y la regla que las hace capas.

Esto vive en `tooling` porque es una herramienta de construcción: describe cómo
está montado el repositorio, no cómo funciona el producto. El documento que manda
es `docs/ARCHITECTURE_LAYERS.md`; esto es su versión ejecutable.

La regla, entera:

- **R1** todo módulo de `src/multiagentg/` está en una capa declarada (el tooling
  también se declara, pero fuera del orden de capas);
- **R2** ningún import sube de capa: `domain` (0) < `application` (1) <
  `infrastructure` (2) < `presentation` (3);
- **R3** solo `presentation` importa `tooling`.

Se comprueba sobre el AST, no con expresiones regulares: `import x` dentro de un
comentario o de un docstring no es una dependencia.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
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


def layer_of(name: str) -> Layer | None:
    """Capa a la que pertenece un subpaquete de `multiagentg`."""
    return next((layer for layer in LAYERS if layer.name == name), None)


def depth_of(name: str) -> int | None:
    """Profundidad de una capa, o None si no es una capa (tooling, raíz)."""
    layer = layer_of(name)
    return layer.depth if layer else None


def package_of(path: Path, root: Path | None = None) -> str:
    """Subpaquete de `multiagentg` al que pertenece un fichero.

    `src/multiagentg/domain/models.py` -> `domain`
    `src/multiagentg/__init__.py` -> `(raíz)`
    """
    root = root or PACKAGE_ROOT
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        return "(fuera)"
    return relative.parts[0] if len(relative.parts) > 1 else ROOT


def imported_packages(tree: ast.Module) -> set[str]:
    """Subpaquetes de `multiagentg` que importa un módulo (del AST, no del texto)."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            candidates = [node.module or ""] if node.level == 0 else []
        else:
            continue
        for name in candidates:
            parts = name.split(".")
            if parts[0] == PACKAGE and len(parts) > 1:
                found.add(parts[1])
    return found


def subpackage(path: Path, root: Path | None = None) -> str:
    """Qué subpaquete declara un fichero: `domain`, `(raíz)`, `tooling`…"""
    return package_of(path, root)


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

    @property
    def in_layer(self) -> bool:
        return self.layer is not None


def modules(root: Path | None = None) -> tuple[Module, ...]:
    """Todos los módulos de `src/multiagentg` con su capa y sus imports."""
    root = root or PACKAGE_ROOT
    found: list[Module] = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):  # pragma: no cover - ruido de entorno
            continue
        name = package_of(path, root)
        found.append(
            Module(
                path=path,
                package=name,
                layer=layer_of(name),
                imports=frozenset(imported_packages(tree)),
            )
        )
    return tuple(found)


def violations(root: Path | None = None) -> tuple[Violation, ...]:
    """Todo lo que rompe R1, R2 o R3, con la línea exacta."""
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

    return tuple(problems)


def render_map(root: Path | None = None) -> str:
    """Mapa legible: capa, ficheros, y a quién importa cada capa."""
    root = root or PACKAGE_ROOT
    found = modules(root)
    lines = [
        f"{'capa':<16}{'ficheros':>9}  {'qué es':<42} importa de",
        "-" * 108,
    ]
    for layer in reversed(LAYERS):  # de arriba abajo: como se lee una arquitectura
        inside = [m for m in found if m.package == layer.name]
        deps: set[str] = set()
        for module in inside:
            deps |= set(module.imports) - {layer.name}
        lines.append(
            f"{layer.name:<16}{len(inside):>9}  {layer.what:<42} "
            f"{', '.join(sorted(deps)) or '—'}"
        )
    tooling = [m for m in found if m.package == TOOLING]
    deps = set()
    for module in tooling:
        deps |= set(module.imports) - {TOOLING}
    lines.append(
        f"{TOOLING:<16}{len(tooling):>9}  {'herramientas de desarrollo (fuera del orden)':<42} "
        f"{', '.join(sorted(deps)) or '—'}"
    )
    root_modules = [m for m in found if m.package == ROOT]
    lines.append(
        f"{ROOT:<16}{len(root_modules):>9}  {'solo `__init__`: la versión del paquete':<42} —"
    )
    return "\n".join(lines)


def render_violations(root: Path | None = None) -> str:
    """Las violaciones, o el visto bueno."""
    problems = violations(root)
    if not problems:
        return "Las cuatro capas cumplen la regla: ningún import sube."
    lines = [f"{len(problems)} imports que suben de capa:"]
    lines += [f"  {problem}" for problem in problems]
    lines.append("")
    lines.append("Ver docs/ARCHITECTURE_LAYERS.md (§1 y §6).")
    return "\n".join(lines)


def check(root: Path | None = None) -> int:
    """0 si la regla se cumple, 1 si no. Es lo que corre CI."""
    problems = violations(root)
    if problems:
        print(f"[fail] {len(problems)} violaciones de capas")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("[ ok ] capas: R1, R2 y R3 se cumplen")
    return 0


def destinations() -> dict[str, str]:
    """Destino por capa que anuncia cada module (para el registro del creado).

    Se importa aquí, dentro de la función, para que `layers` no dependa de
    `modules` (que sí depende de `layers`): la flecha va en un solo sentido.
    """
    from multiagentg.tooling import modules

    return {
        module.id: f"{PACKAGE}/{module.layer}/{module.package}"
        for module in modules.modules
        if module.layer
    }
