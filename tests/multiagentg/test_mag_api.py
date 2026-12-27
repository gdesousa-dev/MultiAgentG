"""APIs mag para la UI: prefs, hooks, projects y worktrees."""

import io

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def _client(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def test_prefs_defaults_y_guardado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    base = client.get("/api/prefs", headers=HEADERS)
    assert base.status_code == 200
    assert base.json()["appearance"]["theme"] == "dark"
    guarda = client.put(
        "/api/prefs", headers=HEADERS, json={"appearance": {"theme": "light"}}
    )
    assert guarda.status_code == 200
    assert guarda.json()["appearance"]["theme"] == "light"
    assert (
        client.get("/api/prefs", headers=HEADERS).json()["appearance"]["theme"]
        == "light"
    )


def test_prefs_clave_desconocida_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).put(
        "/api/prefs", headers=HEADERS, json={"invento": {"x": 1}}
    )
    assert body.status_code == 400


def test_prefs_shortcuts_ida_y_vuelta(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    base = client.get("/api/prefs", headers=HEADERS).json()
    assert base["shortcuts"]["toggle_theme"] == "ctrl+shift+l"
    guarda = client.put(
        "/api/prefs",
        headers=HEADERS,
        json={"shortcuts": {"toggle_theme": "alt+l"}},
    )
    assert guarda.status_code == 200
    assert guarda.json()["shortcuts"]["toggle_theme"] == "alt+l"


def test_modos_defecto_y_cambio(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    base = client.get("/api/modos", headers=HEADERS)
    assert base.status_code == 200
    assert base.json() == {
        "agent": "build",
        "permission": "preguntar",
        "puede_ejecutar": True,
        "politica_vendor": "AlwaysConfirm",
    }
    cambia = client.put(
        "/api/modos",
        headers=HEADERS,
        json={"agent": "plan", "permission": "bypass"},
    )
    assert cambia.status_code == 200
    assert cambia.json() == {"agent": "plan", "permission": "bypass"}
    assert client.get("/api/modos", headers=HEADERS).json()["puede_ejecutar"] is False


def test_modos_malo_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).put(
        "/api/modos", headers=HEADERS, json={"agent": "turbo"}
    )
    assert body.status_code == 400


def test_permisos_defecto_y_guardado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    base = client.get("/api/permisos", headers=HEADERS)
    assert base.status_code == 200
    reglas = base.json()["reglas"]
    assert any(
        r["herramienta"] == "bash"
        and r["patron"] == "rm *"
        and r["veredicto"] == "deny"
        for r in reglas
    )
    nuevas = [
        {"herramienta": "bash", "patron": "*", "veredicto": "ask"},
        {"herramienta": "bash", "patron": "winget install *", "veredicto": "allow"},
    ]
    guarda = client.put("/api/permisos", headers=HEADERS, json=nuevas)
    assert guarda.status_code == 200
    assert guarda.json()["reglas"] == nuevas


def test_permisos_veredicto_malo_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).put(
        "/api/permisos",
        headers=HEADERS,
        json=[{"herramienta": "bash", "patron": "*", "veredicto": "quizas"}],
    )
    assert body.status_code == 400


def test_api_comandos_lista_init_y_custom(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "comandos").mkdir()
    (tmp_path / "comandos" / "eco.md").write_text("Repite", encoding="utf-8")
    body = _client(create_app(auth_token="t")).get("/api/comandos", headers=HEADERS)
    assert body.status_code == 200
    assert body.json() == {"comandos": ["init", "eco"]}


def _repo_git(destino):
    import subprocess

    destino.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=destino, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=destino, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=destino, check=True)
    (destino / "a.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=destino, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=destino, check=True, capture_output=True
    )


def test_api_deshacer_foto_lista_y_volver(tmp_path, monkeypatch):
    _repo_git(tmp_path / "proj")
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    assert (
        client.post(
            "/api/projects",
            headers=HEADERS,
            json={"name": "demo", "path": str(tmp_path / "proj")},
        ).status_code
        == 200
    )
    (tmp_path / "proj" / "a.txt").write_text("cambio\n", encoding="utf-8")
    foto = client.post(
        "/api/deshacer/foto",
        headers=HEADERS,
        json={"project": "demo", "mensaje": "t1"},
    )
    assert foto.status_code == 200
    assert foto.json()["ref"].startswith("stash@{")
    lista = client.get(
        "/api/deshacer", headers=HEADERS, params={"project": "demo"}
    ).json()["instantaneas"]
    assert any(i["mensaje"] == "t1" for i in lista)
    (tmp_path / "proj" / "a.txt").write_text("roto\n", encoding="utf-8")
    volver = client.post(
        "/api/deshacer/volver",
        headers=HEADERS,
        json={"project": "demo", "ref": "stash@{0}"},
    )
    assert volver.status_code == 200
    assert (tmp_path / "proj" / "a.txt").read_text(encoding="utf-8") == "cambio\n"


def test_api_deshacer_proyecto_fantasma_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).get(
        "/api/deshacer", headers=HEADERS, params={"project": "nadie"}
    )
    assert body.status_code == 400


def test_hooks_lista_y_toggle(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    lista = client.get("/api/hooks", headers=HEADERS)
    assert lista.status_code == 200
    nombres = [h["name"] for h in lista.json()["hooks"]]
    assert "pre_tool" in nombres and "post_tool" in nombres
    cambia = client.patch("/api/hooks/pre_tool", headers=HEADERS, json={"mode": "deny"})
    assert cambia.status_code == 200
    assert cambia.json()["mode"] == "deny"
    assert (
        client.get("/api/hooks", headers=HEADERS).json()["hooks"][0]["mode"] == "deny"
    )


def test_hooks_modo_malo_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    body = _client(create_app(auth_token="t")).patch(
        "/api/hooks/pre_tool", headers=HEADERS, json={"mode": "raro"}
    )
    assert body.status_code == 400


def test_projects_y_worktrees(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "a.txt").write_text("hola\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=repo, check=True, capture_output=True
    )
    client = _client(create_app(auth_token="t"))
    alta = client.post(
        "/api/projects", headers=HEADERS, json={"name": "demo", "path": str(repo)}
    )
    assert alta.status_code == 200
    assert (
        client.get("/api/projects", headers=HEADERS).json()["projects"][0]["name"]
        == "demo"
    )
    crea = client.post(
        "/api/worktrees", headers=HEADERS, json={"project": "demo", "branch": "wt-1"}
    )
    assert crea.status_code == 200
    assert "wt-1" in crea.json()["path"]
    lista = client.get("/api/worktrees", headers=HEADERS, params={"project": "demo"})
    assert lista.status_code == 200
    assert any("wt-1" in w["path"] for w in lista.json()["worktrees"])
    borra = client.delete(
        "/api/worktrees/wt-1", headers=HEADERS, params={"project": "demo"}
    )
    assert borra.status_code == 200


def test_api_logs_cola_vacia_y_con_contenido(tmp_path, monkeypatch):
    from multiagentg.infrastructure.logs import bitacora

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    client = _client(create_app(auth_token="t"))
    assert client.get("/api/logs", headers=HEADERS).json() == {"tail": ""}
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "arranque-ok")
    assert "arranque-ok" in client.get("/api/logs", headers=HEADERS).json()["tail"]


def test_api_diagnostico_es_zip_con_manifiesto(tmp_path, monkeypatch):
    import zipfile
    from types import SimpleNamespace

    from multiagentg.infrastructure.agent_server import diagnostics_sources
    from multiagentg.infrastructure.logs import bitacora

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(diagnostics_sources, "environment", dict)
    (tmp_path / "prefs.toml").write_text(
        "[diagnostics]\nenabled = true\n", encoding="utf-8"
    )
    run = bitacora.iniciar(tmp_path)
    bitacora.escribir(run, "server", "hola")
    app = create_app(auth_token="t")
    app.state.conversation_service = SimpleNamespace(_event_services={})
    body = _client(app).get("/api/diagnostico", headers=HEADERS)
    assert body.status_code == 200
    assert body.headers["content-type"] == "application/zip"
    nombres = zipfile.ZipFile(io.BytesIO(body.content)).namelist()
    assert "manifest.json" in nombres


CONVERSACION = "0f4a1c2e-7b3d-4e5f-9a01-2b3c4d5e6f70"


def _evento(evento_id: str, texto: str, origen: str, tiempo: str) -> dict:
    """Un evento como lo persiste el servidor vendido (`MessageEvent`)."""
    return {
        "kind": "MessageEvent",
        "id": evento_id,
        "timestamp": tiempo,
        "source": origen,
        "llm_message": {
            "role": "user" if origen == "user" else "assistant",
            "content": [{"type": "text", "text": texto}],
        },
        "activated_skills": [],
        "extended_content": [],
    }


def _conversacion(tmp_path, cid=CONVERSACION) -> None:
    """Una conversación persistida: `<estado>/conversations/<id>/events/*.json`."""
    import json

    carpeta = tmp_path / "conversations" / cid / "events"
    carpeta.mkdir(parents=True)
    # El id de un evento persistido es hex con guiones: es lo que admite el
    # nombre del fichero (`event-NNNNN-<id>.json`).
    eventos = [
        _evento(
            "a1b2c3d4-0000-0000-0000-000000000001",
            "hola",
            "user",
            "2026-10-29T10:00:00.000000",
        ),
        _evento(
            "a1b2c3d4-0000-0000-0000-000000000002",
            "listo",
            "agent",
            "2026-10-29T10:00:01.000000",
        ),
    ]
    for indice, evento in enumerate(eventos, start=1):
        ruta = carpeta / f"event-{indice:05d}-{evento['id']}.json"
        ruta.write_text(json.dumps(evento), encoding="utf-8")
    # Lo que NO es un evento, en la misma carpeta: el cerrojo y el marcador de
    # longitud del log del vendor.
    (carpeta / ".eventlog.lock").write_text("", encoding="utf-8")
    (carpeta / ".eventlog-len-2.marker").write_text("", encoding="utf-8")


def test_transcripcion_devuelve_la_de_la_conversacion(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _conversacion(tmp_path)
    body = _client(create_app(auth_token="t")).get(
        f"/api/conversaciones/{CONVERSACION}/transcripcion", headers=HEADERS
    )
    assert body.status_code == 200
    pagina = body.json()
    # La página que consume la interfaz: `items` y `next_page_id`.
    assert pagina["next_page_id"] is None
    assert [e["id"] for e in pagina["items"]] == [
        "a1b2c3d4-0000-0000-0000-000000000001",
        "a1b2c3d4-0000-0000-0000-000000000002",
    ]
    assert [e["source"] for e in pagina["items"]] == ["user", "agent"]
    textos = [e["llm_message"]["content"][0]["text"] for e in pagina["items"]]
    assert textos == ["hola", "listo"]


def test_transcripcion_ordena_los_eventos_por_indice(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    carpeta = tmp_path / "conversations" / CONVERSACION / "events"
    carpeta.mkdir(parents=True)
    # El nombre se rellena a 5 dígitos pero no se corta: a partir de 100000 el
    # orden alfabético ya no es el del log.
    for indice, texto in ((99999, "antes"), (100000, "después")):
        ruta = carpeta / f"event-{indice}-{'f' * 12}-{indice:012d}.json"
        ruta.write_text(
            json.dumps(_evento(f"{indice:012d}", texto, "user", "t")),
            encoding="utf-8",
        )
    body = _client(create_app(auth_token="t")).get(
        f"/api/conversaciones/{CONVERSACION}/transcripcion", headers=HEADERS
    )
    assert body.status_code == 200
    assert [e["id"] for e in body.json()["items"]] == ["000000099999", "000000100000"]


def test_transcripcion_de_conversacion_desconocida_es_404(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _conversacion(tmp_path)
    otra = "11111111-2222-3333-4444-555555555555"
    body = _client(create_app(auth_token="t")).get(
        f"/api/conversaciones/{otra}/transcripcion", headers=HEADERS
    )
    assert body.status_code == 404
    assert body.json()["detail"]


def test_transcripcion_con_id_que_no_es_uuid_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _conversacion(tmp_path)
    # Un id que no es un UUID no nombra ninguna conversación: se rechaza antes
    # de tocar el disco, con el mismo 400 de los demás campos inválidos. Un
    # `..` disfrazado tampoco es un id.
    body = _client(create_app(auth_token="t")).get(
        "/api/conversaciones/%2e%2e/transcripcion", headers=HEADERS
    )
    assert body.status_code == 400
    assert "conversaci" in body.json()["detail"]
    body = _client(create_app(auth_token="t")).get(
        "/api/conversaciones/no-es-un-uuid/transcripcion", headers=HEADERS
    )
    assert body.status_code == 400


def test_transcripcion_exige_el_bearer(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _conversacion(tmp_path)
    body = _client(create_app(auth_token="t")).get(
        f"/api/conversaciones/{CONVERSACION}/transcripcion",
        headers={"host": "127.0.0.1"},
    )
    assert body.status_code == 401
