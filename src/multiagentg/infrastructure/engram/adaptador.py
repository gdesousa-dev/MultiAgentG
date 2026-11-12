"""The product's only door to Engram memory (P-121).

Capa: infrastructure. One adapter, and behind it the configuration that says
where Engram is (`config`): the product saves and recalls decisions through
Engram's own MCP tools (`mem_save`, `mem_search`), opened with the same client
stack the vendored agent-server uses for any other MCP server. Nothing here
keeps a memory of its own —no second store, no cache that outlives the call—
 because Engram is the memory and it lives outside the product.

Two rules are enforced on the way through this door:

- **A memory never carries a credential.** Before a save, the title and the
  content are read by `domain.secretos`: a token, a key, a URL with userinfo or
  a path that holds credentials refuses the write. Nothing is redacted and
  stored: the write does not happen, and the caller is told why. The same rule
  guards the agent's own MCP write in the execution gate
  (`agent_server/gate_ejecucion`).
- **Engram is a capability, not a dependency.** Not configured, switched off,
  a command that does not start, a server that does not answer: every case
  answers with `estado="unavailable"` and the reason, and nothing raises. The
  product works the same without memory and says so.

The documented failure of Engram writes —an unregistered session after a
restart, «session registration was not acknowledged» (`docs/guides/
engram-recovery.md`)— is recovered once with `mem_session_start` and a retry,
instead of being reported as an outage the first time.

The vendor is imported lazily, inside the call: this module loads and is tested
without it.
"""

import datetime
import logging
import os
from dataclasses import dataclass

from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure.engram.config import (
    SERVIDOR,
    ConfigEngram,
    warm_up_sdk,
)

log = logging.getLogger(__name__)

#: The memory was written to Engram.
GUARDADA = "saved"
#: Engram answered with what it remembers.
RECORDADA = "recalled"
#: The write was refused: it carried a credential.
RECHAZADA = "refused"
#: Engram is not reachable (not configured, off, or it did not answer).
NO_DISPONIBLE = "unavailable"

#: The tool that writes a memory.
GUARDAR = "mem_save"
#: The tool that asks memory.
RECORDAR = "mem_search"
#: The tool that registers the session Engram expects on every write.
ABRIR_SESION = "mem_session_start"

#: What Engram answers when the runtime it expected disappeared: the store is
#: fine and the reads work, the session is missing (symptom 1 of the guide).
_SIN_SESION = "session registration"


@dataclass(frozen=True)
class ResultadoMemoria:
    """What a memory operation answered. It never raises to say no."""

    estado: str
    mensaje: str = ""
    recuerdos: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """True if the operation happened (a save or an answer from memory)."""
        return self.estado in (GUARDADA, RECORDADA)


def _bloques(resultado) -> list[str]:
    """The text blocks of an MCP result, read by attribute (no vendor import)."""
    contenido = getattr(resultado, "content", None) or []
    return [str(getattr(bloque, "text", "")) for bloque in contenido]


class MemoriaEngram:
    """Save and recall through Engram, with the configuration behind it."""

    def __init__(self, config: ConfigEngram | None = None) -> None:
        self._config = config if config is not None else ConfigEngram.desde_entorno()

    @property
    def disponible(self) -> bool:
        """True if there is an Engram configured and switched on to talk to."""
        return self._config.configurada

    @property
    def motivo(self) -> str:
        """Why memory is not available ('' if it is), said in plain words."""
        if self._config.configurada:
            return ""
        if not self._config.interruptor:
            return "Engram is switched off (MAG_ENGRAM)"
        return "Engram is not configured (MAG_ENGRAM_COMANDO or MAG_ENGRAM_URL)"

    def guardar(
        self,
        titulo: str,
        contenido: str,
        proyecto: str | None = None,
        tipo: str = "decision",
    ) -> ResultadoMemoria:
        """Save a decision. It answers; it does not raise."""
        if not self.disponible:
            return ResultadoMemoria(NO_DISPONIBLE, self.motivo)
        vistos = hallazgos(f"{titulo}\n{contenido}")
        if vistos:
            return ResultadoMemoria(
                RECHAZADA,
                "a memory never carries "
                + " or ".join(vistos)
                + ": write the decision without the credential",
            )
        proyecto = proyecto or self._config.proyecto
        argumentos: dict[str, str] = {
            "title": titulo,
            "content": contenido,
            "type": tipo,
        }
        if proyecto:
            argumentos["project"] = proyecto
        texto, fallo = self._llamar(GUARDAR, argumentos)
        if fallo and _SIN_SESION in fallo:
            self._abrir_sesion(proyecto)
            texto, fallo = self._llamar(GUARDAR, argumentos)
        if fallo:
            return ResultadoMemoria(NO_DISPONIBLE, fallo)
        return ResultadoMemoria(GUARDADA, texto)

    def recordar(self, consulta: str, limite: int = 5) -> ResultadoMemoria:
        """Ask memory what it has. It answers; it does not raise."""
        if not self.disponible:
            return ResultadoMemoria(NO_DISPONIBLE, self.motivo)
        texto, fallo = self._llamar(RECORDAR, {"query": consulta, "limit": limite})
        if fallo:
            return ResultadoMemoria(NO_DISPONIBLE, fallo)
        return ResultadoMemoria(RECORDADA, texto, recuerdos=(texto,) if texto else ())

    def _abrir_sesion(self, proyecto: str | None) -> None:
        """`mem_session_start`: the one call the recovery guide prescribes."""
        identidad = (
            "mag-" + (proyecto or "mag") + "-" + datetime.date.today().isoformat()
        )
        directorio = self._config.directorio or os.getcwd()
        self._llamar(ABRIR_SESION, {"id": identidad, "directory": directorio})

    def _llamar(self, herramienta: str, argumentos: dict) -> tuple[str, str]:
        """`(text, '')` or `('', why)`: a failure is said, never raised.

        One connection per operation: the agent keeps a client for its whole
        conversation, the product's own calls are occasional, and a client held
        open would be a process that outlives its reason to exist.
        """
        try:
            warm_up_sdk()
            from openhands.sdk.mcp.utils import create_mcp_tools

            with create_mcp_tools(
                {SERVIDOR: self._config.servidor_mcp()},
                timeout=self._config.espera_s,
            ) as cliente:
                resultado = cliente.call_async_from_sync(
                    cliente.call_tool_mcp,
                    name=herramienta,
                    arguments=argumentos,
                    timeout=self._config.espera_s,
                )
        except Exception as exc:
            log.warning("Engram did not answer %s: %s", herramienta, type(exc).__name__)
            return "", f"{type(exc).__name__}: {exc}"
        texto = "".join(_bloques(resultado))
        if getattr(resultado, "isError", False):
            # The server answered and said no: that is a reason, not an answer.
            return "", texto or f"the server refused {herramienta}"
        return texto, ""
