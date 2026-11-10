"""The Host and Origin decision in one place (P-059).

The vendored server never looks at Host or Origin: a rebinding page, or any
site holding the session key, entered its /api/* and /sockets/*. The decision
about what a client of ours is lives in `infrastructure/api/security.py`, and
the HTTP middleware and the WebSocket handshake both call it. These tests fix
that decision; who uses it is proven in `test_agent_server_guardia.py` and
against the real vendor in `test_vendor_auth.py`.
"""

import pytest

from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_host_and_origin,
    host_allowed,
    origin_allowed,
    require_loopback_admin,
)


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.0.0.1:8082",
        "localhost",
        "localhost:5000",
        "[::1]",
        "[::1]:5000",
        "127.0.0.2",  # the whole 127/8 block is loopback
        "127.0.0.2:5000",
    ],
)
def test_un_host_de_loopback_es_admisible(host):
    assert host_allowed(host)


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "evil.example",
        "evil.example:8082",
        "10.0.0.8",
        "[::2]:5000",
        "192.168.1.10:5000",
        "127.0.0.1:no-es-un-puerto",
        "usuario@127.0.0.1",
        "usuario:clave@127.0.0.1:5000",
        "127.0.0.1/ruta",
        "127.0.0.1?a=1",
        "localhost.evil.example",
    ],
)
def test_un_host_ajeno_se_rechaza(host):
    assert not host_allowed(host)


def test_el_puerto_declarado_tiene_que_ser_el_esperado():
    assert host_allowed("127.0.0.1:5000", 5000)
    assert host_allowed("[::1]:5000", 5000)
    assert host_allowed("localhost:5000", 5000)
    # Sin puerto declarado sigue siendo loopback: el nombre es lo que distingue
    # a un cliente de rebinding, no el puerto.
    assert host_allowed("127.0.0.1", 5000)
    assert host_allowed("[::1]", 5000)
    assert not host_allowed("127.0.0.1:5001", 5000)
    assert not host_allowed("evil.example:5000", 5000)
    # Sin puerto esperado conocido (app de pruebas), cualquier puerto de loopback.
    assert host_allowed("127.0.0.1:5001", None)


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "",
        "http://127.0.0.1",
        "http://127.0.0.1:5000",
        "https://127.0.0.1:5000",
        "http://localhost:5000",
        "http://[::1]:5000",
        # El origen real de Tauri: el protocolo propio y el webview de Windows.
        "tauri://localhost",
        "http://tauri.localhost",
        "http://tauri.localhost:5000",
    ],
)
def test_un_origen_propio_es_admisible(origin):
    assert origin_allowed(origin)


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://evil.example:5000",
        "http://localhost.evil.example",
        "null",
        "http://",
        "http://127.0.0.1/ruta",
        "http://127.0.0.1?a=1",
        "http://127.0.0.1#f",
        "http://usuario@127.0.0.1",
        "ftp://127.0.0.1",
        "tauri://evil.example",
    ],
)
def test_un_origen_ajeno_se_rechaza(origin):
    assert not origin_allowed(origin)


def test_la_decision_devuelve_el_motivo_del_rechazo():
    assert check_host_and_origin("127.0.0.1:5000", None, 5000) is None
    assert check_host_and_origin("127.0.0.1:5000", "tauri://localhost", 5000) is None
    por_host = check_host_and_origin("evil.example", None, 5000)
    assert por_host is not None and "Host" in por_host
    por_origen = check_host_and_origin("127.0.0.1:5000", "https://evil.example", 5000)
    assert por_origen is not None and "Origin" in por_origen
    # El host se rechaza aunque el origen sea propio: los dos se comprueban.
    host_primero = check_host_and_origin("evil.example", "http://127.0.0.1:5000", 5000)
    assert host_primero is not None and "Host" in host_primero


def test_las_rutas_propias_deciden_con_la_misma_funcion():
    # `require_loopback_admin` (nuestras /v1 y /api propias) y el middleware del
    # vendor usan la misma decision: un origen de Tauri ya no es un 403.
    require_loopback_admin("127.0.0.1", "127.0.0.1:5000", "tauri://localhost")
    require_loopback_admin("127.0.0.1", "127.0.0.1", None)
    with pytest.raises(SecurityError) as error:
        require_loopback_admin("127.0.0.1", "evil.example", None)
    assert error.value.status_code == 403
    with pytest.raises(SecurityError) as error:
        require_loopback_admin("127.0.0.1", "127.0.0.1", "https://evil.example")
    assert error.value.status_code == 403
