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


def annotations(report: Path) -> list[str]:
    root = ET.parse(report).getroot()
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


def main() -> int:
    # CI annotations are UTF-8, not the console's legacy code page. Preserve
    # the original failure text instead of replacing it or crashing the writer.
    cast(TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8")
    report = Path(sys.argv[1])
    if not report.is_file():
        print("::error::No se generó el informe JUnit; revisar la ejecución de pytest.")
        return 1
    for annotation in annotations(report):
        print(annotation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
