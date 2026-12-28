"""The local lifecycle of `plugins.toml`: add, remove, list, check, update.

The manifest declares what runs in the turn and the loader admits only folders
inside the plugins folder, but there was no writer: the owner edited
`plugins.toml` by hand or not at all. This module is that writer, and the read
side of the same family: it never copies, downloads or deletes a source, it
never executes a hook, and it never invents a registry. `list`, `check` and
`update` also see the plugins found in the plugins folder and in the project
their caller names (`registro.candidatos`); none of them declares one. What it
does is read the manifest strictly, validate a path and a name, write the
document back atomically, and orchestrate the five commands over the existing
loader (`cargador`), gate (`puerta`) and reload registry (`recarga`).

Three boundaries are worth stating because they are the whole design:

- **strict reads.** Only `FileNotFoundError` means "there is no manifest".
  Any other `OSError`, an undecodable file, invalid TOML or an invalid
  declaration aborts before anything is written, and the original stays
  byte-identical. `registro.leer_manifiesto` cannot be used as proof of
  absence: it answers an empty tuple for every unreadable file.
- **atomic writes.** The document is edited with `tomlkit` (so siblings,
  comments and hooks survive), serialized into a temporary file in the same
  directory, flushed, and moved over the original with `os.replace`. Every
  failure removes only that temporary file.
- **explicit registry lifetime.** A CLI run is one process and holds no
  history: `check` reports `baseline=unknown` and never saves anything, while
  `update` is the only command that mutates the caller-owned `Registro`.
  Last-good applies only to a still-existing, same-path cached source whose
  loader refuses the new declaration.

Layer: infrastructure (2). It imports `domain`/`application` through the plugin
package's own modules (`manifiesto`, `registro`, `recarga`, `config`), never
`presentation`: the CLI formats this module's `Salida` and owns the grammar.
"""

import os
import re
import stat
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT

from multiagentg.infrastructure.managed_config import ManagedConfigError
from multiagentg.infrastructure.plugins import config
from multiagentg.infrastructure.plugins import registro as registro_declarado
from multiagentg.infrastructure.plugins.cargador import PluginCargado
from multiagentg.infrastructure.plugins.config import (
    PluginsConfigInvalida,
    activado,
    desde_entorno,
)
from multiagentg.infrastructure.plugins.descubrimiento import legible
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    es_fuente_local,
    validar_nombre,
)
from multiagentg.infrastructure.plugins.recarga import Registro
from multiagentg.infrastructure.plugins.selection import (
    campos,
    decidir,
    etiquetas,
    leer_capas,
    sin_coincidencia,
)


class PluginLifecycleError(ValueError):
    """A lifecycle command that could not do its work; the reason travels."""


#: The UTF-8 byte-order mark some hand-written manifests start with. It is kept
#: on a successful write: the manifest is the owner's file, not ours to restyle.
BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True, slots=True)
class Salida:
    """What a command prints and with which exit code.

    The lifecycle decides both because the exit matrix is a property of the
    commands (a valid manifest with load failures is still 0 for `list`), and
    the CLI only writes the lines to its stream.
    """

    lineas: tuple[str, ...] = ()
    codigo: int = 0


@dataclass(frozen=True, slots=True)
class Manifiesto:
    """The parsed manifest, its declarations, and whether the file existed.

    `existe` is what a strict read adds to a parsed document: `add` may start
    from an empty one and `remove` must not create a file to say that a name is
    unknown.
    """

    ruta: Path
    documento: Any
    declaraciones: tuple[PluginDeclarado, ...]
    existe: bool
    bom: bool = False


def leer_manifiesto(ruta: Path) -> Manifiesto:
    """Read `plugins.toml` strictly, keeping its document for a later write.

    Only `FileNotFoundError` means absence. Every other failure is a
    `PluginLifecycleError`: a permission error is not an empty manifest, and a
    corrupt file is not an empty one either.
    """
    try:
        datos = ruta.read_bytes()
    except FileNotFoundError:
        return Manifiesto(ruta, tomlkit.document(), (), False)
    except OSError as exc:
        raise PluginLifecycleError(f"no se pudo leer {ruta.name}: {exc}") from exc
    bom = datos.startswith(BOM)
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PluginLifecycleError(f"{ruta.name} no es UTF-8: {exc}") from exc
    try:
        documento = tomlkit.parse(texto)
    except (ValueError, TOMLKitError) as exc:
        raise PluginLifecycleError(f"{ruta.name} corrupto: {exc}") from exc
    try:
        declaraciones = registro_declarado.validar_documento(documento, ruta.name)
    except PluginNoDeclarado as exc:
        raise PluginLifecycleError(str(exc)) from exc
    return Manifiesto(ruta, documento, declaraciones, True, bom)


def _carpeta(entorno: Mapping[str, str] | None) -> Path:
    return config.carpeta(entorno).expanduser().resolve()


def _rechazar_remota(texto: str) -> None:
    """Refuse a remote source before anything resolves it.

    It is the first step of every path that accepts a source, and it is
    separate from the resolution so that the order is testable: the refusal
    happens before a path is touched, not after.
    """
    if not es_fuente_local(texto):
        raise PluginLifecycleError(
            f"la fuente {texto!r} no es local: este producto carga plugins de "
            "su carpeta, no de un repositorio ni de un mercado"
        )


def _origen_de_entrada(
    texto: str, entorno: Mapping[str, str] | None
) -> tuple[Path, str]:
    """The absolute folder of PATH and the source the manifest will store.

    The path is expanded (`~`), made absolute against the invocation directory,
    resolved (which is what follows a link to its destination) and required to
    be an existing directory strictly inside the plugins folder. The stored
    source is always the resolved path relative to that folder, in posix form:
    never the text the owner typed. The remote refusal is `_rechazar_remota`,
    which the caller runs first.
    """
    ruta = Path(texto).expanduser()
    if not ruta.is_absolute():
        ruta = Path.cwd() / ruta
    try:
        resuelta = ruta.resolve()
    except OSError as exc:
        raise PluginLifecycleError(
            f"la ruta {texto!r} no se pudo resolver: {exc}"
        ) from exc
    carpeta = _carpeta(entorno)
    if not resuelta.is_dir():
        raise PluginLifecycleError(f"la ruta {texto!r} no es una carpeta existente")
    try:
        relativa = resuelta.relative_to(carpeta)
    except ValueError as exc:
        raise PluginLifecycleError(
            f"la ruta {texto!r} sale de la carpeta de plugins ({carpeta})"
        ) from exc
    if not relativa.parts:
        raise PluginLifecycleError(
            f"la ruta {texto!r} es la carpeta de plugins, no un plugin dentro de ella"
        )
    return resuelta, relativa.as_posix()


def _ruta_del_manifiesto(
    ruta_manifiesto: Path | None, entorno: Mapping[str, str] | None
) -> Path:
    if ruta_manifiesto is not None:
        return ruta_manifiesto
    return config.ruta_del_manifiesto(entorno)


def anadir(
    nombre: str,
    texto_ruta: str,
    ruta_manifiesto: Path | None = None,
    entorno: Mapping[str, str] | None = None,
) -> str:
    """Append one `[[plugins]]` for NAME and PATH; answer the stored source.

    The name follows the declaration rule and the path the loader's admission
    (local, existing, contained). Duplicate NAME and duplicate resolved source
    are separate refusals, and the manifest is not touched by any of them. With
    no manifest the document starts empty; the parent directory is not created
    behind the owner's back.
    """
    try:
        nombre = validar_nombre(nombre)
    except PluginNoDeclarado as exc:
        raise PluginLifecycleError(str(exc)) from exc
    _rechazar_remota(texto_ruta)
    origen, fuente = _origen_de_entrada(texto_ruta, entorno)
    ruta = _ruta_del_manifiesto(ruta_manifiesto, entorno)
    manifiesto = leer_manifiesto(ruta)
    for declaracion in manifiesto.declaraciones:
        if declaracion.name == nombre:
            raise PluginLifecycleError(
                f"el plugin {nombre!r} ya está declarado en {ruta.name}"
            )
    carpeta = _carpeta(entorno)
    for declaracion in manifiesto.declaraciones:
        try:
            otra = registro_declarado.resolver_origen(declaracion, carpeta)
        except PluginNoDeclarado:
            # A sibling that is already inadmissible cannot collide with a path
            # this command just proved admissible; the reader reports it.
            continue
        if otra.resolve() == origen:
            raise PluginLifecycleError(
                f"la carpeta {fuente!r} ya la declara el plugin {declaracion.name!r}"
            )
    _anadir_al_documento(manifiesto.documento, nombre, fuente)
    _escribir(manifiesto.documento, ruta, manifiesto.bom)
    return fuente


def _anadir_al_documento(documento: Any, nombre: str, fuente: str) -> None:
    """One entry in, in the form the document already uses for its list."""
    if "plugins" not in documento:
        documento["plugins"] = tomlkit.aot()
    lista = documento["plugins"]
    if isinstance(lista, AoT):
        tabla = tomlkit.table()
        tabla["name"] = nombre
        tabla["source"] = fuente
        lista.append(tabla)
        return
    # The owner wrote the list inline (`plugins = [...]`): keep their form and
    # add one inline table instead of rewriting what they wrote.
    lista.append({"name": nombre, "source": fuente})


def quitar(
    nombre: str,
    ruta_manifiesto: Path | None = None,
    entorno: Mapping[str, str] | None = None,
) -> None:
    """Delete NAME's declaration; its source and its siblings are untouched.

    An unknown name, or a manifest that does not exist, is refused with the
    manifest byte-identical (and a missing file is not created to say it).
    """
    try:
        nombre = validar_nombre(nombre)
    except PluginNoDeclarado as exc:
        raise PluginLifecycleError(str(exc)) from exc
    ruta = _ruta_del_manifiesto(ruta_manifiesto, entorno)
    manifiesto = leer_manifiesto(ruta)
    if not manifiesto.existe or not any(
        d.name == nombre for d in manifiesto.declaraciones
    ):
        raise PluginLifecycleError(
            f"no hay ningún plugin declarado con el nombre {nombre!r}"
        )
    lista = manifiesto.documento["plugins"]
    for indice, fila in enumerate(lista):
        if str(fila.get("name", "")).strip() == nombre:
            del lista[indice]
            break
    _escribir(manifiesto.documento, ruta, manifiesto.bom)


def _escribir(documento: Any, ruta: Path, bom: bool = False) -> None:
    """Serialize and replace `ruta` atomically, or leave it byte-identical.

    The temporary file lives in the target's own directory, so `os.replace` is
    a rename and not a cross-device copy. Every failure path removes only that
    temporary file: the original was never opened for writing. A successful
    write keeps what the owner put there: the BOM, if the manifest had one, and
    the file mode (mkstemp creates the temporary 0600, which must not become the
    manifest's permissions).
    """
    try:
        texto = tomlkit.dumps(documento)
    except Exception as exc:
        raise PluginLifecycleError(f"no se pudo serializar {ruta.name}: {exc}") from exc
    if bom:
        texto = "\ufeff" + texto
    temporal: str | None = None
    try:
        descriptor, temporal = tempfile.mkstemp(
            prefix=f".{ruta.name}.", suffix=".tmp", dir=ruta.parent
        )
    except OSError as exc:
        raise PluginLifecycleError(
            f"no se pudo crear el temporal de {ruta.name}: {exc}"
        ) from exc
    try:
        try:
            salida = os.fdopen(descriptor, "w", encoding="utf-8", newline="\n")
        except BaseException:
            # fdopen did not take ownership of the raw descriptor: close it
            # here, or a failed write leaks one handle per attempt.
            with suppress(OSError):
                os.close(descriptor)
            raise
        with salida:
            salida.write(texto)
            salida.flush()
            os.fsync(salida.fileno())
        try:
            modo = stat.S_IMODE(ruta.stat().st_mode)
        except OSError:
            modo = None
        if modo is not None:
            os.chmod(temporal, modo)
        os.replace(temporal, ruta)
        temporal = None
    except OSError as exc:
        raise PluginLifecycleError(f"no se pudo escribir {ruta.name}: {exc}") from exc
    finally:
        if temporal is not None:
            # The original is untouched either way; a temporary file the
            # process cannot remove is not something this command can fix.
            with suppress(OSError):
                os.unlink(temporal)


#: Characters of a plugin's version that are shown.
TOPE_DE_VERSION = 64


def _version(cargado: PluginCargado | None) -> str:
    if cargado is None or not cargado.version:
        return "sin versión"
    # A run of spaces would draw the columns that follow on a terminal.
    version = re.sub(" {2,}", " ", cargado.version)
    if len(version) > TOPE_DE_VERSION:
        version = version[:TOPE_DE_VERSION] + "..."
    return f"v{version}"


#: What is said of a direct file in place of a load: nobody opened it.
ENCONTRADO = "encontrado, sin ejecutar"


def _directo(cargado: PluginCargado | None) -> bool:
    entries = cargado.entries if cargado is not None else None
    return entries is not None and entries.direct


def _cargado(cargado: PluginCargado | None) -> str:
    return ENCONTRADO if _directo(cargado) else f"cargado: {_version(cargado)}"


def _partes(cargado: PluginCargado) -> tuple[str, ...]:
    """The fields that say which parts there are; none for a plugin without them."""
    entries = cargado.entries
    if entries is None or not entries.parts():
        return ()
    campos = [f"parts={','.join(entries.parts())}"]
    if entries.terminal_only:
        campos.append("terminal_only=true")
    if entries.direct:
        campos.append("id=pending")
    return tuple(campos)


def _rechazos(resultado: registro_declarado.Resultado) -> dict[str, str]:
    """The refusals of the plugins that got to be loaded, by name.

    Two plugins of one folder can have one name. Only the first one gets there,
    and the later ones carry their own reason (`Candidato.motivo`).
    """
    rechazos: dict[str, str] = {}
    for nombre, motivo in resultado.rechazados:
        rechazos.setdefault(nombre, motivo)
    return rechazos


def _hooks_texto(declaracion: PluginDeclarado) -> str:
    if not declaracion.hooks:
        return "ninguna"
    return ", ".join(f"{hook}={modo}" for hook, modo in declaracion.hooks)


def _linea(*campos: str) -> str:
    """One output line: its fields, none of which can add a field or a line.

    A version, a source or a reason carries text of the plugin's files, and a
    discovered plugin's files are a repository's.
    """
    return "\t".join(legible(campo) for campo in campos)


def _fallo(motivo: object) -> Salida:
    return Salida((_linea(f"Error: {motivo}"),), 1)


def _campos_base(declaracion: PluginDeclarado) -> tuple[str, str, str]:
    return (
        declaracion.name,
        declaracion.source,
        f"hooks: {_hooks_texto(declaracion)}",
    )


def _desactivadas(
    declaraciones: tuple[PluginDeclarado, ...], *resto: str
) -> tuple[str, ...]:
    return tuple(
        _linea(*_campos_base(d), "disabled by MAG_PLUGINS", *resto)
        for d in declaraciones
    )


def _seleccion(
    declaraciones: tuple[PluginDeclarado, ...], nombre: str | None
) -> tuple[PluginDeclarado, ...]:
    if nombre is None:
        return declaraciones
    elegidas = tuple(d for d in declaraciones if d.name == nombre)
    if not elegidas:
        raise PluginLifecycleError(registro_declarado.sin_declarar(nombre))
    return elegidas


def _declaraciones(
    entorno: Mapping[str, str] | None, ruta_manifiesto: Path | None
) -> tuple[PluginDeclarado, ...]:
    """The declarations, read strictly: an unreadable manifest is not empty.

    `registro.leer_manifiesto` answers an empty tuple for every unreadable file,
    which is right for the long-lived read that must keep running and wrong for
    a command that has to tell the owner its manifest cannot be read.
    """
    ruta = _ruta_del_manifiesto(ruta_manifiesto, entorno)
    return leer_manifiesto(ruta).declaraciones


def _error_del_manifiesto(resultado: registro_declarado.Resultado) -> str:
    """The reason the loader's own read of the manifest failed, or ''.

    It only counts with no candidate: a discovered folder may be called
    `plugins.toml` too, and its refusal is not the manifest's.
    """
    if resultado.candidatos:
        return ""
    return dict(resultado.rechazados).get("plugins.toml", "")


#: What is said of a plugin a control turned off.
APAGADO = "disabled"


def _advertencias(avisos: tuple[tuple[str, str], ...]) -> list[str]:
    return [_linea(f"aviso: {texto} — {motivo}") for texto, motivo in avisos]


def _origen(candidato: registro_declarado.Candidato) -> str:
    return f"origin={candidato.origin}"


def listar(
    entorno: Mapping[str, str] | None = None,
    ruta_manifiesto: Path | None = None,
    con_builtin: bool = False,
    registro: Registro | None = None,
    cwd: Path | None = None,
) -> Salida:
    """Every plugin, declared or discovered, with its hooks and its load result.

    A valid manifest exits 0 even when some plugin does not load: the status of
    each one is printed and the refusal is data, not a failure of the list. An
    invalid manifest or configuration exits 1. With the switch off nothing is
    loaded or discovered and each declaration is marked `disabled by
    MAG_PLUGINS`. The origin is the fifth field of every plugin, and the parts it
    has, if any, come after it.
    """
    lineas: list[str] = []
    if con_builtin:
        # There is no built-in plugin registry: the inventory is empty and it is
        # said explicitly instead of relabelling the execution gate as one.
        lineas.append("builtins: ninguno")
    try:
        declaraciones = _declaraciones(entorno, ruta_manifiesto)
    except PluginLifecycleError as exc:
        return _fallo(exc)
    if not activado(entorno):
        lineas.extend(
            _desactivadas(declaraciones, f"origin={registro_declarado.MANIFIESTO}")
        )
        return Salida(tuple(lineas), 0)
    try:
        desde_entorno(entorno)
    except PluginsConfigInvalida as exc:
        return _fallo(exc)
    try:
        resultado = registro_declarado.cargar_declarados(
            ruta_manifiesto, entorno, registro, cwd=cwd
        )
    except ManagedConfigError as exc:
        return _fallo(exc)
    error = _error_del_manifiesto(resultado)
    if error:
        return _fallo(error)
    rechazados = _rechazos(resultado)
    avisos = dict(resultado.recargas)
    cargados = {c.declaracion.name: c for c in resultado.cargados}
    for candidato in resultado.candidatos:
        declaracion = candidato.declaracion
        partes: tuple[str, ...] = ()
        decision = None
        if not candidato.motivo:
            decision = resultado.seleccion[declaracion.name]
        if candidato.motivo:
            estado = f"rechazado: {candidato.motivo}"
        elif decision is not None and not decision.enabled:
            estado = APAGADO
        elif declaracion.name in cargados:
            cargado = cargados[declaracion.name].cargado
            estado, partes = _cargado(cargado), _partes(cargado)
        elif declaracion.name in avisos:
            estado = f"aviso: {avisos[declaracion.name]}"
        else:
            motivo = rechazados.get(declaracion.name, "sin resultado")
            estado = f"rechazado: {motivo}"
        if decision is not None:
            partes += etiquetas(
                campos(decision, declaracion.options, declaracion.runtime)
            )
        lineas.append(
            _linea(*_campos_base(declaracion), estado, _origen(candidato), *partes)
        )
    lineas += _advertencias(resultado.avisos[len(resultado.recargas) :])
    return Salida(tuple(lineas), 0)


def comprobar(
    nombre: str | None = None,
    registro: Registro | None = None,
    entorno: Mapping[str, str] | None = None,
    ruta_manifiesto: Path | None = None,
    cwd: Path | None = None,
) -> Salida:
    """Inspect the selected plugins without saving or removing anything.

    The registry is caller-owned: with a warm one, a matching fingerprint is
    reported unchanged without reloading; a changed or unknown source is
    trial-loaded and the answer is thrown away. A fresh CLI registry has no
    baseline and says `baseline=unknown`. It exits 0 only when every selected
    plugin is load-valid, 1 otherwise (unknown name, invalid source, failed
    trial, or the switch off).
    """
    try:
        ruta = _ruta_del_manifiesto(ruta_manifiesto, entorno)
        manifiesto = leer_manifiesto(ruta)
        declaraciones = manifiesto.declaraciones
        if not activado(entorno):
            return Salida(_desactivadas(_seleccion(declaraciones, nombre)), 1)
        desde_entorno(entorno)
        candidatos = registro_declarado.candidatos(declaraciones, entorno, cwd, nombre)
        if nombre is not None and not candidatos:
            raise PluginLifecycleError(registro_declarado.sin_declarar(nombre))
        controles = registro_declarado.controles_de(manifiesto.documento, ruta.name)
        capas = leer_capas(controles, cwd, ruta)
        todos = (
            candidatos
            if nombre is None
            else registro_declarado.candidatos(declaraciones, entorno, cwd)
        )
    except (PluginLifecycleError, PluginsConfigInvalida, ManagedConfigError) as exc:
        return _fallo(exc)
    registro = Registro() if registro is None else registro
    lineas: list[str] = []
    codigo = 0
    for candidato in candidatos:
        declaracion = candidato.declaracion
        motivo = candidato.motivo or candidato.impedimento()
        if candidato.ruta is None or motivo:
            lineas.append(
                _linea(
                    declaracion.name,
                    declaracion.source,
                    "baseline=unknown",
                    f"error: {motivo}",
                )
            )
            codigo = 1
            continue
        del_proyecto = candidato.origin == registro_declarado.PROYECTO
        if not decidir(declaracion.name, capas, del_proyecto=del_proyecto).enabled:
            lineas.append(
                _linea(
                    declaracion.name, declaracion.source, "baseline=unknown", APAGADO
                )
            )
            continue
        inspeccion = registro.inspeccionar(
            candidato.ruta,
            registro_declarado.cargador_de(candidato),
            registro_declarado.partes_de(candidato),
        )
        if inspeccion.estado == "sin-cambio":
            cargado = inspeccion.cargado
            que = ENCONTRADO if _directo(cargado) else _version(cargado)
            detalle = f"sin cambios: {que}"
        elif inspeccion.estado == "cargado":
            detalle = _cargado(inspeccion.cargado)
        else:
            detalle = f"error: {inspeccion.motivo}"
            codigo = 1
        lineas.append(
            _linea(
                declaracion.name,
                declaracion.source,
                f"baseline={inspeccion.base}",
                detalle,
            )
        )
    ids = tuple(c.declaracion.name for c in todos if c.ruta is not None)
    propios = tuple(
        c.declaracion.name for c in todos if c.origin == registro_declarado.PROYECTO
    )
    avisos = (
        *capas.avisos,
        *registro_declarado.ignorados(todos),
        *sin_coincidencia(capas, ids, propios),
    )
    lineas += _advertencias(avisos)
    return Salida(tuple(lineas), codigo)


def actualizar(
    nombre: str | None = None,
    registro: Registro | None = None,
    entorno: Mapping[str, str] | None = None,
    ruta_manifiesto: Path | None = None,
    cwd: Path | None = None,
) -> Salida:
    """Reload the selected plugins into the caller-owned registry.

    It is the only command that mutates a `Registro`. Every selected
    plugin is processed (per-plugin, not transactional) and the command
    exits 0 only when all of them are accepted, unchanged no-ops included. A
    failed load with a last good cached object is reported as kept and exits 1;
    a failed first load says there is no previous version.
    """
    try:
        declaraciones = _declaraciones(entorno, ruta_manifiesto)
        if not activado(entorno):
            return Salida(_desactivadas(_seleccion(declaraciones, nombre)), 1)
        registro = Registro() if registro is None else registro
        resultado = registro_declarado.cargar_declarados(
            ruta_manifiesto, entorno, registro, nombre=nombre, cwd=cwd
        )
        error = _error_del_manifiesto(resultado)
        if error:
            raise PluginLifecycleError(error)
        if nombre is not None and not resultado.candidatos:
            raise PluginLifecycleError(registro_declarado.sin_declarar(nombre))
    except (PluginLifecycleError, PluginsConfigInvalida, ManagedConfigError) as exc:
        return _fallo(exc)
    rechazados = _rechazos(resultado)
    avisos = dict(resultado.recargas)
    cargados = {c.declaracion.name: c for c in resultado.cargados}
    lineas: list[str] = []
    codigo = 0
    for candidato in resultado.candidatos:
        declaracion = candidato.declaracion
        if candidato.motivo:
            detalle = f"sin versión anterior: {candidato.motivo}"
            codigo = 1
        elif not resultado.seleccion[declaracion.name].enabled:
            detalle = APAGADO
        elif declaracion.name in avisos:
            detalle = f"última versión válida mantenida: {avisos[declaracion.name]}"
            codigo = 1
        elif declaracion.name in cargados:
            detalle = _cargado(cargados[declaracion.name].cargado)
        else:
            motivo = rechazados.get(declaracion.name, "sin resultado")
            detalle = f"sin versión anterior: {motivo}"
            codigo = 1
        lineas.append(_linea(*_campos_base(declaracion), detalle))
    lineas += _advertencias(resultado.avisos[len(resultado.recargas) :])
    return Salida(tuple(lineas), codigo)
