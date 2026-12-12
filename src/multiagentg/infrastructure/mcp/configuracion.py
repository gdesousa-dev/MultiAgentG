"""Remote MCP servers, configured from the product's surfaces (P-126).

The vendored SDK reads remote MCP servers —a URL, with OAuth or a token—
out of `agent_settings.mcp_config` in its own settings store
(`vendor/openhands/sdk/mcp/config.py`), but no surface of this product
wrote that manifest: the parity audit of 2026-11-11 found the row open
because a remote server could only be configured by hand-editing the
vendor's JSON. This module is the ONE writer of the user's MCP entries,
over the same stack the product already has:

- the manifest is the vendor's own `MCPServer` model, built here and
  nowhere else —the same decision `infrastructure/engram/config.py` made
  for the memory server, so there is no second MCP format in the product;
- the write goes through the vendor's settings store with
  `get_settings_store().update()`, the same door
  `infrastructure/engram/siembra.py` uses to seed the memory server, so a
  server configured here is read by the same store the agent-server reads;
- the server name is validated with the P-042 identity rule
  (`domain/risk/mcp.nombre_mcp`), so `mcp:<server>:<tool>` stays
  unambiguous for `permisos.toml` and for the gate;
- the destination is checked with the restrictions that already exist
  (`infrastructure/brain_health/destinos.py`), the same ones the brains
  probe applies, instead of a second destination rule;
- the secret never travels in clear: it enters as the vendor's
  `SecretStr`, the store encrypts it with `OH_SECRET_KEY`, and the key
  that protects that cipher is the one `infrastructure/clave_secretos.py`
  keeps under the system's protection (DPAPI on Windows). Nothing of the
  secret is ever returned: the views this module answers carry the
  strategy, never the value.

Configuring does not contact the server (the owner's rule): no MCP
connection is opened here. The only work done at configuration time is
the destination check, which resolves the host the same way the brains
probe does —a name lookup, not a connection— and refuses what it refuses
everywhere else: the link-local addresses (the cloud's metadata service)
and a secret that would travel in clear text to a public host.

The vendor is imported lazily and in the order it requires
(`warm_up_sdk`), so the validation below is testable without it.
"""

import os
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from multiagentg.domain import secretos
from multiagentg.domain.risk.mcp import NombreMcpInvalido, nombre_mcp
from multiagentg.infrastructure.brain_health import destinos

#: The remote transports the vendor's `MCPServer` understands
#: (`MCPTransport` in `openhands.sdk.mcp.config`).
TRANSPORTES_REMOTOS = ("http", "streamable-http", "sse")
#: The transport of a local server the product launches.
TRANSPORTE_STDIO = "stdio"
#: The schemes a remote MCP server may be reached by.
ESQUEMAS = ("http", "https")
#: The auth strategies the vendor's `MCPAuthCredential` union carries.
AUTORIZACIONES = ("none", "bearer", "api_key", "header", "basic", "oauth2")
#: The strategies that carry a secret in the manifest.
CON_SECRETO = ("bearer", "api_key", "header", "basic", "oauth2")
#: The name the product seeds for memory (P-121): this surface does not
#: take it, so a user's server cannot silently replace the memory one.
RESERVADO = "engram"


class McpInvalida(ValueError):
    """A configuration that cannot be what it says it is."""


@dataclass(frozen=True, slots=True)
class Peticion:
    """What a surface asks to write, before the vendor touches it.

    `secreto` is the one field that carries a credential. It is never
    written to disk outside the vendor's encrypted store and never comes
    back out: the surfaces read it from the standard input (the CLI) or
    from the body of a loopback request (the API), the same care
    `mag secreto guardar` and `/api/brains/connect` already take.
    """

    nombre: str = ""
    url: str = ""
    transporte: str = ""
    comando: str = ""
    args: tuple[str, ...] = ()
    autorizacion: str = ""
    secreto: str = ""
    header: str = ""
    usuario: str = ""
    client_id: str = ""
    scopes: str = ""
    descripcion: str = ""


@dataclass(frozen=True, slots=True)
class Vista:
    """One configured server as the surfaces show it: never a secret."""

    nombre: str
    destino: str = ""
    comando: str = ""
    args: tuple[str, ...] = ()
    transporte: str = ""
    autorizacion: str = ""
    cabecera: str = ""
    usuario: str = ""
    client_id: str = ""
    activo: bool = True
    descripcion: str = ""

    def como_diccionario(self) -> dict[str, object]:
        return {
            "nombre": self.nombre,
            "destino": self.destino,
            "comando": self.comando,
            "args": list(self.args),
            "transporte": self.transporte,
            "autorizacion": self.autorizacion,
            "cabecera": self.cabecera,
            "usuario": self.usuario,
            "client_id": self.client_id,
            "activo": self.activo,
            "descripcion": self.descripcion,
        }


def peticion_del_cuerpo(cuerpo: Mapping[str, object]) -> Peticion:
    """The request a body of the API describes, with its types checked.

    A wrong type is a refusal with its reason, not a coercion: an `args`
    that is not a list of strings would launch a server that was not
    configured.
    """
    if not isinstance(cuerpo, Mapping):
        raise McpInvalida("el cuerpo debe ser un objeto")

    def texto(clave: str) -> str:
        valor = cuerpo.get(clave, "")
        if valor is None:
            return ""
        if not isinstance(valor, str):
            raise McpInvalida(f"{clave} debe ser texto")
        return valor.strip()

    crudos = cuerpo.get("args", [])
    if crudos is None:
        crudos = []
    if not isinstance(crudos, list) or not all(isinstance(x, str) for x in crudos):
        raise McpInvalida("args debe ser una lista de textos")

    return Peticion(
        nombre=texto("nombre"),
        url=texto("url"),
        transporte=texto("transporte"),
        comando=texto("comando"),
        args=tuple(crudos),
        autorizacion=texto("autorizacion"),
        secreto=texto("secreto"),
        header=texto("header"),
        usuario=texto("usuario"),
        client_id=texto("client_id"),
        scopes=texto("scopes"),
        descripcion=texto("descripcion"),
    )


def validar(peticion: Peticion) -> None:
    """Everything that can be refused, refused with its reason.

    Pure: no disk, no network, no vendor. The destination check resolves a
    name (`brain_health.destinos`, the seam the tests substitute), which
    is a lookup and not a connection to the server.
    """
    _validar_nombre(peticion.nombre)
    remoto = bool(peticion.url.strip())
    local = bool(peticion.comando.strip())
    if remoto and local:
        raise McpInvalida(
            "un servidor es remoto (url) o stdio (comando), no las dos cosas"
        )
    if remoto:
        _validar_remoto(peticion)
    elif local:
        _validar_stdio(peticion)
    else:
        raise McpInvalida(
            "falta la url de un servidor remoto o el comando de uno stdio"
        )
    _validar_autorizacion(peticion)
    _validar_sin_secretos_fuera(peticion)


def _validar_nombre(nombre: str) -> None:
    """The name the gate will build its identity with (P-042).

    `nombre_mcp` is the single place that decides whether a name can be
    part of `mcp:<server>:<tool>`: it is called here with a fixed tool
    name, so a broken server name is refused by the same rule the gate
    reads, not by a copy of it.
    """
    if not nombre.strip():
        raise McpInvalida("el servidor no tiene nombre")
    if nombre.strip() == RESERVADO:
        raise McpInvalida(
            f"{RESERVADO!r} es el nombre que el producto siembra para la memoria "
            "(P-121): elige otro para no dejarla sin servidor"
        )
    try:
        nombre_mcp(nombre.strip(), "herramienta")
    except NombreMcpInvalido as exc:
        raise McpInvalida(str(exc)) from exc


def _validar_remoto(peticion: Peticion) -> None:
    url = peticion.url.strip()
    try:
        esquema = (urllib.parse.urlsplit(url).scheme or "").lower()
    except ValueError as exc:
        raise McpInvalida(f"la url {url!r} no se entiende: {exc}") from exc
    if not esquema:
        raise McpInvalida(
            f"la url {url!r} no tiene esquema: escríbela entera "
            "(https://host/mcp), que un host a secas no es un destino"
        )
    if esquema not in ESQUEMAS:
        raise McpInvalida(
            f"el esquema {esquema!r} no es uno que hable un servidor MCP remoto "
            f"({', '.join(ESQUEMAS)})"
        )
    transporte = (peticion.transporte.strip() or "http").lower()
    if transporte not in TRANSPORTES_REMOTOS:
        raise McpInvalida(
            f"transporte desconocido: {transporte!r} no es uno de "
            f"{', '.join(TRANSPORTES_REMOTOS)}"
        )
    # The destination restrictions that already exist (P-055/P-083), the
    # same door the brains probe and the Engram configuration use.
    bloqueo = destinos.motivo_de_bloqueo(url)
    if bloqueo:
        raise McpInvalida(bloqueo)
    if _lleva_secreto(peticion.autorizacion) and destinos.clave_iria_en_claro(
        url, destinos.direcciones(url)
    ):
        raise McpInvalida(
            f"el secreto de {url!r} viajaría en claro: usa https, o un servidor "
            "de esta máquina o de tu propia red"
        )


def _validar_stdio(peticion: Peticion) -> None:
    transporte = peticion.transporte.strip().lower()
    if transporte and transporte != TRANSPORTE_STDIO:
        raise McpInvalida(
            f"un servidor con comando es stdio, no {transporte!r}: el transporte "
            f"{TRANSPORTE_STDIO!r} va con url y {transporte!r} con url"
        )


def _validar_autorizacion(peticion: Peticion) -> None:
    estrategia = peticion.autorizacion.strip().lower() or "none"
    if estrategia not in AUTORIZACIONES:
        raise McpInvalida(
            f"autorización desconocida: {estrategia!r} no es una de "
            f"{', '.join(AUTORIZACIONES)}"
        )
    if peticion.comando.strip() and estrategia != "none":
        raise McpInvalida(
            "un servidor stdio no lleva estrategia de autorización http: sus "
            "credenciales las pone el propio servidor en su entorno"
        )
    if estrategia == "none":
        if peticion.secreto:
            raise McpInvalida(
                "la autorización 'none' no lleva secreto: quite el token o cambie "
                "la estrategia"
            )
        return
    if estrategia in ("bearer", "api_key", "header") and not peticion.secreto.strip():
        raise McpInvalida(f"la autorización {estrategia!r} necesita su secreto")
    if estrategia == "basic":
        if not peticion.usuario.strip():
            raise McpInvalida("la autorización 'basic' necesita su usuario")
        if not peticion.secreto.strip():
            raise McpInvalida("la autorización 'basic' necesita su contraseña")
    if estrategia == "api_key" and not peticion.header.strip():
        raise McpInvalida("la autorización 'api_key' necesita el nombre de su cabecera")
    if estrategia == "oauth2" and not peticion.client_id.strip():
        raise McpInvalida("la autorización 'oauth2' necesita su client_id")


def _validar_sin_secretos_fuera(peticion: Peticion) -> None:
    """A credential does not ride outside the secret field.

    `domain/secretos` is the rule the product already applies before a
    memory write (P-121): the same shapes are refused here in the url, the
    command, the arguments or the description, so a token cannot end up
    in a field that is echoed by a listing, a log or an export.
    """
    fuera = " ".join(
        (
            peticion.url,
            peticion.comando,
            *peticion.args,
            peticion.header,
            peticion.usuario,
            peticion.client_id,
            peticion.scopes,
            peticion.descripcion,
        )
    )
    hallados = secretos.hallazgos(fuera)
    if hallados:
        raise McpInvalida(
            f"la configuración lleva {hallados[0]} fuera del campo del secreto: "
            "un token va en el secreto, nunca en la url, el comando ni la "
            "descripción"
        )


def _lleva_secreto(autorizacion: str) -> bool:
    return (autorizacion.strip().lower() or "none") in CON_SECRETO


def _preparar_estado(estado: Path) -> None:
    """The environment `mag server` starts with, in this process.

    P-030/P-027: the key that encrypts the secrets of the store, protected
    by the system in the state directory, and the persistence directory
    next to it. With the key already in the environment (the server) both
    steps are no-ops; on the CLI they are what makes the write land in the
    same store the server reads, encrypted.

    A state directory the caller NAMES wins over an `OH_PERSISTENCE_DIR`
    already in the environment. The variable travels: a shell that ran
    `mag server`, a test that left it set, a CI runner with it exported —
    and the first assignment in a process pins it, so a CLI given
    `--state-dir B` used to answer 0, say «servidor X configurado» and
    leave B empty while the entry landed in the other store. Only the
    product's own default state directory honours what the environment
    already carries, which is what keeps `mag mcp` with no `--state-dir`
    agreeing with `mag server` about which store is the user's.
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.clave_secretos import asegurar_en_entorno

    destino = str((estado / "agente").resolve())
    por_defecto = estado.resolve() == doctor.default_state_dir().resolve()
    persistencia = os.environ.get("OH_PERSISTENCE_DIR")
    if (
        not por_defecto
        and persistencia
        and Path(persistencia).resolve().parent != estado.resolve()
    ):
        # The inherited pair belongs to another state's server. Keeping its key
        # after moving the store would make this state unreadable by its own
        # server; an explicit key for THIS same state remains authoritative.
        os.environ.pop("OH_SECRET_KEY", None)
    asegurar_en_entorno(estado, os.environ)
    if por_defecto:
        os.environ.setdefault("OH_PERSISTENCE_DIR", destino)
    else:
        os.environ["OH_PERSISTENCE_DIR"] = destino


def _almacen(config=None):
    """The vendor's settings store: the same one the agent-server reads.

    The config is only used the first time the singleton is built; in the
    server it already exists (its lifespan built it with the cipher), so
    passing one here changes nothing, and on the CLI it is what puts the
    cipher in. Without a key there is no cipher, and without a cipher the
    vendor stores secrets in clear text: the key is read before the store,
    never guessed.
    """
    from multiagentg.infrastructure.engram.config import warm_up_sdk

    warm_up_sdk()
    from openhands.agent_server.config import Config
    from openhands.agent_server.persistence import get_settings_store
    from pydantic import SecretStr

    if config is None:
        from multiagentg.infrastructure.clave_secretos import (
            ClaveSecretosError,
            clave_de_secretos,
        )

        clave = os.environ.get("OH_SECRET_KEY")
        if not clave:
            try:
                clave = clave_de_secretos(_estado_de_la_clave())
            except ClaveSecretosError as exc:
                raise McpInvalida(
                    f"no se pudo leer la clave que protege los secretos: {exc}"
                ) from exc
        config = Config(secret_key=SecretStr(clave))
    return get_settings_store(config)


def _estado_de_la_clave() -> Path:
    """The state directory the key belongs to.

    `OH_PERSISTENCE_DIR` is `<estado>/agente` (P-027): its parent is the
    state directory itself, which is where `clave_secretos` keeps the key.
    """
    persistencia = os.environ.get("OH_PERSISTENCE_DIR")
    if persistencia:
        return Path(persistencia).resolve().parent
    from multiagentg.infrastructure import doctor

    return doctor.default_state_dir()


def _manifiesto(peticion: Peticion):
    """The vendor's `MCPServer` for this request, and nothing else.

    Built through the SDK's own models (`openhands.sdk.mcp.config`), the
    same mapping `infrastructure/engram/config.py` makes for the memory
    server, so the vendor reads exactly what these surfaces write.
    """
    from openhands.sdk.mcp.config import (
        MCPApiKeyAuthCredential,
        MCPBasicAuthCredential,
        MCPBearerAuthCredential,
        MCPHeaderAuthCredential,
        MCPOAuthAuthCredential,
        MCPOAuthAuthentication,
        MCPServer,
    )
    from pydantic import SecretStr

    estrategia = peticion.autorizacion.strip().lower() or "none"
    descripcion = peticion.descripcion.strip() or None
    if peticion.comando.strip():
        return MCPServer(
            command=peticion.comando.strip(),
            args=list(peticion.args) or None,
            transport=TRANSPORTE_STDIO,
            description=descripcion,
        )
    auth = None
    if estrategia == "bearer":
        auth = MCPBearerAuthCredential(
            strategy="bearer", value=SecretStr(peticion.secreto)
        )
    elif estrategia == "api_key":
        auth = MCPApiKeyAuthCredential(
            strategy="api_key",
            value=SecretStr(peticion.secreto),
            header_name=peticion.header.strip(),
        )
    elif estrategia == "header":
        auth = MCPHeaderAuthCredential(
            strategy="header",
            headers={peticion.header.strip(): SecretStr(peticion.secreto)},
        )
    elif estrategia == "basic":
        auth = MCPBasicAuthCredential(
            strategy="basic",
            username=peticion.usuario.strip(),
            password=SecretStr(peticion.secreto),
        )
    elif estrategia == "oauth2":
        secreto = SecretStr(peticion.secreto) if peticion.secreto.strip() else None
        auth = MCPOAuthAuthCredential(
            strategy="oauth2",
            authentication=MCPOAuthAuthentication(
                type="oauth",
                client_id=peticion.client_id.strip(),
                client_secret=secreto,
                scopes=peticion.scopes.strip() or None,
            ),
        )
    return MCPServer(
        url=peticion.url.strip(),
        transport=(peticion.transporte.strip() or "http").lower(),
        auth=auth,
        description=descripcion,
    )


def _escribir(nombre: str, servidor, config=None) -> None:
    """The `mcp_config` entry, without touching the siblings.

    The vendor's own merge primitive (`PersistedSettings.update`), fed
    the same shape `POST /api/settings/mcp/<key>` feeds it: the server
    dumped with its secrets in plaintext, deep-merged under its name.
    The store encrypts at save time with its cipher, so the entry lands
    encrypted like any other secret of the product.
    """
    datos = _dump(servidor)

    def actualizar(ajustes, contexto):
        ajustes.update(
            {"agent_settings_diff": {"mcp_config": {nombre: datos}}},
            context=contexto,
        )
        return ajustes

    _aplicar(actualizar, config)


def _borrar(nombre: str, config=None) -> bool:
    """The vendor's own unset primitive: `None` removes that one key."""
    escrito = False

    def actualizar(ajustes, contexto):
        nonlocal escrito
        existentes = getattr(ajustes.agent_settings, "mcp_config", None) or {}
        escrito = nombre in existentes
        if not escrito:
            return ajustes
        ajustes.update(
            {"agent_settings_diff": {"mcp_config": {nombre: None}}},
            context=contexto,
        )
        return ajustes

    _aplicar(actualizar, config)
    return escrito


def _dump(servidor) -> dict:
    """The server as the vendor's router dumps it: plaintext secrets,
    no unset and no default fields, so the merge does not guess."""
    return servidor.model_dump(
        mode="python",
        context={"expose_secrets": "plaintext"},
        exclude_none=True,
        exclude_defaults=True,
    )


def _aplicar(actualizar, config=None) -> None:
    """The vendor's own diff-merge, with the cipher the store already has.

    The context the router passes (`{"cipher": ...}`) is what lets the
    merge read the entries the store wrote encrypted before, so a new
    server does not force the rest of the manifest to be rewritten.
    """
    almacen = _almacen(config)
    cifrador = getattr(almacen, "cipher", None)
    contexto = {"cipher": cifrador} if cifrador is not None else None

    def envuelta(ajustes):
        return actualizar(ajustes, contexto)

    try:
        almacen.update(envuelta)
    except RuntimeError as exc:
        raise McpInvalida(
            "los ajustes del vendor no se pueden leer (¿otra clave de secretos?): "
            f"{exc}"
        ) from exc


def anadir(peticion: Peticion, estado: Path, config=None) -> Vista:
    """Write the server into the manifest the vendor reads.

    The request is validated whole before anything is written, the store
    is the one the agent-server reads, and the answer carries the name,
    the destination and the strategy —never the secret—, which is what a
    surface can show.
    """
    validar(peticion)
    _preparar_estado(estado)
    nombre = peticion.nombre.strip()
    servidor = _manifiesto(peticion)
    _escribir(nombre, servidor, config)
    return _vista(nombre, servidor)


def quitar(nombre: str, estado: Path, config=None) -> bool:
    """Remove the entry from the manifest. `False` if it was not there."""
    _validar_nombre(nombre)
    _preparar_estado(estado)
    return _borrar(nombre.strip(), config)


def listar(estado: Path, config=None) -> list[Vista]:
    """The configured servers, sorted, with no secret in any of them."""
    _preparar_estado(estado)
    almacen = _almacen(config)
    ajustes = almacen.load()
    mcp = (
        dict(
            getattr(getattr(ajustes, "agent_settings", None), "mcp_config", None) or {}
        )
        if ajustes
        else {}
    )
    return [_vista(nombre, servidor) for nombre, servidor in sorted(mcp.items())]


def _vista(nombre: str, servidor) -> Vista:
    """What a configured server looks like from outside: no secret value.

    The strategy, the header name and the username are configuration, not
    credentials, so they are the ones shown; the token, the password and
    the client secret never leave the vendor's `SecretStr`.
    """
    url = getattr(servidor, "url", None) or ""
    comando = getattr(servidor, "command", None) or ""
    args = list(getattr(servidor, "args", None) or [])
    auth = getattr(servidor, "auth", None)
    estrategia = getattr(auth, "strategy", "") or ""
    cabecera = ""
    usuario = ""
    client_id = ""
    if estrategia in ("api_key", "header"):
        cabecera = (
            getattr(auth, "header_name", "")
            or next(iter(getattr(auth, "headers", None) or {}), "")
        ).strip()
    elif estrategia == "basic":
        usuario = getattr(auth, "username", "") or ""
    elif estrategia == "oauth2":
        autenticacion = getattr(auth, "authentication", None)
        client_id = getattr(autenticacion, "client_id", "") or ""
    destino = url if url else " ".join([comando, *args]).strip()
    return Vista(
        nombre=nombre,
        destino=destino,
        comando=comando,
        args=tuple(args),
        transporte="remoto" if url else TRANSPORTE_STDIO,
        autorizacion=estrategia,
        cabecera=cabecera,
        usuario=usuario,
        client_id=client_id,
        activo=bool(getattr(servidor, "enabled", True)),
        descripcion=getattr(servidor, "description", "") or "",
    )
