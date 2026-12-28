"""The manifest on disk and what it authorizes, end to end (P-122).

This is the entry point of the plugin system: it reads `plugins.toml` of the
state directory, adds the plugin folders nobody declared (`descubrimiento`),
loads them with the vendored SDK and asks the gate about each one. What comes
out is the only thing an admitted plugin gets —its admitted hooks, with the
effect each would have— and a list of refusals with their reasons.

Finding a plugin is not declaring it. A discovered folder is read and listed
as a declaration with no hooks, so the gate refuses every hook it exposes; the
manifest is still the only place that gives a hook to a plugin, and its entry
replaces the discovered one of the same name.

The manifest is read the way the rest of the state directory is read: TOML with
tomlkit, the same shape as `mag_api.leer_agentes` for `agents.toml`. With no
`plugins.toml` the manifest is simply empty: nobody has declared a plugin, so
nothing runs, which is the safe side.

This is the turn's side of the plugin system. The terminal's own side is
`terminal` (B-33), which reads its own manifest from the same state directory;
the only thing the two families share here is the discovery, which leaves out
the folders the terminal manifest names: they are the terminal's.

What a read keeps between calls is `recarga` (K-7), and it is given to it and
not taken from it: `cargar_declarados` receives a `Registro` or nothing at all,
so the manifest is read on every call and the cache only decides which plugin
was read from disk again.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tomlkit.exceptions import TOMLKitError

from multiagentg.domain.plugin_selection import SelectionDecision, parse_control
from multiagentg.infrastructure.plugins.cargador import (
    PluginCargado,
    PluginNoCargable,
    cargar,
    tomar_fichero,
)
from multiagentg.infrastructure.plugins.config import (
    CARPETA,
    activado,
    desde_entorno,
    estado,
    ruta_del_manifiesto,
)
from multiagentg.infrastructure.plugins.config import carpeta as carpeta_de_plugins
from multiagentg.infrastructure.plugins.descubrimiento import (
    CAMBIADA,
    CARPETA_DE_PROYECTO,
    ENLACE_FUERA,
    Hallazgo,
    Raiz,
    buscar,
    destino_dentro,
    impedimento,
    legible,
    listar,
    raiz_de_proyecto,
    raiz_global,
)
from multiagentg.infrastructure.plugins.entries import (
    EntriesRefused,
    Origin,
    resolve_entries,
)
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
    es_fuente_local,
    validar_nombre_descubierto,
)
from multiagentg.infrastructure.plugins.puerta import Decision, verificar_plugin
from multiagentg.infrastructure.plugins.recarga import Partes, Registro
from multiagentg.infrastructure.plugins.selection import (
    decidir,
    leer_capas,
    sin_coincidencia,
)
from multiagentg.infrastructure.plugins.terminal import reclamados

#: Where a plugin came from: its declaration, or the folder it was found in.
MANIFIESTO: Origin = "manifest"
PROYECTO: Origin = "project-discovery"
GLOBAL: Origin = "global-discovery"


@dataclass(frozen=True, slots=True)
class Cargado:
    """A plugin that loaded, with the decision of each of its hooks."""

    declaracion: PluginDeclarado
    cargado: PluginCargado
    decisiones: tuple[Decision, ...]
    origin: Origin = MANIFIESTO

    @property
    def admitidos(self) -> tuple[Decision, ...]:
        return tuple(d for d in self.decisiones if d.veredicto.value == "admitido")

    @property
    def rechazados(self) -> tuple[Decision, ...]:
        return tuple(d for d in self.decisiones if d.veredicto.value == "rechazado")


@dataclass(frozen=True, slots=True)
class Resultado:
    """Everything that was read, and everything that was refused.

    `rechazados` carries `(name, reason)`: a plugin declared with a source that
    is not local, one whose folder escapes the folders it may be in, one that
    shares its folder with an earlier one, one that does not load and one that
    does not fit the cap. The name is the declared one, or the folder's when the
    plugin was discovered.

    `avisos` carries `(name, reason)` for what is NOT a refusal: a plugin whose
    declaration changed on disk and cannot be read keeps running with the last
    good one (K-7), and this is where that is said. It is apart from
    `rechazados` because it is not one: nothing of that plugin stopped running.

    `candidatos` is everything the read considered, in order, whatever became
    of it: a refused plugin has its declaration and its origin only there. It is
    empty when the manifest could not be read or a selected name is unknown.
    """

    cargados: tuple[Cargado, ...] = ()
    rechazados: tuple[tuple[str, str], ...] = ()
    avisos: tuple[tuple[str, str], ...] = ()
    encendido: bool = True
    candidatos: tuple[Candidato, ...] = ()
    #: What the controls say of each candidate that could be loaded, by name.
    seleccion: Mapping[str, SelectionDecision] = field(default_factory=dict)
    #: The notices about a reload alone: `avisos` carries them and then the ones
    #: about the controls.
    recargas: tuple[tuple[str, str], ...] = ()


def controles_de(documento: Any, fichero: str) -> tuple[str, ...]:
    """The `control` array of a document, each entry checked by the grammar."""
    crudos = documento.get("control", [])
    if not isinstance(crudos, list):
        raise PluginNoDeclarado(f"control en {fichero} debe ser una lista de textos")
    textos: list[str] = []
    for posicion, crudo in enumerate(crudos, 1):
        try:
            textos.append(str(parse_control(crudo, origin="").text))
        except ValueError as exc:
            raise PluginNoDeclarado(
                f"control en {fichero}, entrada {posicion}: {exc}"
            ) from exc
    return tuple(textos)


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
        if clave not in ("plugins", "control"):
            raise PluginNoDeclarado(f"clave desconocida en {fichero}: {clave!r}")
    controles_de(documento, fichero)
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
    """The declarations of `leer_estado`."""
    return leer_estado(ruta)[0]


def leer_estado(
    ruta: Path | None = None,
) -> tuple[tuple[PluginDeclarado, ...], tuple[str, ...]]:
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
        return (), ()
    try:
        doc = tomlkit.parse(texto)
    except (ValueError, TOMLKitError) as exc:
        raise PluginNoDeclarado(f"{ruta.name} corrupto: {exc}") from exc
    return validar_documento(doc, ruta.name), controles_de(doc, ruta.name)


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


def resolver_origen(
    declaracion: PluginDeclarado, carpeta: Path, proyecto: Path | None = None
) -> Path:
    """The folder of a declared plugin, or the reason it is not admissible.

    `proyecto` is the discovery folder of the project in use, when there is one:
    an absolute source may also be inside it. A relative one is always read
    under the plugins folder and stays in it.
    """
    fuente = declaracion.source.strip()
    if not es_fuente_local(fuente):
        raise PluginNoDeclarado(
            f"la fuente {fuente!r} no es local: este producto carga plugins de "
            "su carpeta, no de un repositorio ni de un mercado"
        )
    ruta = Path(fuente).expanduser()
    if ruta.is_absolute():
        admitida = dentro(ruta, carpeta) or (
            proyecto is not None and dentro(ruta, proyecto)
        )
    else:
        ruta = carpeta / ruta
        admitida = dentro(ruta, carpeta)
    if not admitida:
        raise PluginNoDeclarado(
            f"la fuente {fuente!r} sale de la carpeta de plugins ({carpeta})"
        )
    return ruta


@dataclass(frozen=True, slots=True)
class Candidato:
    """One plugin a read would load, with where it came from.

    `ruta` is the folder to load, or the direct file when `fichero` says so. It
    is None for the ones refused before anything of them is read, and then
    `motivo` says why. `raiz` is the discovery folder of an automatic candidate,
    and None for a declaration of `plugins.toml`.
    """

    declaracion: PluginDeclarado
    origin: Origin = MANIFIESTO
    ruta: Path | None = None
    motivo: str = ""
    raiz: Path | None = None
    fichero: bool = False
    #: The project has a plugin with this name too, and it is left out.
    tapa_al_del_proyecto: bool = False

    def impedimento(self) -> str:
        """Why the inside of a discovered folder must not be read, or ''.

        It walks the folder, so it is asked right before loading and not for a
        candidate that is not going to be loaded.
        """
        if self.ruta is None or self.raiz is None:
            return ""
        return impedimento(self.ruta, self.raiz)


def _raices(
    carpeta: Path, proyecto: Raiz | None, entorno: Mapping[str, str] | None
) -> tuple[tuple[Origin, Path], ...]:
    """The discovery folders that can be read, in order of precedence."""
    comun = raiz_global(carpeta, exacta=carpeta == estado(entorno) / CARPETA)
    # A folder that is both roots is the user's, and it is read once.
    propio = proyecto
    if comun is not None and proyecto is not None and proyecto.ruta == comun.ruta:
        propio = None
    raices = ((GLOBAL, comun), (PROYECTO, propio))
    return tuple(
        (origen, raiz.ruta)
        for origen, raiz in raices
        if raiz is not None and raiz.ruta is not None
    )


def _explicito(
    declaracion: PluginDeclarado, carpeta: Path, proyecto: Path | None
) -> Candidato:
    try:
        ruta = resolver_origen(declaracion, carpeta, proyecto)
    except PluginNoDeclarado as exc:
        return Candidato(declaracion, motivo=str(exc))
    if ruta.is_file():
        return Candidato(
            declaracion,
            motivo=f"la fuente {declaracion.source!r} es un fichero, y solo se "
            "declara una carpeta: un fichero suelto se descubre, sin hooks",
        )
    return Candidato(declaracion, ruta=ruta)


def _descubierto(hallazgo: Hallazgo, origen: Origin, raiz: Path) -> Candidato:
    """A found folder or file as a declaration that authorizes no hook."""
    declaracion = PluginDeclarado(
        name=legible(hallazgo.nombre), source=legible(str(hallazgo.ruta)), hooks=()
    )
    motivo = ""
    try:
        if validar_nombre_descubierto(hallazgo.nombre) != hallazgo.nombre:
            motivo = f"name {declaracion.name!r} no válido: lleva espacios alrededor"
    except PluginNoDeclarado as exc:
        motivo = str(exc)
    if not motivo and hallazgo.destino is None:
        motivo = ENLACE_FUERA
    ruta = None if motivo else hallazgo.destino
    return Candidato(declaracion, origen, ruta, motivo, raiz, hallazgo.fichero)


def _repetido(hallazgo: Hallazgo, origen: Origin, raiz: Path, gana: str) -> Candidato:
    """A second plugin with the name another one of the same folder has."""
    return replace(
        _descubierto(hallazgo, origen, raiz),
        ruta=None,
        motivo=f"en la misma carpeta hay otro plugin con ese nombre, {legible(gana)!r}, "
        "que va antes",
    )


def _sin_alias(lista: list[Candidato]) -> tuple[Candidato, ...]:
    """The same candidates, with every later name of a folder refused.

    The first one keeps the folder. Only an admitted candidate takes one: a
    refused source was never going to be loaded.
    """
    duenos: dict[Path, str] = {}
    salida: list[Candidato] = []
    for candidato in lista:
        if candidato.ruta is not None:
            nombre = candidato.declaracion.name
            dueno = duenos.setdefault(candidato.ruta.resolve(), nombre)
            if dueno != nombre:
                que, uno = (
                    ("el mismo fichero", "un fichero")
                    if candidato.fichero
                    else ("la misma carpeta", "una carpeta")
                )
                candidato = replace(
                    candidato,
                    ruta=None,
                    motivo=f"es {que} que el plugin {dueno!r}, que va "
                    f"antes: {uno} no se carga dos veces",
                )
        salida.append(candidato)
    return tuple(salida)


def candidatos(
    declaraciones: tuple[PluginDeclarado, ...],
    entorno: Mapping[str, str] | None = None,
    cwd: Path | str | None = None,
    nombre: str | None = None,
) -> tuple[Candidato, ...]:
    """What a read would load, in order, with nothing loaded yet.

    The order is the precedence: the declarations as `plugins.toml` lists them,
    then the ones of the plugins folder, then the ones of the project `cwd`,
    each by name: a project never replaces a plugin of the user (ADR-0089), and
    the one it brings under a taken name is marked on the winner. A discovered
    one that a declaration replaces is dropped in silence; inside one folder
    nobody overrides anybody, so there the later one is a refusal. Only then a folder that two
    names share is given to the first and refused to the rest.

    `nombre` answers with that one candidate, or with none when nobody has it.
    Its siblings are not listed, so nothing is said about them either.
    """
    carpeta = carpeta_de_plugins(entorno)
    proyecto = raiz_de_proyecto(cwd)
    propia = proyecto.ruta if proyecto is not None else None
    raices = _raices(carpeta, proyecto, entorno)
    if nombre is not None:
        for declaracion in declaraciones:
            if declaracion.name == nombre:
                return (_explicito(declaracion, carpeta, propia),)
        return _elegido(nombre, raices, entorno)
    lista = [_explicito(d, carpeta, propia) for d in declaraciones]
    if proyecto is not None and proyecto.ruta is None:
        donde = "/".join(CARPETA_DE_PROYECTO)
        lista.append(
            Candidato(PluginDeclarado(donde, donde), PROYECTO, motivo=ENLACE_FUERA)
        )
    hallazgos = [(h, o, raiz) for o, raiz in raices for h in listar(raiz)]
    del_terminal = reclamados((h.nombre for h, _, _ in hallazgos), entorno=entorno)
    duenos = {d.name: (MANIFIESTO, d.name) for d in declaraciones}
    for hallazgo, origen, raiz in hallazgos:
        if hallazgo.nombre in del_terminal:
            continue
        if hallazgo.nombre not in duenos:
            duenos[hallazgo.nombre] = (origen, hallazgo.ruta.name)
            lista.append(_descubierto(hallazgo, origen, raiz))
            continue
        origen_que_gana, gana = duenos[hallazgo.nombre]
        if origen_que_gana == origen:
            lista.append(_repetido(hallazgo, origen, raiz, gana))
        elif origen == PROYECTO:
            lista = [
                replace(c, tapa_al_del_proyecto=True)
                if c.declaracion.name == hallazgo.nombre
                else c
                for c in lista
            ]
    return _sin_alias(lista)


def _elegido(
    nombre: str,
    raices: tuple[tuple[Origin, Path], ...],
    entorno: Mapping[str, str] | None,
) -> tuple[Candidato, ...]:
    """The discovered plugin called `nombre`, from the first folder that has it."""
    try:
        if validar_nombre_descubierto(nombre) != nombre:
            return ()
    except PluginNoDeclarado:
        return ()
    if reclamados((nombre,), entorno=entorno):
        return ()
    hallados = [
        (h, origen, raiz)
        for origen, raiz in raices
        if (h := buscar(raiz, nombre)) is not None
    ]
    if not hallados:
        return ()
    elegido = _descubierto(*hallados[0])
    return (replace(elegido, tapa_al_del_proyecto=len(hallados) > 1),)


def ignorados(candidatos: tuple[Candidato, ...]) -> tuple[tuple[str, str], ...]:
    """The warning of each plugin of the project that lost its name."""
    return tuple(
        (
            c.declaracion.name,
            "el plugin del proyecto se ignora: el nombre ya es de uno del usuario",
        )
        for c in candidatos
        if c.tapa_al_del_proyecto
    )


def sin_declarar(nombre: str) -> str:
    """The reason of a NAME that neither the manifest nor the discovery has."""
    return f"el plugin {nombre!r} no está declarado en plugins.toml"


def partes_de(candidato: Candidato) -> Partes | None:
    """What puts on a loaded plugin of `candidato` where its parts are now.

    None for a direct file, which is its own part. A discovered folder has to be
    the one that was checked also after the load: the parts are paths, and they
    would be somebody else's.
    """
    if candidato.fichero:
        return None
    origin, raiz = candidato.origin, candidato.raiz

    def _partes(ruta: Path, plugin: PluginCargado) -> PluginCargado:
        # The one of a cached plugin stays: `_al_dia` says the one it has now.
        de = origin if plugin.entries is None else plugin.entries.origin
        try:
            partes = resolve_entries(ruta.resolve() if raiz is None else ruta, de)
        except EntriesRefused as exc:
            raise PluginNoCargable(
                f"las partes del plugin {ruta.name!r} no se pudieron resolver: {exc}"
            ) from exc
        if raiz is not None and destino_dentro(ruta, raiz) != ruta:
            raise PluginNoCargable(CAMBIADA)
        return replace(plugin, entries=partes)

    return _partes


def cargador_de(candidato: Candidato) -> Callable[[Path], PluginCargado]:
    """The loader of `candidato`: what is read of it, plus where its parts are.

    It is the one the registry is given, so parts that stop resolving keep the
    last good plugin like any other broken declaration. A direct file is taken
    as it is.
    """
    nombre, origin = candidato.declaracion.name, candidato.origin
    partes = partes_de(candidato)

    def _fichero(ruta: Path) -> PluginCargado:
        return tomar_fichero(ruta, nombre, origin)

    if partes is None:
        return _fichero

    def _carpeta(ruta: Path) -> PluginCargado:
        return partes(ruta, cargar(ruta))

    return _carpeta


def _al_dia(plugin: PluginCargado, candidato: Candidato) -> PluginCargado:
    """`plugin` with what depends on how it was found and not on its files.

    The registry answers by the path and the files, and neither changes when a
    plugin is declared, or when a direct file is reached by another name.
    """
    if plugin.entries is not None and plugin.entries.origin != candidato.origin:
        entries = replace(plugin.entries, origin=candidato.origin)
        plugin = replace(plugin, entries=entries)
    if candidato.fichero and plugin.name != candidato.declaracion.name:
        plugin = replace(plugin, name=candidato.declaracion.name)
    return plugin


def cargar_declarados(
    ruta: Path | None = None,
    entorno: Mapping[str, str] | None = None,
    registro: Registro | None = None,
    nombre: str | None = None,
    cwd: Path | str | None = None,
) -> Resultado:
    """Load and verify what is declared and what is discovered, or only `nombre`.

    One plugin failing never takes the others down: its refusal is recorded with
    its reason and the rest are still loaded. With the switch off
    (`MAG_PLUGINS=0`) nothing is even read. The order, and which of two plugins
    with one name or one folder stays, is `candidatos`'.

    `cwd` is the project whose `.opencode/plugins/` is discovered too. Without
    one only the plugins folder is: the directory of this process never takes
    its place.

    `registro` is the reload cache of K-7 (`recarga.Registro`), and it is a
    parameter so that this function stays one reader: with none, every call
    reads the disk from scratch, which is what a process that lives for one
    command wants; with one, the plugin whose declaration did not change is not
    read again, the one that changed is, and the one whose declaration broke
    keeps running with the last good one. The manifest is read on every call
    whichever it is: what stops being declared stops running here, cache or no
    cache.

    `nombre` selects one plugin: the whole manifest is still validated, an
    unknown name is refused before anything is loaded, and only the match is
    loaded (a selected read is not the read of the folder, and it must not evict
    or report siblings).
    """
    if not activado(entorno):
        return Resultado(encendido=False)
    topes = desde_entorno(entorno)
    cargados: list[Cargado] = []
    rechazados: list[tuple[str, str]] = []
    avisos: list[tuple[str, str]] = []
    ruta = ruta if ruta is not None else ruta_del_manifiesto(entorno)
    try:
        declaraciones, controles = leer_estado(ruta)
    except PluginNoDeclarado as exc:
        return Resultado(rechazados=(("plugins.toml", str(exc)),))
    capas = leer_capas(controles, cwd, ruta)
    seleccion: dict[str, SelectionDecision] = {}
    lista = candidatos(declaraciones, entorno, cwd, nombre)
    if nombre is not None and not lista:
        return Resultado(rechazados=((nombre, sin_declarar(nombre)),))
    for candidato in lista:
        declaracion, origen = candidato.declaracion, candidato.ruta
        if origen is None:
            rechazados.append((declaracion.name, candidato.motivo))
            continue
        decision = decidir(
            declaracion.name, capas, del_proyecto=candidato.origin == PROYECTO
        )
        seleccion[declaracion.name] = decision
        if not decision.enabled:
            continue
        if len(cargados) >= topes.plugins_activos:
            rechazados.append(
                (
                    declaracion.name,
                    f"ya hay {topes.plugins_activos} plugins admitidos, que es el "
                    "tope (MAG_PLUGINS_PLUGINS_ACTIVOS)",
                )
            )
            continue
        motivo = candidato.impedimento()
        if motivo:
            rechazados.append((declaracion.name, motivo))
            continue
        if registro is None:
            try:
                plugin = cargador_de(candidato)(origen)
            except PluginNoCargable as exc:
                rechazados.append((declaracion.name, str(exc)))
                continue
        else:
            vigente = registro.cargar(
                origen, cargador_de(candidato), partes_de(candidato)
            )
            if vigente.cargado is None:
                rechazados.append((declaracion.name, vigente.motivo))
                continue
            plugin = _al_dia(vigente.cargado, candidato)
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
                origin=candidato.origin,
            )
        )
    # The warnings are about the whole inventory, also when one name is read.
    todos = lista if nombre is None else candidatos(declaraciones, entorno, cwd)
    ids = tuple(c.declaracion.name for c in todos if c.ruta is not None)
    propios = tuple(c.declaracion.name for c in todos if c.origin == PROYECTO)
    return Resultado(
        cargados=tuple(cargados),
        rechazados=tuple(rechazados),
        avisos=(
            *avisos,
            *capas.avisos,
            *ignorados(todos),
            *sin_coincidencia(capas, ids, propios),
        ),
        recargas=tuple(avisos),
        seleccion=seleccion,
        encendido=True,
        candidatos=lista,
    )
