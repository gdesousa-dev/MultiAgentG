"""La auth y el CORS del servidor vendido, contra el vendor real (P-020, P-022, P-059).

El vendor compara la clave de sesión con `in`, acepta la clave por la URL de los
WebSockets (que uvicorn deja en su log) y contesta el CORS de las rutas del
workspace reflejando cualquier origen con credenciales. Aquí se comprueba, en un
proceso aparte con `vendor/` en la ruta, que el montaje de `mag` lo arregla sin
tocar el vendor: lo mismo que hace `mag server`, con HTTP y WebSockets reales.
P-059 añade el Host y el Origin: ajenos, son 403 incluso con la clave buena, en
HTTP y en el apretón de manos de los sockets.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "Zq7Wk2" * 7

SONDA = """
import json
import os
import secrets
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
TOKEN = sys.argv[2]
resultado = {}
llamadas = []
real = secrets.compare_digest


def espia(a, b):
    llamadas.append(1)
    return real(a, b)


secrets.compare_digest = espia


def crear(nombre):
    return a.create_app(
        auth_token=TOKEN,
        conversations_path=datos / nombre / "conversations",
        workspace_path=datos / nombre / "workspace",
    )


def ws(cliente, url, enviar=None, cabeceras=None, espera=True):
    try:
        # Un cliente real manda su Host de loopback (P-059 lo exige); el que
        # `websocket_connect` arma por defecto es `testserver`.
        with cliente.websocket_connect(url, headers={"host": "127.0.0.1", **(cabeceras or {})}) as s:
            if not espera:
                return "aceptado"
            if enviar is not None:
                s.send_text(enviar)
            try:
                s.receive_text()
                return "datos"
            except WebSocketDisconnect as e:
                return "cerrado-%s" % e.code
    except WebSocketDisconnect as e:
        return "rechazado-%s" % e.code


def contar(funcion):
    antes = len(llamadas)
    salida = funcion()
    return salida, len(llamadas) - antes


cid = str(uuid.uuid4())
auth = json.dumps({"type": "auth", "session_api_key": TOKEN})
mala = json.dumps({"type": "auth", "session_api_key": "mala"})
cabecera = {"X-Session-API-Key": TOKEN}
buscar = "/api/conversations/search"
taller = "/api/conversations/%s/workspace/f.txt" % cid

app = crear("uno")
claves = app.state.config.session_api_keys
resultado["tipo_claves"] = type(claves).__name__
with TestClient(app, base_url="http://127.0.0.1") as c:
    resultado["http_ok"] = c.get(buscar, headers=cabecera).status_code
    estado, n = contar(lambda: c.get(buscar, headers={"X-Session-API-Key": "x"}))
    resultado["http_mala"] = estado.status_code
    resultado["http_mala_comparaciones"] = n
    resultado["http_sin"] = c.get(buscar).status_code
    resultado["http_bytes_raros"] = c.get(
        buscar, headers={"X-Session-API-Key": "\\u00f1and\\u00fa".encode("latin-1")}
    ).status_code
    estado, n = contar(
        lambda: c.post("/v1/responses", json={}, headers={"Authorization": "Bearer mala"})
    )
    resultado["openai_bearer_mala"] = estado.status_code
    resultado["openai_mala_comparaciones"] = n
    resultado["openai_bearer_ok"] = c.post(
        "/v1/responses", json={}, headers={"Authorization": "Bearer " + TOKEN}
    ).status_code
    resultado["init"] = c.post("/api/init", json={"session_api_keys": []}).status_code
    # P-059: Host y Origin ajenos, con la clave buena, siguen siendo 403.
    resultado["http_host_ajeno"] = c.get(
        buscar, headers={"host": "evil.example", **cabecera}
    ).status_code
    resultado["http_origen_ajeno_con_clave"] = c.get(
        buscar, headers={"Origin": "https://evil.example", **cabecera}
    ).status_code
    resultado["http_origen_tauri_con_clave"] = c.get(
        buscar, headers={"Origin": "tauri://localhost", **cabecera}
    ).status_code
    for nombre, origen in (("evil", "https://evil.example"), ("local", "http://127.0.0.1:8082")):
        previo = c.options(
            taller,
            headers={"Origin": origen, "Access-Control-Request-Method": "GET"},
        )
        resultado["cors_previo_" + nombre] = previo.headers.get("access-control-allow-origin")
        simple = c.get(taller, headers={"Origin": origen, **cabecera})
        resultado["cors_simple_" + nombre] = simple.headers.get("access-control-allow-origin")
    resultado["cors_api_evil"] = c.options(
        buscar, headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"}
    ).headers.get("access-control-allow-origin")
    resultado["ws_query"] = ws(c, "/sockets/events/%s?session_api_key=%s" % (cid, TOKEN))
    resultado["ws_query_sesion"] = ws(c, "/sockets/session/%s?session_api_key=%s" % (cid, TOKEN))
    resultado["ws_query_bash"] = ws(
        c, "/sockets/bash-events?session_api_key=" + TOKEN, espera=False
    )
    resultado["ws_cabecera"] = ws(c, "/sockets/events/" + cid, cabeceras=cabecera)
    resultado["ws_primer_mensaje_ok"] = ws(c, "/sockets/events/" + cid, enviar=auth)
    estado, n = contar(lambda: ws(c, "/sockets/events/" + cid, enviar=mala))
    resultado["ws_primer_mensaje_mala"] = estado
    resultado["ws_mala_comparaciones"] = n

os.environ["OH_DEFERRED_INIT"] = "true"
app2 = crear("dos")
with TestClient(app2, base_url="http://127.0.0.1") as c:
    resultado["diferido_init"] = c.post("/api/init", json={"session_api_keys": []}).status_code
    resultado["diferido_http_ok"] = c.get(buscar, headers=cabecera).status_code
del os.environ["OH_DEFERRED_INIT"]

app3 = crear("tres")
servidor = uvicorn.Server(uvicorn.Config(app3, host="127.0.0.1", port=0, log_level="info"))
hilo = threading.Thread(target=servidor.run, daemon=True)
hilo.start()
for _ in range(600):
    if servidor.started:
        break
    time.sleep(0.1)
puerto = servidor.servers[0].sockets[0].getsockname()[1]
base = "127.0.0.1:%d" % puerto


def ws_real(ruta, enviar=None):
    try:
        with connect("ws://%s%s" % (base, ruta), open_timeout=20) as s:
            if enviar is not None:
                s.send(enviar)
            try:
                s.recv(timeout=20)
                return "datos"
            except ConnectionClosed as e:
                return "cerrado-%s" % (e.rcvd.code if e.rcvd else None)
    except InvalidStatus as e:
        return "rechazado-%s" % e.response.status_code


def ws_real_origen(ruta, origen, enviar=None):
    # El apreton con un Origin declarado, como lo manda un navegador.
    try:
        with connect(
            "ws://%s%s" % (base, ruta),
            open_timeout=20,
            additional_headers={"Origin": origen},
        ) as s:
            if enviar is not None:
                s.send(enviar)
            try:
                s.recv(timeout=20)
                return "datos"
            except ConnectionClosed as e:
                return "cerrado-%s" % (e.rcvd.code if e.rcvd else None)
    except InvalidStatus as e:
        return "rechazado-%s" % e.response.status_code


def apreton_crudo(ruta, host=None, origen=None):
    # Apreton de manos escrito a mano: controla el Host, que la libreria de
    # websockets no deja sustituir. Devuelve la linea de estado.
    import base64
    import os as _os
    import socket as _socket

    clave = base64.b64encode(_os.urandom(16)).decode()
    lineas = [
        "GET %s HTTP/1.1" % ruta,
        "Host: %s" % (host or base),
        "Upgrade: websocket",
        "Connection: Upgrade",
        "Sec-WebSocket-Key: %s" % clave,
        "Sec-WebSocket-Version: 13",
    ]
    if origen is not None:
        lineas.append("Origin: %s" % origen)
    peticion = "\\r\\n".join(lineas) + "\\r\\n\\r\\n"
    with _socket.create_connection(("127.0.0.1", puerto), timeout=20) as s:
        s.sendall(peticion.encode("ascii"))
        return s.recv(4096).split(b"\\r\\n")[0].decode("latin-1")


resultado["real_http_ok"] = httpx.get("http://%s%s" % (base, buscar), headers=cabecera).status_code
resultado["real_http_mala"] = httpx.get(
    "http://%s%s" % (base, buscar), headers={"X-Session-API-Key": "x"}
).status_code
resultado["real_http_clave_en_la_url"] = httpx.get(
    "http://%s%s?session_api_key=%s" % (base, buscar, TOKEN), headers=cabecera
).status_code
resultado["real_host_ajeno"] = httpx.get(
    "http://%s%s" % (base, buscar), headers={"host": "evil.example", **cabecera}
).status_code
resultado["real_host_loopback"] = httpx.get(
    "http://%s%s" % (base, buscar), headers={"host": base, **cabecera}
).status_code
resultado["real_host_otro_puerto"] = httpx.get(
    "http://%s%s" % (base, buscar),
    headers={"host": "127.0.0.1:%d" % (puerto + 1), **cabecera},
).status_code
resultado["real_origen_ajeno_con_clave"] = httpx.get(
    "http://%s%s" % (base, buscar),
    headers={"Origin": "https://evil.example", **cabecera},
).status_code
resultado["real_origen_tauri_con_clave"] = httpx.get(
    "http://%s%s" % (base, buscar),
    headers={"Origin": "tauri://localhost", **cabecera},
).status_code
resultado["real_origen_tauri_webview_con_clave"] = httpx.get(
    "http://%s%s" % (base, buscar),
    headers={"Origin": "http://tauri.localhost:%d" % puerto, **cabecera},
).status_code
resultado["real_ws_query"] = ws_real("/sockets/events/%s?session_api_key=%s" % (cid, TOKEN))
resultado["real_ws_primer_mensaje"] = ws_real("/sockets/events/" + cid, enviar=auth)
resultado["real_ws_origen_ajeno"] = ws_real_origen(
    "/sockets/events/" + cid, "https://evil.example", enviar=auth
)
resultado["real_ws_origen_tauri"] = ws_real_origen(
    "/sockets/events/" + cid, "tauri://localhost", enviar=auth
)
resultado["real_ws_host_ajeno"] = apreton_crudo(
    "/sockets/events/" + cid, host="evil.example"
)
resultado["real_ws_origen_ajeno_crudo"] = apreton_crudo(
    "/sockets/events/" + cid, origen="https://evil.example"
)
resultado["real_ws_loopback"] = apreton_crudo("/sockets/events/" + cid)
servidor.should_exit = True
hilo.join(timeout=60)
print("RESULTADO " + json.dumps(resultado))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory: pytest.TempPathFactory) -> dict:
    base = tmp_path_factory.mktemp("sonda_auth")
    cwd, home, datos = base / "cwd", base / "home", base / "datos"
    for carpeta in (cwd, home, datos):
        carpeta.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    # Sin `OH_SECRET_KEY` el vendor deja `/api/init` sin su propia clave
    # (`init_router.py:329-331`): el peor caso, que es el que se prueba. Con ella,
    # heredada del entorno, respondería 401 antes de llegar al 404 de `mag`.
    for clave in ("OH_PERSISTENCE_DIR", "OH_DEFERRED_INIT", "OH_SECRET_KEY"):
        entorno.pop(clave, None)
    # litellm enmascara por su cuenta `session_api_key=` en los loggers de uvicorn
    # al importarse, y se apaga con esta variable. Se apaga aquí para probar el
    # enmascarado de `mag`, que no puede depender de una librería ni de su entorno.
    entorno["LITELLM_DISABLE_REDACT_SECRETS"] = "true"
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos), TOKEN],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    salida = proceso.stdout + proceso.stderr
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, salida[-4000:]
    datos_sonda = json.loads(lineas[-1].removeprefix("RESULTADO "))
    datos_sonda["salida"] = salida
    return datos_sonda


def test_el_vendor_compara_la_clave_en_tiempo_constante(sonda):
    # El vendor hace `clave in config.session_api_keys`: la lista que monta mag
    # responde a ese `in` con secrets.compare_digest (HTTP y WebSocket).
    assert sonda["tipo_claves"] == "ClavesDeSesion"
    assert sonda["http_mala_comparaciones"] >= 1
    assert sonda["openai_mala_comparaciones"] >= 1
    assert sonda["ws_mala_comparaciones"] >= 1


def test_la_auth_de_api_sigue_siendo_la_cabecera_de_sesion(sonda):
    assert sonda["http_ok"] == 200
    assert sonda["http_mala"] == 401
    assert sonda["http_sin"] == 401
    assert sonda["http_bytes_raros"] == 401
    # Las rutas /v1 que no son nuestras (/v1/responses) siguen siendo del vendor:
    # 401 con Bearer malo, y con el bueno pasan la auth (422: el cuerpo va vacío).
    assert sonda["openai_bearer_mala"] == 401
    assert sonda["openai_bearer_ok"] == 422


def test_el_init_diferido_no_se_puede_activar_por_entorno(sonda):
    # OH_DEFERRED_INIT=true dejaba POST /api/init abierto (sin X-Init-API-Key,
    # porque mag no fija secret_key) y el servidor dormido en 503.
    assert sonda["init"] == 404
    assert sonda["diferido_init"] == 404
    assert sonda["diferido_http_ok"] == 200


def test_el_cors_del_workspace_solo_acepta_origenes_loopback(sonda):
    assert sonda["cors_previo_evil"] is None
    assert sonda["cors_simple_evil"] is None
    assert sonda["cors_previo_local"] == "http://127.0.0.1:8082"
    assert sonda["cors_simple_local"] == "http://127.0.0.1:8082"
    assert sonda["cors_api_evil"] is None


def test_un_host_u_origen_ajeno_no_entra_ni_con_la_clave_buena(sonda):
    # P-059: la verificacion que pide su entrada. El vendor autentica con la
    # clave pero no mira Host ni Origin; el middleware montado si lo hace.
    assert sonda["http_host_ajeno"] == 403
    assert sonda["http_origen_ajeno_con_clave"] == 403
    assert sonda["http_origen_tauri_con_clave"] == 200
    assert sonda["real_host_ajeno"] == 403
    assert sonda["real_host_loopback"] == 200
    assert sonda["real_origen_ajeno_con_clave"] == 403
    assert sonda["real_origen_tauri_con_clave"] == 200
    assert sonda["real_origen_tauri_webview_con_clave"] == 200


def test_el_host_declara_el_puerto_al_que_se_habla(sonda):
    # Un Host de loopback con otro puerto no es este servidor.
    assert sonda["real_host_otro_puerto"] == 403


def test_el_apreton_de_los_sockets_tambien_se_rechaza(sonda):
    # No basta con el HTTP: el handshake con Host u Origin ajeno se rechaza
    # antes de aceptar, y la conversacion nunca llega al vendor.
    assert sonda["real_ws_host_ajeno"].startswith("HTTP/1.1 403")
    assert sonda["real_ws_origen_ajeno_crudo"].startswith("HTTP/1.1 403")
    assert sonda["real_ws_origen_ajeno"] == "rechazado-403"
    # Control: el apreton bueno se acepta (101) y el origin de Tauri pasa.
    assert sonda["real_ws_loopback"].startswith("HTTP/1.1 101")
    assert sonda["real_ws_origen_tauri"] == "cerrado-4004"


def test_los_websockets_no_aceptan_la_clave_por_la_url(sonda):
    assert sonda["ws_query"] == "rechazado-4001"
    assert sonda["ws_query_sesion"] == "rechazado-4001"
    assert sonda["ws_query_bash"] == "rechazado-4001"
    assert sonda["real_ws_query"] == "rechazado-403"


def test_los_websockets_siguen_autenticando_por_primer_mensaje_y_cabecera(sonda):
    # Son las vías que usan la UI y el cliente del SDK: no pueden romperse.
    # `cerrado-4004`: entró (auth buena) y el vendor cerró porque la conversación no existe.
    assert sonda["ws_primer_mensaje_ok"] == "cerrado-4004"
    assert sonda["ws_cabecera"] == "cerrado-4004"
    assert sonda["ws_primer_mensaje_mala"] == "cerrado-4001"
    assert sonda["real_ws_primer_mensaje"] == "cerrado-4004"
    assert sonda["real_http_ok"] == 200
    assert sonda["real_http_mala"] == 401


def test_la_clave_no_llega_al_log_de_uvicorn(sonda):
    salida = sonda["salida"]
    assert TOKEN not in salida
    # El intento por la URL sí se registra (con la clave tapada): si no, la
    # prueba anterior no demostraría nada.
    assert "session_api_key=<redactado>" in salida
    # El access log de HTTP también se tapa, y sin romper su formato.
    assert sonda["real_http_clave_en_la_url"] == 200
    assert "Logging error" not in salida
