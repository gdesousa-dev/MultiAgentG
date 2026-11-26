"""Engram against a real MCP server: save, recall in a later session, seed (P-121).

The suite runs without `vendor/` on the path, so this half runs in a process of
its own with `src` and `vendor` on `PYTHONPATH` (the pattern of
`test_llm_agente.py`). On the other side of the wire there is a CONTROLLED FAKE
server —a FastMCP script that keeps its memories in a JSON file—, not the real
Engram: the product's door, the SDK's MCP client and the stdio transport are
the real ones, the store is a double, and that is said in every assertion's
name. What is proven here is the contract through that door, not Engram itself.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_HOLGADO_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: The wait the fake Engram gets, from `plazos.py` rather than a number of our
#: own: a deadline set by hand is what made this suite fail on a loaded runner,
#: where starting Python and the MCP handshake took more than the 20 s it asked.
ESPERA_S = PLAZO_HOLGADO_S
#: A fake Engram: Engram's three tools, Engram's documented failure (a write on
#: an unregistered session), and a store of its own in a JSON file.
ENGRAM_FALSO = """
from fastmcp import FastMCP
import json
import sys
from pathlib import Path

ALMACEN = Path(sys.argv[1])
SESION = Path(sys.argv[2])
mcp = FastMCP("engram")


def _leer():
    return json.loads(ALMACEN.read_text(encoding="utf-8")) if ALMACEN.exists() else []


def _escribir(memorias):
    ALMACEN.write_text(json.dumps(memorias, ensure_ascii=False), encoding="utf-8")


@mcp.tool()
def mem_save(title: str, content: str, type: str = "decision", project: str = "") -> str:
    if not SESION.exists():
        raise RuntimeError(
            "session registration was not acknowledged; verify that the Engram "
            "server is available and retry"
        )
    memorias = _leer()
    entrada = {"id": len(memorias) + 1, "title": title, "content": content, "type": type}
    if project:
        entrada["project"] = project
    memorias.append(entrada)
    _escribir(memorias)
    return json.dumps({"guardada": entrada["id"]})


@mcp.tool()
def mem_search(query: str, limit: int = 5) -> str:
    memorias = _leer()
    aguja = (query or "").lower()
    halladas = [
        m for m in memorias if aguja in (m["title"] + " " + m["content"]).lower()
    ]
    return json.dumps(halladas[:limit], ensure_ascii=False)


@mcp.tool()
def mem_session_start(id: str, directory: str) -> str:
    SESION.write_text(json.dumps({"id": id, "directory": directory}), encoding="utf-8")
    return json.dumps({"ok": True})


if __name__ == "__main__":
    mcp.run()
"""

SONDA_MEMORIA = """
import json
import os
import sys
from pathlib import Path

ESPERA_S = %(espera_s)s

datos = Path(sys.argv[1])
almacen = datos / "almacen.json"
marca = datos / "sesion.json"

(datos / "engram_falso.py").write_text(%(falso)r, encoding="utf-8")
servidor_falso = str(datos / "engram_falso.py")

os.environ["MAG_ENGRAM_COMANDO"] = sys.executable
os.environ["MAG_ENGRAM_ARGUMENTOS"] = json.dumps([servidor_falso, str(almacen), str(marca)])
os.environ["MAG_ENGRAM_ESPERA_S"] = str(ESPERA_S)

from multiagentg.infrastructure.engram import ConfigEngram, MemoriaEngram

salida = {}

# A session that was never registered: Engram's documented symptom 1. The store
# answers, the writes do not, until one mem_session_start.
a = MemoriaEngram()
salida["recuperacion"] = [
    a.guardar("una decision", "el cerebro se elige en mag", proyecto="MultiAgentG").estado,
    marca.is_file(),
]

# A later session: another door, another connection, the same store.
b = MemoriaEngram()
recordada = b.recordar("cerebro")
salida["recordada"] = [recordada.estado, recordada.ok, "el cerebro se elige en mag" in recordada.mensaje]

# A memory that carries a credential: refused, and the fake store kept nothing.
c = MemoriaEngram()
rechazo = c.guardar("la clave", "MAG_AUTH_TOKEN=abcdefgh12345678")
salida["rechazo"] = [rechazo.estado, rechazo.ok, rechazo.mensaje]
salida["almacen"] = almacen.read_text(encoding="utf-8")

# A command that does not exist: an answer, not a crash.
roto = MemoriaEngram(
    ConfigEngram(comando=sys.executable, argumentos=(str(datos / "no-existe.py"),))
)
caida = roto.guardar("otra decision", "contenido sin secretos")
salida["caida"] = [caida.estado, caida.ok, bool(caida.mensaje)]

print("SONDA " + json.dumps(salida, ensure_ascii=False))
"""

SONDA_SIEMBRA = """
import json
import os
import sys
from pathlib import Path

datos = Path(sys.argv[1])
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")
os.environ["MAG_ENGRAM_COMANDO"] = sys.executable
os.environ["MAG_ENGRAM_ARGUMENTOS"] = json.dumps(["-c", "pass"])

from multiagentg.infrastructure.engram import sembrar

salida = {}
salida["primera"] = sembrar(None)
salida["segunda"] = sembrar(None)

# After the first call the SDK is loaded in its own order; the probe reads the
# store the way the canvas would (the settings the agent is served).
from openhands.agent_server.persistence import get_settings_store


def entrada():
    ajustes = get_settings_store().load()
    servidores = dict(getattr(ajustes.agent_settings, "mcp_config", None) or {})
    servidor = servidores.get("engram")
    if servidor is None:
        return None
    return {
        "command": servidor.command,
        "transport": servidor.transport,
        "args": list(servidor.args or []),
    }


salida["entrada"] = entrada()


def a_mano(ajustes):
    from openhands.sdk.mcp.config import MCPServer

    servidores = dict(getattr(ajustes.agent_settings, "mcp_config", None) or {})
    servidores["engram"] = MCPServer(url="https://engram.mio/mcp", transport="http")
    ajustes.agent_settings = ajustes.agent_settings.model_copy(
        update={"mcp_config": servidores}
    )
    return ajustes


get_settings_store().update(a_mano)
salida["tras_a_mano"] = sembrar(None)
salida["entrada_final"] = entrada()

print("SONDA " + json.dumps(salida, ensure_ascii=False))
"""


def _sondear(guion: str, nombre: str, tmp_path: Path) -> dict:
    datos = tmp_path / nombre / "datos"
    datos.mkdir(parents=True)
    cwd = tmp_path / nombre / "cwd"
    cwd.mkdir()
    home = tmp_path / nombre / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno.pop("MAG_AUTH_TOKEN", None)
    for variable in list(entorno):
        if variable.startswith("MAG_ENGRAM"):
            entorno.pop(variable)
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            guion % {"falso": ENGRAM_FALSO, "espera_s": str(ESPERA_S)},
            str(datos),
        ],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [
        linea for linea in resultado.stdout.splitlines() if linea.startswith("SONDA ")
    ]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1].removeprefix("SONDA "))


@pytest.fixture(scope="module")
def memoria(tmp_path_factory):
    """The memory sonda, run once for the module: it is expensive on purpose."""
    return _sondear(SONDA_MEMORIA, "memoria", tmp_path_factory.mktemp("engram"))


@pytest.fixture(scope="module")
def siembra(tmp_path_factory):
    return _sondear(SONDA_SIEMBRA, "siembra", tmp_path_factory.mktemp("siembra"))


def test_a_decision_is_saved_and_recalled_in_a_later_session(memoria):
    """Through the real MCP stack, against the fake server (P-121)."""
    assert memoria["recuperacion"] == ["saved", True]
    assert memoria["recordada"][:2] == ["recalled", True]
    assert memoria["recordada"][2] is True


def test_a_memory_with_a_credential_leaves_nothing_in_the_store(memoria):
    """The refusal happens before the call: the fake store has no secret."""
    assert memoria["rechazo"][0] == "refused"
    assert memoria["rechazo"][1] is False
    assert "abcdefgh12345678" not in memoria["almacen"]
    assert "el cerebro se elige en mag" in memoria["almacen"]


def test_an_unreachable_engram_is_an_answer_not_a_crash(memoria):
    assert memoria["caida"][0] == "unavailable"
    assert memoria["caida"][1] is False
    assert memoria["caida"][2] is True


def test_the_agent_gets_engram_in_its_mcp_settings(siembra):
    """The seed writes the server the configuration describes, once (P-121)."""
    assert siembra["primera"] == "sembrado"
    assert siembra["segunda"] == "ya configurado"
    assert siembra["entrada"] == {
        "command": sys.executable,
        "transport": "stdio",
        "args": ["-c", "pass"],
    }


def test_an_entry_the_owner_put_by_hand_is_not_overwritten(siembra):
    assert siembra["tras_a_mano"] == "ya configurado"
    assert siembra["entrada_final"] == {
        "command": None,
        "transport": "http",
        "args": [],
    }
