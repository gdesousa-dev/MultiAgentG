"""Pool .env: leer, preview enmascarado y fusión sin duplicar claves."""

import os
from pathlib import Path


def escribir_privado(ruta, texto: str) -> None:
    """Escribe `texto` dejando el fichero solo para su dueño (0600 fuera de Windows).

    El pool lleva claves de proveedores y el volcado las repite en claro: nadie
    más que el dueño tiene que poder leerlo, también si el fichero ya existía con
    otros permisos.
    """
    ruta = Path(ruta)
    descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as fichero:
        fichero.write(texto)
    os.chmod(ruta, 0o600)


def leer_env(ruta) -> list:
    """[(clave, valor)] ignorando blancos, comentarios y `export `."""
    pares = []
    try:
        lineas = Path(ruta).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea.lower().startswith("export "):
            linea = linea[7:].strip()
        clave, igual, valor = linea.partition("=")
        clave = clave.strip()
        if not igual or not clave or not clave.replace("_", "").isalnum():
            continue
        valor = valor.strip().strip("'\"")
        pares.append((clave, valor))
    return pares


def vista_previa(pares: list) -> list:
    """Líneas CLAVE=abc*** sin mostrar valores (para confirmar antes)."""
    return [f"{clave}={valor[:3]}***" for clave, valor in pares]


def fusionar(destino, pares: list) -> int:
    """Mezcla en destino: sustituye claves repetidas, añade nuevas.

    Devuelve cuántas claves quedaron. Nunca borra líneas ajenas.
    """
    destino = Path(destino)
    try:
        actuales = destino.read_text(encoding="utf-8").splitlines()
    except OSError:
        actuales = []
    nuevos = dict(pares)
    salida = []
    for linea in actuales:
        desnuda = linea.strip()
        prefijo = (
            desnuda[7:].strip() if desnuda.lower().startswith("export ") else desnuda
        )
        clave = prefijo.partition("=")[0].strip()
        if clave in nuevos:
            salida.append(f"{clave}={nuevos.pop(clave)}")
        else:
            salida.append(linea)
    for clave, valor in nuevos.items():
        salida.append(f"{clave}={valor}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    escribir_privado(destino, "\n".join(salida) + "\n")
    return len(pares)
