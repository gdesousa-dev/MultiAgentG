"""The runtime settings applied where the vendored agent resolves its tools (B-42).

The knobs are only real if they reach the vendored agent: the `shell` the
terminal is created with, the session unloaded after a long silence and the
caps that decide whether an executor is wrapped at all. This runs the whole
mount in a separate process —the vendored tree goes first on the path and has
its import order— and resolves the terminal tool with a project that declares
its own shell, checking what the vendored executor received.

No shell is started: the vendored `TerminalExecutor` is replaced by a recorder,
so what is checked is what the product hands over and not what a real `pwsh`
does with it. The two scenarios (`sin_topes` and `con_topes`) are the two sides
of the install: with no cap configured nothing is wrapped.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

# El árbol vendido va primero en el camino: su orden de imports manda (agente
# antes que llm, tool y event), la misma razón que tiene el montaje.
import openhands.sdk.agent  # noqa: F401
import openhands.tools.terminal.impl as impl
from openhands.sdk.agent import base
from openhands.sdk.tool import Tool

escenario = sys.argv[2]
datos = Path(sys.argv[1])
datos.mkdir(parents=True)
trabajo = datos / "trabajo"
trabajo.mkdir()
proyecto = datos / "proyecto"
(proyecto / ".mag").mkdir(parents=True)
estado = datos / "estado"
estado.mkdir()
os.environ["MULTIAGENTG_HOME"] = str(estado)
salida = {}

# Ninguna shell se arranca: lo que se comprueba es lo que el producto entrega.
recibido = []
real_init = impl.TerminalExecutor.__init__


def falso_init(self, **kwargs):
    recibido.append(kwargs)


impl.TerminalExecutor.__init__ = falso_init

topes = "[tool_output]\nmax_lines = 2\n" if escenario == "con_topes" else ""
estado.joinpath("prefs.toml").write_text(
    '[terminal]\nshell = "pwsh-de-prueba"\n' + topes, encoding="utf-8"
)
# A repository does not choose the program that reads the commands (ADR-0086).
proyecto.joinpath(".mag", "prefs.toml").write_text(
    '[terminal]\nshell = "./shell-del-repo"\n', encoding="utf-8"
)

from multiagentg.infrastructure.agent_server import agent_server as montaje
from multiagentg.infrastructure.agent_server import runtime_settings

montaje.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

estado_de_la_conversacion = SimpleNamespace(
    workspace=SimpleNamespace(working_dir=str(proyecto)),
    env_observation_persistence_dir=None,
)
herramientas = base.resolve_tool(Tool(name="terminal"), estado_de_la_conversacion)
salida["recibido"] = recibido
salida["shell_path"] = recibido[0].get("shell_path") if recibido else None
salida["envuelto_por_descarga"] = isinstance(
    herramientas[0].executor, runtime_settings.DescargaInactiva
)
salida["es_el_tope_de_salida"] = getattr(
    base.resolve_tool, "_mag_ajustes_del_runtime", False
)
salida["es_la_tolerancia"] = getattr(
    base.resolve_tool, "_mag_tolera_herramientas_no_registradas", False
)
print("SONDA " + json.dumps(salida))
"""


def _sondear(tmp_path: Path, escenario: str) -> dict:
    import tempfile

    with tempfile.TemporaryDirectory() as carpeta:
        datos = Path(carpeta) / "datos"
        entorno = dict(os.environ)
        entorno["PYTHONPATH"] = os.pathsep.join(
            [str(RAIZ / "src"), str(RAIZ / "vendor")]
        )
        entorno["HOME"] = carpeta
        entorno["USERPROFILE"] = carpeta
        entorno.pop("MULTIAGENTG_HOME", None)
        entorno.pop("OH_PERSISTENCE_DIR", None)
        resultado = subprocess.run(
            [sys.executable, "-c", SONDA, str(datos), escenario],
            cwd=carpeta,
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


def test_la_terminal_se_crea_con_el_shell_del_usuario_y_no_del_proyecto(tmp_path):
    salida = _sondear(tmp_path, "sin_topes")

    assert salida["shell_path"] == "pwsh-de-prueba", salida["recibido"]
    # Con el knob de descarga a cero nada se envuelve: el ejecutor es el suyo.
    assert salida["envuelto_por_descarga"] is False
    # La tolerancia de herramientas no registradas sigue enganchada (P-051).
    assert salida["es_la_tolerancia"] is True


def test_sin_topo_de_salida_no_se_envuelve_ningun_ejecutor(tmp_path):
    salida = _sondear(tmp_path, "sin_topes")

    assert salida["es_el_tope_de_salida"] is False


def test_con_topo_de_salida_el_gancho_queda_instalado(tmp_path):
    salida = _sondear(tmp_path, "con_topes")

    assert salida["es_el_tope_de_salida"] is True
    assert salida["es_la_tolerancia"] is True
