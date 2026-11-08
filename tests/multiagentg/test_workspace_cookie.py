"""The vendored server's workspace cookie, hardened in our own layer (P-060).

The vendored server mints `oh_workspace_session_key` with the session API key
inside, a `Max-Age` of ten years and `SameSite=None`
(`vendor/openhands/agent_server/auth_router.py:29,84-99`). The first half of this
file tests the rewrite without the vendor; the second half is the probe P-060
asks for: the mount of `mag server` with the real vendor in a separate process,
reading the `Set-Cookie` of `POST /api/auth/workspace-session` and then using the
cookie the way the canvas does — an embedded workspace file, with no
`X-Session-API-Key` header.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import anyio
import pytest

from multiagentg.infrastructure.agent_server.cookie_workspace import (
    COOKIE_MAX_AGE_S,
    COOKIE_SAMESITE,
    HardenedWorkspaceCookie,
    harden_set_cookie,
    secure_transport,
)

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "Zq7Wk2" * 7
CONTENIDO = "contenido del espacio de trabajo"

# What the vendored server really sends, in its own order and casing: the pair
# first, then the attributes (`auth_router.py:84-99` through the ASGI layer's
# serialisation, which quotes the empty value of the deletion cookie).
CRUDA = (
    "oh_workspace_session_key=" + TOKEN + "; HttpOnly; Max-Age=315360000;"
    " Path=/api/conversations; SameSite=none; Secure; Partitioned"
)
CRUDA_BORRADO = (
    'oh_workspace_session_key=""; HttpOnly; Max-Age=0;'
    " Path=/api/conversations; SameSite=none; Secure; Partitioned"
)

SONDA = """
import json
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
TOKEN = sys.argv[2]
CABECERA = {"X-Session-API-Key": TOKEN}
resultado = {}

if not a.VENDOR_AVAILABLE:
    print("RESULTADO " + json.dumps({"error": a._vendor_error}))
    raise SystemExit(0)

trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
(trabajo / "hola.txt").write_text("contenido del espacio de trabajo", encoding="utf-8")

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    cuerpo = {
        "agent": {
            "llm": {"model": "openai/falso", "api_key": "x", "usage_id": "agent"},
            "tools": [],
        },
        "workspace": {"working_dir": str(trabajo)},
    }
    r = c.post("/api/conversations", headers=CABECERA, json=cuerpo)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    ruta = "/api/conversations/%s/workspace/hola.txt" % cid

    acuñada = c.post("/api/auth/workspace-session", headers=CABECERA)
    resultado["acuñada_estado"] = acuñada.status_code
    resultado["acuñada"] = acuñada.headers.get_list("set-cookie")

    # What the interface does: it embeds the workspace file with the cookie and
    # no session-key header, as any browser does with an <iframe src>.
    con_cookie = c.get(ruta, headers={"Cookie": "oh_workspace_session_key=" + TOKEN})
    resultado["con_cookie_estado"] = con_cookie.status_code
    resultado["con_cookie_texto"] = con_cookie.text
    resultado["con_cabecera_estado"] = c.get(ruta, headers=CABECERA).status_code
    resultado["con_mala_estado"] = c.get(
        ruta, headers={"Cookie": "oh_workspace_session_key=no-es-la-clave"}
    ).status_code

    # The invalidation there is: the vendor's DELETE sends the deletion cookie.
    borrada = c.delete("/api/auth/workspace-session", headers=CABECERA)
    resultado["borrada_estado"] = borrada.status_code
    resultado["borrada"] = borrada.headers.get_list("set-cookie")
    resultado["sin_cookie_estado"] = c.get(
        ruta, headers={"Cookie": "oh_workspace_session_key="}
    ).status_code

    # The vendor on its own, without our middleware: the weak header.
    from openhands.agent_server.auth_router import auth_router

    sola = FastAPI()
    sola.include_router(auth_router)
    with TestClient(sola, base_url="http://127.0.0.1") as s:
        propia = s.post("/auth/workspace-session", headers=CABECERA)
        resultado["sola_estado"] = propia.status_code
        resultado["sola"] = propia.headers.get_list("set-cookie")

print("RESULTADO " + json.dumps(resultado))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The probe: the mount of `mag server`, with the vendor in a subprocess."""
    base = tmp_path_factory.mktemp("sonda_cookie")
    cwd, home, datos = base / "cwd", base / "home", base / "datos"
    for carpeta in (cwd, home, datos):
        carpeta.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    for clave in ("OH_PERSISTENCE_DIR", "OH_DEFERRED_INIT", "OH_SECRET_KEY"):
        entorno.pop(clave, None)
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


def atributos(cabecera: str) -> dict[str, str | None]:
    """A `Set-Cookie` value as its attributes, lower-cased; flags as None."""
    leidos = {}
    for parte in cabecera.split(";")[1:]:
        parte = parte.strip()
        if not parte:
            continue
        clave, separador, valor = parte.partition("=")
        leidos[clave.lower()] = valor.strip() if separador else None
    return leidos


def par(cabecera: str) -> tuple[str, str]:
    """The cookie's name and value, with the serialisation's quotes removed."""
    nombre, _, valor = cabecera.split(";", 1)[0].partition("=")
    return nombre, valor.strip().strip('"')


def endurecer(cruda: str, *, secure: bool = True) -> tuple[str, dict[str, str | None]]:
    salida = harden_set_cookie(cruda, secure=secure)
    return salida, atributos(salida)


# The rewrite, without the vendor.


def test_the_lifetime_is_one_named_constant_and_not_a_decade():
    # The problem asks for a named constant with a reason: the value is the
    # exposure of a cookie that leaves the browser jar carrying the key.
    assert COOKIE_MAX_AGE_S == 24 * 60 * 60
    assert COOKIE_MAX_AGE_S < 365 * 24 * 60 * 60


def test_the_ten_year_cookie_is_hardened():
    cruda, vistos = endurecer(CRUDA)
    assert cruda.startswith("oh_workspace_session_key=" + TOKEN)
    assert vistos["max-age"] == str(COOKIE_MAX_AGE_S)
    assert vistos["path"] == "/api/conversations"
    assert vistos["samesite"] == COOKIE_SAMESITE
    assert vistos["httponly"] is None
    assert vistos["secure"] is None
    assert "partitioned" not in vistos
    assert "315360000" not in cruda
    assert "samesite=none" not in cruda.lower()


def test_the_deletion_cookie_stays_a_deletion():
    cruda, vistos = endurecer(CRUDA_BORRADO)
    nombre, valor = par(cruda)
    assert nombre == "oh_workspace_session_key"
    assert valor == ""
    assert vistos["max-age"] == "0"
    assert vistos["samesite"] == COOKIE_SAMESITE
    assert vistos["secure"] is None
    assert "partitioned" not in vistos
    assert str(COOKIE_MAX_AGE_S) not in cruda


def test_a_foreign_cookie_is_untouched():
    assert harden_set_cookie("otra=1; Path=/; Secure; HttpOnly", secure=True) == (
        "otra=1; Path=/; Secure; HttpOnly"
    )


@pytest.mark.parametrize(
    ("scope", "esperado"),
    [
        ({"type": "http", "scheme": "https", "server": ("127.0.0.1", 8082)}, True),
        (
            {
                "type": "http",
                "scheme": "http",
                "headers": [(b"host", b"127.0.0.1:8082")],
            },
            True,
        ),
        (
            {
                "type": "http",
                "scheme": "http",
                "headers": [(b"host", b"localhost:8082")],
            },
            True,
        ),
        (
            {"type": "http", "scheme": "http", "headers": [(b"host", b"[::1]:8082")]},
            True,
        ),
        (
            {
                "type": "http",
                "scheme": "http",
                "headers": [(b"host", b"192.168.1.10:8082")],
            },
            False,
        ),
        (
            {"type": "http", "scheme": "http", "headers": [(b"host", b"mag.example")]},
            False,
        ),
        ({"type": "http", "scheme": "http", "server": ("127.0.0.1", 8082)}, True),
        ({"type": "websocket", "scheme": "ws"}, False),
    ],
)
def test_secure_only_when_the_browser_will_store_it(scope, esperado):
    assert secure_transport(scope) is esperado


def test_x_forwarded_proto_is_not_trusted():
    # The vendor honours it (`auth_router.py:52`); here it is not: nothing of
    # ours terminates TLS in front of a loopback bind, so the header would be
    # client-controlled and would only make the browser drop the cookie.
    scope = {
        "type": "http",
        "scheme": "http",
        "headers": [(b"host", b"mag.example"), (b"x-forwarded-proto", b"https")],
    }
    assert secure_transport(scope) is False


def test_the_middleware_rewrites_only_the_workspace_cookie():
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 204,
                "headers": [
                    (b"set-cookie", CRUDA.encode("latin-1")),
                    (b"set-cookie", b"otra=1; Path=/"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    visto = []

    async def send(message):
        visto.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    middleware = HardenedWorkspaceCookie(app)
    scope = {"type": "http", "scheme": "http", "headers": [(b"host", b"127.0.0.1")]}
    anyio.run(middleware, scope, receive, send)
    cabeceras = [
        valor for clave, valor in visto[0]["headers"] if clave == b"set-cookie"
    ]
    assert cabeceras[0].decode("latin-1") == endurecer(CRUDA)[0]
    assert cabeceras[1] == b"otra=1; Path=/"


def test_a_websocket_scope_is_passed_through():
    # The WebSockets have their own cookie-less auth (`guardia.py`): nothing is
    # rewritten for them, and the scope reaches the app untouched.
    async def app(scope, receive, send):
        visto.append(scope["type"])
        await send({"type": "websocket.close"})

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        visto.append(message["type"])

    visto = []
    middleware = HardenedWorkspaceCookie(app)
    anyio.run(middleware, {"type": "websocket", "scheme": "ws"}, receive, send)
    assert visto == ["websocket", "websocket.close"]


# The probe against the real vendor: what P-060's Verification asks for.


def test_the_vendor_alone_sends_the_weak_cookie(sonda):
    # The mount is what changes the header, not a patch to the vendor: the same
    # router, mounted by itself, still sends ten years and SameSite=none.
    assert "error" not in sonda
    assert sonda["sola_estado"] == 204
    crudas = sonda["sola"]
    assert len(crudas) == 1
    assert crudas[0] == CRUDA
    assert "315360000" in crudas[0]
    assert "samesite=none" in crudas[0].lower()


def test_the_real_mounted_header_is_hardened(sonda):
    assert sonda["acuñada_estado"] == 204
    cabeceras = sonda["acuñada"]
    assert len(cabeceras) == 1
    nombre, valor = par(cabeceras[0])
    assert nombre == "oh_workspace_session_key"
    assert valor == TOKEN
    vistos = atributos(cabeceras[0])
    assert vistos["max-age"] == str(COOKIE_MAX_AGE_S)
    assert vistos["samesite"] == COOKIE_SAMESITE
    assert vistos["httponly"] is None
    assert vistos["secure"] is None
    assert vistos["path"] == "/api/conversations"
    assert "partitioned" not in vistos
    assert "315360000" not in cabeceras[0]
    assert "samesite=none" not in cabeceras[0].lower()


def test_the_hardened_cookie_still_opens_the_workspace(sonda):
    # This is the canvas: a file embedded from the workspace with the cookie and
    # no session-key header. The hardening must not cost it.
    assert sonda["con_cookie_estado"] == 200
    assert sonda["con_cookie_texto"] == CONTENIDO
    assert sonda["con_cabecera_estado"] == 200


def test_the_cookie_is_still_the_key(sonda):
    assert sonda["con_mala_estado"] == 401


def test_closing_the_session_leaves_the_cookie_useless(sonda):
    # The invalidation there is today: the vendor's DELETE sends the deletion
    # cookie and the workspace asks for the key again.
    assert sonda["borrada_estado"] == 204
    cabeceras = sonda["borrada"]
    assert len(cabeceras) == 1
    nombre, valor = par(cabeceras[0])
    assert nombre == "oh_workspace_session_key"
    assert valor == ""
    vistos = atributos(cabeceras[0])
    assert vistos["max-age"] == "0"
    assert vistos["samesite"] == COOKIE_SAMESITE
    assert vistos["secure"] is None
    assert "partitioned" not in vistos
    assert sonda["sin_cookie_estado"] == 401
