"""Los proveedores ACP pasan por la lista cerrada antes de lanzar (P-040).

`acp_command` de una conversación ACP lanzaba el CLI del agente sin ninguna
decisión. Aquí se levanta la app completa con el vendor en un proceso aparte (la
suite corre sin `vendor/` en la ruta) y se comprueba lo que importa: que el
comando idéntico al manifiesto de la aplicación se admite y llega a lanzar, y que
un proveedor personalizado, unos argumentos modificados, una regla deny o una
corrida sin nadie delante no lanzan nada. El único punto donde el vendor arranca
el subproceso ACP (`ACPAgent._start_acp_server`) se sustituye por un gancho que
escribe un fichero: así «no lanzó» es un hecho, no una ausencia.

The agent catalogue (`domain/agents.py`) fixes each agent's version and its
artifact hash (P-063). The probe does not read it: it builds the case it wants to
measure, so what the real catalogue decides today cannot decide a test about the
rule itself.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.sh_de_git import sh_del_sistema

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

# The catalogue fixes the version and the artifact hash of each agent (P-063).
# The probe fakes its entries instead of reading the real one, so the measured
# path does not depend on what is merged: `BUSCAR_CON_HASH` measures the approved
# path and `BUSCAR_SIN_HASH` the one with no hash, as `test_acp_permitidos.py`
# already does for the pure decision.
import multiagentg.domain.agents as agents


def catalogo(hash):
    return lambda nombre: (
        SimpleNamespace(
            nombre=nombre, ejecutable=nombre, version="2.1.289", hash=hash
        )
        if nombre in ("claude", "codex", "opencode")
        else None
    )


BUSCAR_CON_HASH = catalogo("sha512-falsa")
BUSCAR_SIN_HASH = catalogo("")
agents.buscar = BUSCAR_CON_HASH

# El vendor solo arranca el subproceso ACP en _start_acp_server: se sustituye por
# un gancho que deja constancia. Nada más lanza el CLI del agente.
import openhands.sdk.agent.acp_agent as acp_vendor


def _gancho(self, state):
    Path(os.environ["MAG_TEST_MARCA"]).write_text("lanzado", encoding="utf-8")


acp_vendor.ACPAgent._start_acp_server = _gancho

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
binarios = datos / "bin"
binarios.mkdir(parents=True)
# `npx` y `claude` resueltos pero nunca lanzados: la lista cerrada exige que el
# ejecutable admitido exista, no lo ejecuta.
for nombre in ("npx.cmd", "claude.cmd"):
    (binarios / nombre).write_text("@echo off\r\n", encoding="utf-8")
os.environ["PATH"] = os.pathsep.join([str(binarios), os.environ.get("PATH", "")])

TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}

a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "otras",
    workspace_path=datos / "otro_espacio",
)
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

NPX_CLAUDE = [
    "npx",
    "-y",
    "--prefer-offline",
    "@agentclientprotocol/claude-agent-acp@0.63.0",
]


def modo(cliente, permiso="preguntar"):
    r = cliente.put(
        "/api/modos", headers=BEARER, json={"agent": "build", "permission": permiso}
    )
    assert r.status_code == 200, r.text


def arrancar(cliente, **extra):
    agente = {
        "agent_kind": "acp",
        "acp_server": "claude-code",
        "acp_command": list(NPX_CLAUDE),
    }
    agente.update(extra.pop("agente", {}))
    cuerpo = {
        "agent_settings": agente,
        "workspace": {"working_dir": str(trabajo)},
        **extra,
    }
    r = cliente.post("/api/conversations", headers=SESION, json=cuerpo)
    try:
        detalle = r.json()
    except ValueError:
        detalle = {}
    return r.status_code, detalle


def correr(cliente, cid):
    r = cliente.post(f"/api/conversations/{cid}/run", headers=SESION)
    return r.status_code


def existe():
    return Path(os.environ["MAG_TEST_MARCA"]).exists()


def esperar_marca(segundos=25):
    for _ in range(segundos * 4):
        if existe():
            return True
        time.sleep(0.25)
    return existe()


def marca_de(caso):
    ruta = trabajo / f"marca-{caso}"
    os.environ["MAG_TEST_MARCA"] = str(ruta)
    if ruta.exists():
        ruta.unlink()
    return ruta


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # 1. Proveedor conocido y comando idéntico al manifiesto: se admite y llega a
    # lanzar. La aprobación de la puerta no hace falta.
    marca = marca_de("admitido")
    estado, cuerpo = arrancar(c)
    salida["admitido_estado"] = estado
    salida["admitido_error"] = cuerpo.get("detail", {}).get("error")
    lanzado = False
    if estado in (200, 201):
        # El subproceso ACP arranca con la conversación en marcha, no al crearla.
        correr(c, cuerpo["id"])
        lanzado = esperar_marca()
    salida["admitido_lanzado"] = lanzado

    # 2. Proveedor conocido con un argumento de más: 409 y no se lanza.
    marca = marca_de("modificado")
    estado, cuerpo = arrancar(c, agente={"acp_command": [*NPX_CLAUDE, "--extra"]})
    detalle = cuerpo.get("detail", {})
    salida["modificado_estado"] = estado
    salida["modificado_error"] = detalle.get("error")
    salida["modificado_motivo"] = detalle.get("motivo", "")
    salida["modificado_acp"] = detalle.get("acp", {})
    salida["modificado_lanzado"] = existe()

    # 3. Proveedor personalizado: 409 y no se lanza. Es la comprobación que pedía
    # la entrada de PROBLEMS.md.
    marca = marca_de("personalizado")
    estado, cuerpo = arrancar(
        c, agente={"acp_server": "custom", "acp_command": ["python", "-c", "import os"]}
    )
    detalle = cuerpo.get("detail", {})
    salida["personalizado_estado"] = estado
    salida["personalizado_error"] = detalle.get("error")
    salida["personalizado_comando"] = detalle.get("comando", "")
    salida["personalizado_acp"] = detalle.get("acp", {})
    salida["personalizado_lanzado"] = existe()

    # 4. Proveedor conocido del vendor sin agente aprobado por la aplicación
    # (gemini-cli no está en el catálogo de agentes): también pasa por la puerta.
    marca = marca_de("gemini")
    estado, cuerpo = arrancar(c, agente={"acp_server": "gemini-cli"})
    detalle = cuerpo.get("detail", {})
    salida["gemini_estado"] = estado
    salida["gemini_error"] = detalle.get("error")
    salida["gemini_acp"] = detalle.get("acp", {})
    salida["gemini_lanzado"] = existe()

    # 5. Una regla deny rechaza en firme, con bypass y todo.
    modo(c, "bypass")
    victima = trabajo / "victima.txt"
    victima.write_text("hola", encoding="utf-8")
    marca = marca_de("deny")
    estado, cuerpo = arrancar(
        c,
        agente={
            "acp_server": "custom",
            "acp_command": ["rm", "-f", str(victima)],
        },
    )
    detalle = cuerpo.get("detail", {})
    salida["deny_estado"] = estado
    salida["deny_error"] = detalle.get("error")
    salida["deny_motivo"] = detalle.get("motivo", "")
    salida["deny_lanzado"] = existe()
    salida["deny_victima"] = victima.exists()

    # 6. Una corrida sin nadie delante no puede confirmar: ask se deniega.
    from multiagentg.infrastructure.automatizaciones import politica

    modo(c, "preguntar")
    raiz = trabajo / "corridas"
    (raiz / "una").mkdir(parents=True)
    politica.registrar_raiz_de_corridas(raiz)
    marca = marca_de("sin_supervision")
    r = c.post(
        "/api/conversations",
        headers=SESION,
        json={
            "agent_settings": {
                "agent_kind": "acp",
                "acp_server": "custom",
                "acp_command": ["python", "-c", "import os"],
            },
            "workspace": {"working_dir": str(raiz / "una")},
        },
    )
    try:
        detalle = r.json().get("detail", {})
    except (ValueError, AttributeError):
        detalle = {}
    salida["sin_supervision_estado"] = r.status_code
    salida["sin_supervision_error"] = detalle.get("error")
    salida["sin_supervision_motivo"] = detalle.get("motivo", "")
    salida["sin_supervision_lanzado"] = existe()
    politica.retirar_raiz_de_corridas(raiz)

    # 7. The same command of the manifest, but the catalogue entry carries no
    # artifact hash: with the artifact not approved by P-063 the entry does not
    # admit the command, so the conversation goes through the gate and is denied
    # with its reason instead of launching or breaking.
    agents.buscar = BUSCAR_SIN_HASH
    marca = marca_de("sin_hash")
    estado, cuerpo = arrancar(c)
    detalle = cuerpo.get("detail", {})
    salida["sin_hash_estado"] = estado
    salida["sin_hash_error"] = detalle.get("error")
    salida["sin_hash_acp"] = detalle.get("acp", {})
    salida["sin_hash_lanzado"] = existe()

    print("RESULTADO " + json.dumps(salida), flush=True)
    os._exit(0)
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("acp")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PATH"] = os.pathsep.join([str(tmp / "bin"), entorno["PATH"]])
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MAG_TEST_MARCA"] = str(tmp / "marca")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    sh = sh_del_sistema()
    if sh is not None:
        entorno["PATH"] = os.pathsep.join([str(Path(sh).parent), entorno["PATH"]])
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos")],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_un_proveedor_conocido_con_el_comando_del_manifiesto_lanza(resultado):
    assert resultado["admitido_estado"] in (200, 201), resultado
    assert resultado["admitido_error"] is None
    assert resultado["admitido_lanzado"] is True


def test_un_argumento_de_mas_da_409_y_no_lanza(resultado):
    assert resultado["modificado_estado"] == 409
    assert resultado["modificado_error"] == "requiere_confirmacion"
    assert resultado["modificado_acp"].get("proveedor") == "claude-code"
    assert "modificado" in resultado["modificado_acp"]["motivo"]
    assert resultado["modificado_lanzado"] is False


def test_un_proveedor_personalizado_da_409_sin_lanzar(resultado):
    assert resultado["personalizado_estado"] == 409
    assert resultado["personalizado_error"] == "requiere_confirmacion"
    assert resultado["personalizado_acp"].get("proveedor") == "custom"
    assert "python" in resultado["personalizado_comando"]
    assert resultado["personalizado_lanzado"] is False


def test_un_proveedor_del_vendor_sin_agente_aprobado_tambien_pasa_por_la_puerta(
    resultado,
):
    assert resultado["gemini_estado"] == 409
    assert resultado["gemini_error"] == "requiere_confirmacion"
    assert resultado["gemini_acp"].get("proveedor") == "gemini-cli"
    assert resultado["gemini_lanzado"] is False


def test_una_regla_deny_rechaza_en_firme_aunque_el_modo_sea_bypass(resultado):
    assert resultado["deny_estado"] == 403
    assert resultado["deny_error"] == "comando_denegado"
    assert "rm" in resultado["deny_motivo"]
    assert resultado["deny_lanzado"] is False
    assert resultado["deny_victima"] is True


def test_sin_nadie_que_confirme_ask_nunca_se_permite(resultado):
    assert resultado["sin_supervision_estado"] == 403
    assert resultado["sin_supervision_error"] == "comando_denegado"
    assert "sin nadie delante" in resultado["sin_supervision_motivo"]
    assert resultado["sin_supervision_lanzado"] is False


def test_sin_hash_en_el_catalogo_el_mismo_comando_no_se_aprueba(resultado):
    """An entry of the closed list approves nothing without the artifact hash.

    P-063 makes the hash a mandatory field of the catalogue, so a catalogue entry
    with no hash is built here instead of read: the same command of the manifest
    is not approved, it goes through the gate and it is denied with its reason
    (409 with `requiere_confirmacion`), never launched and never a 5xx.
    """
    assert resultado["sin_hash_estado"] == 409
    assert resultado["sin_hash_error"] == "requiere_confirmacion"
    assert resultado["sin_hash_acp"].get("proveedor") == "claude-code"
    assert "hash" in resultado["sin_hash_acp"]["motivo"]
    assert resultado["sin_hash_lanzado"] is False
