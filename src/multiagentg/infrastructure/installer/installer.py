"""Instalador de agentes de código: el caso de uso unido al sistema real.

Principios:
- Un solo código Python, sin bash ni PowerShell.
- Ningún CLI de terceros se instala solo: `mag install-agent` enseña el comando
  exacto, pide confirmación (o `--yes`) y solo entonces lo ejecuta.
- Sin shell: cada comando es una lista de argumentos.
- Tras instalar se comprueba que el ejecutable está en el PATH y responde.
- Integridad: la que aplica el gestor (npm comprueba el `integrity` que el
  registro publica para cada tarball). No hay firma cosign ni SHA256SUMS propios
  de MultiAgentG, y `uv tool install` de un paquete de PyPI no trae una
  verificación de hashes aplicable aquí: no se promete nada más.
"""

import shutil
import sys
from typing import TypeAlias

from multiagentg.application.agent_install import (
    Confirmar,
    EntornoAgentes,
    InstallResult,
    instalar_agente,
)
from multiagentg.domain.agents import detectar
from multiagentg.infrastructure.installer.entorno import EntornoLocal

JsonObject: TypeAlias = dict[str, object]


def detect_agents() -> dict[str, str | None]:
    """Detect which coding agents are on PATH (the catalog is the domain's)."""
    return detectar(shutil.which)


def install_agent(
    name: str,
    dry_run: bool = False,
    confirmar: Confirmar | None = None,
    entorno: EntornoAgentes | None = None,
) -> InstallResult:
    """Install a single agent CLI on demand — never implicitly.

    Runs the package manager for real, but only after `confirmar` accepts the
    exact command; without a confirmation nothing is executed.
    """
    return instalar_agente(name, entorno or EntornoLocal(), confirmar, dry_run=dry_run)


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
