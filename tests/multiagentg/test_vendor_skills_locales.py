"""El servidor vendido solo carga skills locales: nada remoto (P-039).

El vendor sabe clonar de git, a demanda, un repositorio público de skills, los
marketplaces registrados, los plugins y las skills instaladas desde una URL, y
los repositorios de organización. Decisión del dueño (2026-09-30): ninguna de
esas vías descarga; solo se cargan las skills locales del usuario y las del
proyecto.

Se prueba en un proceso aparte con cwd, HOME y estado vacíos. La sonda
sustituye `subprocess.Popen` por una grabadora que anota todo `git` y no lo
ejecuta: así la prueba no toca la red y falla si alguna ruta lo intenta.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import subprocess
import sys
from pathlib import Path

llamadas = []
_popen = subprocess.Popen


class Grabadora(_popen):
    def __init__(self, args, *a, **k):
        partes = [str(x) for x in args] if isinstance(args, (list, tuple)) else [str(args)]
        if Path(partes[0]).name in ("git", "git.exe"):
            llamadas.append(partes[1:])
            raise FileNotFoundError("git no se ejecuta en la sonda")
        super().__init__(args, *a, **k)


subprocess.Popen = Grabadora

from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server as a

base = Path(sys.argv[1])
datos, proyecto, fuente = base / "datos", base / "proyecto", base / "fuente"
H = {"X-Session-API-Key": "t" * 32}


def skill(carpeta, nombre):
    carpeta.mkdir(parents=True)
    (carpeta / "SKILL.md").write_text(
        "---\nname: " + nombre + "\ndescription: skill de prueba\n---\ncuerpo\n",
        encoding="utf-8",
    )


skill(Path.home() / ".agents" / "skills" / "skill-usuario", "skill-usuario")
skill(proyecto / ".agents" / "skills" / "skill-proyecto", "skill-proyecto")
skill(fuente / "skill-instalada", "skill-instalada")

remoto = {"name": "m", "source": "github:dueno/repo", "auto_load": True}
org = {
    "repository": "o/r",
    "provider": "github",
    "org_repo_url": "https://ejemplo.invalid/o/r.git",
    "org_name": "o",
}
r = {}


def cuerpo(respuesta):
    try:
        return respuesta.json()
    except ValueError:
        return respuesta.text[:200]


app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
with TestClient(app, base_url="http://127.0.0.1") as c:
    p = c.post("/api/skills", json={"project_dir": str(proyecto)}, headers=H)
    r["por_defecto"] = [p.status_code, cuerpo(p)]
    p = c.post(
        "/api/skills",
        json={
            "project_dir": str(proyecto),
            "registered_marketplaces": [remoto],
            "org_configs": [org],
        },
        headers=H,
    )
    r["con_remotos"] = [p.status_code, cuerpo(p)]
    r["sync"] = c.post("/api/skills/sync", headers=H).status_code
    r["catalogo_skills"] = cuerpo(c.get("/api/skills/marketplace", headers=H))
    r["catalogo_plugins"] = cuerpo(c.get("/api/plugins/marketplace", headers=H))
    r["instalar_skill_git"] = c.post(
        "/api/skills/install", json={"source": "github:dueno/repo"}, headers=H
    ).status_code
    r["instalar_plugin_git"] = c.post(
        "/api/plugins/install", json={"source": "github:dueno/repo"}, headers=H
    ).status_code
    r["instalar_skill_local"] = c.post(
        "/api/skills/install", json={"source": str(fuente / "skill-instalada")}, headers=H
    ).status_code
    p = c.post("/api/skills", json={"project_dir": str(proyecto)}, headers=H)
    r["tras_instalar"] = [s["name"] for s in cuerpo(p)["skills"]]

    espacio = datos / "ws"
    espacio.mkdir(parents=True)
    conversacion = {
        "agent": {
            "llm": {"model": "openai/prueba", "api_key": "k", "usage_id": "x"},
            "tools": [{"name": "terminal"}],
            "agent_context": {
                "load_public_skills": True,
                "registered_marketplaces": [remoto],
            },
        },
        "workspace": {"working_dir": str(espacio)},
    }
    r["conversacion"] = c.post("/api/conversations", json=conversacion, headers=H).status_code

    # El primer mensaje (send_message) resuelve los marketplaces registrados
    # del contexto; aquí se llama directo para no disparar al LLM.
    from openhands.sdk import LLM, Agent, Conversation
    from openhands.sdk.context import AgentContext
    from openhands.sdk.marketplace.registration import MarketplaceRegistration

    contexto = AgentContext(
        load_public_skills=True,
        registered_marketplaces=[MarketplaceRegistration(**remoto)],
    )
    agente = Agent(
        llm=LLM(model="openai/prueba", api_key="k", usage_id="x"),
        tools=[],
        agent_context=contexto,
    )
    dialogo = Conversation(agent=agente, workspace=str(espacio), visualizer=None)
    dialogo._ensure_plugins_loaded()
    r["skills_del_contexto"] = [s.name for s in dialogo.agent.agent_context.skills]

r["git"] = llamadas
print("RESULTADO " + json.dumps(r))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("skills")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["OH_PERSISTENCE_DIR"] = str(base / "agente")
    entorno["OH_REGISTERED_MARKETPLACES"] = json.dumps(
        [{"name": "global", "source": "github:dueno/otro", "auto_load": True}]
    )
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, resultado.stdout + resultado.stderr
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_ninguna_ruta_del_vendor_toca_la_red_con_git(sonda):
    de_red = {"clone", "fetch", "pull", "ls-remote", "submodule"}
    assert [g for g in sonda["git"] if de_red & set(g)] == []


def test_las_rutas_remotas_responden_sin_cargar_nada(sonda):
    assert sonda["por_defecto"][0] == 200
    assert sonda["con_remotos"][0] == 200
    assert sonda["con_remotos"][1]["sources"]["org"] == 0
    assert sonda["con_remotos"][1]["sources"]["registered_marketplaces"] == 0
    assert sonda["catalogo_skills"] == {"skills": []}
    assert sonda["catalogo_plugins"] == {"plugins": []}
    assert sonda["instalar_skill_git"] == 400
    assert sonda["instalar_plugin_git"] == 400
    assert sonda["conversacion"] in (200, 201)
    assert sonda["skills_del_contexto"] == []


def test_siguen_cargando_las_skills_del_usuario_y_del_proyecto(sonda):
    codigo, cuerpo = sonda["por_defecto"]
    assert codigo == 200
    assert sorted(s["name"] for s in cuerpo["skills"]) == [
        "skill-proyecto",
        "skill-usuario",
    ]
    assert cuerpo["sources"]["project"] == 1
    assert cuerpo["sources"]["sdk_base"] == 1


def test_instalar_desde_una_ruta_local_sigue_funcionando(sonda):
    assert sonda["instalar_skill_local"] == 200
    assert "skill-instalada" in sonda["tras_instalar"]
