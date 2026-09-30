"""Installer — Python-native, no bash/PowerShell.

Design principles:
- Single codebase (Python)
- No third-party CLIs installed by default — detect and offer
- Signed and verifiable (SHA256SUMS + cosign)
- Reversible, no auto-run post-install
"""

import shutil
import sys
from dataclasses import dataclass
from typing import TypeAlias

from multiagentg.domain.agents import (
    KNOWN_AGENTS,
    buscar,
    comando_instalar,
    detectar,
)

JsonObject: TypeAlias = dict[str, object]


@dataclass
class InstallResult:
    success: bool
    message: str
    hint: str = ""


def detect_agents() -> dict[str, str | None]:
    """Detect which coding agents are on PATH (the catalog is the domain's)."""
    return detectar(shutil.which)


def install_agent(name: str, dry_run: bool = False) -> InstallResult:
    """Install a single agent CLI on demand — never implicitly.

    In real implementation, would invoke pipx/winget/brew.
    For slice 5, returns instructions.
    """
    agente = buscar(name)
    if agente is None:
        return InstallResult(
            success=False,
            message=f"Agente desconocido: {name}",
            hint=f"Agentes conocidos: {', '.join(KNOWN_AGENTS)}",
        )

    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] Instalaría {name}",
            hint="Ejecuta sin --dry-run para instalar",
        )

    # Real install would be here — for now, give instructions
    return InstallResult(
        success=False,
        message=f"Instalación manual requerida para {name}",
        hint=" ".join(comando_instalar(agente, agente.gestor)),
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
    from multiagentg.infrastructure.doctor import exit_code, run_all

    checks = run_all()
    return {
        "checks": [c.render() for c in checks],
        "exit_code": exit_code(checks),
        "python_version": sys.version,
        "platform": sys.platform,
    }
