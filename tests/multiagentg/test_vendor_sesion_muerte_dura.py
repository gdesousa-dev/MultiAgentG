"""The whole server killed hard, and what the next one finds (P-118, P-121).

`test_vendor_sesion_restaurada.py` ends its first run cleanly and
`test_sesion_muerte_abrupta.py` kills only the writer of the record. Here the
server process itself, with a live conversation, is killed with no chance to
close anything —what a restart of the machine does to it— and a new one starts
on the same data dir.

The same two runs carry the three credentials a session handles (the session
token, the LLM key and the Engram token) and an Engram that cannot be reached,
so the files left behind and the conversation can be checked for both.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from multiagentg.infrastructure.clave_secretos import asegurar_en_entorno
from tests.multiagentg.test_vendor_sesion_restaurada import PRIMERA, RAIZ, SEGUNDA

TOKEN_DE_SESION = "t" * 32
CLAVE_DEL_LLM = "canary-llm-key-0f8a2c41d7b9"
TOKEN_DE_ENGRAM = "canary-engram-token-5b1e9d03aa27"
#: Nothing listens on the discard port: the connection is refused at once.
ENGRAM_CAIDO = "http://127.0.0.1:9/mcp"
PLAZO_S = 600.0

_FIN = '    salida["ficheros"] = sorted(p.name for p in trabajo.iterdir())\n'
_ESPERA_LA_MUERTE = (
    _FIN
    + """    print("RESULTADO " + json.dumps(salida), flush=True)
    time.sleep(3600)
"""
)


def _primera_con_engram() -> str:
    """The first probe, with the canaries and an Engram that does not answer."""
    mcp = {
        "engram": {
            "url": ENGRAM_CAIDO,
            "transport": "http",
            "headers": {"Authorization": "Bearer " + TOKEN_DE_ENGRAM},
        }
    }
    guion = PRIMERA.replace('"api_key": "x"', f'"api_key": "{CLAVE_DEL_LLM}"')
    guion = guion.replace(
        '"tools": [{"name": "terminal"}],',
        f'"tools": [{{"name": "terminal"}}], "mcp_config": {mcp!r},',
    )
    guion = guion.replace(_FIN, _ESPERA_LA_MUERTE)
    assert CLAVE_DEL_LLM in guion and TOKEN_DE_ENGRAM in guion
    assert "time.sleep(3600)" in guion
    return guion


def _entorno(datos: Path) -> dict:
    casa = datos / "home"
    casa.mkdir(parents=True, exist_ok=True)
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("MAG_ENGRAM")}
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    for variable in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
        entorno[variable] = str(casa)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno.pop("OH_SECRET_KEY", None)
    # The key `mag server` gives its server, so secrets are stored as it stores them.
    asegurar_en_entorno(casa, entorno)
    entorno["MAG_ENGRAM_URL"] = ENGRAM_CAIDO
    entorno["MAG_ENGRAM_TOKEN"] = TOKEN_DE_ENGRAM
    return entorno


def _matar_todo(proceso: subprocess.Popen) -> None:
    """The server and everything it started, at once: what a power cut does."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proceso.pid)],
            capture_output=True,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proceso.pid, signal.SIGKILL)
    proceso.wait(timeout=60)


def _resultado(lineas: list[str], errores: Path) -> dict:
    halladas = [x for x in lineas if x.startswith("RESULTADO ")]
    assert halladas, (
        "".join(lineas)[-2000:] + errores.read_text("utf-8", "replace")[-3000:]
    )
    return json.loads(halladas[-1][len("RESULTADO ") :])


def _arrancar(guion: str, datos: Path, entorno: dict, errores) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", guion, str(datos)],
        cwd=datos,
        env=entorno,
        stdout=subprocess.PIPE,
        stderr=errores,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=sys.platform != "win32",
    )


@pytest.fixture(scope="module")
def corridas(tmp_path_factory):
    base = tmp_path_factory.mktemp("muerte-dura")
    datos = base / "datos"
    entorno = _entorno(datos)

    errores = base / "primera.err"
    with errores.open("w", encoding="utf-8") as salida_de_error:
        proceso = _arrancar(_primera_con_engram(), datos, entorno, salida_de_error)
        plazo = threading.Timer(PLAZO_S, _matar_todo, [proceso])
        plazo.start()
        tuberia = proceso.stdout
        assert tuberia is not None
        lineas = []
        try:
            for linea in tuberia:
                lineas.append(linea)
                if linea.startswith("RESULTADO "):
                    break
            vivo_al_matar = proceso.poll() is None
        finally:
            plazo.cancel()
            _matar_todo(proceso)
            tuberia.close()
    primera = _resultado(lineas, errores)

    errores = base / "segunda.err"
    with errores.open("w", encoding="utf-8") as salida_de_error:
        proceso = _arrancar(SEGUNDA, datos, entorno, salida_de_error)
        try:
            salida, _ = proceso.communicate(timeout=PLAZO_S)
        finally:
            if proceso.poll() is None:
                _matar_todo(proceso)
    segunda = _resultado(salida.splitlines(keepends=True), errores)
    return {
        "datos": datos,
        "primera": primera,
        "segunda": segunda,
        "vivo_al_matar": vivo_al_matar,
    }


def test_the_conversation_starts_with_an_unreachable_engram(corridas):
    assert corridas["primera"]["estado"] == "waiting_for_confirmation"


def test_a_killed_server_resumes_the_same_session(corridas):
    primera, segunda = corridas["primera"], corridas["segunda"]
    assert corridas["vivo_al_matar"]
    assert segunda["sesion"]["conversation"]["id"].replace("-", "") == primera[
        "cid"
    ].replace("-", "")
    conversacion = segunda["conversacion"]
    assert conversacion["execution_status"] == "waiting_for_confirmation"
    assert "EJECUTA: echo hola > vivo.txt" in (conversacion["title"] or "")
    assert segunda["eventos"] >= 2
    assert [p["id"] for p in segunda["bandeja"]] == [
        p["id"] for p in primera["bandeja"]
    ]
    assert "vivo.txt" in segunda["ficheros"]


@pytest.mark.parametrize(
    "secreto",
    [TOKEN_DE_SESION, CLAVE_DEL_LLM, TOKEN_DE_ENGRAM],
    ids=["session-token", "llm-key", "engram-token"],
)
def test_no_credential_is_written_to_disk_in_clear(corridas, secreto):
    ficheros = [p for p in corridas["datos"].rglob("*") if p.is_file()]
    assert any(p.name == "sesion.json" for p in ficheros)
    assert [str(p) for p in ficheros if secreto.encode() in p.read_bytes()] == []


def test_the_searched_files_are_where_the_credentials_would_be(corridas):
    """The search above is not vacuous: the Engram entry itself was persisted,
    both in the seeded settings and in the conversation, without its token."""
    con_engram = {
        p.name
        for p in corridas["datos"].rglob("*.json")
        if ENGRAM_CAIDO.encode() in p.read_bytes()
    }
    assert {"settings.json", "base_state.json"} <= con_engram, con_engram
