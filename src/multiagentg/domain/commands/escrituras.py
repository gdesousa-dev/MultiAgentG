"""Qué ficheros escribe, crea, mueve o borra un comando, leído sin ejecutarlo (P-078).

`analisis` recoge los destinos de las redirecciones (`> f`, `2>> f`, `&> f`). Aquí,
los operandos de los comandos que cambian ficheros sin redirigir nada: `tee`,
`cp`, `mv`, `install`, `ln`, `rsync`, `sed -i`, `dd of=`, `truncate`, `touch`,
`mkdir`, `rm`, `shred`, `curl -o`, `wget -O` y los de PowerShell (`Set-Content`,
`Add-Content`, `Out-File`, `Clear-Content`, `New-Item`, `Tee-Object`,
`Remove-Item`, `Copy-Item`, `Move-Item` y sus alias). La puerta de ejecución les
aplica las reglas `edit` y las rutas protegidas, como a las redirecciones.

Se devuelven las palabras que son el fichero o directorio que se escribe. De un
destino que es un directorio (`cp a b prod/`) se devuelve también el fichero que
caerá dentro (`prod/a`, `prod/b`): una regla `edit prod/*` ve `prod/a`, no `prod`.
Lo que se lee (`cp prod/x copia`, `dd if=`, `touch -r ref`) no se devuelve: es
asunto de las reglas `read`. Un origen de `mv` sí: desaparece.

Lo que no ve, porque el guion está en otro lenguaje o la ruta se arma al
ejecutar: `python -c`, `awk`, `perl -i`, `tar -x`, `unzip`, `find -delete`, una
variable (`cp x $D`, que se marca no literal y la puerta no dispensa) o un `cd`
antes del comando. Bash no se puede cerrar del todo.

Sin efectos: solo lee las palabras que le pasan.
"""

import posixpath
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from multiagentg.domain.commands.analisis import Invocacion, Palabra

__all__ = ["destinos_de_escritura"]

_OPCIONES_DE_DESTINO = ("-t", "--target-directory", "-destination")

#: Las opciones de cada programa que llevan valor, para no tomarlo por un fichero.
_CON_VALOR: Mapping[str, frozenset[str]] = {
    "cp": frozenset({"-t", "--target-directory", "-S", "--suffix"}),
    "mv": frozenset({"-t", "--target-directory", "-S", "--suffix"}),
    "ln": frozenset({"-t", "--target-directory", "-S", "--suffix"}),
    "install": frozenset({"-t", "--target-directory", "-m", "--mode", "-o", "--owner"})
    | {"-g", "--group", "-S", "--suffix"},
    "rsync": frozenset({"-e", "--rsh", "--exclude", "--include", "--filter", "-f"})
    | {"--exclude-from", "--include-from", "--log-file", "--port", "--bwlimit"},
    "touch": frozenset({"-d", "--date", "-t", "-r", "--reference", "--time"}),
    "truncate": frozenset({"-s", "--size", "-r", "--reference"}),
    "mkdir": frozenset({"-m", "--mode"}),
    "shred": frozenset({"-n", "--iterations", "-s", "--size", "--random-source"}),
    "sed": frozenset({"-e", "--expression", "-f", "--file", "-l", "--line-length"}),
    "curl": frozenset({"-o", "--output"}),
    "wget": frozenset({"-O", "--output-document"}),
}
#: Los parámetros de PowerShell que llevan un valor que no es una ruta.
_PS_CON_VALOR = frozenset(
    {"-value", "-encoding", "-itemtype", "-stream", "-width", "-filter", "-include"}
    | {"-exclude", "-credential", "-delimiter", "-inputobject", "-variable"}
    | {"-newname"}
)

_COPIAN = frozenset({"cp", "install", "ln", "rsync", "copy", "copy-item", "cpi"})
_MUEVEN = frozenset({"mv", "move", "move-item", "mi"})
_TODOS_LOS_OPERANDOS = frozenset(
    {"tee", "touch", "truncate", "mkdir", "md", "shred", "unlink"}
    | {"rm", "rmdir", "rd", "del", "erase"}
)
_PS_TODOS_LOS_OPERANDOS = frozenset(
    {"set-content", "add-content", "out-file", "clear-content", "new-item"}
    | {"tee-object", "remove-item", "sc", "ac", "ni", "ri", "clc"}
)
_SALIDA_DE_DESCARGA = {"curl": ("-o", "--output"), "wget": ("-O", "--output-document")}
_MINIMO_DE_ABREVIATURA = 4


@dataclass(frozen=True, slots=True)
class _Partida:
    """Las palabras de un comando separadas en opciones con valor y operandos."""

    operandos: tuple[Palabra, ...]
    valores: Mapping[str, tuple[Palabra, ...]]
    cortas: frozenset[str]
    largas: frozenset[str]

    def valor(self, *nombres: str) -> tuple[Palabra, ...]:
        return tuple(
            palabra for nombre in nombres for palabra in self.valores.get(nombre, ())
        )


def _es_abreviatura(texto: str, completa: str) -> bool:
    """`-Dest` es `-Destination` para PowerShell: sin mayúsculas y abreviado."""
    bajo = texto.lower()
    return len(bajo) >= _MINIMO_DE_ABREVIATURA and completa.startswith(bajo)


def _recortar(palabra: Palabra, desde: int) -> Palabra:
    crudo = palabra.crudo or palabra.texto
    recortado = crudo[desde:] if len(crudo) >= desde else palabra.texto[desde:]
    return Palabra(palabra.texto[desde:], palabra.literal, recortado)


def _partir(
    palabras: tuple[Palabra, ...],
    con_valor: Collection[str],
    *,
    powershell: bool = False,
    cierran: Collection[str] = (),
) -> _Partida:
    """Separa operandos y valores de opciones, sin interpretar el resto.

    En el estilo de PowerShell cada opción es un nombre entero (`-Path`, `-Dest`),
    sin distinguir mayúsculas y aceptando abreviaturas; en el otro, `-abc` son
    tres letras y `--larga[=valor]` una sola opción. Tras `--` todo son operandos.
    Lo que sigue a una letra de `cierran` es su valor pegado (`sed -i.bak`), no
    más letras.
    """
    operandos: list[Palabra] = []
    valores: dict[str, list[Palabra]] = {}
    cortas: set[str] = set()
    largas: set[str] = set()
    i = 0
    solo_operandos = False
    while i < len(palabras):
        palabra = palabras[i]
        texto = palabra.texto
        i += 1
        if solo_operandos or not texto.startswith("-") or texto == "-":
            operandos.append(palabra)
            continue
        if texto == "--":
            solo_operandos = True
            continue
        if powershell:
            nombre = texto.split(":", 1)[0].lower()
            clave = next(
                (c for c in con_valor if nombre == c or _es_abreviatura(nombre, c)),
                None,
            )
            if clave is not None:
                if ":" in texto:
                    valores.setdefault(clave, []).append(
                        _recortar(palabra, len(nombre) + 1)
                    )
                elif i < len(palabras):
                    valores.setdefault(clave, []).append(palabras[i])
                    i += 1
            elif ":" in texto:
                # `-Path:ruta`: el valor va pegado y puede ser una ruta.
                operandos.append(_recortar(palabra, len(nombre) + 1))
            continue
        if texto.startswith("--"):
            nombre, igual, _ = texto.partition("=")
            largas.add(nombre)
            if nombre in con_valor:
                if igual:
                    valores.setdefault(nombre, []).append(
                        _recortar(palabra, len(nombre) + 1)
                    )
                elif i < len(palabras):
                    valores.setdefault(nombre, []).append(palabras[i])
                    i += 1
            continue
        for j, letra in enumerate(texto[1:], start=1):
            cortas.add(letra)
            if letra in cierran:
                break
            if f"-{letra}" in con_valor:
                if j + 1 < len(texto):
                    valores.setdefault(f"-{letra}", []).append(
                        _recortar(palabra, j + 1)
                    )
                elif i < len(palabras):
                    valores.setdefault(f"-{letra}", []).append(palabras[i])
                    i += 1
                break
    return _Partida(
        tuple(operandos),
        {clave: tuple(valor) for clave, valor in valores.items()},
        frozenset(cortas),
        frozenset(largas),
    )


def _nombre(ruta: Palabra) -> str:
    """El último componente de la ruta, sin barra final (vacío si no lo hay)."""
    texto = (ruta.crudo or ruta.texto).replace("\\", "/").rstrip("/")
    return posixpath.basename(texto)


def _dentro_de(carpeta: Palabra, nombre: str, literal: bool) -> Palabra:
    """La palabra del fichero `nombre` dentro de `carpeta`."""
    base = carpeta.texto.rstrip("/\\")
    crudo = (carpeta.crudo or carpeta.texto).rstrip("/\\")
    return Palabra(f"{base}/{nombre}", carpeta.literal and literal, f"{crudo}/{nombre}")


def _es_remoto(ruta: Palabra) -> bool:
    """`host:ruta` o `usuario@host:ruta`, pero no `C:\\ruta`."""
    anfitrion, dos_puntos, _ = ruta.texto.partition(":")
    return bool(dos_puntos) and len(anfitrion) > 1 and "/" not in anfitrion


def _copias(
    programa: str, palabras: tuple[Palabra, ...], *, mueve: bool
) -> tuple[Palabra, ...]:
    """Destino (y lo que cae dentro) de `cp`, `install`, `ln`, `rsync` y `mv`."""
    con_valor = _CON_VALOR.get(programa, _CON_VALOR["cp"])
    powershell = any(
        _es_abreviatura(palabra.texto.split(":", 1)[0], "-destination")
        for palabra in palabras
    )
    partida = _partir(
        palabras,
        con_valor | {"-destination"} if powershell else con_valor,
        powershell=powershell,
    )
    if programa == "install" and (
        "d" in partida.cortas or "--directory" in partida.largas
    ):
        return partida.operandos
    operandos = list(partida.operandos)
    carpetas = partida.valor(*_OPCIONES_DE_DESTINO)
    if carpetas:
        carpeta, fuentes = carpetas[-1], operandos
    elif len(operandos) >= 2:
        carpeta, fuentes = operandos[-1], operandos[:-1]
    else:
        return tuple(operandos) if mueve else ()
    if programa == "rsync" and _es_remoto(carpeta):
        return ()
    destinos = [carpeta]
    destinos.extend(_dentro_de(carpeta, _nombre(f) or "_", f.literal) for f in fuentes)
    if mueve:
        destinos.extend(fuentes)
    return tuple(destinos)


def _sed(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Los ficheros de `sed -i`, que los cambia en su sitio; sin `-i` no escribe."""
    partida = _partir(palabras, _CON_VALOR["sed"], cierran="i")
    en_su_sitio = "i" in partida.cortas or any(
        len(nombre) >= _MINIMO_DE_ABREVIATURA and "--in-place".startswith(nombre)
        for nombre in partida.largas
    )
    if not en_su_sitio:
        return ()
    con_guion_aparte = any(
        nombre in partida.valores for nombre in ("-e", "--expression", "-f", "--file")
    )
    return partida.operandos if con_guion_aparte else partida.operandos[1:]


def _dd(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    return tuple(
        _recortar(palabra, len("of="))
        for palabra in palabras
        if palabra.texto.startswith("of=")
    )


def destinos_de_escritura(invocacion: Invocacion) -> tuple[Palabra, ...]:
    """Las rutas que el comando escribe, crea, mueve o borra (ver el módulo).

    Args:
        invocacion: Un comando simple, con el programa y las palabras ya sin comillas.

    Returns:
        Las palabras de las rutas escritas, y de lo que caerá dentro de un destino
        que es un directorio. Vacío si el programa no escribe, o no se sabe.
    """
    programa = (invocacion.programa or "").lower()
    palabras = invocacion.palabras
    if programa in _COPIAN or programa in _MUEVEN:
        return _copias(programa, palabras, mueve=programa in _MUEVEN)
    if programa == "sed":
        return _sed(palabras)
    if programa == "dd":
        return _dd(palabras)
    if programa in _SALIDA_DE_DESCARGA:
        partida = _partir(palabras, _CON_VALOR[programa])
        return partida.valor(*_SALIDA_DE_DESCARGA[programa])
    if programa in _TODOS_LOS_OPERANDOS:
        return _partir(palabras, _CON_VALOR.get(programa, ())).operandos
    if programa in _PS_TODOS_LOS_OPERANDOS:
        return _partir(palabras, _PS_CON_VALOR, powershell=True).operandos
    return ()
