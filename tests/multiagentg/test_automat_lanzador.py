"""What a run's own process does before its script starts (P-103).

It reads what the server says of its conversation. The server gives the terminal tool its own action class
(`infrastructure.terminal_action`), and every conversation names it in its events:
in the tools of the system prompt and in each command. The run is a client of
that conversation in another process, where only the vendored classes were known,
so it failed on reading the first of those events: the agent finished its task
and the run was written down as FAILED, three times until it was disabled.

And it calls nobody but the server: importing LiteLLM downloads its lists from
GitHub unless the environment says to use the ones it brings, and what the
server fixes in its own process does not reach the minimal one of a run.
"""

import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure.automatizaciones.ejecutor import _entorno_de_la_corrida
from tests.multiagentg.servidor_falso import ServidorFalso

RAIZ = Path(__file__).resolve().parents[2]
LANZADOR = (
    RAIZ / "src" / "multiagentg" / "infrastructure" / "automatizaciones" / "lanzador.py"
)

#: Stands where the package's script goes: it reads an action as the
#: conversation client does, by the name the server wrote in it.
GUION = """
from openhands.sdk.tool.schema import Action

leida = Action.model_validate(
    {"kind": "AccionDeTerminal", "command": "echo hola", "background": True}
)
print("LEIDA", type(leida).__name__, leida.command, leida.background)
"""


#: Stands where the package's script goes: it gives the library's own threads the
#: time to finish what they started when it was imported.
GUION_DE_LISTAS = """
import threading

import litellm

for hilo in threading.enumerate():
    if hilo is not threading.current_thread():
        hilo.join(30)
print("LISTAS", len(litellm.model_cost) > 0)
"""


def test_la_corrida_no_descarga_las_listas_de_litellm(tmp_path: Path):
    """The addresses of the lists are a server of this machine: nobody calls it.

    It is watched from the other end because the library downloads them with a
    client that is not Python's, which no hook of the interpreter sees.
    """
    corrida = tmp_path / "corrida"
    corrida.mkdir()
    (corrida / "main.py").write_text(GUION_DE_LISTAS, encoding="utf-8")
    with ServidorFalso() as github:
        entorno = _entorno_de_la_corrida(
            {
                "LITELLM_MODEL_COST_MAP_URL": f"{github.url}/precios.json",
                "LITELLM_ANTHROPIC_BETA_HEADERS_URL": f"{github.url}/cabeceras.json",
            },
            RAIZ / "vendor",
        )
        visto = subprocess.run(
            [sys.executable, str(LANZADOR), str(corrida)],
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        pedidas = [peticion.ruta for peticion in github.peticiones]
    assert visto.returncode == 0, visto.stderr[-2000:]
    assert "LISTAS True" in visto.stdout
    assert pedidas == []


def test_la_corrida_lee_la_accion_de_terminal_del_servidor(tmp_path: Path):
    corrida = tmp_path / "corrida"
    corrida.mkdir()
    (corrida / "main.py").write_text(GUION, encoding="utf-8")
    visto = subprocess.run(
        [sys.executable, str(LANZADOR), str(corrida)],
        env=_entorno_de_la_corrida({}, RAIZ / "vendor"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert visto.returncode == 0, visto.stderr[-2000:]
    assert "LEIDA AccionDeTerminal echo hola True" in visto.stdout
