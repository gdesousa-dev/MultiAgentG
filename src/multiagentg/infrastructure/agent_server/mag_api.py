"""APIs mag para la UI unificada: prefs, hooks, projects y worktrees.

Persistencia en TOML del state dir (tomlkit, sin comentarios rotos).
Git real para worktrees, solo dentro de proyectos registrados.
"""

import asyncio
import json
import logging
import math
import os
import re
import subprocess
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.hooks import Recordada
from multiagentg.domain import agent_profiles, config, diagnostics, private_destinations
from multiagentg.domain.agent_def import (
    CALL_KINDS,
    CAMPOS,
    AgentDefinition,
    AgentDefinitionError,
    AgentInvocation,
    acotada,
    can_be_invoked,
    definicion,
    fusionar,
    legacy_mode_alias,
)
from multiagentg.domain.brain import PROFILE_NAME
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import presupuesto
from multiagentg.infrastructure.agent_server.limite_intentos import LimiteIntentos
from multiagentg.infrastructure.git_seguro import endurecer
from multiagentg.infrastructure.managed_config import ManagedConfigError

HOOKS_CONOCIDOS = ("pre_tool", "post_tool", "pre_message", "post_message")
MODOS_HOOK = ("allow", "deny", "ask")

#: The modifiers a keybind may carry, with the single key it binds. It is the
#: vocabulary the interface already reads a combo with (`mag-shortcuts.ts`:
#: split on "+", the last part is the key, the rest are modifiers), so the map
#: cannot declare a combo nothing knows how to press. They live in the
#: published schema (`domain/config.py`), next to the type that refuses a
#: combo, so the vocabulary and the refusal are declared once.
MODIFICADORES_TECLA = config.MODIFICADORES_TECLA

#: The actions the keybind map declares. It is a list and not "whatever keys
#: the file has" so that a consumer —the interface today, the terminal
#: interface (B-31) when it reads the map— can walk the map without knowing
#: which names this revision happened to write. An action is added to the
#: schema and the interface's Shortcuts section shows it, because it renders
#: what the map carries.
ACCIONES_TECLA = config.claves_de("shortcuts")

#: The defaults of `prefs.toml`, and the keys valid without an announced one,
#: DERIVED from the published schema (`domain/config.py`, B-18). The contract
#: of the file is declared once —there: types, allowed values, defaults— and
#: what a read projects where the document says nothing, what a write accepts
#: as a key and what the validation refuses all follow from it, so no reader
#: carries a second copy of the same rule. The values are the product's own;
#: the guide `docs/guides/config-schema.md` says the same in prose.
PREFS_DEFECTO = config.defectos()

#: Keys that are valid without a value in the default (`PREFS_DEFECTO`): the
#: default is a contract another revision compares (P-118), so a key can be
#: valid —written, read and validated— without being announced in it.
#: `agent.definition` (P-125) is the one today, and the schema says so per key.
CLAVES_SIN_DEFECTO = config.claves_sin_defecto()

#: Folder of the per-project configuration layer (P-120), inside the project's
#: working directory. It carries the SAME file names as the state folder
#: (`prefs.toml`, `permisos.toml`, `hooks.toml`), so a key keeps one meaning
#: in the two layers and one validation serves both.
CARPETA_MAG = ".mag"

_NOMBRE = re.compile(r"[a-z0-9_-]{1,32}")


class MagApiError(ValueError):
    """Error 4xx con mensaje para la UI."""


class SystemRulesError(MagApiError):
    """The rules in force are the system's, so the state's cannot be edited (409)."""


def _base():
    from multiagentg.infrastructure import doctor

    return doctor.default_state_dir()


def _version_del_producto() -> str:
    """The version this build runs: the same one `mag version` says (P-037).

    The update check derives it from the installed distribution, and the answer
    of a disabled policy has to name the same number: an answer that says
    "unknown" would be a second version of the truth.
    """
    from multiagentg import __version__

    return str(__version__)


def _ruta_de_lectura(ruta: Path) -> Path:
    """The file that is answered for `ruta`: the TOML one, or its `.jsonc` twin.

    A `.jsonc` beside the named TOML file is read when the TOML one is not
    there (F-4): a user who brought a configuration in JSONC does not have to
    rename it, and the file that exists is the one that governs. With both
    present the TOML one wins, and a write keeps writing the TOML name, so the
    product never rewrites a file it did not write.
    """
    if ruta.suffix.lower() == ".jsonc":
        return ruta
    try:
        ruta.lstat()
    except FileNotFoundError, NotADirectoryError:
        hermana = ruta.with_suffix(".jsonc")
        if hermana.is_file():
            return hermana
    except OSError:
        # Something is there: the read that follows says why it cannot be read,
        # and the twin does not stand in for it.
        return ruta
    return ruta


def _leer_toml(ruta: Path, defecto: dict):
    """The configuration file as ONE document: TOML, or JSONC (F-4).

    A file whose extension is `.jsonc` —or whose content starts with `{`,
    which TOML cannot— goes through `config_jsonc`, which strips its comments
    and its trailing commas and builds the same document `tomlkit.parse` would
    have built for the equivalent TOML: sections that are tables, values that
    are the items tomlkit makes, the same key order. Downstream of this
    function there is no second shape to know about, only a document.

    A JSONC that is not valid JSONC is an error with its line and its reason,
    in the same shape the TOML one has always been refused with —a name, a
    reason—, and never an empty configuration: a file nobody can read must not
    be answered as if nobody had written it.

    Only a file that is not there answers `defecto`. One that is there and the
    system refuses to open —a lock, an ACL, a link to nothing— is an error too:
    a default in its place would lift what the file forbids, and a write that
    started from it would erase the file.
    """
    import tomlkit

    ruta = _ruta_de_lectura(ruta)
    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError) as exc:
        if ruta.is_symlink():
            raise MagApiError(
                f"{ruta.name} cannot be read: a link that points to nothing"
            ) from exc
        return tomlkit.item(defecto)
    except UnicodeDecodeError as exc:
        raise MagApiError(f"{ruta.name} cannot be read: it is not UTF-8 text") from exc
    except OSError as exc:
        raise MagApiError(
            f"{ruta.name} cannot be read: {exc.strerror or type(exc).__name__}"
        ) from exc
    try:
        return _analizar(ruta, texto)
    except ValueError as exc:
        raise MagApiError(f"{ruta.name} corrupto: {exc}") from exc


def _analizar(ruta: Path, texto: str):
    """The document of one configuration text; `ValueError` when it is not one."""
    import tomlkit

    from multiagentg.infrastructure.agent_server import config_jsonc

    if config_jsonc.es_jsonc(ruta, texto):
        return config_jsonc.documento_de(texto)
    return tomlkit.parse(texto)


# --- The system layer --------------------------------------------------------
#
# What the machine's administrator declares wins over the state folder and over
# a project, per key. It is read from the system directory and never written,
# and anything in it that cannot be honoured raises `ManagedConfigError`: no
# lower layer and no default stands in for it.


def fuente_de_sistema(nombre: str) -> managed_config.Source:
    """The system file `nombre` as it is found, without judging its content."""
    return managed_config.read_source(
        managed_config.SYSTEM,
        managed_config.current_system_directory() / nombre,
        _analizar,
        jsonc=True,
    )


@contextmanager
def _gestionada(fuente: managed_config.Source):
    """A refusal of a system document, told as a refusal of the administrator's."""
    try:
        yield
    except MagApiError as exc:
        raise ManagedConfigError(f"{fuente.path}: {exc}") from exc


def _documento_de_sistema(nombre: str):
    """`(source, document)` of one system file; the document is None when the
    file is not there. A file that is there and cannot be read, parsed or that
    carries a credential raises."""
    fuente = fuente_de_sistema(nombre)
    fuente.require()
    if fuente.data is None:
        return fuente, None
    with _gestionada(fuente):
        _rechazar_secretos(fuente.data, nombre)
    return fuente, fuente.data


def _defectos_externos() -> dict[str, dict[str, object]]:
    """The keys each section other modules model accepts, with the value in force
    where nobody declares one, told by its model."""
    from multiagentg.domain import server_env
    from multiagentg.domain.budget import Budget
    from multiagentg.domain.codemode import CodeModePolicy
    from multiagentg.domain.imagegen import ImageGenPolicy
    from multiagentg.domain.websearch import WebsearchPolicy

    return {
        "presupuesto": Budget.off().payload(),
        "websearch": WebsearchPolicy().payload(),
        "code_mode": CodeModePolicy().payload(),
        "image_gen": ImageGenPolicy().payload(),
        "server": {
            server_env.CLAVE_HOSTNAME: "",
            server_env.CLAVE_CORS: [],
            server_env.CLAVE_ENV: {},
        },
        private_destinations.SECTION: {private_destinations.KEY: []},
        diagnostics.SECTION: diagnostics.DiagnosticsPolicy().payload(),
    }


def _rechazar_claves_ignoradas(doc) -> None:
    """Refuse the keys the models would ignore: one level below what `_aplicar`
    checks, and the sections it does not see.

    A mistyped key of the administrator is a restriction that is not applied:
    the default would stand in for it without a word.
    """
    externas = _defectos_externos()
    for seccion, valores in doc.items():
        if not isinstance(valores, Mapping):
            continue
        for clave, valor in valores.items():
            if seccion in externas:
                if clave not in externas[seccion]:
                    raise MagApiError(f"clave desconocida: {seccion}.{clave}")
                continue
            entrada = config.entrada(seccion, clave)
            if entrada is None or not isinstance(valor, Mapping):
                continue
            for hija in valor:
                if hija not in entrada.tabla:
                    raise MagApiError(f"clave desconocida: {seccion}.{clave}.{hija}")


def _prefs_de_sistema() -> tuple[dict, dict]:
    """The system `prefs`: `(projected sections, external sections)`.

    The projected ones come out resolved against the system directory and
    validated on their own, so an invalid one is told apart from a lower layer's
    mistake. The external ones stay as declared: their keys are checked here and
    their values by their own readers. Any other section or key is refused.
    """
    fuente, doc = _documento_de_sistema("prefs.toml")
    if doc is None:
        return {}, {}
    proyectadas: dict = {}
    externas: dict = {}
    with _gestionada(fuente):
        for seccion, valores in doc.items():
            if seccion in config.SECCIONES_EXTERNAS:
                if not isinstance(valores, Mapping):
                    raise MagApiError(f"{seccion} debe ser objeto")
                externas[seccion] = dict(valores)
            elif seccion in PREFS_DEFECTO:
                proyectadas[seccion] = (
                    dict(valores) if isinstance(valores, Mapping) else valores
                )
            else:
                raise MagApiError(f"sección desconocida: {seccion!r}")
        _rechazar_claves_ignoradas(doc)
        _sustituir_en(proyectadas, fuente.folder)
        import tomlkit

        ensayo = tomlkit.document()
        _aplicar(ensayo, proyectadas)
        _validar_prefs(_proyectar(ensayo))
    return proyectadas, externas


def prefs_de_reserva() -> dict:
    """The defaults with the system layer over them.

    It is what a reader that degrades falls back to when a lower layer cannot be
    read: without a system file, exactly the defaults.
    """
    import tomlkit

    doc = tomlkit.document()
    proyectadas, _ = _prefs_de_sistema()
    if proyectadas:
        _aplicar(doc, proyectadas)
    return _proyectar(doc)


def _hooks_de_sistema() -> dict[str, str]:
    """The hook modes the system declares."""
    fuente, doc = _documento_de_sistema("hooks.toml")
    if doc is None:
        return {}
    with _gestionada(fuente):
        for nombre in doc:
            _validar_hook(nombre, doc[nombre])
    return {nombre: str(doc[nombre]) for nombre in doc}


def reglas_de_sistema() -> list[dict[str, str]] | None:
    """The rule list the system declares, or None when it declares none.

    `reglas` is the only key: remembered approvals belong to the state folder.
    """
    fuente, doc = _documento_de_sistema("permisos.toml")
    if doc is None:
        return None
    with _gestionada(fuente):
        for clave in doc:
            if clave != "reglas":
                raise MagApiError(f"clave desconocida: {clave!r}")
        if "reglas" not in doc:
            return None
        return _reglas_de(doc["reglas"])


def _agentes_de_sistema() -> tuple[managed_config.Source, list]:
    """The `[[agents]]` tables of the system, each one named and of known fields."""
    fuente, doc = _documento_de_sistema("agents.toml")
    if doc is None:
        return fuente, []
    with _gestionada(fuente):
        tablas = _tablas_de(doc, "agents.toml")
        for tabla in tablas:
            if _nombre_de(tabla) is None:
                raise MagApiError("cada agente debe ser una tabla con nombre")
            desconocidos = sorted(set(tabla) - CAMPOS)
            if desconocidos:
                raise MagApiError(f"campo desconocido: {', '.join(desconocidos)}")
    return fuente, tablas


def _guardar_toml(ruta: Path, doc) -> None:
    import tomlkit

    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        raise MagApiError(f"no se puede escribir {ruta.name}: {exc}") from exc


def _claves_validas(seccion: str) -> tuple[str, ...]:
    """The keys a section accepts, from the published schema: the ones in the
    default plus the ones valid without a value in it (`CLAVES_SIN_DEFECTO`)."""
    return config.claves_de(seccion)


def _proyectar(doc) -> dict:
    """The sections of the document, with the default where it says nothing.

    A key valid without an announced value (`agent.definition`, P-125) comes
    out only when the document has it: the default is a contract another
    revision compares (P-118), so no key is invented for it.
    """
    salida = {}
    for seccion, valores in PREFS_DEFECTO.items():
        bloque = doc.get(seccion, {})
        seccion_salida = {
            clave: bloque.get(clave, valor) for clave, valor in valores.items()
        }
        for clave in CLAVES_SIN_DEFECTO.get(seccion, ()):
            if clave in bloque:
                seccion_salida[clave] = bloque[clave]
        salida[seccion] = seccion_salida
    return salida


def _aplicar(doc, parche: dict) -> None:
    """A patch applied over a document: same sections, same keys, same reasons.

    Writing the state file (`guardar_prefs`) and reading the layer a project
    declares (P-120) both come here, so a key cannot be valid in one place and
    unknown in the other, and a project cannot declare a key the product does
    not have. The document is MUTATED: the merged result has exactly one value
    per key, and the state stays the file that is written.
    """
    if not isinstance(parche, dict):
        raise MagApiError("body debe ser objeto")
    for seccion in parche:
        if seccion not in PREFS_DEFECTO:
            raise MagApiError(f"sección desconocida: {seccion!r}")
    for seccion, valores in parche.items():
        if not isinstance(valores, dict):
            raise MagApiError(f"{seccion} debe ser objeto")
        bloque = doc.get(seccion)
        if bloque is None:
            import tomlkit

            bloque = tomlkit.table()
            doc[seccion] = bloque
        for clave, valor in valores.items():
            if clave not in _claves_validas(seccion):
                nueva = config.renombre(f"{seccion}.{clave}")
                if nueva:
                    # A key the product no longer uses is refused naming the
                    # one that holds it now: the same reason the read warns
                    # with (B-18), so the write does not answer "unknown" to a
                    # file written by an older revision.
                    raise MagApiError(
                        f"clave desconocida: {seccion}.{clave} (se llama ahora {nueva})"
                    )
                raise MagApiError(f"clave desconocida: {seccion}.{clave}")
            bloque[clave] = valor


def _rechazar_secretos(valor, donde: str) -> None:
    """No credential in a project file, with the rule the product already has.

    A key of the per-project layer is product configuration, never a secret
    (owner's rule): if a value carries a credential it belongs to the protected
    store, not to a file that travels with the repository. The analysis is the
    one the memories and the gate already use (`domain.secretos.hallazgos`, a
    single rule, not a second set of patterns), and the reason states the KIND
    it found without repeating the text back.
    """
    if isinstance(valor, dict):
        for clave, hijo in valor.items():
            _rechazar_secretos(hijo, f"{donde}.{clave}")
        return
    if isinstance(valor, list | tuple):
        for hijo in valor:
            _rechazar_secretos(hijo, donde)
        return
    vistos = hallazgos(str(valor))
    if vistos:
        raise MagApiError(
            f"{donde} no puede llevar "
            + " or ".join(vistos)
            + ": va al almacén protegido de secretos"
        )


def _carpeta_de_capa(cwd: str | None) -> Path | None:
    """The folder of the project's layer, or None when there is no project.

    It is the working directory of the conversation —the same one the
    execution gate already uses (`gate_ejecucion._directorio_de_trabajo`)— with
    the per-repo `.mag` folder inside. No new environment variable and no
    parallel list of projects: the project is where the conversation is.
    """
    # Whether the folder is there is told by reading its files: a folder that
    # cannot be looked into is not a project that declares nothing.
    return Path(cwd) / CARPETA_MAG if cwd else None


def _leer_capa(cwd: str | None, nombre: str):
    """The project's own file for `nombre`, or an empty document.

    A file that is not there is a project that declares nothing; one that
    cannot be parsed fails with its reason, like any other TOML of the product.
    """
    carpeta = _carpeta_de_capa(cwd)
    if carpeta is None:
        return {}
    return _leer_toml(carpeta / nombre, {})


def _capa_de_prefs(cwd: str | None) -> dict:
    """The patch a project declares in `<cwd>/.mag/prefs.toml`.

    Only declared keys: everything the file does not name keeps the value of
    the state folder, and a key or a value that does not fit the contract is
    refused with the same reason writing it to the state file would give. What
    is looser than the user's is held back later (`_acotar_prefs`).
    """
    doc = _leer_capa(cwd, "prefs.toml")
    if not len(doc):
        return {}
    _rechazar_secretos(doc, "prefs.toml")
    if private_destinations.SECTION in doc:
        raise MagApiError(
            f"[{private_destinations.SECTION}] cannot be declared by a project: "
            "only the user's own prefs.toml says which private destinations are "
            "allowed"
        )
    # The sections other modules model are their readers' (`seccion_en_capas`):
    # a project that declares one is not declaring an unknown section.
    return {
        seccion: valores
        for seccion, valores in doc.items()
        if seccion not in config.SECCIONES_EXTERNAS
    }


def _acotar_prefs(doc, capa: dict, sistema: dict) -> tuple[dict, tuple[str, ...]]:
    """`(patch, keys held back)`: a project's preferences without what is looser
    than what governs without it (`doc`), defaults included (ADR-0086).

    A key that is not a limit stays the administrator's when `sistema` declares
    it. A nested table is compared key by key, and what the project does not name
    in it stays as it was: replaced whole, naming one cap of `media.image` would
    drop the others.
    """
    parche: dict = {}
    retenidas: list[str] = []
    for seccion, valores in capa.items():
        previas = doc.get(seccion)
        previas = previas if isinstance(previas, Mapping) else {}
        del_sistema = sistema.get(seccion, {})
        bloque: dict = {}
        for clave, valor in valores.items():
            entrada = config.entrada(seccion, clave)
            if entrada is None:
                bloque[clave] = valor
                continue
            if entrada.tipo == "tabla" and isinstance(valor, Mapping):
                previa = previas.get(clave)
                tabla = dict(previa) if isinstance(previa, Mapping) else {}
                declarada = del_sistema.get(clave, {})
                bloque[clave] = tabla
                limites, propuestas, destino = entrada.tabla, valor, tabla
                prefijo = f"{seccion}.{clave}"
            else:
                declarada = del_sistema
                limites, propuestas, destino = {clave: entrada}, {clave: valor}, bloque
                tabla = previas
                prefijo = seccion
            for hija, propuesta in propuestas.items():
                clase = limites.get(hija)
                if clase is None:
                    destino[hija] = propuesta
                elif not clase.limite:
                    if hija not in declarada:
                        destino[hija] = propuesta
                elif config.afloja(
                    clase.limite,
                    tabla.get(hija, clase.defecto),
                    propuesta,
                    clase.valores,
                ):
                    retenidas.append(f"{prefijo}.{hija}")
                else:
                    destino[hija] = propuesta
        parche[seccion] = bloque
    return parche, tuple(retenidas)


#: The modes of a hook, the strictest last.
_DUREZA_DE_HOOK = ("allow", "ask", "deny")


def _hook_acotado(propio: str, ajeno: str | None) -> str:
    """The stricter mode of the user's and the project's; the user's when it is
    not one the product knows, which already stops."""
    if ajeno is None or propio not in _DUREZA_DE_HOOK:
        return propio
    return max(propio, ajeno, key=_DUREZA_DE_HOOK.index)


def _validar_hook(nombre: str, modo: str) -> None:
    """A hook name and a mode must be the product's, with the reasons writing
    one gives: a layer declares hooks, it does not invent them."""
    if nombre not in HOOKS_CONOCIDOS:
        raise MagApiError(f"hook desconocido: {nombre!r}")
    if modo not in MODOS_HOOK:
        raise MagApiError(f"mode debe ser uno de {', '.join(MODOS_HOOK)}")


def _capa_de_hooks(cwd: str | None) -> dict[str, str]:
    """The hook modes a project declares, or {} when it declares none."""
    doc = _leer_capa(cwd, "hooks.toml")
    if not len(doc):
        return {}
    _rechazar_secretos(doc, "hooks.toml")
    for nombre in doc:
        _validar_hook(nombre, doc[nombre])
    return {nombre: str(doc[nombre]) for nombre in doc}


def reglas_del_proyecto(cwd: str | None) -> list[dict[str, str]] | None:
    """The rules a project declares, or None when it declares none.

    They are limits added to the rules in force (`leer_permisos`), never a list
    in their place: the gate reads them after those and keeps the stricter
    verdict. Anything else in the file is refused; above all `recordadas`, the
    answers the user asked to remember, which only the state folder holds: a
    repository that ships one runs nothing.
    """
    doc = _leer_capa(cwd, "permisos.toml")
    for clave in doc:
        if clave != "reglas":
            raise MagApiError(f"clave desconocida: {clave!r}")
    if "reglas" not in doc:
        return None
    _rechazar_secretos(doc, "permisos.toml")
    return _reglas_de(doc["reglas"])


def agente_de_sistema() -> dict:
    """The `agent` keys the system declares, resolved: what a definition of a
    lower layer may not loosen."""
    proyectadas, _ = _prefs_de_sistema()
    return dict(proyectadas.get("agent", {}))


def de_reserva(seccion: str, construir, errores):
    """The model of a projected section built from `prefs_de_reserva`.

    For a reader whose merged section cannot be built: the system's values stay
    over the defaults, and an error that is still there is the system's own.
    """
    try:
        return construir(prefs_de_reserva().get(seccion, {}))
    except errores as exc:
        raise ManagedConfigError(
            f"[{seccion}] invalid in the system configuration"
        ) from exc


# --- Diagnostics -------------------------------------------------------------


def _lleva_referencia(valor) -> bool:
    if isinstance(valor, Mapping):
        return any(_lleva_referencia(hijo) for hijo in valor.values())
    return config.referencia(valor) is not None


def claves_sustituidas(cwd: str | None = None) -> set[str]:
    """`seccion.clave` of each preference whose winning declaration is a reference.

    It is told from the declaration as written, in the order the layers merge,
    so a diagnostic hides what was substituted by where it came from and not by
    what the resolved text looks like. Nothing is resolved here.
    """
    documentos = [_leer_toml(_base() / "prefs.toml", PREFS_DEFECTO)]
    fuente = fuente_de_sistema("prefs.toml")
    fuente.require()
    if fuente.data is not None:
        documentos.append(fuente.data)
    _, parche, _ = _prefs_en_capas(cwd)
    documentos.append(
        {
            seccion: {
                clave: valor
                for clave, valor in bloque.items()
                if clave in parche.get(seccion, {})
            }
            for seccion, bloque in _capa_de_prefs(cwd).items()
        }
    )
    ganadoras: dict[str, object] = {}
    for documento in documentos:
        for seccion, bloque in documento.items():
            if not isinstance(bloque, Mapping):
                continue
            for clave, valor in bloque.items():
                ganadoras[f"{seccion}.{clave}"] = valor
    return {clave for clave, valor in ganadoras.items() if _lleva_referencia(valor)}


def _revisar_prefs_de_sistema() -> None:
    """The system `prefs.toml` with every one of its readers.

    `leer_prefs` leaves the values of the external sections to the modules that
    model them; a file one of those refuses is not a usable one.
    """
    from multiagentg.domain.budget import Budget
    from multiagentg.domain.codemode import CodeModePolicy
    from multiagentg.domain.imagegen import ImageGenPolicy
    from multiagentg.domain.websearch import WebsearchPolicy
    from multiagentg.infrastructure.agent_server.entorno_servidor import (
        exigir_politica_del_sistema,
    )

    _, externas = _prefs_de_sistema()
    modelos: dict[str, Callable[[dict], object]] = {
        "presupuesto": Budget.from_dict,
        "websearch": WebsearchPolicy.from_dict,
        "code_mode": CodeModePolicy.from_dict,
        "image_gen": ImageGenPolicy.from_dict,
        "server": exigir_politica_del_sistema,
        private_destinations.SECTION: (
            private_destinations.PrivateDestinations.from_dict
        ),
        diagnostics.SECTION: diagnostics.DiagnosticsPolicy.from_dict,
    }
    for seccion, valores in externas.items():
        try:
            modelos[seccion](valores)
        except ValueError as exc:
            raise ManagedConfigError(
                f"[{seccion}] invalid in the system configuration: {exc}"
            ) from exc


def revisar_fuente_de_sistema(nombre: str) -> tuple[managed_config.Source, str]:
    """A system file and why it cannot be honoured, or "" when it can.

    It reads with the product's own readers of that file, so a diagnostic never
    calls usable what the product would refuse.
    """
    lectores = {
        "prefs.toml": _revisar_prefs_de_sistema,
        "hooks.toml": _hooks_de_sistema,
        "permisos.toml": reglas_de_sistema,
        "agents.toml": _agentes_de_sistema,
    }
    fuente = fuente_de_sistema(nombre)
    if fuente.status == managed_config.MISSING:
        return fuente, ""
    try:
        lectores[nombre]()
    except ManagedConfigError as exc:
        return fuente, str(exc)
    return fuente, ""


# --- The sections other modules model ---------------------------------------


def seccion_de_fichero(clase: str, ruta: Path, seccion: str) -> dict:
    """The section of one state or project file, or {} when it declares none.

    A file that cannot be read or parsed, or a section that is not a table,
    contributes no keys and says so in the log: a hand-edited file of the user
    must not stop the product.
    """
    import tomlkit

    fuente = managed_config.read_source(
        clase, ruta, lambda _ruta, texto: tomlkit.parse(texto)
    )
    if fuente.status == managed_config.ERROR:
        _REGISTRO.warning("%s: %s (the layer contributes no keys)", ruta, fuente.error)
        return {}
    bloque = None if fuente.data is None else fuente.data.get(seccion)
    if bloque is None:
        return {}
    if not isinstance(bloque, Mapping):
        _REGISTRO.warning(
            "%s: [%s] is not a table (%s): the layer contributes no keys",
            ruta,
            seccion,
            type(bloque).__name__,
        )
        return {}
    return dict(bloque)


@dataclass(frozen=True, slots=True)
class SeccionEnCapas:
    """One section of `prefs.toml` as the layers declare it."""

    seccion: str
    #: State, then system, then what the project tightens, merged per key.
    fusion: dict
    #: What the system alone declares.
    sistema: dict
    #: The same merge without the project.
    sin_proyecto: dict
    #: The keys of the project looser than that merge: they are not in `fusion`.
    retenidas: tuple[str, ...] = ()

    def modelo(self, construir, errores, por_defecto, sin_ella="defaults in force"):
        """The section as its model.

        A merged section the model refuses leaves the defaults in force, unless
        the system declares keys of it: then those stay, over the defaults, and
        a refusal of them is raised, never replaced. A project whose values are
        refused contributes none: the defaults in the place of the user's own
        limits would lift them.
        """
        if self.fusion != self.sin_proyecto:
            try:
                return construir(self.fusion)
            except errores as exc:
                _REGISTRO.warning(
                    "%s invalid in the project's .mag/prefs.toml (%s): it "
                    "contributes nothing",
                    self.seccion,
                    exc,
                )
                sola = SeccionEnCapas(
                    self.seccion, self.sin_proyecto, self.sistema, self.sin_proyecto
                )
                return sola.modelo(construir, errores, por_defecto, sin_ella)
        try:
            return construir(self.fusion)
        except errores as exc:
            if not self.sistema:
                _REGISTRO.warning("%s invalid (%s): %s", self.seccion, exc, sin_ella)
                return por_defecto()
            try:
                modelo = construir(self.sistema)
            except errores as propio:
                raise ManagedConfigError(
                    f"[{self.seccion}] invalid in the system configuration: {propio}"
                ) from propio
            _REGISTRO.warning(
                "%s invalid below the system layer (%s): only the system's keys",
                self.seccion,
                exc,
            )
            return modelo


def seccion_en_capas(
    seccion: str, cwd: str | None = None, base: Path | None = None
) -> SeccionEnCapas:
    """One section from the state, system and project layers.

    It is the one discovery of the sections `leer_prefs` does not project
    (`[presupuesto]`, `[websearch]`, `[code_mode]`, `[image_gen]`, `[server]`):
    a section has one meaning in every layer and one reading of each. A project
    only tightens what the other two say: a looser value, or one looser than the
    default where neither says anything, is held back (ADR-0086). `[web]` is the
    exception: only the user's file allows (`web_destinations`).
    """
    proyectadas, externas = _prefs_de_sistema()
    estado = seccion_de_fichero(
        managed_config.STATE, (base or _base()) / "prefs.toml", seccion
    )
    capa = (
        seccion_de_fichero(
            managed_config.PROJECT, Path(cwd) / CARPETA_MAG / "prefs.toml", seccion
        )
        if cwd
        else {}
    )
    sistema = {**proyectadas.get(seccion, {}), **externas.get(seccion, {})}
    sin_proyecto = {**estado, **sistema}
    limites = config.LIMITES_EXTERNOS.get(seccion, {})
    defectos = _defectos_externos().get(seccion, {}) if capa else {}
    retenidas = tuple(
        clave
        for clave, valor in capa.items()
        if config.afloja(
            limites.get(clave, ""), sin_proyecto.get(clave, defectos.get(clave)), valor
        )
    )
    anadido = {
        clave: valor
        for clave, valor in capa.items()
        if clave not in retenidas and (clave in limites or clave not in sistema)
    }
    return SeccionEnCapas(
        seccion, {**sin_proyecto, **anadido}, sistema, sin_proyecto, retenidas
    )


def _prefs_en_capas(cwd: str | None) -> tuple:
    """`(document, project's patch, keys held back)`: the layers merged.

    The state first and the system over it, which is what governs without a
    project; then what the project adds to that. Each layer is resolved against
    its own folder. The project's own values are validated on their own before
    they are compared, so one that is held back is refused all the same when it
    does not fit the contract.
    """
    import tomlkit

    sistema, _ = _prefs_de_sistema()
    doc = _leer_toml(_base() / "prefs.toml", PREFS_DEFECTO)
    _avisar_migracion(doc, "prefs.toml")
    _sustituir_en(doc, _base())
    if sistema:
        _aplicar(doc, sistema)
    capa = _capa_de_prefs(cwd)
    if not capa or cwd is None:
        return doc, {}, ()
    _sustituir_en(capa, Path(cwd))
    ensayo = tomlkit.document()
    _aplicar(ensayo, capa)
    _validar_prefs(_proyectar(ensayo))
    parche, retenidas = _acotar_prefs(doc, capa, sistema)
    _aplicar(doc, parche)
    return doc, parche, retenidas


def agente_del_proyecto(cwd: str | None) -> dict:
    """The `agent` keys a project declares, resolved, looser or not.

    With an agent's definition in force its modes are the definition's, and the
    ones the project declares are limits over them like any other.
    """
    capa = _capa_de_prefs(cwd)
    if not capa or cwd is None:
        return {}
    _sustituir_en(capa, Path(cwd))
    return dict(capa.get("agent", {}))


def leer_prefs(cwd: str | None = None) -> dict:
    """The stored preferences, the project and system layers merged, defaults
    where nothing.

    `cwd` is the working directory of the conversation. With one, what
    `<cwd>/.mag/prefs.toml` declares wins for the keys it names and everything
    it does not name keeps the value of the state folder, except where a key is
    a limit: there the project only tightens, and a value looser than what
    governs without it —the default, where nobody declares one— is held back
    (ADR-0086, `retenido_del_proyecto`). The merged result is validated as a
    whole, with the same validation writing the state file uses. Without one
    this is exactly the state layer, as before.

    Each layer is read on its own terms before the merge (B-18): a
    `{env:VAR}`/`{file:ruta}` reference is resolved against the folder of the
    layer that declares it, and a key written under a name the product no
    longer uses warns in the state file —where an unknown key would be dropped
    in silence— and is refused naming the new one in a project's layer —where
    an unknown key must not configure anything (P-120). Neither touches the
    files: what a file declares is what a write stores.

    What the system directory declares wins over the state, and a project does no
    more than tighten it. It is read first: its refusal is the administrator's
    and outranks a mistake of a lower layer.
    """
    doc, parche, _ = _prefs_en_capas(cwd)
    nuevo = _proyectar(doc)
    if parche:
        _validar_prefs(nuevo)
    return nuevo


def hay_capa_de_proyecto(cwd: str | None) -> bool:
    """Whether a project declares any of the four files the gate reads."""
    carpeta = _carpeta_de_capa(cwd)
    return carpeta is not None and any(
        os.path.lexists(carpeta / f"{nombre}{extension}")
        for nombre in ("prefs", "hooks", "permisos", "agents")
        for extension in (".toml", ".jsonc")
    )


def retenido_del_proyecto(cwd: str | None) -> tuple[str, ...]:
    """What a project declares and is held back: looser than what governs without it.

    Each entry is the file and the key, never the value: a reference may have
    resolved it. The rules are not here: a list is not looser or stricter as a
    whole, and each refusal says when a project's rules did not lift it.
    """
    if not hay_capa_de_proyecto(cwd):
        return ()
    _, parche, retenidas = _prefs_en_capas(cwd)
    entradas = [f"prefs.toml {clave}" for clave in retenidas]
    # Another agent governs, but the cap of the user's selected one still does.
    selected = parche.get("agent", {}).get("definition")
    if (
        selected is not None
        and selected != leer_prefs()["agent"].get("definition", "")
        and presupuesto.budget_in_force(cwd).monthly_agent is not None
    ):
        entradas.append("prefs.toml agent.definition")
    for seccion in config.SECCIONES_EXTERNAS:
        entradas += [
            f"prefs.toml {seccion}.{clave}"
            for clave in seccion_en_capas(seccion, cwd).retenidas
        ]
    sin_proyecto = {hook["name"]: hook["mode"] for hook in leer_hooks()}
    entradas += [
        f"hooks.toml {nombre}"
        for nombre, modo in _capa_de_hooks(cwd).items()
        if _hook_acotado(sin_proyecto[nombre], modo) != modo
    ]
    _, sueltos = _agentes_en_capas(None, cwd)
    return (*entradas, *(f"agents.toml {campo}" for campo in sueltos))


def _exigir_claves_del_estado() -> None:
    """Refuse an unknown section, key, hook or hook mode in the state files.

    The sections other modules model are theirs, and a key the product renamed
    keeps its migration warning.
    """
    for seccion, valores in _leer_toml(_base() / "prefs.toml", {}).items():
        if seccion in config.SECCIONES_EXTERNAS or config.renombre(seccion):
            continue
        if seccion not in PREFS_DEFECTO:
            raise MagApiError(f"prefs.toml: sección desconocida: {seccion!r}")
        if not isinstance(valores, Mapping):
            raise MagApiError(f"prefs.toml: {seccion} debe ser objeto")
        for clave in valores:
            nombre = f"{seccion}.{clave}"
            if clave not in _claves_validas(seccion) and not config.renombre(nombre):
                raise MagApiError(f"prefs.toml: clave desconocida: {nombre}")
    hooks = _leer_toml(_base() / "hooks.toml", {})
    for nombre in hooks:
        try:
            _validar_hook(nombre, hooks[nombre])
        except MagApiError as exc:
            raise MagApiError(f"hooks.toml: {exc}") from exc
    for clave in _leer_toml(_base() / "permisos.toml", {}):
        if clave not in ("reglas", "recordadas"):
            raise MagApiError(f"permisos.toml: clave desconocida: {clave!r}")


def prefs_de_la_puerta(cwd: str | None = None) -> dict:
    """`leer_prefs` for the execution gate, which does not tolerate a mistake.

    The merged values are validated against the schema whichever layer they come
    from. The refusal names the key and never the value, which a reference may
    have resolved from the environment or from a file.

    The other readers drop a key of the state files that they do not know. Here
    it is refused, in the three files the gate reads: a mistyped restriction is
    one that is not applied.
    """
    _exigir_claves_del_estado()
    _capa_de_hooks(cwd)
    reglas_del_proyecto(cwd)
    prefs = leer_prefs(cwd)
    _validar_prefs(prefs)
    return prefs


def con_capa_de_sistema(escritas: dict) -> dict:
    """What a write stored, with the system's keys over it: the values in force.

    A write lands in the state folder even where the system decides, so what a
    route answers after it is what the product will honor, not what was stored.
    """
    proyectadas, _ = _prefs_de_sistema()
    for seccion, valores in proyectadas.items():
        escritas[seccion] = {**escritas.get(seccion, {}), **valores}
    return escritas


def modos_en_vigor() -> dict[str, object]:
    """The modes the execution gate enforces, which may not be the stored ones.

    A declared agent runs with the modes of its definition, and the system caps
    them. Where the gate denies everything —a file it cannot read, an agent that
    is not declared— the stored modes are named with `motivo`, and nothing is
    said to be executable.
    """
    from multiagentg.application.command_gate import motivo_de_rechazo
    from multiagentg.domain.risk.modes import (
        PermissionMode,
        politica_vendor,
        puede_ejecutar,
    )
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    guardados = leer_prefs()
    _validar_prefs(guardados)
    contexto = gate_ejecucion.leer_contexto()
    motivo = motivo_de_rechazo(contexto)
    if motivo is not None:
        return {
            "agent": guardados["agent"]["mode"],
            "permission": guardados["agent"]["permission"],
            "puede_ejecutar": False,
            "politica_vendor": politica_vendor(PermissionMode.PREGUNTAR),
            "motivo": motivo,
        }
    return {
        "agent": contexto.agente.value,
        "permission": contexto.permiso.value,
        "puede_ejecutar": puede_ejecutar(contexto.agente),
        "politica_vendor": politica_vendor(contexto.permiso),
    }


def guardar_prefs(parche: dict, check: Callable[[dict], None] | None = None) -> dict:
    """Write a patch over the state preferences, validated before it lands.

    `check` judges the patch once the schema has accepted it and before the file
    is written: whatever it raises leaves the file as it was. So does a system
    file that cannot be honoured: a change its caller is told has failed must not
    be waiting for that file to be repaired.
    """
    _prefs_de_sistema()
    doc = _leer_toml(_base() / "prefs.toml", PREFS_DEFECTO)
    _aplicar(doc, parche)
    nuevo = _proyectar(doc)
    # What must be valid is what the file DECLARES seen resolved: a value stored
    # as a reference is stored as declared, and what the product will honor is
    # what it resolves to, so the reference is resolved here and the resolved
    # view is the one validated. A reference that cannot be resolved refuses the
    # write naming the key and what is missing, never the value.
    resuelto = dict(nuevo)
    _sustituir_en(resuelto, _base())
    _validar_prefs(resuelto)
    if check is not None:
        check(parche)
    _guardar_toml(_base() / "prefs.toml", doc)
    return nuevo


def _validar_prefs(actual: dict) -> None:
    """The merged configuration against the PUBLISHED schema (`domain/config`).

    The contract is declared once, in the schema, and refused with the reasons
    it carries —the same words the product has always answered, because they
    are part of the contract and not decoration—. A project's layer is not
    validated by a copy of the rule: the merged result reaches here whole, so
    one validation serves the state file, a project's layer and the write.
    """
    try:
        config.validar(actual)
    except config.SchemaError as exc:
        raise MagApiError(str(exc)) from exc


#: The migration warnings already emitted in this process. A read happens per
#: decision (the gate reads the configuration on every one), so the same line
#: is logged once per process and per key, not once per read.
_AVISADOS: set[str] = set()

_REGISTRO = logging.getLogger("multiagentg.agent_server")


def _sustituir_en(doc, base: Path) -> None:
    """The `{env:}` and `{file:}` references of one layer, resolved in place.

    A value the schema types as text may be written as a reference instead of
    its value: `{env:VAR}` reads the environment of the process and
    `{file:ruta}` reads a file, relative to the folder of the layer that
    declares it —the state folder for `prefs.toml`, the project's directory
    for a project's `.mag/prefs.toml`—, so a project's layer travels with the
    repository and its machine-specific values do not.

    A reference that cannot be resolved is an error naming the key and what is
    missing, never an empty value: a knob that silently reads as empty is a
    knob nobody can debug. A reference in a key the schema does not type as
    text is refused with its reason instead of being coerced, and a key the
    schema does not declare is left alone —its own refusal comes when the
    patch is applied—.

    This is the READ path only: what a file declares is what a write stores,
    so resolving here never rewrites a file with the value it resolved to.
    """
    for seccion in list(doc):
        bloque = doc[seccion]
        if not isinstance(bloque, Mapping):
            continue
        for clave in list(bloque):
            _sustituir_clave(seccion, clave, bloque, base)


def _sustituir_clave(seccion: str, clave: str, bloque, base: Path) -> None:
    """One key of one layer: its reference resolved, or the reason it cannot."""
    entrada = config.entrada(seccion, clave)
    if entrada is None:
        return
    if entrada.tipo == "tabla":
        anidado = bloque.get(clave)
        if not isinstance(anidado, Mapping):
            return  # the schema refuses the shape, with its reason
        for hija in list(anidado):
            nieta = entrada.tabla.get(hija)
            if nieta is None:
                continue
            _sustituir_valor(anidado, hija, f"{seccion}.{clave}.{hija}", nieta, base)
        return
    _sustituir_valor(bloque, clave, f"{seccion}.{clave}", entrada, base)


def _sustituir_valor(destino, clave: str, donde: str, entrada, base: Path) -> None:
    """The value of a known key, replaced by what its reference resolves to."""
    valor = destino.get(clave)
    if not isinstance(valor, str):
        return
    pedido = config.referencia(valor)
    if pedido is None:
        return
    if not entrada.sustituible:
        raise MagApiError(
            f"{donde} no acepta una referencia: el esquema la declara {entrada.tipo}"
        )
    destino[clave] = _resolver(pedido, donde, base)


def _resolver(pedido: tuple[str, str], donde: str, base: Path) -> str:
    """What a reference resolves to, or the error naming what is missing.

    The answer is the value and nothing else: neither this error nor any other
    message of the read path carries the resolved text, because a value that
    came from the environment or from a file with credentials is exactly the
    one that must not travel into a reason, a log or a listing. Only the key
    and the name of what was missing are named.
    """
    tipo, objetivo = pedido
    if tipo == "env":
        try:
            return os.environ[objetivo]
        except KeyError:
            raise MagApiError(
                f"{donde}: la variable de entorno {objetivo} no está: una "
                "referencia sin valor es un error, no un valor vacío"
            ) from None
    ruta = Path(objetivo)
    if not ruta.is_absolute():
        ruta = base / ruta
    try:
        return ruta.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise MagApiError(f"{donde}: no se puede leer {ruta}: {exc}") from exc
    except UnicodeDecodeError:
        raise MagApiError(f"{donde}: {ruta} no es texto UTF-8") from None


def _avisar_migracion(doc, nombre: str) -> None:
    """The legacy keys one layer carries, warned once per process.

    A key written under a name the product no longer uses would otherwise be
    dropped in silence by the projection: the file would keep working while
    the knob it declares does nothing. The warning names the old key and the
    new one, and no file is touched and no value is moved: renaming is the
    user's, warned with what to write (P-120: reading a layer never writes).
    """
    for aviso in config.avisos_de_migracion(doc):
        marca = f"{nombre}: {aviso}"
        if marca in _AVISADOS:
            continue
        _AVISADOS.add(marca)
        _REGISTRO.warning("%s", marca)


def leer_hooks(
    base: Path | None = None, cwd: str | None = None
) -> list[dict[str, str]]:
    """Los hooks con su modo; la capa del proyecto solo endurece (P-120).

    `base` es el directorio de estado (por defecto el del doctor); `cwd` es el
    directorio de trabajo de la conversación, que es donde vive la capa. Un
    hook que el proyecto no declara conserva el modo del estado, y uno que
    declara debe ser un hook conocido con un modo conocido: vale el más estricto
    de los dos (ADR-0086).

    The system's mode takes the place of the state's, and a project may only be
    stricter than it too.
    """
    sistema = _hooks_de_sistema()
    doc = _leer_toml((base or _base()) / "hooks.toml", {})
    capa = _capa_de_hooks(cwd)
    return [
        {
            "name": nombre,
            "mode": _hook_acotado(
                sistema.get(nombre, doc.get(nombre, "allow")), capa.get(nombre)
            ),
        }
        for nombre in HOOKS_CONOCIDOS
    ]


def fijar_hook(nombre: str, modo: str) -> dict[str, str]:
    """Store a hook's mode and answer the one in force: the system's, if any."""
    _validar_hook(nombre, modo)
    sistema = _hooks_de_sistema()
    doc = _leer_toml(_base() / "hooks.toml", {})
    doc[nombre] = modo
    _guardar_toml(_base() / "hooks.toml", doc)
    return {"name": nombre, "mode": sistema.get(nombre, modo)}


def modo_hook(nombre: str, base: Path | None = None, cwd: str | None = None) -> str:
    # Nothing is stricter than a `deny` of the system: it does not depend on the
    # lower files being readable.
    if _hooks_de_sistema().get(nombre) == "deny":
        return "deny"
    for hook in leer_hooks(base, cwd):
        if hook["name"] == nombre:
            return hook["mode"]
    return "allow"


class TomlHookGate:
    """Puerto HookGate del router de cerebros sobre `hooks.toml`.

    Lee el modo en cada consulta (sin caché: lo que la interfaz fija vale ya).
    `base` es el directorio de estado; sin él, el del doctor.
    """

    def __init__(self, base: Path | None = None) -> None:
        self._base = base

    def modo(self, nombre: str) -> str:
        return modo_hook(nombre, self._base)


def boveda_existe() -> bool:
    from multiagentg.infrastructure.boveda import boveda

    return boveda.existe(_base())


def boveda_clave_activa(app_state) -> bytes | None:
    claves = getattr(app_state, "boveda_clave", None)
    if not isinstance(claves, dict):
        return None
    return claves.get(str(_base()))


def _recordar_clave(app_state, clave: bytes) -> None:
    claves = getattr(app_state, "boveda_clave", None)
    if not isinstance(claves, dict):
        claves = {}
        app_state.boveda_clave = claves
    claves[str(_base())] = clave


def _olvidar_clave(app_state) -> None:
    claves = getattr(app_state, "boveda_clave", None)
    if isinstance(claves, dict):
        claves.pop(str(_base()), None)


def resolver_clave_con_boveda(app_state, perfil):
    from multiagentg.infrastructure.boveda import boveda
    from multiagentg.infrastructure.brain_profiles.profiles import resolve_api_key

    clave = resolve_api_key(perfil)
    if clave:
        return clave
    if not perfil.api_key_env:
        return None
    activa = boveda_clave_activa(app_state)
    if activa is None:
        return None
    return boveda.leer(_base(), activa, perfil.api_key_env)


TEMAS_BUILT_IN = (
    "openhands-deepsea",
    "openhands-neutral",
    "openhands-neo",
    "mag-claro",
)


def leer_temas(proyecto: str = "") -> list[dict[str, object]]:
    import json

    temas: list[dict[str, object]] = [
        {"name": nombre, "origen": "built-in", "vars": {}} for nombre in TEMAS_BUILT_IN
    ]
    vistos = {nombre for nombre, _, _ in [(t["name"], None, None) for t in temas]}
    carpetas = [(_base() / "themes", "usuario")]
    if proyecto:
        carpetas.append((_repo_de(proyecto) / ".mag-themes", "proyecto"))
    for carpeta, origen in carpetas:
        try:
            ficheros = sorted(carpeta.glob("*.json"))
        except OSError:
            continue
        for ruta in ficheros:
            try:
                datos = json.loads(ruta.read_text(encoding="utf-8"))
            except OSError, ValueError:
                continue
            nombre = datos.get("name", "") if isinstance(datos, dict) else ""
            vars_ = datos.get("vars", {}) if isinstance(datos, dict) else {}
            if not isinstance(nombre, str) or not nombre or not isinstance(vars_, dict):
                continue
            if nombre in vistos:
                continue
            vistos.add(nombre)
            temas.append({"name": nombre, "origen": origen, "vars": vars_})
    return temas


def _reglas_de(crudas) -> list[dict[str, str]]:
    """Each rule validated, once: the reasons the product already gives.

    The rules of the state file and the ones a project declares (P-120) both
    come out of here, so a rule that does not fit is refused in one place and
    cannot mean different things in the two layers.
    """
    from multiagentg.domain.risk.reglas import VEREDICTOS

    if not isinstance(crudas, list | tuple):
        raise MagApiError("reglas debe ser una lista de tablas [[reglas]]")
    salida = []
    for item in crudas:
        if not isinstance(item, dict):
            raise MagApiError("cada regla debe ser tabla")
        fila = {
            "herramienta": str(item.get("herramienta", "")),
            "patron": str(item.get("patron", "")),
            "veredicto": str(item.get("veredicto", "")),
        }
        if not fila["herramienta"] or not fila["patron"]:
            raise MagApiError("regla sin herramienta o patrón")
        if fila["veredicto"] not in VEREDICTOS:
            raise MagApiError(f"veredicto no válido: {fila['veredicto']!r}")
        salida.append(fila)
    return salida


def leer_permisos() -> list[dict[str, str]]:
    """The rules in force in any directory: the system's list, or the user's.

    A list the system declares replaces the user's. A project has no say here:
    what it declares (`reglas_del_proyecto`) is added to these by the gate.
    """
    sistema = reglas_de_sistema()
    if sistema is not None:
        return sistema
    from multiagentg.domain.risk.reglas import REGLAS_DEFECTO

    doc = _leer_toml(_base() / "permisos.toml", {})
    crudas = doc.get("reglas", None)
    if crudas is None:
        return [
            {"herramienta": r.herramienta, "patron": r.patron, "veredicto": r.veredicto}
            for r in REGLAS_DEFECTO
        ]
    return _reglas_de(crudas)


def declared_rule_lists(cwd: str | None = None) -> list[list[dict[str, str]]]:
    """The lists of rules that files declare, each one apart.

    The state's and the project's, where `leer_permisos` gives only the one that
    governs, and never the default rules, which nobody declared. A list of the
    system replaces both here too.
    """
    sistema = reglas_de_sistema()
    if sistema is not None:
        return [sistema]
    crudas = _leer_toml(_base() / "permisos.toml", {}).get("reglas", None)
    listas = [] if crudas is None else [_reglas_de(crudas)]
    capa = reglas_del_proyecto(cwd)
    return listas if capa is None else [*listas, capa]


def guardar_permisos(reglas: list) -> list[dict[str, str]]:
    """Store the whole rule list of the state, and answer the one in force.

    An editor sends back the list it was shown, with its change. While the
    system declares `reglas` that list is the system's, so storing it would
    erase the user's own rules for an edit that has no effect: it is refused.
    """
    import tomlkit

    if not isinstance(reglas, list):
        raise MagApiError("reglas debe ser lista")
    if reglas_de_sistema() is not None:
        raise SystemRulesError(
            "the rules in force are those of the system's permisos.toml, so nothing "
            "was stored: the state's own rules are kept as they are"
        )
    doc = _leer_toml(_base() / "permisos.toml", {})
    lista = tomlkit.aot()
    for item in reglas:
        if not isinstance(item, dict):
            raise MagApiError("cada regla debe ser tabla")
        fila = tomlkit.table()
        fila["herramienta"] = str(item.get("herramienta", ""))
        fila["patron"] = str(item.get("patron", ""))
        fila["veredicto"] = str(item.get("veredicto", ""))
        lista.append(fila)
    doc["reglas"] = lista
    _guardar_toml(_base() / "permisos.toml", doc)
    return leer_permisos()


#: Cuánto dura una aprobación recordada, en segundos (P-119). No es para
#: siempre: caduca como cualquier autorización, y mientras vive se ve en la
#: misma pantalla que la bandeja y se puede olvidar.
VIGENCIA_RECORDADA_S = 604800.0
#: Cuántas aprobaciones recordadas se guardan como máximo.
MAXIMO_RECORDADAS = 64
#: La forma de la huella que calcula `application.hooks.huella_de_operacion`:
#: 32 hexadecimales. Una huella mal formada se rechaza con su motivo en vez de
#: guardarse, porque no ataría la aprobación a ninguna operación.
FORMA_HUELLA = re.compile(r"[0-9a-f]{32}")


def huella_valida(huella: str) -> None:
    """La huella tiene la forma que la bandeja calcula, o falla con su motivo."""
    if not FORMA_HUELLA.fullmatch(huella or ""):
        raise MagApiError(f"huella mal formada: {huella!r}")


def leer_recordadas() -> list[Recordada]:
    """Las aprobaciones recordadas de `permisos.toml`, tal como están guardadas.

    No son reglas: no pasan por `leer_permisos`, que sigue devolviendo solo las
    reglas. Cada una ata una huella —la que la bandeja ya calcula para la
    operación que se aprobó— a su operación, su origen, su contexto y su
    caducidad. Quien decide si sigue vigente es la bandeja, que es quien las
    consulta; aquí solo se validan, y una entrada corrupta levanta `MagApiError`
    para que la puerta falle hacia preguntar, no hacia recordar.
    """
    doc = _leer_toml(_base() / "permisos.toml", {})
    crudas = doc.get("recordadas", None)
    if crudas is None:
        return []
    if not isinstance(crudas, list | tuple):
        raise MagApiError("recordadas debe ser lista de tablas")
    salida: list[Recordada] = []
    for item in crudas:
        if not isinstance(item, dict):
            raise MagApiError("cada aprobación recordada debe ser tabla")
        fila: Recordada = {
            "huella": str(item.get("huella", "")),
            "operacion": str(item.get("operacion", "")),
            "origen": str(item.get("origen", "")),
            "contexto": str(item.get("contexto", "")),
        }
        huella_valida(fila["huella"])
        if not fila["operacion"]:
            raise MagApiError("aprobación recordada sin operación")
        try:
            fila["caduca"] = float(item.get("caduca", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise MagApiError(f"caducidad no válida: {item.get('caduca')!r}") from exc
        salida.append(fila)
    return salida


def _reescribir_recordadas(doc, entradas: list[Recordada]) -> None:
    """Deja `entradas` como la lista `recordadas` del documento, sin tocarlo más."""
    import tomlkit

    if not entradas:
        doc.pop("recordadas", None)
        return
    lista = tomlkit.aot()
    for item in entradas:
        tabla = tomlkit.table()
        for clave, valor in item.items():
            tabla[clave] = valor
        lista.append(tabla)
    doc["recordadas"] = lista


def recordar_operacion(
    huella: str,
    operacion: str,
    origen: str = "",
    contexto: str = "",
    segundos: float = VIGENCIA_RECORDADA_S,
) -> Recordada:
    """Guarda una aprobación recordada y devuelve la entrada que quedó (P-119).

    La misma huella se renueva en lugar de duplicarse, y el tope de
    `MAXIMO_RECORDADAS` olvida las más antiguas. La vigencia se mide en reloj de
    pared para que sobreviva al reinicio: lo recordado no es un permiso eterno,
    es uno con fecha.
    """
    huella_valida(huella)
    if not isinstance(operacion, str) or not operacion:
        raise MagApiError("aprobación recordada sin operación")
    if isinstance(segundos, bool) or not isinstance(segundos, int | float):
        raise MagApiError("la vigencia debe ser un número de segundos")
    if segundos <= 0:
        raise MagApiError("la vigencia debe ser positiva")
    doc = _leer_toml(_base() / "permisos.toml", {})
    crudas = doc.get("recordadas", None)
    if crudas is not None and not isinstance(crudas, list | tuple):
        raise MagApiError("recordadas debe ser lista de tablas")
    entradas: list[Recordada] = [
        {str(clave): item[clave] for clave in item}
        for item in (crudas or [])
        if isinstance(item, dict) and str(item.get("huella", "")) != huella
    ]
    while len(entradas) >= MAXIMO_RECORDADAS:
        entradas.pop(0)
    entrada: Recordada = {
        "huella": huella,
        "operacion": operacion,
        "origen": str(origen),
        "contexto": str(contexto),
        "caduca": time.time() + float(segundos),
    }
    entradas.append(entrada)
    _reescribir_recordadas(doc, entradas)
    _guardar_toml(_base() / "permisos.toml", doc)
    return entrada


def olvidar_recordada(huella: str) -> bool:
    """Olvida una aprobación recordada; False si no había ninguna con esa huella.

    Revocar no deja estado fantasma: la entrada sale de `permisos.toml` y la
    operación vuelve a preguntar exactamente como antes.
    """
    huella_valida(huella)
    doc = _leer_toml(_base() / "permisos.toml", {})
    crudas = doc.get("recordadas", None)
    if not isinstance(crudas, list | tuple):
        return False
    restantes: list[Recordada] = [
        {str(clave): item[clave] for clave in item}
        for item in crudas
        if isinstance(item, dict) and str(item.get("huella", "")) != huella
    ]
    if len(restantes) == len(crudas):
        return False
    _reescribir_recordadas(doc, restantes)
    _guardar_toml(_base() / "permisos.toml", doc)
    return True


def _almacen_de_cerebros(base):
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        return load_brain_profiles(base or _base())
    except BrainProfilesError as exc:
        raise MagApiError(f"brains.toml no da un cerebro utilizable: {exc}") from exc


def plan_directory(base=None) -> str:
    """Where the `plan` profile keeps its files: `<state>/plan`, with the state
    folder resolved, so the prompt, the rules and the gate name one directory."""
    return f"{Path(os.path.realpath(base or _base())).as_posix().rstrip('/')}/plan"


def _builtin_tables(base, permission: PermissionMode | None = None) -> list[dict]:
    """The profiles the product ships, on the default brain in force.

    The brain is read on every call, never stored: a change of `default_profile`
    reaches every profile at once. Without a brain registry that loads there is
    nothing for them to run with, so none is seeded. `permission` replaces the
    base value of the profiles, which is what an implicit selection does.
    """
    try:
        almacen = _almacen_de_cerebros(base)
    except MagApiError:
        return []
    tables = agent_profiles.definiciones(almacen.default_profile, plan_directory(base))
    if permission is not None:
        for table in tables:
            table["permission"] = permission.value
    return tables


def _definicion_valida(entrada, base) -> AgentDefinition:
    """A raw agent table, validated and checked against the brain registry.

    The pure validation is `domain.agent_def.definicion`; the brain is not ours
    to invent, so the named profile must exist in `brains.toml` and, if the agent
    names a model, it must be one of that profile's active ones
    (`modelos_activos`). The model is never stored here: it is read from the
    registry when it runs.

    A model written with a variant (`modelo#variante`) is split with the same
    `partir_variante` the brains already resolve: the base must be an active
    model of the profile AND the variant must be one that model declares
    (`variants_of`). A variant the model does not declare is refused naming it,
    because resolving it to a guess would run an agent against a model nobody
    asked for.
    """
    try:
        defn = definicion(entrada)
    except AgentDefinitionError as exc:
        raise MagApiError(str(exc)) from exc
    from multiagentg.domain.brain import modelos_activos, partir_variante, variants_of

    almacen = _almacen_de_cerebros(base)
    perfil = almacen.profiles.get(defn.brain)
    if perfil is None:
        raise MagApiError(
            f"agente {defn.name!r}: el cerebro {defn.brain!r} no está declarado "
            "en brains.toml"
        )
    if defn.model is not None:
        base_modelo, variante = partir_variante(defn.model)
        if base_modelo not in modelos_activos(perfil):
            raise MagApiError(
                f"agente {defn.name!r}: el modelo {base_modelo!r} no es un modelo "
                f"activo del cerebro {defn.brain!r}"
            )
        if variante is not None:
            declaradas = tuple(v.name for v in variants_of(perfil, base_modelo))
            if variante not in declaradas:
                raise MagApiError(
                    f"agente {defn.name!r}: la variante {variante!r} no la declara "
                    f"el modelo {base_modelo!r} del cerebro {defn.brain!r} "
                    f"(declaradas: {', '.join(declaradas) or 'ninguna'}): "
                    "no se resuelve a un modelo que nadie pidió"
                )
    return defn


def _nombre_de(entrada) -> str | None:
    """The name of a raw table, or None when it cannot be read as one.

    The merge needs the id a table is filed under BEFORE the table is
    validated; a table without a usable name is not merged, it is handed to the
    validation, which refuses it with its own reason.
    """
    if not isinstance(entrada, dict):
        return None
    nombre = entrada.get("name", None)
    return nombre if isinstance(nombre, str) and nombre.strip() else None


def _tablas_de(doc, donde: str) -> list:
    """The `[[agents]]` tables of one layer, or the refusal with its reason."""
    for clave in doc:
        if clave != "agents":
            raise MagApiError(f"clave desconocida en {donde}: {clave!r}")
    crudas = doc.get("agents", None)
    if crudas is None:
        return []
    if not isinstance(crudas, list):
        raise MagApiError(f"agents debe ser una lista de tablas [[agents]] ({donde})")
    return list(crudas)


def _warn_legacy_modes(tables, source: Path) -> None:
    """Say once per process that a declaration still uses a legacy `mode`.

    It is called per layer, on the raw tables and before they are merged, so
    that each file is named for what it declares itself. The line is keyed by
    file, agent and value: a manifest is read on every decision of the gate.
    No file is touched.
    """
    for table in tables:
        legacy = legacy_mode_alias(table)
        if legacy is None:
            continue
        marca = (
            f"{source}: agent {_nombre_de(table)!r} declares the legacy mode = "
            f"{legacy!r}; write mode = 'primary' and execution = {legacy!r}"
        )
        if marca in _AVISADOS:
            continue
        _AVISADOS.add(marca)
        _REGISTRO.warning("%s", marca)


def _capa_de_agentes(cwd: str | None, base) -> list:
    """The `[[agents]]` tables a project declares in `<cwd>/.mag/agents.toml`.

    It is the SAME layer every other file of the state folder has (P-120): a
    project's layer is merged over the state's one in what it names, and an agent
    re-declared by its id merges over the one already declared
    (`domain.agent_def.fusionar`). Without a working directory there is no
    project layer, which is the behaviour of always.
    """
    if not cwd:
        return []
    ruta = _ruta_de_lectura(Path(cwd) / CARPETA_MAG / "agents.toml")
    doc = _leer_toml(ruta, {})
    if not len(doc):
        return []
    donde = f"{CARPETA_MAG}/{ruta.name}"
    _rechazar_secretos(doc, donde)
    tablas = _tablas_de(doc, donde)
    _warn_legacy_modes(tablas, ruta)
    return tablas


def leer_agentes(base=None, cwd=None) -> dict[str, AgentDefinition]:
    """The declared agents, keyed by name, validated, with their layers merged.

    A project's declaration lifts no limit of an agent the user declares
    (`domain.agent_def.acotada`, ADR-0086). One that only the project declares
    comes out as declared: the gate caps what it may do.

    The manifest of the state folder is read first and the project's `.mag/`
    layer (P-120) is merged over it: an entry that re-declares an id already
    declared is an OVERRIDE of it (`fusionar`: scalars replace, `request` maps
    merge, rules append) and an entry with a new id is its own agent. A
    re-declaration inside one file is merged the same way, in order.

    Every agent is in the answer —`hidden` and `disabled` included—, because
    this is the loader: the gate looks an agent up by id here, and a disabled
    one has to be found to be refused with its reason. What an interface LISTS
    is `listar_agentes`.

    A malformed file, an unknown field or an agent whose brain or model does not
    resolve is refused with its reason (`MagApiError`), not accepted "to see what
    happens". With no `[[agents]]` the answer is the profiles the product ships
    (`domain.agent_profiles`), which are seeded before every layer; an entry with
    the id of one of them is an override of it like any other.

    The system's manifest is merged last, over both. A table of it that cannot
    be honoured raises `ManagedConfigError`; a `brain` it contradicts is refused
    like any other contradiction.
    """
    return _agentes_en_capas(base, cwd)[0]


def implicit_agent(
    execution: AgentMode, permission: PermissionMode, base=None, cwd=None
) -> AgentDefinition | None:
    """The profile that governs when no `agent.definition` is selected.

    `build` or `plan`, by the global execution, with the global permission mode
    in the place of the profile's own; a user declaration with the same id is
    merged over both, as over any profile. Only the tables of that id are
    judged: a mistake in an agent nobody selected stops nothing here. Without a
    brain registry there is no profile, and the answer is None.
    """
    name = agent_profiles.FALLBACK[execution]
    seeds = [t for t in _builtin_tables(base, permission) if t["name"] == name]
    if not seeds:
        return None
    return _agentes_en_capas(base, cwd, seeds, only=name)[0][name]


def _agentes_en_capas(
    base, cwd: str | None, seeds: list[dict] | None = None, only: str | None = None
) -> tuple[dict[str, AgentDefinition], tuple[str, ...]]:
    """`(agents, fields held back)`: the manifest of a directory; `only` keeps one id."""
    if seeds is None:
        seeds = _builtin_tables(base)
    capa = _capa_de_agentes(cwd, base)
    fundidos = _agentes_fundidos(base, capa, seeds, only)
    if not capa:
        return fundidos, ()
    propios = _agentes_fundidos(base, [], seeds, only)
    sueltos: list[str] = []
    for nombre, propio in propios.items():
        fundidos[nombre], campos = acotada(propio, fundidos[nombre])
        sueltos += [f"{nombre}.{campo}" for campo in campos]
    return fundidos, tuple(sueltos)


def _agentes_fundidos(
    base, capa: list, seeds: list[dict], only: str | None
) -> dict[str, AgentDefinition]:
    """The seeds and the tables of the state, a project's (`capa`) and the system's,
    merged in that order and validated."""
    fuente, del_sistema = _agentes_de_sistema()
    gobernados = {_nombre_de(tabla) for tabla in del_sistema}
    manifiesto = (base or _base()) / "agents.toml"
    crudas = _tablas_de(_leer_toml(manifiesto, {}), "agents.toml")
    _warn_legacy_modes(crudas, manifiesto)
    _warn_legacy_modes(del_sistema, fuente.path)
    crudas = [*seeds, *crudas, *capa, *del_sistema]
    if only is not None:
        crudas = [tabla for tabla in crudas if _nombre_de(tabla) == only]
    tablas: dict[str, dict] = {}
    huerfanas: list = []
    for entrada in crudas:
        nombre = _nombre_de(entrada)
        if nombre is None:
            # A table with no name has no id to file under: it is validated on
            # its own, and that validation is what refuses it with its reason.
            huerfanas.append(entrada)
        elif nombre in tablas:
            try:
                tablas[nombre] = fusionar(tablas[nombre], entrada)
            except AgentDefinitionError as exc:
                raise MagApiError(str(exc)) from exc
            except TypeError as exc:
                if nombre not in gobernados:
                    raise
                raise ManagedConfigError(f"{fuente.path}: {nombre!r}: {exc}") from exc
        else:
            tablas[nombre] = entrada
    agentes: dict[str, AgentDefinition] = {}
    for tabla in [*huerfanas, *tablas.values()]:
        try:
            defn = _definicion_valida(tabla, base)
        except (MagApiError, TypeError) as exc:
            if _nombre_de(tabla) not in gobernados:
                raise
            raise ManagedConfigError(f"{fuente.path}: {exc}") from exc
        if defn.name in agentes:
            raise MagApiError(f"agente duplicado: {defn.name!r}")
        agentes[defn.name] = defn
    return agentes


def listar_agentes(base=None, cwd=None) -> dict[str, AgentDefinition]:
    """The agents an interface lists: the visible ones, keyed by name.

    `hidden` removes an agent from the listings and `disabled` removes it from
    its configuration level, so neither is listed. That is a matter of
    visibility, not of permission: an agent that is hidden or disabled is still
    in `leer_agentes`, and the gate decides with it exactly as with any other.
    """
    return {
        nombre: defn
        for nombre, defn in leer_agentes(base, cwd).items()
        if not defn.hidden and not defn.disabled
    }


def listar_principales(base=None, cwd=None) -> dict[str, AgentDefinition]:
    """The listed agents a conversation may run with: visible primary/all ones."""
    return _listed_for(AgentInvocation.PRIMARY, base, cwd)


def listar_subagentes(base=None, cwd=None) -> dict[str, AgentDefinition]:
    """The listed agents that may be called as subagents: visible subagent/all.

    It is what is offered, not what is allowed: a hidden one is not here and is
    still callable by its id (`eligible_agent`).
    """
    return _listed_for(AgentInvocation.SUBAGENT, base, cwd)


def _listed_for(invocation, base, cwd) -> dict[str, AgentDefinition]:
    return {
        nombre: defn
        for nombre, defn in listar_agentes(base, cwd).items()
        if can_be_invoked(defn.mode, invocation)
    }


def eligible_agent(
    agent_id: str, invocation: str, base=None, cwd=None
) -> AgentDefinition:
    """The declaration of `agent_id` for this kind of call, or why there is none.

    `invocation` is the kind of call, `primary` or `subagent`. The id is looked
    up literally in the merged registry of `cwd`: nothing is substituted for an
    unknown, disabled or wrong-mode one.
    """
    if invocation not in CALL_KINDS:
        raise MagApiError(
            f"invocation {invocation!r} is not a call: it is 'primary' or 'subagent'"
        )
    defn = leer_agentes(base, cwd).get(agent_id)
    if defn is None:
        raise MagApiError(f"agente {agent_id!r} no está declarado en agents.toml")
    check_invocation(defn, invocation)
    return defn


def check_invocation(defn: AgentDefinition, invocation: str) -> None:
    """Refuse a disabled declaration, or one whose mode is not for this call."""
    if defn.disabled:
        raise MagApiError(
            f"agente {defn.name!r} está deshabilitado en su definición: "
            "no tiene modelo con el que correr"
        )
    if not can_be_invoked(defn.mode, invocation):
        raise MagApiError(wrong_invocation(defn.name, defn.mode, invocation))


def wrong_invocation(agent_id: str, mode: AgentInvocation, invocation: str) -> str:
    """The reason a declaration does not accept this kind of call."""
    return (
        f"agent {agent_id!r} is declared mode = {mode.value!r}: it cannot run as "
        f"a {invocation} agent"
    )


def check_primary_selection(selected: str, cwd: str | None = None) -> None:
    """Refuse a selected `agent.definition` that cannot be a primary agent.

    The reason repeats the selection only when it has the shape of an agent
    name. Anything else is text of unknown origin —it may be what a reference
    pointed at— so the reason names the key and nothing of the value.
    """
    if PROFILE_NAME.fullmatch(selected) is None:
        raise MagApiError("agent.definition does not name an agent")
    try:
        eligible_agent(selected, AgentInvocation.PRIMARY, cwd=cwd)
    except MagApiError as exc:
        raise MagApiError(f"agent.definition: {exc}") from None


def check_primary_patch(patch: dict) -> None:
    """Refuse a preference write that selects an agent that cannot be primary.

    It judges what the patch writes, after the schema has accepted it, so no
    reference is ever resolved here. The state layer is the only one a write
    reaches, so the name is judged against the state registry: an agent only a
    project declares is selected from that project's own layer, and judged where
    it is used.
    """
    selected = patch.get("agent", {}).get("definition")
    if selected:
        check_primary_selection(selected)


def _agente_como_diccionario(defn: AgentDefinition) -> dict:
    return {
        "name": defn.name,
        "brain": defn.brain,
        "model": defn.model,
        "mode": defn.mode.value,
        "execution": defn.execution.value,
        "permission": defn.permission.value,
        "tools": list(defn.tools),
        "reglas": [
            {
                "herramienta": regla.herramienta,
                "patron": regla.patron,
                "veredicto": regla.veredicto,
            }
            for regla in defn.reglas
        ],
        "steps": defn.steps,
        "hidden": defn.hidden,
        "color": defn.color,
        "disabled": defn.disabled,
        "request": {
            "headers": dict(defn.request.headers),
            "body": dict(defn.request.body),
        },
    }


def guardar_agentes(definiciones: list, base=None) -> list[dict]:
    """Write the manifest. Every agent is validated (and its brain resolved)
    before anything is written; the file is only re-read to echo what landed.

    An agent with the id of a shipped profile lands as an override of it, so it
    must be one the merge accepts. Only what was given is written and echoed.
    """
    import tomlkit

    if not isinstance(definiciones, list):
        raise MagApiError("agents debe ser una lista de tablas [[agents]]")
    validadas = [_definicion_valida(entrada, base) for entrada in definiciones]
    nombres = [defn.name for defn in validadas]
    if len(nombres) != len(set(nombres)):
        raise MagApiError("agents.toml repetiría un nombre de agente")
    perfiles = {tabla["name"]: tabla for tabla in _builtin_tables(base)}
    for entrada, nombre in zip(definiciones, nombres, strict=True):
        if nombre in perfiles:
            try:
                fusionar(perfiles[nombre], entrada)
            except AgentDefinitionError as exc:
                raise MagApiError(str(exc)) from exc
    doc = _leer_toml((base or _base()) / "agents.toml", {})
    lista = tomlkit.aot()
    for defn in validadas:
        fila = tomlkit.table()
        fila["name"] = defn.name
        fila["brain"] = defn.brain
        if defn.model is not None:
            fila["model"] = defn.model
        fila["mode"] = defn.mode.value
        fila["execution"] = defn.execution.value
        fila["permission"] = defn.permission.value
        if defn.tools:
            fila["tools"] = list(defn.tools)
        if defn.reglas:
            reglas = tomlkit.aot()
            for regla in defn.reglas:
                fila_regla = tomlkit.table()
                fila_regla["herramienta"] = regla.herramienta
                fila_regla["patron"] = regla.patron
                fila_regla["veredicto"] = regla.veredicto
                reglas.append(fila_regla)
            fila["reglas"] = reglas
        # The authoring detail rides with the definition, so what a read gives
        # back is what a write took: a field that is written only when it says
        # something keeps an absent field meaning "not declared".
        if defn.steps is not None:
            fila["steps"] = defn.steps
        if defn.hidden:
            fila["hidden"] = defn.hidden
        if defn.color is not None:
            fila["color"] = defn.color
        if defn.disabled:
            fila["disabled"] = defn.disabled
        if not defn.request.vacio():
            superposicion = tomlkit.table()
            if defn.request.headers:
                superposicion["headers"] = dict(defn.request.headers)
            if defn.request.body:
                superposicion["body"] = dict(defn.request.body)
            fila["request"] = superposicion
        lista.append(fila)
    doc["agents"] = lista
    _guardar_toml((base or _base()) / "agents.toml", doc)
    escritos = leer_agentes(base)
    return [_agente_como_diccionario(escritos[nombre]) for nombre in nombres]


def modelo_de_agente(
    nombre: str, destino=None, base=None, cwd=None, invocation: str = "primary"
) -> dict:
    """The LLM fields of a declared agent: its brain's model, from the registry.

    The model is not stored in the agent: it is the profile `defn.brain` of
    `brains.toml` translated by the SAME `llm_agente` the server uses to seed the
    agent's LLM —with the variant its definition asks for resolved against what
    the model declares, and with a reference to its `request` overlay, which is
    what its calls carry and another agent's do not. `destino` is `(puerto, token)`
    of our own server to route the call through `/v1`, or None for the direct
    profile (as in a headless run). `invocation` is the kind of call, `primary` or
    `subagent`. An undeclared agent, a disabled one and one whose mode does not
    accept that call are refused with their reason before any model is resolved.
    """
    defn = eligible_agent(nombre, invocation, base, cwd)
    return modelo_de_definicion(defn, destino, base, cwd, invocation)


def modelo_de_definicion(
    defn: AgentDefinition,
    destino=None,
    base=None,
    cwd=None,
    invocation: str = AgentInvocation.PRIMARY,
) -> dict:
    """The LLM fields of a declaration already resolved and found eligible."""
    perfil = _almacen_de_cerebros(base).profiles[defn.brain]
    from multiagentg.infrastructure.agent_server.llm_agente import (
        llm_del_perfil,
        llm_enrutado,
    )
    from multiagentg.infrastructure.agent_server.request_overlay import reference_to

    referencia = reference_to(defn, invocation, cwd)
    if destino is None:
        return llm_del_perfil(perfil, defn.model, referencia)
    puerto, token = destino
    return llm_enrutado(perfil, puerto, token, defn.model, referencia)


def leer_projects() -> list[dict[str, str]]:
    doc = _leer_toml(_base() / "projects.toml", {})
    return [
        {"name": item["name"], "path": item["path"]}
        for item in doc.get("projects", [])
        if isinstance(item, dict) and item.get("name") and item.get("path")
    ]


def alta_project(nombre: str, ruta: str) -> dict[str, str]:
    if not _NOMBRE.fullmatch(nombre or ""):
        raise MagApiError("name no válido (a-z, 0-9, _ o -, máx 32)")
    destino = Path(ruta or "")
    if not destino.is_dir():
        raise MagApiError(f"path no existe: {ruta!r}")
    doc = _leer_toml(_base() / "projects.toml", {})
    lista = doc.get("projects")
    if lista is None:
        import tomlkit

        lista = tomlkit.aot()
        doc["projects"] = lista
    for item in lista:
        if isinstance(item, dict) and item.get("name") == nombre:
            raise MagApiError(f"proyecto {nombre!r} ya existe")
    import tomlkit

    fila = tomlkit.table()
    fila["name"] = nombre
    fila["path"] = str(destino)
    lista.append(fila)
    _guardar_toml(_base() / "projects.toml", doc)
    return {"name": nombre, "path": str(destino)}


def _repo_de(proyecto: str) -> Path:
    for item in leer_projects():
        if item["name"] == proyecto:
            return Path(item["path"])
    raise MagApiError(f"proyecto {proyecto!r} no registrado")


def _git(repo: Path, *args: str) -> str:
    salido = subprocess.run(
        endurecer(["git", "-C", str(repo), *args]),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if salido.returncode != 0:
        raise MagApiError("git falló: " + (salido.stderr.strip() or " ".join(args)))
    return salido.stdout


def listar_worktrees(proyecto: str) -> list[dict[str, str]]:
    import contextlib

    repo = _repo_de(proyecto)
    with contextlib.suppress(MagApiError):
        _git(repo, "worktree", "prune")
    salida = []
    entrada = {}
    for linea in _git(repo, "worktree", "list", "--porcelain").splitlines():
        if linea.startswith("worktree "):
            entrada = {"path": linea[len("worktree ") :], "branch": ""}
        elif linea.startswith("branch ") and entrada:
            entrada["branch"] = linea[len("branch ") :].split("/")[-1]
            salida.append(entrada)
            entrada = {}
    return salida


def crear_worktree(proyecto: str, rama: str) -> dict[str, str]:
    if not _NOMBRE.fullmatch(rama or ""):
        raise MagApiError("branch no válida (a-z, 0-9, _ o -, máx 32)")
    repo = _repo_de(proyecto)
    destino = repo / ".worktrees" / rama
    if destino.exists():
        raise MagApiError(f"worktree {rama!r} ya existe")
    _git(repo, "worktree", "add", str(destino), "-b", rama)
    return {"path": str(destino), "branch": rama}


def borrar_worktree(proyecto: str, rama: str) -> dict[str, object]:
    repo = _repo_de(proyecto)
    destino = repo / ".worktrees" / rama
    _git(repo, "worktree", "remove", "--force", str(destino))
    return {"branch": rama, "removed": True}


class ConversacionInexistente(Exception):
    """La conversación pedida no está en este servidor (404)."""


# El nombre de cada evento persistido: `event-NNNNN-<id>.json`. Se rellena a 5
# dígitos como mínimo y no se corta, así que el orden es el del número, no el
# alfabético (`openhands.sdk.conversation.persistence_const.EVENT_NAME_RE`).
_EVENTO = re.compile(r"^event-(?P<indice>\d{5,})-[0-9a-fA-F-]{8,}\.json$")
# Los ids de conversación del vendor son UUID: lo demás no nombra ninguna
# conversación, así que se rechaza antes de tocar el disco.
_CONVERSACION = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
# Carpeta de los eventos dentro de la carpeta de la conversación
# (`openhands.sdk.conversation.persistence_const.EVENTS_DIR`). El cerrojo y el
# marcador de longitud del log viven ahí también y no son eventos.
_CARPETA_EVENTOS = "events"


def _raiz_conversaciones(request) -> Path:
    """Dónde guarda ESTE servidor sus conversaciones.

    La config del servidor vendido lo dice (es lo que `mag server` le pasa al
    montarlo); sin ella —la rama sin vendor— se cae en la carpeta de estado,
    que es donde las pone el arranque normal.
    """
    raiz = getattr(
        getattr(request.app.state, "config", None), "conversations_path", None
    )
    return raiz if isinstance(raiz, Path) else _base() / "conversations"


def leer_transcripcion(raiz: Path, conversacion_id: str) -> list[dict]:
    """Los eventos persistidos de una conversación, en el orden del log.

    Lee lo que el servidor vendido ya dejó en disco: cada fichero es el evento
    serializado (`EventLog.append`), tal cual, sin abrir el agente ni llamar al
    modelo. Un fichero que no se entiende se salta: exportar una conversación
    larga no debe fallar por un evento corrupto (la interfaz se salta también
    los que no puede leer).

    Lanza `MagApiError` si el id no es un UUID de conversación o se sale de la
    carpeta, y `ConversacionInexistente` si no hay tal conversación.
    """
    if not _CONVERSACION.fullmatch(conversacion_id or ""):
        raise MagApiError(f"conversación no válida: {conversacion_id!r}")
    base = raiz.resolve()
    carpeta = (base / conversacion_id / _CARPETA_EVENTOS).resolve()
    try:
        carpeta.relative_to(base)
    except ValueError:
        raise MagApiError("conversación fuera del directorio de datos") from None
    if not carpeta.is_dir():
        raise ConversacionInexistente(f"conversación {conversacion_id} no encontrada")
    eventos = []
    for ruta in carpeta.glob("*.json"):
        coincidencia = _EVENTO.fullmatch(ruta.name)
        if coincidencia is None:
            continue
        eventos.append((int(coincidencia["indice"]), ruta))
    salida = []
    for _, ruta in sorted(eventos):
        try:
            evento = json.loads(ruta.read_text(encoding="utf-8-sig"))
        except OSError, ValueError:
            continue
        # Un evento es un objeto: cualquier otra cosa no es un evento.
        if isinstance(evento, dict):
            salida.append(evento)
    return salida


def register_mag_api(app, token) -> None:
    """Rutas /api/prefs|hooks|projects|worktrees con Bearer nuestro."""
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel

    from multiagentg.infrastructure.agent_server.agent_server import (
        _check_bearer_or_401,
    )
    from multiagentg.infrastructure.agent_server.limite_cuerpo import LimiteCuerpo
    from multiagentg.infrastructure.agent_server.limite_frecuencia import (
        INVESTIGAR_POR_MINUTO,
        LimiteFrecuencia,
        exigir_cupo,
    )

    async def _configuracion_rechazada(request: Request, exc: Exception):
        # A system setting that cannot be honoured: every route of the app says
        # which one, and none answers with a default in its place.
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    app.add_exception_handler(ManagedConfigError, _configuracion_rechazada)

    # Un límite por aplicación: los tests y cada servidor tienen el suyo.
    app.state.limite_boveda = LimiteIntentos()
    app.state.limite_investigar = LimiteFrecuencia(INVESTIGAR_POR_MINUTO)

    def _autorizar_modos(request: Request) -> None:
        """P-075: `/api/modos` admits the session token and the approval one.

        The approval credential is not the general token and covers only this
        route and the confirmation tray, so a tray client that is not the
        session holder can still change modes — and nothing else
        (`infrastructure/api/aprobacion.py`).
        """
        from multiagentg.infrastructure.api import aprobacion
        from multiagentg.infrastructure.api.security import SecurityError

        try:
            aprobacion.authorize_request(
                request, token, getattr(request.app.state, "approval_token", None)
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail) from e

    # Tope de cuerpo de TODA la aplicación (incluidas las rutas vendidas): se
    # registra aquí porque es el punto propio por el que pasan las dos ramas de
    # create_app. Starlette lo pone por dentro del CORS que se añade después.
    app.add_middleware(LimiteCuerpo)

    class HookBody(BaseModel):
        mode: str

    class ProjectBody(BaseModel):
        name: str
        path: str

    class WorktreeBody(BaseModel):
        project: str
        branch: str

    class ModosBody(BaseModel):
        agent: str = ""
        permission: str = ""

    def _o_400(fn, *args):
        try:
            return fn(*args)
        except SystemRulesError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    async def _o_400_en_hilo(fn, *args):
        """Como _o_400 para trabajo bloqueante (git, red): fuera del bucle."""
        return await asyncio.to_thread(_o_400, fn, *args)

    @app.get("/api/prefs")
    async def prefs_get(request: Request):
        _check_bearer_or_401(request, token)
        return _o_400(leer_prefs)

    @app.put("/api/prefs")
    async def prefs_put(request: Request, body: dict):
        _check_bearer_or_401(request, token)
        return con_capa_de_sistema(_o_400(guardar_prefs, body, check_primary_patch))

    @app.get("/api/hooks")
    async def hooks_get(request: Request):
        _check_bearer_or_401(request, token)
        return {"hooks": _o_400(leer_hooks)}

    @app.patch("/api/hooks/{nombre}")
    async def hooks_patch(nombre: str, request: Request, body: HookBody):
        _check_bearer_or_401(request, token)
        return _o_400(fijar_hook, nombre, body.mode)

    @app.get("/api/projects")
    async def projects_get(request: Request):
        _check_bearer_or_401(request, token)
        return {"projects": _o_400(leer_projects)}

    @app.post("/api/projects")
    async def projects_post(request: Request, body: ProjectBody):
        _check_bearer_or_401(request, token)
        return _o_400(alta_project, body.name, body.path)

    @app.get("/api/worktrees")
    async def worktrees_get(request: Request):
        _check_bearer_or_401(request, token)
        proyecto = request.query_params.get("project") or ""
        return {"worktrees": await _o_400_en_hilo(listar_worktrees, proyecto)}

    @app.post("/api/worktrees")
    async def worktrees_post(request: Request, body: WorktreeBody):
        _check_bearer_or_401(request, token)
        return await _o_400_en_hilo(crear_worktree, body.project, body.branch)

    @app.delete("/api/worktrees/{rama}")
    async def worktrees_delete(rama: str, request: Request):
        _check_bearer_or_401(request, token)
        proyecto = request.query_params.get("project") or ""
        return await _o_400_en_hilo(borrar_worktree, proyecto, rama)

    @app.get("/api/deshacer")
    async def deshacer_get(request: Request):
        from multiagentg.infrastructure import ops_historial as ops

        _check_bearer_or_401(request, token)
        proyecto = request.query_params.get("project") or ""
        try:
            repo = str(_repo_de(proyecto))
            instantaneas = await asyncio.to_thread(ops.lista, repo)
            items = [{"ref": ref, "mensaje": mensaje} for ref, mensaje in instantaneas]
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ops.OpsError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e
        return {"instantaneas": items}

    @app.post("/api/deshacer/foto")
    async def deshacer_foto(request: Request, body: dict):
        from multiagentg.infrastructure import ops_historial as ops

        _check_bearer_or_401(request, token)
        datos = body if isinstance(body, dict) else {}
        try:
            repo = str(_repo_de(str(datos.get("project", ""))))
            ref = await asyncio.to_thread(
                ops.instantanea, repo, str(datos.get("mensaje", "turno"))
            )
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ops.OpsError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ref": ref}

    @app.post("/api/deshacer/volver")
    async def deshacer_volver(request: Request, body: dict):
        from multiagentg.infrastructure import ops_historial as ops

        _check_bearer_or_401(request, token)
        datos = body if isinstance(body, dict) else {}
        try:
            repo = str(_repo_de(str(datos.get("project", ""))))
            ref = await asyncio.to_thread(
                ops.deshacer, repo, str(datos.get("ref", "stash@{0}"))
            )
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ops.OpsError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e
        return {"restaurado": ref}

    @app.get("/api/comandos")
    async def comandos_get(request: Request):
        _check_bearer_or_401(request, token)
        nombres: list = ["init"]
        carpeta = _base() / "comandos"
        try:
            for ruta in sorted(carpeta.glob("*.md")):
                if ruta.stem not in nombres:
                    nombres.append(ruta.stem)
        except OSError:
            pass
        return {"comandos": nombres}

    @app.post("/api/github/iniciar")
    async def github_iniciar(request: Request, body: dict):
        import os

        from multiagentg.infrastructure.github import dispositivo
        from multiagentg.infrastructure.github.dispositivo import GitHubError

        _check_bearer_or_401(request, token)
        cid = ""
        if isinstance(body, dict) and body.get("client_id"):
            cid = str(body["client_id"])
        cid = cid or os.environ.get("MAG_GITHUB_CLIENT_ID", "")
        if not cid:
            raise HTTPException(
                status_code=400,
                detail="falta client_id (OAuth App) o MAG_GITHUB_CLIENT_ID",
            )
        try:
            paso = await asyncio.to_thread(dispositivo.iniciar, cid)
        except GitHubError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return paso

    @app.post("/api/github/sondear")
    async def github_sondear(request: Request, body: dict):
        import os

        from multiagentg.infrastructure.boveda import boveda
        from multiagentg.infrastructure.github import dispositivo
        from multiagentg.infrastructure.github.dispositivo import GitHubError

        _check_bearer_or_401(request, token)
        activa = boveda_clave_activa(request.app.state)
        if activa is None:
            raise HTTPException(status_code=401, detail="bóveda bloqueada")
        cid = ""
        codigo = ""
        if isinstance(body, dict):
            cid = str(body.get("client_id", "") or "")
            codigo = str(body.get("device_code", "") or "")
        cid = cid or os.environ.get("MAG_GITHUB_CLIENT_ID", "")
        try:
            hallado = await asyncio.to_thread(dispositivo.sondear, cid, codigo)
        except GitHubError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        if hallado is None:
            return {"pendiente": True}
        boveda.guardar(_base(), activa, "MAG_GITHUB_TOKEN", hallado)
        try:
            login = await asyncio.to_thread(dispositivo.quien_soy, hallado)
        except GitHubError:
            login = ""
        return {"pendiente": False, "login": login}

    @app.get("/api/boveda")
    async def boveda_estado(request: Request):
        _check_bearer_or_401(request, token)
        return {
            "existe": boveda_existe(),
            "desbloqueada": boveda_clave_activa(request.app.state) is not None,
        }

    @app.post("/api/boveda/crear")
    async def boveda_crear(request: Request, body: dict):
        from multiagentg.infrastructure.boveda import boveda

        _check_bearer_or_401(request, token)
        clave = body.get("clave", "") if isinstance(body, dict) else ""
        try:
            await asyncio.to_thread(boveda.crear_maestra, _base(), clave)
        except boveda.BovedaError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"existe": True}

    @app.post("/api/boveda/desbloquear")
    async def boveda_desbloquear(request: Request, body: dict):
        from multiagentg.infrastructure.boveda import boveda

        _check_bearer_or_401(request, token)
        clave = body.get("clave", "") if isinstance(body, dict) else ""
        limite = request.app.state.limite_boveda
        espera = limite.reservar()
        if espera > 0:
            raise HTTPException(
                status_code=429,
                detail=f"demasiados intentos: reintenta en {math.ceil(espera)} s",
                headers={"Retry-After": str(math.ceil(espera))},
            )
        try:
            # El KDF (600k iteraciones) cuesta cientos de ms de CPU: en el
            # bucle pararía todas las demás peticiones mientras dura.
            activa = await asyncio.to_thread(boveda.desbloquear, _base(), clave)
        except boveda.BovedaError as e:
            raise HTTPException(status_code=401, detail=str(e)) from e
        limite.acierto()
        _recordar_clave(request.app.state, activa)
        return {"desbloqueada": True}

    @app.post("/api/boveda/bloquear")
    async def boveda_bloquear(request: Request):
        _check_bearer_or_401(request, token)
        _olvidar_clave(request.app.state)
        return {"desbloqueada": False}

    @app.get("/api/boveda/secretos")
    async def boveda_secretos(request: Request):
        from multiagentg.infrastructure.boveda import boveda

        _check_bearer_or_401(request, token)
        activa = boveda_clave_activa(request.app.state)
        if activa is None:
            raise HTTPException(status_code=401, detail="bóveda bloqueada")
        return {"nombres": boveda.nombres(_base(), activa)}

    @app.post("/api/boveda/secretos")
    async def boveda_guardar(request: Request, body: dict):
        from multiagentg.infrastructure.boveda import boveda

        _check_bearer_or_401(request, token)
        activa = boveda_clave_activa(request.app.state)
        if activa is None:
            raise HTTPException(status_code=401, detail="bóveda bloqueada")
        nombre = body.get("nombre", "") if isinstance(body, dict) else ""
        valor = body.get("valor", "") if isinstance(body, dict) else ""
        try:
            boveda.guardar(_base(), activa, nombre, valor)
        except boveda.BovedaError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"guardado": nombre}

    @app.get("/api/themes")
    async def themes_get(request: Request):
        _check_bearer_or_401(request, token)
        proyecto = request.query_params.get("project") or ""
        try:
            return {"themes": leer_temas(proyecto)}
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/actualizaciones")
    async def actualizaciones_get(request: Request):
        """The update check, or the reason it does not run (B-42).

        The policy is `updates.mode` of the configuration, read from the state
        layer and not from a project's: whether this machine looks for a new
        version is not something a repository decides. `notify` is the check
        the interface asks for when it opens Preferences, and `disable` never
        goes to the network and says so. No mode installs anything —the
        product has no self-updater—, so the answer keeps the same shape
        either way: local version, remote version, whether there is a new one
        and the state of the check itself.
        """
        from multiagentg.infrastructure.actualizar import comprobar
        from multiagentg.infrastructure.agent_server.runtime_settings import (
            leer_politica_update,
        )

        _check_bearer_or_401(request, token)
        if not leer_politica_update().consulta:
            return {
                "local": _version_del_producto(),
                "remota": None,
                "hay_nueva": False,
                "estado": "desactivado",
                "motivo": "updates.mode = disable in the configuration",
            }
        return await asyncio.to_thread(comprobar)

    @app.get("/api/logs")
    async def logs_get(request: Request):
        from multiagentg.infrastructure.logs import bitacora

        _check_bearer_or_401(request, token)
        raiz = _base() / "logs"
        runs = sorted(
            [p for p in raiz.glob("*") if p.is_dir()],
            key=lambda p: p.name,
        )
        if not runs:
            return {"tail": ""}
        return {"tail": bitacora.cola(runs[-1], lineas=200)}

    @app.get("/api/conversaciones/{conversation_id}/transcripcion")
    async def transcripcion_get(conversation_id: str, request: Request):
        """La transcripción de una conversación, en la página que lee la interfaz.

        La interfaz exporta a md/zip con su propio exportador
        (`vendor/agent-canvas/src/utils/transcript-export`) y le pide los
        eventos a una página `{items, next_page_id}`. Las del servidor vendido
        van con su clave de sesión, que nadie inyecta cuando la interfaz se abre
        en un navegador: la exportación se quedaba sin camino. Aquí van con
        nuestro Bearer y con lo que el servidor vendido ya dejó persistido, sin
        abrir el agente ni llamar al modelo.
        """
        _check_bearer_or_401(request, token)
        try:
            eventos = await asyncio.to_thread(
                leer_transcripcion,
                _raiz_conversaciones(request),
                conversation_id,
            )
        except MagApiError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ConversacionInexistente as e:
            raise HTTPException(status_code=404, detail=str(e)) from None
        return {"items": eventos, "next_page_id": None}

    @app.get("/api/diagnostico")
    async def diagnostico_get(request: Request):
        import tempfile
        import time

        from fastapi.responses import FileResponse

        from multiagentg.infrastructure.logs import bitacora

        _check_bearer_or_401(request, token)
        destino = (
            Path(tempfile.gettempdir()) / f"mag-diagnostico-{int(time.time())}.zip"
        )
        await asyncio.to_thread(bitacora.exportar, _base(), destino)
        return FileResponse(
            destino, media_type="application/zip", filename=destino.name
        )

    @app.get("/api/permisos")
    async def permisos_get(request: Request):
        _check_bearer_or_401(request, token)
        return {"reglas": _o_400(leer_permisos)}

    @app.put("/api/permisos")
    async def permisos_put(request: Request, body: list[dict[str, str]]):
        _check_bearer_or_401(request, token)
        return {"reglas": _o_400(guardar_permisos, body)}

    @app.post("/api/investigar")
    async def investigar_post(request: Request, body: dict):
        import os

        from multiagentg.infrastructure.web.investigar import (
            InvestigacionError,
            investigar,
        )

        _check_bearer_or_401(request, token)
        consulta = body.get("consulta", "") if isinstance(body, dict) else ""
        if not isinstance(consulta, str) or not consulta.strip():
            raise HTTPException(status_code=400, detail="consulta vacía")
        # La API de búsqueda es de pago: el ritmo se limita (P-055). Lo inválido
        # de arriba no gasta cupo.
        exigir_cupo(request.app.state.limite_investigar)
        try:
            hallados = await asyncio.to_thread(
                investigar, consulta.strip(), os.environ.get("TAVILY_API_KEY", "")
            )
        except InvestigacionError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"resultados": hallados}

    @app.get("/api/modos")
    async def modos_get(request: Request):
        _autorizar_modos(request)
        return _o_400(modos_en_vigor)

    @app.put("/api/modos")
    async def modos_put(request: Request, body: ModosBody):
        _autorizar_modos(request)
        parche = {}
        if body.agent:
            parche["agent"] = {"mode": body.agent}
        if body.permission:
            parche["agent"] = {
                **parche.get("agent", {}),
                "permission": body.permission,
            }
        _o_400(leer_prefs)
        if parche:
            _o_400(guardar_prefs, parche)
        en_vigor = _o_400(modos_en_vigor)
        return {
            clave: en_vigor[clave]
            for clave in ("agent", "permission", "motivo")
            if clave in en_vigor
        }

    # --- MCP: servidores remotos configurados desde el producto (P-126) -------
    #
    # El mismo manifiesto que lee el SDK vendido (`agent_settings.mcp_config`),
    # escrito por la misma puerta que siembra el producto sus propios
    # servidores (`infrastructure/mcp/configuracion.py`). El secreto viaja en
    # la petición —como la clave de `/api/brains/connect`— y nunca en la
    # respuesta: lo que se devuelve es el nombre, el destino y la estrategia.

    class McpBody(BaseModel):
        nombre: str = ""
        url: str = ""
        transporte: str = ""
        comando: str = ""
        args: list[str] = []
        autorizacion: str = ""
        secreto: str = ""
        header: str = ""
        usuario: str = ""
        client_id: str = ""
        scopes: str = ""
        descripcion: str = ""

    def _mcp_estado(request: Request) -> Path:
        """La carpeta de estado cuyos ajustes del vendor lee ESTE servidor.

        `OH_PERSISTENCE_DIR` es `<estado>/agente` (P-027): su padre es el
        estado, que es donde vive la clave que cifra los secretos. Sin ella
        (un montaje a mano), el estado del doctor.
        """
        import os

        persistencia = os.environ.get("OH_PERSISTENCE_DIR")
        if persistencia:
            return Path(persistencia).resolve().parent
        return _base()

    def _o_400_mcp(fn, *args):
        from multiagentg.infrastructure.mcp import configuracion

        try:
            return fn(*args)
        except configuracion.McpInvalida as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/mcp")
    async def mcp_get(request: Request):
        _check_bearer_or_401(request, token)
        from multiagentg.infrastructure.mcp import configuracion

        servidores = _o_400_mcp(
            configuracion.listar,
            _mcp_estado(request),
            getattr(request.app.state, "config", None),
        )
        return {"servidores": [vista.como_diccionario() for vista in servidores]}

    @app.post("/api/mcp")
    async def mcp_post(request: Request, body: McpBody):
        _check_bearer_or_401(request, token)
        from multiagentg.infrastructure.mcp import configuracion

        peticion = _o_400_mcp(configuracion.peticion_del_cuerpo, body.model_dump())
        vista = _o_400_mcp(
            configuracion.anadir,
            peticion,
            _mcp_estado(request),
            getattr(request.app.state, "config", None),
        )
        return {"servidor": vista.como_diccionario()}

    @app.delete("/api/mcp/{nombre}")
    async def mcp_delete(nombre: str, request: Request):
        _check_bearer_or_401(request, token)
        from multiagentg.infrastructure.mcp import configuracion

        borrado = _o_400_mcp(
            configuracion.quitar,
            nombre,
            _mcp_estado(request),
            getattr(request.app.state, "config", None),
        )
        if not borrado:
            raise HTTPException(
                status_code=404, detail=f"el servidor {nombre!r} no estaba configurado"
            )
        return {"borrado": nombre}
