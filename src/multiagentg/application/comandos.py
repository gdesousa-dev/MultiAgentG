"""Comandos custom (/test, /init...): plantillas con $ARGS, shell y @ficheros."""

import re


def sustituir(plantilla: str, args: list) -> str:
    """$ARGUMENTS, $1..$9 (sin I/O)."""
    texto = plantilla.replace("$ARGUMENTS", " ".join(args))
    for i, valor in enumerate(args, start=1):
        texto = texto.replace(f"${i}", valor)
    return texto


def bloques_shell(plantilla: str) -> list:
    """Comandos entre !`...` en orden de aparición."""
    return re.findall(r"!`([^`]+)`", plantilla)


def referencias_fichero(plantilla: str) -> list:
    """Rutas tras @ (hasta espacio o fin)."""
    return re.findall(r"@([A-Za-z0-9_][\w./-]*)", plantilla)


def parsear_frontal(texto: str) -> tuple:
    """(descripcion, agente, modelo, cuerpo) de un .md con frontmatter ---."""
    if not texto.startswith("---"):
        return ("", "", "", texto)
    fin = texto.find("---", 3)
    if fin < 0:
        return ("", "", "", texto)
    cabecera, cuerpo = texto[3:fin], texto[fin + 3 :].lstrip("\n")
    campos = {}
    for linea in cabecera.splitlines():
        if ":" in linea:
            clave, _, valor = linea.partition(":")
            campos[clave.strip()] = valor.strip()
    return (
        campos.get("description", ""),
        campos.get("agent", ""),
        campos.get("model", ""),
        cuerpo,
    )
