"""Security boundary for MultiAgentG API.

Implements triple loopback check (client IP + Host header + Origin header)
plus bearer token auth. sobre legacy.api.admin_security
but extended to protect ALL endpoints (not just Admin), and with auth
always active (no flag to disable).

Default host is 127.0.0.1, never 0.0.0.0.
"""

import ipaddress
import secrets
from typing import TypeAlias
from urllib.parse import urlsplit

JsonObject: TypeAlias = dict[str, object]


def _is_loopback_host(host: str | None) -> bool:
    if host is None:
        return False
    normalized = host.strip().strip("[]").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _origin_is_local(origin: str | None) -> bool:
    if not origin:
        return True
    try:
        parsed = urlsplit(origin)
        _ = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and parsed.username is None
        and parsed.password is None
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
        and _is_loopback_host(parsed.hostname)
    )


def _authority_is_local(authority: str | None) -> bool:
    if not authority:
        return False
    try:
        parsed = urlsplit(f"//{authority}")
        _ = parsed.port
    except ValueError:
        return False
    return (
        parsed.username is None
        and parsed.password is None
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
        and _is_loopback_host(parsed.hostname)
    )


class SecurityError(Exception):
    """Raised when security check fails."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def require_loopback_admin(
    client_host: str | None, host_header: str | None, origin_header: str | None
) -> None:
    """Allow access only from local machine — triple check.

    Raises SecurityError with 403 if check fails.
    """
    if not _is_loopback_host(client_host):
        raise SecurityError(403, "Admin UI is local-only")
    if not _authority_is_local(host_header):
        raise SecurityError(403, "Admin UI is local-only")
    if not _origin_is_local(origin_header):
        raise SecurityError(403, "Admin UI is local-only")


def require_bearer_auth(
    auth_header: str | None, expected_token: str | None
) -> None:
    """Require bearer token auth — always active, no flag to disable.

    Raises SecurityError with 401 if missing/invalid.
    """
    if not expected_token:
        # If no token configured, deny all (secure by default)
        # In production, token is always set at startup
        raise SecurityError(401, "Authentication required")

    if not auth_header:
        raise SecurityError(401, "Missing Authorization header")

    # Expected format: "Bearer <token>"
    parts = auth_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise SecurityError(401, "Invalid Authorization header format")

    token = parts[1]
    # Constant-time comparison to prevent timing attacks
    if not secrets.compare_digest(token, expected_token):
        raise SecurityError(401, "Invalid token")


def check_request_security(
    client_host: str | None,
    host_header: str | None,
    origin_header: str | None,
    auth_header: str | None,
    expected_token: str | None,
) -> None:
    """Combined check: loopback + auth.

    Order: loopback first (cheaper), then auth.
    """
    require_loopback_admin(client_host, host_header, origin_header)
    require_bearer_auth(auth_header, expected_token)


# FastAPI dependency wrappers (optional — only used if FastAPI available)
try:
    from fastapi import HTTPException, Request

    def require_loopback_admin_fastapi(request: Request) -> None:
        try:
            require_loopback_admin(
                request.client.host if request.client else None,
                request.headers.get("host"),
                request.headers.get("origin"),
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)

    def require_auth_fastapi(request: Request, expected_token: str) -> None:
        try:
            require_bearer_auth(
                request.headers.get("authorization"), expected_token
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)

    def require_secure_fastapi(request: Request, expected_token: str) -> None:
        try:
            check_request_security(
                request.client.host if request.client else None,
                request.headers.get("host"),
                request.headers.get("origin"),
                request.headers.get("authorization"),
                expected_token,
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)

except ImportError:
    # FastAPI not available — wrappers not defined, core functions still work
    pass
