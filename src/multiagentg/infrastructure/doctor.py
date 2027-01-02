"""Environment self-check for MultiAgentG.

Testable Python checks of the environment. ``doctor`` reports; it never
repairs anything unless the caller explicitly asks.
"""

import json
import os
import shutil
import socket
import sys
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from multiagentg.domain.agents import detectar
from multiagentg.domain.config import SchemaError, validar


class Status(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


#: Glyphs keep the output readable without depending on a color library.
GLYPHS = {
    Status.OK: "[ ok ]",
    Status.WARN: "[warn]",
    Status.FAIL: "[fail]",
    Status.SKIP: "[skip]",
}

#: Versión mínima del intérprete. Este es el número del doctor, pero no manda él:
#: `pyproject.toml` (`requires-python`), `.python-version`, CI y el
#: `target-version` de ruff dicen lo mismo, y `test_doctor.py` comprueba que los
#: cinco coincidan. Ya se desviaron una vez (aquí decía 3.12 mientras el
#: repositorio entero decía 3.14), y eso no lo delata nada hasta que alguien corre
#: `mag doctor` en un intérprete intermedio.
MIN_PYTHON = (3, 14)
DEFAULT_PORT = 8082


@dataclass(frozen=True, slots=True)
class Check:
    """One self-check result."""

    name: str
    status: Status
    detail: str
    hint: str = ""

    def render(self) -> str:
        line = f"{GLYPHS[self.status]} {self.name:<12} {self.detail}"
        return f"{line}\n             -> {self.hint}" if self.hint else line


def check_python(current: tuple[int, ...] | None = None) -> Check:
    """Verify the interpreter meets ``MIN_PYTHON``.

    ``current`` se puede pasar para probar la regla sin depender del intérprete que
    ejecute el test: es la única forma de que el caso "va bien" y el caso "va mal"
    se prueben en cualquier entorno.
    """
    if current is None:
        current = tuple(sys.version_info[:3])
    version = ".".join(map(str, current))
    if current >= MIN_PYTHON:
        return Check("python", Status.OK, f"Python {version}")
    return Check(
        "python",
        Status.FAIL,
        f"Python {version}, se requiere >= {'.'.join(map(str, MIN_PYTHON))}",
        "Instala un Python más reciente y recrea el entorno.",
    )


def check_port(port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> Check:
    """Verify the server port is free.

    Binds to ``host`` only. MultiAgentG never listens on ``0.0.0.0`` by default.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError as exc:
            return Check(
                "puerto",
                Status.FAIL,
                f"{host}:{port} no disponible ({exc.strerror})",
                f"Libera el puerto o usa --port. Ejemplo: mag server --port {port + 1}",
            )
    return Check("puerto", Status.OK, f"{host}:{port} libre")


def check_state_dir(base: Path | None = None) -> Check:
    """Verify the state directory exists and is writable."""
    path = base if base is not None else default_state_dir()
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return Check(
            "estado",
            Status.FAIL,
            f"no se puede escribir en {path} ({exc.strerror})",
            "Revisa permisos o define MULTIAGENTG_HOME.",
        )
    return Check("estado", Status.OK, str(path))


def check_lock(base: Path | None = None) -> Check:
    """Verify no other MultiAgentG instance holds the single-instance lock."""
    path = (base if base is not None else default_state_dir()) / "mag.lock"
    try:
        handle = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        return Check(
            "instancia",
            Status.FAIL,
            f"no se puede abrir {path.name} ({exc.strerror})",
            "Revisa permisos del directorio de estado.",
        )
    try:
        locked = _try_lock(handle)
    finally:
        os.close(handle)
    if locked:
        return Check("instancia", Status.OK, "lock disponible")
    return Check(
        "instancia",
        Status.WARN,
        "otra instancia de MultiAgentG parece estar activa",
        "Ciérrala antes de arrancar otra: `mag service stop` si es el servicio; "
        "si no, su ventana o su terminal.",
    )


def _try_lock(handle: int) -> bool:
    """Acquire an advisory lock, returning False if already held."""
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        return True

    import fcntl

    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    fcntl.flock(handle, fcntl.LOCK_UN)
    return True


def check_agents() -> Check:
    """Report which known coding agents are reachable on PATH.

    The catalog is ``multiagentg.domain.agents``: presence is optional, and the
    user installs them explicitly with ``mag install-agent``, never implicitly.
    """
    found = [name for name, path in detectar(shutil.which).items() if path]
    if found:
        return Check("agentes", Status.OK, ", ".join(sorted(found)))
    return Check(
        "agentes",
        Status.WARN,
        "ningún agente de código en PATH",
        "Instala uno con `mag install-agent <nombre>`.",
    )


def check_ollama(host: str = "127.0.0.1", port: int = 11434) -> Check:
    """Probe a local Ollama instance, if the user runs one."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        reachable = probe.connect_ex((host, port)) == 0
    if reachable:
        return Check("ollama", Status.OK, f"{host}:{port} responde")
    return Check(
        "ollama",
        Status.SKIP,
        f"no hay nada en {host}:{port}",
        "Opcional. Solo si quieres ejecución 100% local.",
    )


def _read_toml(path: Path) -> dict:
    return tomllib.loads(path.read_bytes().decode("utf-8-sig"))


def check_brains(base: Path | None = None) -> Check:
    """Verify ``brains.toml`` declares at least one usable profile.

    Missing is a warning, not a failure: a fresh install has no brain until
    the user connects one, and `doctor` must stay usable there. Invalid is a
    failure, with the file named in the hint. Profile names are reported,
    never key material.
    """
    path = (base if base is not None else default_state_dir()) / "brains.toml"
    if not path.is_file():
        return Check(
            "cerebros",
            Status.WARN,
            "sin brains.toml",
            "Conecta un cerebro con `mag brain connect` o edita brains.toml en "
            "el estado.",
        )
    # Parsed here, not through the profiles loader: that loader imports this
    # module for the state dir, and `mag capas` refuses the cycle (R5). The
    # check repeats only the loader's shape rules, with the domain's own
    # constants for profile names and kinds.
    from multiagentg.domain.brain import BRAIN_KINDS, PROFILE_NAME

    hint = "Corrige brains.toml: `mag brain list` muestra lo que se espera."
    try:
        data = _read_toml(path)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as exc:
        return Check("cerebros", Status.FAIL, str(exc), hint)
    default = data.get("default_profile", "")
    entries = data.get("profiles", [])
    if (
        not isinstance(default, str)
        or not default
        or not isinstance(entries, list)
        or not entries
    ):
        return Check(
            "cerebros",
            Status.FAIL,
            "sin default_profile o sin perfiles declarados",
            hint,
        )
    names: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            return Check("cerebros", Status.FAIL, "un perfil no es una tabla", hint)
        name = entry.get("name", "")
        if not isinstance(name, str) or PROFILE_NAME.fullmatch(name) is None:
            return Check(
                "cerebros",
                Status.FAIL,
                f"nombre de perfil no válido: {name!r}",
                hint,
            )
        if entry.get("kind", "") not in BRAIN_KINDS:
            return Check(
                "cerebros",
                Status.FAIL,
                f"kind no admitido en el perfil {name}",
                hint,
            )
        names.append(name)
    if len(set(names)) != len(names):
        return Check("cerebros", Status.FAIL, "perfil duplicado", hint)
    if default not in names:
        return Check(
            "cerebros",
            Status.FAIL,
            f"default_profile {default!r} no está en [[profiles]]",
            hint,
        )
    return Check(
        "cerebros",
        Status.OK,
        f"{len(names)} perfil(es); por defecto {default}",
    )


def check_prefs(base: Path | None = None) -> Check:
    """Verify ``prefs.toml`` fits the published schema (``domain.config``)."""
    path = (base if base is not None else default_state_dir()) / "prefs.toml"
    if not path.is_file():
        return Check(
            "prefs",
            Status.SKIP,
            "sin prefs.toml; valen los valores por defecto",
        )
    try:
        validar(_read_toml(path))
    except (SchemaError, tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as exc:
        return Check(
            "prefs",
            Status.FAIL,
            str(exc),
            "Corrige prefs.toml: la guía docs/guides/config-schema.md lista "
            "cada clave admitida.",
        )
    return Check("prefs", Status.OK, "prefs.toml válido")


def check_hooks(base: Path | None = None) -> Check:
    """Verify every mode in ``hooks.toml`` is one the gate understands."""
    path = (base if base is not None else default_state_dir()) / "hooks.toml"
    if not path.is_file():
        return Check(
            "hooks",
            Status.SKIP,
            "sin hooks.toml; todos los puntos en allow",
        )
    from multiagentg.application.hooks import HOOKS, MODOS

    try:
        data = _read_toml(path)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as exc:
        return Check(
            "hooks",
            Status.FAIL,
            str(exc),
            "Corrige hooks.toml: puntos pre_tool, post_tool, pre_message y "
            "post_message, con modo allow, ask o deny.",
        )
    for name, mode in data.items():
        if name not in HOOKS:
            return Check(
                "hooks",
                Status.FAIL,
                f"punto desconocido: {name}",
                "Corrige hooks.toml: " + ", ".join(HOOKS) + ".",
            )
        if mode not in MODOS:
            return Check(
                "hooks",
                Status.FAIL,
                f"{name} tiene un modo no admitido",
                "Modos admitidos: " + ", ".join(MODOS) + ".",
            )
    detail = ", ".join(f"{name}={data[name]}" for name in sorted(data)) or "vacío"
    return Check("hooks", Status.OK, detail)


def _mcp_names(node: object) -> list[str]:
    if isinstance(node, dict):
        found = node.get("mcp_config")
        if isinstance(found, dict):
            return sorted(str(name) for name in found)
        for value in node.values():
            names = _mcp_names(value)
            if names:
                return names
    elif isinstance(node, list):
        for value in node:
            names = _mcp_names(value)
            if names:
                return names
    return []


def check_mcp(base: Path | None = None) -> Check:
    """Name the MCP servers the settings store carries, without any secret.

    Only the keys of ``mcp_config`` are read: the values hold credentials
    (encrypted), and the doctor never prints them.
    """
    path = (
        (base if base is not None else default_state_dir()) / "agente" / "settings.json"
    )
    if not path.is_file():
        return Check("mcp", Status.SKIP, "sin servidores MCP configurados")
    try:
        names = _mcp_names(json.loads(path.read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return Check(
            "mcp",
            Status.WARN,
            f"settings.json no se pudo leer ({exc})",
            "Revisa el almacén del agente en el directorio de estado.",
        )
    if not names:
        return Check("mcp", Status.SKIP, "sin servidores MCP configurados")
    return Check("mcp", Status.OK, ", ".join(names))


def check_skills(cwd: Path | None = None, home: Path | None = None) -> Check:
    """Count the skills on disk: the user's, and the project's if it has any."""
    project = cwd if cwd is not None else Path.cwd()
    roots = (
        (home if home is not None else Path.home()) / ".agents" / "skills",
        project / ".agents" / "skills",
    )
    total = 0
    for root in roots:
        if root.is_dir():
            total += sum(
                1
                for entry in root.iterdir()
                if entry.is_dir() and (entry / "SKILL.md").is_file()
            )
    if total:
        return Check("skills", Status.OK, f"{total} skill(s) en disco")
    return Check(
        "skills",
        Status.SKIP,
        "sin skills en ~/.agents/skills ni en el proyecto",
        "Opcional. Una skill es una carpeta con su SKILL.md.",
    )


def default_state_dir() -> Path:
    """Resolve the state directory, honouring ``MULTIAGENTG_HOME``."""
    override = os.environ.get("MULTIAGENTG_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".multiagentg"


def run_all(
    *,
    port: int = DEFAULT_PORT,
    host: str = "127.0.0.1",
    state_dir: Path | None = None,
    cwd: Path | None = None,
) -> tuple[Check, ...]:
    """Run every self-check and return the results in display order."""
    return (
        check_python(),
        check_port(port, host),
        check_state_dir(state_dir),
        check_lock(state_dir),
        check_agents(),
        check_ollama(),
        check_brains(state_dir),
        check_prefs(state_dir),
        check_hooks(state_dir),
        check_mcp(state_dir),
        check_skills(cwd),
    )


def exit_code(checks: tuple[Check, ...]) -> int:
    """Map check results onto a process exit code.

    Warnings do not fail the run: a missing coding agent is a normal state for a
    fresh install, and `doctor` must stay usable in CI.
    """
    return 1 if any(c.status is Status.FAIL for c in checks) else 0
