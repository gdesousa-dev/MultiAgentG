"""El estado del servidor vendido cae dentro del directorio configurado (P-027).

El vendor construye su servicio de conversaciones y el de eventos de bash con
`get_default_config()`, un global propio, y no con la config que monta `mag`.
Sin fijarlo, las conversaciones van a `workspace/` del directorio de arranque.
Se prueba en un proceso aparte con cwd y HOME vacíos: al terminar no puede
haber nada en ellos.
"""

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

SONDA = """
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
with TestClient(app, base_url="http://127.0.0.1") as cliente:
    r = cliente.get(
        "/api/conversations/search", headers={"X-Session-API-Key": "t" * 32}
    )
    print("search", r.status_code)
    print("conv", Path(app.state.conversation_service.conversations_dir).resolve())
    print("bash", Path(app.state.bash_event_service.bash_events_dir).resolve())
    print(
        "worktrees",
        Path(app.state.conversation_service.conversation_worktree_root).resolve(),
    )
"""


def test_conversaciones_y_bash_en_el_directorio_configurado(tmp_path):
    cwd, home, datos = tmp_path / "cwd", tmp_path / "home", tmp_path / "datos"
    for d in (cwd, home, datos):
        d.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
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
    lineas = dict(
        linea.split(" ", 1)
        for linea in resultado.stdout.splitlines()
        if linea.split(" ", 1)[0] in {"search", "conv", "bash", "worktrees"}
    )
    assert lineas.get("search") == "200", resultado.stdout + resultado.stderr
    assert lineas["conv"] == str((datos / "conversations").resolve())
    assert lineas["bash"] == str((datos / "bash_events").resolve())
    # Los worktrees de las conversaciones (`worktree: true`) también: por
    # defecto el vendor los pone en /tmp/conversation-worktrees, una ruta fija
    # y compartida que ignora --data-dir.
    assert lineas["worktrees"] == str((datos / "worktrees").resolve())
    assert sorted(p.name for p in cwd.iterdir()) == []
