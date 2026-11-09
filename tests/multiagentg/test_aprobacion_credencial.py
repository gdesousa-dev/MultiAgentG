"""La credencial de aprobación, distinta del token de sesión (P-075).

Lo que el dueño pidió el 2026-11-07 y lo que aquí se comprueba: otra credencial
para `/api/confirmaciones` y `/api/modos`, vinculada a la instancia (solo este
servidor la admite), de alcance mínimo (en ninguna otra ruta), que no sustituye
al token general, que no se reutiliza entre arranques y que se invalida al
cerrar.
"""

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure import clave_secretos
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.api import aprobacion
from multiagentg.infrastructure.api.aprobacion import (
    APPROVAL,
    OUT_OF_SCOPE,
    SESSION,
    credential,
    is_approval_route,
    verdict,
)

CABECERAS = {"host": "127.0.0.1"}
SESION = "token-de-sesion"
APROBACION = "credencial-de-aprobacion"


def _cliente(app, *, approval: str | None = None, session: str | None = None):
    cabeceras = dict(CABECERAS)
    if approval is not None:
        cabeceras["Authorization"] = f"Bearer {approval}"
    elif session is not None:
        cabeceras["Authorization"] = f"Bearer {session}"
    return TestClient(app, client=("127.0.0.1", 50000)), cabeceras


def _app(tmp_path, monkeypatch, *, sesion=SESION, aprobacion=APROBACION):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return create_app(auth_token=sesion, approval_token=aprobacion)


# --- La decisión en sí --------------------------------------------------------


def test_la_credencial_de_aprobacion_no_es_el_token_de_sesion():
    assert APROBACION != SESION
    assert verdict(APROBACION, "/api/modos", SESION, APROBACION) == APPROVAL
    assert verdict(SESION, "/api/modos", SESION, APROBACION) == SESSION


def test_si_el_lanzador_manda_la_misma_credencial_se_acuña_otra(tmp_path, monkeypatch):
    # «Distinta del token general» no es una convención: si llega la misma
    # cadena, el servidor no se queda con ella.
    app = _app(tmp_path, monkeypatch, sesion="igual", aprobacion="igual")
    assert app.state.auth_token == "igual"
    assert app.state.approval_token != "igual"
    assert app.state.approval_token


def test_cada_arranque_acuña_la_suya(tmp_path, monkeypatch):
    # El lanzador no da ninguna: cada servidor se hace la suya.
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "uno"))
    uno = create_app(auth_token="sesion-uno")
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "dos"))
    dos = create_app(auth_token="sesion-dos")
    assert uno.state.approval_token
    assert uno.state.approval_token != dos.state.approval_token


def test_la_credencial_se_invalida_al_cerrar(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    credencial = app.state.approval_token
    with TestClient(app, client=("127.0.0.1", 50000)) as cliente:
        cabeza = {**CABECERAS, "Authorization": f"Bearer {credencial}"}
        assert cliente.get("/api/modos", headers=cabeza).status_code == 200
    assert app.state.approval_token is None


def test_no_se_guarda_en_ningun_sitio(tmp_path, monkeypatch):
    """Ni en el estado ni en ningún fichero que el arranque haya escrito."""
    app = _app(tmp_path, monkeypatch)
    credencial = app.state.approval_token
    assert credencial
    # La clave de los secretos del estado sí se escribe: la de aprobación, no.
    clave_secretos.clave_de_secretos(tmp_path)
    for ruta in tmp_path.rglob("*"):
        if ruta.is_file():
            assert credencial not in ruta.read_text(errors="replace")
    assert clave_secretos.nombres_de_claves(tmp_path) == []


# --- Las rutas que la admiten ------------------------------------------------


def test_los_modos_admiten_la_credencial_de_aprobacion(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app, approval=APROBACION)
    respuesta = cliente.get("/api/modos", headers=cabeza)
    assert respuesta.status_code == 200
    assert "agent" in respuesta.json()


def test_los_modos_siguen_admitiendo_el_token_general(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app, session=SESION)
    assert cliente.get("/api/modos", headers=cabeza).status_code == 200
    assert (
        cliente.put(
            "/api/modos", json={"permission": "preguntar"}, headers=cabeza
        ).status_code
        == 200
    )


def test_los_modos_con_la_credencial_cambian_el_modo(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app, approval=APROBACION)
    assert (
        cliente.put(
            "/api/modos", json={"permission": "preguntar"}, headers=cabeza
        ).status_code
        == 200
    )


def test_sin_credencial_valida_los_modos_no_abren(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app)
    assert cliente.get("/api/modos", headers=cabeza).status_code == 401
    assert (
        cliente.get(
            "/api/modos", headers={**CABECERAS, "Authorization": "Bearer otra"}
        ).status_code
        == 401
    )


# La bandeja de confirmaciones solo existe en la rama con vendor, así que sus
# dos casos (con la credencial de aprobación y con el token general) se miden
# contra el servidor de verdad en `test_p075_canal_en_vivo.py`.


def test_la_credencial_de_aprobacion_no_abre_las_demas_rutas(tmp_path, monkeypatch):
    """Alcance mínimo: con ella no se entra a nada que no sea lo suyo."""
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app, approval=APROBACION)
    for ruta in ("/api/prefs", "/api/brains", "/v1/models", "/api/boveda"):
        respuesta = cliente.get(ruta, headers=cabeza)
        assert respuesta.status_code == 403, ruta
        assert respuesta.json() == {"detail": aprobacion.SCOPE_MESSAGE}


def test_el_alcance_minimo_llega_tambien_a_las_rutas_con_cuerpo(tmp_path, monkeypatch):
    # La que se comprueba antes de validar el cuerpo (middleware) da el mismo
    # 403 por alcance, no un 401.
    app = _app(tmp_path, monkeypatch)
    cliente, cabeza = _cliente(app, approval=APROBACION)
    respuesta = cliente.put(
        "/api/prefs", json={"general": {"wrap_lines": True}}, headers=cabeza
    )
    assert respuesta.status_code == 403
    assert respuesta.json() == {"detail": aprobacion.SCOPE_MESSAGE}


# --- La decisión pura --------------------------------------------------------


def test_las_cabeceras_por_las_que_entra_la_credencial():
    class Cabeceras(dict):
        def get(self, clave, por_defecto=None):
            for nombre, valor in self.items():
                if nombre.lower() == clave.lower():
                    return valor
            return por_defecto

    assert credential(Cabeceras({"Authorization": "Bearer abc"})) == "abc"
    assert credential(Cabeceras({"X-Session-API-Key": "abc"})) == "abc"
    assert credential(Cabeceras({aprobacion.HEADER: "abc"})) == "abc"
    assert credential(Cabeceras()) is None
    assert credential(Cabeceras({"Authorization": "Basic abc"})) is None


def test_las_rutas_de_aprobacion_son_las_del_dueno():
    assert is_approval_route("/api/modos")
    assert is_approval_route("/api/confirmaciones")
    assert is_approval_route("/api/confirmaciones/abc123")
    assert is_approval_route("/api/confirmaciones/abc123/denegar")
    assert not is_approval_route("/api/prefs")
    assert not is_approval_route("/api/confirmaciones-ajenas")
    assert not is_approval_route("/v1/chat/completions")


def test_un_token_que_no_es_ninguna_de_las_dos_no_es_nada():
    assert verdict("otra-cosa", "/api/modos", SESION, APROBACION) == ""
    assert verdict(None, "/api/modos", SESION, APROBACION) == ""
    assert verdict("otra-cosa", "/api/prefs", SESION, APROBACION) == ""


def test_fuera_de_su_ruta_la_credencial_sigue_siendo_la_de_aprobacion():
    # No es un token desconocido: es esta credencial, fuera de su alcance.
    assert verdict(APROBACION, "/api/prefs", SESION, APROBACION) == OUT_OF_SCOPE


def test_la_comparacion_es_en_tiempo_constante_y_soporta_no_ascii():
    from multiagentg.infrastructure.api.security import SecurityError

    with pytest.raises(SecurityError) as error:
        aprobacion.authorize(
            "ñojo", "/api/prefs", "127.0.0.1", "127.0.0.1", None, SESION, APROBACION
        )
    assert error.value.status_code == 401
