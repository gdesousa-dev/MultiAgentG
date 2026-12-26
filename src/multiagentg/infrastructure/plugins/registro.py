"""The manifest on disk and what it authorizes, end to end (P-122).

This is the entry point of the plugin system: it reads `plugins.toml` of the
state directory, loads every declared plugin from the plugins folder with the
vendored SDK and asks the gate about each one. What comes out is the only thing
an admitted plugin gets —its admitted hooks, with the effect each would have—
and a list of refusals with their reasons.

The manifest is read the way the rest of the state directory is read: TOML with
tomlkit, the same shape as `mag_api.leer_agentes` for `agents.toml`. With no
`plugins.toml` the manifest is simply empty: nobody has declared a plugin, so
nothing runs, which is the safe side.

This is the turn's side of the plugin system. The terminal's own side is
`terminal` (B-33), which reads its own manifest from the same state directory;
the only thing the two families share here is the sweep of undeclared
folders, which asks the terminal manifest what it declares so a folder is not
reported as undeclared twice.

What a read keeps between calls is `recarga` (K-7), and it is given to it and
not taken from it: `cargar_declarados` receives a `Registro` or nothing at all,
so the manifest is read on every call and the cache only decides which plugin
was read from disk again.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.plugins.cargador import (
    PluginCargado,
    PluginNoCargable,
    cargar,
)
from multiagentg.infrastructure.plugins.config import (
    activado,
    desde_entorno,
    ruta_del_manifiesto,
)
from multiagentg.infrastructure.plugins.config import carpeta as carpeta_de_plugins
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
    es_fuente_local,
)
from multiagentg.infrastructure.plugins.puerta import Decision, verificar_plugin
from multiagentg.infrastructure.plugins.recarga import Registro
from multiagentg.infrastructure.plugins.terminal import ids_declarados


@dataclass(frozen=True, slots=True)
class Cargado:
    """A declared plugin that loaded, with the decision of each of its hooks."""

    declaracion: PluginDeclarado
    cargado: PluginCargado
    decisiones: tuple[Decision, ...]

    @property
    def admitidos(self) -> tuple[Decision, ...]:
        return tuple(d for d in self.decisiones if d.veredicto.value == "admitido")

    @property
    def rechazados(self) -> tuple[Decision, ...]:
        return tuple(d for d in self.decisiones if d.veredicto.value == "rechazado")


@dataclass(frozen=True, slots=True)
class Resultado:
    """Everything the manifest authorized, and everything it refused.

    `rechazados` carries `(name, reason)`: a plugin that is not declared, one
    declared with a source that is not local, one whose folder escapes the
    plugins folder, one that does not load and one that does not fit the cap.
    The name is the declared one when there is one, and the folder's when the
    plugin never got that far.

    `avisos` carries `(name, reason)` for what is NOT a refusal: a plugin whose
    declaration changed on disk and cannot be read keeps running with the last
    good one (K-7), and this is where that is said. It is apart from
    `rechazados` because it is not one: nothing of that plugin stopped running.
    """

    cargados: tuple[Cargado, ...] = ()
    rechazados: tuple[tuple[str, str], ...] = ()
    avisos: tuple[tuple[str, str], ...] = ()
    encendido: bool = True


def validar_documento(
    documento: Any, fichero: str = "plugins.toml"
) -> tuple[PluginDeclarado, ...]:
    """The declared plugins of a parsed `plugins.toml` document, validated.

    An unknown key, a `hooks` table with a point that is not one of the four of
    the turn, a mode that is not one of the three, an entry that is not a table
    or a repeated name is a `PluginNoDeclarado` with its reason. Nothing is
    corrected on the way in. It is public because the lifecycle writer parses
    the document itself (it must keep its comments and know whether the file
    existed) and validates it with this same rule, not with a second copy.
    """
    for clave in documento:
        if clave != "plugins":
            raise PluginNoDeclarado(f"clave desconocida en {fichero}: {clave!r}")
    crudas = documento.get("plugins", None)
    if crudas is None:
        return ()
    if not isinstance(crudas, list):
        raise PluginNoDeclarado("plugins debe ser una lista de tablas [[plugins]]")
    declaraciones: list[PluginDeclarado] = []
    nombres: set[str] = set()
    for fila in crudas:
        if not isinstance(fila, dict):
            raise PluginNoDeclarado("cada [[plugins]] debe ser una tabla TOML")
        entrada = declarado(dict(fila))
        if entrada.name in nombres:
            raise PluginNoDeclarado(
                f"{fichero} repetiría el nombre de plugin {entrada.name!r}"
            )
        nombres.add(entrada.name)
        declaraciones.append(entrada)
    return tuple(declaraciones)


def leer_manifiesto(ruta: Path | None = None) -> tuple[PluginDeclarado, ...]:
    """The declared plugins of `plugins.toml`, validated.

    An unknown key, a `hooks` table with a point that is not one of the four of
    the turn, a mode that is not one of the three, or a repeated name is a
    `PluginNoDeclarado` with its reason. Nothing is corrected on the way in.
    """
    import tomlkit

    ruta = ruta if ruta is not None else ruta_del_manifiesto()
    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except OSError:
        return ()
    try:
        doc = tomlkit.parse(texto)
    except ValueError as exc:
        raise PluginNoDeclarado(f"{ruta.name} corrupto: {exc}") from exc
    return validar_documento(doc, ruta.name)


def dentro(ruta: Path, carpeta: Path) -> bool:
    """True if `ruta` is inside `carpeta`, once both are resolved.

    A `../` that leaves the plugins folder is not a closer plugin: it is a
    plugin the manifest did not put there.
    """
    try:
        ruta.resolve().relative_to(carpeta.resolve())
    except ValueError:
        return False
    return True


def resolver_origen(declaracion: PluginDeclarado, carpeta: Path) -> Path:
    """The folder of a declared plugin, or the reason it is not admissible."""
    fuente = declaracion.source.strip()
    if not es_fuente_local(fuente):
        raise PluginNoDeclarado(
            f"la fuente {fuente!r} no es local: este producto carga plugins de "
            "su carpeta, no de un repositorio ni de un mercado"
        )
    ruta = Path(fuente).expanduser()
    ruta = ruta if ruta.is_absolute() else carpeta / ruta
    if not dentro(ruta, carpeta):
        raise PluginNoDeclarado(
            f"la fuente {fuente!r} sale de la carpeta de plugins ({carpeta})"
        )
    return ruta


def _sin_declarar(
    carpeta: Path, usadas: list[Path], tambien_de: frozenset[str] = frozenset()
) -> tuple[tuple[str, str], ...]:
    """Every folder of the plugins folder that no declaration names.

    The reason is the declaration itself: a directory that nobody wrote in
    `plugins.toml` is refused with that fact, and only its name is read —the
    manifest of an undeclared plugin is never opened, so nothing of it runs.

    `tambien_de` is the set of ids the terminal manifest declares (B-33): a
    folder claimed there is a declared plugin too, so refusing it here would
    report the same directory as undeclared twice. It still runs no hook of
    the turn, which is the only thing an adoption would mean: declaring it in
    `plugins.toml` remains the only way to give it hooks.
    """
    if not carpeta.is_dir():
        return ()
    try:
        candidatas = sorted(hijo for hijo in carpeta.iterdir() if hijo.is_dir())
    except OSError:
        return ()
    resolutas: list[Path] = []
    for usada in usadas:
        try:
            resolutas.append(usada.resolve())
        except OSError:  # pragma: no cover — a path the OS cannot resolve
            continue
    rechazos: list[tuple[str, str]] = []
    for hijo in candidatas:
        try:
            resuelto = hijo.resolve()
        except OSError:  # pragma: no cover
            continue
        if any(resuelto == usada for usada in resolutas):
            continue
        if hijo.name in tambien_de:
            continue
        rechazos.append(
            (
                hijo.name,
                "no está declarado en plugins.toml: un plugin que no se "
                "declara no corre",
            )
        )
    return tuple(rechazos)


def cargar_declarados(
    ruta: Path | None = None,
    entorno: Mapping[str, str] | None = None,
    registro: Registro | None = None,
    nombre: str | None = None,
) -> Resultado:
    """Load and verify everything `plugins.toml` declares, or only `nombre`.

    One plugin failing never takes the others down: its refusal is recorded with
    its reason and the rest are still loaded. With the switch off
    (`MAG_PLUGINS=0`) nothing is even read. A folder of the plugins folder that
    no declaration names is refused with that fact at the end: the name is read,
    the manifest of an undeclared plugin is never opened.

    `registro` is the reload cache of K-7 (`recarga.Registro`), and it is a
    parameter so that this function stays one reader: with none, every call
    reads the disk from scratch, which is what a process that lives for one
    command wants; with one, the plugin whose declaration did not change is not
    read again, the one that changed is, and the one whose declaration broke
    keeps running with the last good one. The manifest is read on every call
    whichever it is: what stops being declared stops running here, cache or no
    cache.

    `nombre` selects one declaration: the whole manifest is still validated,
    an unknown name is refused before anything is loaded, only the match is
    loaded, and the sweep of undeclared folders is skipped (a selected read is
    not the read of the folder, and it must not evict or report siblings).
    """
    if not activado(entorno):
        return Resultado(encendido=False)
    topes = desde_entorno(entorno)
    carpeta = carpeta_de_plugins(entorno)
    cargados: list[Cargado] = []
    rechazados: list[tuple[str, str]] = []
    avisos: list[tuple[str, str]] = []
    usadas: list[Path] = []
    try:
        declaraciones = leer_manifiesto(ruta)
    except PluginNoDeclarado as exc:
        return Resultado(rechazados=(("plugins.toml", str(exc)),))
    if nombre is not None:
        seleccionadas = tuple(d for d in declaraciones if d.name == nombre)
        if not seleccionadas:
            return Resultado(
                rechazados=(
                    (
                        nombre,
                        f"el plugin {nombre!r} no está declarado en plugins.toml",
                    ),
                )
            )
        declaraciones = seleccionadas
    for declaracion in declaraciones:
        if len(cargados) >= topes.plugins_activos:
            rechazados.append(
                (
                    declaracion.name,
                    f"ya hay {topes.plugins_activos} plugins admitidos, que es el "
                    "tope (MAG_PLUGINS_PLUGINS_ACTIVOS)",
                )
            )
            continue
        try:
            origen = resolver_origen(declaracion, carpeta)
        except PluginNoDeclarado as exc:
            rechazados.append((declaracion.name, str(exc)))
            continue
        usadas.append(origen)
        if registro is None:
            try:
                plugin = cargar(origen)
            except PluginNoCargable as exc:
                rechazados.append((declaracion.name, str(exc)))
                continue
        else:
            vigente = registro.cargar(origen, cargar)
            if vigente.cargado is None:
                rechazados.append((declaracion.name, vigente.motivo))
                continue
            plugin = vigente.cargado
            if vigente.motivo:
                avisos.append(
                    (
                        declaracion.name,
                        f"la declaración cambió en disco y no se pudo leer "
                        f"({vigente.motivo}): sigue cargada la última válida",
                    )
                )
        cargados.append(
            Cargado(
                declaracion=declaracion,
                cargado=plugin,
                decisiones=verificar_plugin(declaracion, plugin, topes),
            )
        )
    del_terminal: frozenset[str] = frozenset()
    rechazos_finales = list(rechazados)
    if nombre is None:
        del_terminal = ids_declarados(entorno=entorno)
        rechazos_finales += list(
            _sin_declarar(carpeta, usadas, tambien_de=del_terminal)
        )
    return Resultado(
        cargados=tuple(cargados),
        rechazados=tuple(rechazos_finales),
        avisos=tuple(avisos),
        encendido=True,
    )
