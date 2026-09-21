"""C11 — el agent-server detrás de mag: loopback, auth nuestra, una sola base.

Tres criterios, y los tres se miden contra el componente sin importarlo (su
`api.py` no parsea en este intérprete y arrastraría el árbol vendido):

- el bind es siempre ``127.0.0.1``. En ``__main__.py`` del componente, si nadie
  pasa ``--host`` y hay auth, el default es ``0.0.0.0``; un comodín explícito
  se permite.
- la auth es la nuestra. La cabecera ``X-Session-API-Key`` y la cookie
  ``oh_workspace_session_key`` no autorizan, y una lista de claves vacía —que
  en el componente deja pasar la petición— aquí tampoco.
- una sola base: el ``SqliteStore`` que se pasa (epoch/cursor). Ni una URL de
  sqlalchemy, ni un engine, ni el directorio de persistencia del agent-server.
"""

import ast
import asyncio
import socket
from pathlib import Path

import pytest

from multiagentg.domain.models import CodeItem, CodeRun, CodeSession
from multiagentg.infrastructure.agent_server import (
    LOOPBACK_HOST,
    SESSION_API_KEY_HEADER,
    WORKSPACE_SESSION_COOKIE,
    AgentServerMount,
    mount_for_mag,
    resolve_bind_host,
)
from multiagentg.infrastructure.api.security import SecurityError
from multiagentg.infrastructure.store.sqlite import SqliteStore
from multiagentg.presentation.cli import main

REPO = Path(__file__).resolve().parents[2]
MOUNT = REPO / "src" / "multiagentg" / "infrastructure" / "agent_server"
BANNED_ROOTS = (
    "aiosqlite",
    "alembic",
    "docker",
    "libtmux",
    "openhands",
    "sqlalchemy",
    "websockets",
    "wsproto",
)


def _component_default_host(host: str | None, *, auth_enabled: bool) -> str:
    """La regla de ``openhands/agent_server/__main__.py`` (líneas 284-286).

    No se importa: el contraste se escribe aquí para que la prueba no dependa
    del árbol vendido. Si el componente cambia esa regla, esta función deja de
    ser el contraste y hay que releer el fichero, no «arreglar» el assert.
    """
    if host is None:
        return "0.0.0.0" if auth_enabled else "127.0.0.1"
    return host


def _component_session_allows(keys: tuple[str, ...], presented: str | None) -> bool:
    """``check_session_api_key``: si no hay claves, la petición pasa."""
    if not keys:
        return True
    return presented in keys


def _component_workspace_allows(
    keys: tuple[str, ...], header: str | None, cookie: str | None
) -> bool:
    """``check_workspace_session``: sin claves, abierta; si no, cabecera o cookie."""
    if not keys:
        return True
    return any(
        candidate is not None and candidate in keys for candidate in (header, cookie)
    )


def test_unset_host_stays_on_loopback_even_when_auth_is_on():
    # El componente, con auth y sin --host, abre todas las interfaces.
    assert _component_default_host(None, auth_enabled=True) == "0.0.0.0"
    assert resolve_bind_host(None, auth_enabled=True) == LOOPBACK_HOST
    assert resolve_bind_host(None, auth_enabled=False) == LOOPBACK_HOST
    assert resolve_bind_host("", auth_enabled=True) == LOOPBACK_HOST


def test_loopback_aliases_become_127_0_0_1():
    for host in (LOOPBACK_HOST, "localhost", "::1"):
        assert resolve_bind_host(host, auth_enabled=True) == LOOPBACK_HOST
        assert resolve_bind_host(host, auth_enabled=False) == LOOPBACK_HOST


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "[::]", "192.168.1.10", "10.0.0.2"])
@pytest.mark.parametrize("auth_enabled", [True, False])
def test_wildcard_and_lan_hosts_are_refused(host: str, auth_enabled: bool):
    # El componente permite el comodín explícito (con aviso solo si no hay auth).
    if host in ("0.0.0.0", "::", "[::]"):
        assert _component_default_host(host, auth_enabled=auth_enabled) == host
    with pytest.raises(ValueError, match=r"always binds 127\.0\.0\.1"):
        resolve_bind_host(host, auth_enabled=auth_enabled)


def test_the_mount_binds_a_real_loopback_socket():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, host=None, auth_enabled=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((mount.host, 0))
        host, _port = sock.getsockname()
    assert host == "127.0.0.1"
    assert mount.host == "127.0.0.1"


def test_turning_auth_off_does_not_turn_it_off_or_open_the_bind():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, host=None, auth_enabled=False)
    assert mount.host == LOOPBACK_HOST
    assert mount.auth_enabled is True
    with pytest.raises(SecurityError) as caught:
        mount.authorize("127.0.0.1", "127.0.0.1", None, None)
    assert caught.value.status_code == 401


def test_session_header_and_cookie_do_not_authorize_even_when_the_component_would():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    # Lista vacía: el componente deja pasar. Nosotros, no.
    assert _component_session_allows((), None) is True
    assert _component_workspace_allows((), None, None) is True
    with pytest.raises(SecurityError) as caught:
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            None,
            None,
            session_api_key=None,
            workspace_cookie=None,
        )
    assert caught.value.status_code == 401

    # Clave que el componente aceptaría por cabecera o por cookie, sin bearer.
    assert _component_session_allows(("secreto",), "secreto") is True
    assert _component_workspace_allows(("secreto",), None, "secreto") is True
    assert SESSION_API_KEY_HEADER == "X-Session-API-Key"
    assert WORKSPACE_SESSION_COOKIE == "oh_workspace_session_key"
    with pytest.raises(SecurityError) as by_header:
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            None,
            None,
            session_api_key="secreto",
        )
    assert by_header.value.status_code == 401
    with pytest.raises(SecurityError) as by_cookie:
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            None,
            None,
            workspace_cookie="secreto",
        )
    assert by_cookie.value.status_code == 401


def test_our_bearer_and_loopback_still_authorize_if_their_session_rides_along():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    mount.authorize(
        "127.0.0.1",
        "127.0.0.1",
        None,
        "Bearer secreto",
        session_api_key="otra",
        workspace_cookie="otra",
    )


def test_bearer_without_loopback_is_forbidden():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    with pytest.raises(SecurityError) as caught:
        mount.authorize("10.0.0.8", "127.0.0.1", None, "Bearer secreto")
    assert caught.value.status_code == 403
    with pytest.raises(SecurityError) as host:
        mount.authorize("127.0.0.1", "10.0.0.8", None, "Bearer secreto")
    assert host.value.status_code == 403
    with pytest.raises(SecurityError) as origin:
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            "http://example.test",
            "Bearer secreto",
        )
    assert origin.value.status_code == 403


def test_wrong_bearer_is_rejected():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    with pytest.raises(SecurityError) as caught:
        mount.authorize("127.0.0.1", "127.0.0.1", None, "Bearer no")
    assert caught.value.status_code == 401


def test_the_mount_does_not_open_a_database():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store)
    assert mount.epoch == store.epoch
    assert mount.cursor == store.cursor
    assert mount.database_choice() == "epoch/cursor"


def test_refusing_a_second_database_creates_nothing(tmp_path: Path):
    store = SqliteStore(tmp_path / "mag.db")
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, database_url="sqlite+aiosqlite:///otra.db")
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, engine=object())
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, persistence_dir=tmp_path / "openhands")
    assert list(tmp_path.iterdir()) == []


def test_epoch_and_cursor_are_the_one_database(tmp_path: Path):
    path = tmp_path / "mag.db"

    async def write_once() -> str:
        store = SqliteStore(path)
        await store.start()
        mount = mount_for_mag(store, host=None, port=8082, auth_token="t")
        assert mount.host == LOOPBACK_HOST
        assert mount.database_choice() == "epoch/cursor"
        assert mount.cursor == 0
        session = CodeSession(cwd="/tmp", model="test-model")
        created = await store.create(session)
        run = CodeRun(session_id=session.id, text="hola", model="test-model")
        item = CodeItem(
            session_id=session.id,
            sequence=1,
            run_id=run.id,
            kind="user",
            text="hola",
            complete=True,
        )
        await store.admit_run(created, run, item, expected_revision=1)
        assert mount.cursor == store.cursor == 1
        epoch = mount.epoch
        await store.close()
        return epoch

    epoch = asyncio.run(write_once())

    async def read_back() -> None:
        store = SqliteStore(path)
        await store.start()
        mount = AgentServerMount(store)
        assert mount.epoch == epoch
        assert mount.cursor == 1
        await store.close()

    asyncio.run(read_back())
    names = {item.name for item in tmp_path.iterdir()}
    assert names <= {"mag.db", "mag.db-wal", "mag.db-shm"}


def test_the_mount_does_not_import_their_stack():
    found: set[str] = set()
    for path in MOUNT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
    assert not found & set(BANNED_ROOTS), found & set(BANNED_ROOTS)


def test_mag_server_rejects_a_wildcard_with_the_mount_message(
    capsys: pytest.CaptureFixture[str],
):
    assert main(["server", "--host", "0.0.0.0"]) == 1
    assert "always binds 127.0.0.1" in capsys.readouterr().out


def test_mag_server_rejects_a_lan_address(capsys: pytest.CaptureFixture[str]):
    # ServerConfig, solo, dejaría pasar una IP de LAN y arrancaría uvicorn.
    # El montaje no: por eso esta prueba no se cuelga.
    assert main(["server", "--host", "192.168.1.10"]) == 1
    assert "always binds 127.0.0.1" in capsys.readouterr().out


def test_cli_uses_the_mount_for_the_store_it_serves():
    text = (REPO / "src" / "multiagentg" / "presentation" / "cli.py").read_text(
        encoding="utf-8"
    )
    assert "resolve_bind_host" in text
    assert "mount_for_mag" in text
    assert "mount.store" in text
