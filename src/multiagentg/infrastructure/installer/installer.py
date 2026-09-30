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
from pathlib import Path
from typing import TypeAlias

from multiagentg.application.agent_install import (
    Confirmar,
    EntornoAgentes,
    InstallResult,
    desinstalar_agente,
    instalar_agente,
)
from multiagentg.domain.agents import detectar
from multiagentg.infrastructure.doctor import default_state_dir
from multiagentg.infrastructure.installer.entorno import EntornoLocal
from multiagentg.infrastructure.installer.estado import (
    ConfirmarBorrado,
    limpiar_estado,
)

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


def uninstall_agent(
    name: str,
    dry_run: bool = False,
    confirmar: Confirmar | None = None,
    entorno: EntornoAgentes | None = None,
) -> InstallResult:
    """Remove a single agent CLI with the manager that installs it.

    Same contract as `install_agent`: the exact command goes through `confirmar`
    first, and afterwards the executable must be gone from PATH.
    """
    return desinstalar_agente(
        name, entorno or EntornoLocal(), confirmar, dry_run=dry_run
    )


def uninstall(
    purge: bool = False,
    dry_run: bool = False,
    confirmar: ConfirmarBorrado | None = None,
    state_dir: Path | None = None,
) -> InstallResult:
    """Clean up MultiAgentG's local state (``MULTIAGENTG_HOME``).

    Without ``purge`` only what a restart recreates goes (lock and logs); with it,
    everything in the state directory. Nothing is deleted before `confirmar`
    has seen the list.
    """
    return limpiar_estado(
        state_dir if state_dir is not None else default_state_dir(),
        purge=purge,
        dry_run=dry_run,
        confirmar=confirmar,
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
