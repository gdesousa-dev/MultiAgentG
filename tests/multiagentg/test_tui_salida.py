"""Leaving `mag tui` while the server has not answered (P-112).

The requests that take long run off the screen's loop, so the key that leaves
is read while one is out. Leaving must end the process then, and not when the
server answers, and what was written and not confirmed is said on the way out.

The terminal is a real process of its own, headless, against a fake server
that holds the creation of a conversation for as long as the test lets it.
"""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

_TERMINAL = r"""
import sys

import httpx

from multiagentg.presentation import tui

base, carpeta = sys.argv[1], sys.argv[2]
correr = tui.TuiApp.run


async def persona(piloto):
    while piloto.app.abierta != "conv-A":
        await piloto.pause(0.05)
    await piloto.press("ctrl+n")
    # The server has the request, and it will not answer.
    # No time limit of its own: the one of the process is the net.
    while not httpx.get(base + "/llego", trust_env=False, timeout=None).json():
        await piloto.pause(0.05)
    await piloto.press(*"hola", "enter")
    while "hola" not in piloto.app.sin_confirmar:
        await piloto.pause(0.05)
    await piloto.press("ctrl+q")


tui.TuiApp.run = lambda app: correr(app, headless=True, auto_pilot=persona)
sys.exit(tui.run(base, "t" * 32, carpeta))
"""


def test_ctrl_q_no_espera_al_servidor_y_dice_lo_que_no_salio(tmp_path: Path) -> None:
    llego, soltar = threading.Event(), threading.Event()

    class Callado(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def _contestar(self, datos: object) -> None:
            cuerpo = json.dumps(datos).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            if self.path.startswith("/api/conversations/search"):
                self._contestar({"items": [{"id": "conv-A"}]})
            elif self.path == "/llego":
                self._contestar(llego.is_set())
            else:
                self._contestar({"active_agent_profile_id": "perfil-1"})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            llego.set()
            soltar.wait(2 * PLAZO_PROCESO_S)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Callado)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = str(RAIZ / "src")
    entorno["MULTIAGENTG_HOME"] = str(tmp_path / "estado")
    try:
        proceso = subprocess.run(
            [
                sys.executable,
                "-c",
                _TERMINAL,
                f"http://127.0.0.1:{servidor.server_address[1]}",
                str(tmp_path),
            ],
            cwd=tmp_path,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            # Far under what the server holds: ending in it is not waiting.
            timeout=PLAZO_PROCESO_S,
        )
    finally:
        soltar.set()
        servidor.shutdown()
        servidor.server_close()
    assert proceso.returncode == 0, proceso.stderr[-3000:]
    assert "(mensaje sin confirmar al salir: hola)" in proceso.stdout
