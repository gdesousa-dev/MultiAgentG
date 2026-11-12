"""Where Engram is, and how the product says it (P-121).

Capa: infrastructure. Engram is the persistent memory that survives sessions;
it is not part of this product, it has its own server and its own store. The
product talks to it through the SAME MCP stack the agent already uses for every
other external server (`openhands.sdk.mcp`: the `MCPServer` model and the
client the vendored agent-server opens), so there is no second way to speak MCP
here and no parallel abstraction.

Where Engram is comes from the environment with the `MAG_ENGRAM_*` prefix, the
same door the product already uses for its other external services
(`MAG_AUTOMATIZACIONES_*`, `MAG_UI_DIR`, `MAG_ACP_ESPACIOS`): nothing is
hardcoded. With nothing configured the product works exactly the same and says
that memory is off —Engram is a capability, not a dependency.

A destination is either a stdio command (a local server the product launches)
or a remote URL, never both. An optional token travels only to a remote server
and never in clear text to a public host: the protection the brains already
have (`brain_health.destinos`) is reused here instead of written again.

The vendor is imported lazily: this module loads and is tested without it.
"""

import json
import os
import shlex
from collections.abc import Mapping

from multiagentg.infrastructure.brain_health import destinos

#: The prefix of every variable of this configuration.
PREFIJO = "MAG_ENGRAM_"
#: `MAG_ENGRAM=0` switches Engram off (nothing is configured, nothing is seeded).
INTERRUPTOR = "MAG_ENGRAM"
#: The name the memory server has in the MCP configuration and in the gate.
SERVIDOR = "engram"
#: Default ceiling for one memory operation, in seconds.
ESPERA_DEFECTO_S = 30.0

_NO = frozenset({"0", "false", "no", "off"})


class ConfigEngramInvalida(ValueError):
    """An Engram setting that cannot be what it says it is."""


def activado(entorno: Mapping[str, str] | None = None) -> bool:
    """False only if `MAG_ENGRAM` says so (0, false, no, off)."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(INTERRUPTOR, "1").strip().lower() not in _NO


def _texto(entorno: Mapping[str, str], nombre: str) -> str:
    return (entorno.get(PREFIJO + nombre) or "").strip()


def _argumentos(crudo: str) -> tuple[str, ...]:
    """The arguments of the stdio server: a JSON list, or words split by spaces.

    JSON is the exact form (a path with spaces survives); bare words are the
    convenient one. Anything else is a configuration error, not a guess: an
    argument split the wrong way launches a server that was not configured.
    """
    texto = crudo.strip()
    if not texto:
        return ()
    if texto.startswith("["):
        try:
            valor = json.loads(texto)
        except ValueError as exc:
            raise ConfigEngramInvalida(
                f"{PREFIJO}ARGUMENTOS is not a JSON list: {exc}"
            ) from exc
        if not isinstance(valor, list) or not all(
            isinstance(elemento, str) for elemento in valor
        ):
            raise ConfigEngramInvalida(
                f"{PREFIJO}ARGUMENTOS must be a JSON list of strings"
            )
        return tuple(valor)
    return tuple(shlex.split(texto, posix=True))


class ConfigEngram:
    """Where the memory is and how long to wait for it.

    `token` never appears in `repr` and never in the memory: it authenticates
    against the server, it is not content.
    """

    def __init__(
        self,
        *,
        comando: str | None = None,
        argumentos: tuple[str, ...] = (),
        url: str | None = None,
        transporte: str | None = None,
        token: str = "",
        espera_s: float = ESPERA_DEFECTO_S,
        proyecto: str | None = None,
        directorio: str | None = None,
        interruptor: bool = True,
    ) -> None:
        self.comando = comando or None
        self.argumentos = tuple(argumentos)
        self.url = url or None
        self.transporte = transporte or None
        self.token = token
        self.espera_s = espera_s
        self.proyecto = proyecto or None
        self.directorio = directorio or None
        self.interruptor = interruptor

        if self.comando and self.url:
            raise ConfigEngramInvalida(
                "Engram is either a stdio command or a remote URL, not both: "
                f"{self.comando!r} and {self.url!r}"
            )
        if self.transporte and not self.url:
            raise ConfigEngramInvalida(
                f"the transport {self.transporte!r} names a remote server: "
                "it needs MAG_ENGRAM_URL"
            )
        if not 5.0 <= self.espera_s <= 300.0:
            raise ConfigEngramInvalida(
                f"the wait for Engram is out of range: {self.espera_s!r} "
                "(between 5 and 300 seconds)"
            )
        if (
            self.token
            and self.url
            and destinos.clave_iria_en_claro(self.url, destinos.direcciones(self.url))
        ):
            raise ConfigEngramInvalida(
                f"the Engram token would travel in clear text to {self.url}: "
                "use https, or a server on this machine or your own network"
            )

    def __repr__(self) -> str:
        return (
            f"ConfigEngram(comando={self.comando!r}, "
            f"argumentos={self.argumentos!r}, url={self.url!r}, "
            f"transporte={self.transporte!r}, token=<oculto>, "
            f"espera_s={self.espera_s!r}, proyecto={self.proyecto!r})"
        )

    @property
    def configurada(self) -> bool:
        """True if there is somewhere to go: a command or a URL."""
        return self.interruptor and (self.comando is not None or self.url is not None)

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str] | None = None) -> "ConfigEngram":
        """Engram's place from `MAG_ENGRAM_*`, with prudent defaults.

        Nothing configured is not an error: it is the normal case, and the
        product runs without memory. A setting that contradicts another one is.
        """
        entorno = os.environ if entorno is None else entorno
        return cls(
            comando=_texto(entorno, "COMANDO") or None,
            argumentos=_argumentos(_texto(entorno, "ARGUMENTOS")),
            url=_texto(entorno, "URL") or None,
            transporte=_texto(entorno, "TRANSPORTE") or None,
            token=_texto(entorno, "TOKEN"),
            espera_s=_espera(entorno),
            proyecto=_texto(entorno, "PROYECTO") or None,
            directorio=_texto(entorno, "DIRECTORIO") or None,
            interruptor=activado(entorno),
        )

    def servidor_mcp(self):
        """The `MCPServer` this configuration describes, or None if there is none.

        The SDK's own model, built here and nowhere else: whoever needs the
        server for the MCP client asks this method, so the mapping from our
        configuration to the vendor's exists in exactly one place.
        """
        if not self.configurada:
            return None
        warm_up_sdk()
        from openhands.sdk.mcp.config import MCPServer
        from pydantic import SecretStr

        if self.comando is not None:
            return MCPServer(
                command=self.comando,
                args=list(self.argumentos),
                transport="stdio",
            )
        cabeceras = (
            {"Authorization": SecretStr(f"Bearer {self.token}")} if self.token else None
        )
        return MCPServer(
            url=self.url,
            transport=self.transporte or "http",
            headers=cabeceras,
        )


def _espera(entorno: Mapping[str, str]) -> float:
    crudo = _texto(entorno, "ESPERA_S")
    if not crudo:
        return ESPERA_DEFECTO_S
    try:
        return float(crudo)
    except ValueError as exc:
        raise ConfigEngramInvalida(
            f"{PREFIJO}ESPERA_S={crudo!r} is not a number of seconds"
        ) from exc


def warm_up_sdk() -> None:
    """Import the vendored SDK in the order it requires, before anything else.

    Measured against the vendored tree (2026-11-12): importing
    `openhands.sdk.mcp.utils` or `openhands.agent_server.persistence` cold
    walks into a cycle of the vendored packages (`FinishAction`
    half-initialised), and `openhands.sdk.agent` does not —it is the SDK's own
    entry order. Every vendor import of this package happens after this call,
    and only this function knows the order.
    """
    from openhands.sdk.agent import Agent  # noqa: F401
