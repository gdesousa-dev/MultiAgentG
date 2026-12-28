"""Qué ficheros escribe, crea, mueve o borra un comando, leído sin ejecutarlo (P-078).

`analisis` recoge los destinos de las redirecciones (`> f`, `2>> f`, `&> f`). Aquí,
los operandos de los comandos que cambian ficheros sin redirigir nada: `tee`,
`cp`, `mv`, `install`, `ln`, `rsync`, `sed -i`, `dd of=`, `truncate`, `touch`,
`mkdir`, `rm`, `shred`, `curl -o`, `wget -O` y los de PowerShell (`Set-Content`,
`Add-Content`, `Out-File`, `Clear-Content`, `New-Item`, `Tee-Object`,
`Remove-Item`, `Copy-Item`, `Move-Item` y sus alias) y, desde P-091, los que
escriben por dentro: `find -delete` y `-exec` (sus raíces), `tar` extrayendo o
creando, `unzip -d`, `Expand-Archive`/`Compress-Archive`, `perl -i`, `awk -i
inplace`, `patch`, `chmod`/`chown`/`chgrp` y `git checkout|restore|rm|mv`. La
puerta de ejecución les aplica las reglas `edit` y las rutas protegidas, como a
las redirecciones.

Se devuelven las palabras que son el fichero o directorio que se escribe. De un
destino que es un directorio (`cp a b prod/`) se devuelve también el fichero que
caerá dentro (`prod/a`, `prod/b`): una regla `edit prod/*` ve `prod/a`, no `prod`.
Lo que se lee (`cp prod/x copia`, `dd if=`, `touch -r ref`) no se devuelve: es
asunto de las reglas `read`. Un origen de `mv` sí: desaparece.

De `find`, `tar` y `unzip` se devuelve el directorio que se escribe (`find prod
-delete` es `prod`, `tar xf a -C prod` es `prod`, `unzip a -d prod` es `prod`, y
`.` si no dicen otro): una regla `edit prod/*` ve el directorio como lo ve con
`rm -r prod`. Con `-exec`/`-execdir`, las raíces cuentan como destino si el
comando que lanza escribe el `{}` (`-exec sed -i s/a/b/ {} +`). Además, `find …
-delete` se lee como un `rm -r` de sus raíces (`domain.commands.analisis`), así
que una regla `rm *` deny lo niega igual que a `rm`.

Lo que no ve, porque el guion está en otro lenguaje, la ruta se arma al ejecutar
o el fichero no se nombra en el comando: `python -c`, `node -e` y cualquier
intérprete con un guion propio; `git
checkout rama` y `git stash pop`, que reescriben el árbol sin nombrar rutas;
`tar --to-command` o `7z x`; una variable (`cp x $D`, que se marca no literal y
la puerta no dispensa) o un `cd` antes del comando. Bash no se puede cerrar del
todo.

`patch -p1 < cambios.diff` y `git apply` (los ficheros están dentro del diff, que
no se lee; `patch` se ve con un operando, `-o` o `-d`) no devuelven rutas, pero
`escribe_sin_destino` los marca (P-095): la puerta pide confirmar si hay alguna
regla `edit` deny. `git apply --check|--stat|--numstat|--summary` no escriben.
`git am` queda fuera.

Sin efectos: solo lee las palabras que le pasan.
"""

import posixpath
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from multiagentg.domain.commands.analisis import (
    Invocacion,
    Palabra,
    comandos_de_find,
    raices_de_find,
)

__all__ = ["destinos_de_escritura", "escribe_sin_destino"]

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
    "tar": frozenset({"-f", "--file", "-C", "--directory", "-T", "--files-from"})
    | {"-X", "--exclude-from", "--exclude", "-I", "--use-compress-program"}
    | {"--transform", "--xform", "-b", "--blocking-factor", "-L", "--tape-length"}
    | {"-H", "--format", "--owner", "--group", "--mode", "--strip-components"},
    "unzip": frozenset({"-d", "-P"}),
    "perl": frozenset({"-e", "-E", "-I", "-M", "-m", "-x", "-C", "-l"}),
    "awk": frozenset({"-f", "--file", "-v", "--assign", "-F", "--field-separator"})
    | {"-e", "--source", "-E", "--exec", "-i", "--include", "-l", "--load"},
    "patch": frozenset({"-p", "--strip", "-i", "--input", "-o", "--output"})
    | {"-d", "--directory", "-r", "--reject-file", "-B", "--prefix", "-z"}
    | {"--suffix", "-V", "--version-control", "-F", "--fuzz", "-D", "--ifdef"}
    | {"-Y", "--basename-prefix", "-g", "--get"},
    "chmod": frozenset({"--reference"}),
    "chown": frozenset({"--reference", "--from"}),
    "chgrp": frozenset({"--reference"}),
    "git-restore": frozenset({"-s", "--source", "--pathspec-from-file", "--conflict"}),
    "git-mv": frozenset(),
}
#: Los parámetros de PowerShell que llevan un valor que no es una ruta.
_PS_CON_VALOR = frozenset(
    {"-value", "-encoding", "-itemtype", "-stream", "-width", "-filter", "-include"}
    | {"-exclude", "-credential", "-delimiter", "-inputobject", "-variable"}
    | {"-newname"}
)
_PS_ARCHIVO = frozenset(
    {"-path", "-literalpath", "-destinationpath", "-compressionlevel"}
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
_SALIDAS_DE_FIND = frozenset({"-fprint", "-fprint0", "-fprintf", "-fls"})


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


def _punto() -> Palabra:
    return Palabra(".", True)


def _es_unidad(texto: str) -> bool:
    return len(texto) > 2 and texto[1] == ":" and texto[2] in "/\\"


def _bajo(base: Palabra, ruta: Palabra) -> Palabra:
    """`ruta` leída desde el directorio `base` (`-C prod checkout -- x` es `prod/x`)."""
    if ruta.texto.startswith(("/", "~")) or _es_unidad(ruta.texto):
        return ruta
    crudo = (ruta.crudo or ruta.texto).removeprefix("./")
    carpeta = (base.crudo or base.texto).rstrip("/\\")
    return Palabra(
        f"{base.texto.rstrip('/\\')}/{ruta.texto.removeprefix('./')}",
        base.literal and ruta.literal,
        f"{carpeta}/{crudo}",
    )


def _es_largo(partida: _Partida, *completas: str) -> bool:
    return any(
        _es_abreviatura(nombre, completa)
        for nombre in partida.largas
        for completa in completas
    )


def _find(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Las raíces de `find` si borra o lanza un comando que escribe el `{}`; y `-fprint`."""
    escribe = any(palabra.texto == "-delete" for palabra in palabras) or any(
        destino.texto == "{}"
        for hijo in comandos_de_find(palabras)
        for destino in destinos_de_escritura(hijo)
    )
    salidas = tuple(
        palabras[i + 1]
        for i, palabra in enumerate(palabras[:-1])
        if palabra.texto in _SALIDAS_DE_FIND
    )
    return (*raices_de_find(palabras), *salidas) if escribe else salidas


def _tar(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Dónde extrae `tar` (`-C`, o el directorio actual) o el archivo que crea."""
    if palabras and not palabras[0].texto.startswith("-"):
        primera = palabras[0]
        antigua = Palabra(f"-{primera.texto}", primera.literal, f"-{primera.crudo}")
        palabras = (antigua, *palabras[1:])
    partida = _partir(palabras, _CON_VALOR["tar"])
    extrae = "x" in partida.cortas or _es_largo(partida, "--extract", "--get")
    crea = bool(partida.cortas & set("cru")) or _es_largo(
        partida, "--create", "--append", "--update"
    )
    if extrae:
        if "O" in partida.cortas or _es_largo(partida, "--to-stdout"):
            return ()
        return partida.valor("-C", "--directory") or (_punto(),)
    if crea:
        return tuple(a for a in partida.valor("-f", "--file") if a.texto != "-")
    return ()


def _unzip(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """`unzip -d dir` (o el directorio actual) si extrae; listar, probar y `-p` no."""
    partida = _partir(palabras, _CON_VALOR["unzip"])
    if partida.cortas & set("ltpvzZ"):
        return ()
    return partida.valor("-d") or (_punto(),)


def _archivo_de_powershell(
    programa: str, palabras: tuple[Palabra, ...]
) -> tuple[Palabra, ...]:
    """`Expand-Archive -DestinationPath` (o el directorio actual) y `Compress-Archive`."""
    destino = _partir(palabras, _PS_ARCHIVO, powershell=True).valor("-destinationpath")
    if programa == "expand-archive":
        return destino or (_punto(),)
    return destino


def _perl(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Los ficheros de `perl -i` (`-pi -e guion f`, `-i.bak`); sin `-i` no escribe."""
    partida = _partir(palabras, _CON_VALOR["perl"], cierran="i")
    if "i" not in partida.cortas:
        return ()
    con_guion = any(nombre in partida.valores for nombre in ("-e", "-E"))
    return partida.operandos if con_guion else partida.operandos[1:]


_ASIGNACION_DE_AWK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _awk(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Los ficheros de `awk -i inplace` (la extensión de gawk); sin ella no escribe."""
    partida = _partir(palabras, _CON_VALOR["awk"])
    cargadas = partida.valor("-i", "--include")
    if not any(ext.texto.lower().startswith("inplace") for ext in cargadas):
        return ()
    con_guion = any(
        nombre in partida.valores
        for nombre in ("-f", "--file", "-e", "--source", "-E", "--exec")
    )
    ficheros = partida.operandos if con_guion else partida.operandos[1:]
    return tuple(f for f in ficheros if not _ASIGNACION_DE_AWK.match(f.texto))


def _patch(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Lo que `patch` cambia si se ve: el fichero operando, `-o` y `-d`.

    Sin operando (`patch -p1 < cambios.diff`) los ficheros están dentro del diff y
    no se ven (límite del módulo).
    """
    partida = _partir(palabras, _CON_VALOR["patch"])
    if _es_largo(partida, "--dry-run"):
        return ()
    salida = partida.valor("-o", "--output")
    ficheros = salida or partida.operandos[:1]
    carpetas = partida.valor("-d", "--directory")
    if carpetas and not salida:
        ficheros = (carpetas[-1], *(_bajo(carpetas[-1], f) for f in ficheros))
    return (*ficheros, *partida.valor("-r", "--reject-file"))


_OPCIONES_DE_PERMISOS = frozenset("RfcvhHLP")


def _es_opcion_de_permisos(texto: str) -> bool:
    if texto.startswith("--"):
        return True
    return texto.startswith("-") and set(texto[1:]) <= _OPCIONES_DE_PERMISOS


def _permisos(programa: str, palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Los ficheros de `chmod`, `chown` y `chgrp`: lo que sigue al modo o al dueño.

    Un modo como `-x` o `-w` empieza por guion: se distingue de las opciones
    (`-R`, `-f`…) porque sus letras no lo son.
    """
    saltar = 1
    if programa == "chmod":
        modo = next(
            (i for i, p in enumerate(palabras) if not _es_opcion_de_permisos(p.texto)),
            None,
        )
        if modo is not None and palabras[modo].texto.startswith("-"):
            palabras = palabras[:modo] + palabras[modo + 1 :]
            saltar = 0
    partida = _partir(palabras, _CON_VALOR[programa])
    if partida.valor("--reference"):
        return partida.operandos
    return partida.operandos[saltar:]


def _es_ensayo(partida: _Partida) -> bool:
    """`-n` o `--dry-run`: git dice qué haría y no toca nada."""
    return "n" in partida.cortas or "--dry-run" in partida.largas


def _subcomando_de_git(
    palabras: tuple[Palabra, ...],
) -> tuple[list[Palabra], str, tuple[Palabra, ...]] | None:
    """`(bases de -C, subcomando, palabras que le siguen)`; None si no hay subcomando."""
    bases: list[Palabra] = []
    i = 0
    while i < len(palabras):
        texto = palabras[i].texto
        if texto in ("-C", "--work-tree") and i + 1 < len(palabras):
            bases.append(palabras[i + 1])
            i += 2
        elif texto in ("-c", "--git-dir", "--namespace", "--super-prefix"):
            i += 2
        elif texto.startswith("-") and len(texto) > 1:
            i += 1
        else:
            break
    if i >= len(palabras):
        return None
    return bases, palabras[i].texto, palabras[i + 1 :]


def _git(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Las rutas de `git checkout -- rutas`, `git restore`, `git rm` y `git mv` (y `-C dir`).

    `git checkout rama` no nombra rutas: límite del módulo (y `git apply`, ver
    `escribe_sin_destino`).
    `git restore --staged` y `git rm --cached` solo tocan el índice; `-n` y
    `--dry-run` no tocan nada. `git mv` cuenta como `mv`: origen, destino y lo
    que caería dentro si el destino ya es un directorio (no se sabe desde aquí).
    `--pathspec-from-file` lee las rutas de un fichero: límite, como en `restore`.
    """
    llamada = _subcomando_de_git(palabras)
    if llamada is None:
        return ()
    bases, subcomando, resto = llamada
    if subcomando == "checkout":
        rutas = next(
            (resto[j + 1 :] for j, p in enumerate(resto) if p.texto == "--"), ()
        )
    elif subcomando == "restore":
        partida = _partir(resto, _CON_VALOR["git-restore"])
        solo_indice = ("S" in partida.cortas or "--staged" in partida.largas) and not (
            "W" in partida.cortas or "--worktree" in partida.largas
        )
        rutas = () if solo_indice else partida.operandos
    elif subcomando == "rm":
        partida = _partir(resto, ())
        solo_indice = "--cached" in partida.largas or _es_ensayo(partida)
        rutas = () if solo_indice else partida.operandos
    elif subcomando == "mv":
        rutas = (
            ()
            if _es_ensayo(_partir(resto, ()))
            else _copias("git-mv", resto, mueve=True)
        )
    else:
        return ()
    for base in reversed(bases):
        rutas = tuple(_bajo(base, ruta) for ruta in rutas)
    return rutas


_SOLO_INFORMAN = ("--check", "--stat", "--numstat", "--summary")
_APPLY_CON_VALOR = frozenset({"-p", "--directory", "--exclude", "--include"})
_APPLY_CON_VALOR |= {"--whitespace"}


def _patch_sin_destino(palabras: tuple[Palabra, ...]) -> bool:
    """`patch` que escribe sin operando, `-o` ni `-d`: los ficheros van en el diff."""
    partida = _partir(palabras, _CON_VALOR["patch"])
    if _es_largo(partida, "--dry-run"):
        return False
    return not (
        partida.operandos or partida.valor("-o", "--output", "-d", "--directory")
    )


def _apply_escribe(palabras: tuple[Palabra, ...]) -> bool:
    """`git apply` que toca ficheros: no solo `--check`, `--stat`, `--numstat` o `--summary`."""
    llamada = _subcomando_de_git(palabras)
    if llamada is None or llamada[1] != "apply":
        return False
    partida = _partir(llamada[2], _APPLY_CON_VALOR)
    if _es_largo(partida, "--apply"):
        return True
    return not _es_largo(partida, *_SOLO_INFORMAN)


def escribe_sin_destino(invocacion: Invocacion) -> bool:
    """True si el comando escribe ficheros que solo nombra un diff que no se lee (P-095).

    `patch -p1 < cambios.diff`, `patch -i cambios.diff` y `git apply …` (con o sin
    `-C dir`): los ficheros están dentro del diff. `patch` con operando, `-o` o
    `-d`, `--dry-run`, y `git apply --check|--stat|--numstat|--summary` sin
    `--apply` no entran: se ven o no escriben.
    """
    programa = (invocacion.programa or "").lower()
    if programa == "patch":
        return _patch_sin_destino(invocacion.palabras)
    return programa == "git" and _apply_escribe(invocacion.palabras)


#: The programs that unpack or pack an archive.
_ARCHIVAN = frozenset({"tar", "unzip", "expand-archive", "compress-archive"})


def destinos_de_copia(invocacion: Invocacion) -> tuple[Palabra, ...]:
    """What a copy, move or archive command writes; nothing for other programs."""
    programa = (invocacion.programa or "").lower()
    if programa in _COPIAN | _MUEVEN | _ARCHIVAN:
        return destinos_de_escritura(invocacion)
    return ()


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
    if programa == "find":
        return _find(palabras)
    if programa == "tar":
        return _tar(palabras)
    if programa == "unzip":
        return _unzip(palabras)
    if programa in ("expand-archive", "compress-archive"):
        return _archivo_de_powershell(programa, palabras)
    if programa == "perl":
        return _perl(palabras)
    if programa in ("awk", "gawk"):
        return _awk(palabras)
    if programa == "patch":
        return _patch(palabras)
    if programa in ("chmod", "chown", "chgrp"):
        return _permisos(programa, palabras)
    if programa == "git":
        return _git(palabras)
    if programa in _SALIDA_DE_DESCARGA:
        partida = _partir(palabras, _CON_VALOR[programa])
        return partida.valor(*_SALIDA_DE_DESCARGA[programa])
    if programa in _TODOS_LOS_OPERANDOS:
        return _partir(palabras, _CON_VALOR.get(programa, ())).operandos
    if programa in _PS_TODOS_LOS_OPERANDOS:
        return _partir(palabras, _PS_CON_VALOR, powershell=True).operandos
    return ()
