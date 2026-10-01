"""Agentes de código que MultiAgentG sabe detectar, instalar y quitar.

Es dato puro y la única fuente de verdad del catálogo: `mag doctor` (qué agentes
hay en el PATH), `mag install-agent` y `mag uninstall` (cómo se instalan y se
quitan) leen esta misma tabla. Antes había dos listas distintas —una en el doctor
y otra en el instalador, esta con `aider` repetido— y nada obligaba a que
coincidieran.

Cada entrada dice cuatro cosas comprobadas contra el registro del gestor:
el paquete (`paquete`), el gestor que lo instala (`gestor`), el binario que deja
en el PATH (`ejecutable`) y cómo se comprueba que responde (`verificar`). Un
agente que no se pueda describir así no entra: de los que tenía el instalador
antiguo, `hermes`, `dsh` y `grok` no tienen un paquete verificable con ese
nombre (`@dsh/cli` no existe en npm y los paquetes `dsh`, `hermes` y `grok-cli`
son otros proyectos), así que salen hasta que alguien aporte el paquete real.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

NPM = "npm"
UV = "uv"

#: Gestores con los que sabemos instalar y quitar. Cada uno tiene su receta en
#: `comando_instalar` y `comando_desinstalar`.
GESTORES = (NPM, UV)


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """Un agente de código: qué es, cómo se instala y cómo se reconoce."""

    #: Clave para `mag install-agent <nombre>`.
    nombre: str
    #: Binario que deja en el PATH (puede no coincidir con `nombre`).
    ejecutable: str
    #: Uno de `GESTORES`.
    gestor: str
    #: Nombre del paquete en el gestor.
    paquete: str
    #: Solo `uv`: versión de Python que admite el paquete (`requires-python`).
    python: str = ""
    #: Argumentos con los que el ejecutable responde sin hacer nada más.
    verificar: tuple[str, ...] = ("--version",)


AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec("claude", "claude", NPM, "@anthropic-ai/claude-code"),
    AgentSpec("codex", "codex", NPM, "@openai/codex"),
    # aider-chat declara `requires-python >=3.10,<3.13`: sin fijar intérprete,
    # `uv` usaría el 3.14 del proyecto y no resolvería.
    AgentSpec("aider", "aider", UV, "aider-chat", python="3.12"),
    AgentSpec("opencode", "opencode", NPM, "opencode-ai"),
    AgentSpec("cline", "cline", NPM, "cline"),
    AgentSpec("copilot", "copilot", NPM, "@github/copilot"),
)

#: Los nombres, en el orden del catálogo. No se escribe a mano en otro sitio.
KNOWN_AGENTS: tuple[str, ...] = tuple(agente.nombre for agente in AGENTS)


def buscar(nombre: str) -> AgentSpec | None:
    """El agente con ese nombre exacto, o `None` si no es conocido."""
    return next((agente for agente in AGENTS if agente.nombre == nombre), None)


def detectar(localizar: Callable[[str], str | None]) -> dict[str, str | None]:
    """Ruta de cada agente conocido, o `None` si no está.

    `localizar` es quien sabe buscar un ejecutable (en infraestructura, el PATH):
    el dominio no toca el sistema.
    """
    return {agente.nombre: localizar(agente.ejecutable) for agente in AGENTS}


def comando_instalar(agente: AgentSpec, gestor: str) -> tuple[str, ...]:
    """El comando exacto que instala el agente, como lista de argumentos.

    `gestor` es el ejecutable del gestor tal como se va a lanzar (nombre o ruta
    resuelta). Es una lista y no una cadena: nada de esto pasa por un shell, así
    que ningún nombre de paquete se interpreta como otra cosa.
    """
    if agente.gestor == NPM:
        return (gestor, "install", "--global", agente.paquete)
    if agente.gestor == UV:
        python = ("--python", agente.python) if agente.python else ()
        return (gestor, "tool", "install", *python, agente.paquete)
    raise ValueError(f"gestor sin receta de instalación: {agente.gestor}")


def comando_desinstalar(agente: AgentSpec, gestor: str) -> tuple[str, ...]:
    """El comando exacto que quita el agente (mismo contrato que `comando_instalar`)."""
    if agente.gestor == NPM:
        return (gestor, "uninstall", "--global", agente.paquete)
    if agente.gestor == UV:
        return (gestor, "tool", "uninstall", agente.paquete)
    raise ValueError(f"gestor sin receta de desinstalación: {agente.gestor}")


def mostrar_comando(comando: Sequence[str]) -> str:
    """El comando como se enseña al usuario: solo para mostrar.

    Lo que se ejecuta es la lista, no este texto: las comillas dobles aquí sirven
    para que un argumento con espacios se lea como uno.
    """
    return " ".join(
        f'"{arg}"' if not arg or any(c.isspace() for c in arg) else arg
        for arg in comando
    )
