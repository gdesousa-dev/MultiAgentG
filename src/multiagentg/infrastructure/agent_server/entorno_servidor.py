"""Where the persisted server environment lives: `[server]` of `prefs.toml` (B-15).

Layer: infrastructure. It knows the FILE (`prefs.toml`, in the state folder and
in a project's `.mag` layer, P-120) and the POLICY whose value the product
admits; the shape of each value is `domain.server_env`, which this module reads
every document with.

Why this section and not the published schema. `prefs.toml` has ONE contract
(`domain/config.py`) and one reader that projects its sections
(`mag_api.leer_prefs`): it projects exactly what `PREFS_DEFECTO` announces. The
keys of this section are chosen by whoever writes them —an environment variable
is named by the person who needs it, and an origin belongs to whichever tool
opens the browser— so they cannot be announced there: a second declaration of a
key would be a second meaning for it. The product already has this shape of
knob and reads it out of the same file with the same layers and precedence:
`[presupuesto]` (B-34) and `[websearch]` (B-41), whose shared reader is
`mag_api.seccion_en_capas`. That is the reader here, so a key keeps one meaning
in every layer and there is no second configuration store.

What this module adds on top of that read is the product's own policy:

- a hostname is a loopback name, decided by the one function that decides the
  bind (`agent_server.resolve_bind_host`, ADR 0002), so the stored name can only
  ever be `127.0.0.1`, `localhost` or `::1`;
- an origin is admitted by the one function that decides an Origin
  (`security.origin_allowed`, P-059), so the CORS knob can widen the policy to
  another loopback origin —a dev server on `127.0.0.1:5173`— and to nothing that
  is not this machine's;
- a value that carries a credential is not honoured, whichever file declared
  it. The analysis is the one the memories, the project layer and the export
  gate already use (`domain.secretos.hallazgos`): the key contributes nothing
  and the log names the KIND, never the text (B-09).

Writing touches the state file and only the `[server]` table of it: the rest of
the document is read, mutated in place and written back with tomlkit, the same
pair `mag_api._leer_toml`/`mag_api._guardar_toml` use, so no comment or section
of the file is lost.
"""

import logging
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from multiagentg.domain.secretos import contiene_secreto
from multiagentg.domain.server_env import (
    CLAVE_ENV,
    SECCION,
    ServerEnv,
    ServerEnvError,
)
from multiagentg.infrastructure.managed_config import ManagedConfigError

_REGISTRO = logging.getLogger("multiagentg.agent_server")

#: The name of the state file the section lives in, next to the ones
#: `leer_prefs` reads: the file the product points the user at.
FICHERO = "prefs.toml"


class EntornoServidorError(ValueError):
    """A value the product refuses for `[server]`, or a file it cannot write."""


def _carpeta_de_estado(carpeta: str | Path | None) -> Path:
    """The state folder: the given one, or the product's own (`MULTIAGENTG_HOME`)."""
    from multiagentg.infrastructure import doctor

    if carpeta:
        return Path(carpeta).expanduser()
    return doctor.default_state_dir()


def _ruta_del_estado(carpeta: str | Path | None) -> Path:
    return _carpeta_de_estado(carpeta) / FICHERO


def _leer_documento(ruta: Path):
    """The TOML document of one file, empty when there is no file.

    A file that cannot be read or parsed raises naming it: a configuration file
    the product points the user at is repaired by the person who broke it, and
    a write that started from an empty document would erase the rest of it.
    """
    import tomlkit

    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except FileNotFoundError, NotADirectoryError:
        return tomlkit.document()
    except UnicodeDecodeError as exc:
        raise EntornoServidorError(
            f"{ruta.name} cannot be read: it is not UTF-8 text"
        ) from exc
    except OSError as exc:
        raise EntornoServidorError(
            f"{ruta.name} cannot be read: {exc.strerror or type(exc).__name__}"
        ) from exc
    try:
        return tomlkit.parse(texto)
    except ValueError as exc:
        raise EntornoServidorError(f"{ruta.name} corrupto: {exc}") from exc


def _guardar_documento(ruta: Path, doc) -> None:
    import tomlkit

    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        raise EntornoServidorError(f"no se puede escribir {ruta.name}: {exc}") from exc


def seccion_en_fuerza(
    cwd: str | None = None, carpeta: str | Path | None = None
) -> dict[str, Any]:
    """The section as the layers declare it, merged per key.

    A nested table (`[server.env]`, a list of origins) is ONE key, so a layer
    that declares it declares all of it: the same rule the flat sections have.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    return mag_api.seccion_en_capas(
        SECCION, cwd, base=_carpeta_de_estado(carpeta)
    ).fusion


def _sin_credenciales(estado: ServerEnv, donde: str) -> ServerEnv:
    """The same state without the keys whose value carries a credential.

    A file that travels with a repository —a project's `.mag/prefs.toml`— and a
    file on this machine both go through here: whichever one declared it, a
    credential in a configuration file is not honoured. The store the product
    has for credentials is the protected one (`mag secreto guardar`), and the
    reason says so with the KIND and never the text.
    """
    if not estado.env:
        return estado
    limpio: dict[str, str] = {}
    for nombre, valor in estado.env.items():
        if contiene_secreto(valor):
            _REGISTRO.warning(
                "%s [%s].%s carries a credential: it contributes nothing; "
                "store it with `mag secreto guardar`",
                donde,
                CLAVE_ENV,
                nombre,
            )
            continue
        limpio[nombre] = valor
    if len(limpio) == len(estado.env):
        return estado
    return replace(estado, env=limpio)


def leer(cwd: str | None = None, carpeta: str | Path | None = None) -> ServerEnv:
    """The knobs in force, with nothing invented where no file says anything.

    A value of the user's files that cannot be read leaves the documented state
    in force —no hostname, no extra origin, no variable— and says so in the log,
    which is the contract `budget_in_force` already has (B-34): a file that
    cannot be read is not a reason to stop working. What the system declares
    stays in force, and a value of it the product refuses is an error.
    """
    from multiagentg.domain.server_env import from_dict
    from multiagentg.infrastructure.agent_server import mag_api

    capas = mag_api.seccion_en_capas(SECCION, cwd, base=_carpeta_de_estado(carpeta))
    _exigir_politica_del_sistema(capas.sistema)
    estado = capas.modelo(from_dict, ServerEnvError, ServerEnv)
    return _sin_credenciales(estado, "prefs.toml")


def _exigir_politica_del_sistema(declarado: Mapping[str, Any]) -> None:
    """A hostname or origin of the system that this product refuses is an error,
    not a knob quietly left out."""
    if not declarado:
        return
    from multiagentg.domain.server_env import from_dict
    from multiagentg.infrastructure.agent_server.agent_server import resolve_bind_host
    from multiagentg.infrastructure.api.security import origin_allowed

    try:
        propio = from_dict(declarado)
        if propio.hostname:
            resolve_bind_host(propio.hostname, auth_enabled=True)
    except ValueError as exc:
        raise ManagedConfigError(
            f"[{SECCION}] invalid in the system configuration: {exc}"
        ) from exc
    ajenos = [origen for origen in propio.cors if not origin_allowed(origen)]
    if ajenos:
        raise ManagedConfigError(
            f"[{SECCION}].cors in the system configuration: "
            f"{', '.join(ajenos)} is not an origin of this machine"
        )


def _leer_del_estado(carpeta: str | Path | None) -> ServerEnv:
    """The state file's own knobs: what a write starts from.

    A write stores in the state file, so it must not start from what another
    layer declares, nor from nothing when the file cannot be read.
    """
    from multiagentg.domain.server_env import from_dict

    declarado = _leer_documento(_ruta_del_estado(carpeta)).get(SECCION)
    try:
        estado = from_dict(declarado)
    except ServerEnvError as exc:
        _REGISTRO.warning("[%s] invalid (%s): defaults in force", SECCION, exc)
        return ServerEnv()
    return _sin_credenciales(estado, "prefs.toml")


def _escribir_seccion(seccion: dict[str, Any], carpeta: str | Path | None) -> None:
    """Write `seccion` as the `[server]` table of the state file, and only that.

    The document is read whole, the table replaced and the file written back, so
    a section or a comment of the file survives a `mag server set`.
    """
    ruta = _ruta_del_estado(carpeta)
    doc = _leer_documento(ruta)
    if not seccion:
        # Nothing left to declare: the section goes, rather than staying as an
        # empty table nobody wrote.
        if doc.get(SECCION) is not None:
            del doc[SECCION]
        _guardar_documento(ruta, doc)
        return
    tabla = doc.get(SECCION)
    if tabla is None or not isinstance(tabla, Mapping):
        import tomlkit

        tabla = tomlkit.table()
        doc[SECCION] = tabla
    for clave in list(tabla):
        del tabla[clave]
    for clave, valor in seccion.items():
        tabla[clave] = valor
    _guardar_documento(ruta, doc)


def _transicion(nueva: ServerEnv, carpeta: str | Path | None) -> tuple[bool, ServerEnv]:
    """Apply a change to the file and answer (cambió, lo que queda en fuerza).

    Nothing is written when nothing changed: a `set` of a value that is already
    stored, or an `unset` of a variable that was never there, leaves the file
    byte for byte as it was —which is also what makes the restart that follows
    a change the only restart there is (B-15).
    """
    if nueva == _leer_del_estado(carpeta):
        return False, nueva
    _escribir_seccion(nueva.documento(), carpeta)
    return True, nueva


def fijar_variable(
    nombre: str, valor: str, carpeta: str | Path | None = None
) -> tuple[bool, ServerEnv]:
    """Store one variable in the state file."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.con_variable(nombre, valor), carpeta)


def quitar_variable(
    nombre: str, carpeta: str | Path | None = None
) -> tuple[bool, ServerEnv]:
    """Take one variable out of the state file; an absent one changes nothing."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.sin_variable(nombre), carpeta)


def fijar_hostname(
    hostname: str, carpeta: str | Path | None = None
) -> tuple[bool, ServerEnv]:
    """Store the loopback name the server binds."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.con_hostname(_hostname_admitido(hostname)), carpeta)


def quitar_hostname(carpeta: str | Path | None = None) -> tuple[bool, ServerEnv]:
    """Forget the stored name: the bind's own default comes back."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.con_hostname(""), carpeta)


def fijar_origen(
    origen: str, carpeta: str | Path | None = None
) -> tuple[bool, ServerEnv]:
    """Admit one more origin in the CORS policy."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.con_origen(_origen_admitido(origen)), carpeta)


def quitar_origen(
    origen: str, carpeta: str | Path | None = None
) -> tuple[bool, ServerEnv]:
    """Stop admitting one origin; an absent one changes nothing."""
    estado = _leer_del_estado(carpeta)
    return _transicion(estado.sin_origen(origen), carpeta)


def hostname_en_fuerza(cwd: str | None = None) -> str:
    """The name the server binds, or "" for the bind's own default.

    The decision is the bind's own, once: `resolve_bind_host` accepts the
    loopback names and refuses everything else with the reason it has always
    given, so a name written by hand in the file cannot widen the bind.
    """
    from multiagentg.infrastructure.agent_server.agent_server import resolve_bind_host

    nombre = leer(cwd).hostname
    if not nombre:
        return ""
    try:
        return resolve_bind_host(nombre, auth_enabled=True)
    except ValueError as exc:
        _REGISTRO.warning(
            "[%s].hostname invalid (%s): the bind's default in force", SECCION, exc
        )
        return ""


def origenes_cors(cwd: str | None = None) -> list[str]:
    """The extra origins the CORS policy admits, validated by the one decision.

    `security.origin_allowed` is the product's single decision about an Origin
    (P-059), shared by the HTTP middleware and the handshake. An origin the file
    declares and that decision refuses contributes nothing and says so in the
    log: the policy stays the loopback one the server already has.
    """
    from multiagentg.infrastructure.api.security import origin_allowed

    admitidos: list[str] = []
    for origen in leer(cwd).cors:
        if not origin_allowed(origen):
            _REGISTRO.warning(
                "[%s].cors: %s is not an origin of this machine: it contributes nothing",
                SECCION,
                origen,
            )
            continue
        if origen not in admitidos:
            admitidos.append(origen)
    return admitidos


def entorno_del_servidor(cwd: str | None = None) -> dict[str, str]:
    """The variables the server runs with, as `NOMBRE=valor` pairs.

    What the environment of the process ALREADY has wins over the file: a
    launcher that sets a variable is saying something about this run, which is
    the precedence `_aplicar_cuentas` and `cargar_claves` already apply to the
    keys they load from the state.
    """
    import os

    acumulado: dict[str, str] = {}
    for nombre, valor in leer(cwd).env.items():
        acumulado[nombre] = os.environ.get(nombre) or valor
    return acumulado


def _hostname_admitido(hostname: str) -> str:
    """A hostname the bind accepts, as written, or the refusal with its reason.

    The file keeps the name the person wrote —what a document declares is what a
    write stores, like every other key of this file— and the NORMALIZATION is the
    read's: `hostname_en_fuerza` answers with what the bind really listens on.
    """
    from multiagentg.infrastructure.agent_server.agent_server import resolve_bind_host

    texto = (hostname or "").strip()
    if not texto:
        raise EntornoServidorError("falta el nombre de host")
    try:
        resolve_bind_host(texto, auth_enabled=True)
    except ValueError as exc:
        raise EntornoServidorError(str(exc)) from exc
    return texto


def _origen_admitido(origen: str) -> str:
    """An origin this machine owns, or the refusal naming the decision.

    The shape is `domain.server_env.forma_de_origen`'s; whose origin it is, is
    `security.origin_allowed`'s. Both, or the CORS policy cannot widen to it.
    """
    from multiagentg.infrastructure.api.security import origin_allowed

    texto = (origen or "").strip()
    if not texto:
        raise EntornoServidorError("falta el origen")
    if not origin_allowed(texto):
        raise EntornoServidorError(
            f"{texto} no es un origen de esta máquina (solo loopback o la ventana)"
        )
    return texto


def nombres_de_variables(cwd: str | None = None) -> tuple[str, ...]:
    """The names stored, in the order a document would write them.

    Names, never values: a caller that shows what is stored (`mag server get`)
    has nothing to hide, and this is the only answer the module gives.
    """
    return tuple(sorted(leer(cwd).env))


def variable(nombre: str, carpeta: str | Path | None = None) -> str | None:
    """The stored value of one variable, or None when there is none.

    The value is the module's own answer to a caller that has to APPLY it (the
    relay restart hands it to the process it spawns). A caller that SHOWS what is
    stored asks for `nombres_de_variables` instead: no text of a value is
    written to a stream by anything above this module (B-15).
    """
    if not isinstance(nombre, str):
        return None
    nombre = nombre.strip()
    return leer(carpeta=carpeta).env.get(nombre)
