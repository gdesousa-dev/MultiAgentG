"""ACP installation catalog: pinned npm package(s), CLI entry point and
launch arguments for each built-in ACP provider.

Pure data, standard library only: no pydantic, no vendor import. A package or
version bump only needs to happen here; ``ACP_INSTALL_CATALOG`` is the single
source of truth and the gate reads it through this module instead of the
vendored SDK.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AcpPackagePin:
    """One pinned npm package (name + exact version)."""

    name: str
    version: str

    @property
    def pinned(self) -> str:
        """The ``name@version`` token passed to ``npm``/``npx``."""
        return f"{self.name}@{self.version}"


@dataclass(frozen=True, slots=True)
class AcpInstallSpec:
    """Everything needed to install and launch one provider's ACP CLI via npm.

    Supports one or more independently pinned packages.
    """

    key: str
    """Provider key, matching the provider declaration used by the gate."""
    packages: tuple[AcpPackagePin, ...]
    """One or more npm packages to pin and install. Never empty."""
    binary_name: str
    """CLI entry point: the pre-installed PATH wrapper name, and (when more
    than one package is pinned) the positional command ``npx`` runs."""
    trailing_args: tuple[str, ...] = field(default=())
    """Args appended after the package spec in :meth:`npx_command`."""
    min_node_version: str | None = None
    """Highest ``engines.node`` floor across this provider's packages."""

    def npx_command(self) -> tuple[str, ...]:
        """The default ``npx``-based launch command for this provider."""
        if len(self.packages) == 1:
            package_tokens: tuple[str, ...] = (self.packages[0].pinned,)
            entry: tuple[str, ...] = ()
        else:
            package_tokens = tuple(f"--package={p.pinned}" for p in self.packages)
            entry = (self.binary_name,)
        return (
            "npx",
            "-y",
            "--prefer-offline",
            *package_tokens,
            *entry,
            *self.trailing_args,
        )


# Pinned npm versions for the built-in ACP launchers. A bump here is the only
# edit needed — ACP provider declarations and the release surfaces derive from
# ACP_INSTALL_CATALOG below.
CLAUDE_AGENT_ACP_VERSION = "0.63.0"
CODEX_ACP_VERSION = "1.10.0"
GEMINI_CLI_VERSION = "0.46.0"
KIMI_CODE_VERSION = "0.38.0"

# Pi is the one provider with two independent pins: pi-acp only adapts ACP and
# spawns a separately installed `pi` engine off PATH.
PI_ACP_VERSION = "0.0.33"
PI_CODING_AGENT_VERSION = "0.83.0"

OPENCODE_VERSION = "1.18.23"


ACP_INSTALL_CATALOG: Mapping[str, AcpInstallSpec] = {
    "claude-code": AcpInstallSpec(
        key="claude-code",
        packages=(
            AcpPackagePin(
                "@agentclientprotocol/claude-agent-acp", CLAUDE_AGENT_ACP_VERSION
            ),
        ),
        binary_name="claude-agent-acp",
    ),
    "codex": AcpInstallSpec(
        key="codex",
        packages=(AcpPackagePin("@agentclientprotocol/codex-acp", CODEX_ACP_VERSION),),
        binary_name="codex-acp",
    ),
    "gemini-cli": AcpInstallSpec(
        key="gemini-cli",
        packages=(AcpPackagePin("@google/gemini-cli", GEMINI_CLI_VERSION),),
        binary_name="gemini",
        trailing_args=("--acp",),
    ),
    "kimi-code": AcpInstallSpec(
        key="kimi-code",
        # Scoped package only: the unscoped npm ``kimi-code`` is an unrelated
        # third-party tool that also ships a ``kimi`` bin.
        packages=(AcpPackagePin("@moonshot-ai/kimi-code", KIMI_CODE_VERSION),),
        binary_name="kimi",
        trailing_args=("acp",),
        # @moonshot-ai/kimi-code declares `node >=22.19.0`.
        min_node_version="22.19.0",
    ),
    "pi": AcpInstallSpec(
        key="pi",
        # Adapter first: the live conformance probe compares ``packages[0]``'s
        # version against the ``agentInfo.version`` the server reports, which
        # is pi-acp's, not the engine's.
        packages=(
            AcpPackagePin("pi-acp", PI_ACP_VERSION),
            AcpPackagePin("@earendil-works/pi-coding-agent", PI_CODING_AGENT_VERSION),
        ),
        binary_name="pi-acp",
        min_node_version="22.19.0",
    ),
    "opencode": AcpInstallSpec(
        key="opencode",
        # The npm package is a shim whose postinstall pulls the matching
        # per-platform compiled binary, so `--ignore-scripts` leaves a stub.
        packages=(AcpPackagePin("opencode-ai", OPENCODE_VERSION),),
        # The shim's npm bin is ``opencode``, not the package basename.
        binary_name="opencode",
        trailing_args=("acp",),
        # No `engines` field on opencode-ai or its platform packages: the CLI
        # is a compiled Bun binary and only its postinstall runs on Node.
    ),
}
"""Every ACP provider installable via npm."""


DEFAULT_PREINSTALLED_ACP_PROVIDERS: tuple[str, ...] = (
    "claude-code",
    "codex",
    "gemini-cli",
)
"""Provider keys baked into the default image."""


def render_docker_install_plan(
    keys: Iterable[str],
    catalog: Mapping[str, AcpInstallSpec] = ACP_INSTALL_CATALOG,
) -> tuple[list[str], list[str]]:
    """Resolve provider ``keys`` to (npm packages, wrapper bin names).

    Packages are deduplicated (first-seen order preserved). Raises
    :class:`ValueError` listing the valid keys when ``keys`` contains one not
    in ``catalog``.
    """
    packages: list[str] = []
    wrapper_bins: list[str] = []
    seen: set[str] = set()
    for key in keys:
        spec = catalog.get(key)
        if spec is None:
            valid = ", ".join(catalog)
            raise ValueError(
                f"Unknown ACP provider {key!r} in INSTALL_ACP_PROVIDERS "
                f"(expected one of: {valid})"
            )
        for pkg in spec.packages:
            if pkg.pinned not in seen:
                seen.add(pkg.pinned)
                packages.append(pkg.pinned)
        wrapper_bins.append(spec.binary_name)
    return packages, wrapper_bins


def _main(argv: list[str] | None = None) -> int:
    """CLI entry point: prints a shell-``eval``-able plan for the provider keys."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "providers", help="Comma-separated ACP provider keys, or '' for none."
    )
    args = parser.parse_args(argv)
    keys = [k for k in (p.strip() for p in args.providers.split(",")) if k]
    try:
        packages, wrapper_bins = render_docker_install_plan(keys)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f'PACKAGES="{" ".join(packages)}"')
    print(f'WRAPPER_BINS="{" ".join(wrapper_bins)}"')
    return 0


if __name__ == "__main__":
    sys.exit(_main())
