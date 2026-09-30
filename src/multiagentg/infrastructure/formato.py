"""Formato automático adaptable al lenguaje (ruff, prettier, rustfmt, gofmt).

Solo corre lo instalado; lo ausente se reporta como saltado, no falla.
"""

import shutil
import subprocess
from pathlib import Path

IGNORADOS = {
    ".git",
    ".venv",
    "node_modules",
    "vendor",
    "__pycache__",
    "build",
    "dist",
    ".mag-worktrees",
}

HERRAMIENTAS = (
    (".py", "ruff", ["format"]),
    (".js", "prettier", ["--write"]),
    (".jsx", "prettier", ["--write"]),
    (".ts", "prettier", ["--write"]),
    (".tsx", "prettier", ["--write"]),
    (".json", "prettier", ["--write"]),
    (".rs", "rustfmt", []),
    (".go", "gofmt", ["-w"]),
)

# Modo solo-lectura de cada herramienta. gofmt no tiene uno con código de
# salida (-l lista y sale 0), así que en `check` se salta en vez de escribir.
CHECK = {
    "ruff": ["format", "--check"],
    "prettier": ["--check"],
    "rustfmt": ["--check"],
}


def _binario(nombre: str):
    """En PATH o junto al intérprete (venv); None si no existe."""
    hallado = shutil.which(nombre)
    if hallado:
        return hallado
    import sys

    carpeta = Path(sys.executable).parent
    for candidato in (
        carpeta / nombre,
        carpeta / (nombre + ".exe"),
        carpeta / "bin" / nombre,
    ):
        if candidato.is_file():
            return str(candidato)
    return None


def herramienta_para(ruta: Path):
    """(binario, args) o None si no hay formateador para esa extensión."""
    sufijo = ruta.suffix.lower()
    for ext, binario, args in HERRAMIENTAS:
        if sufijo != ext:
            continue
        ruta_bin = _binario(binario)
        if ruta_bin is None:
            continue
        if binario == "prettier" and not shutil.which("node"):
            continue
        return ruta_bin, args
    return None


def formatear(ruta, check: bool = False) -> tuple:
    """(estado, detalle): ok | cambiado | saltado | error."""
    ruta = Path(ruta)
    hallada = herramienta_para(ruta)
    if hallada is None:
        return ("saltado", "sin formateador")
    binario, args = hallada
    if check:
        args = CHECK.get(Path(binario).stem.lower())
        if args is None:
            return ("saltado", "sin modo --check")
    comando = [binario, *args, str(ruta)]
    try:
        salido = subprocess.run(
            comando, capture_output=True, text=True, check=False, timeout=120
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ("error", str(exc))
    if salido.returncode != 0:
        if check and salido.returncode == 1:
            return ("cambiado", "pendiente de formato")
        return ("error", (salido.stderr or "").strip()[:200] or "falló")
    if check:
        return ("ok", "formateado")
    return ("cambiado", "formateado")


def paseo(raiz, check: bool = False) -> list:
    """Recorre el repo y formatea lo soportado (sin basura)."""
    resultados = []
    for ruta in sorted(Path(raiz).rglob("*")):
        if not ruta.is_file():
            continue
        if any(parte in IGNORADOS for parte in ruta.parts):
            continue
        if herramienta_para(ruta) is None:
            continue
        estado, detalle = formatear(ruta, check=check)
        resultados.append((str(ruta), estado, detalle))
    return resultados
