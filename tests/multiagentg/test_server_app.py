"""--app abre el navegador cuando el servidor responde."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from multiagentg.presentation import cli


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo = b"{}"
        self.send_response(200)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, format, *args):
        pass


def test_abrir_cuando_listo_ve_el_200():
    servidor = HTTPServer(("127.0.0.1", 0), _Ok)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_port}/api/server_info"
        assert cli._abrir_cuando_listo(url, espera_seg=10) is True
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_abrir_cuando_caido_agota_sin_colgar():
    assert (
        cli._abrir_cuando_listo("http://127.0.0.1:1/api/server_info", espera_seg=3)
        is False
    )


def test_flag_app_existe(capsys):
    with __import__("pytest").raises(SystemExit) as exc:
        cli.main(["server", "--help"])
    assert exc.value.code == 0
    assert "--app" in capsys.readouterr().out
