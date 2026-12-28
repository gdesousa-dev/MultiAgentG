"""The terminal plugins: the family of the plugin system that runs in the terminal (B-33).

A terminal plugin is the CLI-only family of the plugin system this package
already has (P-122): the same plugins folder, the same state directory and the
same gate, with its own configuration —`plugins_terminal.toml`, apart from
`plugins.toml`. That separation is the whole point, and it answers three
questions the general family does not:

- **configured apart.** `plugins.toml` declares what a plugin may run *inside
  the turn* (its hooks, behind the execution gate); this manifest declares
  what the *terminal* mounts. Two different questions, so two files, and
  neither is folded into the other;
- **survives a remote server.** The declaration is read from the state
  directory the terminal names —`MULTIAGENTG_HOME`, the same one
  `doctor.default_state_dir` resolves— and never from the server: the server
  answers for the turn's side (`GET /api/plugins`, `superficie`), and nothing
  of this family's list is the server's to give. A server started over
  another state folder (`mag server --data-dir`), or on another machine in a
  setup that has one, leaves the list exactly as it is declared;
- **ordered, and with options.** The entries are processed **in order**, which
  is what an ordered enable/disable needs: `*` turns everything discovered
  on, a `-` before an id or before a prefix wildcard turns matching plugins
  off, and a later id turns a plugin back on, because the last entry that
  names it wins. An entry may be an object with `options`, and those options
  travel with the plugin: whoever mounts it receives them next to its name,
  in the position the manifest gave it.

What this family does NOT have, on purpose:

- **no second loader and no second format.** The plugins are the folders of
  the plugins folder the general family already reads (`config.carpeta`): a
  directory carries both entries together —the hooks of the turn and the one
  the terminal mounts—, which is how the reference product keeps both entries
  of a package in one directory;
- **no execution path of its own.** A terminal plugin whose directory carries
  hooks exposes them through the general family, and running them goes through
  the same execution gate every other command surface goes through
  (`gate_superficies` wraps `HookExecutor.execute`), so a terminal plugin
  cannot escape it. What this module decides is state, never permission;
- **no new environment knob.** The `MAG_PLUGINS` switch of the system turns
  this family off with the rest of it, and there is one plugins folder, so
  there is no second place for a plugin to hide.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tomlkit.exceptions import TOMLKitError

from multiagentg.domain.plugin_selection import is_plugin_id, matches, parse_control
from multiagentg.infrastructure.plugins.config import activado
from multiagentg.infrastructure.plugins.config import carpeta as carpeta_de_plugins
from multiagentg.infrastructure.plugins.config import estado as estado_del_producto
from multiagentg.infrastructure.plugins.manifiesto import PluginNoDeclarado
from multiagentg.infrastructure.plugins.selection import etiquetas, redacted_options

#: The manifest of this family, in the state directory and apart from
#: `plugins.toml`: the configuration of the terminal is the terminal's own.
FICHERO = "plugins_terminal.toml"
#: The key the ordered entries live under: one list, processed in order.
CLAVE = "plugins"
#: The keys an object entry accepts. Anything else is unknown and is refused.
CAMPOS = frozenset({"name", "options"})


@dataclass(frozen=True, slots=True)
class Entrada:
    """One entry of the ordered list: what it names, and what it does to it.

    `apagado` is the `-` before the id. `opciones` is only filled by the
    object form: a bare id turns a plugin on with the options it already had,
    which is what makes `["-x", "x"]` give a plugin back its own ones.
    `texto` is the entry as written, and it is what the reasons quote.
    """

    id: str
    apagado: bool
    opciones: Mapping[str, Any]
    texto: str


@dataclass(frozen=True, slots=True)
class PluginTerminal:
    """One terminal plugin, as the ordered list leaves it.

    `activo` is the state the LAST entry that named it left it in and `motivo`
    the entry that decided it, so the order is visible in the answer and not
    only in the manifest. `opciones` survives a plugin being turned off and
    back on. `carpeta` is the folder the discovery found it in, the same one
    the general family would load its hooks from.
    """

    nombre: str
    activo: bool
    motivo: str
    opciones: Mapping[str, Any] = field(default_factory=dict, repr=False)
    carpeta: str = ""
    #: This family mounts only the plugins folder, and never a runtime.
    origin: Literal["global-discovery"] = "global-discovery"
    deciding_control: str | None = None
    control_origin: Literal["terminal"] | None = None
    runtime_grant: None = None

    @property
    def enabled(self) -> bool:
        return self.activo

    def opciones_a_la_vista(self) -> str:
        """`k=v` of the options as they may be shown, or '' without any."""
        visibles = redacted_options(dict(self.opciones))
        return ", ".join(
            f"{clave}={valor if isinstance(valor, str) else repr(valor)}"
            for clave, valor in visibles.items()
        )

    def etiquetas(self) -> tuple[str, ...]:
        """The selection fields of a text view."""
        return etiquetas(
            {
                "enabled": self.enabled,
                "origin": self.origin,
                "deciding_control": self.deciding_control,
                "control_origin": self.control_origin,
                "options": redacted_options(dict(self.opciones)),
                "runtime_grant": self.runtime_grant,
            }
        )


@dataclass(frozen=True, slots=True)
class Resultado:
    """What the manifest and the discovery give: the ordered plugins, the refusals.

    `plugins` keeps the order of the manifest: the position of each plugin is
    the first entry that named it —a wildcard expands in the order the
    discovery found the folders—, and the state each one has is the one the
    last entry that named it left. `rechazados` carries `(entrance, reason)`:
    an entry that matched nothing, a folder whose name can never be named, a
    manifest that is not well formed. With the switch off (`MAG_PLUGINS=0`)
    nothing is even read, which is what `encendido` says.
    """

    plugins: tuple[PluginTerminal, ...] = ()
    rechazados: tuple[tuple[str, str], ...] = ()
    encendido: bool = True

    @property
    def activos(self) -> tuple[PluginTerminal, ...]:
        """The ones in use, in the order the manifest gave them."""
        return tuple(p for p in self.plugins if p.activo)


def es_id_valido(texto: str) -> bool:
    """True for a name this family can be declared by."""
    return is_plugin_id(texto)


def ruta_del_manifiesto(entorno: Mapping[str, str] | None = None) -> Path:
    """`plugins_terminal.toml` of the state directory: this family's own manifest."""
    return estado_del_producto(entorno) / FICHERO


def leer_manifiesto(ruta: Path | None = None) -> tuple[Entrada, ...]:
    """The ordered entries of `plugins_terminal.toml`, validated.

    Same shape as `registro.leer_manifiesto` for `plugins.toml`: TOML with
    tomlkit, an unknown key refused with its reason, and a file that does not
    exist is simply empty —nobody declared a terminal plugin, so nothing of
    this family runs, which is the safe side. Nothing is corrected on the way
    in: a value outside the rules is a refusal with its reason.
    """
    import tomlkit

    ruta = ruta if ruta is not None else ruta_del_manifiesto()
    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except OSError:
        return ()
    try:
        doc = tomlkit.parse(texto)
    except (ValueError, TOMLKitError) as exc:
        raise PluginNoDeclarado(f"{ruta.name} corrupto: {exc}") from exc
    for clave in doc:
        if clave != CLAVE:
            raise PluginNoDeclarado(f"clave desconocida en {ruta.name}: {clave!r}")
    crudas = doc.get(CLAVE, None)
    if crudas is None:
        return ()
    if not isinstance(crudas, list):
        raise PluginNoDeclarado(
            f"{CLAVE} debe ser una lista de entradas ordenadas, "
            f"no {type(crudas).__name__}"
        )
    return tuple(_entrada(cruda) for cruda in crudas)


def _entrada(cruda: object) -> Entrada:
    """One validated entry: a string, or a table with `name` and `options`."""
    if isinstance(cruda, str):
        return _entrada_de_texto(cruda)
    if isinstance(cruda, Mapping):
        return _entrada_de_tabla(cruda)
    raise PluginNoDeclarado(
        "cada entrada de la lista es un id —con '-' delante para apagarlo— o "
        f"una tabla con name y options: {type(cruda).__name__} no es ninguna"
    )


def _entrada_de_texto(cruda: str) -> Entrada:
    texto = cruda.strip()
    if not texto:
        raise PluginNoDeclarado("una entrada vacía no nombra ningún plugin")
    apagado = texto.startswith("-")
    identificador = texto[1:].strip() if apagado else texto
    if not identificador:
        raise PluginNoDeclarado(f"'{texto}' no nombra ningún plugin")
    try:
        parse_control(identificador, origin="terminal")
    except ValueError:
        identificador = ""
    if not identificador or identificador.startswith("-"):
        raise PluginNoDeclarado(
            f"id no válido en la entrada {texto!r}: minúsculas, cifras, punto, "
            "guión y guión bajo, y como mucho un comodín ('*' o 'prefijo.*')"
        )
    return Entrada(id=identificador, apagado=apagado, opciones={}, texto=texto)


def _entrada_de_tabla(cruda: Mapping) -> Entrada:
    datos = dict(cruda)
    desconocidas = sorted(set(datos) - CAMPOS)
    if desconocidas:
        raise PluginNoDeclarado(
            "campo desconocido en la entrada del plugin: "
            + ", ".join(repr(c) for c in desconocidas)
            + f" (uno de {', '.join(sorted(CAMPOS))})"
        )
    nombre = datos.get("name")
    if not isinstance(nombre, str) or not nombre.strip():
        raise PluginNoDeclarado(
            "la entrada con opciones necesita 'name' como texto no vacío"
        )
    nombre = nombre.strip()
    if not es_id_valido(nombre):
        raise PluginNoDeclarado(
            f"id no válido en la entrada {nombre!r}: la forma con opciones "
            "nombra UN plugin (minúsculas, cifras, punto, guión y guión bajo)"
        )
    opciones = datos.get("options", {})
    if not isinstance(opciones, Mapping):
        raise PluginNoDeclarado(
            f"options de {nombre!r} debe ser una tabla, no {type(opciones).__name__}"
        )
    return Entrada(
        id=nombre,
        apagado=False,
        opciones=dict(opciones),
        texto=f"{nombre} con opciones",
    )


def _motivo(entrada: Entrada) -> str:
    if entrada.apagado:
        return f"apagado por {entrada.texto!r}"
    return f"activado por {entrada.texto!r}"


def _descubrir(
    entorno: Mapping[str, str] | None,
) -> tuple[dict[str, Path], tuple[tuple[str, str], ...]]:
    """The ids the plugins folder offers, and the folders that can never be named.

    Discovery is the plugins folder itself —the one the general family loads
    from—, because a directory carries both families together. A folder whose
    name is not an id is listed with its reason instead of being skipped in
    silence: no entry can ever name it, and a reader deserves to know why
    nothing happens with it.
    """
    carpeta = carpeta_de_plugins(entorno)
    if not carpeta.is_dir():
        return {}, ()
    try:
        hijos = sorted(hijo for hijo in carpeta.iterdir() if hijo.is_dir())
    except OSError:
        return {}, ()
    ids: dict[str, Path] = {}
    rechazados: list[tuple[str, str]] = []
    for hijo in hijos:
        if es_id_valido(hijo.name):
            ids[hijo.name] = hijo
        else:
            rechazados.append(
                (
                    hijo.name,
                    f"el nombre de la carpeta no es un id de plugin: no puede "
                    f"nombrarse en {FICHERO}",
                )
            )
    return ids, tuple(rechazados)


def resolver(
    ruta: Path | None = None, entorno: Mapping[str, str] | None = None
) -> Resultado:
    """The terminal plugins in force: the ordered list, decided entry by entry.

    Three steps, in this order, and none of them invents anything:

    1. **discover** the ids of the plugins folder, the same one the general
       family reads;
    2. **read** `plugins_terminal.toml`, the terminal's own manifest, and
       validate every entry;
    3. **process** the entries in order over the discovered ids: `*` turns
       everything on, a `-` turns the matching ones off, a later id turns a
       plugin back on, and the object form turns one on *with its options*.
       The last entry that names a plugin decides its state; the first one
       gives it its position in the answer.

    An entry that names nothing —a typo in an id, a wildcard that matches no
    folder— is refused with its reason, and one plugin failing never takes the
    others down. The answer is a function of the state directory the terminal
    names, never of what a server says, which is why a server that runs
    somewhere else cannot take the list away.
    """
    if not activado(entorno):
        return Resultado(encendido=False)
    ids, rechazados = _descubrir(entorno)
    ruta = ruta if ruta is not None else ruta_del_manifiesto(entorno)
    try:
        entradas = leer_manifiesto(ruta)
    except PluginNoDeclarado as exc:
        return Resultado(rechazados=(*rechazados, (FICHERO, str(exc))))
    estado: dict[str, PluginTerminal] = {}
    for entrada in entradas:
        coinciden = [i for i in ids if matches(entrada.id, i)]
        if not coinciden:
            conocido = f" (descubiertos: {', '.join(ids)})" if ids else ""
            rechazados = (
                *rechazados,
                (entrada.texto, f"ningún plugin descubierto se nombra así{conocido}"),
            )
            continue
        for identificador in coinciden:
            previo = estado.get(identificador)
            opciones = dict(entrada.opciones)
            if not opciones and previo is not None:
                opciones = dict(previo.opciones)
            estado[identificador] = PluginTerminal(
                nombre=identificador,
                activo=not entrada.apagado,
                motivo=_motivo(entrada),
                opciones=opciones,
                carpeta=str(ids[identificador]),
                deciding_control=entrada.texto,
                control_origin="terminal",
            )
    return Resultado(plugins=tuple(estado.values()), rechazados=rechazados)


def ids_declarados(
    ruta: Path | None = None, entorno: Mapping[str, str] | None = None
) -> frozenset[str]:
    """Every id of the plugins folder this family's manifest names.

    It is `reclamados` over what the plugins folder offers, wildcards included.
    """
    ids, _ = _descubrir(entorno)
    return reclamados(ids, ruta, entorno)


def reclamados(
    nombres: Iterable[str],
    ruta: Path | None = None,
    entorno: Mapping[str, str] | None = None,
) -> frozenset[str]:
    """The ones of `nombres` this family's manifest names, on or off.

    The general family's discovery asks it: a folder the terminal manifest
    claims is the terminal's, so it is not discovered for the turn. The names
    come from the caller, so asking about one looks at no folder. A manifest
    that cannot be read names nothing here —doubling a refusal whose reason is
    the manifest itself would hide it instead of showing it—, and this family's
    own answer says what is wrong with the file.
    """
    ruta = ruta if ruta is not None else ruta_del_manifiesto(entorno)
    try:
        entradas = leer_manifiesto(ruta)
    except PluginNoDeclarado:
        return frozenset()
    return frozenset(
        nombre for nombre in nombres if any(matches(e.id, nombre) for e in entradas)
    )
