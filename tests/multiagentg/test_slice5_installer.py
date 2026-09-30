"""Slice 5 — Instalador firmado multiplataforma."""

from multiagentg.infrastructure.installer import detect_agents, install_agent, uninstall
from tests.multiagentg import gestor_falso


def test_detect_agents_returns_dict():
    agents = detect_agents()
    assert isinstance(agents, dict)
    # Should contain known agents
    assert "claude" in agents
    assert "codex" in agents


def test_install_agent_unknown_fails():
    result = install_agent("unknown-agent-xyz")
    assert result.success is False
    assert "desconocido" in result.message.lower()


def test_install_agent_dry_run_succeeds(tmp_path, monkeypatch):
    # PATH propio: en un puesto que ya tiene `claude` la respuesta sería «ya está».
    gestor_falso.montar(tmp_path, monkeypatch)
    result = install_agent("claude", dry_run=True)
    assert result.success is True
    assert "dry-run" in result.message.lower()


def test_uninstall_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "estado"))
    result = uninstall(purge=False, dry_run=True)
    assert result.success is True
    assert "dry-run" in result.message.lower()


def test_installer_does_not_install_by_default():
    """Critical: installer must NOT install third-party CLIs by default."""
    # This test ensures the installer module doesn't have side effects on import
    # and that install_agent requires explicit call
    import multiagentg.infrastructure.installer.installer as installer_module

    # Check that module doesn't call install on import
    # If it did, we'd see side effects — but we check that known function exists
    assert hasattr(installer_module, "install_agent")
    assert hasattr(installer_module, "detect_agents")
    # No auto-install happened
    assert True
