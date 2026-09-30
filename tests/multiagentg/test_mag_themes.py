"""Temas por capas: built-in, usuario (state) y proyecto registrado."""

from multiagentg.infrastructure.agent_server.agent_server import create_app


def _client(app):
    from fastapi.testclient import TestClient

    return TestClient(app, client=("127.0.0.1", 50000))


HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def test_temas_built_in_siempre(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).get("/api/themes", headers=HEADERS)
    assert body.status_code == 200
    nombres = [t["name"] for t in body.json()["themes"]]
    assert "mag-claro" in nombres and "openhands-neutral" in nombres
    assert all(t["origen"] == "built-in" for t in body.json()["themes"])


def test_tema_usuario_y_proyecto_se_acumulan(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "themes").mkdir()
    (tmp_path / "themes" / "mio.json").write_text(
        '{"name": "mio", "vars": {"--oh-color-primary": "#ff0000"}}',
        encoding="utf-8",
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    (repo / ".mag-themes").mkdir()
    (repo / ".mag-themes" / "repo.json").write_text(
        '{"name": "rtema", "vars": {}}', encoding="utf-8"
    )
    client = _client(create_app(auth_token="t"))
    client.post(
        "/api/projects", headers=HEADERS, json={"name": "demo", "path": str(repo)}
    )
    body = client.get(
        "/api/themes", headers=HEADERS, params={"project": "demo"}
    ).json()["themes"]
    por_nombre = {t["name"]: t["origen"] for t in body}
    assert por_nombre["mio"] == "usuario"
    assert por_nombre["rtema"] == "proyecto"


def test_tema_malo_no_tumba_lista(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "themes").mkdir()
    (tmp_path / "themes" / "roto.json").write_text("{no json", encoding="utf-8")
    body = (
        _client(create_app(auth_token="t"))
        .get("/api/themes", headers=HEADERS)
        .json()["themes"]
    )
    assert all(t["name"] != "roto" for t in body)
