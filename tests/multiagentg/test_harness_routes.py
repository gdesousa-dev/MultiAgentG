"""The /brain/v1 gateway routes: one pipeline, own auth, session contract.

What is real and what is false, said once: the app, the routes, the router,
the accounting and the auth are the production ones; only the brain behind
`ServidorFalso` (a real HTTP server on loopback that answers the OpenAI chat
shape) or a monkeypatched `LiteLLMTransport.complete` is false, and it says so.

Spec 039 R1, R4, R5 and R6: the new routes share the existing execution
pipeline (hooks, profile, failover, budgets, usage, safe errors exactly once),
keep the vendor's /v1/responses conversation route untouched, authenticate
before validating the body, and treat the harness session header as ephemeral
affinity -- never persisted, logged or echoed.
"""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from multiagentg.application.brain_routing.router import BrainRouter
from multiagentg.application.brain_routing.transport import (
    Completion,
    RequestOptions,
    TextChunk,
)
from multiagentg.domain.clave_api import RESTRINGIDO
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso, ok

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
_TURNO = {"messages": [{"role": "user", "content": "hi"}]}


def _client(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def _write_toml(path, body):
    (path / "brains.toml").write_text(body, encoding="utf-8")


def _two_profiles_toml():
    return (
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n'
        '[[profiles]]\nname = "remoto"\nkind = "openai_compatible"\n'
        'base_url = "https://x.example/v1"\nmodel = "m"\n'
        'band = "B"\napi_key_env = ""\n'
    )


def _un_perfil_toml(url, extra=""):
    return (
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        f'base_url = "{url}"\nmodel = "m"\nband = "A"\napi_key_env = ""\n' + extra
    )


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return create_app(auth_token="t")


# --- R1: models and the shared pipeline ---------------------------------------


def test_brain_models_keeps_the_existing_openai_fields(tmp_path, monkeypatch):
    _write_toml(tmp_path, _two_profiles_toml())
    cliente = _client(_app(tmp_path, monkeypatch))
    nuevo = cliente.get("/brain/v1/models", headers=HEADERS)
    viejo = cliente.get("/v1/models", headers=HEADERS)
    assert nuevo.status_code == 200
    # Mismos campos cuando no hay context_window declarado: la lista del /v1
    # de siempre no cambia y la nueva solo puede añadir lo declarado.
    assert nuevo.json() == viejo.json()


def test_brain_models_adds_context_window_only_when_declared(tmp_path, monkeypatch):
    _write_toml(
        tmp_path,
        'default_profile = "con"\n'
        '[[profiles]]\nname = "con"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "m"\n'
        'band = "A"\napi_key_env = ""\ncontexto_tokens = 32000\n'
        '[[profiles]]\nname = "sin"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "m"\n'
        'band = "A"\napi_key_env = ""\n',
    )
    cliente = _client(_app(tmp_path, monkeypatch))
    datos = {
        m["id"]: m
        for m in cliente.get("/brain/v1/models", headers=HEADERS).json()["data"]
    }
    assert datos["con"]["context_window"] == 32000
    assert "context_window" not in datos["sin"]
    # La lista de siempre no gana el campo: solo la nueva lo publica.
    viejo = {
        m["id"]: m for m in cliente.get("/v1/models", headers=HEADERS).json()["data"]
    }
    assert "context_window" not in viejo["con"]


def test_brain_chat_answers_the_same_as_v1_chat(tmp_path, monkeypatch):
    _write_toml(tmp_path, _two_profiles_toml())
    import litellm

    monkeypatch.setattr(
        litellm,
        "completion",
        lambda **kwargs: {"choices": [{"message": {"content": "hola"}}]},
    )
    cliente = _client(_app(tmp_path, monkeypatch))
    nuevo = cliente.post("/brain/v1/chat/completions", headers=HEADERS, json=_TURNO)
    viejo = cliente.post("/v1/chat/completions", headers=HEADERS, json=_TURNO)
    assert nuevo.status_code == viejo.status_code == 200
    cuerpo_nuevo, cuerpo_viejo = nuevo.json(), viejo.json()
    for cuerpo in (cuerpo_nuevo, cuerpo_viejo):
        cuerpo.pop("id")
        cuerpo.pop("created")
    assert cuerpo_nuevo == cuerpo_viejo
    assert nuevo.headers["x-routed-via"] == viejo.headers["x-routed-via"]


def test_one_router_call_and_one_accounting_entry_per_completion(tmp_path, monkeypatch):
    """R1: the shared pipeline runs hooks/router/accounting exactly once."""
    _write_toml(tmp_path, _two_profiles_toml())
    llamadas = []
    monkeypatch.setattr(
        LiteLLMTransport,
        "complete",
        lambda self, profile, messages, api_key, *, tools=None, options=None: (
            llamadas.append(profile.name)
            or Completion((TextChunk("hola", finish_reason="stop"),))
        ),
    )
    contadas = []
    original = UsoV1.contar

    def contar(self, perfil, modelo, uso=None, precio=None, **kwargs):
        contadas.append(perfil)
        return original(self, perfil, modelo, uso, precio, **kwargs)

    monkeypatch.setattr(UsoV1, "contar", contar)
    cliente = _client(_app(tmp_path, monkeypatch))
    for ruta in ("/v1/chat/completions", "/brain/v1/chat/completions"):
        llamadas.clear()
        contadas.clear()
        assert cliente.post(ruta, headers=HEADERS, json=_TURNO).status_code == 200
        assert llamadas == ["local"], ruta
        assert contadas == ["local"], ruta


def test_unknown_profile_is_a_bounded_404(tmp_path, monkeypatch):
    _write_toml(tmp_path, _two_profiles_toml())
    cliente = _client(_app(tmp_path, monkeypatch))
    respuesta = cliente.post(
        "/brain/v1/chat/completions",
        headers=HEADERS,
        json={"model": "no-existe", **_TURNO},
    )
    assert respuesta.status_code == 404
    assert "no-existe" in respuesta.json()["detail"]


# --- R6: own auth first, loopback, restricted keys ----------------------------


def test_every_brain_route_authenticates_before_the_body(tmp_path, monkeypatch):
    _write_toml(tmp_path, _two_profiles_toml())
    cliente = _client(_app(tmp_path, monkeypatch))
    sin_clave = {"host": "127.0.0.1"}
    assert cliente.get("/brain/v1/models", headers=sin_clave).status_code == 401
    # Cuerpo ilegible a propósito: la credencial se decide antes de mirarlo,
    # así que la respuesta es 401 y no el 422 del esquema. Las rutas de
    # protocolo se suman a esta lista cuando existen (T2, T3).
    for ruta in (
        "/brain/v1/chat/completions",
        "/brain/v1/messages",
        "/brain/v1/responses",
    ):
        respuesta = cliente.post(ruta, headers=sin_clave, content=b"{")
        assert respuesta.status_code == 401, ruta


def test_brain_routes_refuse_non_loopback_and_foreign_origin(tmp_path, monkeypatch):
    _write_toml(tmp_path, _two_profiles_toml())
    app = _app(tmp_path, monkeypatch)
    lejos = TestClient(app, client=("10.0.0.8", 50000))
    assert lejos.get("/brain/v1/models", headers=HEADERS).status_code == 403
    propio = _client(app)
    assert (
        propio.get(
            "/brain/v1/models", headers={**HEADERS, "host": "10.0.0.8"}
        ).status_code
        == 403
    )
    assert (
        propio.get(
            "/brain/v1/models", headers={**HEADERS, "origin": "http://ajeno.test"}
        ).status_code
        == 403
    )


def _clave_de_harness(tmp_path, nombre="harness", **kwargs):
    from multiagentg.infrastructure.cerebros import claves_api

    return claves_api.crear(
        tmp_path,
        nombre,
        kwargs.pop("scope", RESTRINGIDO),
        rutas=kwargs.pop("rutas", ("/brain/v1",)),
        metodos=kwargs.pop("metodos", ("GET", "POST")),
        **kwargs,
    )


def test_a_restricted_brain_key_works_only_on_brain_routes(tmp_path, monkeypatch):
    valor = _clave_de_harness(tmp_path)
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        con_clave = {**HEADERS, "Authorization": f"Bearer {valor}"}
        assert cliente.get("/brain/v1/models", headers=con_clave).status_code == 200
        assert (
            cliente.post(
                "/brain/v1/chat/completions", headers=con_clave, json=_TURNO
            ).status_code
            == 200
        )
        assert (
            cliente.post(
                "/brain/v1/messages", headers=con_clave, json=_ANTHROPIC
            ).status_code
            == 200
        )
        assert (
            cliente.post(
                "/brain/v1/responses", headers=con_clave, json=_CODEX
            ).status_code
            == 200
        )
        # Fuera de su restricción, con la misma clave: 403 de ámbito.
        fuera = cliente.post("/v1/chat/completions", headers=con_clave, json=_TURNO)
        assert fuera.status_code == 403
        # Y el cerebro solo oyó las llamadas que su ámbito permitía.
        assert len(servidor.chats()) == 3


def test_a_revoked_brain_key_is_refused_on_the_next_request(tmp_path, monkeypatch):
    from multiagentg.infrastructure.cerebros import claves_api

    valor = _clave_de_harness(tmp_path)
    _write_toml(tmp_path, _two_profiles_toml())
    cliente = _client(_app(tmp_path, monkeypatch))
    con_clave = {**HEADERS, "Authorization": f"Bearer {valor}"}
    assert cliente.get("/brain/v1/models", headers=con_clave).status_code == 200
    assert claves_api.revocar(tmp_path, "harness") is True
    assert cliente.get("/brain/v1/models", headers=con_clave).status_code == 401


def test_an_expired_brain_key_is_refused(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    valor = _clave_de_harness(tmp_path, caduca_en=ayer)
    _write_toml(tmp_path, _two_profiles_toml())
    cliente = _client(_app(tmp_path, monkeypatch))
    con_clave = {**HEADERS, "Authorization": f"Bearer {valor}"}
    assert cliente.get("/brain/v1/models", headers=con_clave).status_code == 401


# --- R5: the session contract --------------------------------------------------


def _capturar_opciones(tmp_path, monkeypatch):
    vistas = []
    monkeypatch.setattr(
        LiteLLMTransport,
        "complete",
        lambda self, profile, messages, api_key, *, tools=None, options=None: (
            vistas.append(options)
            or Completion((TextChunk("hola", finish_reason="stop"),))
        ),
    )
    _write_toml(tmp_path, _two_profiles_toml())
    return _client(_app(tmp_path, monkeypatch)), vistas


def _sesion_de(cliente, cabeceras):
    respuesta = cliente.post(
        "/brain/v1/chat/completions", headers={**HEADERS, **cabeceras}, json=_TURNO
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta


def test_the_session_header_precedence_is_the_documented_one(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    casos = [
        (
            {
                "x-opencode-session": "opencode-1",
                "x-claude-code-session-id": "claude-1",
                "thread-id": "codex-thread-1",
                "session-id": "codex-session-1",
            },
            "opencode-1",
        ),
        (
            {
                "x-claude-code-session-id": "claude-1",
                "thread-id": "codex-thread-1",
                "session-id": "codex-session-1",
            },
            "claude-1",
        ),
        (
            {"thread-id": "codex-thread-1", "session-id": "codex-session-1"},
            "codex-thread-1",
        ),
        ({"session-id": "codex-session-1"}, "codex-session-1"),
    ]
    for cabeceras, esperada in casos:
        vistas.clear()
        _sesion_de(cliente, cabeceras)
        assert vistas[0].session_id == esperada, cabeceras


def test_the_header_names_are_case_insensitive(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    _sesion_de(cliente, {"X-OpEnCoDe-SeSsIoN": "opencode-1"})
    assert vistas[0].session_id == "opencode-1"


def test_x_client_request_id_is_not_an_identity(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    _sesion_de(cliente, {"x-client-request-id": "req-12345678"})
    # Sin identidad que transportar no se crea una: la llamada es la de siempre.
    assert vistas[0] is None


def test_no_session_header_invents_nothing(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    _sesion_de(cliente, {})
    assert vistas[0] is None


def test_the_valid_session_bounds_are_8_to_128(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    for valor in ("12345678", "a" * 128, "A-b_9" * 5):
        vistas.clear()
        _sesion_de(cliente, {"x-opencode-session": valor})
        assert vistas[0].session_id == valor
    for valor in ("1234567", "a" * 129):
        respuesta = cliente.post(
            "/brain/v1/chat/completions",
            headers={**HEADERS, "x-opencode-session": valor},
            json=_TURNO,
        )
        assert respuesta.status_code == 400, valor


def test_an_invalid_session_is_400_before_any_brain_call(tmp_path, monkeypatch):
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        for valor in ("corta", "con espacio", "punto.", "a" * 129):
            respuesta = cliente.post(
                "/brain/v1/chat/completions",
                headers={**HEADERS, "x-opencode-session": valor},
                json=_TURNO,
            )
            assert respuesta.status_code == 400, valor
        assert servidor.chats() == []


def test_the_session_is_not_echoed_persisted_nor_logged(
    tmp_path, monkeypatch, caplog, capfd
):
    sesion = "sesion-efimera-123"
    # The product's default level, and everything our own loggers say. A DEBUG
    # root level is out of this proof: the library then dumps whole requests.
    caplog.set_level(logging.INFO)
    caplog.set_level(logging.DEBUG, logger="multiagentg")
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        respuesta = cliente.post(
            "/brain/v1/chat/completions",
            headers={**HEADERS, "x-opencode-session": sesion},
            json=_TURNO,
        )
        (peticion,) = servidor.chats()
    assert respuesta.status_code == 200
    # It reached the brain: what follows is not true of a session that was lost.
    assert peticion.cabeceras["x-litellm-session-id"] == sesion
    salida = capfd.readouterr()
    assert sesion not in salida.out + salida.err
    assert all(sesion not in repr(vars(registro)) for registro in caplog.records)
    assert sesion not in caplog.text
    assert sesion not in respuesta.text
    assert sesion not in json.dumps(dict(respuesta.headers))
    for fichero in tmp_path.rglob("*"):
        if fichero.is_file():
            assert sesion not in fichero.read_text(encoding="utf-8", errors="replace")


def test_the_first_present_session_header_decides_never_the_next(tmp_path, monkeypatch):
    """R5: an invalid first header is a 400, not a re-read of the next one."""
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/brain/v1/chat/completions",
        headers={
            **HEADERS,
            "x-opencode-session": "corta",
            "thread-id": "codex-thread-1",
        },
        json=_TURNO,
    )
    assert respuesta.status_code == 400
    assert vistas == []


def test_the_session_reaches_the_responses_route(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/brain/v1/responses",
        headers={**HEADERS, "x-opencode-session": "sesion-de-prueba-1"},
        json=_CODEX,
    )
    assert respuesta.status_code == 200, respuesta.text
    assert vistas[0].session_id == "sesion-de-prueba-1"


def test_v1_chat_ignores_the_harness_session_headers(tmp_path, monkeypatch):
    """The legacy /v1 route does not validate nor forward harness headers."""
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    for valor in ("sesion-de-prueba-1", "corta"):
        vistas.clear()
        respuesta = cliente.post(
            "/v1/chat/completions",
            headers={**HEADERS, "x-opencode-session": valor},
            json=_TURNO,
        )
        assert respuesta.status_code == 200, valor
        assert vistas[0] is None


def test_exactly_one_hook_per_brain_call(tmp_path, monkeypatch):
    """R1: the shared pipeline asks the pre_message hook exactly once."""
    _write_toml(tmp_path, _two_profiles_toml())
    monkeypatch.setattr(
        LiteLLMTransport,
        "complete",
        lambda self, profile, messages, api_key, *, tools=None, options=None: (
            Completion((TextChunk("hola", finish_reason="stop"),), _uso_de_prueba())
        ),
    )
    consultas = []
    original = BrainRouter.comprobar_pre_message

    def comprobar(self, messages, model=None):
        consultas.append(model)
        return original(self, messages, model)

    monkeypatch.setattr(BrainRouter, "comprobar_pre_message", comprobar)
    cliente = _client(_app(tmp_path, monkeypatch))
    respuesta = cliente.post("/brain/v1/messages", headers=HEADERS, json=_ANTHROPIC)
    assert respuesta.status_code == 200, respuesta.text
    assert len(consultas) == 1


def test_a_revoked_brain_key_makes_no_upstream_call(tmp_path, monkeypatch):
    from multiagentg.infrastructure.cerebros import claves_api

    with ServidorFalso() as servidor:
        valor = _clave_de_harness(tmp_path)
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        con_clave = {**HEADERS, "Authorization": f"Bearer {valor}"}
        assert (
            cliente.post(
                "/brain/v1/messages", headers=con_clave, json=_ANTHROPIC
            ).status_code
            == 200
        )
        assert len(servidor.chats()) == 1
        assert claves_api.revocar(tmp_path, "harness") is True
        assert (
            cliente.post(
                "/brain/v1/messages", headers=con_clave, json=_ANTHROPIC
            ).status_code
            == 401
        )
        # La clave muerta no llegó al cerebro.
        assert len(servidor.chats()) == 1


def test_an_expired_brain_key_makes_no_upstream_call(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    with ServidorFalso() as servidor:
        ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        valor = _clave_de_harness(tmp_path, caduca_en=ayer)
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        respuesta = cliente.post(
            "/brain/v1/messages",
            headers={**HEADERS, "Authorization": f"Bearer {valor}"},
            json=_ANTHROPIC,
        )
        assert respuesta.status_code == 401
        assert servidor.chats() == []


# --- stock harness requests get a real answer (audit item 1) ------------------


def test_a_stock_claude_code_request_gets_a_real_answer(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor(
        tmp_path,
        monkeypatch,
        {
            **_ANTHROPIC,
            "metadata": {"user_id": '{"device_id": "abc"}'},
            "output_config": {"effort": "medium"},
        },
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["type"] == "message"
    assert len(chats) == 1


def test_a_stock_codex_request_gets_a_real_answer(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor_codex(
        tmp_path,
        monkeypatch,
        {
            **_CODEX,
            "stream": False,
            "tool_choice": "auto",
            "parallel_tool_calls": True,
            "reasoning": {"summary": "auto"},
            "include": ["reasoning.encrypted_content"],
            "prompt_cache_key": "rollout-1",
            "client_metadata": {"x-codex-turn-metadata": "{}"},
            "input": [
                {
                    "type": "message",
                    "role": "developer",
                    "content": [{"type": "input_text", "text": "eres codex"}],
                },
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "hi"}],
                },
            ],
            "tools": [
                {
                    "type": "function",
                    "name": "exec_command",
                    "description": "corre",
                    "strict": False,
                    "parameters": {"type": "object", "properties": {}},
                },
                {
                    "type": "namespace",
                    "name": "message_user",
                    "description": "pregunta",
                    "tools": [],
                },
            ],
        },
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["object"] == "response"
    assert len(chats) == 1
    # El namespace del cliente no se reenvía al cerebro.
    enviado = json.dumps(chats[0].cuerpo, ensure_ascii=False)
    assert "message_user" not in enviado


# --- R4: the generation options arrive from the body --------------------------


def test_brain_chat_forwards_the_generation_options(tmp_path, monkeypatch):
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/brain/v1/chat/completions",
        headers=HEADERS,
        json={
            **_TURNO,
            "max_tokens": 64,
            "temperature": 0.3,
            "top_p": 0.8,
            "reasoning_effort": "low",
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        },
    )
    assert respuesta.status_code == 200
    opciones = vistas[0]
    assert opciones.max_tokens == 64
    assert opciones.temperature == 0.3
    assert opciones.top_p == 0.8
    assert opciones.reasoning_effort == "low"
    assert opciones.tool_choice == "auto"
    assert opciones.parallel_tool_calls is False


def test_v1_chat_does_not_accept_the_new_options(tmp_path, monkeypatch):
    """R4 names /brain/v1/chat/completions: the legacy /v1 body is unchanged."""
    cliente, vistas = _capturar_opciones(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={**_TURNO, "max_tokens": 64, "temperature": 0.3},
    )
    assert respuesta.status_code == 200
    assert vistas[0] is None


# --- R2: the Anthropic Messages route ----------------------------------------

_ANTHROPIC = {
    "model": "local",
    "max_tokens": 32,
    "messages": [{"role": "user", "content": "hi"}],
}


def _con_servidor(tmp_path, monkeypatch, peticion=_ANTHROPIC, cabeceras=None):
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        respuesta = cliente.post(
            "/brain/v1/messages",
            headers={**HEADERS, **(cabeceras or {})},
            json=peticion,
        )
        return respuesta, servidor.chats()


def test_brain_messages_answers_the_anthropic_shape(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor(tmp_path, monkeypatch)
    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert cuerpo["type"] == "message"
    assert cuerpo["role"] == "assistant"
    assert cuerpo["id"].startswith("msg_")
    assert cuerpo["model"] == "m"
    assert cuerpo["content"] == [{"type": "text", "text": "hola"}]
    assert cuerpo["stop_reason"] == "end_turn"
    assert cuerpo["usage"] == {"input_tokens": 1, "output_tokens": 1}
    assert respuesta.headers["x-routed-via"] == "local/m"
    # Una llamada al cerebro, una petición suya.
    assert len(chats) == 1


def test_brain_messages_streams_the_buffered_event_sequence(tmp_path, monkeypatch):
    respuesta, _chats = _con_servidor(
        tmp_path, monkeypatch, {**_ANTHROPIC, "stream": True}
    )
    assert respuesta.status_code == 200
    assert "text/event-stream" in respuesta.headers["content-type"]
    nombres = [
        linea.removeprefix("event: ")
        for linea in respuesta.text.splitlines()
        if linea.startswith("event: ")
    ]
    assert nombres == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]


def test_brain_messages_refuses_unknown_fields_before_the_brain(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor(
        tmp_path, monkeypatch, {**_ANTHROPIC, "campo-que-no-existe": 1}
    )
    assert respuesta.status_code == 400
    assert chats == []


def test_brain_messages_refuses_malformed_blocks_before_the_brain(
    tmp_path, monkeypatch
):
    respuesta, chats = _con_servidor(
        tmp_path,
        monkeypatch,
        {
            **_ANTHROPIC,
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "thinking", "thinking": "x"}],
                }
            ],
        },
    )
    assert respuesta.status_code == 400
    assert chats == []


def test_brain_messages_validates_the_session_before_the_body(tmp_path, monkeypatch):
    """R2: the safe 400 of an unsupported body comes after the session check."""
    respuesta, chats = _con_servidor(
        tmp_path,
        monkeypatch,
        {"model": "local", "max_tokens": 1, "messages": [], "campo-que-no-existe": 1},
        cabeceras={"x-opencode-session": "corta"},
    )
    assert respuesta.status_code == 400
    assert "sesión" in respuesta.json()["detail"]
    assert chats == []


def test_brain_messages_requires_both_provider_token_counts(tmp_path, monkeypatch):
    """R2: no zero is invented; the 502 comes after the single accounting entry.

    The transport is the false part: it answers one call without reporting any
    usage, which is what a provider that omits it looks like. The accounting is
    the real one, so its single entry is what the test counts.
    """
    monkeypatch.setattr(
        LiteLLMTransport,
        "complete",
        lambda self, profile, messages, api_key, *, tools=None, options=None: (
            Completion((TextChunk("hola", finish_reason="stop"),), None)
        ),
    )
    _write_toml(tmp_path, _two_profiles_toml())
    app = _app(tmp_path, monkeypatch)
    respuesta = _client(app).post(
        "/brain/v1/messages", headers=HEADERS, json=_ANTHROPIC
    )
    assert respuesta.status_code == 502
    assert app.state.uso_v1.totales()["llamadas"] == 1, respuesta.text
    assert "hola" not in respuesta.text


def test_brain_messages_reports_a_capped_output_as_max_tokens(tmp_path, monkeypatch):
    monkeypatch.setattr(
        LiteLLMTransport,
        "complete",
        lambda self, profile, messages, api_key, *, tools=None, options=None: (
            Completion(
                (TextChunk("cortado", finish_reason="length"),), _uso_de_prueba()
            )
        ),
    )
    _write_toml(tmp_path, _two_profiles_toml())
    respuesta = _client(_app(tmp_path, monkeypatch)).post(
        "/brain/v1/messages", headers=HEADERS, json=_ANTHROPIC
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["stop_reason"] == "max_tokens"


def _uso_de_prueba():
    from multiagentg.application.brain_routing.transport import Usage

    return Usage(prompt_tokens=2, completion_tokens=1, total_tokens=3)


# --- R3: the Responses route --------------------------------------------------

_CODEX = {
    "model": "local",
    "input": [
        {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": "hi"}],
        }
    ],
    "store": False,
    "stream": False,
}


def _con_servidor_codex(tmp_path, monkeypatch, peticion=_CODEX, cabeceras=None):
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        respuesta = cliente.post(
            "/brain/v1/responses",
            headers={**HEADERS, **(cabeceras or {})},
            json=peticion,
        )
        return respuesta, servidor.chats()


def test_brain_responses_answers_the_responses_shape(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor_codex(tmp_path, monkeypatch)
    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert cuerpo["object"] == "response"
    assert cuerpo["status"] == "completed"
    assert cuerpo["output"][0]["type"] == "message"
    assert cuerpo["output"][0]["content"][0]["text"] == "hola"
    assert cuerpo["usage"]["input_tokens"] == 1
    assert cuerpo["usage"]["output_tokens"] == 1
    assert cuerpo["usage"]["total_tokens"] == 2
    assert respuesta.headers["x-routed-via"] == "local/m"
    assert len(chats) == 1


def test_brain_responses_streams_the_buffered_event_sequence(tmp_path, monkeypatch):
    respuesta, _chats = _con_servidor_codex(
        tmp_path, monkeypatch, {**_CODEX, "stream": True}
    )
    assert respuesta.status_code == 200
    assert "text/event-stream" in respuesta.headers["content-type"]
    nombres = [
        linea.removeprefix("event: ")
        for linea in respuesta.text.splitlines()
        if linea.startswith("event: ")
    ]
    assert nombres[0] == "response.created"
    assert nombres[-1] == "response.completed"


def test_brain_responses_refuses_store_true_before_the_brain(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor_codex(
        tmp_path, monkeypatch, {**_CODEX, "store": True}
    )
    assert respuesta.status_code == 400
    assert chats == []


def test_brain_responses_refuses_opaque_reasoning_before_the_brain(
    tmp_path, monkeypatch
):
    respuesta, chats = _con_servidor_codex(
        tmp_path,
        monkeypatch,
        {
            **_CODEX,
            "input": [
                {
                    "type": "reasoning",
                    "encrypted_content": "opaco",
                    "summary": [],
                }
            ],
        },
    )
    assert respuesta.status_code == 400
    assert chats == []


def test_brain_responses_refuses_unknown_fields_before_the_brain(tmp_path, monkeypatch):
    respuesta, chats = _con_servidor_codex(
        tmp_path, monkeypatch, {**_CODEX, "campo-que-no-existe": 1}
    )
    assert respuesta.status_code == 400
    assert chats == []


# --- R1: the vendor's /v1/responses keeps its conversation behavior ----------

_SONDA_RESPUESTAS = """
import json
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
token = "t" * 32
app = a.create_app(
    auth_token=token,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
sesion = {"X-Session-API-Key": token}
# El contexto arranca el ciclo de vida del vendor: sin él, su puerta dormida
# contesta 503.
with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as cliente:
    perfil = cliente.post(
        "/api/profiles/modelo",
        headers=sesion,
        json={
            "llm": {
                "model": "openai/falso",
                "base_url": sys.argv[2],
                "api_key": "x",
                "usage_id": "agent",
            },
            "include_secrets": True,
        },
    )
    respuesta = cliente.post(
        "/v1/responses",
        headers={"Authorization": "Bearer " + token},
        json={"model": "openhands_modelo", "input": "pregunta-al-agente"},
    )
    ident = respuesta.headers.get("x-openhands-serverconversation-id")
    conversacion = cliente.get(f"/api/conversations/{ident}", headers=sesion)
    print(
        "SONDA "
        + json.dumps(
            {
                "vendor": a.VENDOR_AVAILABLE,
                "perfil": perfil.status_code,
                "estado": respuesta.status_code,
                "cuerpo": respuesta.json(),
                "conversacion": conversacion.status_code,
                "llamadas_propias": app.state.uso_v1.totales()["llamadas"],
            }
        )
    )
"""


def test_the_vendor_responses_route_still_runs_its_agent_conversation(tmp_path):
    """R1: /brain/v1/responses is ours; /v1/responses keeps being the vendor's.

    It runs in a separate process with vendor/ on the path (the suite has no
    vendor). The model behind the vendored agent is the false part: a loopback
    server. The request must create a vendor conversation, be answered by its
    agent and never enter our pipeline.
    """
    _write_toml(tmp_path, _two_profiles_toml())
    raiz = Path(__file__).resolve().parents[2]
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(raiz / "src"), str(raiz / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(tmp_path)
    entorno["OH_PERSISTENCE_DIR"] = str(tmp_path / "persistencia")
    with ServidorFalso(responder=lambda prompt: ok("respuesta-del-agente")) as servidor:
        resultado = subprocess.run(
            [sys.executable, "-c", _SONDA_RESPUESTAS, str(tmp_path), servidor.url],
            cwd=tmp_path,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        chats = servidor.chats()
    lineas = [s for s in resultado.stdout.splitlines() if s.startswith("SONDA ")]
    assert lineas, resultado.stderr[-4000:]
    datos = json.loads(lineas[-1].removeprefix("SONDA "))
    assert datos["vendor"] is True
    assert datos["perfil"] == 201
    assert datos["estado"] == 200, datos["cuerpo"]
    assert datos["conversacion"] == 200
    assert "respuesta-del-agente" in json.dumps(datos["cuerpo"])
    assert any("pregunta-al-agente" in json.dumps(c.cuerpo) for c in chats)
    assert datos["llamadas_propias"] == 0


# --- audit round 2 ------------------------------------------------------------


def test_a_tool_call_of_one_key_never_reaches_another(tmp_path, monkeypatch):
    clave_a = _clave_de_harness(tmp_path, "a")
    clave_b = _clave_de_harness(tmp_path, "b")
    llamada: dict[str, object] = {
        "id": "call-de-a",
        "type": "function",
        "function": {
            "name": "herramienta_de_a",
            "arguments": '{"dato": "secreto-de-a"}',
        },
    }

    def responder(prompt):
        return Respuesta(tool_calls=(llamada,)) if prompt == "de-a" else ok("hola")

    salida = {
        "type": "function_call_output",
        "call_id": "call-de-a",
        "output": "ok",
    }
    with ServidorFalso(responder=responder) as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))

        def pedir(clave, entrada):
            return cliente.post(
                "/brain/v1/responses",
                headers={**HEADERS, "Authorization": f"Bearer {clave}"},
                json={**_CODEX, "input": entrada},
            )

        de_a = pedir(clave_a, "de-a")
        assert de_a.status_code == 200, de_a.text
        assert "secreto-de-a" in de_a.text
        # B knows the call id and nothing else: refused, no brain call.
        assert pedir(clave_b, [salida]).status_code == 400
        assert len(servidor.chats()) == 1
        # B replays its own call under the same id: only its own travels.
        propia = {
            "type": "function_call",
            "call_id": "call-de-a",
            "name": "herramienta_de_b",
            "arguments": "{}",
        }
        historial = _CODEX["input"]
        assert isinstance(historial, list)
        de_b = pedir(clave_b, [*historial, propia, salida])
        assert de_b.status_code == 200, de_b.text
        enviado = json.dumps(servidor.chats()[-1].cuerpo)
    assert "herramienta_de_b" in enviado
    assert "herramienta_de_a" not in enviado
    assert "secreto-de-a" not in enviado


def test_the_anthropic_hints_never_reach_the_brain(tmp_path, monkeypatch):
    vistas = []
    original = LiteLLMTransport.complete

    def anotar(self, profile, messages, api_key, *, tools=None, options=None):
        vistas.append(options)
        return original(self, profile, messages, api_key, tools=tools, options=options)

    monkeypatch.setattr(LiteLLMTransport, "complete", anotar)
    con_pistas = {
        **_ANTHROPIC,
        "metadata": {"user_id": "usuario-marca"},
        "output_config": {"effort": "xhigh"},
    }
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        cliente = _client(_app(tmp_path, monkeypatch))
        for cuerpo in (con_pistas, _ANTHROPIC):
            respuesta = cliente.post("/brain/v1/messages", headers=HEADERS, json=cuerpo)
            assert respuesta.status_code == 200, respuesta.text
        con, sin = servidor.chats()
    assert con.cuerpo == sin.cuerpo
    assert "usuario-marca" not in json.dumps(con.cuerpo) + json.dumps(con.cabeceras)
    assert vistas == [RequestOptions(max_tokens=32)] * 2


_ENORME = "z" * 100_000


@pytest.mark.parametrize(
    ("ruta", "peticion"),
    [
        ("messages", {**_ANTHROPIC, _ENORME: 1}),
        ("messages", {**_ANTHROPIC, **{f"campo{n}": 1 for n in range(2000)}}),
        (
            "messages",
            {
                **_ANTHROPIC,
                "messages": [{"role": "user", "content": [{"type": _ENORME}]}],
            },
        ),
        ("messages", {**_ANTHROPIC, "model": _ENORME}),
        ("responses", {**_CODEX, _ENORME: 1}),
        ("responses", {**_CODEX, "input": [{"type": _ENORME}]}),
        ("responses", {**_CODEX, "client_metadata": {_ENORME: 1}}),
        ("responses", {**_CODEX, "model": _ENORME}),
        ("chat/completions", {**_TURNO, "model": _ENORME}),
        ("chat/completions", {"messages": _ENORME}),
        ("chat/completions", {**_TURNO, "temperature": _ENORME}),
    ],
)
def test_no_refusal_repeats_an_unbounded_caller_value(
    tmp_path, monkeypatch, ruta, peticion
):
    _write_toml(tmp_path, _two_profiles_toml())
    respuesta = _client(_app(tmp_path, monkeypatch)).post(
        f"/brain/v1/{ruta}", headers=HEADERS, json=peticion
    )
    assert respuesta.status_code in (400, 404, 422)
    assert len(respuesta.content) < 8000


class _OtroTipo(BaseModel):
    campo: int


def _rechazar(*args, **kwargs):
    _OtroTipo.model_validate({"campo": "contenido-del-modelo"})


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("ruta", "peticion", "tipo"),
    [
        (
            "messages",
            _ANTHROPIC,
            "litellm.types.llms.anthropic.AnthropicResponse",
        ),
        ("responses", _CODEX, "openai.types.responses.Response"),
    ],
)
def test_an_invalid_answer_is_a_safe_502(
    tmp_path, monkeypatch, ruta, peticion, tipo, stream
):
    monkeypatch.setattr(f"{tipo}.model_validate", _rechazar)
    with ServidorFalso() as servidor:
        _write_toml(tmp_path, _un_perfil_toml(servidor.url))
        respuesta = _client(_app(tmp_path, monkeypatch)).post(
            f"/brain/v1/{ruta}",
            headers=HEADERS,
            json={**peticion, "stream": stream},
        )
    assert respuesta.status_code == 502, respuesta.text
    assert "contenido-del-modelo" not in respuesta.text
