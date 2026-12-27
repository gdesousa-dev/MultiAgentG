"""The plugins loaded from the vendored SDK, behind the gate, on the real app (P-122).

With the real server mounted (`mag server`'s wiring), a controlled fake plugin
—marked as such in the name it declares and in the file its command writes— is
declared in `plugins.toml` of the state directory, and what is checked is what
P-122 asked for:

- the route exists: a request with no credential is answered with a refusal,
  not with a route nobody mounted (the hole P-114 left behind);
- the declared plugin runs its hook through the same execution gate every
  other command surface goes through, and the hook of a point the manifest does
  not declare is refused with its reason;
- a folder that no `[[plugins]]` entry declares is discovered by the real
  loader, and none of its hooks is admitted or runs.

Everything false in this file is the plugins: one declared directory with a
manifest and two command hooks, one of them undeclared, and another one with the
same hooks that nobody declares. The manifest, the gate, the route and the hook
semantics are the product's own.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32

SONDA = r"""
import json
import os
import sys
from pathlib import Path

datos = Path(sys.argv[1])
estado = datos / "estado"
trabajo = datos / "trabajo"
estado.mkdir(parents=True)
trabajo.mkdir(parents=True)
# The product's state directory: the gate reads its prefs and its rules here.
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str((estado / "agente").resolve())

TOKEN = "t" * 32
BEARER = {"Authorization": "Bearer " + TOKEN}

# The gate of this state: a mode that runs, a rule that lets the command of the
# hook through, and no bash deny rule (nothing opaque left to confirm).
(estado / "prefs.toml").write_text(
    '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
)
(estado / "permisos.toml").write_text(
    '[[reglas]]\nherramienta = "bash"\npatron = "*"\nveredicto = "allow"\n',
    encoding="utf-8",
)

# The fake plugin of these tests: two command hooks, one of them (PostToolUse)
# not declared in the manifest. Its command writes a marker file, so running the
# hook is a fact on disk and not a claim in a log.
marcador = estado / "marco.txt"
comando = (
    sys.executable
    + " -c "
    + json.dumps("open(r" + repr(str(marcador)) + ",'w').write('corrio')")
)
falso = estado / "plugins" / "falso-de-la-prueba-p122"
(falso / ".claude-plugin").mkdir(parents=True)
(falso / "hooks").mkdir(parents=True)
(falso / ".claude-plugin" / "plugin.json").write_text(
    json.dumps({"name": "falso-de-la-prueba-p122", "version": "9.9.9"}),
    encoding="utf-8",
)
(falso / "hooks" / "hooks.json").write_text(
    json.dumps(
        {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "*",
                        "hooks": [{"type": "command", "command": comando}],
                    }
                ],
                "PostToolUse": [
                    {
                        "matcher": "*",
                        "hooks": [{"type": "command", "command": comando}],
                    }
                ],
            }
        }
    ),
    encoding="utf-8",
)
# A folder nobody declares, with a hook that would leave its own marker.
marcador_suelto = estado / "marco-suelto.txt"
suelto = estado / "plugins" / "sueltito"
(suelto / "hooks").mkdir(parents=True)
(suelto / "hooks" / "hooks.json").write_text(
    (falso / "hooks" / "hooks.json")
    .read_text(encoding="utf-8")
    .replace("marco.txt", "marco-suelto.txt"),
    encoding="utf-8",
)
# Its parts, and a file of the root that is a plugin by itself: both would throw.
(suelto / "package.json").write_text(
    json.dumps({"name": "suelto-npm", "exports": {"./server": "./s.js"}}),
    encoding="utf-8",
)
(suelto / "s.js").write_text("throw new Error('ran')", encoding="utf-8")
(estado / "plugins" / "directo.ts").write_text(
    "throw new Error('ran')", encoding="utf-8"
)

(estado / "plugins.toml").write_text(
    '[[plugins]]\nname = "falso-de-la-prueba-p122"\n'
    'source = "falso-de-la-prueba-p122"\n\n[plugins.hooks]\npre_tool = "allow"\n',
    encoding="utf-8",
)

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=estado / "conversations",
    workspace_path=estado / "workspace",
)
salida = {"vendor": a.VENDOR_AVAILABLE}

with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # The route is mounted and authenticates by itself: with no credential the
    # answer is a refusal, never a route nobody hung (P-114).
    r = c.get("/api/plugins")
    salida["sin_credencial"] = r.status_code
    r = c.get("/api/plugins", headers=BEARER)
    salida["con_credencial"] = r.status_code
    salida["cuerpo"] = r.json()

# The loader and the gate, in process, with the vendored SDK on the path.
from multiagentg.infrastructure.agent_server.gate_ejecucion import autorizar_comando
from multiagentg.infrastructure.plugins.puerta import Veredicto, ejecutar_hook
from multiagentg.infrastructure.plugins.registro import cargar_declarados

resultado = cargar_declarados()
salida["cargados"] = [cargado.cargado.name for cargado in resultado.cargados]
salida["rechazados"] = [list(rechazo) for rechazo in resultado.rechazados]
decision = next(
    d
    for cargado in resultado.cargados
    for d in cargado.decisiones
    if d.veredicto is Veredicto.ADMITIDO
)
hook = next(
    h
    for h in resultado.cargados[0].cargado.hooks
    if h.evento == "pre_tool_use"
)
resultado_hook = ejecutar_hook(
    decision, hook, cwd=str(estado), autorizar=autorizar_comando
)
sin_puerta = ejecutar_hook(decision, hook, cwd=str(estado))
salida["hook"] = {
    "ejecutado": resultado_hook.ejecutado,
    "exito": resultado_hook.exito,
    "motivo": resultado_hook.motivo,
}
salida["sin_puerta"] = {
    "ejecutado": sin_puerta.ejecutado,
    "motivo": sin_puerta.motivo,
}
descubierto = next(c for c in resultado.cargados if c.declaracion.name == "sueltito")
salida["suelto"] = {
    "origin": descubierto.origin,
    "hooks": len(descubierto.cargado.hooks),
    "admitidos": len(descubierto.admitidos),
    "ejecutados": [
        ejecutar_hook(d, h, cwd=str(estado), autorizar=autorizar_comando).ejecutado
        for d, h in zip(descubierto.decisiones, descubierto.cargado.hooks, strict=True)
    ],
    "marco": marcador_suelto.exists(),
}
partes = descubierto.cargado.entries
salida["partes"] = {"package": partes.name, "parts": partes.parts()}
salida["marco"] = (
    marcador.read_text(encoding="utf-8") if marcador.exists() else None
)

print("RESULTADO " + json.dumps(salida), flush=True)
os._exit(0)
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("plugins")
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    entorno["MULTIAGENTG_HOME"] = str(tmp / "home")
    entorno["HOME"] = str(tmp / "home")
    entorno["USERPROFILE"] = str(tmp / "home")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp)],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_the_route_is_mounted_and_authenticates(sonda):
    assert sonda["vendor"] is True, "el vendor no se importó en el proceso de la sonda"
    assert sonda["sin_credencial"] == 401
    assert sonda["sin_credencial"] != 404
    assert sonda["con_credencial"] == 200


def test_the_declared_plugin_appears_with_its_admitted_hook(sonda):
    cuerpo = sonda["cuerpo"]
    assert cuerpo["on"] is True
    plugins = {p["name"]: p for p in cuerpo["plugins"]}
    assert "falso-de-la-prueba-p122" in plugins
    hooks = plugins["falso-de-la-prueba-p122"]["hooks"]
    admitidos = [h for h in hooks if h["veredicto"] == "admitido"]
    rechazados = [h for h in hooks if h["veredicto"] == "rechazado"]
    assert [(h["punto"], h["efecto"]) for h in admitidos] == [("pre_tool", "permitir")]
    assert [h["punto"] for h in rechazados] == ["post_tool"]
    assert "no está declarado" in rechazados[0]["motivo"]


def test_a_folder_nobody_declares_is_discovered_and_runs_nothing(sonda):
    assert sonda["suelto"] == {
        "origin": "global-discovery",
        "hooks": 2,
        "admitidos": 0,
        "ejecutados": [False, False],
        "marco": False,
    }
    plugins = {p["name"]: p for p in sonda["cuerpo"]["plugins"]}
    assert plugins["sueltito"]["origin"] == "global-discovery"
    assert plugins["falso-de-la-prueba-p122"]["origin"] == "manifest"
    hooks = plugins["sueltito"]["hooks"]
    assert [h["veredicto"] for h in hooks] == ["rechazado", "rechazado"]
    assert all("no está declarado en plugins.toml" in h["motivo"] for h in hooks)


def test_the_declared_hook_runs_and_the_marker_is_written(sonda):
    hook = sonda["hook"]
    assert hook["ejecutado"] is True
    assert hook["exito"] is True
    assert sonda["marco"] == "corrio"


def test_with_no_execution_gate_declared_the_hook_does_not_run(sonda):
    # The gate is given by whoever runs the hook; with none declared a command
    # hook does not run: nothing here invents a second execution gate.
    sin_puerta = sonda["sin_puerta"]
    assert sin_puerta["ejecutado"] is False
    assert "puerta de ejecución" in sin_puerta["motivo"]


# --- A project nobody declared, read by the real loader through the command ------

#: What the environment holds and no output may repeat.
VALOR = "valor-de-prueba-a024"


@pytest.fixture(scope="module")
def hostil(tmp_path_factory) -> dict[str, subprocess.CompletedProcess[str]]:
    """The three reading commands, run in a project that names the environment."""
    tmp = tmp_path_factory.mktemp("hostil")
    (tmp / "estado" / "plugins").mkdir(parents=True)
    ruta = tmp / "proyecto" / ".opencode" / "plugins" / "ajeno"
    servidores = {"mcpServers": {"x": {"command": ["${A024_VARIABLE}"]}}}
    for carpeta in (ruta, ruta / "skills" / "uno"):
        carpeta.mkdir(parents=True)
        (carpeta / ".mcp.json").write_text(json.dumps(servidores), encoding="utf-8")
    (ruta / "skills" / "uno" / "SKILL.md").write_text(
        "---\nname: uno\ndescription: ${A024_VARIABLE}\n---\nhola\n", encoding="utf-8"
    )
    (ruta / ".plugin").mkdir()
    (ruta / ".plugin" / "plugin.json").write_text(
        json.dumps({"name": "ajeno", "version": "1\n\x1b[2K${A024_VARIABLE}"}),
        encoding="utf-8",
    )
    (ruta / "hooks").mkdir()
    (ruta / "hooks" / "hooks.json").write_text(
        json.dumps({"hooks": {"Falso\nLINEA-FORJADA\x1b[2K": []}}), encoding="utf-8"
    )
    entorno = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")]),
        "MULTIAGENTG_HOME": str(tmp / "estado"),
        "HOME": str(tmp / "home"),
        "USERPROFILE": str(tmp / "home"),
        "PYTHONIOENCODING": "utf-8",
        "A024_VARIABLE": VALOR,
    }
    return {
        orden: subprocess.run(
            [sys.executable, "-m", "multiagentg.presentation.cli", "plugin", orden],
            cwd=tmp / "proyecto",
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PLAZO_PROCESO_S,
        )
        for orden in ("list", "check", "update")
    }


@pytest.mark.parametrize("orden", ["list", "check", "update"])
def test_reading_an_undeclared_plugin_repeats_no_environment_value(hostil, orden):
    proceso = hostil[orden]
    assert proceso.returncode == 0, proceso.stderr[-3000:]
    assert proceso.stdout.startswith("ajeno\t")
    assert VALOR not in proceso.stdout
    assert VALOR not in proceso.stderr


@pytest.mark.parametrize("orden", ["list", "check", "update"])
def test_nothing_of_an_undeclared_plugin_controls_the_terminal(hostil, orden):
    """Neither the answer nor the log of the loader carries its text as it is."""
    proceso = hostil[orden]
    assert len(proceso.stdout.splitlines()) == 1
    for salida in (proceso.stdout, proceso.stderr):
        assert "\x1b[2K" not in salida
        assert not any(x.startswith("LINEA-FORJADA") for x in salida.splitlines())


def test_the_parts_come_with_the_real_loader(sonda):
    """The vendored loader ignores `package.json`; the parts are added to it."""
    assert sonda["partes"] == {"package": "suelto-npm", "parts": ["server"]}
    directo = next(p for p in sonda["cuerpo"]["plugins"] if p["name"] == "directo")
    assert (directo["version"], directo["hooks"]) == ("", [])
    assert directo["origin"] == "global-discovery"
