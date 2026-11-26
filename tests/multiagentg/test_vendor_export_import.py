"""Export and import end to end, with the vendored server mounted (P-113).

What is proved here, with the real persistence and the real routes: that an
exported conversation carries its messages and its events and no credential —
neither the api key of its agent, nor anything of the store of secrets next to
it—; that an import into a clean state directory brings back the same messages
and the same events, readable by a fresh server and by the running one; and that
a file that is not of this format is refused with a reason instead of being
written.

With `OH_SECRET_KEY` set, an api key is persisted as Fernet ciphertext, which is
recoverable credential material: the second half of the probe runs with one and
checks that the export masks it. The plain half is plain whatever the
environment of whoever runs the suite carries: the probe takes the key out of
it, so a machine with one configured still measures the mode without one.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
CLAVE = "CLAVE-DE-PRUEBA-Q113-abcdefghijklmnopqrstuvwxyz"
DECOY = "VALOR-DECOY-DEL-ALMACEN-Q113-0123456789"

SONDA = r"""
import contextlib
import json
import os
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.presentation.cli import main as cli

base = Path(sys.argv[1])
cifrada = sys.argv[2] == "cifrada"
uno, dos, tres = base / "uno", base / "dos", base / "tres"
for estado in (uno, dos, tres):
    (estado / "conversations").mkdir(parents=True, exist_ok=True)
    (estado / "workspace").mkdir(parents=True, exist_ok=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
salida = {}


def esperar(ruta, segundos=60):
    # The state of a conversation is written by a thread: wait for it.
    for _ in range(segundos * 4):
        if ruta.exists():
            return True
        time.sleep(0.25)
    return False

with contextlib.suppress(Exception):
    # A real secret of the store the server keeps beside the conversations: it
    # cannot appear in the export, because the export reads the conversation.
    from openhands.agent_server.persistence.store import get_secrets_store

    get_secrets_store().set_secret("OH_DECOY", %(decoy)r, "señuelo")

app2 = None

app1 = a.create_app(
    auth_token=TOKEN,
    conversations_path=uno / "conversations",
    workspace_path=uno / "workspace",
)
cuerpo_conversacion = {
    "agent": {
        "llm": {
            "model": "openai/falso",
            "base_url": "http://127.0.0.1:9/v1",
            "api_key": %(clave)r,
            "usage_id": "agent",
        },
        "tools": [{"name": "terminal"}],
    },
    "workspace": {"working_dir": str(uno / "ws")},
    "autotitle": False,
}
(uno / "ws").mkdir()
salida["cipher"] = app1.state.config.cipher is not None
salida["cipher_servicio"] = None


with TestClient(app1, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c1:
    r = c1.post("/api/conversations", headers=SESION, json=cuerpo_conversacion)
    salida["crear"] = r.status_code
    cid = r.json()["id"]
    r = c1.post(
        f"/api/conversations/{cid}/events",
        headers=SESION,
        json={
            "role": "user",
            "content": [{"type": "text", "text": "mensaje de prueba"}],
            "run": False,
        },
    )
    salida["evento"] = r.status_code
    r = c1.patch(
        f"/api/conversations/{cid}",
        headers=SESION,
        json={"title": "la conversacion exportada"},
    )
    salida["titulo"] = r.status_code
    salida["estado_en_disco"] = esperar(
        uno / "conversations" / cid.replace("-", "") / "base_state.json"
    )
    disco = json.loads(
        (uno / "conversations" / cid.replace("-", "") / "base_state.json").read_text(
            encoding="utf-8"
        )
    )
    salida["clave_en_disco"] = (%(clave)r) in json.dumps(disco)
    salida["disco_api_key"] = disco["agent"]["llm"]["api_key"]
    r = c1.get(f"/api/conversations/{cid}/export", headers=SESION)
    salida["export_api"] = r.status_code
    salida["export_texto"] = r.text
    salida["export_disposicion"] = r.headers.get("content-disposition", "")
    salida["export_sin_clave"] = r.status_code == 200 and (
        %(clave)r
    ) not in r.text
    salida["sin_senuelo"] = (%(decoy)r) not in r.text
    documento = r.json()
    salida["formato"] = documento.get("formato")
    salida["version"] = documento.get("version")
    salida["api_key_exportado"] = documento["estado"]["agent"]["llm"]["api_key"]
    salida["eventos_exportados"] = [e["id"] for e in documento["eventos"]]
    # Sin credencial no se exporta.
    salida["export_sin_auth"] = c1.get(
        f"/api/conversations/{cid}/export"
    ).status_code
    # La misma conversación, por el CLI, da el mismo documento.
    fichero = base / "cli.json"
    codigo = cli(
        [
            "conversacion", "--state-dir", str(uno), "export", cid,
            "--salida", str(fichero),
        ]
    )
    salida["cli_export"] = codigo
    por_cli = json.loads(fichero.read_text(encoding="utf-8"))
    salida["cli_igual"] = (
        por_cli["eventos"] == documento["eventos"]
        and por_cli["meta"] == documento["meta"]
        and por_cli["estado"]["agent"]["llm"]["api_key"] == documento["estado"]["agent"]["llm"]["api_key"]
    )

# The vendored config is a global, and `create_app` fixes it: one app at a
# time, used inside its own client, or the second one rebinds the persistence
# the first one writes to.
app2 = a.create_app(
    auth_token=TOKEN,
    conversations_path=dos / "conversations",
    workspace_path=dos / "workspace",
)
with TestClient(app2, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c2:
    r = c2.post("/api/conversations/import", headers=SESION, json=documento)
    salida["import_api"] = r.status_code
    salida["import_id"] = r.json().get("id")
    salida["id_original"] = cid.replace("-", "")
    # Basura: 400 con motivo, y no queda nada escrito.
    salida["import_basura"] = c2.post(
        "/api/conversations/import", headers=SESION, json={"formato": "otra-cosa"}
    ).status_code
    salida["import_basura_motivo"] = c2.post(
        "/api/conversations/import", headers=SESION, json={"formato": "otra-cosa"}
    ).json().get("detail", "")
    salida["carpetas_tras_basura"] = len(
        [p for p in (dos / "conversations").iterdir()]
    )
    # La que se acaba de escribir la ve el servidor que está corriendo.
    info = c2.get(f"/api/conversations/{salida['import_id']}", headers=SESION).json()
    salida["viva_titulo"] = info.get("title")
    salida["viva_estado"] = info.get("execution_status")
    vivos = c2.get(
        f"/api/conversations/{salida['import_id']}/events/search", headers=SESION
    ).json()["items"]
    salida["viva_eventos"] = [e["id"] for e in vivos]
    salida["viva_texto"] = [
        b.get("text", "")
        for e in vivos
        for b in e.get("llm_message", {}).get("content", [])
        if b.get("type") == "text"
    ]

# Un servidor nuevo sobre el mismo directorio: lo mismo, del disco.
with TestClient(app2, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c3:
    info = c3.get(f"/api/conversations/{salida['import_id']}", headers=SESION).json()
    salida["disco_titulo"] = info.get("title")
    disco = c3.get(
        f"/api/conversations/{salida['import_id']}/events/search", headers=SESION
    ).json()["items"]
    salida["disco_eventos"] = [e["id"] for e in disco]
    salida["disco_texto"] = [
        b.get("text", "")
        for e in disco
        for b in e.get("llm_message", {}).get("content", [])
        if b.get("type") == "text"
    ]
    disco_base = (
        dos / "conversations" / salida["import_id"] / "base_state.json"
    ).read_text(encoding="utf-8")
    salida["disco_sin_clave"] = (%(clave)r) not in disco_base
    salida["import_api_key"] = json.loads(disco_base)["agent"]["llm"]["api_key"]

# El CLI, sobre un tercer directorio de estado limpio.
codigo = cli(
    [
        "conversacion", "--state-dir", str(tres), "import",
        str(base / "cli.json"),
    ]
)
salida["cli_import"] = codigo
salida["cli_en_disco"] = sorted(
    p.name for p in (tres / "conversations" / cid.replace("-", "") / "events").glob("event-*.json")
)

app3 = a.create_app(
    auth_token=TOKEN,
    conversations_path=tres / "conversations",
    workspace_path=tres / "workspace",
)
with TestClient(app3, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c4:
    cli_items = c4.get(
        f"/api/conversations/{cid}/events/search", headers=SESION
    ).json()["items"]
    salida["cli_eventos"] = [e["id"] for e in cli_items]
    salida["cli_texto"] = [
        b.get("text", "")
        for e in cli_items
        for b in e.get("llm_message", {}).get("content", [])
        if b.get("type") == "text"
    ]
    salida["cli_repetido"] = c4.post(
        "/api/conversations/import", headers=SESION, json=documento
    ).status_code

print("RESULTADO " + json.dumps(salida))
"""


def _correr(tmp_path, modo):
    """The probe, in its own process, with the vendor on the path."""
    base = tmp_path / "datos"
    home = tmp_path / "home"
    base.mkdir(parents=True)
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    if modo == "cifrada":
        from cryptography.fernet import Fernet

        entorno["OH_SECRET_KEY"] = Fernet.generate_key().decode()
    else:
        # El modo claro es claro: una `OH_SECRET_KEY` que traiga del entorno
        # de quien lanza pytest haría correr esta mitad cifrada de verdad, y
        # lo que se mide aquí dejaría de ser el modo sin cifrado. Se quita,
        # como la sonda de Engram quita las `MAG_ENGRAM*`.
        entorno.pop("OH_SECRET_KEY", None)
    sonda = SONDA % {"clave": CLAVE, "decoy": DECOY}
    proceso = subprocess.run(
        [sys.executable, "-c", sonda, str(base), modo],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def claro(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("export_claro"), "claro")


@pytest.fixture(scope="module")
def cifrado(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("export_cifrado"), "cifrada")


def test_la_conversacion_se_crea_y_se_le_anade_un_mensaje(claro):
    assert claro["crear"] == 201, claro
    assert claro["evento"] == 200, claro
    assert claro["estado_en_disco"] is True, claro
    assert claro["titulo"] == 200, claro


def test_exportar_por_la_api_devuelve_el_documento_de_la_conversacion(claro):
    assert claro["export_api"] == 200, claro
    assert claro["formato"] == "mag-conversacion"
    assert claro["version"] == 1
    assert claro["export_disposicion"].startswith("attachment; filename=")
    assert len(claro["eventos_exportados"]) >= 2


def test_exportar_no_lleva_ninguna_clave(claro):
    assert claro["clave_en_disco"] is False  # the vendor already masks it
    assert claro["disco_api_key"] == "**********"
    assert claro["export_sin_clave"] is True, claro
    assert claro["api_key_exportado"] == "**********"
    # Not one Fernet token anywhere in the document: no credential travels.
    assert "gAAAAA" not in claro["export_texto"], claro
    # Nothing of the store of secrets that sits beside the conversations.
    assert claro["sin_senuelo"] is True, claro


def test_exportar_sin_credencial_no_exporta(claro):
    assert claro["export_sin_auth"] in (401, 403), claro


def test_el_cli_exporta_la_misma_conversacion(claro):
    assert claro["cli_export"] == 0, claro
    assert claro["cli_igual"] is True, claro


def test_importar_por_la_api_escribe_la_conversacion(claro):
    assert claro["import_api"] == 200, claro
    assert claro["import_id"] == claro["id_original"], claro


def test_un_fichero_que_no_es_del_formato_se_rechaza_con_motivo(claro):
    assert claro["import_basura"] == 400, claro
    assert (
        "no es una exportación de conversación de mag" in claro["import_basura_motivo"]
    )
    assert claro["carpetas_tras_basura"] == 1, claro


def test_el_servidor_en_marcha_ve_la_conversacion_importada(claro):
    assert claro["viva_titulo"] == "la conversacion exportada"
    assert claro["viva_estado"] == "idle"
    assert claro["viva_eventos"] == claro["eventos_exportados"]
    assert "mensaje de prueba" in claro["viva_texto"]


def test_un_servidor_nuevo_lee_lo_mismo_del_disco(claro):
    assert claro["disco_titulo"] == "la conversacion exportada"
    assert claro["disco_eventos"] == claro["eventos_exportados"]
    assert claro["disco_texto"] == claro["viva_texto"]
    assert claro["disco_sin_clave"] is True, claro
    assert claro["import_api_key"] == "**********"


def test_el_cli_importa_y_un_servidor_nuevo_lo_lee(claro):
    assert claro["cli_import"] == 0, claro
    assert len(claro["cli_en_disco"]) == len(claro["eventos_exportados"])
    assert claro["cli_eventos"] == claro["eventos_exportados"]
    assert claro["cli_texto"] == claro["viva_texto"]
    # Volver a importar la misma conversación se rechaza, no pisa lo que hay.
    assert claro["cli_repetido"] == 400, claro


def test_con_clave_de_cifrado_la_exportacion_tampoco_lleva_la_clave(cifrado):
    assert cifrado["export_api"] == 200, cifrado
    assert cifrado["export_sin_clave"] is True, cifrado
    assert cifrado["api_key_exportado"] == "**********"
    # With a key configured, the api key on disk is Fernet ciphertext: the
    # export still masks it, because that ciphertext is recoverable material.
    assert cifrado["disco_api_key"].startswith("gAAAAA"), cifrado
    # Not one token anywhere in the document, in whichever field it appears.
    assert "gAAAAA" not in cifrado["export_texto"], cifrado
    assert cifrado["import_api"] == 200, cifrado
    assert cifrado["disco_sin_clave"] is True, cifrado
    assert cifrado["import_api_key"] == "**********", cifrado
    assert cifrado["disco_eventos"] == cifrado["eventos_exportados"]
