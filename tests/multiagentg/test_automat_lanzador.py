"""What a run's own process does before its script starts (P-103).

It reads what the server says of its conversation. The server gives the terminal tool its own action class
(`infrastructure.terminal_action`), and every conversation names it in its events:
in the tools of the system prompt and in each command. The run is a client of
that conversation in another process, where only the vendored classes were known,
so it failed on reading the first of those events: the agent finished its task
and the run was written down as FAILED, three times until it was disabled.
"""

import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure.automatizaciones.ejecutor import _entorno_de_la_corrida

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
