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
import sys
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
from multiagentg.presentation import cli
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


AVISO_SIN_QR = "Aviso: QR no disponible; se conserva el enlace textual.\n"
SENTINELA = "sentinel-must-not-leak-038"


class _FlujoDoble:
    """A text stream that encodes like a console and can fail like a broken one."""

    def __init__(self, encoding: str = "utf-8") -> None:
        self.encoding = encoding
        self.escrito = ""
        self.intentos = 0

    def write(self, texto: str) -> int:
        self.intentos += 1
        texto.encode(self.encoding)  # the failure of the real stream, same type
        self.escrito += texto
        return len(texto)

    def isatty(self) -> bool:
        return False

    def flush(self) -> None:
        return None


class _FlujoQueFallaUnaVez(_FlujoDoble):
    def __init__(self) -> None:
        super().__init__()
        self._fallo = True

    def write(self, texto: str) -> int:
        if self._fallo:
            self._fallo = False
            self.intentos += 1
            raise RuntimeError(f"{SENTINELA} {TOKEN}")
        return super().write(texto)


class _FlujoRoto(_FlujoDoble):
    def write(self, texto: str) -> int:
        self.intentos += 1
        raise RuntimeError(f"{SENTINELA} {TOKEN}")


class _FlujoQueFallaCon(_FlujoDoble):
    """Fails the first write that carries `aguja`, then works like a stream."""

    def __init__(self, aguja: str) -> None:
        super().__init__()
        self._aguja = aguja

    def write(self, texto: str) -> int:
        if self._aguja and self._aguja in texto:
            self._aguja = ""
            self.intentos += 1
            raise RuntimeError(f"{SENTINELA} {TOKEN}")
        return super().write(texto)


def _imprimir(flujo, app=None):
    """The shared pairing output of both CLI forms, without a server around it."""
    if app is None:
        app = types.SimpleNamespace(
            state=types.SimpleNamespace(emparejamiento=emp.Emparejamiento())
        )
    montaje = types.SimpleNamespace(host="127.0.0.1", port=8137)
    args = build_parser().parse_args(["pair"])
    cli._imprimir_enlace_de_emparejamiento(args, app, montaje, flujo)
    return app


def test_no_site_still_says_there_is_no_qr() -> None:
    for ruta in (Path(cli.__file__), Path(emp.__file__)):
        texto = ruta.read_text(encoding="utf-8")
        assert "no hay codificador de QR" not in texto, ruta
        assert "No QR is rendered" not in texto, ruta
        assert "No encoder is vendored" not in texto, ruta


def test_a_broken_encoder_keeps_the_text_link_with_the_constant_warning(
    monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    from multiagentg.infrastructure.agent_server import pair_qr

    def roto(url, stream):
        raise RuntimeError(f"{SENTINELA} {TOKEN} {url}")

    monkeypatch.setattr(pair_qr, "escribir", roto)
    flujo = _FlujoDoble()
    app = _imprimir(flujo)
    assert flujo.escrito.count(AVISO_SIN_QR) == 1
    enlace = app.state.emparejamiento.enlace()
    assert enlace is not None
    assert enlace.url in flujo.escrito
    assert "    abre el enlace en esta máquina.\n" in flujo.escrito
    assert SENTINELA not in flujo.escrito
    assert TOKEN not in flujo.escrito
    assert "Traceback" not in flujo.escrito
    assert SENTINELA not in caplog.text


def test_a_legacy_stream_falls_back_to_the_text_link() -> None:
    flujo = _FlujoDoble("cp1252")
    _imprimir(flujo)
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito
    assert "    abre el enlace en esta máquina.\n" in flujo.escrito


def test_a_stream_that_fails_once_still_receives_the_fallback() -> None:
    flujo = _FlujoQueFallaUnaVez()
    _imprimir(flujo)
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito


def test_a_stream_that_always_fails_swallows_every_write() -> None:
    flujo = _FlujoRoto()
    _imprimir(flujo)  # nothing escapes the pairing output
    assert flujo.intentos > 1


class _FlujoMuertoDesde(_FlujoDoble):
    """Works until the first write that carries `aguja`; from then on, never."""

    def __init__(self, aguja: str, *, tty: bool = False) -> None:
        super().__init__()
        self._aguja = aguja
        self._tty = tty
        self.muerto = False

    def write(self, texto: str) -> int:
        self.muerto = self.muerto or self._aguja in texto
        if self.muerto:
            self.intentos += 1
            raise RuntimeError(f"{SENTINELA} {TOKEN}")
        return super().write(texto)

    def isatty(self) -> bool:
        return self._tty


@pytest.mark.parametrize(
    ("aguja", "tty"),
    [("enlace de emparejamiento", False), ("\u2588", True)],
    ids=["from-the-header", "terminal-mid-row"],
)
def test_a_stream_that_dies_for_good_still_starts_the_server_and_redeems(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aguja: str, tty: bool
) -> None:
    flujo = _FlujoMuertoDesde(aguja, tty=tty)
    monkeypatch.setattr(sys, "stdout", flujo)
    codigo, vistos = _arrancar(
        tmp_path, monkeypatch, ["pair", "--data-dir", str(tmp_path)]
    )
    assert codigo == 0
    # It did die, and after the start banner: nothing of the link got out.
    assert flujo.muerto
    assert "MultiAgentG server en" in flujo.escrito
    assert "/pair/" not in flujo.escrito
    assert SENTINELA not in flujo.escrito
    app = vistos["app"]
    enlace = app.state.emparejamiento.enlace()
    assert enlace is not None
    with _cliente_de_esta_maquina(app) as cliente:
        canje = cliente.get(emp.RUTA + "/" + enlace.codigo)
    assert canje.status_code == 200


class _TerminalQueCortaUnaFila(_FlujoDoble):
    """A terminal whose write fails once, in the middle of a row of the drawing."""

    def __init__(self) -> None:
        super().__init__()
        self._bloques = 0

    def write(self, texto: str) -> int:
        if texto in ("\u00a0", "\u2580", "\u2584", "\u2588"):
            self._bloques += 1
            if self._bloques == 10:
                raise RuntimeError(f"{SENTINELA} {TOKEN}")
        return super().write(texto)

    def isatty(self) -> bool:
        return True


def test_a_terminal_row_cut_short_is_closed_before_the_warning() -> None:
    flujo = _TerminalQueCortaUnaFila()
    _imprimir(flujo)
    # The colours of the drawing are reset and the warning gets its own line.
    assert "\x1b[38;5;255m" in flujo.escrito
    assert "\x1b[0m\n" + AVISO_SIN_QR in flujo.escrito
    assert "    abre el enlace en esta máquina.\n" in flujo.escrito
    assert SENTINELA not in flujo.escrito


def test_a_plain_row_cut_short_is_closed_without_escapes() -> None:
    # A redirected legacy code page takes the first rows and fails mid-row.
    flujo = _FlujoDoble("cp1252")
    _imprimir(flujo)
    assert "\n" + AVISO_SIN_QR in flujo.escrito
    assert "\x1b" not in flujo.escrito


def test_a_stream_that_cannot_say_if_it_is_a_terminal_keeps_the_text_link() -> None:
    class SinRespuesta(_FlujoDoble):
        def isatty(self) -> bool:
            raise ValueError(SENTINELA)

    flujo = SinRespuesta()
    _imprimir(flujo)  # nothing escapes
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito
    assert SENTINELA not in flujo.escrito


def test_a_missing_encoder_keeps_the_text_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from multiagentg.infrastructure import agent_server

    monkeypatch.delitem(sys.modules, f"{agent_server.__name__}.pair_qr", raising=False)
    monkeypatch.delattr(agent_server, "pair_qr", raising=False)
    monkeypatch.setitem(sys.modules, "qrcode", None)  # the import itself fails
    flujo = _FlujoDoble()
    _imprimir(flujo)  # nothing escapes
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito


@pytest.mark.parametrize(
    "aguja", ["enlace de emparejamiento", "/pair/", "escanea el QR"]
)
def test_every_write_of_the_pairing_output_is_contained(aguja: str) -> None:
    flujo = _FlujoQueFallaCon(aguja)
    _imprimir(flujo)
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito
    assert "    abre el enlace en esta máquina.\n" in flujo.escrito
    assert flujo.escrito.count("enlace de emparejamiento (un solo uso") == 1
    assert SENTINELA not in flujo.escrito
    assert TOKEN not in flujo.escrito


def test_a_server_without_pairing_says_so_and_does_not_fail() -> None:
    flujo = _FlujoDoble()
    app = types.SimpleNamespace(state=types.SimpleNamespace(emparejamiento=None))
    _imprimir(flujo, app)
    assert "no quedó montado" in flujo.escrito
    assert "/pair/" not in flujo.escrito


def test_a_server_without_pairing_survives_a_broken_stream() -> None:
    app = types.SimpleNamespace(state=types.SimpleNamespace(emparejamiento=None))
    _imprimir(_FlujoRoto(), app)  # nothing escapes


@pytest.mark.parametrize("argv", (["pair"], ["server", "--pair"]))
def test_both_forms_draw_the_qr_of_the_issued_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, argv: list[str]
) -> None:
    from multiagentg.infrastructure.agent_server import pair_qr

    dibujados: list[str] = []
    real = pair_qr.escribir

    def espia(url, stream):
        dibujados.append(url)
        real(url, stream)

    monkeypatch.setattr(pair_qr, "escribir", espia)
    codigo, vistos = _arrancar(
        tmp_path, monkeypatch, [*argv, "--data-dir", str(tmp_path)]
    )
    assert codigo == 0
    enlace = vistos["app"].state.emparejamiento.enlace()
    assert enlace is not None
    assert dibujados == [enlace.url]
    salida = capsys.readouterr().out
    assert enlace.url in salida
    assert "enlace de emparejamiento (un solo uso, caduca en 5 minutos)" in salida
    assert "escanea el QR o abre el enlace en esta máquina" in salida
    assert "no hay codificador de QR" not in salida
    assert "se imprime como texto" not in salida
    assert enlace.codigo not in salida.replace(enlace.url, "")
    assert TOKEN not in salida


def test_a_broken_qr_still_starts_the_server_and_redeems_the_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from multiagentg.infrastructure.agent_server import pair_qr

    def roto(url, stream):
        raise RuntimeError(f"{SENTINELA} {TOKEN}")

    monkeypatch.setattr(pair_qr, "escribir", roto)
    codigo, vistos = _arrancar(
        tmp_path, monkeypatch, ["pair", "--data-dir", str(tmp_path)]
    )
    assert codigo == 0
    app = vistos["app"]
    salida = capsys.readouterr().out
    assert AVISO_SIN_QR in salida
    assert SENTINELA not in salida
    assert TOKEN not in salida
    assert "Traceback" not in salida
    enlace = app.state.emparejamiento.enlace()
    assert enlace is not None
    with _cliente_de_esta_maquina(app) as cliente:
        canje = cliente.get(emp.RUTA + "/" + enlace.codigo)
    assert canje.status_code == 200


def test_a_legacy_console_still_starts_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flujo = _FlujoDoble("cp1252")
    monkeypatch.setattr(sys, "stdout", flujo)
    codigo, vistos = _arrancar(
        tmp_path, monkeypatch, ["pair", "--data-dir", str(tmp_path)]
    )
    assert codigo == 0
    assert vistos["app"] is not None
    assert AVISO_SIN_QR in flujo.escrito
    assert "/pair/" in flujo.escrito
