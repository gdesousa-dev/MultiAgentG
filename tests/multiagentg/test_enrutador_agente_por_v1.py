"""El agente pasa por `/v1` de mag: failover, contabilidad y tope (P-053).

Decisión del owner: «pasar el agente por /v1 de mag ... Todas las llamadas del
agente deben pasar por /v1, centralizando encaminamiento, failover, contabilidad
y limites presupuestarios». Aquí se prueba esa decisión en dos niveles, los dos
de verdad:

- lo que se siembra en el vendor: el perfil LLM apunta a
  `http://127.0.0.1:<puerto>/v1`, lleva el token de sesión, los topes del
  cerebro y cero reintentos (los reintentos son del router, no del cliente);
- lo que viaja por la red: la llamada del agente, con el cliente LiteLLM del
  vendor por debajo (`model`, `api_base`, `api_key`, sin reintentos), contra
  servidores falsos de verdad, uno por cerebro, pasando por nuestro `/v1`.

La contabilidad es de llamadas contestadas por perfil y el tope, también: desde
P-115 el transporte además devuelve el `usage` del proveedor, así que el dinero
se mide allí donde un perfil declara su precio (los tokens y el dinero de cada
llamada están en `test_p115_uso_y_dinero.py`). Ninguno de los dos perfiles de
aquí declara precio, así que esta contabilidad es de llamadas.
"""

import json
import threading
from contextlib import contextmanager
from dataclasses import replace

from fastapi.testclient import TestClient

from multiagentg.domain.brain import BrainModel, BrainProfile
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.llm_agente import (
    llm_del_perfil,
    llm_enrutado,
)
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso, puerto_libre

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
TOKEN = "t"


def _perfil(**cambios) -> BrainProfile:
    base = BrainProfile(
        name="ollama",
        kind="local",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen3:8b",
        band="A",
        api_key_env="",
        models=(BrainModel("qwen3:8b", True, "active", "vivo"),),
        timeout_s=120.0,
        max_tokens=2048,
    )
    return replace(base, **cambios)


def _estado(tmp_path, monkeypatch):
    """Un estado aislado con su `brains.toml` de dos cerebros de la misma banda."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    return tmp_path


def _toml(primero: str, segundo: str, banda: str = "A") -> str:
    return (
        'default_profile = "uno"\n'
        '[[profiles]]\nname = "uno"\nkind = "local"\n'
        f'base_url = "{primero}"\nmodel = "m-uno"\n'
        f'band = "{banda}"\napi_key_env = ""\n'
        '[[profiles]]\nname = "dos"\nkind = "local"\n'
        f'base_url = "{segundo}"\nmodel = "m-dos"\n'
        f'band = "{banda}"\napi_key_env = ""\n'
    )


def _cliente(app):
    # TestClient finge ser 127.0.0.1: sin esto `scope["client"]` es "testclient"
    # y la auth nuestra (loopback de verdad) da 403 siempre.
    return TestClient(app, client=("127.0.0.1", 50000))


def _chat(cliente, cuerpo):
    return cliente.post("/v1/chat/completions", headers=HEADERS, json=cuerpo)


#: Un turno cualquiera: el mensaje que manda el agente (el servidor falso lee el
#: último `content`).
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}


# ------------------------------------------------------------------ perfil


def test_el_perfil_enrutado_apunta_a_v1_de_mag_y_lleva_su_token():
    llm = llm_enrutado(_perfil(), puerto=8082, token=TOKEN)
    # LiteLLM exige proveedor: el perfil se nombra `openai/<perfil>`, que es lo
    # que `/v1` tiene que resolver.
    assert llm["model"] == "openai/ollama"
    assert llm["base_url"] == "http://127.0.0.1:8082/v1"
    assert llm["api_key"] == TOKEN
    # Los topes del cerebro siguen limitando al agente.
    assert llm["max_output_tokens"] == 2048
    assert llm["timeout"] == 120
    # Los reintentos son del router: cinco reintentos por capa era el problema
    # que P-053 anotó (los de nuestro transporte ya son cero).
    assert llm["num_retries"] == 0


def test_el_modelo_elegido_viaja_en_el_nombre_enrutado():
    """Elegir un modelo del cerebro no se pierde: viaja como `<perfil>/<modelo>`."""
    llm = llm_enrutado(_perfil(), puerto=8082, token=TOKEN, modelo="llama3.2:3b")
    assert llm["model"] == "openai/ollama/llama3.2:3b"


def test_el_perfil_directo_de_siempre_no_cambia():
    """Sin puerto propio (app sin `mag server`) el perfil es el de siempre."""
    llm = llm_del_perfil(_perfil())
    assert llm["base_url"] == "http://127.0.0.1:11434/v1"
    assert llm["model"] == "openai/qwen3:8b"


# ------------------------------------------------------------------ /v1


def test_v1_entiende_el_modelo_con_prefijo_que_usa_el_agente(tmp_path, monkeypatch):
    """El LLM del agente nombra al perfil `openai/<perfil>`; `/v1` lo resuelve.

    Un 404 aquí diría que el nombre con el que llama el agente no es el que
    `/v1` conoce, y la conversación se quedaría sin cerebro.
    """
    estado = _estado(tmp_path, monkeypatch)
    with ServidorFalso(responder=lambda prompt: Respuesta(texto="hola")) as vivo:
        (estado / "brains.toml").write_text(
            _toml(vivo.url, "http://127.0.0.1:9/v1"), encoding="utf-8"
        )
        cliente = _cliente(create_app(auth_token=TOKEN))
        r = _chat(
            cliente,
            {
                "model": "openai/uno",
                **_TURNO,
            },
        )
    assert r.status_code == 200, r.text
    assert r.headers["x-routed-via"] == "uno/m-uno"


def test_el_modelo_del_cerebro_elegido_llega_al_cerebro(tmp_path, monkeypatch):
    """`openai/<perfil>/<modelo>` pide ese modelo del perfil, no el suyo."""
    estado = _estado(tmp_path, monkeypatch)
    with ServidorFalso(responder=lambda prompt: Respuesta(texto="hola")) as vivo:
        (estado / "brains.toml").write_text(_toml(vivo.url, vivo.url), encoding="utf-8")
        cliente = _cliente(create_app(auth_token=TOKEN))
        r = _chat(
            cliente,
            {
                "model": "openai/uno/llama3.2:3b",
                **_TURNO,
            },
        )
        (chat,) = vivo.chats()
    assert r.status_code == 200, r.text
    # LiteLLM quita el proveedor del nombre al enviarlo al cerebro.
    assert chat.cuerpo["model"] == "llama3.2:3b"
    assert r.json()["model"] == "llama3.2:3b"


# ------------------------------------------------- el agente, por la red


@contextmanager
def _mag_en_un_puerto(estado, token=TOKEN):
    """`create_app` real servido por uvicorn en un puerto libre de loopback.

    Es el servidor de verdad, no un TestClient: la llamada del agente viaja por
    HTTP como viaja en producción, con el loopback y el Bearer nuestros.
    """
    import time
    import urllib.error
    import urllib.request

    import uvicorn

    app = create_app(auth_token=token, conversations_path=estado / "conversations")
    puerto = puerto_libre()
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    url = f"http://127.0.0.1:{puerto}/api/server_info"
    plazo = time.monotonic() + 30
    while time.monotonic() < plazo and not servidor.should_exit:
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except urllib.error.URLError, OSError:
            time.sleep(0.05)
    try:
        yield puerto
    finally:
        servidor.should_exit = True
        hilo.join(timeout=10)


def _el_agente_llama(llm: dict, mensajes, tools=None):
    """La llamada del agente: su cliente LiteLLM, con lo que lleva el perfil.

    Igual que hace el vendor: `base_url` del perfil es el `api_base` de litellm
    (`openhands.sdk.llm.utils.model_info:litellm_call_kwargs`).
    """
    import litellm

    cuerpo = {
        "model": llm["model"],
        "messages": mensajes,
        "api_base": llm["base_url"],
        "api_key": llm["api_key"],
        "max_tokens": llm["max_output_tokens"],
        "timeout": llm["timeout"],
        "num_retries": llm["num_retries"],
    }
    if tools:
        cuerpo["tools"] = tools
    return litellm.completion(**cuerpo)


def test_una_conversacion_con_el_cerebro_elegido_caido_cae_al_siguiente_de_su_banda(
    tmp_path, monkeypatch
):
    """La verificación de P-053, de punta a punta.

    El cerebro elegido (`uno`) está caído y contesta 503; el failover de `/v1`
    vuelca al siguiente de su banda (`dos`). La llamada la hace el cliente
    LiteLLM del agente contra el servidor de verdad, con el perfil sembrado.
    """
    estado = _estado(tmp_path, monkeypatch)
    with (
        ServidorFalso(responder=lambda prompt: Respuesta(estado=503)) as caido,
        ServidorFalso(
            responder=lambda prompt: Respuesta(texto="hola desde dos")
        ) as vivo,
    ):
        (estado / "brains.toml").write_text(
            _toml(caido.url, vivo.url), encoding="utf-8"
        )
        with _mag_en_un_puerto(estado) as puerto:
            respuesta = _el_agente_llama(
                llm_enrutado(_perfil(name="uno"), puerto=puerto, token=TOKEN),
                [{"role": "user", "content": "hola"}],
            )
        chats_caido, chats_vivo = len(caido.chats()), len(vivo.chats())
    assert respuesta.choices[0].message.content == "hola desde dos"
    # Un intento en el que está caído y uno en el que contesta: el 503 no se
    # reintenta por capas, que era el gasto escondido que P-053 anotó.
    assert (chats_caido, chats_vivo) == (1, 1)


def test_las_llamadas_del_agente_quedan_contadas_por_perfil(tmp_path, monkeypatch):
    """Contabilidad: cada llamada contestada queda contada por perfil.

    El transporte ya devuelve el `usage` (P-115), así que estas llamadas
    también guardan sus tokens; ninguno de los dos perfiles declara precio,
    así que su dinero es null y lo que se comprueba aquí es la llamada.
    """
    estado = _estado(tmp_path, monkeypatch)
    with (
        ServidorFalso(responder=lambda prompt: Respuesta(estado=400)) as rechaza,
        ServidorFalso(responder=lambda prompt: Respuesta(texto="hola")) as vivo,
    ):
        (estado / "brains.toml").write_text(
            _toml(rechaza.url, vivo.url), encoding="utf-8"
        )
        cliente = _cliente(create_app(auth_token=TOKEN))
        # Una petición que el cerebro rechaza (400) no es un fallo suyo: el
        # router no salta ni se cuenta, nadie contestó por ella.
        assert _chat(cliente, {"model": "openai/uno", **_TURNO}).status_code == 400
        assert _chat(cliente, {"model": "openai/dos", **_TURNO}).status_code == 200
        assert _chat(cliente, {"model": "openai/dos", **_TURNO}).status_code == 200
        uso = cliente.get("/api/uso/v1", headers=HEADERS)
    assert uso.status_code == 200, uso.text
    assert uso.json()["tope"] is None
    registro = uso.json()["perfiles"]
    assert registro["dos"]["llamadas"] == 2
    assert registro["dos"]["ultimo_modelo"] == "m-dos"
    assert "uno" not in registro


def test_el_tope_de_llamadas_frena_al_agente(tmp_path, monkeypatch):
    """Límite presupuestario: con el tope escrito, la siguiente llamada no sale.

    El cerebro recibe una sola petición: el 429 sale antes de llamarlo.
    """
    estado = _estado(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_V1_MAX_LLAMADAS", "1")
    with ServidorFalso(responder=lambda prompt: Respuesta(texto="hola")) as vivo:
        (estado / "brains.toml").write_text(
            _toml("http://127.0.0.1:11434/v1", vivo.url), encoding="utf-8"
        )
        cliente = _cliente(create_app(auth_token=TOKEN))
        primera = _chat(cliente, {"model": "openai/dos", **_TURNO})
        segunda = _chat(cliente, {"model": "openai/dos", **_TURNO})
        chats = len(vivo.chats())
    assert primera.status_code == 200
    assert segunda.status_code == 429
    assert "dos" in segunda.text
    assert chats == 1


def test_sin_tope_no_hay_freno(tmp_path, monkeypatch):
    """Sin tope escrito ninguna llamada se frena: el tope es una decisión, no
    un defecto."""
    estado = _estado(tmp_path, monkeypatch)
    with ServidorFalso(responder=lambda prompt: Respuesta(texto="hola")) as vivo:
        (estado / "brains.toml").write_text(
            _toml("http://127.0.0.1:11434/v1", vivo.url), encoding="utf-8"
        )
        cliente = _cliente(create_app(auth_token=TOKEN))
        estados = [
            _chat(cliente, {"model": "openai/dos", **_TURNO}).status_code
            for _ in range(3)
        ]
    assert estados == [200, 200, 200]


def test_las_herramientas_del_agente_pasan_por_v1_y_vuelven_como_llamadas(
    tmp_path, monkeypatch
):
    """P-066: las herramientas del agente viajan por `/v1` y sus llamadas vuelven.

    La petición la hace el cliente LiteLLM del agente, con `tools`, contra el
    servidor de verdad: es la conversación con herramientas de la que P-053
    dependía para poder enrutar.
    """
    estado = _estado(tmp_path, monkeypatch)
    herramienta = {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "Current time of a timezone (an IANA name).",
            "parameters": {
                "type": "object",
                "properties": {"timezone": {"type": "string"}},
                "required": ["timezone"],
            },
        },
    }
    # `dict[str, object]`, la forma de `Respuesta.tool_calls` (ver
    # `tests/multiagentg/test_brain_routing.py`): sin la anotación, el tipo
    # inferido de este literal es `dict[str, str | dict[str, str]]`.
    llamada: dict[str, object] = {
        "id": "call-1",
        "type": "function",
        "function": {
            "name": "get_time",
            "arguments": json.dumps({"timezone": "Europe/Paris"}),
        },
    }
    with ServidorFalso(
        responder=lambda prompt: Respuesta(tool_calls=(llamada,))
    ) as vivo:
        (estado / "brains.toml").write_text(_toml(vivo.url, vivo.url), encoding="utf-8")
        with _mag_en_un_puerto(estado) as puerto:
            respuesta = _el_agente_llama(
                llm_enrutado(_perfil(name="uno"), puerto=puerto, token=TOKEN),
                [{"role": "user", "content": "hora en Paris"}],
                tools=[herramienta],
            )
        (chat,) = vivo.chats()
    assert chat.cuerpo["tools"] == [herramienta]
    mensaje = respuesta.choices[0].message
    assert mensaje.tool_calls[0].function.name == "get_time"
    assert json.loads(mensaje.tool_calls[0].function.arguments) == {
        "timezone": "Europe/Paris"
    }
