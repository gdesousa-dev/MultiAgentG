"""GitHub sin backend: device flow + whoami."""

from multiagentg.infrastructure.github.dispositivo import (
    GitHubError,
    iniciar,
    quien_soy,
    sondear,
)

__all__ = ["GitHubError", "iniciar", "quien_soy", "sondear"]
