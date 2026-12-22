"""Publica los fallos JUnit de pytest como anotaciones legibles por la API de CI.

No sustituye el exit code de pytest: el workflow ejecuta este lector después,
incluso cuando la prueba falla. Solo usa la biblioteca estándar.
"""

import sys
import xml.etree.ElementTree as ET
from io import TextIOWrapper
from pathlib import Path
from typing import cast


def escape(value: str, *, property_value: bool = False) -> str:
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def _annotations(root: ET.Element) -> list[str]:
    result = []
    for case in root.iter("testcase"):
        for failure in case:
            if failure.tag not in {"failure", "error"}:
                continue
            title = "::".join(
                part for part in (case.get("classname"), case.get("name")) if part
            )
            message = failure.text or failure.get("message", "pytest failed")
            result.append(
                f"::error title={escape(title, property_value=True)}::{escape(message)}"
            )
    return result


def annotations(report: Path) -> list[str]:
    return _annotations(ET.parse(report).getroot())


def _aggregate(root: ET.Element) -> str:
    if root.tag == "testsuite":
        candidates = [root]
    elif root.tag == "testsuites":
        candidates = [root, *root.findall(".//testsuite")]
    else:
        candidates = []
    claves = ("tests", "failures", "errors", "skipped")
    agregados = [
        candidato
        for candidato in candidates
        if all(candidato.get(clave) is not None for clave in claves)
    ]
    if len(agregados) != 1:
        raise ValueError("JUnit aggregate attributes are missing or ambiguous")
    valores = [agregados[0].get(clave) for clave in claves]
    return (
        f"JUnit aggregate: tests={valores[0]} failures={valores[1]} "
        f"errors={valores[2]} skipped={valores[3]}"
    )


def main() -> int:
    # CI annotations are UTF-8, not the console's legacy code page. Preserve
    # the original failure text instead of replacing it or crashing the writer.
    cast(TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8")
    report = Path(sys.argv[1])
    if not report.is_file():
        print("::error::No se generó el informe JUnit; revisar la ejecución de pytest.")
        return 1
    try:
        root = ET.parse(report).getroot()
        agregado = _aggregate(root)
    except ET.ParseError, ValueError:
        print("::error::No se pudo leer el informe JUnit; revisar el XML generado.")
        return 1
    print(agregado)
    for annotation in _annotations(root):
        print(annotation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
