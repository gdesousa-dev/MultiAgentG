"""Who may talk to the server: a local client, a local page and a valid token.

The address checks come first and answer 403; the credential comes after and
answers 401. Nothing is resolved through DNS: a name that merely points at this
machine is not a local name.
"""

import ipaddress
import re
import secrets

#: `name` or `name:port`, the name being bracketed when it holds colons.
_AUTHORITY = re.compile(
    r"(?P<name>\[[^\[\]/?#@\s]+\]|[^\[\]:/?#@\s]+)(?::(?P<port>[0-9]{1,5}))?"
)
_HIGHEST_PORT = 65535
_IPV6_LOOPBACK = ipaddress.IPv6Address("::1")
#: The name the desktop shell serves its pages from where it has no scheme of its own.
_DESKTOP_HOST = "tauri.localhost"


class SecurityError(Exception):
    """A refused request: the HTTP status to answer and why."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def como_bytes(texto: str) -> bytes:
    """UTF-8 for any text, lone surrogates included, so comparing never raises."""
    return texto.encode("utf-8", "surrogatepass")


def _is_loopback(name: str) -> bool:
    if name.lower() == "localhost":
        return True
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return address.packed[0] == 127
    return address == _IPV6_LOOPBACK


def _split_authority(text: str) -> tuple[str, int | None] | None:
    """Name and port of a bare authority, or `None` if `text` is anything else."""
    found = _AUTHORITY.fullmatch(text)
    if found is None:
        return None
    digits = found["port"]
    if digits is None:
        return found["name"], None
    port = int(digits)
    return (found["name"], port) if port <= _HIGHEST_PORT else None


def host_allowed(host: str | None, expected_port: int | None = None) -> bool:
    """Whether a `Host` header names this machine (and our port, if it says one)."""
    authority = _split_authority(host or "")
    if authority is None:
        return False
    name, port = authority
    if not _is_loopback(name):
        return False
    return port is None or expected_port is None or port == expected_port


def origin_allowed(origin: str | None) -> bool:
    """Whether an `Origin` header is one of ours. No header means no browser."""
    if not origin:
        return True
    scheme, separator, rest = origin.partition("://")
    authority = _split_authority(rest) if separator else None
    if authority is None:
        return False
    name = authority[0]
    match scheme.lower():
        case "http" | "https":
            return name.lower() == _DESKTOP_HOST or _is_loopback(name)
        case "tauri":
            return _is_loopback(name)
    return False


def check_host_and_origin(
    host: str | None, origin: str | None, expected_port: int | None = None
) -> str | None:
    """`None` when both headers are admitted, otherwise why not."""
    if not host_allowed(host, expected_port):
        return "the Host header does not name this server on loopback"
    if not origin_allowed(origin):
        return "the Origin header is not a local origin of this product"
    return None


def require_loopback_admin(
    client_host: str | None, host_header: str | None, origin_header: str | None
) -> None:
    """Refuse with 403 anything that did not come from this machine."""
    if not client_host or not _is_loopback(client_host):
        raise SecurityError(403, "local-only: the client address is not loopback")
    reason = check_host_and_origin(host_header, origin_header)
    if reason is not None:
        raise SecurityError(403, f"local-only: {reason}")


def require_bearer_auth(auth_header: str | None, expected_token: str | None) -> None:
    """Refuse with 401 unless the header carries the configured token."""
    if not expected_token:
        raise SecurityError(401, "No token is configured on this server")
    parts = (auth_header or "").split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise SecurityError(401, "Expected an Authorization header: Bearer <token>")
    if not secrets.compare_digest(como_bytes(parts[1]), como_bytes(expected_token)):
        raise SecurityError(401, "Invalid token")


def check_request_security(
    client_host: str | None,
    host_header: str | None,
    origin_header: str | None,
    auth_header: str | None,
    expected_token: str | None,
) -> None:
    """The whole gate: where the request comes from, then who is asking."""
    require_loopback_admin(client_host, host_header, origin_header)
    require_bearer_auth(auth_header, expected_token)
