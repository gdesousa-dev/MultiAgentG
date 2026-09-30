"""Límite de intentos del desbloqueo de la bóveda (P-033).

Sin límite, `POST /api/boveda/desbloquear` es un oráculo de la maestra que se
puede golpear sin freno (y cada intento cuesta un KDF de 600 000 iteraciones).
"""

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.limite_intentos import LimiteIntentos
from multiagentg.infrastructure.boveda import boveda

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
MAESTRA = "maestra-larga-1"


class Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


def test_los_primeros_intentos_pasan_y_el_siguiente_espera():
    reloj = Reloj()
    limite = LimiteIntentos(maximo=3, bloqueo_base_s=30, reloj=reloj)
    assert [limite.reservar() for _ in range(3)] == [0.0, 0.0, 0.0]
    assert limite.reservar() == pytest.approx(30)
    reloj.ahora += 10
    assert limite.reservar() == pytest.approx(20)


def test_pasado_el_bloqueo_se_puede_intentar_y_el_siguiente_dura_el_doble():
    reloj = Reloj()
    limite = LimiteIntentos(maximo=2, bloqueo_base_s=30, reloj=reloj)
    assert limite.reservar() == 0.0
    assert limite.reservar() == 0.0
    assert limite.reservar() > 0
    reloj.ahora += 30
    assert limite.reservar() == 0.0
    assert limite.reservar() == pytest.approx(60)
    reloj.ahora += 60
    assert limite.reservar() == 0.0
    assert limite.reservar() == pytest.approx(120)


def test_el_bloqueo_tiene_techo():
    reloj = Reloj()
    limite = LimiteIntentos(maximo=1, bloqueo_base_s=30, bloqueo_max_s=100, reloj=reloj)
    for _ in range(10):
        limite.reservar()
        reloj.ahora += 1000
    limite.reservar()
    assert limite.reservar() == pytest.approx(100)


def test_un_acierto_reinicia_la_cuenta():
    reloj = Reloj()
    limite = LimiteIntentos(maximo=2, bloqueo_base_s=30, reloj=reloj)
    assert limite.reservar() == 0.0
    limite.acierto()
    assert limite.reservar() == 0.0
    assert limite.reservar() == 0.0
    assert limite.reservar() > 0


def _app_con_boveda(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(boveda, "ITERACIONES", 1000)
    cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
    crear = cliente.post("/api/boveda/crear", headers=HEADERS, json={"clave": MAESTRA})
    assert crear.status_code == 200
    return cliente


def _desbloquear(cliente, clave):
    return cliente.post(
        "/api/boveda/desbloquear", headers=HEADERS, json={"clave": clave}
    )


def test_tras_cinco_fallos_se_bloquea_aunque_la_maestra_sea_buena(
    tmp_path, monkeypatch
):
    cliente = _app_con_boveda(tmp_path, monkeypatch)
    derivaciones = []
    derivar = boveda._derivar

    def contar(password, sal):
        derivaciones.append(password)
        return derivar(password, sal)

    monkeypatch.setattr(boveda, "_derivar", contar)
    for _ in range(5):
        assert _desbloquear(cliente, "mal").status_code == 401
    bloqueado = _desbloquear(cliente, "mal")
    assert bloqueado.status_code == 429
    assert int(bloqueado.headers["retry-after"]) > 0
    # Bloqueado es bloqueado: la maestra buena tampoco pasa, y ni siquiera se
    # paga el KDF del intento rechazado.
    assert _desbloquear(cliente, MAESTRA).status_code == 429
    assert derivaciones == ["mal"] * 5
    assert cliente.get("/api/boveda", headers=HEADERS).json()["desbloqueada"] is False


def test_un_acierto_antes_del_tope_reinicia_el_contador(tmp_path, monkeypatch):
    cliente = _app_con_boveda(tmp_path, monkeypatch)
    for _ in range(4):
        assert _desbloquear(cliente, "mal").status_code == 401
    assert _desbloquear(cliente, MAESTRA).status_code == 200
    for _ in range(4):
        assert _desbloquear(cliente, "mal").status_code == 401


def test_el_bloqueo_se_levanta_con_el_tiempo(tmp_path, monkeypatch):
    cliente = _app_con_boveda(tmp_path, monkeypatch)
    reloj = Reloj()
    cliente.app.state.limite_boveda = LimiteIntentos(maximo=2, reloj=reloj)
    assert _desbloquear(cliente, "mal").status_code == 401
    assert _desbloquear(cliente, "mal").status_code == 401
    assert _desbloquear(cliente, MAESTRA).status_code == 429
    reloj.ahora += 31
    assert _desbloquear(cliente, MAESTRA).status_code == 200
