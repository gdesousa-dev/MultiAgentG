"""The body of the Code Mode tool, without the vendor on the path (B-24).

The suite runs without the vendored SDK, so this exercises the half that loads
without it: the policy of the two layers, the deny half of the gate, the
runtime on the Node of PATH, the line protocol, the product's own `fetch`, the
one accounting and the isolated run folder. What needs the real mount —the
tool registered, a conversation calling it, the session namespace over the
vendored services— is in `test_vendor_codemode.py`.

**The JavaScript here is really executed.** The interpreter is the Node on
PATH of this machine, not a stub, and the assertions read what it answers: what
the script returns, what its console says, which globals it does NOT have and
which requests the host refused. Nothing here talks to a model: there is no LLM
in this file. A machine without Node skips those cases with the reason, instead
of failing, and the same cases run in CI where Node is installed.
"""

import json
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from multiagentg.domain.risk import SecurityRisk
from multiagentg.infrastructure.agent_server import codemode_body as cuerpo
from tests.multiagentg.destinos_falsos import PUBLICO, resolver_nombres

NODO = shutil.which("node")
necesita_nodo = pytest.mark.skipif(
    NODO is None, reason="no JavaScript runtime (node) on PATH"
)

PAGINA = (
    "<html><head><title>Pagina</title></head><body>"
    "<h1>MARCA-DE-LA-PAGINA</h1></body></html>"
)


def _estado(tmp_path, monkeypatch, prefs="", permisos=""):
    """One state dir with what the gate and the policy read from it."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(home))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    if prefs:
        (home / "prefs.toml").write_text(prefs, encoding="utf-8")
    if permisos:
        (home / "permisos.toml").write_text(permisos, encoding="utf-8")
    return home


def _en_bypass(tmp_path, monkeypatch, prefs=""):
    """One state in `bypass`: the mode that lets a run through without asking.

    It is the mode the positive cases need, and it changes nothing about what
    the gate decides: a `deny` rule still denies, and the destination rules of
    `fetch` are the same in every mode.
    """
    return _estado(
        tmp_path,
        monkeypatch,
        prefs='[agent]\nmode = "build"\npermission = "bypass"\n' + prefs,
    )


class _Contador:
    """The one accounting, as the mount hands it over: it records what it counts."""

    def __init__(self):
        self.llamadas: list[tuple] = []

    def contar_consulta(self, perfil, modelo, dinero=None, ambitos=None, ahora=None):
        self.llamadas.append((perfil, modelo, dinero))


def _respuesta(texto: str) -> dict:
    return json.loads(texto)


def _correr(codigo: str):
    return cuerpo.ejecutar(codigo, cwd=None, conversacion=None)


def _explotar_si_lanza(monkeypatch):
    """A spawn that must never happen: a refused run leaves no process behind."""

    def prohibido(*args, **kwargs):
        raise AssertionError("a refused run must not start a process")

    monkeypatch.setattr(cuerpo.subprocess, "Popen", prohibido)


# --- The policy of the two layers ----------------------------------------------


def test_without_a_section_the_defaults_are_in_force(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    politica = cuerpo.politica_de_ejecucion(None)
    assert politica.max_code_bytes == 64_000
    assert politica.timeout_s == 60
    assert politica.cost_per_execution is None


def test_the_state_layer_declares_the_caps_and_the_price(tmp_path, monkeypatch):
    _estado(
        tmp_path,
        monkeypatch,
        prefs="[code_mode]\nmax_code_bytes = 1000\ntimeout_s = 30\n"
        "cost_per_execution = 0.5\n",
    )
    politica = cuerpo.politica_de_ejecucion(None)
    assert politica.max_code_bytes == 1000
    assert politica.timeout_s == 30
    assert politica.cost_per_execution == 0.5


def test_the_project_layer_wins_key_by_key(tmp_path, monkeypatch):
    _estado(
        tmp_path,
        monkeypatch,
        prefs="[code_mode]\nmax_code_bytes = 1000\ntimeout_s = 30\n",
    )
    proyecto = tmp_path / "proyecto"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "prefs.toml").write_text(
        "[code_mode]\ntimeout_s = 5\n", encoding="utf-8"
    )
    politica = cuerpo.politica_de_ejecucion(str(proyecto))
    assert politica.timeout_s == 5
    assert politica.max_code_bytes == 1000


def test_a_malformed_value_keeps_the_defaults_and_says_so(
    tmp_path, monkeypatch, caplog
):
    _estado(tmp_path, monkeypatch, prefs='[code_mode]\ntimeout_s = "pronto"\n')
    with caplog.at_level("WARNING"):
        politica = cuerpo.politica_de_ejecucion(None)
    assert politica.timeout_s == 60
    assert "code_mode invalid" in caplog.text


# --- The deny half, before anything runs ---------------------------------------


@pytest.mark.parametrize("permiso", ("preguntar", "automatico", "bypass"))
def test_a_deny_rule_removes_code_mode_in_every_mode(tmp_path, monkeypatch, permiso):
    _estado(
        tmp_path,
        monkeypatch,
        prefs=f'[agent]\nmode = "build"\npermission = "{permiso}"\n',
        permisos='[[reglas]]\nherramienta = "execute"\npatron = "*"\n'
        'veredicto = "deny"\n',
    )
    _explotar_si_lanza(monkeypatch)
    respuesta = _correr("return 1;")
    assert respuesta.error is True
    assert "denegado" in respuesta.texto
    assert "execute" in respuesta.texto


def test_the_plan_mode_refuses_a_run(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch, prefs='[agent]\nmode = "plan"\n')
    _explotar_si_lanza(monkeypatch)
    assert _correr("return 1;").error is True


def test_a_script_over_the_cap_is_refused_without_running(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch, prefs="[code_mode]\nmax_code_bytes = 10\n")
    _explotar_si_lanza(monkeypatch)
    respuesta = _correr("return " + "1+" * 20 + "1;")
    assert respuesta.error is True
    assert "cap" in respuesta.texto


def test_with_empty_code_nothing_runs(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    _explotar_si_lanza(monkeypatch)
    assert _correr("   \n  ").error is True


# --- The run, with the JavaScript runtime of this machine ----------------------


@necesita_nodo
def test_a_run_returns_what_the_script_returns(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = _correr("const a = 6; return a * 7;")
    cuerpo_json = _respuesta(respuesta.texto)
    assert respuesta.error is False
    assert cuerpo_json["ok"] is True
    assert cuerpo_json["valor"] == 42


@necesita_nodo
def test_the_runtime_has_no_timers_no_process_no_imports(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    sonda = "\n".join(
        [
            "const visto = {};",
            "visto.setTimeout = typeof setTimeout;",
            "visto.setInterval = typeof setInterval;",
            "visto.queueMicrotask = typeof queueMicrotask;",
            "visto.process = typeof process;",
            "visto.require = typeof require;",
            "visto.module = typeof module;",
            "try { require('node:fs'); visto.require_llamo = 'SI'; }",
            "catch (e) { visto.require_llamo = e.constructor.name; }",
            "try { await import('node:fs'); visto.import_llamo = 'SI'; }",
            "catch (e) { visto.import_llamo = e.constructor.name; }",
            "visto.tools = typeof tools;",
            "visto.session = typeof session;",
            "visto.fetch = typeof fetch;",
            "return visto;",
        ]
    )
    visto = _respuesta(_correr(sonda).texto)["valor"]
    for nombre in (
        "setTimeout",
        "setInterval",
        "queueMicrotask",
        "process",
        "require",
        "module",
    ):
        assert visto[nombre] == "undefined", nombre
    assert visto["require_llamo"] == "ReferenceError"
    # A dynamic import does not resolve: the hook refuses every specifier.
    assert visto["import_llamo"] != "SI"
    assert visto["tools"] == "object"
    assert visto["session"] == "object"
    assert visto["fetch"] == "function"


@necesita_nodo
def test_the_console_of_the_script_comes_back_in_the_answer(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = _respuesta(_correr("console.log('hola'); return 'fin';").texto)
    assert respuesta["valor"] == "fin"
    assert "hola" in respuesta["consola"]


@necesita_nodo
def test_a_script_that_throws_is_an_error_answer(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = _correr("throw new Error('fallo de prueba');")
    assert respuesta.error is True
    assert "fallo de prueba" in respuesta.texto


@necesita_nodo
def test_a_script_that_never_ends_is_killed_at_the_deadline(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch, prefs="[code_mode]\ntimeout_s = 2\n")
    inicio = __import__("time").monotonic()
    respuesta = _respuesta(_correr("while (true) {}").texto)
    gastado = __import__("time").monotonic() - inicio
    assert respuesta["tiempo_agotado"] is True
    assert gastado < 60


@necesita_nodo
def test_close_reaps_the_owned_runtime_if_the_first_wait_times_out(
    tmp_path, monkeypatch
):
    _estado(tmp_path, monkeypatch, prefs="[code_mode]\ntimeout_s = 1\n")
    original = subprocess.Popen
    externo = original(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    procesos = []
    esperas = {}
    llamadas = []

    def espia(*args, **kwargs):
        proceso = original(*args, **kwargs)
        procesos.append(proceso)
        esperar = proceso.wait
        esperas[id(proceso)] = esperar
        primera = True

        def una_espera_agotada(timeout=None):
            nonlocal primera
            llamadas.append(timeout)
            if primera:
                primera = False
                raise subprocess.TimeoutExpired(proceso.args, cuerpo.CIERRE_S)
            return esperar(timeout=timeout)

        monkeypatch.setattr(proceso, "wait", una_espera_agotada)
        return proceso

    monkeypatch.setattr(cuerpo.subprocess, "Popen", espia)
    try:
        respuesta = _respuesta(_correr("while (true) {}").texto)
        assert respuesta["tiempo_agotado"] is True
        assert llamadas == [cuerpo.CIERRE_S, None]
        assert len(procesos) == 1
        proceso = procesos[0]
        assert proceso.returncode is not None
        assert all(
            flujo is None or flujo.closed
            for flujo in (proceso.stdout, proceso.stderr, proceso.stdin)
        )
        assert externo.poll() is None
    finally:
        for proceso in procesos:
            if proceso.poll() is None:
                proceso.kill()
            esperas[id(proceso)](timeout=10)
            for flujo in (proceso.stdout, proceso.stderr, proceso.stdin):
                if flujo is not None:
                    flujo.close()
        if externo.poll() is None:
            externo.kill()
        externo.wait(timeout=10)


@necesita_nodo
def test_without_a_runtime_on_path_the_answer_says_so(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda nombre: None)
    respuesta = _correr("return 1;")
    assert respuesta.error is True
    assert "no JavaScript runtime" in respuesta.texto


@necesita_nodo
def test_the_run_lives_in_its_own_folder_and_it_is_deleted(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    vistas: list[str] = []
    original = subprocess.Popen

    def espia(*args, **kwargs):
        vistas.append(kwargs.get("cwd", ""))
        return original(*args, **kwargs)

    monkeypatch.setattr(cuerpo.subprocess, "Popen", espia)
    _correr("return 1;")
    assert vistas, "the run never started a process"
    carpeta = Path(vistas[0])
    assert carpeta.is_relative_to(Path(tmp_path) / "home" / "codemode-runs")
    assert not carpeta.exists(), "the run left its folder behind"


# --- The one accounting --------------------------------------------------------


@necesita_nodo
def test_one_executed_script_is_one_line_in_the_one_accounting(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    contador = _Contador()
    monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())
    cuerpo.fijar_contabilidad(contador)
    try:
        respuesta = _respuesta(_correr("return 1;").texto)
        assert respuesta["contado"] is True
        assert contador.llamadas == [("execute", "javascript", None)]
    finally:
        monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())


@necesita_nodo
def test_a_declared_price_is_counted_with_it(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch, prefs="[code_mode]\ncost_per_execution = 0.5\n")
    contador = _Contador()
    monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())
    cuerpo.fijar_contabilidad(contador)
    try:
        cuerpo.ejecutar("return 1;", cwd=None, conversacion=None)
        assert contador.llamadas == [("execute", "javascript", 0.5)]
    finally:
        monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())


def test_a_refused_run_is_not_counted(tmp_path, monkeypatch):
    _estado(
        tmp_path,
        monkeypatch,
        permisos='[[reglas]]\nherramienta = "execute"\n'
        'patron = "*"\nveredicto = "deny"\n',
    )
    contador = _Contador()
    monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())
    cuerpo.fijar_contabilidad(contador)
    try:
        assert _correr("return 1;").error is True
        assert contador.llamadas == []
    finally:
        monkeypatch.setattr(cuerpo, "_MANO", type(cuerpo._MANO)())


@necesita_nodo
def test_without_an_accounting_the_run_is_uncounted_and_says_so(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = _respuesta(_correr("return 1;").texto)
    assert respuesta["contado"] is False


# --- `fetch`, which is the product's own reader --------------------------------


@necesita_nodo
def test_fetch_reads_a_page_through_the_products_own_reader(tmp_path, monkeypatch):
    _en_bypass(tmp_path, monkeypatch)
    recibidas: list[str | None] = []

    class Pagina(BaseHTTPRequestHandler):
        def do_GET(self):
            recibidas.append(self.headers.get("Authorization"))
            cuerpo_pagina = PAGINA.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo_pagina)))
            self.end_headers()
            self.wfile.write(cuerpo_pagina)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
        real = socket.create_connection

        def a_la_pagina(direccion, *args, **kwargs):
            if direccion[0] == PUBLICO:
                return real(("127.0.0.1", servidor.server_port), *args, **kwargs)
            return real(direccion, *args, **kwargs)

        monkeypatch.setattr(socket, "create_connection", a_la_pagina)
        respuesta = _respuesta(
            _correr("return await fetch('http://pagina.test/');").texto
        )
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert respuesta["ok"] is True
    assert "MARCA-DE-LA-PAGINA" in respuesta["valor"]
    # No credential of the user goes out with the page.
    assert recibidas == [None]


@necesita_nodo
def test_a_local_address_is_refused_by_the_reader(tmp_path, monkeypatch):
    _en_bypass(tmp_path, monkeypatch)
    respuesta = _correr("return await fetch('http://127.0.0.1:9/');")
    assert respuesta.error is True
    assert "127.0.0.1" in respuesta.texto


@necesita_nodo
def test_with_preguntar_the_script_cannot_open_a_second_confirmation(
    tmp_path, monkeypatch
):
    _estado(tmp_path, monkeypatch)
    codigo = (
        "try { await fetch('http://pagina.test/'); return 'leyo'; }\n"
        "catch (e) { return String(e.message); }"
    )
    texto = _respuesta(_correr(codigo).texto)["valor"]
    assert texto != "leyo"
    assert "confirmation" in texto


# --- The catalog without a conversation ---------------------------------------


@necesita_nodo
def test_without_a_conversation_the_catalog_is_empty(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = _respuesta(_correr("return Object.keys(tools);").texto)
    assert respuesta["valor"] == []


@necesita_nodo
def test_a_tool_that_is_not_there_is_an_error_the_script_can_catch(
    tmp_path, monkeypatch
):
    _estado(tmp_path, monkeypatch)
    codigo = (
        "let visto = 'no llamo';\n"
        "try { await tools.glob({pattern: '*'}); visto = 'SI'; }\n"
        "catch (e) { visto = 'no'; }\n"
        "return visto;"
    )
    assert _respuesta(_correr(codigo).texto)["valor"] == "no"


# --- The session namespace without the handles --------------------------------


@necesita_nodo
def test_rename_without_a_service_says_so(tmp_path, monkeypatch):
    _en_bypass(tmp_path, monkeypatch)
    codigo = (
        "let visto = 'no llamo';\n"
        "try { await session.rename({sessionID: 'f81d4fae-7dec-11d0-a765-00a0c91e6bf6',"
        " title: 'otra'}); visto = 'SI'; }\n"
        "catch (e) { visto = String(e.message); }\n"
        "return visto;"
    )
    texto = _respuesta(_correr(codigo).texto)["valor"]
    assert texto != "SI"
    assert "rename" in texto or "wired" in texto


def test_the_action_of_a_deny_rule_of_permisos_is_decided_before_the_body(
    tmp_path, monkeypatch
):
    """The half the mount does not need: the identity the rules name it by."""
    from multiagentg.application.command_gate import ContextoDePuerta
    from multiagentg.domain.risk.modes import AgentMode, PermissionMode
    from multiagentg.domain.risk.reglas import Regla

    for permiso in PermissionMode:
        contexto = ContextoDePuerta(
            agente=AgentMode.BUILD,
            permiso=permiso,
            reglas=(Regla("execute", "*", "deny"),),
        )
        decision = cuerpo.decidir_herramienta(
            solo_lectura=False,
            riesgo=SecurityRisk.MEDIUM,
            contexto=contexto,
            recurso=("execute", "*"),
        )
        assert decision.accion.value == "denegar", permiso
