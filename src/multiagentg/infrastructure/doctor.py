"""Environment self-check for MultiAgentG.

Replaces the ~70 ``verify_*`` shell functions in legacy's installer
with testable Python. ``doctor`` reports; it never repairs anything unless the
caller explicitly asks.
"""

import os
import shutil
import socket
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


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

#: Coding agents MultiAgentG can drive. Presence is optional: the user installs
#: them explicitly with ``mag install-agent``, never implicitly.
KNOWN_AGENTS = ("claude", "codex", "aider", "opencode", "cline")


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

    Binds to ``host`` only. MultiAgentG never listens on ``0.0.0.0`` by default:
    legacy does, with authentication off, and that is a defect.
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
        "Ciérrala con `mag stop` antes de arrancar el servidor.",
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
    """Report which known coding agents are reachable on PATH."""
    found = [name for name in KNOWN_AGENTS if shutil.which(name)]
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


def default_state_dir() -> Path:
    """Resolve the state directory, honouring ``MULTIAGENTG_HOME``.

    ``MAG_DIR_SUFFIX`` (" Beta", " Dev", "") separa canales lado a lado.
    """
    override = os.environ.get("MULTIAGENTG_HOME")
    if override:
        return Path(override).expanduser()
    sufijo = os.environ.get("MAG_DIR_SUFFIX", "")
    if sufijo and not all(c.isalnum() or c in " -_" for c in sufijo):
        sufijo = ""
    cola = "-" + sufijo.strip().lower() if sufijo.strip() else ""
    return Path.home() / (".multiagentg" + cola)


def run_all(
    *,
    port: int = DEFAULT_PORT,
    host: str = "127.0.0.1",
    state_dir: Path | None = None,
) -> tuple[Check, ...]:
    """Run every self-check and return the results in display order."""
    return (
        check_python(),
        check_port(port, host),
        check_state_dir(state_dir),
        check_lock(state_dir),
        check_agents(),
        check_ollama(),
    )


def exit_code(checks: tuple[Check, ...]) -> int:
    """Map check results onto a process exit code.

    Warnings do not fail the run: a missing coding agent is a normal state for a
    fresh install, and `doctor` must stay usable in CI.
    """
    return 1 if any(c.status is Status.FAIL for c in checks) else 0
