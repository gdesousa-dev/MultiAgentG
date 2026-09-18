"""Installer — Python-native, no bash/PowerShell.

Principles from PLAN-instalador-y-failover.md §A:
- Single codebase (Python)
- No third-party CLIs installed by default — detect and offer
- Signed and verifiable (SHA256SUMS + cosign)
- Reversible, no auto-run post-install
"""

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

JsonObject: TypeAlias = dict[str, object]

KNOWN_AGENTS = (
    "claude",
    "codex",
    "aider",
    "opencode",
    "cline",
    "hermes",
    "dsh",
    "grok",
    "copilot",
    "aider",
)


@dataclass
class InstallResult:
    success: bool
    message: str
    hint: str = ""


def detect_agents() -> dict[str, str | None]:
    """Detect which coding agents are on PATH."""
    result = {}
    for name in KNOWN_AGENTS:
        path = shutil.which(name)
        result[name] = path
    return result


def install_agent(name: str, dry_run: bool = False) -> InstallResult:
    """Install a single agent CLI on demand — never implicitly.

    In real implementation, would invoke pipx/winget/brew.
    For slice 5, returns instructions.
    """
    if name not in KNOWN_AGENTS:
        return InstallResult(
            success=False,
            message=f"Agente desconocido: {name}",
            hint=f"Agentes conocidos: {', '.join(KNOWN_AGENTS)}",
        )

    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] Instalaría {name}",
            hint=f"Ejecuta sin --dry-run para instalar",
        )

    # Real install would be here — for now, give instructions
    instructions = {
        "claude": "npm install -g @anthropic-ai/claude-code",
        "codex": "npm install -g @openai/codex",
        "aider": "pipx install aider-chat",
        "opencode": "npm install -g opencode-ai",
        "cline": "Instala desde VS Code marketplace",
        "hermes": "cargo install hermes",
        "dsh": "npm install -g @dsh/cli (requiere Node >=22.6)",
        "grok": "pipx install grok-cli",
        "copilot": "npm install -g @github/copilot",
    }

    return InstallResult(
        success=False,
        message=f"Instalación manual requerida para {name}",
        hint=instructions.get(name, f"Busca instalación de {name}"),
    )


def uninstall(purge: bool = False, dry_run: bool = False) -> InstallResult:
    """Uninstall MultiAgentG — cleans up config, sessions, locks."""
    from multiagentg.infrastructure.doctor import default_state_dir

    state_dir = default_state_dir()

    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] Borraría {state_dir}",
            hint="Usa --purge para borrar también sesiones",
        )

    # In real impl, would remove state_dir, kill processes, etc.
    # For slice 5, just report what would be deleted
    files = list(state_dir.glob("*")) if state_dir.exists() else []
    return InstallResult(
        success=True,
        message=f"Estado en {state_dir} ({len(files)} ficheros)",
        hint="Borrado manual requerido en este slice — slice 5 completo lo hará automático",
    )


def verify_installation() -> dict[str, object]:
    """Verify installation — used by mag doctor and CI."""
    from multiagentg.infrastructure.doctor import run_all, exit_code

    checks = run_all()
    return {
        "checks": [c.render() for c in checks],
        "exit_code": exit_code(checks),
        "python_version": sys.version,
        "platform": sys.platform,
    }
