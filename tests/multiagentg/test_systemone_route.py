"""The mounted `/v1/systemone` route: our auth, its order and the one ledger.

The app is `create_app` for real: the same middleware, the same body cap, the
same loopback policy and the same `UsoV1` every `/v1` call is counted in. Only
the TypeSafe exchange is faked (`tests/multiagentg/test_systemone.py`), so no
provider socket is opened and the request the adapter would send is inspectable.
"""

import gzip

import pytest
from fastapi.testclient import TestClient

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.infrastructure.agent_server import limite_cuerpo, systemone_route
from multiagentg.infrastructure.agent_server.agent_server import create_app
from tests.multiagentg.test_systemone import (
    PLAZO,
    RelojFalso,
    RespuestaFalsa,
    _cliente_real_que_responde,
    _cuerpo_json,
    _instalar_transporte,
    _peticion_de_trabajo,
)

CABECERAS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
CLAVE = "clave-de-la-prueba"
SIN_CLAVE = "TYPESAFE_API_KEY is not configured"
FALLO_TRANSPORTE = "TypeSafe transport or invalid response"


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return create_app(auth_token="t", approval_token="a")


def _cliente(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def _post(cliente, cuerpo=None, cabeceras=None):
    return cliente.post(
        "/v1/systemone",
        headers=CABECERAS if cabeceras is None else cabeceras,
        json=_peticion_de_trabajo() if cuerpo is None else cuerpo,
    )


def _exito(**extra):
    cuerpo = {
        "model": "jev-latest",
        "answers": {"q": {"type": "noul", "noul": 0.9}},
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }
    cuerpo.update(extra)
    return cuerpo


def _con_transporte(tmp_path, monkeypatch, respuesta, **kwargs):
    """The real app, with the fake TypeSafe exchange installed."""
    monkeypatch.setenv("TYPESAFE_API_KEY", CLAVE)
    app = _app(tmp_path, monkeypatch)
    visto = _instalar_transporte(monkeypatch, respuesta, **kwargs)
    return app, _cliente(app), visto


def _nunca_abre(_kwargs):
    raise AssertionError("no HTTP client may be built here")


def _sin_transporte(tmp_path, monkeypatch):
    """The real app with its key set, where any upstream call fails the test."""
    return _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(), al_abrir=_nunca_abre
    )


# --- Mouting and auth --------------------------------------------------------


def test_la_ruta_esta_en_el_snapshot_de_las_propias(tmp_path, monkeypatch):
    """The route is registered before `propias` is taken, or the middleware skips it."""
    app = _app(tmp_path, monkeypatch)
    propias = [getattr(ruta, "path", None) for ruta in app.routes]
    assert propias.count("/v1/systemone") == 1
    entradas = [
        m
        for m in app.user_middleware
        if getattr(m.cls, "__name__", "") == "_AuthAntesDelCuerpo"
    ]
    assert len(entradas) == 1
    assert "/v1/systemone" in [
        getattr(ruta, "path", "") for ruta in entradas[0].kwargs["rutas"]
    ]


def test_sin_credencial_es_401_y_no_422(tmp_path, monkeypatch):
    """Auth runs before the body is read: a broken body without auth is 401."""
    _app_con, cliente, _visto = _sin_transporte(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/v1/systemone", headers={"host": "127.0.0.1"}, content="{no es json"
    )
    assert respuesta.status_code == 401
    respuesta = _post(cliente, cabeceras={"host": "127.0.0.1"})
    assert respuesta.status_code == 401


def test_una_credencial_que_no_es_la_de_la_sesion_es_401(tmp_path, monkeypatch):
    _app_con, cliente, _visto = _sin_transporte(tmp_path, monkeypatch)
    respuesta = _post(
        cliente, cabeceras={"Authorization": "Bearer otra", "host": "127.0.0.1"}
    )
    assert respuesta.status_code == 401


def test_la_credencial_de_aprobacion_fuera_de_su_ruta_es_403(tmp_path, monkeypatch):
    _app_con, cliente, _visto = _sin_transporte(tmp_path, monkeypatch)
    respuesta = _post(
        cliente, cabeceras={"Authorization": "Bearer a", "host": "127.0.0.1"}
    )
    assert respuesta.status_code == 403
    assert "approval credential only covers" in respuesta.json()["detail"]


def test_la_ruta_solo_escucha_en_loopback(tmp_path, monkeypatch):
    app, _cliente_local, _visto = _sin_transporte(tmp_path, monkeypatch)
    # The default TestClient is "testclient", not a loopback address.
    respuesta = _post(TestClient(app))
    assert respuesta.status_code == 403
    assert "local-only" in respuesta.json()["detail"]


@pytest.mark.parametrize(
    "cabeceras",
    [
        {"host": "127.0.0.1"},
        {"Authorization": "Bearer otra", "host": "127.0.0.1"},
        {"Authorization": "Bearer a", "host": "127.0.0.1"},
        {"Authorization": "Bearer t", "host": "127.0.0.1"},
    ],
    ids=["sin_credencial", "otra", "aprobacion", "sesion"],
)
def test_la_familia_de_credenciales_es_la_misma_que_la_de_chat_completions(
    tmp_path, monkeypatch, cabeceras
):
    app = _app(tmp_path, monkeypatch)
    monkeypatch.setenv("TYPESAFE_API_KEY", CLAVE)
    _instalar_transporte(monkeypatch, RespuestaFalsa(trozos=[_cuerpo_json(_exito())]))
    cliente = _cliente(app)
    systemone = cliente.post(
        "/v1/systemone", headers=cabeceras, json=_peticion_de_trabajo()
    )
    chat = cliente.post(
        "/v1/chat/completions",
        headers=cabeceras,
        json={"messages": [{"role": "user", "content": "hola"}]},
    )
    # The same family accepts and refuses the same credential, with the same
    # status; past auth the two routes go their own way.
    for respuesta in (systemone, chat):
        if cabeceras.get("Authorization") in (None, "Bearer otra"):
            assert respuesta.status_code == 401
        elif cabeceras.get("Authorization") == "Bearer a":
            assert respuesta.status_code == 403
        else:
            assert respuesta.status_code not in (401, 403)


def test_el_tope_del_cuerpo_va_antes_que_la_auth_y_que_el_esquema(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(limite_cuerpo, "MAX_BYTES_CUERPO", 1024)
    _app_con, cliente, _visto = _sin_transporte(tmp_path, monkeypatch)
    grande = '{"model": "' + "x" * 5000 + '"}'
    sin_auth = {"host": "127.0.0.1", "content-type": "application/json"}
    assert (
        cliente.post("/v1/systemone", headers=sin_auth, content=grande).status_code
        == 413
    )
    assert (
        cliente.post("/v1/systemone", headers=CABECERAS, content=grande).status_code
        == 413
    )
    # Under the cap the same request reaches auth, which refuses it first.
    assert (
        cliente.post("/v1/systemone", headers=sin_auth, content="{}").status_code == 401
    )


def test_un_cuerpo_que_no_es_json_es_422(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    respuesta = _cliente(app).post(
        "/v1/systemone",
        headers={**CABECERAS, "content-type": "application/json"},
        content="{no es json",
    )
    assert respuesta.status_code == 422


def test_un_esquema_invalido_es_422_y_no_llega_al_transporte(tmp_path, monkeypatch):
    _app, cliente, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(), al_abrir=_nunca_abre
    )
    respuesta = _post(cliente, cuerpo={"model": "m", "state": "s", "questions": {}})
    assert respuesta.status_code == 422
    assert "questions" in respuesta.text


# --- The adapter, through the route -----------------------------------------


def test_sin_clave_es_500_y_no_abre_nada(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    _instalar_transporte(monkeypatch, RespuestaFalsa(), al_abrir=_nunca_abre)
    respuesta = _post(_cliente(app))
    assert respuesta.status_code == 500
    assert respuesta.json() == {"detail": SIN_CLAVE}


def test_el_200_devuelve_la_respuesta_original(tmp_path, monkeypatch):
    original = _exito(
        extra={"conservado": [1, {"dos": 2}]},
        usage={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
    )
    _app_con, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(trozos=[_cuerpo_json(original)]),
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == 200
    assert respuesta.json() == original


def test_un_200_comprimido_es_502_y_no_se_cuenta(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _cliente_real_que_responde(
        monkeypatch,
        gzip.compress(_cuerpo_json(_exito())),
        {"Content-Encoding": "gzip"},
    )

    respuesta = _post(_cliente(app))

    assert respuesta.status_code == 502
    assert respuesta.json() == {"detail": FALLO_TRANSPORTE}
    assert app.state.uso_v1.llamadas() == []


def test_un_200_que_no_corresponde_es_502(tmp_path, monkeypatch):
    _app_con, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(
            trozos=[_cuerpo_json(_exito(answers={"q": {"type": "noul", "noul": "x"}}))]
        ),
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == 502
    assert respuesta.json() == {"detail": FALLO_TRANSPORTE}


def test_un_fallo_de_red_es_502_sin_filtrar_su_texto(tmp_path, monkeypatch):
    import httpx

    _app_con, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(),
        fallo=httpx.ConnectError(f"sentinel {CLAVE} no se pudo conectar"),
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == 502
    assert respuesta.json() == {"detail": FALLO_TRANSPORTE}
    assert "sentinel" not in respuesta.text
    assert CLAVE not in respuesta.text


@pytest.mark.parametrize("estado", [201, 302, 404, 503])
def test_un_estado_no_listado_es_502(tmp_path, monkeypatch, estado):
    _app_con, cliente, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(estado=estado)
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == 502
    assert respuesta.json() == {"detail": FALLO_TRANSPORTE}


@pytest.mark.parametrize("estado", [400, 401, 402, 403, 422, 429, 500])
def test_un_estado_del_contrato_se_conserva_con_su_detalle(
    tmp_path, monkeypatch, estado
):
    _app_con, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(
            estado=estado,
            trozos=[b"sentinel-cuerpo-del-upstream"],
            cabeceras={"Retry-After": "17"},
        ),
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == estado
    assert respuesta.json() == {"detail": f"TypeSafe upstream error (HTTP {estado})"}
    assert "sentinel" not in respuesta.text
    assert CLAVE not in respuesta.text
    if estado == 429:
        assert respuesta.headers["retry-after"] == "17"
    else:
        assert "retry-after" not in respuesta.headers


def test_un_429_sin_retry_after_no_inventa_la_cabecera(tmp_path, monkeypatch):
    _app_con, cliente, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(estado=429)
    )
    respuesta = _post(cliente)
    assert respuesta.status_code == 429
    assert "retry-after" not in respuesta.headers


def test_lo_que_la_peticion_diga_no_cambia_el_transporte(tmp_path, monkeypatch):
    """No member of the body selects URL, key, proxy, deadline or price."""
    _app_con, cliente, visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(trozos=[_cuerpo_json(_exito())]),
        reloj=RelojFalso(),
    )
    cuerpo = {
        **_peticion_de_trabajo(),
        "url": "https://otro.example/v1/systemone",
        "api_key": "otra-clave",
        "proxy": "http://proxy.example:8080",
        "timeout": 1,
        "price": 99,
    }
    assert _post(cliente, cuerpo=cuerpo).status_code == 200
    assert visto["peticion"]["url"] == "https://api.typesafe.ai/v1/systemone"
    assert visto["peticion"]["headers"]["Authorization"] == f"Bearer {CLAVE}"
    assert visto["timeouts"] == [PLAZO, PLAZO]
    assert visto["constructor"]["trust_env"] is False
    assert visto["constructor"]["follow_redirects"] is False


# --- The one ledger ----------------------------------------------------------


def _grabar_contabilidad(app):
    llamadas = []
    monkeypatch_original = app.state.uso_v1.contar

    def grabar(*args, **kwargs):
        llamadas.append((args, kwargs))
        return monkeypatch_original(*args, **kwargs)

    app.state.uso_v1.contar = grabar
    return llamadas


def test_se_cuenta_una_vez_con_la_identidad_del_contrato(tmp_path, monkeypatch):
    app, cliente, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(trozos=[_cuerpo_json(_exito())])
    )
    llamadas = _grabar_contabilidad(app)

    assert _post(cliente).status_code == 200

    assert llamadas == [
        (
            (
                "systemone",
                "jev-latest",
                Usage(prompt_tokens=10, completion_tokens=2),
            ),
            {"precio": None},
        )
    ]


def test_la_identidad_contada_es_el_modelo_que_respondio(tmp_path, monkeypatch):
    """R8: the ledger records the response model, not the requested one.

    The request says "jev-latest" and the answer says "otro-modelo": counting
    `peticion["model"]` instead of `respuesta["model"]` would read the same here
    only if the two were equal, and they are not.
    """
    app, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(trozos=[_cuerpo_json(_exito(model="otro-modelo"))]),
    )

    assert _post(cliente).status_code == 200

    (llamada,) = app.state.uso_v1.llamadas()
    assert llamada["modelo"] == "otro-modelo"
    assert llamada["modelo"] != _peticion_de_trabajo()["model"]


def test_una_clave_con_permiso_hace_lo_que_dice_su_restriccion(tmp_path, monkeypatch):
    """R1: the scoped keys are admitted or refused here exactly as on chat.

    It is the same gate (`_check_bearer_or_401` → `puerta_de_claves`), so a key
    that names this route with its method passes, and one that does not is
    refused by scope before the body and without touching the transport.
    """
    from multiagentg.domain.clave_api import RESTRINGIDO
    from multiagentg.infrastructure.cerebros import claves_api

    app = _app(tmp_path, monkeypatch)
    monkeypatch.setenv("TYPESAFE_API_KEY", CLAVE)
    cliente = _cliente(app)
    de_systemone = claves_api.crear(
        tmp_path, "systemone", RESTRINGIDO, rutas=("/v1/systemone",), metodos=("POST",)
    )
    de_otra_ruta = claves_api.crear(
        tmp_path, "modelos", RESTRINGIDO, rutas=("/v1/models",), metodos=("GET",)
    )

    # A key of another route: 403 by scope, before the body and the transport.
    _instalar_transporte(monkeypatch, RespuestaFalsa(), al_abrir=_nunca_abre)
    fuera = _post(
        cliente,
        cabeceras={"Authorization": f"Bearer {de_otra_ruta}", "host": "127.0.0.1"},
    )
    assert fuera.status_code == 403
    assert "scope" in fuera.json()["detail"].lower()

    # Its route with its method: admitted, and the same request goes on to the
    # transport (which the normal fake answers).
    _instalar_transporte(monkeypatch, RespuestaFalsa(trozos=[_cuerpo_json(_exito())]))
    dentro = _post(
        cliente,
        cabeceras={"Authorization": f"Bearer {de_systemone}", "host": "127.0.0.1"},
    )
    assert dentro.status_code == 200


def test_el_ledger_real_guarda_el_cero_cero(tmp_path, monkeypatch):
    """A real 0/0 is counted as zero, not dropped as "no usage"."""
    _app_con, cliente, _visto = _con_transporte(
        tmp_path,
        monkeypatch,
        RespuestaFalsa(
            trozos=[_cuerpo_json(_exito(usage={"input_tokens": 0, "output_tokens": 0}))]
        ),
    )
    app = _app_con
    assert _post(cliente).status_code == 200
    (llamada,) = app.state.uso_v1.llamadas()
    assert llamada["perfil"] == "systemone"
    assert llamada["modelo"] == "jev-latest"
    assert llamada["tokens"] == {"prompt_tokens": 0, "completion_tokens": 0}
    assert llamada["dinero"] is None
    assert app.state.uso_v1.resumen()["systemone"]["tokens"] == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
    }
    assert app.state.uso_v1.totales()["tokens"] == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
    }


def test_ningun_fallo_se_cuenta(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    llamadas = _grabar_contabilidad(app)
    cliente = _cliente(app)

    def respuesta(estado=200, cuerpo=None):
        return RespuestaFalsa(
            estado=estado,
            trozos=[_cuerpo_json(cuerpo if cuerpo is not None else _exito())],
        )

    # 422: bad schema, no transport.
    _instalar_transporte(monkeypatch, respuesta(), al_abrir=_nunca_abre)
    assert _post(cliente, cuerpo={"model": "m"}).status_code == 422
    # 500: no key.
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    _instalar_transporte(monkeypatch, respuesta(), al_abrir=_nunca_abre)
    assert _post(cliente).status_code == 500
    # 502: transport failure.
    monkeypatch.setenv("TYPESAFE_API_KEY", CLAVE)
    _instalar_transporte(monkeypatch, RespuestaFalsa(trozos=[b"{"]))
    assert _post(cliente).status_code == 502
    # 502: malformed success.
    _instalar_transporte(
        monkeypatch,
        respuesta(cuerpo=_exito(usage={"input_tokens": True, "output_tokens": 1})),
    )
    assert _post(cliente).status_code == 502
    # 400: preserved upstream error.
    _instalar_transporte(monkeypatch, respuesta(estado=400))
    assert _post(cliente).status_code == 400

    assert llamadas == []


# --- Values that cannot be written back --------------------------------------


def _hondo(niveles):
    return "[" * niveles + "]" * niveles


def _exito_crudo(model='"m"', noul="0.5", extra="0"):
    """A success body written by hand: `json.dumps` cannot write all of these."""
    return (
        f'{{"model": {model}, "answers": {{"q": {{"type": "noul", "noul": {noul}}}}},'
        f' "usage": {{"input_tokens": 1, "output_tokens": 1}}, "extra": {extra}}}'
    ).encode("ascii")


EXITOS_IMPOSIBLES = {
    "noul_nan": _exito_crudo(noul="NaN"),
    "infinito": _exito_crudo(extra="Infinity"),
    "menos_infinito": _exito_crudo(extra="-Infinity"),
    "desbordado": _exito_crudo(noul="1e999"),
    "sustituto_en_el_modelo": _exito_crudo(model='"\\ud800"'),
    "sustituto_en_una_clave": _exito_crudo(extra='{"\\udfff": 1}'),
    "hondo": _exito_crudo(extra=_hondo(500)),
    "hondisimo": _exito_crudo(extra=_hondo(100_000)),
}


@pytest.mark.parametrize("cuerpo", EXITOS_IMPOSIBLES.values(), ids=EXITOS_IMPOSIBLES)
def test_un_200_que_no_se_puede_devolver_es_502_y_no_se_cuenta(
    tmp_path, monkeypatch, cuerpo
):
    app, _cliente_local, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(trozos=[cuerpo])
    )
    cliente = TestClient(
        app, client=("127.0.0.1", 50000), raise_server_exceptions=False
    )

    respuesta = _post(cliente)

    assert respuesta.status_code == 502
    assert respuesta.json() == {"detail": FALLO_TRANSPORTE}
    assert app.state.uso_v1.llamadas() == []


def _peticion_cruda(state='"s"', nombre="q", tipo="noul"):
    return (
        f'{{"model": "m", "state": {state},'
        f' "questions": {{"{nombre}": {{"type": "{tipo}"}}}}}}'
    )


PETICIONES_IMPOSIBLES = {
    "honda": _peticion_cruda(state=_hondo(500)),
    "hondisima": _peticion_cruda(state=_hondo(100_000)),
    "nan": _peticion_cruda(state="[NaN]"),
    "desbordada": _peticion_cruda(state="[1e999]"),
    "sustituto": _peticion_cruda(state='"\\ud800"'),
    # Refused for its type too: the reason would name the question.
    "sustituto_en_un_nombre": _peticion_cruda(nombre="\\ud800", tipo="box"),
}


@pytest.mark.parametrize(
    "cuerpo", PETICIONES_IMPOSIBLES.values(), ids=PETICIONES_IMPOSIBLES
)
def test_una_peticion_que_no_se_puede_reenviar_es_422_sin_llamar(
    tmp_path, monkeypatch, cuerpo
):
    app, _cliente_local, _visto = _sin_transporte(tmp_path, monkeypatch)
    cliente = TestClient(
        app, client=("127.0.0.1", 50000), raise_server_exceptions=False
    )

    respuesta = cliente.post(
        "/v1/systemone",
        headers={**CABECERAS, "content-type": "application/json"},
        content=cuerpo,
    )

    assert respuesta.status_code == 422
    assert app.state.uso_v1.llamadas() == []


def test_la_respuesta_se_pinta_antes_de_contarla(tmp_path, monkeypatch):
    app, _cliente_local, _visto = _con_transporte(
        tmp_path, monkeypatch, RespuestaFalsa(trozos=[_cuerpo_json(_exito())])
    )

    def no_pinta(*_args, **_kwargs):
        raise RuntimeError("the answer cannot be rendered")

    monkeypatch.setattr(systemone_route, "JSONResponse", no_pinta)
    cliente = TestClient(
        app, client=("127.0.0.1", 50000), raise_server_exceptions=False
    )

    assert _post(cliente).status_code == 500
    assert app.state.uso_v1.llamadas() == []


@pytest.mark.parametrize("clave", ["clave-con-ñ", "dos\nlineas"])
def test_una_clave_que_no_cabe_en_una_cabecera_es_500_y_no_abre_nada(
    tmp_path, monkeypatch, clave
):
    app, _cliente_local, _visto = _sin_transporte(tmp_path, monkeypatch)
    monkeypatch.setenv("TYPESAFE_API_KEY", clave)
    cliente = TestClient(
        app, client=("127.0.0.1", 50000), raise_server_exceptions=False
    )

    respuesta = _post(cliente)

    assert respuesta.status_code == 500
    assert respuesta.json() == {"detail": SIN_CLAVE}
