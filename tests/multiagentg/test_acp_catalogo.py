"""The product's own ACP install catalog, replacing the vendored one.

Proven: pinned versions, binary names, trailing args, single/multi-package
``npx_command``, and ``render_docker_install_plan`` deduplication and unknown-key
refusal.
"""

from multiagentg.infrastructure.acp_catalogo import (
    ACP_INSTALL_CATALOG,
    AcpPackagePin,
    render_docker_install_plan,
)


def test_catalog_holds_every_builtin_provider() -> None:
    assert set(ACP_INSTALL_CATALOG) == {
        "claude-code",
        "codex",
        "gemini-cli",
        "kimi-code",
        "pi",
        "opencode",
    }


def test_claude_code_pin_and_binary() -> None:
    spec = ACP_INSTALL_CATALOG["claude-code"]
    assert spec.key == "claude-code"
    assert spec.packages == (
        AcpPackagePin("@agentclientprotocol/claude-agent-acp", "0.63.0"),
    )
    assert spec.binary_name == "claude-agent-acp"
    assert spec.trailing_args == ()
    assert spec.npx_command() == (
        "npx",
        "-y",
        "--prefer-offline",
        "@agentclientprotocol/claude-agent-acp@0.63.0",
    )


def test_pi_has_two_packages_and_a_node_floor() -> None:
    spec = ACP_INSTALL_CATALOG["pi"]
    assert spec.packages == (
        AcpPackagePin("pi-acp", "0.0.33"),
        AcpPackagePin("@earendil-works/pi-coding-agent", "0.83.0"),
    )
    assert spec.binary_name == "pi-acp"
    assert spec.min_node_version == "22.19.0"
    assert spec.npx_command() == (
        "npx",
        "-y",
        "--prefer-offline",
        "--package=pi-acp@0.0.33",
        "--package=@earendil-works/pi-coding-agent@0.83.0",
        "pi-acp",
    )


def test_gemini_cli_trailing_args() -> None:
    spec = ACP_INSTALL_CATALOG["gemini-cli"]
    assert spec.binary_name == "gemini"
    assert spec.trailing_args == ("--acp",)
    assert spec.npx_command()[-1] == "--acp"


def test_render_docker_install_plan_deduplicates_packages() -> None:
    packages, bins = render_docker_install_plan(["claude-code", "codex"])
    assert packages == [
        "@agentclientprotocol/claude-agent-acp@0.63.0",
        "@agentclientprotocol/codex-acp@1.10.0",
    ]
    assert bins == ["claude-agent-acp", "codex-acp"]


def test_render_docker_install_plan_rejects_unknown_key() -> None:
    try:
        render_docker_install_plan(["no-existe"])
    except ValueError as exc:
        assert "claude-code" in str(exc)
        assert "no-existe" in str(exc)
    else:
        raise AssertionError("an unknown provider key must raise ValueError")


def test_default_preinstalled_providers() -> None:
    from multiagentg.infrastructure.acp_catalogo import (
        DEFAULT_PREINSTALLED_ACP_PROVIDERS,
    )

    assert DEFAULT_PREINSTALLED_ACP_PROVIDERS == ("claude-code", "codex", "gemini-cli")
    assert all(key in ACP_INSTALL_CATALOG for key in DEFAULT_PREINSTALLED_ACP_PROVIDERS)
