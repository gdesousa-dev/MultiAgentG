"""Where a plugin is found without being declared, and what a link may reach.

Two folders are looked at, and only their immediate children, which are plugin
folders and direct files (`SUFIJOS_DIRECTOS`): the plugins folder of the product
(`config.carpeta`) and `.opencode/plugins/` of the project the caller names. The second one is content of a repository, so this module
treats every name and every link in it as data somebody else wrote:

- finding is not permission. What comes out of here is a name and a folder; the
  hooks of a found plugin are refused by the gate until `plugins.toml` declares
  them (`registro`);
- a link is followed by hand, one step at a time, and only while it stays inside
  the folder it was found in (`destino_dentro`). Asking the system to resolve it
  would already touch the other end, which on Windows can be another machine;
- the spelling is exact also on a filesystem that ignores the case, so the same
  project gives the same plugins on every platform.

Nothing here opens a file, loads a plugin or knows what a manifest is.

Layer: infrastructure (2). It imports nothing of the product.
"""

import os
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

#: The folder of a project that is discovered, component by component.
CARPETA_DE_PROYECTO = (".opencode", "plugins")

#: The files of a root that are a plugin by themselves, in the order they are
#: found under one name. The case counts, and nothing else is a plugin.
SUFIJOS_DIRECTOS = (".js", ".ts")

#: Links followed for one path at most. A cycle ends here, and it is refused.
TOPE_DE_ENLACES = 40

#: Files and folders looked at in one plugin at most. The folder is somebody
#: else's, so its size is not a reason to keep a read waiting.
TOPE_DE_ENTRADAS = 20_000

#: Why a discovered folder is not read when a link takes it somewhere else. It
#: does not say where: the other end is not this product's to name.
ENLACE_FUERA = (
    "un enlace sale de la carpeta en la que se ha descubierto: no se lee nada "
    "de lo que hay al otro lado"
)


#: Why a folder that became a link after it was found is not read.
CAMBIADA = (
    "ha pasado a ser un enlace mientras se leían los plugins: no se sigue hasta "
    "la próxima lectura"
)


@dataclass(frozen=True, slots=True)
class Raiz:
    """One discovery folder. `ruta` is None when a link takes it out of its project."""

    ruta: Path | None


@dataclass(frozen=True, slots=True)
class Hallazgo:
    """One child of a root, before anything about it is decided.

    `nombre` is the one of the folder, or the one of a direct file without its
    suffix, and then `fichero` is True. `ruta` is where it was found and
    `destino` what it really is, with every link followed; None when a link
    leaves the root, and then nobody has looked at what is on the other side.
    """

    nombre: str
    ruta: Path
    destino: Path | None
    fichero: bool = False


def legible(texto: str) -> str:
    """`texto` with what cannot be printed escaped, so it stays on its line."""
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
        for c in texto
    )


def es_enlace(ruta: Path) -> bool:
    """True for a symbolic link and for a Windows junction."""
    return ruta.is_symlink() or ruta.is_junction()


def destino_dentro(ruta: Path, raiz: Path) -> Path | None:
    """The folder or file `ruta` really is, or None if a link leaves `raiz`.

    `raiz` is already resolved and `ruta` is written under it. Each component is
    looked at only after the previous ones are known to be inside, and a `..` is
    applied to where the path really is and not to its text: `enlace/..` is the
    parent of what the link points at. Leaving is refused even if the path comes
    back in later.
    """
    actual = raiz
    pendientes = list(ruta.relative_to(raiz).parts)
    enlaces = 0
    while pendientes:
        parte = pendientes.pop(0)
        if parte == "..":
            if actual == raiz:
                return None
            actual = actual.parent
            continue
        siguiente = actual / parte
        if not es_enlace(siguiente):
            actual = siguiente
            continue
        enlaces += 1
        if enlaces > TOPE_DE_ENLACES:
            return None
        try:
            objetivo = Path(_sin_prefijo(os.readlink(siguiente)))
        except OSError:
            return None
        if objetivo.anchor:
            if not objetivo.is_relative_to(raiz):
                return None
            actual = raiz
            objetivo = objetivo.relative_to(raiz)
        # On Windows `:` names a hidden stream of a file, not a file.
        if sys.platform == "win32" and any(":" in p for p in objetivo.parts):
            return None
        pendientes = [*objetivo.parts, *pendientes]
    return actual


def _sin_prefijo(objetivo: str) -> str:
    """A link target without the `\\\\?\\` Windows writes before a local path."""
    if objetivo.startswith("\\\\?\\") and objetivo[5:6] == ":":
        return objetivo[4:]
    return objetivo


#: The codes of Windows that say there is no such name: no file, no path, a name
#: that cannot be one, and a file where a folder was.
SIN_NOMBRE = (2, 3, 123, 267)


def _hijo_exacto(base: Path, nombre: str) -> Path | None:
    """The child of `base` spelled exactly `nombre`, without listing its siblings."""
    ruta = base / nombre
    try:
        if not os.path.lexists(ruta) or _nombre_en_disco(ruta) != nombre:
            return None
    except OSError:  # a folder that cannot be listed names nothing
        return None
    return ruta


def _nombre_en_disco(ruta: Path) -> str:
    """The name the parent folder has for `ruta`, or '' when it has none.

    Windows finds a name in any case, so it is asked for the entry it found: the
    entry of a link is the link's, and nothing is followed to read it. The usual
    volume of macOS does too, so there the parent folder is listed; the two
    forms of an accented letter are one name, as that volume has it. Elsewhere
    the name that was found is the name that was asked for. A folder that cannot
    be asked is an `OSError`, not a name that is missing.
    """
    if sys.platform == "darwin":
        nombre = unicodedata.normalize("NFC", ruta.name)
        for hijo in os.listdir(ruta.parent):
            if unicodedata.normalize("NFC", hijo) == nombre:
                return ruta.name
        return ""
    if sys.platform != "win32":
        return ruta.name
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.FindFirstFileW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.WIN32_FIND_DATAW),
    ]
    kernel32.FindFirstFileW.restype = wintypes.HANDLE
    kernel32.FindClose.argtypes = [wintypes.HANDLE]
    datos = wintypes.WIN32_FIND_DATAW()
    manija = kernel32.FindFirstFileW(str(ruta), ctypes.byref(datos))
    if manija == wintypes.HANDLE(-1).value:
        codigo = ctypes.get_last_error()
        if codigo in SIN_NOMBRE:
            return ""
        raise ctypes.WinError(codigo)
    kernel32.FindClose(manija)
    return datos.cFileName


def escrita_asi(ruta: Path, raiz: Path) -> bool:
    """True if every component of `ruta` under `raiz` is spelled as on disk.

    Windows and macOS can answer False for a path that opens: both ignore the
    case, and Windows a final dot too. The links on the way are followed, so `destino_dentro` goes
    first.
    """
    actual = raiz
    for parte in ruta.relative_to(raiz).parts:
        actual = actual / parte
        if _nombre_en_disco(actual) != parte:
            return False
    return True


def raiz_global(carpeta: Path, exacta: bool) -> Raiz | None:
    """The plugins folder of the product, or None when there is none.

    It is the owner's own configuration, so a link in its place is followed.
    `exacta` asks for the exact spelling of its last component: it is for the
    default folder, whose name is the product's and not the owner's.
    """
    if exacta and _hijo_exacto(carpeta.parent, carpeta.name) is None:
        return None
    resuelta = carpeta.expanduser().resolve()
    return Raiz(resuelta) if resuelta.is_dir() else None


def raiz_de_proyecto(cwd: Path | str | None) -> Raiz | None:
    """`.opencode/plugins/` of the project `cwd`, or None when there is none.

    A path that is not absolute names no project: resolving it would put the
    directory of this process in its place, which nobody asked for.
    """
    if cwd is None or not Path(cwd).is_absolute():
        return None
    proyecto = Path(cwd).resolve()
    actual = proyecto
    for parte in CARPETA_DE_PROYECTO:
        hijo = _hijo_exacto(actual, parte)
        if hijo is None:
            return None
        destino = destino_dentro(hijo, proyecto)
        if destino is None:
            return Raiz(None)
        actual = destino
    return Raiz(actual) if actual.is_dir() else None


def listar(raiz: Path) -> tuple[Hallazgo, ...]:
    """The plugins among the children of `raiz`, by name and then by entry name.

    Two of them can have one name (`foo/`, `foo.js`, `foo.ts`): they come out
    together, in that order, and the caller decides. No file is opened.
    """
    try:
        nombres = os.listdir(raiz)
    except OSError:
        return ()
    hallazgos = (_hallazgo(raiz, raiz / nombre) for nombre in nombres)
    return tuple(
        sorted(
            (h for h in hallazgos if h is not None),
            key=lambda h: (h.nombre, h.ruta.name),
        )
    )


def buscar(raiz: Path, nombre: str) -> Hallazgo | None:
    """The first child of `raiz` called exactly `nombre`; no sibling is listed.

    `nombre` is a validated plugin name, so it cannot carry a separator.
    """
    for sufijo in ("", *SUFIJOS_DIRECTOS):
        ruta = _hijo_exacto(raiz, nombre + sufijo)
        hallazgo = None if ruta is None else _hallazgo(raiz, ruta)
        if hallazgo is not None and hallazgo.nombre == nombre:
            return hallazgo
    return None


def _hallazgo(raiz: Path, ruta: Path) -> Hallazgo | None:
    nombre, sufijo = os.path.splitext(ruta.name)
    directo = sufijo in SUFIJOS_DIRECTOS
    destino = destino_dentro(ruta, raiz)
    if destino is None:
        # What is on the other side is not known, so the name decides what it is.
        return Hallazgo(nombre if directo else ruta.name, ruta, None, directo)
    if destino == raiz:
        return Hallazgo(ruta.name, ruta, None)
    if destino.is_dir():
        return Hallazgo(ruta.name, ruta, destino)
    if directo and destino.is_file():
        return Hallazgo(nombre, ruta, destino, True)
    return None


def impedimento(carpeta: Path, raiz: Path) -> str:
    """Why `carpeta` must not be read, or ''.

    Either some link leaves `raiz`, or there is more than can be checked, or
    `carpeta` is no longer the real folder that was found: it was resolved when
    the read began, and the plugins before it took their time to load.

    The loader opens the files of a plugin by name and follows what it finds, so
    a `skills/` that is a link reads whatever it points at. What a link inside
    the root reaches is walked too: it may hold the link that leaves. Each real
    folder is walked once, however many links lead to it.
    """
    if destino_dentro(carpeta, raiz) != carpeta:
        return CAMBIADA
    if not carpeta.is_dir():  # a direct file has nothing inside to walk
        return ""
    vistas = {carpeta}
    pendientes = [carpeta]
    contadas = 0
    while pendientes:
        try:
            entradas = os.scandir(pendientes.pop())
        except OSError:  # pragma: no cover — a folder nobody can list, nor load
            continue
        with entradas:
            for entrada in entradas:
                contadas += 1
                if contadas > TOPE_DE_ENTRADAS:
                    return (
                        f"tiene más de {TOPE_DE_ENTRADAS} entradas: no se lee sin "
                        "declararlo en plugins.toml"
                    )
                destino = Path(entrada.path)
                if entrada.is_symlink() or entrada.is_junction():
                    dentro = destino_dentro(destino, raiz)
                    if dentro is None:
                        return ENLACE_FUERA
                    if not dentro.is_dir():
                        continue
                    destino = dentro
                elif not entrada.is_dir(follow_symlinks=False):
                    continue
                if destino not in vistas:
                    vistas.add(destino)
                    pendientes.append(destino)
    return ""
