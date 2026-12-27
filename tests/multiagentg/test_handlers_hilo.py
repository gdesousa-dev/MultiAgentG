"""Los handlers async no ejecutan trabajo bloqueante en el bucle de eventos (P-033).

Un `async def` que llama a código síncrono (LLM, red, git, el KDF de la
bóveda) congela todo el servidor mientras dura. Aquí cada ruta cuyo handler
toca uno de esos puntos se prueba igual: se sustituye la función bloqueante
por un doble que anota si en SU hilo hay un bucle de eventos corriendo. En el
hilo del bucle lo hay; en un hilo de trabajo no. No depende de tiempos.
"""

import asyncio
import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from multiagentg.application.brain_routing.transport import Completion, TextChunk
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.agent_server.agent_server import create_app

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}

_BRAINS = (
    'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
    'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
    'band = "A"\napi_key_env = ""\n'
)


def _en_el_bucle() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _chat(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    (tmp_path / "brains.toml").write_text(_BRAINS, encoding="utf-8")

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        marca()
        return Completion((TextChunk("hola"),))

    monkeypatch.setattr(LiteLLMTransport, "complete", complete)
    return (
        "post",
        "/v1/chat/completions",
        {"json": {"messages": [{"role": "user", "content": "hi"}]}},
    )


def _brains_connect(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.brain_discovery import discovery

    def vivo(*args, **kwargs):
        marca()
        return ["m1"]

    monkeypatch.setattr(discovery, "vivo", vivo)
    return (
        "post",
        "/api/brains/connect",
        {
            "json": {
                "name": "nuevo",
                "base_url": "http://127.0.0.1:1/v1",
                "kind": "local",
            }
        },
    )


def _boveda_crear(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.boveda import boveda

    monkeypatch.setattr(boveda, "crear_maestra", lambda *a, **k: marca())
    return "post", "/api/boveda/crear", {"json": {"clave": "maestra-larga-1"}}


def _boveda_desbloquear(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.boveda import boveda

    def desbloquear(*args, **kwargs):
        marca()
        return b"clave"

    monkeypatch.setattr(boveda, "desbloquear", desbloquear)
    return "post", "/api/boveda/desbloquear", {"json": {"clave": "maestra-larga-1"}}


def _github_iniciar(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.github import dispositivo

    def iniciar(*args, **kwargs):
        marca()
        return {"device_code": "d"}

    monkeypatch.setattr(dispositivo, "iniciar", iniciar)
    return "post", "/api/github/iniciar", {"json": {"client_id": "abc"}}


def _github_sondear(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.github import dispositivo

    def sondear(*args, **kwargs):
        marca()

    monkeypatch.setattr(mag_api, "boveda_clave_activa", lambda estado: b"clave")
    monkeypatch.setattr(dispositivo, "sondear", sondear)
    return (
        "post",
        "/api/github/sondear",
        {"json": {"client_id": "abc", "device_code": "d"}},
    )


def _investigar(monkeypatch, tmp_path, marca):
    # El paquete reexporta la función con el mismo nombre que el módulo.
    modulo = importlib.import_module("multiagentg.infrastructure.web.investigar")

    def buscar(*args, **kwargs):
        marca()
        return []

    monkeypatch.setattr(modulo, "investigar", buscar)
    return "post", "/api/investigar", {"json": {"consulta": "hola"}}


def _actualizaciones(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure import actualizar

    def comprobar(*args, **kwargs):
        marca()
        return {"hay": False}

    monkeypatch.setattr(actualizar, "comprobar", comprobar)
    return "get", "/api/actualizaciones", {}


def _worktrees_get(monkeypatch, tmp_path, marca):
    def listar(*args, **kwargs):
        marca()
        return []

    monkeypatch.setattr(mag_api, "listar_worktrees", listar)
    return "get", "/api/worktrees", {"params": {"project": "p"}}


def _worktrees_post(monkeypatch, tmp_path, marca):
    def crear(*args, **kwargs):
        marca()
        return {"path": "p", "branch": "b"}

    monkeypatch.setattr(mag_api, "crear_worktree", crear)
    return "post", "/api/worktrees", {"json": {"project": "p", "branch": "b"}}


def _worktrees_delete(monkeypatch, tmp_path, marca):
    def borrar(*args, **kwargs):
        marca()
        return {"removed": True}

    monkeypatch.setattr(mag_api, "borrar_worktree", borrar)
    return "delete", "/api/worktrees/b", {"params": {"project": "p"}}


def _deshacer_lista(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure import ops_historial

    def lista(repo):
        marca()
        return []

    monkeypatch.setattr(mag_api, "_repo_de", lambda proyecto: Path("r"))
    monkeypatch.setattr(ops_historial, "lista", lista)
    return "get", "/api/deshacer", {"params": {"project": "p"}}


def _deshacer_foto(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure import ops_historial

    def instantanea(repo, mensaje="turno"):
        marca()
        return "stash@{0}"

    monkeypatch.setattr(mag_api, "_repo_de", lambda proyecto: Path("r"))
    monkeypatch.setattr(ops_historial, "instantanea", instantanea)
    return "post", "/api/deshacer/foto", {"json": {"project": "p"}}


def _deshacer_volver(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure import ops_historial

    def deshacer(repo, ref="stash@{0}"):
        marca()
        return ref

    monkeypatch.setattr(mag_api, "_repo_de", lambda proyecto: Path("r"))
    monkeypatch.setattr(ops_historial, "deshacer", deshacer)
    return "post", "/api/deshacer/volver", {"json": {"project": "p"}}


def _diagnostico(monkeypatch, tmp_path, marca):
    from multiagentg.infrastructure.agent_server import diagnostics_route
    from multiagentg.infrastructure.logs import bitacora

    def paquete(base):
        marca()
        return b"PK"

    monkeypatch.setattr(bitacora, "paquete", paquete)
    monkeypatch.setattr(diagnostics_route, "admit", lambda app, **kwargs: None)
    return "get", "/api/diagnostico", {}


CASOS = {
    "v1_chat": _chat,
    "brains_connect": _brains_connect,
    "boveda_crear": _boveda_crear,
    "boveda_desbloquear": _boveda_desbloquear,
    "github_iniciar": _github_iniciar,
    "github_sondear": _github_sondear,
    "investigar": _investigar,
    "actualizaciones": _actualizaciones,
    "worktrees_get": _worktrees_get,
    "worktrees_post": _worktrees_post,
    "worktrees_delete": _worktrees_delete,
    "deshacer_lista": _deshacer_lista,
    "deshacer_foto": _deshacer_foto,
    "deshacer_volver": _deshacer_volver,
    "diagnostico": _diagnostico,
}


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_el_trabajo_bloqueante_no_corre_en_el_bucle(caso, tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    vistos: list[bool] = []
    metodo, ruta, extra = CASOS[caso](
        monkeypatch, tmp_path, lambda: vistos.append(_en_el_bucle())
    )
    cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
    respuesta = getattr(cliente, metodo)(ruta, headers=HEADERS, **extra)
    assert respuesta.status_code == 200, respuesta.text
    assert vistos == [False], "la función bloqueante corrió en el bucle de eventos"


def test_el_llm_no_ocupa_el_pool_de_las_demas_rutas(monkeypatch, tmp_path):
    """P-057: las llamadas al LLM van a su propio pool de hilos.

    Duran hasta `timeout_s` (300 s por defecto) y el pool por defecto de
    asyncio es de `min(32, cpu + 4)` hilos: medido con 4 CPU, el noveno chat
    simultáneo de 2 s tardó 4,03 s, y mientras tanto la bóveda, git o el
    diagnóstico, que usan ese mismo pool, esperan detrás.
    """
    import threading

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    hilos: list[str] = []
    metodo, ruta, kwargs = _chat(
        monkeypatch, tmp_path, lambda: hilos.append(threading.current_thread().name)
    )
    cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
    respuesta = getattr(cliente, metodo)(ruta, headers=HEADERS, **kwargs)
    assert respuesta.status_code == 200, respuesta.text
    assert len(hilos) == 1
    assert hilos[0].startswith("mag-llm"), hilos
