"""Puerta de CI: el árbol versionado no dice que algo sea copia de otro proyecto.

Recorre los ficheros que git rastrea y falla, con fichero y línea, si encuentra
alguno de los términos de la lista. Excepciones (legales o de datos): el código
de terceros que se redistribuye conserva su aviso de copyright y su licencia.

Uso: python scripts/gate_origenes.py [raíz]   (por defecto, la del repositorio)
"""

import re
import subprocess
import sys
from pathlib import Path

# Sin distinguir mayúsculas.
TERMINOS = (
    r"donante",
    r"donor",
    r"\btallad[oa]",
    r"talla\.py",
    r"analiza\.py",
    r"cut_chip",
    r"mide_c11",
    r"free[-_ ]?claude",
    r"\bFCC\b",
    r"petrolero",
    r"adaptad[oa] d",
    r"\badapted from",
    r"\bported from",
    r"copiad[oa] de",
    r"inspirad[oa]",
    r"\bchips?\b",
    r"ATTRIBUTION",
)
# Distinguiendo mayúsculas: la marca, no los identificadores (`import openhands`)
# ni los nombres de agentes externos que `mag doctor` detecta (`opencode`, `cline`).
MARCAS = r"OpenHands|Open Hands|OpenCode|Cline"

INSENSIBLE = re.compile("|".join(TERMINOS), re.IGNORECASE)
SENSIBLE = re.compile(MARCAS)

# Carpetas exentas (prefijo) y ficheros exentos (ruta exacta).
CARPETAS_EXENTAS = (
    "vendor/",
    "LICENSES/",
    "src/multiagentg/application/repomap/queries/",
)
FICHEROS_EXENTOS = {
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "scripts/gate_origenes.py",
}


def rastreados(raiz: Path) -> list[str]:
    salida = subprocess.run(
        ["git", "-C", str(raiz), "ls-files", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    return [p.decode("utf-8") for p in salida.split(b"\0") if p]


# Código propio que vive bajo `vendor/` (las pantallas de MultiAgentG en el
# canvas y el soporte de sus tests): no es de terceros y no está exento.
PREFIJOS_PROPIOS_EN_VENDOR = ("vendor/agent-canvas/src/routes/mag-",)
FICHEROS_PROPIOS_EN_VENDOR = {
    "vendor/agent-canvas/vitest.setup.ts",
    "vendor/agent-canvas/__mocks__/zustand.ts",
    "vendor/agent-canvas/test-utils.tsx",
}


def exento(ruta: str) -> bool:
    if ruta in FICHEROS_PROPIOS_EN_VENDOR or ruta.startswith(
        PREFIJOS_PROPIOS_EN_VENDOR
    ):
        return False
    return ruta in FICHEROS_EXENTOS or ruta.startswith(CARPETAS_EXENTAS)


def buscar(raiz: Path) -> list[str]:
    hallazgos = []
    for ruta in rastreados(raiz):
        if exento(ruta):
            continue
        try:
            crudo = (raiz / ruta).read_bytes()
        except OSError:
            continue
        if b"\0" in crudo[:8192]:
            continue
        texto = crudo.decode("utf-8", errors="replace")
        for numero, linea in enumerate(texto.splitlines(), start=1):
            if INSENSIBLE.search(linea) or SENSIBLE.search(linea):
                hallazgos.append(f"{ruta}:{numero}: {linea.strip()[:120]}")
    return hallazgos


def main(argv: list[str]) -> int:
    raiz = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    hallazgos = buscar(raiz)
    for hallazgo in hallazgos:
        print(hallazgo)
    if hallazgos:
        print(
            f"\n{len(hallazgos)} referencias de origen. El repositorio no dice que algo "
            "sea copia de otro proyecto: reescribe o borra el texto (solo los avisos de "
            "copyright y licencias de terceros pueden nombrar su origen)."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
