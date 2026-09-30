"""Installer package — replaces curl|sh with Python-native channels."""

from multiagentg.infrastructure.installer.entorno import EntornoLocal
from multiagentg.infrastructure.installer.installer import (
    InstallResult,
    detect_agents,
    install_agent,
    uninstall,
    uninstall_agent,
)

__all__ = [
    "EntornoLocal",
    "InstallResult",
    "detect_agents",
    "install_agent",
    "uninstall",
    "uninstall_agent",
]
