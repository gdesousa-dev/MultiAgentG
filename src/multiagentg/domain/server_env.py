"""The persisted server environment: variables, the name it answers to, origins (B-15).

Layer: domain. Pure data and pure rules: no disk, no environment, no clock.
What `mag server set/unset` writes is read with this model, in the two layers
the product already has —the state folder's `prefs.toml` and a project's
`.mag/prefs.toml` (P-120)— exactly as `[presupuesto]` (B-34, `domain.budget`)
and `[websearch]` (B-41, `domain.websearch`) are read: a knob whose keys a user
chooses (an environment variable is named by whoever writes it) is declared
HERE and not in the published schema of `domain/config.py`, whose sections are
the product's own vocabulary. A second declaration of a key would be a second
meaning for it.

Three knobs, one section, `[server]` of that one file:

```toml
[server]
hostname = "localhost"                # the loopback name the server binds
cors = ["http://127.0.0.1:5173"]      # extra origins the CORS policy admits

[server.env]
MAG_MI_VARIABLE = "un-valor"          # the environment the server runs with
```

What this module decides is the SHAPE of a value: that a variable is a name the
operating system accepts, that a hostname is one of the loopback names the bind
already accepts (`agent_server.resolve_bind_host` is the authority, and this
module refuses nothing about it), and that an origin is an absolute origin and
not a path or a URL with credentials in it. WHOSE origin is admitted —loopback,
or the desktop window's own host— is a security decision, and it stays where the
product already makes it (`infrastructure/api/security.py`, P-059).

What this module refuses outright is a CREDENTIAL. A value that carries one —
`domain.secretos.hallazgos`, the single analysis the memories, the project layer
and the export gate already use— belongs to the protected store the product has
for it (`infrastructure/clave_secretos.py`, B-09), not to a configuration file
that travels with a repository. The reason names the KIND it found and never the
text back.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

from multiagentg.domain.secretos import hallazgos

#: The section of `prefs.toml` (and of a project's `.mag/prefs.toml`) these
#: knobs live in. One section for the three: they are one decision —how this
#: machine's server runs— and the file is the one the product points the user at.
SECCION = "server"

#: The key of the table the variables live in. A table and not a flat list of
#: keys because a variable is a NAME and a value, and TOML writes that pair
#: without a second format.
CLAVE_ENV = "env"

#: The key of the loopback name the server binds.
CLAVE_HOSTNAME = "hostname"

#: The key of the extra origins the CORS policy admits.
CLAVE_CORS = "cors"

#: A name an operating system accepts as an environment variable: a letter or
#: an underscore to start, then letters, digits or underscores, and bounded so a
#: typo cannot write a table nobody reads. 64 is the ceiling `clave_api` already
#: publishes for a name of this product (P-125).
NOMBRE_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")

#: The longest value accepted, in bytes: a configuration file is not a payload,
#: and a value that large is a mistake or an attempt to hide one.
VALOR_MAX_BYTES = 4096

#: The schemes an origin may declare. The desktop window's own `tauri:` scheme
#: is one of them, and the host it carries is decided by the security module.
ESQUEMAS_ORIGEN = ("http", "https", "tauri")


class ServerEnvError(ValueError):
    """A variable, a hostname or an origin this model does not accept."""


@dataclass(frozen=True, slots=True)
class ServerEnv:
    """The three knobs in force, with nothing invented where a file says nothing.

    An empty `hostname` is "the bind's own default", which is what the product
    has always done; an empty `cors` is "no origin beyond the loopback ones the
    server already admits"; an empty `env` is "the environment the launcher
    gave". None of the three is written back to the file just for existing.
    """

    hostname: str = ""
    cors: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)

    def documento(self) -> dict[str, Any]:
        """This state as the section a document would carry.

        Only what is set: a knob nobody wrote is absent from the document, so
        `unset` on a knob that was never stored writes nothing and reads back
        as nothing.
        """
        seccion: dict[str, Any] = {}
        if self.hostname:
            seccion[CLAVE_HOSTNAME] = self.hostname
        if self.cors:
            seccion[CLAVE_CORS] = list(self.cors)
        if self.env:
            seccion[CLAVE_ENV] = dict(sorted(self.env.items()))
        return seccion

    def con_variable(self, nombre: str, valor: str) -> "ServerEnv":
        """The same state with one variable stored, the rest untouched."""
        nombre = nombre_variable(nombre)
        valor = valor_de_variable(valor)
        nuevo = dict(self.env)
        nuevo[nombre] = valor
        return replace(self, env=nuevo)

    def sin_variable(self, nombre: str) -> "ServerEnv":
        """The same state without one variable: an absent one changes nothing."""
        nombre = nombre_variable(nombre)
        if nombre not in self.env:
            return self
        nuevo = {clave: valor for clave, valor in self.env.items() if clave != nombre}
        return replace(self, env=nuevo)

    def con_hostname(self, hostname: str) -> "ServerEnv":
        """The same state with the loopback name the server binds."""
        return replace(self, hostname=hostname.strip())

    def con_origen(self, origen: str) -> "ServerEnv":
        """The same state with one more origin admitted by the CORS policy."""
        origen = forma_de_origen(origen)
        if origen in self.cors:
            return self
        return replace(self, cors=(*self.cors, origen))

    def sin_origen(self, origen: str) -> "ServerEnv":
        """The same state without one origin: an absent one changes nothing."""
        origen = forma_de_origen(origen)
        if origen not in self.cors:
            return self
        return replace(self, cors=tuple(o for o in self.cors if o != origen))


def nombre_variable(texto: str) -> str:
    """The name of a variable, as the operating system accepts it.

    The reason names the rule and never the text: a name that is not one is a
    typo, and the way to fix it is to see what a name is.
    """
    if not isinstance(texto, str):
        raise ServerEnvError("el nombre de la variable debe ser texto")
    nombre = texto.strip()
    if not nombre:
        raise ServerEnvError("falta el nombre de la variable")
    if NOMBRE_VARIABLE.fullmatch(nombre) is None:
        raise ServerEnvError(
            "el nombre de la variable debe empezar por letra o guion bajo y "
            "seguir con letras, digitos o guiones bajos"
        )
    return nombre


def valor_de_variable(texto: str) -> str:
    """The value of a variable: text, bounded, and never a credential.

    An empty value is refused HERE and not stored: a variable set to nothing is
    a variable the launcher did not set, and storing it would make the file say
    something the environment does not.
    """
    if not isinstance(texto, str):
        raise ServerEnvError("el valor de la variable debe ser texto")
    valor = texto.strip()
    if not valor:
        raise ServerEnvError("el valor de la variable está vacío")
    if len(valor.encode("utf-8")) > VALOR_MAX_BYTES:
        raise ServerEnvError(f"el valor pasa de {VALOR_MAX_BYTES} bytes")
    encontrados = hallazgos(valor)
    if encontrados:
        raise ServerEnvError(
            "el valor lleva " + " or ".join(encontrados) + ": va al almacén "
            "protegido de secretos (`mag secreto guardar`), no a prefs.toml"
        )
    return valor


def forma_de_origen(texto: str) -> str:
    """The shape of an origin: an absolute origin, and nothing else.

    A path, a credentials-carrying URL, a query or a fragment are not origins,
    and storing one would make the CORS policy compare against something that
    can never arrive. WHOSE origin is admitted is decided elsewhere
    (`security.origin_allowed`), which is where the product already decides it.
    """
    if not isinstance(texto, str):
        raise ServerEnvError("el origen debe ser texto")
    origen = texto.strip()
    if not origen:
        raise ServerEnvError("falta el origen")
    try:
        parsed = urlsplit(origen)
        _ = parsed.port
    except ValueError as exc:
        raise ServerEnvError(f"el origen no es una URL válida: {exc}") from exc
    if parsed.scheme not in ESQUEMAS_ORIGEN:
        raise ServerEnvError("el origen debe ser http, https o tauri")
    if not parsed.hostname:
        raise ServerEnvError("el origen no tiene host")
    if parsed.username or parsed.password:
        raise ServerEnvError("el origen no puede llevar credenciales dentro")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ServerEnvError("el origen no puede llevar ruta, consulta ni fragmento")
    return origen


def from_dict(bloque: Any) -> ServerEnv:
    """The section of one file as this model, or `ServerEnvError`.

    A key this model does not know is left alone rather than refused: a file
    written by a newer revision, or by hand, must not make the knobs
    unreadable, and the ones it does know keep their meaning. A value that
    cannot be read raises, so the reader can leave the documented state in
    force and say so —the same contract `domain.budget` has (B-34).
    """
    if bloque is None:
        return ServerEnv()
    if not isinstance(bloque, Mapping):
        raise ServerEnvError(f"[{SECCION}] debe ser una tabla")
    hostname = bloque.get(CLAVE_HOSTNAME, "")
    cors = bloque.get(CLAVE_CORS, ())
    variables = bloque.get(CLAVE_ENV, {})
    if hostname not in (None, "") and not isinstance(hostname, str):
        raise ServerEnvError(f"{SECCION}.{CLAVE_HOSTNAME} debe ser texto")
    if cors is None:
        cors = ()
    if isinstance(cors, str):
        cors = [cors]
    if not isinstance(cors, list | tuple):
        raise ServerEnvError(f"{SECCION}.{CLAVE_CORS} debe ser una lista")
    origenes = tuple(forma_de_origen(origen) for origen in cors)
    if variables is None:
        variables = {}
    if not isinstance(variables, Mapping):
        raise ServerEnvError(f"{SECCION}.{CLAVE_ENV} debe ser una tabla")
    pares: dict[str, str] = {}
    for nombre, valor in variables.items():
        nombre = nombre_variable(str(nombre))
        if not isinstance(valor, str):
            raise ServerEnvError(f"{SECCION}.{CLAVE_ENV}.{nombre} debe ser texto")
        if not valor.strip():
            # A variable stored empty is a variable nobody set: it contributes
            # nothing and it is not a value the file should have written.
            continue
        pares[nombre] = valor.strip()
    return ServerEnv(hostname=str(hostname or "").strip(), cors=origenes, env=pares)
