"""Reload on change: the plugin that follows its declaration on disk (K-7).

This package loads a plugin from its folder (`cargador`) and asks the gate
about it (`puerta`), on every read: what it did NOT do is notice that the
folder had moved on. A developer iterating on a local plugin —one more hook, a
command corrected, a version bumped— had to restart the server for the product
to see it, because whatever was read was what ran until the next boot.

This module adds exactly that, and nothing else: a registry of what was loaded
with the fingerprint of the declaration it was read from, so the next read
answers what the disk says NOW. Three rules, in order:

- the fingerprint decides. It is the plugin's own declaration as the disk saw
  it —the path, the size and the modification time of each of its files— and
  nothing else: with the same fingerprint the loaded plugin still is the one on
  disk, and a plugin that was not read again is not re-read;
- a plugin that disappeared from disk is dropped. Running what the disk no
  longer has is not a cache, it is a ghost;
- a plugin whose new declaration cannot be read keeps the last good one and
  says why. A `hooks.json` being written must not take the server down, and it
  must not be silent either.

The reload is NOT a second way to read plugins: it goes through the same loader
(`cargador.cargar`), the same manifest reader (`registro.leer_manifiesto`) and
the same gate (`puerta.verificar_plugin`) as every other read. What the registry
holds is what those three already answered; the only thing it adds is the
fingerprint that says whether to ask again.
"""

import os
import stat
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from multiagentg.infrastructure.plugins.cargador import PluginCargado, PluginNoCargable
from multiagentg.infrastructure.plugins.descubrimiento import (
    TOPE_DE_ENTRADAS,
    destino_dentro,
    escrita_asi,
)

#: Files of one plugin whose stamp is kept at most. A plugin folder holds a
#: manifest and a handful of directories, so a number this large is not a
#: plugin; stopping the count is what keeps the fingerprint of one read cheap,
#: and the entry count travels in the fingerprint, so a change beyond the cap
#: is still a change.
TOPE_DE_FICHEROS = 512

#: The path of the closing stamp of a folder. No file is called this in one that
#: is a plugin by itself: those end in `.js` or `.ts`.
CIERRE = "#"

#: Plugin folders the registry keeps at most. The registry is keyed by resolved
#: path, so the bound is on folders that were declared at some point and not on
#: the ones a manifest declares now; the oldest leaves first.
TOPE_DE_CARPETAS = 256

#: Resolves again where the files of a loaded plugin are, from its folder.
Partes = Callable[[Path, PluginCargado], PluginCargado]


@dataclass(frozen=True, slots=True)
class Sello:
    """One file of the plugin's declaration, as the disk saw it when read.

    `ruta` is its path relative to the plugin folder, so the fingerprint names
    the files and not the machine: the same plugin in another state directory
    has the same declaration.
    """

    ruta: str
    mtime_ns: int
    tamano: int


@dataclass(frozen=True, slots=True)
class Entrada:
    """What was loaded, with the fingerprint of the declaration it came from."""

    huella: tuple[Sello, ...]
    cargado: PluginCargado


@dataclass(frozen=True, slots=True)
class Vigente:
    """What the registry answers about one declared plugin right now.

    `cargado` is the one in force, or None when nothing is loaded for that
    folder. `motivo` says why the last good one was kept, and is only filled
    then. `recargado` says the answer came out of reading the disk again, and
    not out of the cache: it is what a log uses to say that a reload happened.
    """

    cargado: PluginCargado | None = None
    motivo: str = ""
    recargado: bool = False


@dataclass(frozen=True, slots=True)
class Inspeccion:
    """What a non-mutating read of one plugin says, without saving anything.

    `base` is `known` when the registry already held an entry for the folder and
    `unknown` when it held none: a fresh CLI has no baseline, and saying
    `unchanged` about a source it never read would be a claim it cannot make.
    `estado` is `sin-cambio` (the fingerprint matched and nothing was read
    again), `cargado` (the source was trial-loaded) or `fallo` (the trial load
    refused it, with `motivo`).
    """

    cargado: PluginCargado | None = None
    motivo: str = ""
    estado: str = "fallo"
    base: str = "unknown"


def huella_de(ruta: Path) -> tuple[Sello, ...]:
    """The fingerprint of the declaration on disk: path, mtime and size.

    An empty tuple when nothing is there, which is the only answer the registry
    needs to drop a plugin: no folder, no declaration. A direct file has one
    stamp, its own, and is not opened. For a folder there is one
    stamp per FILE of the folder —sorted by path— plus a closing stamp with the
    number of entries seen, files and folders, so an entry added or removed
    beyond `TOPE_DE_FICHEROS` still changes the fingerprint. The walk ends at
    `TOPE_DE_ENTRADAS`, and what is past it is not noticed.

    A link is stamped as itself and never entered, a Windows junction included:
    two links back to the folder would otherwise double the paths at each step
    and the walk would not end. A change behind a link is seen when the link
    changes.

    A folder's own mtime is NOT stamped, on purpose. What changes a folder's
    mtime —an entry added, removed or renamed— already changes the two things
    that are: the number of entries, and which paths the files have. And a
    directory's mtime is not a content signal: it is the one part of the tree a
    filesystem is free to move on its own, with no write in between, which
    would make the cache miss without the declaration having changed. A file's
    stamp is written once and stays written.

    The content is not read: only what the `stat` of each file says. That is
    the same idea the live session already uses for its record, and it is
    enough here because what can change is what the loader reads from these
    files, not a copy of them kept anywhere else.
    """
    if not ruta.is_dir():
        return _sello_de_fichero(ruta)
    sellos: list[Sello] = []
    pendientes: list[Path] = [ruta]
    entradas = 0
    while pendientes and entradas < TOPE_DE_ENTRADAS:
        actual = pendientes.pop()
        try:
            con = os.scandir(actual)
        except OSError:  # pragma: no cover — a folder the process cannot list
            continue
        with con:
            for entrada in con:
                if entradas >= TOPE_DE_ENTRADAS:
                    break
                entradas += 1
                if entrada.is_dir(follow_symlinks=False) and not entrada.is_junction():
                    pendientes.append(Path(entrada.path))
                    continue
                if len(sellos) >= TOPE_DE_FICHEROS:
                    # The count keeps growing —so a change beyond the cap is
                    # still a change— and the stamps stop being kept.
                    continue
                sello = _sello(ruta, entrada)
                if sello is not None:
                    sellos.append(sello)
    if not sellos:
        return (Sello(CIERRE, entradas, 0),)
    return (*sorted(sellos, key=lambda s: s.ruta), Sello(CIERRE, entradas, 0))


def _sello_de_fichero(ruta: Path) -> tuple[Sello, ...]:
    """The stamp of a direct file; empty for a link or anything that is not one."""
    try:
        estado = os.lstat(ruta)
    except OSError:
        return ()
    if not stat.S_ISREG(estado.st_mode):
        return ()
    return (Sello(ruta.name, estado.st_mtime_ns, estado.st_size),)


def _misma_clase(una: tuple[Sello, ...], otra: tuple[Sello, ...]) -> bool:
    """True when both fingerprints are of a folder, or both of a direct file."""
    return (una[-1].ruta == CIERRE) == (otra[-1].ruta == CIERRE)


def _sigue_en_su_sitio(parte: Path, paquete: Path) -> bool:
    """True if `parte` is still a regular file of `paquete` reached by no link."""
    try:
        if destino_dentro(parte, paquete) != parte or not escrita_asi(parte, paquete):
            return False
        return stat.S_ISREG(os.lstat(parte).st_mode)
    except OSError:
        return False


def _con_las_partes_en_pie(plugin: PluginCargado) -> PluginCargado:
    """A last good plugin without the parts that no longer resolve.

    The hooks and the version were read and stay as they were. A part is a path,
    not content: there is no last good of it, only what is at that path now.
    """
    entries = plugin.entries
    if entries is None or entries.direct:
        return plugin
    perdidas = {
        nombre: None
        for nombre in entries.parts()
        if not _sigue_en_su_sitio(getattr(entries, nombre), entries.package)
    }
    if not perdidas:
        return plugin
    entries = replace(entries, **perdidas)
    terminal_only = entries.tui is not None and entries.server is None
    return replace(plugin, entries=replace(entries, terminal_only=terminal_only))


def _sello(base: Path, entrada: os.DirEntry) -> Sello | None:
    """The stamp of one file, or None when it cannot be stated."""
    try:
        estado = entrada.stat(follow_symlinks=False)
    except OSError:  # pragma: no cover — a file that vanished while listing
        return None
    return Sello(
        ruta=Path(entrada.path).relative_to(base).as_posix(),
        mtime_ns=estado.st_mtime_ns,
        tamano=estado.st_size,
    )


class Registro:
    """What was loaded from disk, and when the disk says it moved on.

    One entry per plugin folder, keyed by its resolved path. The registry holds
    no decision about a plugin: a loaded plugin is what it is, and the gate
    decides about it on every read, so a plugin that stopped being declared
    stops running without the registry having to be told.
    """

    def __init__(self, tope: int = TOPE_DE_CARPETAS) -> None:
        self._entradas: dict[str, Entrada] = {}
        self._tope = tope

    def cargar(
        self,
        ruta: Path,
        cargar: Callable[[Path], PluginCargado],
        partes: Partes | None = None,
    ) -> Vigente:
        """The plugin in force for `ruta`, read through the loader given.

        `cargar` is `cargador.cargar` —the one and only loader— and it is a
        parameter so that the registry never holds a reference to it: the caller
        names the door, as the gate does with the execution gate.

        The same fingerprint returns what is loaded without loading it again;
        only `partes`, which says where its files are, is asked on every read,
        because the fingerprint does not reach all of them. A different one reads again, and the answer depends on what the
        folder holds now: a declaration that loads replaces the one in force, a
        folder that is gone drops the plugin, and a folder that is there but
        cannot be read keeps the last good one with the reason.
        """
        clave = str(ruta.resolve())
        huella = huella_de(ruta)
        entrada = self._entradas.get(clave)
        anterior = None
        if entrada is not None and huella and entrada.huella == huella:
            anterior = entrada.cargado
        if anterior is not None and partes is None:
            return Vigente(cargado=anterior)
        try:
            if anterior is None or partes is None:
                plugin = cargar(ruta)
            else:
                plugin = partes(ruta, anterior)
        except PluginNoCargable as exc:
            if huella and (entrada is None or _misma_clase(entrada.huella, huella)):
                # The folder is there but its declaration cannot be read: what
                # was loaded stays loaded, and the reason travels beside it.
                return Vigente(
                    cargado=None
                    if entrada is None
                    else _con_las_partes_en_pie(entrada.cargado),
                    motivo=str(exc),
                    recargado=True,
                )
            # Nothing there any more, or a file where the folder was: the plugin
            # is dropped, with the reason the loader gives.
            self._entradas.pop(clave, None)
            return Vigente(motivo=str(exc), recargado=True)
        if anterior is not None and plugin == anterior:
            return Vigente(cargado=anterior)
        if huella:
            self._guardar(clave, Entrada(huella=huella, cargado=plugin))
        else:  # pragma: no cover — a loader that reads a folder that is not there
            self._entradas.pop(clave, None)
        return Vigente(cargado=plugin, recargado=True)

    def entrada(self, ruta: Path) -> Entrada | None:
        """The cached entry for `ruta`, if any. A read: the registry is not touched."""
        return self._entradas.get(str(ruta.resolve()))

    def inspeccionar(
        self,
        ruta: Path,
        cargar: Callable[[Path], PluginCargado],
        partes: Partes | None = None,
    ) -> Inspeccion:
        """What `ruta` is right now, without saving or removing any entry.

        It is the read `check` needs and `cargar` is not: a matching fingerprint
        is answered from the cache without touching the disk again, and a
        changed or unknown source is trial-loaded, with the answer thrown away.
        The registry keeps exactly what it had, whatever the trial says: a
        check that saved its result would be an update in disguise, and one
        that dropped a folder it could not read would lose the last good
        declaration the server is still running.
        """
        clave = str(ruta.resolve())
        huella = huella_de(ruta)
        entrada = self._entradas.get(clave)
        base = "known" if entrada is not None else "unknown"
        anterior = None
        if entrada is not None and huella and entrada.huella == huella:
            anterior = entrada.cargado
        if anterior is not None and partes is None:
            return Inspeccion(cargado=anterior, estado="sin-cambio", base=base)
        try:
            if anterior is None or partes is None:
                plugin = cargar(ruta)
            else:
                plugin = partes(ruta, anterior)
        except PluginNoCargable as exc:
            return Inspeccion(motivo=str(exc), estado="fallo", base=base)
        if anterior is not None and plugin == anterior:
            return Inspeccion(cargado=anterior, estado="sin-cambio", base=base)
        return Inspeccion(cargado=plugin, estado="cargado", base=base)

    def _guardar(self, clave: str, entrada: Entrada) -> None:
        """One entry in, and the oldest one out when the bound is reached."""
        self._entradas[clave] = entrada
        while len(self._entradas) > self._tope:
            self._entradas.pop(next(iter(self._entradas)))


#: The registry of this process, made on the first read that needs it.
_REGISTRO: Registro | None = None


def registro_del_proceso() -> Registro:
    """The registry of this process: the product's read of the plugin state.

    The server is the long-lived reader of that state —`GET /api/plugins`, the
    same route that has always answered it—, so it is the one that holds a
    registry: a plugin that changes on disk is followed on the next read of that
    route, without a restart. A CLI run is a process of its own that reads the
    disk once, so it has nothing to keep and asks for no registry.
    """
    global _REGISTRO
    if _REGISTRO is None:
        _REGISTRO = Registro()
    return _REGISTRO
