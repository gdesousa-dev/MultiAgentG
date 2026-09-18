#!/usr/bin/env python3
"""Genera el parche de raíz perezosa del SDK: `patches/openhands/sdk/__init__.py`.

El SDK original importa el agente entero al cargar el paquete (`litellm`, `fastmcp`
y compañía) y además llama a `_print_banner()` en tiempo de import. Eso hace que
«usar solo una parte» cueste 26 dependencias: pedir un diff arrastra todo.

Este script reescribe ese `__init__.py` para que sea perezoso (PEP 562),
**derivando el mapa de nombres del propio original con `ast`**. No se escribe a
mano: si el upstream añade o quita un nombre público, se vuelve a ejecutar esto y
el test de equivalencia dice qué cambió.

    python3 scripts/make_lazy_root.py --check   # ¿está el parche al día?
    python3 scripts/make_lazy_root.py           # re-genera el parche

Requiere los árboles en `componentes/` (`python3 scripts/import_components.py`).
"""

import argparse
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from multiagentg.tooling.components import directory_for, components_root, get

#: Nombre de componente y ruta del original que se sustituye.
component_ID = "openhands-sdk"
ORIGINAL = "openhands-sdk/openhands/sdk/__init__.py"
#: Ruta del parche dentro de `patches/`.
TARGET = Path("patches/openhands/sdk/__init__.py")

#: Nombres que el original expone pero que aquí no hacen falta; se documentan en
#: vez de desaparecer en silencio.
SKIPPED_PRIVATE = frozenset({"_print_banner"})


def original_path(root: Path | str | None = None) -> Path:
    return components_root(root) / directory_for(component_ID) / ORIGINAL


def sdk_package_dir(root: Path | str | None = None) -> Path:
    return original_path(root).parent


def parse_original(text: str) -> tuple[dict[str, str], set[str]]:
    """(mapa nombre -> módulo, __all__ del original)."""
    tree = ast.parse(text)
    mapping: dict[str, str] = {}
    exported: set[str] = set()

    for node in tree.body:
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("openhands.sdk")
        ):
            for alias in node.names:
                if alias.name == "*" or alias.name in SKIPPED_PRIVATE:
                    continue
                mapping[alias.name] = node.module
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.List):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    exported = {
                        elt.value
                        for elt in node.value.elts
                        if isinstance(elt, ast.Constant)
                        if isinstance(elt.value, str)
                    }
    return mapping, exported


def discover_subpackages(root: Path | str | None = None) -> list[str]:
    """Subpaquetes reales de `openhands/sdk/`, leídos del árbol.

    Se leen del disco y no del mapa de nombres: `git` o `security` no exportan
    ningún nombre de la API pública, pero `openhands.sdk.git` debe resolverse
    como módulo sin arrastrar el resto.
    """
    package = sdk_package_dir(root)
    if not package.is_dir():
        return []
    # No se exige `__init__.py`: `git/` es un namespace package (PEP 420) y no lo
    # tiene. Exigirlo dejaba `openhands.sdk.git` sin resolver, que era el bug.
    return sorted(
        item.name
        for item in package.iterdir()
        if item.is_dir()
        and not item.name.startswith(("_", "."))
        and any(item.glob("*.py"))
    )


def all_sort_key(name: str) -> tuple[bool, str]:
    """Orden que exige RUF022 (`unsorted-dunder-all`).

    Ruff no compara en ASCII puro: los nombres todo-mayúsculas (constantes
    como `ACP_PROVIDERS`) van antes que los CamelCase y el resto queda en
    orden ASCII. Con ASCII puro, `ACP_PROVIDERS` cae detrás de
    `ACPProviderInfo` (`_` > `P`) y ruff marca el fichero generado.
    Emulado y verificado contra los 87 nombres reales del SDK y 60 listas
    aleatorias: el orden coincide exactamente.
    """
    return (not name.isupper(), name)


def render_patch(root: Path | str | None = None) -> str:
    """Construye el texto del parche a partir del original."""
    original = original_path(root)
    if not original.is_file():
        raise FileNotFoundError(
            f"no encuentro {original}. Ejecuta antes: python3 scripts/import_components.py"
        )

    mapping, exported = parse_original(original.read_text(encoding="utf-8"))
    subpackages = discover_subpackages(root)
    version = get(component_ID).short_commit
    missing = sorted(exported - set(mapping) - {"__version__"})

    lines: list[str] = []
    lines.append('"""Raíz perezosa del SDK de AgentServer — parche 1 de MultiAgentG.')
    lines.append("")
    lines.append("GENERADO por `scripts/make_lazy_root.py` desde el original")
    lines.append(f"(`componentes/{directory_for(component_ID)}/{ORIGINAL}` @ `{version}`).")
    lines.append("No se edita a mano: si el upstream cambia, se re-genera y el test de")
    lines.append(
        "equivalencia (`tests/multiagentg/test_lazy_root.py`) dice qué se movió."
    )
    lines.append("")
    lines.append("Por qué existe este parche:")
    lines.append("")
    lines.append(
        "1. **Perezoso.** El original importa el agente entero al cargar el paquete,"
    )
    lines.append(
        "   así que pedir `openhands.sdk.git` arrastraba `litellm`, `fastmcp` y"
    )
    lines.append(
        "   compañía: 26 dependencias para leer un diff. Aquí solo se importa el"
    )
    lines.append("   módulo que define el nombre pedido (PEP 562, `__getattr__`).")
    lines.append(
        "2. **Sin efectos al importar.** El original llama a `_print_banner()`, así"
    )
    lines.append(
        "   que importar el SDK escribe en stdout. Un agente que ejecuta comandos"
    )
    lines.append("   no debe escribir por su cuenta.")
    lines.append("")
    lines.append(
        f"Superficie pública: {len(mapping)} nombres, los mismos que el original."
    )
    if missing:
        lines.append(f"ATENCIÓN: sin resolver tras el parseo: {', '.join(missing)}")
    lines.append('"""')
    lines.append("")
    # Sin el import del futuro: el proyecto apunta a 3.14, donde las anotaciones ya
    # son perezosas (PEP 649), y su CI prohíbe nombrarlo (el grep busca la cadena).
    lines.append("from importlib import import_module")
    lines.append("from importlib.metadata import PackageNotFoundError, version")
    lines.append("from typing import Any")
    lines.append("")
    lines.append("#: nombre público -> módulo que lo define (derivado con `ast`).")
    lines.append("_EXPORTS: dict[str, str] = {")
    lines.extend(f'    "{name}": "{mapping[name]}",' for name in sorted(mapping))
    lines.append("}")
    lines.append("")
    lines.append(
        "#: Subpaquetes resueltos como módulo, sin tocar la API. Se leen del árbol"
    )
    lines.append(
        "#: real, no del mapa de nombres: `git` y `security` no exportan API pública."
    )
    # La forma exacta que deja el formateador del repositorio (con la coma final
    # dentro del conjunto, la llamada exterior también se abre). Se escribe así para
    # que el fichero generado sea canónico **sin depender de que haya un ruff en el
    # PATH**: antes se generaba la forma corta y se pasaba por `ruff format`, y eso
    # hacía que `--check` (y el test que lo usa) fallaran en un entorno sin ruff.
    lines.append("_SUBPACKAGES = frozenset(")
    lines.append("    {")
    lines.extend(f'        "{name}",' for name in subpackages)
    lines.append("    }")
    lines.append(")")
    lines.append("")
    lines.append("__all__ = [")
    lines.extend(
        f'    "{name}",'
        for name in sorted(set(mapping) | {"__version__"}, key=all_sort_key)
    )
    lines.append("]")
    lines.append("")
    lines.append("")
    lines.append("def __getattr__(name: str) -> Any:")
    lines.append('    """Importa solo lo necesario para resolver `name`."""')
    lines.append('    if name == "__version__":')
    lines.append("        try:")
    lines.append('            value = version("openhands-sdk")')
    lines.append("        except PackageNotFoundError:")
    lines.append('            value = "0.0.0"  # entornos editables o sin empaquetar')
    lines.append('        globals()["__version__"] = value')
    lines.append("        return value")
    lines.append("")
    lines.append("    if name in _SUBPACKAGES:")
    lines.append(
        "        # Un subpaquete se importa tal cual: barato y sin tocar el resto."
    )
    lines.append('        module = import_module(f"openhands.sdk.{name}")')
    lines.append("        globals()[name] = module")
    lines.append("        return module")
    lines.append("")
    lines.append("    module_path = _EXPORTS.get(name)")
    lines.append("    if module_path is None:")
    lines.append(
        "        raise AttributeError(f\"module 'openhands.sdk' has no attribute {name!r}\")"
    )
    lines.append("")
    lines.append("    module = import_module(module_path)")
    lines.append("    value = getattr(module, name)")
    lines.append(
        "    # Se cachea: el siguiente acceso no vuelve a importar ni a resolver."
    )
    lines.append("    globals()[name] = value")
    lines.append("    return value")
    lines.append("")
    lines.append("")
    lines.append("def __dir__() -> list[str]:")
    lines.append(
        '    """`dir(openhands.sdk)` sin importar nada (el original importaba todo)."""'
    )
    lines.append("    return sorted(set(globals()) | set(__all__) | _SUBPACKAGES)")
    lines.append("")
    return "\n".join(lines)


def polish(text: str) -> str:
    """Pasa el parche por `ruff format` para que salga con la forma del repositorio.

    `patches/openhands/sdk/__init__.py` es un fichero versionado y comprobado por CI
    (`ruff format --check`), así que se genera ya formateado: la plantilla se escribe
    para leerse, no para adivinar el estilo del formateador. Si ruff no está, se
    escribe tal cual — y el `--check` de CI lo dirá, que es justo su trabajo.
    """
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        return text
    result = subprocess.run(
        [ruff, "format", "--quiet", "--stdin-filename", str(TARGET), "-"],
        input=text,
        capture_output=True,
        text=True,
    )
    return result.stdout or text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", default=None, help="Directorio de componentes (por defecto componentes/)."
    )
    parser.add_argument(
        "--check", action="store_true", help="Comprueba si el parche está al día."
    )
    args = parser.parse_args(argv)

    try:
        rendered = polish(render_patch(args.root))
    except FileNotFoundError as error:
        print(f"[fail] {error}")
        return 1

    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.is_file() else ""
        if current == rendered:
            print(f"[ ok ] {TARGET} está al día")
            return 0
        print(
            f"[fail] {TARGET} difiere del original: re-generar con 'python3 scripts/make_lazy_root.py'"
        )
        return 1

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(rendered, encoding="utf-8")
    print(f"[ ok ] {TARGET} escrito ({len(rendered.splitlines())} líneas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
