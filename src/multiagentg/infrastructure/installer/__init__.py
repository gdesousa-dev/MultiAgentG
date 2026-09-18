"""Installer package — replaces curl|sh with Python-native channels."""

from multiagentg.infrastructure.installer.installer import (
    InstallResult,
    detect_agents,
    install_agent,
    uninstall,
)

__all__ = ["InstallResult", "detect_agents", "install_agent", "uninstall"]
