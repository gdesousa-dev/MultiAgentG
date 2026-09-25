"""La interfaz es Agent Canvas (vendida), no la del slice 7.

El 2026-09-17 se descartó la UI propia (HTML + JS plano, 278 líneas) y se adoptó
la de AgentServer. Estos tests fijan esa decisión: si alguien vuelve a meter una
interfaz a mano en `src/multiagentg/ui/static`, esto falla.

No requieren Node ni el build: comprueban la resolución de rutas, el contrato del
servidor cuando no hay build, y que el generador del vendor está en su sitio.
"""

from pathlib import Path

import pytest

from multiagentg.presentation import ui

REPO = Path(__file__).resolve().parents[2]


def test_slice7_ui_is_gone():
    """Descartada de verdad: ni ficheros ni carpeta static."""
    assert not (
        REPO / "src" / "multiagentg" / "presentation" / "ui" / "static"
    ).exists()
    leftovers = list(
        (REPO / "src" / "multiagentg" / "presentation" / "ui").glob("*.js")
    ) + list((REPO / "src" / "multiagentg" / "presentation" / "ui").glob("*.html"))
    assert leftovers == [], "la UI propia del slice 7 debería estar borrada"


def test_ui_dir_points_into_the_vendored_build():
    assert ui.ui_dir() == ui.vendored_dir() / ui.BUILD_SUBDIR
    assert ui.vendored_dir().name == "agent-canvas"


def test_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(ui.ENV_UI_DIR, str(tmp_path))
    assert ui.vendored_dir() == tmp_path
    assert ui.ui_dir() == tmp_path / "build"


def test_is_built_follows_index_html(monkeypatch, tmp_path):
    monkeypatch.setenv(ui.ENV_UI_DIR, str(tmp_path))
    assert ui.is_built() is False
    (tmp_path / "build").mkdir()
    assert ui.is_built() is False, "un build/ vacío no es un build servible"
    (tmp_path / "build" / "index.html").write_text("<html></html>")
    assert ui.is_built() is True


def test_build_hint_gives_exact_commands():
    hint = ui.build_hint()
    for fragment in ("npm ci", "npm run build", "vendor/agent-canvas"):
        assert fragment in hint


def test_commands_are_documented_in_one_place():
    assert ui.BUILD_COMMANDS[0] == "cd vendor/agent-canvas"
    assert "npm ci" in ui.BUILD_COMMANDS


def test_server_returns_503_with_hint_when_not_built(monkeypatch, tmp_path):
    """Sin build no se sirve una interfaz a medias: se explica cómo construirla."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.api.server import ServerConfig, create_app

    monkeypatch.setenv(ui.ENV_UI_DIR, str(tmp_path))
    app = create_app(ServerConfig(host="127.0.0.1", port=8083, auth_token="t" * 32))
    if app is None:  # pragma: no cover - sin fastapi no hay app
        pytest.skip("sin fastapi")
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.json()["hint"]


def test_health_anuncia_la_version_del_paquete_y_no_la_del_componente():
    """`/health` y `FastAPI(version=…)` leen `multiagentg.__version__`.

    Hasta hoy llevaban `"6.2.39"` escrito a mano: la versión de origen del
    componente, congelada en `NOTICES.md`. El paquete ya tenía una única
    fuente (`multiagentg/__init__.py` lee los metadatos de la distribución) y el
    servidor era el único sitio que no la usaba, así que cada bump de
    `pyproject.toml` dejaba a `/health` mintiendo. Se comprueba contra
    `__version__` —sea la instalada o el `0+unknown` del taller— y, además, que
    el literal viejo no vuelva a aparecer en el fichero.
    """
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    import multiagentg
    from multiagentg.infrastructure.api.server import ServerConfig, create_app

    app = create_app(ServerConfig(host="127.0.0.1", port=8083, auth_token="t" * 32))
    if app is None:  # pragma: no cover - sin fastapi no hay app
        pytest.skip("sin fastapi")
    assert app.version == multiagentg.__version__
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["version"] == multiagentg.__version__

    server = Path("src/multiagentg/infrastructure/api/server.py").read_text(
        encoding="utf-8"
    )
    assert '"6.2.' not in server, "la versión del servidor no se escribe a mano"


def test_the_server_does_not_import_the_interface_it_serves():
    """La interfaz es presentación: el servidor la **recibe**, no la importa.

    Con el movimiento a capas, el servidor montaba la interfaz importando
    `multiagentg.ui`, que es presentación: un import hacia arriba. Ahora
    `create_app(..., ui=...)` la recibe (ver docs/ARCHITECTURE_LAYERS.md §6), y
    sin ella responde 503 con las órdenes de construcción.
    """
    server = (
        REPO / "src" / "multiagentg" / "infrastructure" / "api" / "server.py"
    ).read_text()
    assert 'ui" / "static"' not in server
    assert "from multiagentg.presentation" not in server, (
        "el servidor no puede importar presentación"
    )
    assert "def create_app(" in server
    assert "ui: UISource | None = None" in server


def test_admin_file_routes_stay_inside_data_dir(tmp_path):
    """Las rutas heredadas de ficheros no salen del data_dir (F-06)."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.api.server import ServerConfig, create_app

    token = "t" * 32
    app = create_app(
        ServerConfig(host="127.0.0.1", port=8083, auth_token=token, data_dir=tmp_path)
    )
    if app is None:  # pragma: no cover - sin fastapi no hay app
        pytest.skip("sin fastapi")
    client = TestClient(app, client=("127.0.0.1", 50000))
    headers = {"Authorization": f"Bearer {token}", "host": "127.0.0.1"}

    response = client.put(
        "/admin/api/file",
        json={"path": "sub/a.txt", "content": "hola"},
        headers=headers,
    )
    assert response.status_code == 200
    assert (tmp_path / "sub" / "a.txt").read_text(encoding="utf-8") == "hola"

    response = client.post(
        "/admin/api/file", json={"path": "sub/a.txt"}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["content"] == "hola"

    response = client.put(
        "/admin/api/file",
        json={"path": "../escape.txt", "content": "x"},
        headers=headers,
    )
    assert response.status_code == 403
    assert not (tmp_path.parent / "escape.txt").exists()

    outside = tmp_path.parent / "fuera.txt"
    response = client.post(
        "/admin/api/file", json={"path": str(outside)}, headers=headers
    )
    assert response.status_code == 403
    assert not outside.exists()

    response = client.post(
        "/admin/api/instruction",
        json={"message": "m", "folder": str(tmp_path.parent)},
        headers=headers,
    )
    assert response.status_code == 403

    response = client.post(
        "/admin/api/instruction", json={"message": "m"}, headers=headers
    )
    assert response.status_code == 200
    assert (tmp_path / "INSTRUCCIONES.md").is_file()
