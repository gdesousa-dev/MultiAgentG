"""Slice 3 — API y seguridad: 403 con Host no loopback, 401 sin token, 200 OK."""

import pytest

from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
    require_bearer_auth,
    require_loopback_admin,
)
from multiagentg.infrastructure.api.server import MinimalServer, ServerConfig


def test_loopback_check_allows_localhost():
    # Should not raise
    require_loopback_admin("127.0.0.1", "127.0.0.1:8082", "http://127.0.0.1:8082")
    require_loopback_admin("::1", "[::1]:8082", "http://[::1]:8082")
    require_loopback_admin("127.0.0.1", "localhost:8082", None)


def test_loopback_check_rejects_non_loopback_client():
    with pytest.raises(SecurityError) as exc:
        require_loopback_admin("192.168.1.50", "127.0.0.1:8082", None)
    assert exc.value.status_code == 403

    with pytest.raises(SecurityError) as exc:
        require_loopback_admin("10.0.0.1", "127.0.0.1:8082", None)
    assert exc.value.status_code == 403


def test_loopback_check_rejects_non_loopback_host_header():
    # This is the verified case from HANDOFF: Host: 192.168.1.50:8082 → 403
    with pytest.raises(SecurityError) as exc:
        require_loopback_admin("127.0.0.1", "192.168.1.50:8082", None)
    assert exc.value.status_code == 403
    assert "local-only" in exc.value.detail


def test_loopback_check_rejects_non_loopback_origin():
    with pytest.raises(SecurityError) as exc:
        require_loopback_admin(
            "127.0.0.1", "127.0.0.1:8082", "http://192.168.1.50:8082"
        )
    assert exc.value.status_code == 403


def test_loopback_allows_missing_origin():
    # No Origin header is OK (e.g., curl, non-browser)
    require_loopback_admin("127.0.0.1", "127.0.0.1:8082", None)
    require_loopback_admin("127.0.0.1", "127.0.0.1:8082", "")


def test_bearer_auth_requires_token():
    token = "test-secret-token-12345"

    # Valid
    require_bearer_auth(f"Bearer {token}", token)

    # Missing header → 401
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth(None, token)
    assert exc.value.status_code == 401

    # Invalid format → 401
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth("InvalidFormat", token)
    assert exc.value.status_code == 401

    # Wrong token → 401
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth("Bearer wrong-token", token)
    assert exc.value.status_code == 401

    # No expected token configured → 401 (secure by default)
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth(f"Bearer {token}", None)
    assert exc.value.status_code == 401


def test_combined_security_check():
    token = "secret-123"
    # All OK → no exception
    check_request_security(
        "127.0.0.1", "127.0.0.1:8082", None, f"Bearer {token}", token
    )

    # Loopback fails first → 403 even if auth would also fail
    with pytest.raises(SecurityError) as exc:
        check_request_security("192.168.1.1", "127.0.0.1:8082", None, None, token)
    assert exc.value.status_code == 403

    # Auth fails → 401
    with pytest.raises(SecurityError) as exc:
        check_request_security("127.0.0.1", "127.0.0.1:8082", None, None, token)
    assert exc.value.status_code == 401


def test_minimal_server_security():
    config = ServerConfig(host="127.0.0.1", port=8082, auth_token="my-token")
    server = MinimalServer(config)

    # 200 OK
    code, _ = server.check_security(
        "127.0.0.1", "127.0.0.1:8082", None, "Bearer my-token"
    )
    assert code == 200

    # 403 with non-loopback Host
    code, msg = server.check_security(
        "127.0.0.1", "192.168.1.50:8082", None, "Bearer my-token"
    )
    assert code == 403
    assert "local-only" in msg

    # 401 without token
    code, _ = server.check_security("127.0.0.1", "127.0.0.1:8082", None, None)
    assert code == 401

    # 401 with wrong token
    code, _ = server.check_security("127.0.0.1", "127.0.0.1:8082", None, "Bearer wrong")
    assert code == 401


def test_server_config_rejects_0_0_0_0():
    with pytest.raises(ValueError) as exc:
        ServerConfig(host="0.0.0.0")
    assert "0.0.0.0 is not allowed" in str(exc.value)

    # 127.0.0.1 is OK
    cfg = ServerConfig(host="127.0.0.1")
    assert cfg.is_secure_default is True
    assert cfg.host == "127.0.0.1"


def test_server_config_data_dir_honra_multiagentg_home(tmp_path, monkeypatch):
    """Un solo directorio de estado: el de `mag doctor` y el del servidor."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    assert ServerConfig().data_dir == tmp_path
    otro = tmp_path / "otro"
    assert ServerConfig(data_dir=otro).data_dir == otro
