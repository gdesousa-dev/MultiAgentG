"""What the API's security boundary promises beyond its existing tests."""

import pytest

from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
    como_bytes,
    host_allowed,
    origin_allowed,
    require_bearer_auth,
    require_loopback_admin,
)


def test_the_error_carries_status_and_detail():
    error = SecurityError(403, "why")
    assert (error.status_code, error.detail, str(error)) == (403, "why", "why")


def test_text_becomes_bytes_and_a_lone_surrogate_does_not_raise():
    assert como_bytes("ñ") == b"\xc3\xb1"
    assert como_bytes("\ud800") == b"\xed\xa0\x80"


@pytest.mark.parametrize(
    "header", ["Bearer key", "bearer key", "BEARER  key", " Bearer key "]
)
def test_the_scheme_ignores_case_and_spacing(header: str):
    require_bearer_auth(header, "key")


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Basic key", "key"),
        ("Bearer", "key"),
        ("Bearer key extra", "key"),
        ("Bearer KEY", "key"),
        ("Bearer ke", "key"),
        ("", "key"),
        ("Bearer ", ""),
        ("Bearer key", ""),
    ],
)
def test_any_other_authorization_is_401_and_never_shows_the_key(header, expected):
    with pytest.raises(SecurityError) as error:
        require_bearer_auth(header, expected)
    assert error.value.status_code == 401
    assert "key" not in error.value.detail


@pytest.mark.parametrize(
    "client", ["127.0.0.1", "127.9.9.9", "::1", "[::1]", "LocalHost"]
)
def test_a_loopback_client_enters(client: str):
    require_loopback_admin(client, "localhost", None)


@pytest.mark.parametrize(
    "client", [None, "", "0.0.0.0", "::", "host.example", "::ffff:127.0.0.1"]
)
def test_any_other_client_is_403(client: str | None):
    with pytest.raises(SecurityError) as error:
        require_loopback_admin(client, "localhost", None)
    assert error.value.status_code == 403


def test_a_missing_host_is_403():
    with pytest.raises(SecurityError) as error:
        check_request_security("127.0.0.1", None, None, "Bearer key", "key")
    assert error.value.status_code == 403


def test_names_ignore_case():
    assert host_allowed("LOCALHOST:80", 80)
    assert origin_allowed("HTTP://LocalHost:80")
    assert origin_allowed("https://TAURI.localhost")


@pytest.mark.parametrize(
    "origin",
    ["tauri://tauri.localhost", "http://127.0.0.1:x", "http://[::1", "127.0.0.1"],
)
def test_a_malformed_or_mixed_origin_is_refused(origin: str):
    assert not origin_allowed(origin)


@pytest.mark.parametrize("host", ["[::1", "127.0.0.1:99999", "127.0.0.1#a", "0.0.0.0"])
def test_a_malformed_or_wildcard_host_is_refused(host: str):
    assert not host_allowed(host)


@pytest.mark.parametrize("host", ["localhost:", "127.0.0.1:", "[::ffff:127.0.0.1]:80"])
def test_an_empty_port_and_a_mapped_address_are_not_a_local_host(host: str):
    assert not host_allowed(host)
