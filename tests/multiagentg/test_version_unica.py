"""La versión del producto sale de una sola fuente: `pyproject.toml` (P-037).

La auditoría encontró cuatro cifras a la vez: pyproject e instalador 6.2.56, los
metadatos instalados 6.2.51 (`mag version`), el respaldo de `_get_version` y el
`/server_info` del servidor vendido 6.2.41. Aquí se comparan las declaradas
entre sí y con lo que reporta el servidor. El servidor vendido se prueba en un
proceso aparte (la suite corre sin `vendor/` en la ruta; patrón de
`test_vendor_estado.py`).
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from fastapi.testclient import TestClient

import multiagentg
from multiagentg.infrastructure.agent_server import agent_server

RAIZ = Path(__file__).resolve().parents[2]
TITULO = "MultiAgentG Agent Server"


def _version_pyproject() -> str:
    datos = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    return datos["project"]["version"]


def _version_instalador() -> str:
    iss = (RAIZ / "installer" / "install-mag-online.iss").read_text(encoding="utf-8")
    encontrada = re.search(r'^#define AppVersion "([^"]+)"', iss, re.MULTILINE)
    assert encontrada, "el .iss ya no declara `#define AppVersion`"
    return encontrada.group(1)


def _versiones_de_la_app_de_escritorio() -> dict[str, str]:
    """La versión de la ventana en sus tres sitios: Tauri, Cargo y el lock."""
    carpeta = RAIZ / "desktop-tauri"
    conf = json.loads((carpeta / "tauri.conf.json").read_text(encoding="utf-8"))
    cargo = tomllib.loads((carpeta / "Cargo.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((carpeta / "Cargo.lock").read_text(encoding="utf-8"))
    del_lock = [
        paquete["version"]
        for paquete in lock["package"]
        if paquete["name"] == cargo["package"]["name"]
    ]
    assert len(del_lock) == 1, "Cargo.lock debe traer la app una sola vez"
    return {
        "tauri.conf.json": conf["version"],
        "Cargo.toml": cargo["package"]["version"],
        "Cargo.lock": del_lock[0],
    }


def test_la_app_de_escritorio_dice_la_version_del_producto():
    """P-037: la ventana llevaba su propio 0.1.0. Decisión del agente por la
    orden del dueño del 2026-10-05: una sola cifra para todo el producto."""
    declarada = _version_pyproject()
    assert _versiones_de_la_app_de_escritorio() == {
        "tauri.conf.json": declarada,
        "Cargo.toml": declarada,
        "Cargo.lock": declarada,
    }


def test_el_ejemplo_de_la_plantilla_de_incidencias_es_la_version_del_producto():
    plantilla = (RAIZ / ".github" / "ISSUE_TEMPLATE" / "bug-report.yml").read_text(
        encoding="utf-8"
    )
    ejemplo = re.search(r'^\s+placeholder: "([^"]+)"', plantilla, re.MULTILINE)
    assert ejemplo, "la plantilla ya no declara el placeholder de la versión"
    assert ejemplo.group(1) == _version_pyproject()


def test_pyproject_instalador_y_paquete_dicen_lo_mismo():
    declarada = _version_pyproject()
    assert _version_instalador() == declarada, (
        "el instalador y pyproject.toml declaran versiones distintas: súbelas juntas"
    )
    assert multiagentg.__version__ == declarada


def test_version_del_arbol_de_fuentes_gana_a_metadatos_viejos(tmp_path, monkeypatch):
    """Un editable instalado antes de subir la versión trae metadatos viejos
    (6.2.51 frente a 6.2.56): dentro del árbol de fuentes manda pyproject."""
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "multiagentg"\nversion = "9.8.7"\n', encoding="utf-8"
    )
    monkeypatch.setattr(multiagentg, "_distribution_version", lambda nombre: "6.2.51")
    assert multiagentg._resolve_version(pyproject) == "9.8.7"


def test_version_sin_arbol_usa_los_metadatos(tmp_path, monkeypatch):
    """Instalado como rueda no hay pyproject al lado: valen los metadatos."""
    monkeypatch.setattr(multiagentg, "_distribution_version", lambda nombre: "1.2.3")
    assert multiagentg._resolve_version(tmp_path / "no-existe.toml") == "1.2.3"


def test_version_de_otro_proyecto_no_se_toma(tmp_path, monkeypatch):
    """Un pyproject ajeno (otro `name`) no es nuestra fuente de verdad."""
    ajeno = tmp_path / "pyproject.toml"
    ajeno.write_text('[project]\nname = "otro"\nversion = "0.0.1"\n', encoding="utf-8")
    monkeypatch.setattr(multiagentg, "_distribution_version", lambda nombre: "1.2.3")
    assert multiagentg._resolve_version(ajeno) == "1.2.3"


def test_version_sin_fuente_no_inventa_una_cifra(tmp_path, monkeypatch):
    def sin_metadatos(nombre):
        raise PackageNotFoundError(nombre)

    monkeypatch.setattr(multiagentg, "_distribution_version", sin_metadatos)
    assert multiagentg._resolve_version(tmp_path / "no-existe.toml") == "0+unknown"


def test_el_servidor_no_lleva_ninguna_cifra_escrita_a_mano():
    fuente = Path(agent_server.__file__).read_text(encoding="utf-8")
    assert not re.search(r'"\d+\.\d+\.\d+"', fuente), (
        "agent_server.py lleva una versión literal: debe salir de multiagentg.__version__"
    )


def test_servidor_sin_vendor_anuncia_la_version_unica(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    declarada = _version_pyproject()
    assert agent_server._get_version() == declarada
    app = agent_server.create_app(auth_token="t")
    assert app.version == declarada
    # P-059: la guardia de Host y Origin pide un Host de loopback, que es el que
    # manda cualquier cliente real.
    cliente = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    info = cliente.get("/api/server_info").json()
    assert info["title"] == TITULO
    assert info["version"] == declarada


SONDA = """
import json
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
salida = {"vendor": a.VENDOR_AVAILABLE, "app": [app.title, app.version]}
cliente = TestClient(app, base_url="http://127.0.0.1")
for ruta in ("/server_info", "/", "/api/server_info"):
    respuesta = cliente.get(ruta)
    salida[ruta] = [respuesta.status_code, respuesta.json()]
print("SONDA " + json.dumps(salida))
"""


def _sondear_con_vendor(tmp_path: Path) -> dict:
    cwd, home, datos = tmp_path / "cwd", tmp_path / "home", tmp_path / "datos"
    for carpeta in (cwd, home, datos):
        carpeta.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home / ".multiagentg")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(datos)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lineas = [
        linea for linea in resultado.stdout.splitlines() if linea.startswith("SONDA ")
    ]
    assert lineas, resultado.stdout + resultado.stderr
    return json.loads(lineas[-1].removeprefix("SONDA "))


def test_server_info_del_vendor_lleva_titulo_y_version_propios(tmp_path):
    """El `/server_info` y el `/` que sirve el vendor anunciaban el título del
    servidor vendido y su 6.2.41; ahora dicen el título y la versión de mag,
    sin perder los campos que lee el canvas (`uptime`, `usable_tools`...)."""
    declarada = _version_pyproject()
    salida = _sondear_con_vendor(tmp_path)
    assert salida["vendor"] is True, "el vendor no se importó en el proceso de la sonda"
    assert salida["app"] == [TITULO, declarada]
    for ruta in ("/server_info", "/", "/api/server_info"):
        estado, cuerpo = salida[ruta]
        assert estado == 200, ruta
        assert cuerpo["title"] == TITULO, ruta
        assert cuerpo["version"] == declarada, ruta
    vendido = salida["/server_info"][1]
    for campo in ("uptime", "idle_time", "usable_tools", "capabilities"):
        assert campo in vendido, f"/server_info perdió el campo {campo!r} del vendor"


def test_server_info_del_vendor_no_dice_unknown_en_las_versiones(tmp_path):
    """P-073: `sdk_version`, `tools_version` y `workspace_version` salían como
    «unknown» (el vendor solo trae metadatos de su servidor). Decisión del dueño
    (2026-10-01): llevan la versión del producto, como `version`."""
    declarada = _version_pyproject()
    salida = _sondear_con_vendor(tmp_path)
    # `/api/server_info` es la ruta propia de mag y no lleva esos campos.
    for ruta in ("/server_info", "/"):
        cuerpo = salida[ruta][1]
        for campo in ("sdk_version", "tools_version", "workspace_version"):
            assert cuerpo.get(campo) == declarada, (ruta, campo, cuerpo.get(campo))


def test_la_version_del_servidor_la_acepta_el_canvas():
    """El canvas compara la `version` de `/server_info` con un suelo: exige tres
    números separados por puntos y que no sea menor que el suelo de su config."""
    defaults = RAIZ / "vendor" / "agent-canvas" / "config" / "defaults.json"
    suelo = json.loads(defaults.read_text(encoding="utf-8"))["compatibility"][
        "minimumAgentServer"
    ]
    declarada = _version_pyproject()
    trozos = declarada.split(".")
    assert len(trozos) == 3 and all(t.isdigit() for t in trozos), declarada
    assert tuple(int(t) for t in trozos) >= tuple(int(t) for t in suelo.split("."))
