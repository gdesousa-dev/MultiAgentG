"""Server configuration and the minimal security probe of MultiAgentG.

The app factory that used to live here answered the product's first
code-session surface; production serves the vendored agent server behind
`create_app_for_mag` (`infrastructure/agent_server`), so those routes are gone
(retired with P-034). What is left is what production still reads — the
secure-by-default configuration `mag server` builds — plus the minimal server
the security tests drive without FastAPI.
"""

import secrets
from pathlib import Path

from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8082


class ServerConfig:
    """Server configuration — secure by default."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        auth_token: str | None = None,
        data_dir: Path | None = None,
    ):
        if host == "0.0.0.0":
            raise ValueError(
                "0.0.0.0 is not allowed by default for security. Use 127.0.0.1"
            )
        self.host = host
        self.port = port
        self.auth_token = auth_token or secrets.token_urlsafe(32)
        self.data_dir = data_dir or doctor.default_state_dir()

    @property
    def is_secure_default(self) -> bool:
        return self.host == DEFAULT_HOST


# Minimal stdlib server for testing without FastAPI
class MinimalServer:
    """Minimal HTTP server for testing security without FastAPI."""

    def __init__(self, config: ServerConfig):
        self.config = config

    def check_security(
        self,
        client_host: str | None,
        host_header: str | None,
        origin_header: str | None,
        auth_header: str | None,
    ) -> tuple[int, str]:
        """Returns (status_code, message) — 200 if OK, 403/401 otherwise."""
        try:
            check_request_security(
                client_host,
                host_header,
                origin_header,
                auth_header,
                self.config.auth_token,
            )
            return 200, "OK"
        except SecurityError as e:
            return e.status_code, e.detail
