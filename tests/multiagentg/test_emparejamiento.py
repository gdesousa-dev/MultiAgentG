"""Pair-style sign-in: the one-time, five-minute, loopback link (B-37).

The row of the private token channel (P-075) says what the sign-in of a second
client may not be: a copy of the session token. These tests pin the four
properties the audit row asks for, against the app `mag server` builds:

- the link is issued once: issuing again kills the previous one, and a
  redeemed link is spent for good;
- it dies at five minutes (`VIDA_S`), and a dead link is refused;
- only loopback: a request from another address is refused, with the same
  function the rest of the product uses;
- what is left after redeeming is the credential the private channel already
  delivered —the workspace cookie this product mints (`cookie_workspace.py`)—
  and never the token in a page, a URL or a log.

The last test is P-114's: the routes that do ask for a credential still answer
401 and not 404 on the same app where the pairing route hangs, so a new door
cannot shadow or hide the old surface.
"""

import os
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure import canal_token, clave_secretos, proceso_privado
from multiagentg.infrastructure.agent_server import create_app
from multiagentg.infrastructure.agent_server import emparejamiento as emp
from multiagentg.infrastructure.agent_server.cookie_workspace import (
    COOKIE_MAX_AGE_S,
    COOKIE_SAMESITE,
)
from multiagentg.presentation.cli import build_parser, main

TOKEN = "Zq7Wk2" * 7


@pytest.fixture(autouse=True)
def _un_backend_que_funciona(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same guard `test_agent_server_mount.py` uses: when DPAPI does not
    answer on this machine, `clave_secretos` picks its fallback by platform.
    """
    monkeypatch.setattr(clave_secretos, "sys", types.SimpleNamespace(platform="linux"))


def _app(tmp_path, *, emparejar: bool = True):
    return create_app(
        auth_token=TOKEN,
        conversations_path=tmp_path / "conversations",
        workspace_path=tmp_path / "workspace",
        emparejar=emparejar,
    )


def _cliente_de_esta_maquina(app):
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


class _Reloj:
    """A `time` that only answers `monotonic`, at the instant it was built."""

    def __init__(self, ahora: float) -> None:
        self.ahora = ahora

    def monotonic(self) -> float:
        return self.ahora


def test_la_vida_son_los_cinco_minutos_de_la_fila() -> None:
    assert emp.VIDA_S == 300.0


def test_el_codigo_no_es_corto_ni_adivinable() -> None:
    enlace = emp.Emparejamiento().emitir("http://127.0.0.1:8082")
    assert len(enlace.codigo) == emp.CODIGO_CARACTERES
    otro = emp.Emparejamiento().emitir("http://127.0.0.1:8082")
    assert enlace.codigo != otro.codigo


def test_emitir_dos_veces_deja_un_solo_enlace_vivo() -> None:
    pareja = emp.Emparejamiento()
    primero = pareja.emitir("http://127.0.0.1:8082")
    pareja.emitir("http://127.0.0.1:8082")
    vivo = pareja.enlace()
    assert vivo is not None
    assert vivo.codigo != primero.codigo
    assert pareja.canjear(primero.codigo) == emp.DESCONOCIDO


def test_un_enlace_se_gasta_al_canjearse() -> None:
    pareja = emp.Emparejamiento()
    enlace = pareja.emitir("http://127.0.0.1:8082")
    assert pareja.canjear(enlace.codigo) == emp.VALIDO
    assert pareja.canjear(enlace.codigo) == emp.GASTADO
    assert pareja.enlace() is None


def test_un_enlace_caduca_a_los_cinco_minutos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pareja = emp.Emparejamiento()
    vivo = pareja.emitir("http://127.0.0.1:8082")
    muerto = emp.Emparejamiento()
    otro = muerto.emitir("http://127.0.0.1:8082")
    monkeypatch.setattr(emp, "time", _Reloj(vivo.caduca_en - 1))
    assert pareja.canjear(vivo.codigo) == emp.VALIDO

    monkeypatch.setattr(emp, "time", _Reloj(otro.caduca_en + 1))
    assert muerto.canjear(otro.codigo) == emp.CADUCADO
    assert muerto.enlace() is None


def test_la_url_apunta_al_puerto_y_a_la_ruta_del_enlace() -> None:
    enlace = emp.Emparejamiento().emitir("http://127.0.0.1:8082/")
    assert enlace.url.startswith("http://127.0.0.1:8082" + emp.RUTA + "/")
    assert emp.lineas_del_enlace(enlace) == [enlace.url]


def test_sin_emparejar_no_hay_ruta_nueva(tmp_path) -> None:
    app = _app(tmp_path, emparejar=False)
    with _cliente_de_esta_maquina(app) as cliente:
        assert app.state.emparejamiento is None
        ruta = cliente.get(emp.RUTA + "/loquesea")
    assert ruta.status_code == 404


def test_el_enlace_se_canjea_desde_esta_maquina(tmp_path) -> None:
    app = _app(tmp_path)
    pareja = app.state.emparejamiento
    enlace = pareja.emitir("http://127.0.0.1:8082")
    with _cliente_de_esta_maquina(app) as cliente:
        canje = cliente.get(emp.RUTA + "/" + enlace.codigo)
    assert canje.status_code == 200
    galleta = "".join(canje.headers.get_list("set-cookie"))
    assert emp.COOKIE_DEL_ESPACIO in galleta
    # The credential the private channel delivered, in the only form this
    # product gives a browser: hardened, HttpOnly, scoped, never in the page.
    assert TOKEN in galleta
    assert "HttpOnly" in galleta
    assert f"SameSite={COOKIE_SAMESITE}" in galleta
    assert f"Max-Age={COOKIE_MAX_AGE_S}" in galleta
    assert "Path=" + emp.RUTA_DEL_COOKIE in galleta
    assert TOKEN not in canje.text
    assert "<script" not in canje.text.lower()


def test_un_enlace_gastado_o_caducado_se_rechaza(tmp_path) -> None:
    app = _app(tmp_path)
    enlace = app.state.emparejamiento.emitir("http://127.0.0.1:8082")
    with _cliente_de_esta_maquina(app) as cliente:
        bueno = cliente.get(emp.RUTA + "/" + enlace.codigo)
        otra_vez = cliente.get(emp.RUTA + "/" + enlace.codigo)
        desconocido = cliente.get(emp.RUTA + "/no-existe")
    assert bueno.status_code == 200
    assert otra_vez.status_code == 410
    assert desconocido.status_code == 404


def test_solo_loopback_un_cliente_ajeno_no_pasa(tmp_path) -> None:
    app = _app(tmp_path)
    enlace = app.state.emparejamiento.emitir("http://127.0.0.1:8082")
    lejano = TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.8", 50000))
    with lejano as cliente:
        respuesta = cliente.get(
            emp.RUTA + "/" + enlace.codigo, headers={"host": "127.0.0.1"}
        )
    assert respuesta.status_code == 403
    # The refusal is of the caller, not of the link: it is still unspent, and a
    # request from this machine opens it.
    assert app.state.emparejamiento.canjear(enlace.codigo) == emp.VALIDO


def test_las_rutas_con_credencial_siguen_pidiendola(tmp_path) -> None:
    """P-114: the new door hides nothing and shadows nothing."""
    app = _app(tmp_path)
    app.state.emparejamiento.emitir("http://127.0.0.1:8082")
    with _cliente_de_esta_maquina(app) as cliente:
        sin_credencial = cliente.get("/v1/models", headers={"host": "127.0.0.1"})
        con_credencial = cliente.get(
            "/v1/models",
            headers={"host": "127.0.0.1", "authorization": f"Bearer {TOKEN}"},
        )
    assert sin_credencial.status_code == 401
    assert sin_credencial.status_code != 404
    assert con_credencial.status_code != 404


def test_el_parser_admite_pair_y_server_con_pair() -> None:
    pair = build_parser().parse_args(["pair", "--port", "8137"])
    assert pair.command == "pair"
    assert pair.port == 8137
    assert build_parser().parse_args(["server", "--pair"]).pair is True
    # The pairing subcommand is the same server: the only thing `server` has
    # that `pair` does not is the flag that asks for the link explicitly.
    sin_pair = build_parser().parse_args(["server"])
    assert set(vars(pair)) == set(vars(sin_pair)) - {"pair"}


def _arrancar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]):
    """`mag` with the server started and stopped by hand, without a socket."""
    import uvicorn

    from multiagentg.infrastructure.store import sqlite as sqlite_module

    vistos: dict[str, object] = {}

    async def _arrancar_vacio(self) -> None:
        return None

    class _ServidorRegistrado:
        """Capture the configured app instead of opening a real listener."""

        def __init__(self, config):
            self.config = config

        def run(self):
            vistos["app"] = self.config.app

    monkeypatch.setattr(canal_token, "read", lambda *a, **k: (TOKEN, None))
    monkeypatch.setattr(proceso_privado, "no_volcable", lambda: True)
    monkeypatch.setattr(uvicorn, "Server", _ServidorRegistrado)
    monkeypatch.setattr(sqlite_module.SqliteStore, "start", _arrancar_vacio)
    monkeypatch.chdir(tmp_path)
    # `mag server` fixes OH_SECRET_KEY and OH_PERSISTENCE_DIR in the process
    # environment where it runs (P-027, P-030), both pointing at the state
    # directory this probe hands it. Left as they are, a later test's CLI
    # subprocess inherits them and reads a cipher key created for a folder that
    # no longer exists (P-131). Declaring them here is what makes monkeypatch
    # restore them on teardown, as chdir already is.
    # `mag server` fixes OH_SECRET_KEY and OH_PERSISTENCE_DIR in the process
    # environment where it runs (P-027, P-030), both pointing at the state
    # directory this probe hands it. Left in place, a later test's CLI
    # subprocess inherits them and asks for a cipher key created for a folder
    # that no longer exists, which fails with the 503-shaped error of P-131.
    # Declaring them before running puts monkeypatch on their side, so it
    # restores on teardown whatever was there before the probe; popping after
    # the run is what keeps the run from leaving its own keys behind.
    for nombre in ("OH_SECRET_KEY", "OH_PERSISTENCE_DIR"):
        if nombre in os.environ:
            monkeypatch.setenv(nombre, os.environ[nombre])
        else:
            monkeypatch.delenv(nombre, raising=False)
    codigo = main(argv)
    for nombre in ("OH_SECRET_KEY", "OH_PERSISTENCE_DIR"):
        os.environ.pop(nombre, None)
    return codigo, vistos


def test_mag_pair_emite_un_enlace_y_lo_imprime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    codigo, vistos = _arrancar(
        tmp_path, monkeypatch, ["pair", "--port", "8137", "--data-dir", str(tmp_path)]
    )
    assert codigo == 0
    salida = capsys.readouterr().out
    assert "http://127.0.0.1:8137" + emp.RUTA + "/" in salida
    # What was printed is the link the server really holds, and only one: the
    # same code the printed URL names is still the live one.
    url = next(
        linea.strip() for linea in salida.splitlines() if emp.RUTA + "/" in linea
    )
    enlace = vistos["app"].state.emparejamiento.enlace()
    assert enlace is not None
    assert enlace.url == url
    assert TOKEN not in salida


def test_mag_server_sin_pair_no_emite_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    codigo, vistos = _arrancar(
        tmp_path,
        monkeypatch,
        ["server", "--port", "8138", "--data-dir", str(tmp_path)],
    )
    assert codigo == 0
    assert emp.RUTA not in capsys.readouterr().out
    assert vistos["app"].state.emparejamiento is None
