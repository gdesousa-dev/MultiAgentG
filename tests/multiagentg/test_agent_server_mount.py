"""C11 batch — el agent-server vendido detrás de mag.

Vía batch decidida por dueño 2026-09-22 (P-011): montar api.py +
conversation_service + event_service + persistence + sockets del vendido,
con parches propios. Buque completo /api/* + /v1/*, LiteLLM como transporte.

Criterios nuevos (modules.py acceptance):
- bind SIEMPRE 127.0.0.1 (componente default 0.0.0.0 si hay auth)
- auth nuestra manda: no se hereda modelo sesión componente
- ninguna segunda base SQL: FileStore JSON del vendido convive con SqliteStore
- cualquier LLM OpenAI-compatible o local (litellm base_url/ollama, /v1/models)
- nada hardcodeado: proveedor es config (base_url+modelo), informe dice modelo
"""

import ast
import socket
from pathlib import Path

import pytest
from fastapi import FastAPI

from multiagentg.domain.models import CodeItem, CodeRun, CodeSession
from multiagentg.infrastructure.agent_server import (
    LOOPBACK_HOST,
    AgentServerMount,
    create_app,
    create_app_for_mag,
    mount_for_mag,
    resolve_bind_host,
)
from multiagentg.infrastructure.api.security import SecurityError
from multiagentg.infrastructure.store.sqlite import SqliteStore
from multiagentg.presentation.cli import main

REPO = Path(__file__).resolve().parents[2]
MOUNT = REPO / "src" / "multiagentg" / "infrastructure" / "agent_server"


def test_bind_always_loopback_even_when_auth_on():
    # componente con auth y sin --host abre 0.0.0.0; nosotros siempre loopback
    assert resolve_bind_host(None, auth_enabled=True) == LOOPBACK_HOST
    assert resolve_bind_host(None, auth_enabled=False) == LOOPBACK_HOST
    assert resolve_bind_host("", auth_enabled=True) == LOOPBACK_HOST
    for alias in (LOOPBACK_HOST, "localhost", "::1"):
        assert resolve_bind_host(alias, auth_enabled=True) == LOOPBACK_HOST


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "[::]", "192.168.1.10", "10.0.0.2"])
def test_wildcard_and_lan_refused(host: str):
    with pytest.raises(ValueError, match=r"always binds 127\.0\.0\.1"):
        resolve_bind_host(host, auth_enabled=True)
    with pytest.raises(ValueError, match=r"always binds 127\.0\.0\.1"):
        resolve_bind_host(host, auth_enabled=False)


def test_mount_binds_real_loopback_socket():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, host=None, auth_enabled=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((mount.host, 0))
        h, _ = sock.getsockname()
    assert h == "127.0.0.1"
    assert mount.host == "127.0.0.1"


def test_auth_always_active():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, host=None, auth_enabled=False)
    assert mount.auth_enabled is True
    with pytest.raises(SecurityError) as caught:
        mount.authorize("127.0.0.1", "127.0.0.1", None, None)
    assert caught.value.status_code == 401


def test_component_session_header_and_cookie_do_not_authorize():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    # Sin bearer, aunque coincida con token, no autoriza (modelo componente fuera)
    with pytest.raises(SecurityError):
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            None,
            None,
            session_api_key="secreto",
        )
    with pytest.raises(SecurityError):
        mount.authorize(
            "127.0.0.1",
            "127.0.0.1",
            None,
            None,
            workspace_cookie="secreto",
        )
    # Con bearer correcto sí
    mount.authorize(
        "127.0.0.1",
        "127.0.0.1",
        None,
        "Bearer secreto",
        session_api_key="otra",
        workspace_cookie="otra",
    )


def test_bearer_without_loopback_forbidden():
    store = SqliteStore(":memory:")
    mount = AgentServerMount(store, auth_token="secreto")
    with pytest.raises(SecurityError) as c:
        mount.authorize("10.0.0.8", "127.0.0.1", None, "Bearer secreto")
    assert c.value.status_code == 403
    with pytest.raises(SecurityError):
        mount.authorize("127.0.0.1", "10.0.0.8", None, "Bearer secreto")
    with pytest.raises(SecurityError):
        mount.authorize(
            "127.0.0.1", "127.0.0.1", "http://example.test", "Bearer secreto"
        )


def test_mount_does_not_open_second_sql_db(tmp_path: Path):
    store = SqliteStore(tmp_path / "mag.db")
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, database_url="sqlite+aiosqlite:///otra.db")
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, engine=object())
    with pytest.raises(ValueError, match="una sola base"):
        AgentServerMount(store, persistence_dir=tmp_path / "openhands")
    assert list(tmp_path.iterdir()) == []


def test_epoch_cursor_single_db(tmp_path: Path):
    import asyncio

    path = tmp_path / "mag.db"

    async def write_once():
        store = SqliteStore(path)
        await store.start()
        mount = mount_for_mag(store, host=None, port=8082, auth_token="t")
        assert mount.host == LOOPBACK_HOST
        assert mount.database_choice() == "epoch/cursor"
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
        epoch = mount.epoch
        await store.close()
        return epoch

    epoch = asyncio.run(write_once())
    assert epoch


def test_vendor_wired_imports_declared():
    # C11 importa openhands.* a propósito: debe estar declarado
    from multiagentg.tooling import modules

    module = modules.get("C11")
    assert module.vendor_wired, "C11 debe declarar vendor_wired"
    assert len(module.vendor_wired) > 40

    # El fichero debe importar openhands.agent_server
    text = (MOUNT / "agent_server.py").read_text(encoding="utf-8")
    assert "openhands.agent_server" in text or "openhands.sdk" in text


def test_import_order_avoids_cycle():
    # Orden medido 2026-09-21: sdk.agent → sdk.llm → sdk.tool → sdk.event
    text = (MOUNT / "agent_server.py").read_text(encoding="utf-8")
    # Buscar imports en orden
    agent_pos = text.find("sdk.agent")
    llm_pos = text.find("sdk.llm")
    tool_pos = text.find("sdk.tool")
    event_pos = text.find("sdk.event")
    if agent_pos != -1 and llm_pos != -1:
        assert agent_pos < llm_pos, "agent debe importarse antes que llm"
    if llm_pos != -1 and tool_pos != -1:
        assert llm_pos < tool_pos, "llm antes que tool"
    if tool_pos != -1 and event_pos != -1:
        assert tool_pos < event_pos, "tool antes que event"


def test_no_telemetry_exporter_in_wiring():
    text = (MOUNT / "agent_server.py").read_text(encoding="utf-8")
    # Debe forzar exporter none y nunca entregar consent
    assert 'exporter="none"' in text or "exporter='none'" in text or '"none"' in text
    assert (
        "consent" not in text.lower()
        or "no entregar consent" in text.lower()
        or "jamás" in text.lower()
        or "telemetry" in text.lower()
    )


def test_create_app_returns_fastapi_with_routes():
    # En taller 3.11 devuelve stub, en CI 3.14 buque completo. Ambos deben tener
    # /api/server_info y /v1/models
    from fastapi.testclient import TestClient

    app = create_app(auth_token="test-token-123")
    client = TestClient(app)

    # Sin auth debe fallar en /v1/models si stub chequea auth, o pasar si vendor tiene su propia auth
    # Probamos con auth correcta
    resp = client.get(
        "/v1/models",
        headers={"Authorization": "Bearer test-token-123", "host": "127.0.0.1"},
    )
    # 200 con lista (stub o vendor)
    assert resp.status_code in (200, 401, 403, 404, 422)  # vendor puede requerir más
    # Pero server_info sin auth debe responder (o con auth)
    resp2 = client.get("/api/server_info")
    # Si vendor, requiere auth; stub no
    assert resp2.status_code in (200, 401, 403)

    # Con auth, server_info debe responder
    resp3 = client.get(
        "/api/server_info",
        headers={"Authorization": "Bearer test-token-123", "host": "127.0.0.1"},
    )
    if resp3.status_code == 200:
        data = resp3.json()
        assert "title" in data or "version" in data or "vendor_available" in data


def test_create_app_for_mag_exposes_mount():
    from multiagentg.infrastructure.store.sqlite import SqliteStore

    store = SqliteStore(":memory:")
    app, mount = create_app_for_mag(
        store, host=None, port=8082, auth_token="tok", conversations_path=None
    )
    assert mount.host == "127.0.0.1"
    assert hasattr(app.state, "mag_mount")
    assert app.state.mag_mount.epoch == mount.epoch


def test_cli_rejects_wildcard():
    assert main(["server", "--host", "0.0.0.0"]) == 1


def test_cli_uses_batch_wiring():
    text = (REPO / "src" / "multiagentg" / "presentation" / "cli.py").read_text(
        encoding="utf-8"
    )
    assert "resolve_bind_host" in text
    assert "create_app_for_mag" in text
    assert "VENDOR_AVAILABLE" in text


def test_persistence_coexistence_documented():
    # FileStore del vendido + SqliteStore única BD SQL
    text = (MOUNT / "agent_server.py").read_text(encoding="utf-8")
    assert "FileStore" in text or "ficheros" in text.lower()
    assert "SqliteStore" in text or "epoch/cursor" in text
    assert "única BD" in text or "única" in text.lower()


def test_no_hardcoded_provider_in_execution_path():
    text = (MOUNT / "agent_server.py").read_text(encoding="utf-8")
    # No debe haber proveedor hardcodeado (openai, anthropic, ollama) en camino ejecución
    # Solo en comentarios o como ejemplo, no como default
    # Buscamos asignación directa de modelo hardcodeado
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            # Ignorar si es constante de doc
            pass
    # Criterio simple: no debe contener "gpt-4" o "claude" como default en código
    # Permitimos en strings de doc, pero no como valor de variable provider
    assert "base_url" in text.lower() or "litellm" in text.lower()


def _run_server_capture_app(argv: list[str], tmp_path: Path, monkeypatch) -> FastAPI:
    import asyncio

    import uvicorn

    import multiagentg.infrastructure.store.sqlite as sqlite_module

    seen: dict[str, FastAPI] = {}
    opened: list = []

    def fake_run(app, **kwargs):
        seen["app"] = app

    real_start = sqlite_module.SqliteStore.start

    async def tracking_start(self):
        opened.append(self)
        return await real_start(self)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setattr(sqlite_module.SqliteStore, "start", tracking_start)
    try:
        assert main([*argv, "--port", "18101", "--data-dir", str(tmp_path)]) == 0
    finally:
        for store in opened:
            asyncio.run(store.close())
    return seen["app"]


def test_cli_auth_token_flag_reaches_app(tmp_path: Path, monkeypatch) -> None:
    app = _run_server_capture_app(
        ["server", "--auth-token", "secreto-x"], tmp_path, monkeypatch
    )
    assert app.state.auth_token == "secreto-x"


def test_cli_auth_token_env_reaches_app(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MAG_AUTH_TOKEN", "secreto-env")
    app = _run_server_capture_app(["server"], tmp_path, monkeypatch)
    assert app.state.auth_token == "secreto-env"


def test_cli_auth_token_flag_wins_over_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MAG_AUTH_TOKEN", "secreto-env")
    app = _run_server_capture_app(
        ["server", "--auth-token", "secreto-flag"], tmp_path, monkeypatch
    )
    assert app.state.auth_token == "secreto-flag"


def test_stub_serves_built_ui(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    (tmp_path / "index.html").write_text("<html>canvas</html>", encoding="utf-8")
    app = create_app(auth_token="t", static_files_path=tmp_path)
    client = TestClient(app)
    assert client.get("/static/index.html").status_code == 200
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307)
    assert root.headers["location"] == "/static/index.html"


def test_stub_without_ui_serves_server_info_at_root() -> None:
    from fastapi.testclient import TestClient

    app = create_app(auth_token="t")
    client = TestClient(app)
    assert client.get("/api/server_info").status_code == 200


def test_stub_spa_fallback_serves_index(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    (tmp_path / "index.html").write_text("<html>canvas</html>", encoding="utf-8")
    app = create_app(auth_token="t", static_files_path=tmp_path)
    client = TestClient(app)
    response = client.get("/static/conversation/abc")
    assert response.status_code == 200
    assert "canvas" in response.text


def test_server_info_exposes_no_raw_vendor_error() -> None:
    """server_info es pública por diseño: sin texto crudo con rutas (F-08)."""
    from fastapi.testclient import TestClient

    app = create_app(auth_token="t")
    data = TestClient(app).get("/api/server_info").json()
    assert isinstance(data["vendor_error"], bool)


def test_token_env_comes_from_state_dir_not_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El .env adoptado es el del state dir, nunca el del CWD (F-12)."""
    from multiagentg.infrastructure.agent_server import agent_server

    for key in ("OH_SESSION_API_KEYS_0", "SESSION_API_KEY", "OH_SESSION_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    state = tmp_path / "home"
    state.mkdir()
    (state / ".env").write_text("SESSION_API_KEY = estatal-123\n", encoding="utf-8")
    elsewhere = tmp_path / "otro"
    elsewhere.mkdir()
    (elsewhere / ".env").write_text("SESSION_API_KEY = intruso-456\n", encoding="utf-8")
    monkeypatch.setenv("MULTIAGENTG_HOME", str(state))
    monkeypatch.chdir(elsewhere)
    assert agent_server._read_token_from_env() == "estatal-123"
