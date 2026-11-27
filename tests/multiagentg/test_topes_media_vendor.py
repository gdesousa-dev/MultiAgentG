"""The caps enforced on the vendored read and attachment paths (B-26).

The caps are only real if they are applied where images move: the vendored read
tool and the attachments of a conversation. This runs the whole mount in a
separate process —the vendored tree goes first on the path and has its import
order— with a false model, and then reads an image with the agent's tool and
attaches an image to the conversation, checking what each limit did in each
case: resize, reject with its reason, or travel unchanged.

The images are generated in the probe (no binary file is committed) and the
caps are written in the state's `prefs.toml`, the file a user edits.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import base64
import io
import json
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app

# El árbol vendido va primero en el camino: su orden de imports manda (agente
# antes que llm, tool y event), la misma razón que tiene el montaje.
import openhands.sdk.agent  # noqa: F401
from openhands.sdk.agent import base
from openhands.sdk.tool import Tool
from openhands.tools.file_editor.definition import FileEditorAction

datos = Path(sys.argv[1])
datos.mkdir(parents=True)
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN, "host": "127.0.0.1"}
salida = {}


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        cuerpo = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hecho"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{servidor.server_address[1]}/v1"

app = create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as cliente:


    def png(width, height, nombre):
        ruta = trabajo / nombre
        rnd = random.Random(11)
        image = Image.frombytes("RGB", (width, height), rnd.randbytes(width * height * 3))
        image.save(ruta, format="PNG")
        with open(ruta, "rb") as f:
            crudo = f.read()
        return str(ruta), "data:image/png;base64," + base64.b64encode(crudo).decode("ascii")


    ruta_grande, url_grande = png(3000, 1500, "grande.png")
    ruta_chica, url_chica = png(300, 200, "chica.png")


    def escribir_topes(texto):
        (Path(sys.argv[2]) / "prefs.toml").write_text(texto, encoding="utf-8")


    def estado_falso():
        return SimpleNamespace(
            workspace=SimpleNamespace(working_dir=str(trabajo)),
            agent=SimpleNamespace(llm=SimpleNamespace(vision_is_active=lambda: True)),
        )


    def ver(path, caps_texto):
        # La lectura de una imagen por la herramienta del agente.
        escribir_topes(caps_texto)
        herramientas = base.resolve_tool(
            Tool(name="file_editor", params={}), estado_falso()
        )
        return herramientas[0](FileEditorAction(command="view", path=path), None)


    def piezas(obs):
        # (dimensiones, error, texto o url) de la observación de una lectura.
        imagenes = [
            item for item in obs.content if getattr(item, "type", "") == "image"
        ]
        if not imagenes:
            return None, bool(obs.is_error), " ".join(
                getattr(item, "text", "") for item in obs.content
            )
        url = imagenes[0].image_urls[0]
        payload = base64.b64decode(url.partition(";base64,")[2].encode("ascii"))
        return Image.open(io.BytesIO(payload)).size, bool(obs.is_error), url


    def _imagenes_de(cliente, sesion, cid):
        # Los `image_urls` que quedaron guardados en la conversación: el
        # mensaje viaja en `llm_message`, el campo donde el evento lo guarda.
        eventos = cliente.get(
            f"/api/conversations/{cid}/events/search", headers=sesion
        ).json()["items"]
        urls = []
        for item in eventos:
            mensaje = item.get("llm_message", {}) or {}
            for parte in mensaje.get("content", []) or []:
                if parte.get("type") == "image":
                    urls.extend(parte["image_urls"])
        return urls


    # Lectura con los topes por defecto: se reduce al tope del producto.
    size, error, _ = piezas(
        ver(ruta_grande, "[media.image]\nmax_width = 2000\nmax_height = 2000\n")
    )
    salida["lectura_defecto"] = {"size": list(size), "error": error}

    # Lectura con auto_resize en false: la observación es un error que nombra el tope.
    size, error, texto = piezas(
        ver(ruta_grande, "[media.image]\nauto_resize = false\nmax_width = 100\n")
    )
    salida["lectura_sin_auto_resize"] = {
        "size": size,
        "error": error,
        "texto": texto[:300],
    }

    # Lectura con un tope de ancho: la proporcion se mantiene y cabe.
    size, error, _ = piezas(
        ver(ruta_grande, "[media.image]\nmax_width = 100\nmax_height = 100\n")
    )
    salida["lectura_con_tope"] = {"size": list(size), "error": error}

    # Una imagen dentro de los topes viaja igual: el mismo data: URL.
    obs_chica = ver(ruta_chica, "[media.image]\nmax_width = 2000\n")
    imagenes_chica = [
        item for item in obs_chica.content if getattr(item, "type", "") == "image"
    ]
    salida["lectura_que_cabe"] = imagenes_chica[0].image_urls[0] == url_chica

    # Adjuntos: una imagen sobre los topes viaja reducida.
    escribir_topes("[media.image]\nmax_width = 2000\nmax_height = 2000\n")
    crea = cliente.post(
        "/api/conversations",
        headers=SESION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": URL_LLM,
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "file_editor"}],
            },
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "hola"}],
            },
        },
    )
    assert crea.status_code == 201, crea.text
    cid = crea.json()["id"]
    entra = cliente.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={
            "role": "user",
            "content": [
                {"type": "text", "text": "mira"},
                {"type": "image", "image_urls": [url_grande]},
            ],
        },
    )
    salida["adjunto_entra"] = entra.status_code
    imagenes_guardadas = _imagenes_de(cliente, SESION, cid)
    salida["adjunto_urls"] = [len(u.partition(";base64,")[2]) for u in imagenes_guardadas]
    salida["adjunto_reducido"] = None
    if imagenes_guardadas:
        payload = base64.b64decode(
            imagenes_guardadas[0].partition(";base64,")[2].encode("ascii")
        )
        salida["adjunto_reducido"] = list(Image.open(io.BytesIO(payload)).size)
    # El original ya no viaja: lo guardado es la versión reducida.
    salida["adjunto_igual_url"] = url_grande in imagenes_guardadas

    # Un adjunto sobre los topes con auto_resize en false: 400 y nada guardado.
    escribir_topes("[media.image]\nauto_resize = false\nmax_width = 100\n")
    fuera = cliente.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={
            "role": "user",
            "content": [
                {"type": "text", "text": "otra vez"},
                {"type": "image", "image_urls": [url_grande]},
            ],
        },
    )
    detalle = fuera.json().get("detail", {})
    salida["adjunto_rechazado"] = {
        "codigo": fuera.status_code,
        "error": detalle.get("error"),
        "motivo": "3000x1500" in str(detalle.get("motivo", "")),
        "topes": detalle.get("topes"),
    }
    imagenes_tras = _imagenes_de(cliente, SESION, cid)
    salida["adjunto_no_guardado"] = len(imagenes_tras) == len(imagenes_guardadas)

    # Un adjunto que cabe viaja tal cual.
    escribir_topes("[media.image]\nmax_width = 2000\nmax_height = 2000\n")
    cabe = cliente.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={
            "role": "user",
            "content": [{"type": "image", "image_urls": [url_chica]}],
        },
    )
    salida["adjunto_que_cabe_entra"] = cabe.status_code
    imagenes_finales = _imagenes_de(cliente, SESION, cid)
    salida["adjunto_que_cabe_igual"] = url_chica in imagenes_finales

    # Dos montajes en el mismo proceso envuelven una sola vez.
    salida["envuelto_una_vez"] = getattr(base.resolve_tool, "_mag_topes_de_imagen", False)

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("topes_media")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["OPENAI_API_KEY"] = "x"
    entorno.pop("OH_PERSISTENCE_DIR", None)
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base / "datos"), str(home)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_la_lectura_de_una_imagen_grande_se_reduce(sonda):
    caso = sonda["lectura_defecto"]
    assert caso["error"] is False
    assert caso["size"][0] <= 2000
    assert caso["size"][1] <= 2000
    assert caso["size"] == [2000, 1000]


def test_con_auto_resize_false_la_lectura_es_un_error_que_nombra_el_tope(sonda):
    caso = sonda["lectura_sin_auto_resize"]
    assert caso["size"] is None
    assert caso["error"] is True
    assert caso["texto"].startswith("Image file")
    assert "Imagen no enviada" in caso["texto"]
    assert "mide 3000x1500 y los topes son 100x2000" in caso["texto"]


def test_un_tope_de_pixeles_manda_en_los_dos_ejes(sonda):
    caso = sonda["lectura_con_tope"]
    assert caso["error"] is False
    assert caso["size"] == [100, 50]


def test_una_imagen_dentro_de_los_topes_viaja_igual(sonda):
    assert sonda["lectura_que_cabe"] is True


def test_un_adjunto_sobre_los_topes_viaja_reducido(sonda):
    assert sonda["adjunto_entra"] == 200
    assert sonda["adjunto_reducido"] == [2000, 1000]
    assert sonda["adjunto_igual_url"] is False


def test_un_adjunto_fuera_de_los_topes_con_auto_resize_false_se_rechaza(sonda):
    caso = sonda["adjunto_rechazado"]
    assert caso["codigo"] == 400
    assert caso["error"] == "imagen_rechazada"
    assert caso["motivo"] is True
    assert caso["topes"] == {
        "auto_resize": False,
        "max_width": 100,
        "max_height": 2000,
        "max_base64_bytes": 5242880,
    }
    assert sonda["adjunto_no_guardado"] is True


def test_un_adjunto_que_cabe_viaja_tal_cual(sonda):
    assert sonda["adjunto_que_cabe_entra"] == 200
    assert sonda["adjunto_que_cabe_igual"] is True


def test_el_enganche_de_los_topes_se_instala_una_vez(sonda):
    assert sonda["envuelto_una_vez"] is True
