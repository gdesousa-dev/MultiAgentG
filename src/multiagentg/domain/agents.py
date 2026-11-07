"""Agentes de código que MultiAgentG sabe detectar, instalar y quitar.

Es dato puro y la única fuente de verdad del catálogo: `mag doctor` (qué agentes
hay en el PATH), `mag install-agent` y `mag uninstall` (cómo se instalan y se
quitan) leen esta misma tabla. Antes había dos listas distintas —una en el doctor
y otra en el instalador, esta con `aider` repetido— y nada obligaba a que
coincidieran.

Cada entrada dice cinco cosas comprobadas contra el registro del gestor: el
paquete (`paquete`), el gestor que lo instala (`gestor`), el binario que deja
en el PATH (`ejecutable`), cómo se comprueba que responde (`verificar`), y la
versión y el hash exactos que se instalan (`version`, `hash`). Un agente que no
se pueda describir así no entra: de los que tenía el instalador antiguo,
`hermes`, `dsh` y `grok` no tienen un paquete verificable con ese nombre
(`@dsh/cli` no existe en npm y los paquetes `dsh`, `hermes` y `grok-cli` son
otros proyectos), así que salen hasta que alguien aporte el paquete real.
"""

import json
import re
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
    #: Versión exacta que se instala (P-063). Sin valor por defecto: un agente nuevo
    #: no entra sin que alguien decida su versión. Subirla es un cambio de código,
    #: con su commit; `mag install-agent` nunca instala «la última».
    version: str
    #: Hash exacto del artefacto que se instala (P-063), el que publica el registro
    #: del gestor: npm, el `dist.integrity` del tarball (SRI `sha512-…`); PyPI, el
    #: sha256 en hexadecimal del archivo. También sin valor por defecto, y por el
    #: mismo motivo. `mag install-agent` lo compara con lo que el registro publica
    #: hoy y rechaza la instalación si no coincide (ADR-0073).
    hash: str
    #: Solo `uv`: versión de Python que admite el paquete (`requires-python`).
    python: str = ""
    #: Argumentos con los que el ejecutable responde sin hacer nada más.
    verificar: tuple[str, ...] = ("--version",)


# Versiones y hashes: las últimas publicadas en el registro el 2026-10-05 (las
# versiones) y el 2026-11-06 (los hashes), comprobadas con
# `npm view <paquete>@<versión> dist.integrity` para las de npm y con el JSON de
# PyPI de `aider-chat` 0.86.2 (`urls[].digests.sha256` de la rueda universal
# `aider_chat-0.86.2-py3-none-any.whl`). Para subir una: comprobar la versión
# nueva en el registro, instalarla con `mag install-agent <nombre>` en un prefijo
# temporal y cambiar versión y hash aquí.
AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec(
        "claude",
        "claude",
        NPM,
        "@anthropic-ai/claude-code",
        "2.1.289",
        "sha512-RQWjAlalf9aomgI3JaXDCdFPvmNVnRdjwMtYk5L+Lw1NWxCxbhY5T9F+w1xukqvJh/I2rR2+3hICZxhk0al1nA==",
    ),
    AgentSpec(
        "codex",
        "codex",
        NPM,
        "@openai/codex",
        "0.160.0",
        "sha512-kEtVGzjRAYAMOwJxN39bGcna7LT3IDQgq64NNJ/dDTfu4OzZaocJcyNb5/gGJ/IVF/Vj7oK7E2m3nmTan7lpjg==",
    ),
    # aider-chat declara `requires-python >=3.10,<3.13`: sin fijar intérprete,
    # `uv` usaría el 3.14 del proyecto y no resolvería.
    AgentSpec(
        "aider",
        "aider",
        UV,
        "aider-chat",
        "0.86.2",
        "64f6a0c66c9f4633ad9f479bca3e64ebcba02b9da03c6b604b74a44736b2416e",
        python="3.12",
    ),
    AgentSpec(
        "opencode",
        "opencode",
        NPM,
        "opencode-ai",
        "1.18.34",
        "sha512-9WUS2T0t4HHDVzXvuwTHF0nvhXvZ9mQ0r+ozCvKdJu0LVoQpOzqAW4qWTC3ygNc5Oedcc7j+Oct24JYlQYnySA==",
    ),
    AgentSpec(
        "cline",
        "cline",
        NPM,
        "cline",
        "3.0.68",
        "sha512-DC5DsWqufWXYqCvGbC39KsqKQPqqybsZ6kqtFwca8kSqDSqVQ0GDDEXjp2S92qAQHio1lEyAmaGNopSxmPc6tg==",
    ),
    AgentSpec(
        "copilot",
        "copilot",
        NPM,
        "@github/copilot",
        "1.0.91",
        "sha512-eWFqf382RGhBb35jnvvZs0BWT6mnOOeS8adF/GunKZHguQCYQh3bOOmf6Ed6/lxeKkFqwloi+wIu8yxESBZYsQ==",
    ),
)

#: Agentes que se han pedido y NO se ofrecen, con el motivo (P-062, decisión del
#: agente: no se ofrece nada sin un paquete verificable). Para ofrecer uno, basta
#: añadirlo a `AGENTS` con su gestor, paquete, ejecutable, versión y hash reales y
#: quitarlo de aquí; mientras tanto `mag install-agent` dice por qué en vez de
#: «desconocido».
NO_OFRECIDOS: dict[str, str] = {
    "hermes": "no hay un paquete verificable con ese nombre (los de npm y cargo son otros proyectos)",
    "dsh": "`@dsh/cli` no existe en npm y el paquete `dsh` es otro proyecto",
    "grok": "el paquete npm `grok-cli` es otro proyecto",
}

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


def especificacion(agente: AgentSpec) -> str:
    """El paquete con su versión exacta, en la sintaxis de su gestor.

    npm lo escribe `paquete@versión` y uv (pip) `paquete==versión`.
    """
    if agente.gestor == NPM:
        return f"{agente.paquete}@{agente.version}"
    if agente.gestor == UV:
        return f"{agente.paquete}=={agente.version}"
    raise ValueError(f"gestor sin receta de instalación: {agente.gestor}")


def comando_instalar(agente: AgentSpec, gestor: str) -> tuple[str, ...]:
    """El comando exacto que instala el agente, como lista de argumentos.

    `gestor` es el ejecutable del gestor tal como se va a lanzar (nombre o ruta
    resuelta). Es una lista y no una cadena: nada de esto pasa por un shell, así
    que ningún nombre de paquete se interpreta como otra cosa. Siempre con la
    versión fijada en el catálogo (P-063): `package@version` en npm y
    `package==version` en uv, nunca «la última».
    """
    if agente.gestor == NPM:
        return (gestor, "install", "--global", especificacion(agente))
    if agente.gestor == UV:
        python = ("--python", agente.python) if agente.python else ()
        return (gestor, "tool", "install", *python, especificacion(agente))
    raise ValueError(f"gestor sin receta de instalación: {agente.gestor}")


def comando_integridad(agente: AgentSpec, gestor: str) -> tuple[str, ...] | None:
    """La consulta que pregunta al registro el hash de la versión fijada, o `None`.

    npm la contesta: `npm view <paquete>@<versión> dist.integridad` imprime el
    `integrity` del tarball, el mismo valor con el que `npm install` lo comprueba
    al descargarlo, y lo hace contra el registro que el usuario tenga configurado
    (`.npmrc`). uv no la contesta: `uv tool install` no tiene `--hash` ni ninguna
    suborden que enseñe el hash de una versión (comprobado en
    `uv tool install --help`, uv 0.12.15), así que en su caso el digest se lee de
    PyPI antes de instalar.
    """
    if agente.gestor == NPM:
        return (gestor, "view", especificacion(agente), "dist.integrad")
    return None


#: Lo que `npm view … dist.integridad` imprime: `sha512-` seguido de base64.
_SRI = re.compile(r"sha(?:256|384|512)-[A-Za-z0-9+/]+=*")
#: El sha256 que PyPI publica por archivo, en hexadecimal minúscula.
_SHA256 = re.compile(r"[0-9a-f]{64}")


def hash_publicado(agente: AgentSpec, texto: str) -> str | None:
    """El hash que el registro publica hoy, leído de `texto`, o `None` si no hay.

    Para npm es el SRI de la salida de la consulta. Para PyPI es el sha256 del
    archivo que `uv tool install` tomaría de esa versión (la rueda universal
    `*-none-any*.whl` si está publicada; si no, el sdist), elegido por regla y no
    por plataforma porque el catálogo tiene que valer en todas.
    """
    if agente.gestor == NPM:
        encontrado = _SRI.search(texto)
        return encontrado.group(0) if encontrado else None
    return _digest_de_pypi(texto)


def _digest_de_pypi(texto: str) -> str | None:
    """El sha256 del archivo elegido en el JSON que PyPI publica de una versión."""
    try:
        archivos = json.loads(texto).get("urls", [])
    except json.JSONDecodeError, AttributeError:
        return None
    nombres: list[str] = [str(archivo.get("filename", "")) for archivo in archivos]
    universal = next(
        (n for n in nombres if n.endswith(".whl") and "-none-any" in n),
        None,
    )
    sdist = next((n for n in nombres if n.endswith((".tar.gz", ".zip"))), None)
    elegido = universal or sdist
    if elegido is None:
        return None
    for archivo in archivos:
        if str(archivo.get("filename", "")) != elegido:
            continue
        digerido = str(archivo.get("digests", {}).get("sha256", ""))
        return digerido or None
    return None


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
